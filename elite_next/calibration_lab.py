"""Entry-cohort probability diagnostics, separate from fitting and promotion.

Historical FT UNDER and NEXT3 NO_MORE_GOALS are different events. Statistics are
fixture-weighted and descriptive; the actual count calibrator lives in
learned_models and is fitted on a separate chronological calibration block.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
from .learned_models import binary_metrics, timestamp


def _score_group(rows):
    if not rows:
        return {'resolved':0,'unique_fixtures':0,'hit_rate':None,'brier_score':None,
                'log_loss':None,'model_mean_probability':None,
                'calibration_status':'INSUFFICIENT_SAMPLE','reliability_bins':[]}
    n=len(rows)
    stats=binary_metrics(rows)
    groups=defaultdict(list)
    for fid,p,y in rows:groups[str(fid)].append((p,y))
    means=[(sum(p for p,_ in values)/len(values),sum(y for _,y in values)/len(values))
           for values in groups.values()]
    bins=[]
    for index in range(5):
        members=[r for r in rows if min(4,int(r[1]*5))==index]
        fixtures=defaultdict(list)
        for fid,p,y in members:fixtures[str(fid)].append((p,y))
        m=[(sum(p for p,_ in vals)/len(vals),sum(y for _,y in vals)/len(vals))
           for vals in fixtures.values()]
        bins.append({'range':[round(index/5,2),round((index+1)/5,2)],
            'n':len(members),'unique_fixtures':len(fixtures),
            'mean_predicted':sum(v[0] for v in m)/len(m) if m else None,
            'observed_frequency':sum(v[1] for v in m)/len(m) if m else None,
            'weighting':'EQUAL_FIXTURE_WEIGHT_WITHIN_BIN'})
    return {'resolved':n,'unique_fixtures':len(groups),
        'hit_rate':round(sum(y for _,y in means)/len(means),6),
        'unweighted_entry_hit_rate':round(sum(y for _,_,y in rows)/n,6),
        'brier_score':round(stats['brier'],8),'log_loss':round(stats['log_loss'],8),
        'brier_cluster_interval_95':stats['brier_cluster_interval_95'],
        'log_loss_cluster_interval_95':stats['log_loss_cluster_interval_95'],
        'model_mean_probability':round(sum(p for p,_ in means)/len(means),6),
        'calibration_status':'INSUFFICIENT_UNIQUE_FIXTURES' if len(groups)<3 else 'DESCRIPTIVE_ONLY_NOT_PROSPECTIVE',
        'sample_size_alone_cannot_promote':True,'reliability_bins':bins,
        'weighting':'EQUAL_FIXTURE_WEIGHT','models_fitted_here':False}


def _boundary(value,offset,end=False):
    if value is None:return None
    if not isinstance(value,str):raise ValueError('Cohort dates must be ISO strings')
    if len(value)==10:
        dt=datetime.fromisoformat(value).replace(tzinfo=timezone(timedelta(hours=offset)))
        if end:dt+=timedelta(days=1)
    else:
        dt=timestamp(value)
        if dt is None:raise ValueError('Timestamp must include timezone')
    return dt.astimezone(timezone.utc).isoformat()


def _model_version(frozen):
    direct=frozen.get('model_version')
    nested=_object(frozen.get('forecast')).get('model_version')
    if direct and direct not in ('UNKNOWN','FT_MODEL_UNVERSIONED','LEGACY_MODEL_VERSION_NOT_LOGGED'):
        return str(direct)[:180],'EXPLICIT'
    if nested:
        return str(nested)[:180],'RECOVERED_FROM_FROZEN_FORECAST'
    return 'LEGACY_MODEL_VERSION_NOT_LOGGED','UNKNOWN_NOT_INVENTED'


def _object(value):
    try:
        value=json.loads(value) if isinstance(value,str) else value
    except (ValueError,TypeError):
        return {}
    return value if isinstance(value,dict) else {}


def _probability(value):
    if isinstance(value,bool):return None
    try:p=float(value)
    except (TypeError,ValueError,OverflowError):return None
    return p if math.isfinite(p) and 0<=p<=1 else None


def _summary(rows,cohorts):
    """Do not print a pooled success rate for different events or versions."""
    if len(cohorts)<=1:return _score_group(rows)
    return {'resolved':len(rows),'unique_fixtures':len({str(r[0]) for r in rows}),
            'hit_rate':None,'brier_score':None,'log_loss':None,'model_mean_probability':None,
            'calibration_status':'MIXED_COHORTS_SEE_SEPARATE_RESULTS',
            'cohort_count':len(cohorts),'mixed_cohorts':True,
            'reliability_bins':[],'models_fitted_here':False,
            'reason':'Different event definitions, selectors or model versions are not one performance estimate.'}


def _records(c,where,params,limit):
    tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    rows=[];available={};malformed=0
    for table in ('candidate_result','decision_event_v3'):
        if table not in tables:continue
        available[table]=c.execute('SELECT COUNT(*) FROM '+table+where,params).fetchone()[0]
        found=c.execute('SELECT * FROM '+table+where+' ORDER BY datetime(entry_at) DESC,id DESC LIMIT ?',params+[limit]).fetchall()
        for record in found:
            r=dict(record)
            if table=='candidate_result':
                r['frozen']=_object(r.get('frozen_json'))
            else:
                frozen=_object(r.get('entry_json'));outcome=_object(r.get('outcome_json'))
                score=_object(frozen.get('entry_score'));final_score=_object(outcome.get('final_score'))
                if (not frozen or not outcome or outcome.get('status')!=r.get('status')
                        or not all(type(final_score.get(s)) is int for s in ('home','away'))):
                    malformed+=1;continue
                r.update({'frozen':{**frozen,'event_type':r.get('event_type'),
                                      'event_horizon':r.get('horizon')},
                    'probability':frozen.get('probability'),'selection':frozen.get('selection'),
                    'line':frozen.get('line'),'entry_home':score.get('home'),'entry_away':score.get('away'),
                    'final_home':final_score.get('home'),'final_away':final_score.get('away')})
            r['source_table']=table
            rows.append(r)
    rows.sort(key=lambda r:(timestamp(r.get('entry_at')) or datetime.min.replace(tzinfo=timezone.utc),
                           r['source_table'],r['id']),reverse=True)
    return rows[:limit],available,malformed


def _target_definition(row,event,contract,frozen):
    if event=='NO_MORE_GOALS':return 'ADDITIONAL_GOALS=0'
    additional=contract.get('additional_events_required')
    if isinstance(additional,(int,float)):return 'ADDITIONAL_EVENTS>='+str(additional)
    maximum=contract.get('maximum_additional_goals')
    if isinstance(maximum,(int,float)):return 'ADDITIONAL_GOALS<='+str(maximum)
    baseline=(frozen.get('entry_corners_total') if row['brain']=='CORNERS' else
              row.get('entry_home',0)+row.get('entry_away',0)
              if all(type(row.get('entry_'+s)) is int for s in ('home','away')) else None)
    line=row.get('line')
    if isinstance(line,(int,float)) and isinstance(baseline,(int,float)):
        if row.get('selection')=='OVER':return 'ADDITIONAL_EVENTS>='+str(math.floor(line-baseline)+1)
        if row.get('selection')=='UNDER':return 'ADDITIONAL_EVENTS<='+str(math.ceil(line-baseline)-1)
    return 'LEGACY_TARGET_DETAILS_NOT_LOGGED'


def report(store,limit=25000,*,date_from=None,date_to=None,timezone_offset_hours=-4):
    limit=max(1,min(int(limit),50000))
    if not isinstance(timezone_offset_hours,(int,float)) or not -14<=timezone_offset_hours<=14:
        raise ValueError('Invalid timezone offset')
    start=_boundary(date_from,timezone_offset_hours)
    end=_boundary(date_to,timezone_offset_hours,True)
    clauses=["status IN ('WON','LOST')"];params=[]
    if start:clauses.append('datetime(entry_at)>=datetime(?)');params.append(start)
    if end:clauses.append('datetime(entry_at)<datetime(?)');params.append(end)
    where=' WHERE '+' AND '.join(clauses)
    with store.lock,store.conn() as c:
        rows,source_available,invalid_results=_records(c,where,params,limit)
    available=sum(source_available.values())
    overall=[];by_brain=defaultdict(list);by_model=defaultdict(list);by_league=defaultdict(list)
    by_event=defaultdict(list);by_source=defaultdict(int);score_stability=[];version_sources=defaultdict(int);invalid=0
    brain_cohorts=defaultdict(set);all_cohorts=set();stability_models=defaultdict(list)
    for row in rows:
        p=_probability(row.get('probability'))
        if p is None:invalid+=1;continue
        frozen=row['frozen'];contract=_object(frozen.get('event_contract'))
        event=frozen.get('event_type') or contract.get('event_type') or (
            'UNDER_LINE_LEGACY' if row['brain']=='FT' else 'CORNERS_OVER_LINE_LEGACY' if row['brain']=='CORNERS' else 'GOALS_OVER_LINE_LEGACY')
        horizon=contract.get('horizon') or frozen.get('event_horizon') or 'LEGACY_HORIZON_NOT_EXPLICIT'
        policy=contract.get('line_policy_version') or frozen.get('line_policy_version') or 'LEGACY_SELECTOR'
        model,provenance=_model_version(frozen);version_sources[provenance]+=1
        target=_target_definition(row,event,contract,frozen)
        cohort=(row['brain'],str(event),str(horizon),str(policy),str(target),model)
        all_cohorts.add(cohort);brain_cohorts[row['brain']].add(cohort)
        by_source[row['source_table']]+=1
        y=int(row['status']=='WON');key=(row['fixture_id'],p,y)
        overall.append(key);by_brain[row['brain']].append(key)
        by_model[cohort].append(key)
        fixture=_object(frozen.get('fixture'));competition=_object(frozen.get('competition_context'))
        league=fixture.get('league') or 'UNKNOWN'
        if isinstance(league,dict):league=str(league.get('id'))+':'+str(league.get('season'))
        elif fixture.get('league_id') is not None:league=str(fixture['league_id'])+':'+str(fixture.get('season'))
        elif competition.get('league_id',competition.get('competition_id')) is not None:
            league=str(competition.get('league_id',competition.get('competition_id')))+':'+str(competition.get('season'))
        by_league[cohort+(str(league)[:150],)].append(key)
        by_event[(str(event),str(horizon),str(policy),str(target),model)].append(key)
        # Counterfactual diagnostic uses the probability frozen at entry, never
        # the current model. It is not counted as another candidate or fixture.
        forecast=_object(frozen.get('forecast'))
        stable_p=_probability(forecast.get('p_no_more_goals',forecast.get('p_score_stays')))
        if event=='NO_MORE_GOALS' and stable_p is None:stable_p=p
        if row['brain']=='FT' and stable_p is not None:
            final_home=row['final_home'];final_away=row['final_away']
            if isinstance(final_home,int) and isinstance(final_away,int):
                stable=int(final_home==row['entry_home'] and final_away==row['entry_away'])
                score_stability.append((row['fixture_id'],stable_p,stable))
                stability_models[(model,str(horizon),str(policy))].append((row['fixture_id'],stable_p,stable))
    return {'scope':'HISTORICAL_DESCRIPTION_ONLY_NOT_CALIBRATED_PREDICTION',
        'source':'IMMUTABLE_V3_EVENTS_AND_SEPARATE_LEGACY_CANDIDATES',
        'source_available_rows':source_available,'source_scored_rows':dict(by_source),
        'cohort':{'basis':'ENTRY_TIME','date_from':date_from,'date_to_inclusive':date_to,
                  'timezone_offset_hours':timezone_offset_hours,'utc_start':start,'utc_end_exclusive':end},
        'total_resolved':len(overall),'available_resolved_rows':available,'invalid_probability_rows':invalid,
        'invalid_v3_result_rows':invalid_results,'truncated':available>limit,'limit':limit,
        'overall':_summary(overall,all_cohorts),'overall_mixes_events_and_versions':len(all_cohorts)>1,
        'brains':{k:_summary(by_brain[k],brain_cohorts[k]) for k in ('GOLES','FT','CORNERS')},
        'events':{' | '.join(key):_score_group(value) for key,value in by_event.items()},
        'model_versions':{' | '.join(key):_score_group(value) for key,value in by_model.items()},
        'model_version_provenance':dict(version_sources),
        'league_brain_samples':{' | '.join(key):dict(_score_group(value),not_sufficient_for_league_claim=True)
                                for key,value in by_league.items()},
        'ft_no_more_goals_diagnostic':dict(_summary(score_stability,stability_models),
            source='PROBABILITY_FROZEN_AT_ENTRY_VS_FINAL_SCORE',not_a_separate_frozen_signal=True),
        'ft_no_more_goals_diagnostic_by_model':{' | '.join(key):_score_group(value)
                                               for key,value in stability_models.items()},
        'not_independent_across_brains':True,'models_fitted_here':False,'official_signals':False,
        'fitting_command':'python tools/train_probabilistic.py DATA.jsonl --output models/laboratorio/probabilistic_model.json --report RESULT.json',
        'warning':'Selected historical entries are descriptive. Events, selectors and versions are separate; neither count thresholds nor offline scores authorize promotion.'}
