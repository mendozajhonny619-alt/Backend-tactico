"""Three explicit event contracts, deterministic lines, and a single authority.

Candidate strength describes experimental evidence. Only a separate prospective
promotion may authorize publication. Prices never choose or block a NEXT3 line.
"""
from .models import goal_forecast, corners_forecast
from .coordination import candidate_stage

LINE_POLICY_VERSION = 'NEXT3_FIXED_ADDITIONAL_EVENTS_V1'
EVENT_CONTRACT_VERSION = 'NEXT3_EVENT_CONTRACT_V1'
NO_ODDS = {'status':'NOT_APPLICABLE_NO_ODDS','can_value':False,
           'price_required':False,'reason':'PROBABILITY_EVENT_WITHOUT_PRICE_OR_ROI'}


def _delta(momentum, field, windows=('5', '10')):
    data=[]
    for label in windows:
        window=(momentum or {}).get(label) or {}
        fields=window.get('verified_fields')
        verified=(fields.get(field) is True) if isinstance(fields,dict) else bool(window.get('verified'))
        if not verified:
            continue
        pair=[((window.get('deltas') or {}).get(side) or {}).get(field) for side in ('home','away')]
        if all(isinstance(v,(int,float)) and not isinstance(v,bool) and v>=0 for v in pair):
            data.append((int(label),sum(pair),tuple(pair)))
    return data


def _choose_goal_line(goal,current,selection,odds=None,*,min_p=None,max_p=None):
    """A predeclared event, never a price or a desired probability band.

    OVER is at least one additional goal. UNDER at this same half-line is
    no additional goal. A separate secondary UNDER permits one further goal.
    Legacy arguments are accepted but cannot alter the selected event.
    """
    line=float(current)+.5
    result=(goal.get('market_lines') or {}).get(str(line)) or {}
    p=result.get(selection.lower())
    return (line,p) if isinstance(p,(int,float)) else (None,None)


def _choose_corner_line(corner,odds=None):
    line=float(corner['current'])+1.5
    result=(corner.get('market_lines') or {}).get(str(line)) or {}
    p=result.get('p_over')
    return (line,p) if isinstance(p,(int,float)) else (None,None)


def _contract(event,line,score,minute,*,current_corners=None):
    return {'schema_version':EVENT_CONTRACT_VERSION,'event_type':event,
            'horizon':'REGULATION_90_PLUS','line':line,'entry_score':dict(score),
            'entry_minute':minute,'entry_corners_total':current_corners,
            'selection':'UNDER' if event in ('NO_MORE_GOALS','UNDER_LINE') else 'OVER',
            'line_policy_version':LINE_POLICY_VERSION,
            'additional_events_required':1 if event=='GOALS_OVER' else 2 if event=='CORNERS_OVER' else None,
            'maximum_additional_goals':0 if event=='NO_MORE_GOALS' else 1 if event=='UNDER_LINE' else None}


def _distinct_windows(momentum):
    """Compatibility guard; new temporal contracts also validate phase/exposure."""
    a=(momentum or {}).get('5') or {};b=(momentum or {}).get('10') or {}
    start5=a.get('start_snapshot_id',a.get('base_snapshot_id'))
    start10=b.get('start_snapshot_id',b.get('base_snapshot_id'))
    if start5 is not None and start10 is not None and start5==start10:
        return False
    span5=a.get('exposure_minutes',a.get('minute_span'))
    span10=b.get('exposure_minutes',b.get('minute_span'))
    if span5 is not None and span10 is not None and span5>=span10:
        return False
    return True


