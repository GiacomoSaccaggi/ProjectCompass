# +----------------------------------------------+
# | SSH WORKER PROVIDER EXAMPLE                  |
# +----------------------------------------------+
"""Provision pre-existing worker hosts through SSH and k0s systemd services."""

import shlex
import subprocess
import time
from collections.abc import Callable, Mapping
from typing import Any

from logging_config import logger
from utils.worker_provider import WorkerProvider, WorkerProvisioningError, WorkerReleaseError


class SSHWorkerProvider(WorkerProvider):
    """Join pre-provisioned Linux hosts to k0s over SSH."""

    def __init__(
        self,
        *,
        options: Mapping[str, Any],
        auto_cleanup: bool,
        k8s_nodes_callback: Callable[[], dict[str, Any] | list[dict[str, Any]]] | None = None,
        k8s_delete_node_callback: Callable[[str], Any] | None = None,
    ) -> None:
        """Validate host options and retain the callbacks used for node lifecycle management."""
        super().__init__(auto_cleanup=auto_cleanup)
        raw_hosts = options.get('hosts')
        if not isinstance(raw_hosts, (list, tuple)) or not raw_hosts:
            raise ValueError('SSH worker provider requires a non-empty hosts list.')
        if any(not isinstance(host, str) or not host.strip() for host in raw_hosts):
            raise ValueError('SSH worker hosts must be non-empty strings.')
        hosts = [host.strip() for host in raw_hosts]
        if len(set(hosts)) != len(hosts):
            raise ValueError('SSH worker hosts must be unique.')

        raw_user = options.get('user')
        if raw_user is not None and (
            not isinstance(raw_user, str)
            or not raw_user.strip()
            or any(character.isspace() for character in raw_user)
            or '@' in raw_user
        ):
            raise ValueError('SSH worker user must be a non-empty username without spaces or @.')

        join_token_file = options.get('join_token_file')
        if not isinstance(join_token_file, str) or not join_token_file.strip():
            raise ValueError('SSH worker provider requires a remote join_token_file path.')

        ssh_port = options.get('ssh_port', 22)
        if isinstance(ssh_port, bool) or not isinstance(ssh_port, int) or not 1 <= ssh_port <= 65535:
            raise ValueError('SSH worker ssh_port must be an integer between 1 and 65535.')

        ready_timeout = options.get('ready_timeout_seconds', 120)
        if (
            isinstance(ready_timeout, bool)
            or not isinstance(ready_timeout, int)
            or ready_timeout <= 0
        ):
            raise ValueError('SSH worker ready_timeout_seconds must be a positive integer.')

        identity_file = options.get('identity_file')
        if identity_file is not None and (not isinstance(identity_file, str) or not identity_file.strip()):
            raise ValueError('SSH worker identity_file must be a non-empty path when provided.')

        self._hosts = hosts
        self._user = raw_user.strip() if isinstance(raw_user, str) else None
        self._join_token_file = join_token_file.strip()
        self._ssh_port = ssh_port
        self._ready_timeout_seconds = ready_timeout
        self._identity_file = identity_file.strip() if isinstance(identity_file, str) else None
        self._k8s_nodes_callback = k8s_nodes_callback
        self._k8s_delete_node_callback = k8s_delete_node_callback
        self._host_by_node: dict[str, str] = {}

    def ensure_workers(self, count: int = 1, **kwargs: Any) -> list[str]:
        """Join unused configured hosts and wait for their nodes to become Ready."""
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError('Worker count must be a positive integer.')
        used_hosts = set(self._host_by_node.values())
        available_hosts = [host for host in self._hosts if host not in used_hosts]
        if len(available_hosts) < count:
            raise WorkerProvisioningError(
                f'Requested {count} workers but only {len(available_hosts)} unused SSH hosts are configured.',
            )

        provisioned_nodes: list[str] = []
        try:
            for host in available_hosts[:count]:
                hostname_result = self._run_remote(host, 'hostname -s')
                node_name = hostname_result.stdout.strip()
                if not node_name:
                    raise WorkerProvisioningError(f'SSH host {host!r} returned an empty hostname.')
                if node_name in self._host_by_node:
                    raise WorkerProvisioningError(f'SSH host {host!r} returned a duplicate node name.')
                remote_command = (
                    'sudo k0s install worker --token-file '
                    f'{shlex.quote(self._join_token_file)} '
                    '&& sudo systemctl enable --now k0sworker'
                )
                self._run_remote(host, remote_command)
                self._host_by_node[node_name] = host
                self._managed_nodes.append(node_name)
                provisioned_nodes.append(node_name)
            self._wait_for_ready_nodes(provisioned_nodes)
        except Exception as exc:
            if provisioned_nodes:
                try:
                    self.release_workers(provisioned_nodes)
                except WorkerReleaseError as cleanup_error:
                    logger.warning('SSH worker rollback failed: %s', cleanup_error)
            if isinstance(exc, WorkerProvisioningError):
                raise
            raise WorkerProvisioningError(f'Failed to provision SSH workers: {exc}') from exc
        return provisioned_nodes

    def release_workers(self, node_names: list[str] | None = None) -> None:
        """Stop and reset selected workers, then remove their Kubernetes node objects."""
        selected_nodes = list(node_names if node_names is not None else self._managed_nodes)
        for node_name in selected_nodes:
            host = self._host_by_node.get(node_name)
            if host is None:
                continue
            remote_command = (
                'sudo systemctl stop k0sworker >/dev/null 2>&1 || true; '
                'sudo k0s reset --force'
            )
            try:
                self._run_remote(host, remote_command)
            except (OSError, subprocess.SubprocessError) as exc:
                raise WorkerReleaseError(f'Failed to release SSH worker {node_name!r}: {exc}') from exc
            if self._k8s_delete_node_callback is not None:
                try:
                    self._k8s_delete_node_callback(node_name)
                except Exception as exc:
                    raise WorkerReleaseError(
                        f'Failed to remove Kubernetes node {node_name!r}: {exc}',
                    ) from exc
            self._host_by_node.pop(node_name, None)
            if node_name in self._managed_nodes:
                self._managed_nodes.remove(node_name)

    def status(self) -> dict[str, Any]:
        """Report configured hosts and readiness from the Kubernetes node callback."""
        if self._k8s_nodes_callback is None:
            return {
                'provider': 'ssh',
                'nodes': self.managed_nodes,
                'capacity': {'count': len(self._managed_nodes)},
                'healthy': bool(self._managed_nodes),
            }
        ready_nodes = self._ready_node_names()
        nodes = [self._node_name(node) for node in self._node_items()]
        nodes = [node for node in nodes if node]
        healthy = all(node in ready_nodes for node in self._managed_nodes)
        return {
            'provider': 'ssh',
            'nodes': nodes,
            'capacity': {'count': len(ready_nodes)},
            'healthy': healthy,
        }

    def _run_remote(self, host: str, remote_command: str) -> subprocess.CompletedProcess[str]:
        """Execute a non-interactive SSH command using the configured identity and port."""
        command = ['ssh', '-o', 'BatchMode=yes', '-p', str(self._ssh_port)]
        if self._identity_file:
            command.extend(['-i', self._identity_file])
        target = f'{self._user}@{host}' if self._user else host
        command.extend([target, remote_command])
        return subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            timeout=self._ready_timeout_seconds,
        )

    def _node_items(self) -> list[Mapping[str, Any]]:
        """Normalize the Kubernetes callback's list and API response shapes."""
        if self._k8s_nodes_callback is None:
            return []
        payload = self._k8s_nodes_callback()
        if isinstance(payload, Mapping):
            items = payload.get('items', [])
        else:
            items = payload
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, Mapping)]

    def _ready_node_names(self) -> set[str]:
        """Return names whose Kubernetes Node Ready condition is true."""
        ready_names: set[str] = set()
        for node in self._node_items():
            name = self._node_name(node)
            status = node.get('status', {})
            conditions = status.get('conditions', []) if isinstance(status, Mapping) else []
            if any(
                isinstance(condition, Mapping)
                and condition.get('type') == 'Ready'
                and str(condition.get('status', '')).lower() == 'true'
                for condition in conditions
            ) and name:
                ready_names.add(name)
        return ready_names

    def _node_name(self, node: Mapping[str, Any]) -> str:
        """Extract a Kubernetes node name from an API object."""
        metadata = node.get('metadata', {})
        if not isinstance(metadata, Mapping):
            return ''
        name = metadata.get('name', '')
        return name if isinstance(name, str) else ''

    def _wait_for_ready_nodes(self, node_names: list[str]) -> None:
        """Wait for all provisioned nodes to report a Ready condition."""
        if self._k8s_nodes_callback is None:
            return
        deadline = time.monotonic() + self._ready_timeout_seconds
        while True:
            try:
                ready_nodes = self._ready_node_names()
            except Exception as exc:
                raise WorkerProvisioningError(f'Unable to query Kubernetes node readiness: {exc}') from exc
            if all(node_name in ready_nodes for node_name in node_names):
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WorkerProvisioningError(
                    f'Timed out waiting for SSH workers to become Ready: {node_names}.',
                )
            time.sleep(min(2.0, remaining))
