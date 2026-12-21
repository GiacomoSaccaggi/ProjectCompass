# Docker Documentation

## Overview

ProjectCompass is published as a Docker image on GitHub Container Registry:

```
ghcr.io/giacomosaccaggi/projectcompass:latest
```

Two services run together:
- **ProjectCompass**: Flask app with Gunicorn (port 8080)
- **Ollama**: Local LLM for AI chat (port 11434, optional)

---

## For Users: Quick Install

No cloning needed. Download and run:

```bash
curl -O https://raw.githubusercontent.com/GiacomoSaccaggi/ProjectCompass/main/docker-compose.public.yml
export SECRET_KEY="$(openssl rand -hex 32)"
docker compose -f docker-compose.public.yml up -d
open http://localhost:8080
```

Update to latest:
```bash
docker compose -f docker-compose.public.yml pull
docker compose -f docker-compose.public.yml up -d
```

---

## For Developers: Build from Source

```bash
git clone https://github.com/GiacomoSaccaggi/ProjectCompass.git
cd ProjectCompass
export SECRET_KEY="$(openssl rand -hex 32)"
docker compose up -d
```

This uses `docker-compose.yml` which builds the image locally.
The image uses Python 3.12 and installs runtime dependencies from the frozen `pyproject.toml`/`uv.lock` set. `requirements.txt` is an exported compatibility file, not a second dependency source.

Build without cache:
```bash
docker compose build --no-cache
```

---

## Compose Files

| File | Purpose |
|------|---------|
| `docker-compose.public.yml` | End users — pulls pre-built image from ghcr.io |
| `docker-compose.yml` | Full stack — builds from local source with k0s, local registry, and MinIO |
| `docker-compose.demo.yml` | Demo overlay — enables demo analyses, datasets, and optional features |

### k0s Docker workers

To run isolated Flow Jobs with auto-provisioned Docker workers, run the bootstrap script or start the unified stack:

```bash
bash scripts/k0s_setup.sh
docker compose up -d
```

The overlay mounts `/var/run/docker.sock` for the Docker-based `WorkerProvider` and mounts the token read-only at `/run/secrets/k0s-worker.token`, setting `PC_K0S_TOKEN_FILE` for the app. A Docker socket grants powerful host control; only enable this overlay for a trusted deployment. Ensure the API endpoint encoded in the token is reachable from the worker container network.

`workers.docker.network` defaults to `bridge` and allows multiple managed workers. `host` networking can be selected in `projectcompass.yaml`, but is limited to one managed worker to avoid kubelet port collisions. The `workers.auto_provision`, `workers.auto_cleanup`, image, CPU, memory, join-token and readiness timeout settings are documented in [`projectcompass.example.yaml`](projectcompass.example.yaml). The legacy `workers.docker.auto_cleanup` key remains supported. Set `workers.provider: external` to use lifecycle scripts instead of Docker.

For operator-owned Python providers, set `workers.provider: python` and configure `workers.python.class_path: "package.module:ProviderClass"`. The class must inherit `WorkerProvider` and be importable inside the application container. See [Custom Worker Providers](docs/worker-providers.md) for the contract and the SSH example; the example joins pre-existing hosts and does not create virtual machines or distribute tokens.

