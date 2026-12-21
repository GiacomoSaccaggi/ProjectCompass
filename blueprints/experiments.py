# +----------------------------------------------+
# | EXPERIMENT TRACKING ROUTES                   |
# +----------------------------------------------+
"""Routes for experiment management, run metrics/params/tags, model registry, and comparison UI."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import func

from blueprints.auth import require_role
from models import Execution, Experiment, ModelVersion, RunMetric, RunParam, RunTag, db, log_action

experiments_bp = Blueprint('experiments', __name__)


# ═══════════════════════════════════════════════════════════════════════
#  EXPERIMENTS  —  /api/v1/experiments/
# ═══════════════════════════════════════════════════════════════════════


@experiments_bp.route('/api/v1/experiments/', methods=['GET'])
@experiments_bp.route('/api/v1/experiments', methods=['GET'])
def api_list_experiments():
    exps = Experiment.query.order_by(Experiment.created_at.desc()).all()
    result = []
    for e in exps:
        run_count = Execution.query.filter_by(experiment_id=e.id).count()
        result.append({
            'id': e.id, 'name': e.name, 'description': e.description,
            'created_at': e.created_at.isoformat() if e.created_at else None,
            'run_count': run_count,
        })
    return jsonify(result)


@experiments_bp.route('/api/v1/experiments/', methods=['POST'])
@experiments_bp.route('/api/v1/experiments', methods=['POST'])
def api_create_experiment():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'Missing required field: name'}), 400
    existing = Experiment.query.filter_by(name=name).first()
    if existing:
        return jsonify({'id': existing.id, 'name': existing.name})
    exp = Experiment(name=name, description=str(payload.get('description', '')))
    db.session.add(exp)
    db.session.commit()
    log_action('create', 'experiment', name)
    return jsonify({'id': exp.id, 'name': exp.name}), 201


@experiments_bp.route('/api/v1/experiments/<name>', methods=['GET'])
def api_get_experiment(name: str):
    exp = Experiment.query.filter_by(name=name).first()
    if not exp:
        return jsonify({'error': f"Experiment '{name}' not found"}), 404
    runs = Execution.query.filter_by(experiment_id=exp.id).order_by(Execution.started_at.desc()).all()
    return jsonify({
        'id': exp.id, 'name': exp.name, 'description': exp.description,
        'runs': [_format_run_summary(r) for r in runs],
    })


@experiments_bp.route('/api/v1/experiments/<name>', methods=['DELETE'])
def api_delete_experiment(name: str):
    exp = Experiment.query.filter_by(name=name).first()
    if not exp:
        return jsonify({'error': f"Experiment '{name}' not found"}), 404
    Execution.query.filter_by(experiment_id=exp.id).update({'experiment_id': None})
    db.session.delete(exp)
    db.session.commit()
    log_action('delete', 'experiment', name)
    return '', 204


# ═══════════════════════════════════════════════════════════════════════
#  RUN TRACKING  —  /api/v1/runs/<id>/metrics|params|tags
# ═══════════════════════════════════════════════════════════════════════


@experiments_bp.route('/api/v1/runs/<int:run_id>/experiment', methods=['PUT'])
def api_set_run_experiment(run_id: int):
    """Associate a run with an experiment (creates experiment if needed)."""
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    payload = request.get_json(silent=True) or {}
    exp_name = str(payload.get('experiment', '')).strip()
    if not exp_name:
        return jsonify({'error': 'Missing field: experiment'}), 400
    exp = Experiment.query.filter_by(name=exp_name).first()
    if not exp:
        exp = Experiment(name=exp_name)
        db.session.add(exp)
        db.session.flush()
    exe.experiment_id = exp.id
    db.session.commit()
    return jsonify({'run_id': run_id, 'experiment': exp_name, 'experiment_id': exp.id})


@experiments_bp.route('/api/v1/runs/<int:run_id>/metrics', methods=['POST'])
def api_log_metric(run_id: int):
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    payload = request.get_json(silent=True) or {}

    # Support single metric or batch
    items = payload.get('metrics', [payload]) if 'metrics' in payload else [payload]
    logged = 0
    for item in items:
        key = str(item.get('key', '')).strip()
        value = item.get('value')
        if not key or value is None:
            continue
        db.session.add(RunMetric(
            execution_id=run_id, key=key,
            value=float(value), step=int(item.get('step', 0)),
        ))
        logged += 1
    db.session.commit()
    return jsonify({'logged': logged})


@experiments_bp.route('/api/v1/runs/<int:run_id>/metrics', methods=['GET'])
def api_get_metrics(run_id: int):
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    metrics = RunMetric.query.filter_by(execution_id=run_id).order_by(RunMetric.step).all()
    result: dict[str, list] = {}
    for m in metrics:
        result.setdefault(m.key, []).append({'value': m.value, 'step': m.step})
    return jsonify(result)


@experiments_bp.route('/api/v1/runs/<int:run_id>/params', methods=['POST'])
def api_log_param(run_id: int):
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    payload = request.get_json(silent=True) or {}
    items = payload.get('params', [payload]) if 'params' in payload else [payload]
    logged = 0
    for item in items:
        key = str(item.get('key', '')).strip()
        value = str(item.get('value', ''))
        if not key:
            continue
        existing = RunParam.query.filter_by(execution_id=run_id, key=key).first()
        if existing:
            existing.value = value
        else:
            db.session.add(RunParam(execution_id=run_id, key=key, value=value))
        logged += 1
    db.session.commit()
    return jsonify({'logged': logged})


@experiments_bp.route('/api/v1/runs/<int:run_id>/params', methods=['GET'])
def api_get_params(run_id: int):
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    params = RunParam.query.filter_by(execution_id=run_id).all()
    return jsonify({p.key: p.value for p in params})


@experiments_bp.route('/api/v1/runs/<int:run_id>/tags', methods=['POST', 'PUT'])
def api_set_tag(run_id: int):
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    payload = request.get_json(silent=True) or {}
    key = str(payload.get('key', '')).strip()
    value = str(payload.get('value', ''))
    if not key:
        return jsonify({'error': 'Missing field: key'}), 400
    existing = RunTag.query.filter_by(execution_id=run_id, key=key).first()
    if existing:
        existing.value = value
    else:
        db.session.add(RunTag(execution_id=run_id, key=key, value=value))
    db.session.commit()
    return jsonify({'key': key, 'value': value})


@experiments_bp.route('/api/v1/runs/<int:run_id>/tags', methods=['GET'])
def api_get_tags(run_id: int):
    exe = db.session.get(Execution, run_id)
    if not exe:
        return jsonify({'error': 'Run not found'}), 404
    tags = RunTag.query.filter_by(execution_id=run_id).all()
    return jsonify({t.key: t.value for t in tags})


# ═══════════════════════════════════════════════════════════════════════
#  MODEL REGISTRY  —  /api/v1/models/
# ═══════════════════════════════════════════════════════════════════════


@experiments_bp.route('/api/v1/models/', methods=['POST'])
@experiments_bp.route('/api/v1/models', methods=['POST'])
def api_register_model():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'Missing field: name'}), 400

    max_ver = db.session.query(func.max(ModelVersion.version)).filter_by(name=name).scalar() or 0
    mv = ModelVersion(
        name=name,
        version=max_ver + 1,
        execution_id=payload.get('run_id') or payload.get('execution_id'),
        artifact_path=str(payload.get('artifact_path', '')),
        stage=str(payload.get('stage', 'none')),
        description=str(payload.get('description', '')),
    )
    db.session.add(mv)
    db.session.commit()
    log_action('register', 'model', f'{name} v{mv.version}')
    return jsonify({'name': name, 'version': mv.version, 'id': mv.id}), 201


@experiments_bp.route('/api/v1/models/<name>/versions', methods=['GET'])
def api_model_versions(name: str):
    stage = request.args.get('stage')
    q = ModelVersion.query.filter_by(name=name)
    if stage:
        q = q.filter_by(stage=stage)
    versions = q.order_by(ModelVersion.version.desc()).all()
    return jsonify([{
        'id': v.id, 'version': v.version, 'stage': v.stage,
        'execution_id': v.execution_id, 'artifact_path': v.artifact_path,
        'description': v.description,
        'created_at': v.created_at.isoformat() if v.created_at else None,
    } for v in versions])


@experiments_bp.route('/api/v1/models/<name>/versions/<int:version>/stage', methods=['PUT'])
def api_set_model_stage(name: str, version: int):
    mv = ModelVersion.query.filter_by(name=name, version=version).first()
    if not mv:
        return jsonify({'error': f"Model '{name}' v{version} not found"}), 404
    payload = request.get_json(silent=True) or {}
    stage = str(payload.get('stage', 'none'))
    if stage not in ('none', 'staging', 'production', 'archived'):
        return jsonify({'error': 'Invalid stage'}), 400
    mv.stage = stage
    db.session.commit()
    log_action('promote', 'model', f'{name} v{version} → {stage}')
    return jsonify({'name': name, 'version': version, 'stage': stage})


@experiments_bp.route('/api/v1/models/', methods=['GET'])
@experiments_bp.route('/api/v1/models', methods=['GET'])
def api_list_models():
    names = db.session.query(ModelVersion.name, func.count(ModelVersion.id), func.max(ModelVersion.version))\
        .group_by(ModelVersion.name).all()
    return jsonify([{'name': n, 'total_versions': c, 'latest_version': v} for n, c, v in names])


# ═══════════════════════════════════════════════════════════════════════
#  UI  —  /experiments
# ═══════════════════════════════════════════════════════════════════════


@experiments_bp.route('/experiments')
def experiments_index():
    webapp = current_app.config['WEBAPP']
    html_part = webapp.substitute_html(port=webapp.constants['port'], project_folder=webapp.project_folder)
    exps = Experiment.query.order_by(Experiment.created_at.desc()).all()
    exp_data = []
    for e in exps:
        runs = Execution.query.filter_by(experiment_id=e.id).order_by(Execution.started_at.desc()).all()
        exp_data.append({'experiment': e, 'runs': runs, 'run_count': len(runs)})
    return render_template(
        'experiments.html',
        title=webapp.environments_info['title'],
        top_container=html_part['top_container'],
        sidebar_menu=html_part['sidebar_menu'],
        head=html_part['head'],
        experiments=exp_data,
    )


@experiments_bp.route('/experiments/<name>')
def experiment_detail(name: str):
    exp = Experiment.query.filter_by(name=name).first_or_404()
    webapp = current_app.config['WEBAPP']
    html_part = webapp.substitute_html(port=webapp.constants['port'], project_folder=webapp.project_folder)
    runs = Execution.query.filter_by(experiment_id=exp.id).order_by(Execution.started_at.desc()).all()

    # Build comparison table: for each run, get latest value of each metric + all params
    all_metric_keys: set[str] = set()
    all_param_keys: set[str] = set()
    run_data = []
    for r in runs:
        metrics_raw = RunMetric.query.filter_by(execution_id=r.id).all()
        params_raw = RunParam.query.filter_by(execution_id=r.id).all()
        # Latest metric value per key
        metrics: dict[str, float] = {}
        for m in metrics_raw:
            if m.key not in metrics or m.step >= metrics.get(f'_step_{m.key}', -1):
                metrics[m.key] = m.value
                metrics[f'_step_{m.key}'] = m.step
        metrics = {k: v for k, v in metrics.items() if not k.startswith('_step_')}
        params = {p.key: p.value for p in params_raw}
        all_metric_keys.update(metrics.keys())
        all_param_keys.update(params.keys())
        run_data.append({'run': r, 'metrics': metrics, 'params': params})

    return render_template(
        'experiment_detail.html',
        title=webapp.environments_info['title'],
        top_container=html_part['top_container'],
        sidebar_menu=html_part['sidebar_menu'],
        head=html_part['head'],
        experiment=exp,
        runs=run_data,
        metric_keys=sorted(all_metric_keys),
        param_keys=sorted(all_param_keys),
    )


@experiments_bp.route('/experiments/create', methods=['POST'])
@require_role('admin', 'editor')
def create_experiment_ui():
    name = request.form.get('name', '').strip()
    description = request.form.get('description', '').strip()
    if name:
        if not Experiment.query.filter_by(name=name).first():
            db.session.add(Experiment(name=name, description=description))
            db.session.commit()
            log_action('create', 'experiment', name)
    return redirect(url_for('experiments.experiments_index'))


@experiments_bp.route('/experiments/<name>/delete', methods=['POST'])
@require_role('admin', 'editor')
def delete_experiment_ui(name: str):
    exp = Experiment.query.filter_by(name=name).first()
    if exp:
        Execution.query.filter_by(experiment_id=exp.id).update({'experiment_id': None})
        db.session.delete(exp)
        db.session.commit()
        log_action('delete', 'experiment', name)
    return redirect(url_for('experiments.experiments_index'))


# ═══════════════════════════════════════════════════════════════════════
#  UI  —  /models
# ═══════════════════════════════════════════════════════════════════════


@experiments_bp.route('/models')
def models_index():
    webapp = current_app.config['WEBAPP']
    html_part = webapp.substitute_html(port=webapp.constants['port'], project_folder=webapp.project_folder)
    names = db.session.query(
        ModelVersion.name, func.count(ModelVersion.id), func.max(ModelVersion.version),
    ).group_by(ModelVersion.name).all()
    models = []
    for n, count, latest_v in names:
        latest = ModelVersion.query.filter_by(name=n, version=latest_v).first()
        prod = ModelVersion.query.filter_by(name=n, stage='production').first()
        models.append({'name': n, 'count': count, 'latest': latest, 'production': prod})
    return render_template(
        'models.html',
        title=webapp.environments_info['title'],
        top_container=html_part['top_container'],
        sidebar_menu=html_part['sidebar_menu'],
        head=html_part['head'],
        models=models,
    )


# ─── Helpers ───

def _format_run_summary(exe: Execution) -> dict:
    return {
        'id': exe.id,
        'flow_name': exe.analysis_name,
        'status': exe.status,
        'started_at': exe.started_at.isoformat() if exe.started_at else None,
        'finished_at': exe.finished_at.isoformat() if exe.finished_at else None,
        'exit_code': exe.exit_code,
    }