def evaluate(f,quality,momentum,odds=None,research=None,context=None):
    # Kept in the signature solely to read older integrations. Never consumed.
    context=dict(context or {})
    context.setdefault('fixture',f)
    if quality.get('clock'):
        context.setdefault('clock',quality['clock'])
    minute=((f.get('fixture') or {}).get('status') or {}).get('elapsed')
    score=f.get('goals') or {}
    stats=f.get('_latest_stats') or {}
    goal=goal_forecast(minute,score,stats,research=research,context=context)
    corner=corners_forecast(minute,stats,momentum=momentum,research=research,context=context)
    result={}
    shots5=_delta(momentum,'shots_total',('5',));shots10=_delta(momentum,'shots_total',('10',))
    on5=_delta(momentum,'shots_on',('5',));on10=_delta(momentum,'shots_on',('10',))
    inside10=_delta(momentum,'shots_inside',('10',))
    corners5=_delta(momentum,'corners',('5',));corners10=_delta(momentum,'corners',('10',))
    recent_on=max([v[1] for v in on5+on10] or [0])
    recent_shots=max([v[1] for v in shots5+shots10] or [0])
    recent_inside=max([v[1] for v in inside10] or [0])
    measured_offense=bool(shots5 or shots10)
    independent=_distinct_windows(momentum)
    red_values=[(stats.get(side) or {}).get('red') for side in ('home','away')]
    red_known=all(isinstance(v,(int,float)) and not isinstance(v,bool) and v>=0 for v in red_values)
    red=sum(red_values) if red_known else None
    safe_clock=not any(p in (quality.get('problems') or []) for p in (
        'STATISTICS_CLOCK_BEHIND','STATISTICS_CLOCK_AHEAD','STATISTICS_CLOCK_UNVERIFIED',
        'STATISTICS_RECEIPT_UNVERIFIED','STATISTICS_RECEIPT_OLD','STATISTICS_RECEIPT_IN_FUTURE',
        'MATCH_CLOCK_STALLED','CLOCK_STALLED_WITH_CHANGING_DATA','UNSUPPORTED_PHASE'))

    if goal and quality.get('goals_usable') and safe_clock:
        current=score['home']+score['away']
        over_line,over_p=_choose_goal_line(goal,current,'OVER')
        threat=('HIGH' if recent_on>=2 or (recent_shots>=5 and recent_inside>=2) else
                'MEDIUM' if recent_on>=1 or recent_shots>=3 else 'LOW')
        goal_windows=bool(independent and shots5 and shots10 and on5 and on10)
        strong_goal=bool(measured_offense and threat=='HIGH' and goal_windows and
                         over_line is not None and over_p is not None and over_p>=.60)
        reason=('GOAL_REAL_PRESSURE_CANDIDATE' if strong_goal else
                'GOAL_WAIT_TEMPORAL_WINDOWS' if not goal_windows else
                'GOAL_PRESSURE_NOT_STRONG' if threat!='HIGH' else 'GOAL_PROBABILITY_NOT_STRONG_ENOUGH')
        result['GOLES']={'state':'CANDIDATE' if strong_goal else 'OBSERVE',
            'strength':'STRONG' if strong_goal else 'UNCONFIRMED','reason':reason,
            'line':over_line,'probability':over_p,'event_type':'GOALS_OVER',
            'event_contract':_contract('GOALS_OVER',over_line,score,minute),
            'line_policy_version':LINE_POLICY_VERSION,'model_version':goal['model_version'],
            'model_validation':goal['model_validation'],'forecast':goal,'threat_state':threat,
            'risk_note':'EXPERIMENTAL_WITHOUT_PROSPECTIVE_CALIBRATION',
            'observed_evidence':{'shots_recent':recent_shots if measured_offense else None,
                'shots_on_recent':recent_on if on5 or on10 else None,
                'shots_inside_recent':recent_inside if inside10 else None,
                'temporal_window_verified':measured_offense,'distinct_windows':independent},
            'market_assessment':dict(NO_ODDS),
            'research_priority':round((over_p or 0)*36+(22 if strong_goal else 0)+min(22,recent_on*6+recent_shots*2),2)}

        have5=bool(shots5 and on5);have10=bool(shots10 and on10)
        calm=bool(independent and have5 and have10 and shots5[0][1]<=2 and shots10[0][1]<=4
                  and on5[0][1]==0 and on10[0][1]<=1 and red_known and red==0)
        m5=(momentum or {}).get('5') or {};m10=(momentum or {}).get('10') or {}
        calm_supported=bool(calm and m5.get('calm_certification')=='SUPPORTED_BY_CHANGED_PAYLOAD'
            and m10.get('calm_certification')=='SUPPORTED_BY_CHANGED_PAYLOAD'
            and m10.get('payload_change_count',0)>=2)
        ft_line,ft_p=_choose_goal_line(goal,current,'UNDER')
        secondary_line=float(current)+1.5
        secondary_p=(goal['market_lines'].get(str(secondary_line)) or {}).get('under')
        # Minute 75 is a preferred evaluation window, not a hard admission rule.
        # Earlier FT hypotheses may progress from 60' only when the same strict
        # two-window calm evidence and probability threshold are satisfied.
        ft_minimum_reached=bool(isinstance(minute,int) and minute>=60)
        ft_preferred_window=bool(isinstance(minute,int) and minute>=75)
        strong_ft=bool(ft_minimum_reached and calm_supported and
                       ft_p is not None and ft_p>=.70)
        ft_reason=('FT_NO_MORE_GOALS_CANDIDATE' if strong_ft else
            'FT_WAIT_MINIMUM_RESEARCH_WINDOW_60' if not ft_minimum_reached else
            'FT_NEEDS_TWO_FRESH_WINDOWS' if not (independent and have5 and have10) else
            'FT_RED_CARD_STATUS_UNKNOWN' if not red_known else
            'FT_ATTACK_THREAT_NOT_LOW' if not calm else
            'FT_CALM_PROVIDER_REFRESH_UNVERIFIED' if not calm_supported else
            'FT_NO_MORE_GOALS_PROBABILITY_NOT_STRONG')
        result['FT']={'state':'CANDIDATE' if strong_ft else 'OBSERVE',
            'strength':'STRONG' if strong_ft else 'UNCONFIRMED','reason':ft_reason,
            'line':ft_line,'probability':ft_p,'event_type':'NO_MORE_GOALS',
            'event_contract':_contract('NO_MORE_GOALS',ft_line,score,minute),
            'line_policy_version':LINE_POLICY_VERSION,'model_version':goal['model_version'],
            'forecast':goal,'model_validation':goal['model_validation'],
            'secondary_under':{'event_type':'UNDER_LINE','line':secondary_line,'probability':secondary_p,
                'event_contract':_contract('UNDER_LINE',secondary_line,score,minute),
                'not_score_stability':True,'selected_as_candidate':False},
            'top_2_scores':goal['top_2_scores'],'p_score_stays':goal['p_no_more_goals'],
            'threat_state':'LOW_WITH_UPDATED_PAYLOAD' if calm_supported else 'LOW_PROVISIONAL' if calm else 'NOT_CERTIFIED',
            'operating_window':'PREFERRED_75_PLUS' if ft_preferred_window else 'EARLY_STRONG_EVIDENCE_60_74' if ft_minimum_reached else 'OBSERVE_BEFORE_60',
            'observed_evidence':{'shots_5m':shots5[0][1] if shots5 else None,
                'shots_10m':shots10[0][1] if shots10 else None,'shots_on_10m':on10[0][1] if on10 else None,
                'two_windows_verified':bool(independent and have5 and have10),
                'calm_supported_by_refresh':calm_supported,'red_card_status_known':red_known,
                'ten_minute_payload_changes':m10.get('payload_change_count',0)},
            'market_assessment':dict(NO_ODDS),
            'research_priority':round((ft_p or 0)*42+(28 if strong_ft else 0)+(5 if ft_preferred_window else 0),2)}
    else:
        reason='GOAL_INPUT_TEMPORALLY_UNSAFE' if not safe_clock or goal is None else 'ESSENTIAL_GOAL_STATS_UNAVAILABLE'
        result['GOLES']={'state':'OBSERVE','strength':'UNCONFIRMED','reason':reason,'research_priority':0}
        result['FT']={'state':'OBSERVE','strength':'UNCONFIRMED','reason':reason.replace('GOAL_','FT_'),'research_priority':0}

    if corner and quality.get('corners_usable') and safe_clock:
        last5=corners5[0][1] if corners5 else None
        last10=corners10[0][1] if corners10 else None
        adjacent=(momentum or {}).get('adjacent_5') or {}
        rate=(adjacent.get('rates_per_minute') or {}).get('corners') or {}
        adjacent_ok=(adjacent.get('verified_fields') or {}).get('corners') is True
        rising=bool(adjacent_ok and isinstance(rate.get('delta'),(int,float)) and rate['delta']>0
                    and last10 is not None and last10>=2)
        trend=('NOT_VERIFIED' if last10 is None else 'RISING' if rising else
               'HOT' if last10>=3 else 'STEADY' if last10 in (1,2) else 'COLD')
        line,p=_choose_corner_line(corner)
        strong=bool(isinstance(minute,int) and minute>=30 and last10 is not None
                    and (rising or last10>=3) and line is not None and p is not None and p>=.60)
        reason=('CORNER_INTENSITY_CANDIDATE' if strong else
            'CORNER_WAIT_MINUTE_SAMPLE' if not isinstance(minute,int) or minute<30 else
            'CORNER_WAIT_TEMPORAL_EVIDENCE' if last10 is None else
            'CORNER_RATE_COLD' if last10<2 else
            'CORNER_RATE_NOT_CONFIRMED_HOT' if not (rising or last10>=3) else 'CORNER_PROBABILITY_NOT_STRONG_ENOUGH')
        result['CORNERS']={'state':'CANDIDATE' if strong else 'OBSERVE',
            'strength':'STRONG' if strong else 'UNCONFIRMED','reason':reason,'line':line,'probability':p,
            'event_type':'CORNERS_OVER','event_contract':_contract('CORNERS_OVER',line,score,minute,current_corners=corner['current']),
            'line_policy_version':LINE_POLICY_VERSION,'model_version':corner['model_version'],
            'forecast':corner,'model_validation':corner['model_validation'],'heat_state':trend,
            'observed_evidence':{'corners_5m':last5,'corners_10m':last10,
                'temporal_window_verified':bool(corners10),'adjacent_acceleration_verified':adjacent_ok,
                'rate_comparison':rate if adjacent_ok else None},
            'market_assessment':dict(NO_ODDS),
            'research_priority':round((p or 0)*36+(30 if strong else 0)+min(20,(last10 or 0)*5),2)}
    else:
        result['CORNERS']={'state':'OBSERVE','strength':'UNCONFIRMED',
            'reason':'CORNER_INPUT_TEMPORALLY_UNSAFE' if not safe_clock or corner is None else 'CORNERS_STATS_UNAVAILABLE',
            'research_priority':0}
    for desk in result.values():
        desk['selection_policy_status']='EXPERIMENTAL_FIXED_BEFORE_EVALUATION'
        desk['price_required']=False
    return result


