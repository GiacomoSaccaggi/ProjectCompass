# Custom Worker Providers

ProjectCompass keeps worker lifecycle policy behind `WorkerProvider`. The built-in `docker` and `external` providers remain available; use `provider: python` when an operator needs to integrate its own provisioning system without changing the ProjectCompass core.

## Configuration

```yaml
workers:
  provider: python
  auto_provision: true
  auto_cleanup: true
  python:
    class_path: "my_package.worker_provider:MyWorkerProvider"
    options:
      location: "local-zone-a"
      worker_count_limit: 4
```

`class_path` must use `module:Class` syntax. The class is imported at runtime and must inherit `utils.worker_provider.WorkerProvider`. The configured module must be installed in the application environment or placed on its import path. A missing module, missing class, incompatible class, or constructor error raises a `WorkerProviderError` with context.

`options` is an arbitrary mapping passed as the provider constructor's `options` keyword argument. Keep credentials and join tokens out of checked-in YAML; use the deployment's secret management and environment substitution where available. Loading `class_path` executes that Python code inside the application process, so only configure trusted modules.

## Provider contract

```python
from collections.abc import Callable, Mapping
from typing import Any

from utils.worker_provider import WorkerProvider


class MyWorkerProvider(WorkerProvider):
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
        self._k8s_nodes_callback = k8s_nodes_callback
        self._k8s_delete_node_callback = k8s_delete_node_callback

    def ensure_workers(self, count: int = 1, **kwargs: Any) -> list[str]:
        """Provision workers and return their Kubernetes node names."""
        raise NotImplementedError

    def release_workers(self, node_names: list[str] | None = None) -> None:
        """Release selected workers; None means all workers managed by this instance."""
        raise NotImplementedError

    def status(self) -> dict[str, Any]:
        """Return provider status, node names, capacity, and health."""
        raise NotImplementedError
```

The constructor receives the same `auto_cleanup` setting used by the built-in providers. The node callback returns either a Kubernetes `NodeList`-shaped mapping with an `items` list or a list of node mappings. The delete callback accepts a Kubernetes node name. Use them to wait for readiness and to remove the node object when a provider releases a machine.

### Lifecycle expectations

1. `ensure_workers(count)` must return exactly `count` ready node names or raise a clear `WorkerProviderError`/`WorkerProvisioningError`.
2. Track which resources belong to this provider instance. Do not delete pre-existing or operator-managed nodes during cleanup.
3. `release_workers(node_names)` should stop or reset the worker, release the underlying machine/resource when applicable, and call the Kubernetes delete callback for the node object.
4. `release_workers(None)` should release all resources managed by the current provider instance.
5. `status()` should report current worker state without provisioning or deleting resources.
6. Make external operations bounded with timeouts and report failures instead of silently succeeding.

## SSH example and join token

The runnable `examples/worker_providers/ssh_provider.py` joins already provisioned Linux machines. It uses non-interactive SSH, the configured identity, and a remote token-file path. Hosts need SSH access, `sudo`, k0s, systemd, and a host-key entry in the deployer's `known_hosts` file. If `identity_file` is set, mount that private key into the application container as a secret. The example does not create machines or distribute tokens.

On the k0s controller, create a worker token and store it through the operator's secret-distribution process. For example, the repository's controller setup uses:

```bash
sudo k0s token create --role=worker --expiry=24h > worker-join.token
```

Copy the token file to each worker using a secure channel, restrict its permissions, and configure the remote file path as `join_token_file`. Never put token contents in YAML, logs, command-line arguments, or source control. Rotate the token according to the cluster's policy.

Example settings:

```yaml
workers:
  provider: python
  auto_provision: true
  auto_cleanup: true
  python:
    class_path: "examples.worker_providers.ssh_provider:SSHWorkerProvider"
    options:
      hosts: ["10.0.0.5", "10.0.0.6"]
      user: ubuntu
      ssh_port: 22
      identity_file: /run/secrets/worker_ssh_key
      join_token_file: /run/secrets/k0s-worker.token
      ready_timeout_seconds: 120
```

The SSH example runs `k0s install worker --token-file ...` on the remote host, then waits for Kubernetes readiness when the node callback is available. Release stops and resets the k0s worker and invokes the node-delete callback. Its subprocess behavior is covered by tests with the network mocked; no remote host is contacted by the test suite.

For a commented starter class, see `examples/worker_providers/skeleton_provider.py`. The adjacent [examples README](../examples/worker_providers/README.md) summarizes setup and limitations.