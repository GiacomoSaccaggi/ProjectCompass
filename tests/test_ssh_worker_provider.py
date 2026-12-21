# +----------------------------------------------+
# | SSH WORKER PROVIDER TESTS                    |
# +----------------------------------------------+
"""Verify the SSH example without making network or infrastructure changes."""

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from examples.worker_providers.ssh_provider import SSHWorkerProvider


def test_ssh_provider_provisions_reports_and_releases_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use mocked SSH results to exercise the worker lifecycle and callbacks."""
    commands: list[list[str]] = []
    deleted_nodes: list[str] = []

    def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        output = 'worker-a\n' if command[-1] == 'hostname -s' else ''
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr='')

    def nodes_callback() -> dict[str, Any]:
        return {
            'items': [{
                'metadata': {'name': 'worker-a'},
                'status': {'conditions': [{'type': 'Ready', 'status': 'True'}]},
            }],
        }

    def delete_node_callback(node_name: str) -> None:
        deleted_nodes.append(node_name)

    monkeypatch.setattr('examples.worker_providers.ssh_provider.subprocess.run', fake_run)
    provider = SSHWorkerProvider(
        options={
            'hosts': ['10.0.0.5'],
            'user': 'operator',
            'join_token_file': '/run/secrets/k0s-worker.token',
            'identity_file': '/run/secrets/worker_ssh_key',
        },
        auto_cleanup=True,
        k8s_nodes_callback=nodes_callback,
        k8s_delete_node_callback=delete_node_callback,
    )

    assert provider.ensure_workers() == ['worker-a']
    assert provider.status()['healthy'] is True
    assert 'sudo k0s install worker --token-file /run/secrets/k0s-worker.token' in commands[1][-1]
    assert commands[0][0] == 'ssh'
    assert commands[0][commands[0].index('-i') + 1] == '/run/secrets/worker_ssh_key'

    provider.release_workers()

    assert 'sudo k0s reset --force' in commands[2][-1]
    assert deleted_nodes == ['worker-a']
    assert provider.managed_nodes == []


def test_ssh_provider_rejects_missing_hosts_and_join_token() -> None:
    """Require enough configuration to join worker machines safely."""
    with pytest.raises(ValueError, match='non-empty hosts list'):
        SSHWorkerProvider(options={'join_token_file': '/run/token'}, auto_cleanup=True)
    with pytest.raises(ValueError, match='join_token_file'):
        SSHWorkerProvider(options={'hosts': ['worker-a']}, auto_cleanup=True)


def test_deploy_script_requires_generic_connection_environment() -> None:
    """Stop before attempting a deployment when required variables are absent."""
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'deploy_to_k0s.sh'
    environment = os.environ.copy()
    for key in ('PC_DEPLOY_HOST', 'PC_DEPLOY_USER', 'PC_DEPLOY_DIR', 'PC_DEPLOY_SSH_KEY'):
        environment.pop(key, None)

    result = subprocess.run(
        ['bash', str(script)],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    assert result.returncode == 2
    assert 'PC_DEPLOY_HOST' in result.stderr


def test_deploy_script_uses_generic_ssh_and_rsync_configuration() -> None:
    """Keep deployment transport configurable rather than tied to fixed infrastructure."""
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'deploy_to_k0s.sh'
    content = script.read_text(encoding='utf-8')

    assert 'PC_DEPLOY_HOST' in content
    assert 'PC_DEPLOY_USER' in content
    assert 'PC_DEPLOY_DIR' in content
    assert 'PC_DEPLOY_SSH_KEY' in content
    assert 'rsync --archive' in content
    assert 'ssh "${ssh_options[@]}"' in content
    assert 'password=' not in content.lower()
    assert 'INSTANCE_ID=' not in content
