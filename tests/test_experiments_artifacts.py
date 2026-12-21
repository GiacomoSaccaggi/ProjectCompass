# +----------------------------------------------+
# | EXPERIMENT AND ARTIFACT API TESTS            |
# +----------------------------------------------+
"""Verify the experiment and artifact APIs with the local storage backend."""

import base64
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient


@pytest.fixture(autouse=True)
def _enable_experiment_and_artifact_features(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable the optional endpoints and keep artifact writes local in tests."""
    monkeypatch.setenv('PC_FEATURES__EXPERIMENTS', 'true')
    monkeypatch.setenv('PC_FEATURES__ARTIFACTS', 'true')
    for key in ('PC_S3_ENDPOINT', 'PC_S3_ACCESS_KEY', 'PC_S3_SECRET_KEY'):
        monkeypatch.delenv(key, raising=False)


def test_experiment_api_creates_and_lists_experiments(client: FlaskClient) -> None:
    """Create an experiment and make it visible through the list endpoint."""
    create_response = client.post(
        '/api/v1/experiments/',
        json={'name': 'quality-check', 'description': 'Test experiment'},
    )
    list_response = client.get('/api/v1/experiments/')

    assert create_response.status_code == 201
    assert create_response.get_json()['name'] == 'quality-check'
    assert list_response.status_code == 200
    assert any(item['name'] == 'quality-check' for item in list_response.get_json())


def test_artifact_api_uploads_downloads_and_deletes_local_file(
    app: Flask,
    client: FlaskClient,
    tmp_path: Path,
) -> None:
    """Persist artifact bytes locally and support metadata, download and deletion."""
    app.config['DATA_DIR'] = str(tmp_path)
    payload = b'accuracy,0.98\n'
    upload_response = client.post(
        '/api/v1/artifacts/',
        json={
            'name': 'metrics.csv',
            'data': base64.b64encode(payload).decode('ascii'),
            'metadata': {'source': 'flow'},
        },
    )
    assert upload_response.status_code == 201
    artifact_id = upload_response.get_json()['id']

    metadata_response = client.get(f'/api/v1/artifacts/{artifact_id}')
    download_response = client.get(f'/api/v1/artifacts/{artifact_id}/download')
    delete_response = client.delete(f'/api/v1/artifacts/{artifact_id}')

    assert metadata_response.status_code == 200
    assert metadata_response.get_json()['name'] == 'metrics.csv'
    assert download_response.status_code == 200
    assert download_response.data == payload
    assert delete_response.status_code == 204