def _openai_master_action(review):
    if not isinstance(review,dict) or review.get('status') not in ('CONSISTENT','REASSESS','BLOCK_RECOMMENDED','INSUFFICIENT_EVIDENCE'):
        return 'NO_CURRENT_REVIEW'
    verdict=review.get('status');check=review.get('check')
    if verdict=='CONSISTENT':
        return 'VERIFY_BEFORE_ADVANCE' if check in ('REFRESH_STATS','VERIFY_SCORE','CHECK_LINEUPS') else 'REVIEWED_NO_OVERRIDE'
    if verdict=='REASSESS':
        return 'HOLD_AND_VERIFY' if check in ('REFRESH_STATS','VERIFY_SCORE','CHECK_LINEUPS') else 'HOLD_NO_CHECK_SPECIFIED'
    if verdict=='BLOCK_RECOMMENDED':return 'BLOCK_RECOMMENDED_PENDING_MASTER_REVIEW'
    return 'HOLD_INSUFFICIENT_EVIDENCE'


def master(coverage,quality,desks,mode,review=None,*,tactics=None,context=None,market_assessment=None,review_meta=None):
    """Single final authority; consumes tactical, contextual, AI and exact-market evidence.

    The current model-calibration gate intentionally remains closed. This function
    can explain and rank investigative hypotheses but cannot publish an official
    market signal until the model has prospective validation and a fresh exact price.
    """
    reasons=[]
    tactics=tactics if isinstance(tactics,dict) else {}
    context=context if isinstance(context,dict) else {}
    market_assessment=market_assessment if isinstance(market_assessment,dict) else {}
    if not coverage.get('eligible'):reasons.append('COMPETITION_NOT_VERIFIED')
    if quality.get('state')=='CONFLICTED':reasons.append('CRITICAL_DATA_CONFLICT')
    if mode!='live':reasons.append('DEMO_NEVER_OFFICIAL')
    action=_openai_master_action(review)
    if action=='BLOCK_RECOMMENDED_PENDING_MASTER_REVIEW':
        reasons.extend(['OPENAI_BLOCK_RECOMMENDED','OPENAI_REVIEW_REQUIRES_VERIFICATION'])
    elif action in ('HOLD_AND_VERIFY','VERIFY_BEFORE_ADVANCE'):
        reasons.extend(['OPENAI_VERIFICATION_PENDING','OPENAI_RECHECK_PENDING'])
    elif action=='HOLD_INSUFFICIENT_EVIDENCE':reasons.append('OPENAI_EVIDENCE_INSUFFICIENT')
    elif action=='HOLD_NO_CHECK_SPECIFIED':reasons.append('OPENAI_REASSESSMENT_WITHOUT_CHECK')
    evidence_by_brain={}
    for name,desk in desks.items():
        market=market_assessment.get(name) or {'status':'NOT_ASSESSED','can_value':False}
        evidence_by_brain[name]={
            'hypothesis_state':desk.get('state'),
            'hypothesis_reason':desk.get('reason'),
            'model_probability':desk.get('probability'),
            'model_validation':desk.get('model_validation'),
            'line':desk.get('line'),
            'timing_shadow':desk.get('timing_shadow'),
            'context_shadow':((desk.get('observed_evidence') or {}).get('context_shadow') or {}).get('recommendation') if name=='FT' else None,
            'market':market,
            'tactical_coverage':{'covered':tactics.get('covered',0),
                'direct_observed':tactics.get('direct_observed',0),
                'derived_proxies':tactics.get('derived_proxies',0),
                'unavailable':tactics.get('unavailable',23)}}
        if desk.get('state')=='CANDIDATE':
            if not (desk.get('model_validation') or {}).get('prospective_validated'):
                reasons.append(name+'_MODEL_SCOPE_NOT_PROSPECTIVELY_VALIDATED')
            if not market.get('can_value'):
                reasons.append(name+'_MARKET_VALUE_NOT_CERTIFIED')
    if tactics and tactics.get('covered',0)<6:
        reasons.append('TACTICAL_EVIDENCE_PARTIAL_NOT_A_STANDALONE_BLOCK')
    openai_state=('CURRENT_REVIEW' if review else 'NO_CURRENT_REVIEW')
    if any(d.get('state')=='CANDIDATE' for d in desks.values()) and not review:
        reasons.append('OPENAI_REVIEW_NOT_CURRENT')
    reasons.append('PROSPECTIVE_MODEL_CALIBRATION_GATE_NOT_PASSED')
    candidate=candidate_stage(desks,review)
    meta=review_meta if isinstance(review_meta,dict) else {}
    candidate.update(master_action=action,
        review_snapshot_current=bool(meta.get('snapshot_current')),
        review_age_seconds=meta.get('age_seconds'),
        review_dossier_bytes=meta.get('dossier_bytes'),
        reference_validation=meta.get('reference_validation'),
        evidence_refs_count=len((review or {}).get('evidence_refs') or []) if isinstance(review,dict) else 0,
        officially_authorized=False)
    candidate['evidence_by_brain']=evidence_by_brain
    candidate['openai_state']=openai_state
    return {'official_status':'NO_BET','can_publish':False,'official_can_publish':False,
            'authorized_signals':[], 'official_market':None,'official_line':None,'official_odds':None,
            'official_reason':'PROSPECTIVE_MODEL_CALIBRATION_GATE_NOT_PASSED',
            'candidate_review':candidate,
            'decision_evidence':{'tactical':{**{k:tactics.get(k) for k in ('covered','direct_observed','derived_proxies','unavailable')},
                    'criteria':tactics.get('criteria') or tactics.get('rows') or []},
                'context':{'research_status':(context.get('research') or {}).get('status'),
                    'events_status':(context.get('events') or {}).get('status'),
                    'news_status':(context.get('news') or {}).get('status'),
                    'as_of':context.get('captured_as_of')},
                'market':market_assessment,'openai':{'state':openai_state,'verdict':(review or {}).get('status'),
                    'master_action':action,'check_requested':(review or {}).get('check'),
                    'focus_brain':(review or {}).get('focus_brain'),
                    'evidence_refs_count':len((review or {}).get('evidence_refs') or []),
                    'review_meta':{k:meta.get(k) for k in ('snapshot_current','age_seconds','dossier_bytes',
                        'reference_validation','reviewed_at')}}},
            'reason_codes':list(dict.fromkeys(reasons)),
            'decision_authority':'MASTERDECISIONAI_R5_UNIFIED','price_required':True,
            'note':'Master integra táctica, contexto, revisión OpenAI y precio exacto. Predicciones informativas continúan disponibles; no se publica señal oficial mientras la calibración prospectiva no esté aprobada.'}
