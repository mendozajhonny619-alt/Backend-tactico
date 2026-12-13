from datetime import datetime, timezone, timedelta

from elite_next.market_assessment import assess_candidates
from elite_next.brains import master


def quote(desk='GOLES', selection='OVER', line=2.5, seconds_old=5):
    stamp=(datetime.now(timezone.utc)-timedelta(seconds=seconds_old)).isoformat()
    return {'fixture_id':77,'desk':desk,'selection':selection,'line':line,'odds':1.85,
            'provider':'API_FOOTBALL_LIVE','source_updated_at':stamp,
            'source_timestamp_verified':True,'bookmaker_id':4,'bookmaker_name':'Bookmaker X',
            'catalog_verified':True,'suspended':False,'execution_certified':False}


def candidate(name='GOLES',line=2.5,selection='OVER',probability=.68):
    return {'state':'CANDIDATE','strength':'STRONG','line':line,'probability':probability,
            'selection':selection,'model_validation':{'prospective_validated':False,
            'ready_for_signal_policy':False}}


def test_exact_fresh_price_is_reference_only_until_model_calibrated():
    desks={'GOLES':candidate()}
    assessed=assess_candidates(desks,[quote()],fixture_id=77)['GOLES']
    assert assessed['status']=='EXPERIMENTAL_UNCALIBRATED'
    assert assessed['can_value'] is False
    assert assessed['execution_certified'] is False
    assert assessed['model_probability_validated'] is False
    assert assessed['line']==2.5
    assert assessed['ev_experimental'] == round(.68*1.85-1,5)
    assert desks['GOLES']['probability']==.68


def test_stale_or_wrong_line_price_never_matches():
    desks={'GOLES':candidate()}
    stale=assess_candidates(desks,[quote(seconds_old=600)],fixture_id=77)['GOLES']
    wrong=assess_candidates(desks,[quote(line=3.5)],fixture_id=77)['GOLES']
    assert stale['status']=='NO_FRESH_VERIFIED_MATCH'
    assert wrong['status']=='NO_FRESH_VERIFIED_MATCH'


def test_master_receives_tactics_context_market_but_keeps_publication_gate_closed():
    desks={'GOLES':candidate()}
    market=assess_candidates(desks,[quote()],fixture_id=77)
    tactics={'covered':9,'direct_observed':7,'derived_proxies':2,'unavailable':14}
    context={'research':{'status':'READY'},'events':{'status':'OBSERVED'},
             'news':{'status':'UNAVAILABLE'},'captured_as_of':'2026-12-05T20:00:00+00:00'}
    result=master({'eligible':True},{'state':'HIGH'},desks,'live',None,
                  tactics=tactics,context=context,market_assessment=market)
    assert result['official_status']=='NO_BET'
    assert result['can_publish'] is False
    assert result['decision_authority']=='MASTERDECISIONAI_R5_UNIFIED'
    assert result['decision_evidence']['tactical']['covered']==9
    assert result['decision_evidence']['context']['research_status']=='READY'
    assert result['decision_evidence']['market']['GOLES']['status']=='EXPERIMENTAL_UNCALIBRATED'
    assert 'GOLES_MODEL_SCOPE_NOT_PROSPECTIVELY_VALIDATED' in result['reason_codes']
    assert 'GOLES_MARKET_VALUE_NOT_CERTIFIED' in result['reason_codes']
