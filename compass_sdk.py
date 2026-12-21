"""ProjectCompass SDK — zero-dependency client for flow scripts.

Automatically injected into flow containers. Uses only stdlib.
Environment variables (set by the flow launcher):
  COMPASS_API_URL   — Compass base URL (e.g. http://projectcompass:8080)
  COMPASS_RUN_ID    — current execution ID
  COMPASS_API_TOKEN — optional Bearer token for authentication

Usage in flow scripts:
    from compass_sdk import tracker

    tracker.log_metric("accuracy", 0.92)
    tracker.log_metric("loss", 0.08, step=5)
    tracker.log_param("learning_rate", "0.01")
    tracker.set_tag("model_type", "xgboost")
    tracker.set_experiment("tuning_v2")
    tracker.register_model("my_model", artifact_path="s3://bucket/model.pkl")
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


class CompassTracker:
    """Lightweight client for the ProjectCompass tracking API."""

    def __init__(
        self,
        api_url: str | None = None,
        run_id: int | str | None = None,
        token: str | None = None,
    ):
        self.api_url = (api_url or os.environ.get("COMPASS_API_URL", "http://localhost:8080")).rstrip("/")
        self.run_id = run_id or os.environ.get("COMPASS_RUN_ID") or os.environ.get("FLOW_RUN_ID")
        self.token = token or os.environ.get("COMPASS_API_TOKEN", "")

    def _request(self, method: str, path: str, body: dict | None = None) -> dict | None:
        url = f"{self.api_url}{path}"
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"Unsupported URL scheme: {url}")
        data = json.dumps(body).encode() if body else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            body_text = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Compass API error {e.code}: {body_text}") from e
        except Exception as e:
            raise RuntimeError(f"Compass API request failed: {e}") from e

    def _require_run_id(self) -> str:
        if not self.run_id:
            raise RuntimeError("COMPASS_RUN_ID not set — are you running inside a Compass flow?")
        return str(self.run_id)

    # ── Metrics ──

    def log_metric(self, key: str, value: float, step: int = 0) -> None:
        """Log a single metric value for the current run."""
        rid = self._require_run_id()
        self._request("POST", f"/api/v1/runs/{rid}/metrics", {"key": key, "value": value, "step": step})

    def log_metrics(self, metrics: dict[str, float], step: int = 0) -> None:
        """Log multiple metrics at once."""
        rid = self._require_run_id()
        batch = [{"key": k, "value": v, "step": step} for k, v in metrics.items()]
        self._request("POST", f"/api/v1/runs/{rid}/metrics", {"metrics": batch})

    # ── Params ──

    def log_param(self, key: str, value: str) -> None:
        """Log a parameter for the current run."""
        rid = self._require_run_id()
        self._request("POST", f"/api/v1/runs/{rid}/params", {"key": key, "value": str(value)})

    def log_params(self, params: dict[str, Any]) -> None:
        """Log multiple parameters at once."""
        rid = self._require_run_id()
        batch = [{"key": k, "value": str(v)} for k, v in params.items()]
        self._request("POST", f"/api/v1/runs/{rid}/params", {"params": batch})

    # ── Tags ──

    def set_tag(self, key: str, value: str) -> None:
        """Set a tag on the current run."""
        rid = self._require_run_id()
        self._request("POST", f"/api/v1/runs/{rid}/tags", {"key": key, "value": str(value)})

    # ── Experiment ──

    def set_experiment(self, name: str) -> None:
        """Associate the current run with an experiment (creates it if needed)."""
        rid = self._require_run_id()
        self._request("PUT", f"/api/v1/runs/{rid}/experiment", {"experiment": name})

    def create_experiment(self, name: str, description: str = "") -> dict:
        """Create an experiment."""
        return self._request("POST", "/api/v1/experiments/", {"name": name, "description": description}) or {}

    # ── Model Registry ──

    def register_model(
        self,
        name: str,
        artifact_path: str = "",
        description: str = "",
        stage: str = "none",
    ) -> dict:
        """Register a model version linked to the current run."""
        rid = self._require_run_id()
        return self._request("POST", "/api/v1/models/", {
            "name": name, "run_id": int(rid),
            "artifact_path": artifact_path,
            "description": description, "stage": stage,
        }) or {}

    # ── Secrets (Vault) ──

    def get_secret(self, name: str) -> Any:
        """Retrieve a decrypted secret from the Compass vault."""
        result = self._request("GET", f"/vault/api/v1/secrets/{name}")
        return result.get("value") if result else None

    # ── Artifacts ──

    def log_artifact(self, name: str, local_path: str) -> dict:
        """Upload a local file as a run artifact."""
        rid = self._require_run_id()
        with open(local_path, "rb") as f:
            data = f.read()
        import base64
        b64 = base64.b64encode(data).decode()
        return self._request("POST", "/api/v1/artifacts/", {
            "run_id": int(rid), "name": name, "data": b64,
        }) or {}

    def cache_dataframe(self, key: str, df: Any, fmt: str = "parquet") -> dict:
        """Cache a pandas/polars DataFrame as a versioned artifact."""
        import io as _io
        buf = _io.BytesIO()
        type_name = type(df).__module__
        if "polars" in type_name:
            df.write_parquet(buf)
        else:
            df.to_parquet(buf, index=False)
        data = buf.getvalue()
        url = f"{self.api_url}/api/v1/cache/{key}"
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"Unsupported URL scheme: {url}")
        headers = {"Content-Type": "application/octet-stream"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=data, headers=headers, method="PUT")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except Exception:
            return {}


# Module-level singleton — flow scripts just do: from compass_sdk import tracker
tracker = CompassTracker()
