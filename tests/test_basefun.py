"""Tests for ProjectCompass task helpers."""


def test_create_task_config_basic():
    """Test create_task_config returns correct structure."""
    from basefun import ProjectCompass

    cfg = ProjectCompass.create_task_config(
        task_id='my_task',
        task_version='1_0_0',
    )

    assert cfg['task_id'] == 'my_task'
    assert cfg['task_version'] == '1_0_0'
    assert cfg['configuration'] == {}


def test_create_task_config_with_inputs():
    """Test create_task_config with input_params kwargs."""
    from basefun import ProjectCompass

    params = {
        'region': 'EU',
        'start_date': '2026-01-01',
        'end_date': '2026-01-31',
        'debug_mode': True,
    }

    cfg = ProjectCompass.create_task_config(
        task_id='etl_pipeline',
        task_version='2_3_4',
        input_params=params,
    )

    assert cfg['task_id'] == 'etl_pipeline'
    assert cfg['task_version'] == '2_3_4'
    assert cfg['configuration']['region'] == 'EU'
    assert cfg['configuration']['start_date'] == '2026-01-01'
    assert cfg['configuration']['end_date'] == '2026-01-31'
    assert cfg['configuration']['debug_mode'] is True


def test_create_task_config_empty_inputs():
    """Test create_task_config with empty input_params."""
    from basefun import ProjectCompass

    cfg = ProjectCompass.create_task_config(
        task_id='test_task',
        task_version='0_0_1',
        input_params={},
    )

    assert cfg['configuration'] == {}


def test_create_task_config_nested_inputs():
    """Test create_task_config with nested configuration."""
    from basefun import ProjectCompass

    params = {
        'database': {
            'host': 'localhost',
            'port': 5432,
        },
        'features': ['feature1', 'feature2'],
    }

    cfg = ProjectCompass.create_task_config(
        task_id='nested_task',
        task_version='1_0_0',
        input_params=params,
    )

    assert cfg['configuration']['database']['host'] == 'localhost'
    assert cfg['configuration']['database']['port'] == 5432
    assert cfg['configuration']['features'] == ['feature1', 'feature2']


def test_projectcompass_init_via_app(app):
    """Test ProjectCompass is initialized correctly through Flask app."""
    with app.app_context():
        from flask import current_app
        webapp = current_app.config.get('WEBAPP')
        if webapp is not None:
            # Verify it has the expected attributes
            assert hasattr(webapp, 'dir_path')
            assert hasattr(webapp, 'constants')
            assert hasattr(webapp, 'save_folder_path')
            assert hasattr(webapp, 'save_data_path')
            assert hasattr(webapp, 'save_queries_path')
