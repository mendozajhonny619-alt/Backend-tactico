from elite_next.timing_shadow import estimate_horizons


def test_horizons_are_monotonic_and_do_not_change_full_time_probability():
    result=estimate_horizons('GOLES',{'probability':.8},60)
    assert result['status']=='ESTIMATED_SHADOW'
    assert result['mode']=='SHADOW'
    assert result['calibration']=='NOT_VALIDATED'
    assert result['full_time_probability']==.8
    assert 0 < result['probability_next_5'] < result['probability_next_10'] < result['probability_next_15'] < .8


def test_ft_uses_probability_of_score_change_not_no_more_goals():
    result=estimate_horizons('FT',{'probability':.7},75)
    assert result['full_time_probability']==.3
    assert result['probability_next_15']==.3


def test_corners_horizon_clips_after_regulation_and_is_explicitly_shadow():
    result=estimate_horizons('CORNERS',{'probability':.6},88)
    assert result['window_clipped']['15'] is True
    assert result['probability_next_5']==.6
    assert result['time_basis']=='REGULATION_ONLY_ADDED_TIME_NOT_FORECAST'


def test_missing_probability_or_clock_is_not_invented():
    assert estimate_horizons('GOLES',{},60)['status']=='PROBABILITY_UNAVAILABLE'
    assert estimate_horizons('GOLES',{'probability':.5},None)['status']=='CLOCK_UNKNOWN'
