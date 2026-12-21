# +----------------------------------------------+
# | SECRET VAULT AUTHORIZATION TESTS             |
# +----------------------------------------------+
"""Regression tests for secret-value access and vault write authorization."""

from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from models import VaultSecret, db
from utils.credential_vault import CredentialVault


@pytest.fixture(autouse=True)
def _enable_vault_feature(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable the optional vault routes for the duration of these tests."""
    monkeypatch.setenv('PC_FEATURES__VAULT', 'true')


def _authenticate(client: FlaskClient, role: str) -> None:
    """Set an authenticated session for a test role."""
    with client.session_transaction() as session:
        session['authenticated'] = True
        session['username'] = f'{role}-user'
        session['role'] = role


def _store_secret(app: Flask, tmp_path: Path, name: str = 'private-key') -> None:
    """Store a secret encrypted with the same key used by the vault routes."""
    app.config['DATA_DIR'] = str(tmp_path)
    vault = CredentialVault(
        app.config.get('DB_CONNECTIONS_KEY'),
        tmp_path / 'tmp' / '.db_connections.key',
    )
    with app.app_context():
        db.session.add(VaultSecret(
            name=name,
            description='Deployment credential',
            value_encrypted=vault.encrypt('sensitive-value'),
        ))
        db.session.commit()


def test_secret_list_exposes_metadata_only(app, unauth_client: FlaskClient, tmp_path: Path) -> None:
    """Return secret names and descriptions without exposing stored values."""
    _authenticate(unauth_client, 'viewer')
    _store_secret(app, tmp_path)

    response = unauth_client.get('/vault/api/v1/secrets')

    assert response.status_code == 200
    assert response.get_json() == [{
        'name': 'private-key',
        'description': 'Deployment credential',
    }]
    assert b'sensitive-value' not in response.data


def test_viewer_cannot_read_decrypted_secret(app, unauth_client: FlaskClient, tmp_path: Path) -> None:
    """Restrict decrypted secret values to administrators."""
    _authenticate(unauth_client, 'viewer')
    _store_secret(app, tmp_path)

    response = unauth_client.get('/vault/api/v1/secrets/private-key')

    assert response.status_code == 403
    assert response.is_json


def test_admin_can_read_decrypted_secret(app, unauth_client: FlaskClient, tmp_path: Path) -> None:
    """Allow administrators to retrieve a decrypted value."""
    _authenticate(unauth_client, 'admin')
    _store_secret(app, tmp_path)

    response = unauth_client.get('/vault/api/v1/secrets/private-key')

    assert response.status_code == 200
    assert response.get_json()['value'] == 'sensitive-value'


def test_viewer_cannot_create_update_or_delete_secrets(
    app: Flask, unauth_client: FlaskClient, tmp_path: Path,
) -> None:
    """Deny viewer writes to every secret API method."""
    _authenticate(unauth_client, 'viewer')
    _store_secret(app, tmp_path)

    put_response = unauth_client.put(
        '/vault/api/v1/secrets/new-key',
        json={'value': 'new-value'},
    )
    update_response = unauth_client.put(
        '/vault/api/v1/secrets/private-key',
        json={'value': 'changed-value'},
    )
    delete_response = unauth_client.delete('/vault/api/v1/secrets/private-key')

    assert put_response.status_code == 403
    assert update_response.status_code == 403
    assert delete_response.status_code == 403


def test_admin_can_create_update_and_delete_secrets(
    app: Flask, unauth_client: FlaskClient, tmp_path: Path,
) -> None:
    """Allow administrators to manage secret lifecycle through the API."""
    _authenticate(unauth_client, 'admin')
    _store_secret(app, tmp_path)

    create_response = unauth_client.put(
        '/vault/api/v1/secrets/new-key',
        json={'description': 'New credential', 'value': 'new-value'},
    )
    update_response = unauth_client.put(
        '/vault/api/v1/secrets/private-key',
        json={'description': 'Updated credential', 'value': 'changed-value'},
    )
    delete_response = unauth_client.delete('/vault/api/v1/secrets/private-key')

    assert create_response.status_code == 200
    assert update_response.status_code == 200
    assert delete_response.status_code == 204


def test_editor_cannot_write_secrets_from_ui(app, unauth_client: FlaskClient, tmp_path: Path) -> None:
    """Restrict vault UI writes to administrators as well as API writes."""
    _authenticate(unauth_client, 'editor')
    _store_secret(app, tmp_path)

    response = unauth_client.post(
        '/vault/save',
        data={'name': 'new-key', 'description': '', 'value': 'new-value'},
    )

    assert response.status_code == 302
    assert not VaultSecret.query.filter_by(name='new-key').first()


def test_anonymous_vault_api_access_returns_json_401(unauth_client: FlaskClient) -> None:
    """Require authentication for vault API routes before role checks run."""
    response = unauth_client.get('/vault/api/v1/secrets/private-key')

    assert response.status_code == 401
    assert response.is_json
