# +----------------------------------------------+
# | SECRET VAULT ROUTES                          |
# +----------------------------------------------+
"""Routes for encrypted secret management — API and UI."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for

from blueprints.auth import require_role
from models import VaultSecret, db, log_action
from utils.credential_vault import CredentialVault

vault_bp = Blueprint('vault', __name__, url_prefix='/vault')


def _vault() -> CredentialVault:
    """Reuse the same Fernet key as the database connection vault."""
    data_dir = Path(str(current_app.config['DATA_DIR']))
    return CredentialVault(
        current_app.config.get('DB_CONNECTIONS_KEY'),
        data_dir / 'tmp' / '.db_connections.key',
    )


# ═══════════════════════════════════════════════════════════════════════
#  REST API  —  /api/v1/secrets/
# ═══════════════════════════════════════════════════════════════════════


@vault_bp.route('/api/v1/secrets/', methods=['GET'])
@vault_bp.route('/api/v1/secrets', methods=['GET'])
def api_list():
    """List all secrets (name and description only, no values)."""
    secrets = VaultSecret.query.order_by(VaultSecret.name).all()
    return jsonify([{'name': s.name, 'description': s.description} for s in secrets])


@vault_bp.route('/api/v1/secrets/<name>', methods=['GET'])
@require_role('admin')
def api_get(name: str):
    """Get a secret by name with decrypted, JSON-parsed value."""
    secret = VaultSecret.query.filter_by(name=name).first()
    if secret is None:
        return jsonify({'error': f"Secret '{name}' not found"}), 404
    try:
        value = json.loads(_vault().decrypt(secret.value_encrypted))
    except Exception:
        value = _vault().decrypt(secret.value_encrypted)
    return jsonify({'name': secret.name, 'description': secret.description, 'value': value})


@vault_bp.route('/api/v1/secrets/<name>', methods=['PUT'])
@require_role('admin')
def api_put(name: str):
    """Create or update a secret."""
    payload = request.get_json(silent=True) or {}
    description = str(payload.get('description', ''))
    raw_value = payload.get('value')
    if raw_value is None:
        return jsonify({'error': 'Missing required field: value'}), 400

    serialized = json.dumps(raw_value) if not isinstance(raw_value, str) else raw_value
    encrypted = _vault().encrypt(serialized)

    secret = VaultSecret.query.filter_by(name=name).first()
    if secret:
        secret.value_encrypted = encrypted
        secret.description = description
    else:
        secret = VaultSecret(
            name=name,
            description=description,
            value_encrypted=encrypted,
            created_by=session.get('user_id'),
        )
        db.session.add(secret)
    db.session.commit()
    log_action('save', 'vault_secret', name)
    return jsonify({'name': secret.name, 'description': secret.description})


@vault_bp.route('/api/v1/secrets/<name>', methods=['DELETE'])
@require_role('admin')
def api_delete(name: str):
    """Delete a secret."""
    secret = VaultSecret.query.filter_by(name=name).first()
    if secret is None:
        return jsonify({'error': f"Secret '{name}' not found"}), 404
    db.session.delete(secret)
    db.session.commit()
    log_action('delete', 'vault_secret', name)
    return '', 204


# ═══════════════════════════════════════════════════════════════════════
#  UI  —  /vault
# ═══════════════════════════════════════════════════════════════════════


@vault_bp.route('/')
@require_role('admin', 'editor')
def index():
    """Secret vault management page."""
    webapp = current_app.config['WEBAPP']
    html_part = webapp.substitute_html(port=webapp.constants['port'], project_folder=webapp.project_folder)
    secrets = VaultSecret.query.order_by(VaultSecret.name).all()
    return render_template(
        'vault.html',
        title=webapp.environments_info['title'],
        top_container=html_part['top_container'],
        sidebar_menu=html_part['sidebar_menu'],
        head=html_part['head'],
        project_folder=webapp.project_folder,
        secrets=secrets,
    )


@vault_bp.route('/save', methods=['POST'])
@require_role('admin')
def save():
    """Create or update a secret from the UI form."""
    name = request.form.get('name', '').strip()
    description = request.form.get('description', '').strip()
    value = request.form.get('value', '')

    if not name:
        return redirect(url_for('vault.index'))

    encrypted = _vault().encrypt(value)
    secret = VaultSecret.query.filter_by(name=name).first()
    if secret:
        secret.value_encrypted = encrypted
        secret.description = description
    else:
        secret = VaultSecret(
            name=name,
            description=description,
            value_encrypted=encrypted,
            created_by=session.get('user_id'),
        )
        db.session.add(secret)
    db.session.commit()
    log_action('save', 'vault_secret', name)
    return redirect(url_for('vault.index'))


@vault_bp.route('/delete/<name>', methods=['POST'])
@require_role('admin')
def delete(name: str):
    """Delete a secret from the UI."""
    secret = VaultSecret.query.filter_by(name=name).first()
    if secret:
        db.session.delete(secret)
        db.session.commit()
        log_action('delete', 'vault_secret', name)
    return redirect(url_for('vault.index'))
