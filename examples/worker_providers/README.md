# Custom Worker Providers

ProjectCompass accepts a Python class for infrastructure-specific k0s worker provisioning. Use this contract when workers are virtual machines, local hosts, or managed by an infrastructure API; the core does not include cloud SDK implementations.

## Provider contract

Implement `utils.worker_provider.WorkerProvider` and configure the class through `workers.provider: python` and `workers.python.class_path: "package.module:ProviderClass"`. The constructor receives keyword-only `options`, `auto_cleanup`, `k8s_nodes_callback`, and `k8s_delete_node_callback` values.

- `ensure_workers(count=1, **kwargs)` creates or selects workers, waits until the k0s nodes are ready, and returns their Kubernetes node names.
- `release_workers(node_names=None)` releases the selected provider-owned resources; `None` means all workers managed by the provider instance.
- `status()` returns a dictionary with the provider name, node list, capacity, and health.
- Call `super().__init__(auto_cleanup=auto_cleanup)` so the shared lifecycle state is initialized.
- Raise a clear provider error when an infrastructure operation fails. Do not silently return fewer workers than requested.

The configured Python class is imported and executed in the ProjectCompass process. Only load provider code written or reviewed by the operator. Custom modules must be installed in the application image or mounted on its Python import path.

## Join-token handling

Generate a worker join token on the k0s controller, then distribute it to worker hosts through the operator's secret-management process:

```bash
sudo k0s token create --role=worker --expiry=24h > worker-join.token
```

The provider should use a token-file path on each remote host; it should not place token contents in YAML, logs, command-line arguments, or source control. Protect the file with restrictive permissions and rotate it according to the cluster's policy.

## SSH example

`ssh_provider.py` demonstrates joining pre-existing Linux hosts with SSH. The hosts must already have SSH access, `sudo`, k0s, systemd, and the configured join-token file. Add each host's host key to the deployer's `known_hosts`; the example uses non-interactive SSH and does not disable host-key verification.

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

The token file path is on the remote worker, not inside the application container. The provider cannot create machines or distribute secrets: configure the hosts and mount the token file before enabling automatic provisioning. Adjust the SSH username, key path, token path, and hosts for the operator's environment.

## Starting a provider

Copy `skeleton_provider.py` to an operator-owned importable module, implement the resource lifecycle, then point `class_path` at the new class. The skeleton intentionally raises `NotImplementedError`; the SSH example is executable but only applies to already provisioned hosts.