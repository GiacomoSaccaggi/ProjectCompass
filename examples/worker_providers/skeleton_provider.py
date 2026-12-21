# +----------------------------------------------+
# | WORKER PROVIDER SKELETON                     |
# +----------------------------------------------+
"""Starter class for infrastructure-specific WorkerProvider implementations."""

from collections.abc import Callable, Mapping
from typing import Any

from utils.worker_provider import WorkerProvider


class SkeletonWorkerProvider(WorkerProvider):
    """Outline the worker lifecycle hooks a custom provider must implement."""

    def __init__(
        self,
        *,
        options: Mapping[str, Any],
        auto_cleanup: bool,
        k8s_nodes_callback: Callable[[], dict[str, Any] | list[dict[str, Any]]] | None = None,
        k8s_delete_node_callback: Callable[[str], Any] | None = None,
    ) -> None:
        """Store operator options and initialize shared provider state."""
        super().__init__(auto_cleanup=auto_cleanup)
        self._options = dict(options)
        self._k8s_nodes_callback = k8s_nodes_callback
        self._k8s_delete_node_callback = k8s_delete_node_callback

    def ensure_workers(self, count: int = 1, **kwargs: Any) -> list[str]:
        """Create or select enough infrastructure workers and return their k0s node names."""
        raise NotImplementedError('TODO: provision workers and wait until they are Ready in k0s.')

    def release_workers(self, node_names: list[str] | None = None) -> None:
        """Release provider-owned resources and remove their Kubernetes node objects."""
        raise NotImplementedError('TODO: stop and remove the selected infrastructure workers.')

    def status(self) -> dict[str, Any]:
        """Report provider resources and Kubernetes readiness."""
        raise NotImplementedError('TODO: return node names, capacity, and health details.')
