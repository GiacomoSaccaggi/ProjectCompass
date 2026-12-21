#!/usr/bin/env bash
# Deploy the application to a remote host that already has Docker Compose.
# Required: PC_DEPLOY_HOST, PC_DEPLOY_USER, PC_DEPLOY_DIR, PC_DEPLOY_SSH_KEY.

set -euo pipefail

required_variables=(PC_DEPLOY_HOST PC_DEPLOY_USER PC_DEPLOY_DIR PC_DEPLOY_SSH_KEY)
for variable in "${required_variables[@]}"; do
    if [[ -z "${!variable:-}" ]]; then
        printf 'Required environment variable is missing: %s\n' "$variable" >&2
        exit 2
    fi
done

if [[ ! "$PC_DEPLOY_HOST" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    printf 'PC_DEPLOY_HOST must be a host name or address without shell metacharacters.\n' >&2
    exit 2
fi
if [[ ! "$PC_DEPLOY_USER" =~ ^[A-Za-z_][A-Za-z0-9_.-]*$ ]]; then
    printf 'PC_DEPLOY_USER must be a valid SSH username.\n' >&2
    exit 2
fi
if [[ ! "$PC_DEPLOY_DIR" =~ ^/[A-Za-z0-9._/-]+$ || "$PC_DEPLOY_DIR" == *'..'* ]]; then
    printf 'PC_DEPLOY_DIR must be an absolute path without shell metacharacters or parent segments.\n' >&2
    exit 2
fi
if [[ ! -r "$PC_DEPLOY_SSH_KEY" ]]; then
    printf 'SSH key is not readable: %s\n' "$PC_DEPLOY_SSH_KEY" >&2
    exit 2
fi
if ! command -v rsync >/dev/null 2>&1; then
    printf 'rsync is required on the local machine.\n' >&2
    exit 2
fi

PC_DEPLOY_PORT="${PC_DEPLOY_PORT:-22}"
PC_DEPLOY_APP_PORT="${PC_DEPLOY_APP_PORT:-8080}"
if [[ ! "$PC_DEPLOY_PORT" =~ ^[0-9]+$ || ! "$PC_DEPLOY_APP_PORT" =~ ^[0-9]+$ ]]; then
    printf 'PC_DEPLOY_PORT and PC_DEPLOY_APP_PORT must be numeric.\n' >&2
    exit 2
fi

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
remote_target="${PC_DEPLOY_USER}@${PC_DEPLOY_HOST}"
ssh_options=(
    -i "$PC_DEPLOY_SSH_KEY"
    -p "$PC_DEPLOY_PORT"
    -o BatchMode=yes
    -o StrictHostKeyChecking=yes
)
printf -v remote_dir_quoted '%q' "$PC_DEPLOY_DIR"
printf -v rsync_ssh 'ssh -i %q -p %q -o BatchMode=yes -o StrictHostKeyChecking=yes' \
    "$PC_DEPLOY_SSH_KEY" "$PC_DEPLOY_PORT"

ssh "${ssh_options[@]}" "$remote_target" "mkdir -p $remote_dir_quoted"
rsync --archive --compress --rsh="$rsync_ssh" \
    --exclude='.git/' \
    --exclude='.venv/' \
    --exclude='__pycache__/' \
    --exclude='.pytest_cache/' \
    --exclude='.ruff_cache/' \
    --exclude='.junie/' \
    --exclude='tmp/' \
    --exclude='log/' \
    --exclude='logs/' \
    --exclude='tests/' \
    --exclude='*.db' \
    --exclude='*.sqlite*' \
    --exclude='.env' \
    --exclude='.env.*' \
    "$project_dir/" "$remote_target:$PC_DEPLOY_DIR/"

printf -v deploy_command \
    'cd %q && docker compose -f docker-compose.yml up -d --build projectcompass && curl --fail --silent --show-error --retry 10 --retry-delay 2 --retry-connrefused http://127.0.0.1:%q/health' \
    "$PC_DEPLOY_DIR" "$PC_DEPLOY_APP_PORT"
ssh "${ssh_options[@]}" "$remote_target" "$deploy_command"
printf 'Deployment completed on %s.\n' "$remote_target"
