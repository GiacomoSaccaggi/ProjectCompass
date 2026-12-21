# +----------------------------------------------+
# | CUSTOM PYTHON WORKER PROVIDER TESTS         |
# +----------------------------------------------+
"""Verify settings validation and dynamic loading of custom worker providers."""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from utils.app_settings import (
    AppSettings,
    DefaultsSource,
    PythonWorkerSettings,
    SettingsLoader,
    WorkerSettings,
    YamlFileSource,
)
from utils.settings_errors import SettingsValidationError
from utils.worker_provider import PythonProviderLoader, WorkerProvider, WorkerProviderError


class RecordingProvider(WorkerProvider):
    """Record options and lifecycle callbacks received from the provider factory."""

    def __init__(
        self,
        *,
        options: Mapping[str, Any],
        auto_cleanup: bool,
        k8s_nodes_callback: Callable[[], dict[str, Any] | list[dict[str, Any]]] | None = None,
        k8s_delete_node_callback: Callable[[str], Any] | None = None,
    ) -> None:
        super().__init__(auto_cleanup=auto_cleanup)
        self._options = dict(options)
        self._nodes_callback = k8s_nodes_callback
        self._delete_node_callback = k8s_delete_node_callback

    def ensure_workers(self, count: int = 1, **kwargs: Any) -> list[str]:
        """Return deterministic names for the requested workers."""
        return [f'custom-worker-{index + 1}' for index in range(count)]

    def release_workers(self, node_names: list[str] | None = None) -> None:
        """Accept release requests without external side effects."""
        self.reset_tracking()

    def status(self) -> dict[str, Any]:
        """Expose the provider settings used by the test."""
        return {'provider': 'python', 'options': self._options}


def _settings_from_yaml(tmp_path: Path, workers_yaml: str) -> AppSettings:
    """Load a worker section using the standard defaults and YAML sources."""
    config_path = tmp_path / 'projectcompass.yaml'
    config_path.write_text(f'workers:\n{workers_yaml}', encoding='utf-8')
    return SettingsLoader((DefaultsSource(), YamlFileSource(config_path, {}))).load()


def test_python_provider_settings_parse_class_path_and_freeform_options(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Keep arbitrary provider options intact without treating them as schema errors."""
    class_path = f'{__name__}:RecordingProvider'
    with caplog.at_level('WARNING'):
        settings = _settings_from_yaml(
            tmp_path,
            '  provider: python\n'
            '  python:\n'
            f'    class_path: "{class_path}"\n'
            '    options:\n'
            '      hosts: ["node-a", "node-b"]\n'
            '      concurrency: 2\n',
        )

    assert settings.workers.provider == 'python'
    assert settings.workers.python.class_path == class_path
    assert settings.workers.python.options == {'hosts': ['node-a', 'node-b'], 'concurrency': 2}
    assert 'workers.python.options' not in caplog.text


@pytest.mark.parametrize(
    ('workers_yaml', 'message'),
    [
        ('  provider: python\n', 'workers.python.class_path'),
        ('  provider: python\n  python:\n    class_path: invalid\n', 'module:Class'),
        (
            '  provider: python\n  python:\n    class_path: pkg.mod:Provider\n    options: []\n',
            'workers.python.options',
        ),
    ],
)
def test_invalid_python_provider_settings_raise_clear_errors(
    tmp_path: Path,
    workers_yaml: str,
    message: str,
) -> None:
    """Reject absent or malformed provider configuration during settings loading."""
    with pytest.raises(SettingsValidationError, match=message):
        _settings_from_yaml(tmp_path, workers_yaml)


def test_provider_factory_loads_custom_class_and_passes_options_and_callbacks() -> None:
    """Construct a configured subclass with all supported provider dependencies."""
    options = {'region': 'local', 'hosts': ['worker-a']}
    settings = WorkerSettings(
        provider='python',
        python=PythonWorkerSettings(
            class_path=f'{__name__}:RecordingProvider',
            options=options,
        ),
        auto_cleanup=False,
    )
    def nodes_callback() -> dict[str, Any]:
        return {'items': []}

    def delete_node_callback(name: str) -> str:
        return name

    provider = WorkerProvider.from_settings(settings, nodes_callback, delete_node_callback)

    assert isinstance(provider, RecordingProvider)
    assert provider._options == options
    assert provider.auto_cleanup is False
    assert provider._nodes_callback is nodes_callback
    assert provider._delete_node_callback is delete_node_callback
    assert provider.ensure_workers(count=2) == ['custom-worker-1', 'custom-worker-2']
    assert provider.status() == {'provider': 'python', 'options': options}


@pytest.mark.parametrize(
    ('class_path', 'message'),
    [
        ('invalid-path', 'expected "module:Class"'),
        ('missing_provider_module:Provider', 'Unable to import'),
        ('builtins:dict', 'subclass of WorkerProvider'),
        (f'{__name__}:MissingProvider', 'was not found'),
    ],
)
def test_python_provider_loader_wraps_import_and_type_errors(class_path: str, message: str) -> None:
    """Report malformed, missing and incompatible provider classes consistently."""
    with pytest.raises(WorkerProviderError, match=message):
        PythonProviderLoader.load(class_path)
