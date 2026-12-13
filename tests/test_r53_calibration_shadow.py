from tools.calibrate_goals_corners_r53 import _head_result, self_test


def _model(test_fixtures, candidate_brier, reference_brier, candidate_ll, reference_ll, calibration=12):
    return {'base': {'status': 'FITTED_OFFLINE_UNVALIDATED',
        'calibrator': {'unique_fixtures': calibration},
        'test': {'model': {'unique_fixtures': test_fixtures, 'rows': test_fixtures * 2,
            'brier': candidate_brier, 'log_loss': candidate_ll},
            'same_states_constant_reference': {'unique_fixtures': test_fixtures,
                'brier': reference_brier, 'log_loss': reference_ll}}}}


def test_shadow_gate_requires_both_metrics_and_minimum_fixture_support():
    artifact = {'heads': {'goals': _model(25, .10, .12, .30, .32),
                          'corners': _model(22, .11, .12, .31, .33)}}
    assert _head_result(artifact, 'goals')['ready_for_shadow_artifact']
    assert _head_result(artifact, 'corners')['ready_for_shadow_artifact']


def test_small_test_cohort_never_passes():
    artifact = {'heads': {'goals': _model(4, .05, .20, .10, .40),
                          'corners': _model(4, .05, .20, .10, .40)}}
    assert not _head_result(artifact, 'goals')['ready_for_shadow_artifact']
    assert not _head_result(artifact, 'corners')['ready_for_shadow_artifact']


def test_candidate_must_beat_reference_on_brier_and_log_loss():
    artifact = {'heads': {'goals': _model(25, .10, .12, .35, .32),
                          'corners': _model(22, .11, .12, .31, .33)}}
    assert not _head_result(artifact, 'goals')['ready_for_shadow_artifact']


def test_module_self_test():
    assert self_test() is True
