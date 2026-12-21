# +----------------------------------------------+
# | API AUTHENTICATION AND CSRF TESTS            |
# +----------------------------------------------+
"""Regression tests for API authentication and browser CSRF protection."""

import base64
import logging
import os

from flask.testing import FlaskClient
from werkzeug.security import generate_password_hash


def test_unauthenticated_api_requests_return_json_401(unauth_client: FlaskClient) -> None:
    """Reject unauthenticated API reads and mutations before endpoint dispatch."""
    responses = (
        unauth_client.get('/api/analyses'),
        unauth_client.delete('/api/v1/cache/missing'),
    )

    for response in responses:
        assert response.status_code == 401
        assert response.is_json
        assert response.get_json()['error'] == 'Unauthorized'


def test_api_health_remains_public(unauth_client: FlaskClient) -> None:
    """Allow the health check without an authenticated session."""
    response = unauth_client.get('/api/health')

    assert response.status_code == 200
    assert response.get_json()['status'] == 'ok'


def test_valid_basic_credentials_can_access_api(app, unauth_client: FlaskClient) -> None:
    """Continue to accept Basic credentials after API authentication is enforced."""
    from models import User, db

    with app.app_context():
        db.session.add(User(
            username='basic-user',
            password_hash=generate_password_hash('basic-password'),
            role='editor',
        ))
        db.session.commit()

    encoded_credentials = base64.b64encode(b'basic-user:basic-password').decode('ascii')
    response = unauth_client.get(
        '/api/analyses',
        headers={'Authorization': f'Basic {encoded_credentials}'},
    )

    assert response.status_code == 200


def test_invalid_bearer_token_returns_json_401(unauth_client: FlaskClient) -> None:
    """Reject invalid Bearer credentials with an API-friendly response."""
    response = unauth_client.get(
        '/api/analyses',
        headers={'Authorization': 'Bearer invalid-token'},
    )

    assert response.status_code == 401
    assert response.is_json


def test_browser_form_post_requires_csrf_token(app, unauth_client: FlaskClient) -> None:
    """Protect HTML form posts when CSRF validation is enabled."""
    app.config['WTF_CSRF_ENABLED'] = True

    response = unauth_client.post('/login/', data={'uname': 'admin', 'psw': 'invalid'})

    assert response.status_code == 400


def test_session_authenticated_api_post_requires_csrf_token(app, client: FlaskClient) -> None:
    """Keep session-authenticated API mutations subject to CSRF validation."""
    app.config['WTF_CSRF_ENABLED'] = True

    response = client.post('/api/tokens', json={'name': 'csrf-check'})

    assert response.status_code == 400


def test_authorization_header_is_exempt_from_csrf(app, unauth_client: FlaskClient) -> None:
    """Permit API clients using the Authorization header without browser CSRF tokens."""
    app.config['WTF_CSRF_ENABLED'] = True
    app.config['API_AUTH_TOKEN'] = 'valid-api-token'

    response = unauth_client.post(
        '/api/tokens',
        json={'name': 'header-authenticated'},
        headers={'Authorization': 'Bearer valid-api-token'},
    )

    assert response.status_code == 200


def test_common_ui_header_sends_csrf_tokens(app, client: FlaskClient) -> None:
    """Expose CSRF protection to forms, HTMX and browser fetch requests."""
    app.config['WTF_CSRF_ENABLED'] = True

    response = client.get('/')

    assert response.status_code == 200
    assert b'name="csrf-token"' in response.data
    assert b'htmx:configRequest' in response.data
    assert b'X-CSRFToken' in response.data


def test_setup_form_renders_csrf_token(unauth_client: FlaskClient) -> None:
    """Include a token in the standalone setup wizard form."""
    response = unauth_client.get('/setup')

    assert response.status_code == 200
    assert b'name="csrf_token"' in response.data


def test_production_warns_when_secret_key_is_ephemeral(monkeypatch, caplog, tmp_path) -> None:
    """Warn operators when a production process uses a generated session key."""
    from app import create_app
    from config import Config

    monkeypatch.setenv('FLASK_ENV', 'production')
    monkeypatch.delenv('SECRET_KEY', raising=False)

    class ProductionConfig(Config):
        TESTING = True
        DATA_DIR = str(tmp_path)
        PC_CONFIG_FILE = os.devnull
        SCHEDULER_LOCK_FILE = str(tmp_path / 'scheduler.lock')
        SECRET_KEY_IS_EPHEMERAL = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'

    with caplog.at_level(logging.WARNING):
        create_app(ProductionConfig)

    assert 'SECRET_KEY is generated per process' in caplog.text
