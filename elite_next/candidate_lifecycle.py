"""NEXT 2.2: auditable stages between a numerical hypothesis and a reviewed case.

A numerical CANDIDATE is not a validated football opportunity. Only dated,
fixture-specific historical facts existing before kickoff can satisfy the
bilateral research gate. This module does not change model probabilities.
"""
from .datatruth import parse_ts
from .data_intelligence import research_compatible


def _sample(team):
    """Count actual dated recent results, never substitute season aggregates.

    A provider season report is valuable contextual evidence, but it does not
    establish the previous five individual fixtures for both teams.
    """
    team = team if isinstance(team, dict) else {}
    history = team.get('last_20') or team.get('last_10') or team.get('last_5') or []
    profile = team.get('profile') or {}
    claimed = (profile.get('last_5') or {}).get('sample')
    if not isinstance(history, list) or not isinstance(claimed, int) or isinstance(claimed, bool):
        return 0
    return min(len(history), claimed, 5)


def assess_research(fixture, research, strong=False):
    """Return a non-speculative state and explicit remaining evidence gaps.

    The provider's external /predictions obtained after kickoff may be shown as
    an independent reference but cannot become a LIVE probability or evidence
    of pre-kickoff capture. It is never a required substitute for both teams.
    """
    f = (fixture or {}).get('fixture') or {}
    ident = f.get('id')
    kickoff = parse_ts(f.get('date'))
    if not strong:
        return {'state':'NO_MODEL_CANDIDATE', 'ready':False, 'missing':[],
                'freezing_authorized':False, 'uncalibrated':True}
    if not isinstance(research,dict) or not research.get('captured_for_fixture'):
        return {'state':'RESEARCH_PENDING', 'ready':False,
                'missing':['BILATERAL_RESEARCH_NOT_COLLECTED'],
                'freezing_authorized':False, 'uncalibrated':True}
    research = research_compatible(research)
    if ident != research.get('captured_for_fixture'):
        return {'state':'RESEARCH_MISMATCH','ready':False,
                'missing':['FIXTURE_ID_NOT_MATCHED'],
                'freezing_authorized':False, 'uncalibrated':True}
    if not kickoff or parse_ts(research.get('fixture_start')) != kickoff:
        return {'state':'RESEARCH_MISMATCH','ready':False,
                'missing':['KICKOFF_DATE_UNVERIFIED'],
                'freezing_authorized':False, 'uncalibrated':True}
    missing=[]
    sizes={}
    season_references={}
    for side in ('home','away'):
        team=((research.get('teams') or {}).get(side) or {})
        n=_sample(team)
        sizes[side]=n
        season=(team.get('season_statistics') or {})
        season_references[side]=(season.get('status')=='AS_OF_HISTORICAL_PROVIDER_REPORT'
                                 and isinstance(season.get('played_total'),int)
                                 and season['played_total']>=5)
        if n < 5:
            missing.append(side.upper()+'_FIVE_GAME_OR_SEASON_BASELINE_NOT_VERIFIED')
        for row in (team.get('last_20') or team.get('last_10') or team.get('last_5') or []):
            if not isinstance(row,dict):
                missing.append(side.upper()+'_INVALID_HISTORY_ROW');break
            when=parse_ts(row.get('date'))
            if when is None or when>=kickoff:
                missing.append(side.upper()+'_HISTORY_NOT_STRICTLY_BEFORE_KICKOFF');break
    complete=not missing
    external=research.get('external_predictor') or {}
    return {'state':'RESEARCH_READY' if complete else 'RESEARCH_INCOMPLETE',
            'ready':complete,'missing':list(dict.fromkeys(missing)),
            'freezing_authorized':complete, 'bilateral_samples':sizes,
            'season_reference_available':season_references,
            'history_requirement':'FIVE_DATED_MATCHES_PER_TEAM_NOT_SEASON_SUBSTITUTE',
            'external_predictor_pre_kickoff_verified':bool(
                isinstance(external,dict) and external.get('captured_pre_kickoff_verified')),
            'external_predictor_is_live':False,'uncalibrated':True,
            'policy':'BILATERAL_EVIDENCE_BEFORE_FROZEN_EXPERIMENT; MASTER_STILL_NO_BET'}
