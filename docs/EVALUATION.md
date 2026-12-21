# End-to-End Evaluation

**Assessment date:** 2026-12-21  
**Scope:** Self-contained installation and deployment, API and Vault access control, Flow SDK wiring, and generic k0s worker provisioning.

## Summary

The critical security and standalone-coherence findings identified in the audit have been addressed. The application now requires authentication across the API surface except for `/api/health`, protects browser form submissions with CSRF, restricts decrypted Vault values and mutations to administrators, and aligns container/CI dependency resolution on `pyproject.toml` plus `uv.lock`.

Worker provisioning is extensible through an operator-supplied `WorkerProvider` class selected by YAML. The repository includes a commented skeleton and an SSH example for existing hosts; it intentionally does not ship infrastructure SDK integrations or create cloud machines. The deployment script uses required SSH/rsync settings instead of account-specific constants.

## Findings and final status

| Finding | Initial severity | Final status | Evidence / remaining limitation |
|---|---|---|---|
| Unauthenticated `/api/*` data and execution routes | Critical | **Resolved** | `require_login` authenticates API routes and returns JSON `401`; `/api/health` remains public. API authentication tests cover anonymous, Basic, Bearer, and health requests. |
| Vault returned decrypted secrets to non-admin users | Critical | **Resolved** | Secret-value GET and secret PUT/DELETE routes require `admin`; UI write routes are admin-only. The list returns metadata only. |
| CSRF configuration was not enforced | High | **Resolved** | `CSRFProtect` is initialized. HTML forms, HTMX and browser `fetch` receive the CSRF token; requests carrying Basic/Bearer `Authorization` headers are exempt. |
| Session key could vary across production workers | High | **Mitigated** | Production warns when the key is generated per process; production Compose requires an explicit stable `SECRET_KEY`. Direct non-Compose production deployments must configure one themselves. |
| Docker and CI used inconsistent dependency inputs | High | **Resolved** | Docker and CI use frozen `uv.lock` installs. `requirements.txt` is exported for compatibility, not maintained as a separate source. The Docker build includes `chromadb`, the object-storage SDK, and `compass_sdk.py`. |
| Flow SDK lacked runtime URL, run ID, or token wiring | High | **Resolved** | Jobs receive `COMPASS_API_URL`, `COMPASS_RUN_ID`, and optional `COMPASS_API_TOKEN`; the URL defaults to the internal service name and can be overridden with `COMPASS_PUBLIC_URL`. SDK requests and the Job manifest are tested. |
| Health endpoint reported an incorrect version | Medium | **Resolved** | `/health` and `/api/health` use installed distribution metadata, with a `pyproject.toml` fallback. |
| Vault, Experiments, Artifacts, and SDK lacked coverage/docs | Medium | **Resolved** | Added API integration and SDK tests plus user documentation for the feature routes and flow metrics. Optional feature gates remain operator-controlled. |
| Worker provider factory accepted only built-in providers | Medium | **Resolved** | `workers.provider: python` imports and validates `module:Class`; options and Kubernetes callbacks are passed to the subclass. Invalid imports and non-subclasses raise `WorkerProviderError`. |
| No reusable worker provider examples | Medium | **Resolved** | Added a `NotImplementedError` skeleton and a mocked-test SSH provider example for pre-existing Linux hosts. No cloud-specific SDK implementation is included. |
| Deployment script contained fixed account and machine values | High | **Resolved** | `scripts/deploy_to_k0s.sh` now requires `PC_DEPLOY_HOST`, `PC_DEPLOY_USER`, `PC_DEPLOY_DIR`, and `PC_DEPLOY_SSH_KEY`, and uses SSH/rsync without deleting remote state. |
| Legacy XOR helper used a static key | Medium | **Resolved** | `encrypt_and_compress` and `decrypt_and_decompress` were unused outside their tests and have been removed. Vault encryption continues to use the credential vault's Fernet key. |
| Large legacy Kubernetes utility module | Low | **Open** | `utils/k8s_utils.py` remains a large mixed-responsibility module; it was changed only for the Job environment wiring required by this scope. |

## Security and operations notes

- The static `API_AUTH_TOKEN` is a shared credential with administrative access. Store it as a secret, limit its distribution, rotate it, and do not expose it in logs or source control. It is injected into flow Jobs only when configured.
- The custom provider `class_path` executes Python in the application process. Treat the settings file and provider code as trusted operator input.
- The SSH example assumes the hosts, operating system, SSH access, sudo policy, k0s binary, and token file are already prepared. The operator owns machine creation, token transfer, firewall rules, and host-key verification.
- The project can run with optional components disabled, but this evaluation does not claim that every optional feature has no external prerequisites. For example, Kubernetes execution needs a reachable cluster; external artifact storage needs its configured service.
- Production deployments must persist `DATA_DIR` and use a stable database-credential encryption key. Back up these values together with the database.

## Verification

Validation completed on 2026-12-21:

- `uv run ruff check .`: passed with no findings.
- `uv lock --check`: passed; `requirements.txt` was regenerated from the lockfile.
- Focused security, feature, SDK and provider tests: `53 passed`.
- Full suite: `438 passed, 2 deselected`; 288 existing deprecation warnings remain, primarily `datetime.utcnow()` and legacy SQLAlchemy query APIs.
- Docker image build: passed. A container smoke check imported `chromadb`, the object-storage SDK and `compass_sdk`, and `/health` returned version `2.7.3`.
- Both Compose files passed configuration validation with an empty environment file and explicit test values. The local environment file was not inspected or changed; hashes containing `$` should be single-quoted in Compose `.env` files.