Pipeline Builder connectors are configured under `connectors:` in the same YAML file. For connector examples and the `PC_ARTIFACT_INLINE_MAX_BYTES`, `PC_SHARED_ARTIFACT_DIR` and Saved_data ConfigMap size limits, see the [Workers & Execution section in README](README.md#workers--execution).

---

## Customization

Copy `projectcompass.example.yaml` to `projectcompass.yaml`, edit the values you need, and mount it read-only in the container. The loader defaults to `${DATA_DIR}/projectcompass.yaml`; set `PC_CONFIG_FILE` to use another path. The Compose files contain commented mount and environment examples:

```yaml
environment:
  - PC_CONFIG_FILE=/app/data/projectcompass.yaml
  - PC_DEMO__ENABLED=false
  - PC_THEME__PRIMARY_COLOR=#1f2937
volumes:
  - ./projectcompass.yaml:/app/data/projectcompass.yaml:ro
```

Precedence is built-in defaults, then YAML values, then `PC_<SECTION>__<KEY>` environment overrides. YAML strings support `${VARIABLE}` and `${VARIABLE:-fallback}` interpolation. Invalid colors, unsafe image URLs, unknown feature names, and malformed YAML stop startup with a setting-specific message.

`branding` configures the app name, logos, favicon, page title, footer and background images. `theme` configures colors, font and the initial dark-mode state. Set `demo.enabled: false` to start without bundled analyses or datasets; `demo.analyses_dir` and `demo.data_dir` can point to alternate seed folders.

Module flags under `features` hide disabled modules and return 404 for their routes. For example, `features.ai_chat: false` disables AI chat, and `features.db_connections: false` keeps local DuckDB queries available while disabling saved remote connections.

Preset connections can be declared under `connections` in YAML only. They are reconciled by name at startup and marked read-only in the Connections page. Passwords and custom URIs can reference environment variables; pass each referenced variable into the container (for example, `WAREHOUSE_PASSWORD`) and do not put clear-text credentials in Compose files. Preset credentials are encrypted with the same stable `DB_CONNECTIONS_KEY` used by UI-created connections.

`GUNICORN_WORKERS` and `GUNICORN_TIMEOUT` configure the server process; their defaults remain `4` and `120` seconds.

### Kubernetes ConfigMap

`k8s/configmap.yaml` contains a `compass-settings` ConfigMap with a `projectcompass.yaml` key. The deployment mounts that key read-only at `/app/config/projectcompass.yaml` and sets `PC_CONFIG_FILE` accordingly. Store connection passwords in Kubernetes Secrets and expose them as container environment variables before referencing them from the YAML file.

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SECRET_KEY` | random per process | Flask session key; set a stable random value for production |
| `ADMIN_USERNAME` | `admin` | Initial admin username |
| `ADMIN_PASSWORD_HASH` | *(empty)* | Werkzeug password hash for initial admin |
| `API_AUTH_TOKEN` | *(empty)* | Optional static Bearer token and token injected into Flow Jobs |
| `COMPASS_PUBLIC_URL` | `http://projectcompass:8080` | URL reachable by Flow Job pods |
| `DATABASE_URL` | `sqlite:///projectcompass.db` | Database connection string |
| `PORT` | `8080` | Internal port |
| `FLASK_DEBUG` | `False` | Debug mode |
| `DB_CONNECTIONS_KEY` | generated key file | Fernet key for saved database credentials; keep it stable across deployments |
| `DB_CONNECTIONS_MAX_ROWS` | `100000` | Maximum rows returned by a remote query |
| `PC_CONFIG_FILE` | `${DATA_DIR}/projectcompass.yaml` | Optional external application settings YAML path |
| `PC_<SECTION>__<KEY>` | built-in value | Override an individual scalar setting, for example `PC_DEMO__ENABLED=false` |
| `GUNICORN_WORKERS` | `4` | Gunicorn worker count |
| `GUNICORN_TIMEOUT` | `120` | Gunicorn request timeout in seconds |
| `MITHRIL_HOST` | `mithril:16180` | Ollama endpoint |
| `ALLOWED_ORIGINS` | `*` | CORS origins |

If `DB_CONNECTIONS_KEY` is not set, the app creates `DATA_DIR/tmp/.db_connections.key` with owner-only permissions. Keep the `DATA_DIR` volume persistent across container recreation, or set and securely preserve `DB_CONNECTIONS_KEY`; losing or changing the key makes saved passwords unreadable.

The production Compose files require `SECRET_KEY` to be set explicitly; they do not supply a predictable default. Generate a stable random value and keep it consistent across all Gunicorn workers and restarts. The app warns when `FLASK_ENV=production` but the configured key is generated per process.

When setting `ADMIN_PASSWORD_HASH` in a Compose `.env` file, enclose the generated hash in single quotes because Werkzeug hashes contain `$` characters that Compose may otherwise interpret as variable references.

---

## Volumes

| Host Path | Container Path | Purpose |
|-----------|---------------|---------|
| `./data/Analyses` | `/app/Analyses` | Analysis storage |
| `./data/Saved_data` | `/app/Saved_data` | Uploaded datasets |
| `./data/Saved_queries` | `/app/Saved_queries` | Saved SQL queries |
| `./data/tmp` | `/app/tmp` | Persistent Fernet key for saved database connections |
| `./data/projectcompass.db` | `/app/projectcompass.db` | SQLite database (users, audit log, etc.) |
| `.mithril | /root/.mithril | Fellowship config and credentials |

---

## Multi-User Setup

ProjectCompass supports multiple users with role-based access control (RBAC).

**First startup:**
- Set `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` to create the initial admin account from the container environment.
- If no hash is supplied, complete the first-run setup wizard; the image does not set a default admin password.

**Adding more users:**
- Log in as admin and navigate to `/admin/users`
- Create users with roles: `admin`, `editor`, or `viewer`

**Roles:**
| Role | Permissions |
|------|-------------|
| `admin` | Full access, user management, system settings |
| `editor` | Create/edit/execute analyses, upload data, manage database connections |
| `viewer` | Read-only access to analyses and data; may use saved connections in the Query Runner |

---

## API Authentication, Vault, and Run Data

Only `GET /api/health` is public. Every other `/api/*` endpoint, including execution and deletion routes, requires a valid session, HTTP Basic credentials, or Bearer credentials and returns JSON `401` when unauthenticated. Browser form posts are CSRF-protected; API clients using an `Authorization` header are exempt from browser CSRF checks. Configure `API_AUTH_TOKEN` only when a shared static Bearer token is needed; database-managed API tokens are also available.

The Vault list returns secret names and descriptions to authenticated users, but decrypted values and all create/update/delete operations require the `admin` role. Experiments and Artifacts APIs are controlled by the `features.experiments` and `features.artifacts` flags in `projectcompass.yaml` and are disabled by default unless enabled in configuration.

Flow containers can use `from compass_sdk import tracker` to send metrics for their current run. The app copies `compass_sdk.py` into the image and injects `COMPASS_API_URL` and `COMPASS_RUN_ID` into each Job. When `API_AUTH_TOKEN` is configured, `COMPASS_API_TOKEN` is injected as well; set `COMPASS_PUBLIC_URL` if the default service name is not reachable from the worker pods.

## Health Check

Built-in healthcheck in the image:
```
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3
    CMD curl -f http://localhost:8080/health || exit 1
```

Check status:
```bash
docker inspect --format='{{.State.Health.Status}}' projectcompass_app
```

---

## Mithril Setup

```bash
# Pull required models (optional — app works without them)
# Configure API keys in .env:
# MITHRIL_KEY_GEMINI=AIza...
# MITHRIL_KEY_OPENAI=sk-...
docker exec ollama ollama pull nomic-embed-text

# List installed models
docker exec ollama ollama list
```

---

## Production Settings

Generate a password hash:
```bash
docker exec projectcompass_app python -c \
  "from werkzeug.security import generate_password_hash; print(generate_password_hash('your-pass'))"
```

Recommended environment:
```yaml
environment:
  - SECRET_KEY=<random-64-char-string>
  - ADMIN_PASSWORD_HASH=<werkzeug-hash>
  - DB_CONNECTIONS_KEY=<stable-fernet-key>
  - DB_CONNECTIONS_MAX_ROWS=100000
  - DATABASE_URL=sqlite:////app/data/projectcompass.db
  - ALLOWED_ORIGINS=https://yourdomain.com
  - FLASK_DEBUG=False
```

---

## Backup

```bash
# Backup data (includes database)
tar -czf backup_$(date +%Y%m%d).tar.gz data/

# Backup Ollama models
docker run --rm -v ollama_data:/data -v $(pwd):/backup \
  alpine tar czf /backup/ollama_models.tar.gz -C /data .
```

**Important:** The SQLite database (`projectcompass.db`) contains users, audit logs, execution history, and comments. Always include it in backups.

---

## Remote Deployment over SSH

`scripts/deploy_to_k0s.sh` copies the repository to a host with SSH and `rsync`, builds the `projectcompass` Compose service there, and checks its health endpoint. The remote host must already have Docker Compose, `curl`, the required infrastructure services, and a configured `.env` file containing a stable `SECRET_KEY`. The script excludes local environment files and never removes remote state.

```bash
export PC_DEPLOY_HOST=compass.example.net
export PC_DEPLOY_USER=operator
export PC_DEPLOY_DIR=/srv/projectcompass
export PC_DEPLOY_SSH_KEY="$HOME/.ssh/deploy_key"
# Optional: PC_DEPLOY_PORT=22 and PC_DEPLOY_APP_PORT=8080
bash scripts/deploy_to_k0s.sh
```

The host key must already be present in `known_hosts`; interactive host-key confirmation is disabled. `PC_DEPLOY_DIR` must be an absolute path. The default application check targets `127.0.0.1:8080` on the remote host.

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Port conflict | Change port mapping in compose file |
| Out of memory | Increase Docker memory to 8GB+ |
| Model download fails | `# Configure API keys in .env:
# MITHRIL_KEY_GEMINI=AIza...
# MITHRIL_KEY_OPENAI=sk-...` manually |
| Permission denied | `sudo chown -R $USER data/` |
| App won't start | Check `docker compose logs projectcompass` |
| Database locked | Stop other processes accessing `projectcompass.db` |
| Lost admin password | Follow the deployment's account recovery process; deleting the database also removes execution history and audit data |
