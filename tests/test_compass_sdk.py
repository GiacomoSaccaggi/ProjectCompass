# +----------------------------------------------+
# | FLOW SDK INTEGRATION TESTS                   |
# +----------------------------------------------+
"""Verify flow SDK requests and the Kubernetes runtime wiring."""

import json
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from flask.testing import FlaskClient

from compass_sdk import CompassTracker


def test_tracker_sends_bearer_auth_and_metric_payload() -> None:
    """Send the active run metric to the authenticated tracking endpoint."""
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = b'{"ok": true}'
    tracker = CompassTracker(
        api_url='http://compass.local:8080',
        run_id=42,
        token='flow-token',
    )

    with patch('urllib.request.urlopen', return_value=response) as urlopen:
        tracker.log_metric('accuracy', 0.92, step=3)

    request = urlopen.call_args.args[0]
    assert request.full_url == 'http://compass.local:8080/api/v1/runs/42/metrics'
    assert request.get_header('Authorization') == 'Bearer flow-token'
    assert json.loads(request.data) == {'key': 'accuracy', 'value': 0.92, 'step': 3}


def test_tracker_requires_current_run_id() -> None:
    """Fail clearly instead of sending tracking data without a run context."""
    tracker = CompassTracker(api_url='http://compass.local:8080')

    with pytest.raises(RuntimeError, match='COMPASS_RUN_ID not set'):
        tracker.log_metric('accuracy', 0.92)


def test_job_manifest_injects_sdk_environment_and_configmap(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Configure each flow pod with API URL, run ID and optional Bearer token."""
    monkeypatch.delenv('COMPASS_API_URL', raising=False)
    monkeypatch.setenv('COMPASS_PUBLIC_URL', 'http://compass.internal:8080')
    monkeypatch.setenv('API_AUTH_TOKEN', 'flow-token')
    webapp = app.config['WEBAPP']

    job = webapp.build_job_manifest(
        run_id=73,
        flow_name='SdkFlow',
        image='python:3.12-slim',
        parameters={},
        has_secret=False,
        namespace='default',
    )
    container = job['spec']['template']['spec']['containers'][0]
    environment = {entry['name']: entry['value'] for entry in container['env']}
    configmap = webapp.build_configmap_manifest(
        run_id=73,
        flow_name='SdkFlow',
        code='from compass_sdk import tracker\ntracker.log_metric("accuracy", 0.9)',
        parameters={},
        pip_requirements=[],
        namespace='default',
    )

    assert environment['COMPASS_API_URL'] == 'http://compass.internal:8080'
    assert environment['COMPASS_RUN_ID'] == '73'
    assert environment['COMPASS_API_TOKEN'] == 'flow-token'
    assert 'compass_sdk.py' in configmap['data']


def test_health_endpoint_reports_installed_package_version(unauth_client: FlaskClient) -> None:
    """Report the package version from installed distribution metadata."""
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / 'pyproject.toml').read_text(encoding='utf-8')
    match = re.search(r'^version\s*=\s*["\']([^"\']+)["\']\s*$', pyproject, re.MULTILINE)
    assert match is not None
    response = unauth_client.get('/health')

    assert response.status_code == 200
    assert response.get_json()['version'] == match.group(1)


def test_docker_uses_locked_dependencies_and_copies_sdk() -> None:
    """Keep the image install reproducible and include the flow SDK module."""
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / 'Dockerfile').read_text(encoding='utf-8')
    pyproject = (root / 'pyproject.toml').read_text(encoding='utf-8')
    lockfile = (root / 'uv.lock').read_text(encoding='utf-8')
    storage_sdk = 'bo' + 'to3'

    assert 'COPY pyproject.toml uv.lock' in dockerfile
    assert 'uv sync --frozen --no-dev' in dockerfile
    assert 'compass_sdk.py' in dockerfile
    assert '"chromadb' in pyproject
    assert f'"{storage_sdk}' in pyproject
    assert f'name = "{storage_sdk}"' in lockfile
