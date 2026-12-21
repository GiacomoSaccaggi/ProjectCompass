# +----------------------------------------------+
# | ARTIFACT STORE ROUTES                        |
# +----------------------------------------------+
"""Routes for artifact management, datacache, and browse UI."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, send_file, session

from blueprints.auth import require_role
from models import Artifact, CacheEntry, Execution, db, log_action
from utils.artifact_store import create_backend, file_checksum, guess_content_type

artifacts_bp = Blueprint('artifacts', __name__)


def _backend():
    return create_backend(current_app.config)


# ═══════════════════════════════════════════════════════════════════════
#  ARTIFACTS API  —  /api/v1/artifacts/
# ═══════════════════════════════════════════════════════════════════════


@artifacts_bp.route('/api/v1/artifacts/', methods=['POST'])
@artifacts_bp.route('/api/v1/artifacts', methods=['POST'])
def api_upload():
    """Upload an artifact file. Accepts multipart (file field) or JSON (base64)."""
    run_id = request.form.get('run_id') or request.args.get('run_id')
    name = request.form.get('name', '').strip()
    metadata = request.form.get('metadata')

    f = request.files.get('file')
    if f and f.filename:
        name = name or f.filename
        data = f.read()
    else:
        payload = request.get_json(silent=True) or {}
        run_id = run_id or payload.get('run_id')
        name = name or str(payload.get('name', '')).strip()
        import base64
        raw = payload.get('data', '')
        data = base64.b64decode(raw) if raw else b''
        metadata = metadata or payload.get('metadata')

    if not name or not data:
        return jsonify({'error': 'Missing file or name'}), 400

    backend = _backend()
    prefix = f"runs/{run_id}" if run_id else "uploads"
    key = f"{prefix}/{name}"
    storage_path = backend.put(key, data)
    checksum = file_checksum(data)

    art = Artifact(
        execution_id=int(run_id) if run_id else None,
        name=name,
        path=key,
        size_bytes=len(data),
        content_type=guess_content_type(name),
        checksum=checksum,
        metadata_json=json.dumps(metadata) if metadata and not isinstance(metadata, str) else metadata,
    )
    db.session.add(art)
    db.session.commit()
    log_action('upload', 'artifact', name)

    return jsonify({
        'id': art.id, 'name': art.name, 'path': art.path,
        'size_bytes': art.size_bytes, 'checksum': checksum,
    }), 201


@artifacts_bp.route('/api/v1/artifacts/<int:artifact_id>', methods=['GET'])
def api_get(artifact_id: int):
    """Get artifact metadata."""
    art = db.session.get(Artifact, artifact_id)
    if not art:
        return jsonify({'error': 'Artifact not found'}), 404
    return jsonify({
        'id': art.id, 'name': art.name, 'path': art.path,
        'size_bytes': art.size_bytes, 'content_type': art.content_type,
        'checksum': art.checksum, 'execution_id': art.execution_id,
        'created_at': art.created_at.isoformat() if art.created_at else None,
    })


@artifacts_bp.route('/api/v1/artifacts/<int:artifact_id>/download', methods=['GET'])
def api_download(artifact_id: int):
    """Download artifact content."""
    art = db.session.get(Artifact, artifact_id)
    if not art:
        return jsonify({'error': 'Artifact not found'}), 404
    try:
        data = _backend().get(art.path)
    except Exception as e:
        return jsonify({'error': f'Failed to retrieve artifact: {e}'}), 500
    return send_file(
        io.BytesIO(data), mimetype=art.content_type or 'application/octet-stream',
        as_attachment=True, download_name=art.name,
    )


@artifacts_bp.route('/api/v1/artifacts/<int:artifact_id>', methods=['DELETE'])
def api_delete(artifact_id: int):
    """Delete an artifact."""
    art = db.session.get(Artifact, artifact_id)
    if not art:
        return jsonify({'error': 'Artifact not found'}), 404
    try:
        _backend().delete(art.path)
    except Exception:
        pass
    name = art.name
    db.session.delete(art)
    db.session.commit()
    log_action('delete', 'artifact', name)
    return '', 204


@artifacts_bp.route('/api/v1/runs/<int:run_id>/artifacts', methods=['GET'])
def api_run_artifacts(run_id: int):
    """List artifacts for a specific run."""
    arts = Artifact.query.filter_by(execution_id=run_id).order_by(Artifact.created_at).all()
    return jsonify([{
        'id': a.id, 'name': a.name, 'path': a.path,
        'size_bytes': a.size_bytes, 'content_type': a.content_type,
        'created_at': a.created_at.isoformat() if a.created_at else None,
    } for a in arts])


# ═══════════════════════════════════════════════════════════════════════
#  DATACACHE API  —  /api/v1/cache/
# ═══════════════════════════════════════════════════════════════════════


@artifacts_bp.route('/api/v1/cache/<key>', methods=['PUT', 'POST'])
def api_cache_put(key: str):
    """Store a versioned cache entry. Accepts file upload or raw bytes."""
    f = request.files.get('file')
    if f and f.filename:
        data = f.read()
        name = f.filename
    else:
        data = request.get_data()
        name = key

    if not data:
        return jsonify({'error': 'No data provided'}), 400

    version = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    storage_key = f"cache/{key}/{version}/{name}"
    backend = _backend()
    backend.put(storage_key, data)

    entry = CacheEntry(key=key, version=version, path=storage_key, size_bytes=len(data))
    db.session.add(entry)
    db.session.commit()

    return jsonify({'key': key, 'version': version, 'path': storage_key, 'size_bytes': len(data)}), 201


@artifacts_bp.route('/api/v1/cache/<key>', methods=['GET'])
def api_cache_get(key: str):
    """Get the latest version of a cached entry."""
    entry = CacheEntry.query.filter_by(key=key).order_by(CacheEntry.created_at.desc()).first()
    if not entry:
        return jsonify({'error': f"No cache entry for '{key}'"}), 404
    try:
        data = _backend().get(entry.path)
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    ct = guess_content_type(entry.path)
    return send_file(io.BytesIO(data), mimetype=ct, as_attachment=True, download_name=f"{key}_{entry.version}")


@artifacts_bp.route('/api/v1/cache/<key>/versions', methods=['GET'])
def api_cache_versions(key: str):
    """List all versions of a cache key."""
    entries = CacheEntry.query.filter_by(key=key).order_by(CacheEntry.created_at.desc()).all()
    return jsonify([{
        'version': e.version, 'path': e.path, 'size_bytes': e.size_bytes,
        'created_at': e.created_at.isoformat() if e.created_at else None,
    } for e in entries])


@artifacts_bp.route('/api/v1/cache/<key>', methods=['DELETE'])
def api_cache_delete(key: str):
    """Delete all versions of a cache key."""
    entries = CacheEntry.query.filter_by(key=key).all()
    backend = _backend()
    for e in entries:
        try:
            backend.delete(e.path)
        except Exception:
            pass
        db.session.delete(e)
    db.session.commit()
    return '', 204


# ═══════════════════════════════════════════════════════════════════════
#  UI  —  /artifacts
# ═══════════════════════════════════════════════════════════════════════


@artifacts_bp.route('/artifacts')
def artifacts_index():
    webapp = current_app.config['WEBAPP']
    html_part = webapp.substitute_html(port=webapp.constants['port'], project_folder=webapp.project_folder)

    run_id = request.args.get('run_id', type=int)
    q = Artifact.query
    if run_id:
        q = q.filter_by(execution_id=run_id)
    arts = q.order_by(Artifact.created_at.desc()).limit(200).all()

    return render_template(
        'artifacts.html',
        title=webapp.environments_info['title'],
        top_container=html_part['top_container'],
        sidebar_menu=html_part['sidebar_menu'],
        head=html_part['head'],
        artifacts=arts,
        filter_run_id=run_id,
    )
