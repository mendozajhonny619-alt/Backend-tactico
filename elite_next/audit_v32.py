"""Read-only V3 ledger summaries. Never combine with legacy candidate_result."""
from collections import Counter,defaultdict
from contextlib import closing,contextmanager
from datetime import datetime,timezone
from pathlib import Path
import json,sqlite3
from .daily_results import PERIODS,bounds,metadata
from .evaluation_v32 import condition as cohort_condition
from .evaluation_v32 import ENTRY_VERSION, versions
from .temporal_v32 import goal_chronology,ft_window,hypothesis,timestamp,HORIZONS

@contextmanager
def read_source(path):
    path=Path(path).resolve()
    if not path.is_file():raise FileNotFoundError('SOURCE_DATABASE_NOT_FOUND')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as c:
        c.row_factory=sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        c.execute('BEGIN')
        try:yield c
        finally:c.rollback()

def obj(v):
    try:
        x=json.loads(v or '{}');return x if isinstance(x,dict) else {}
    except (ValueError,TypeError):return {}

def stats(rows):
    n=Counter(r['status'] for r in rows);closed=n['WON']+n['LOST']
    return {'total':len(rows),'won':n['WON'],'lost':n['LOST'],'pending':n['PENDING'],'void':n['VOID'],
        'resolved':closed,'hit_rate':round(n['WON']/closed,6) if closed else None,
        'unique_fixtures':len({r['fixture_id'] for r in rows})}

def overview(c,now=None,*,cohort=None,cohort_scope='all',engine_version=None):
    now=now or datetime.now(timezone.utc)
    cut,args=cohort_condition(cohort,cohort_scope,engine_version=engine_version)
    where=' WHERE '+cut if cut else ''
    rows=[dict(x) for x in c.execute('SELECT id,fixture_id,brain,status,entry_at,'+ENTRY_VERSION+
                                    ' AS engine_version FROM decision_event_v3'+where+' ORDER BY entry_at,id',args)]
    first={}
    for row in rows:
        first.setdefault((row['fixture_id'],row['brain'],row['engine_version']),row['id'])
    first_ids=set(first.values())
    results={}
    for period in PERIODS:
        start,end=bounds(period,now)
        period_rows=[r for r in rows if start is None or ((dt:=timestamp(r['entry_at'])) is not None and start<=dt<end)]
        first_rows=[r for r in period_rows if r['id'] in first_ids]
        reentries=[r for r in period_rows if r['id'] not in first_ids]
        results[period]={'summary':stats(period_rows),'first_per_fixture_brain':stats(first_rows),
            'reentries':stats(reentries),
            'by_brain':{b:stats([r for r in period_rows if r['brain']==b]) for b in ('GOLES','CORNERS','FT')},
            'first_by_brain':{b:stats([r for r in first_rows if r['brain']==b]) for b in ('GOLES','CORNERS','FT')},
            'period_metadata':metadata(period,now)}
    ai=[dict(x) for x in c.execute('SELECT outcome,error_code,input_tokens,output_tokens,spent_estimated_usd,created_at FROM ai_attempt')]
    today_start,today_end=bounds('today',now)
    today_ai=[r for r in ai if (dt:=timestamp(r['created_at'])) and today_start<=dt<today_end]
    def ai_stats(rs):
        return {'attempts':len(rs),'outcomes':dict(Counter(r['outcome'] for r in rs)),
            'input_tokens_logged':sum(r['input_tokens'] or 0 for r in rs),'output_tokens_logged':sum(r['output_tokens'] or 0 for r in rs),
            'estimated_usd_logged':round(sum(r['spent_estimated_usd'] or 0 for r in rs),7),
            'cost_is_local_estimate_not_invoice':True}
    return {'scope':'V3_ADMITTED_SHADOW_ONLY','periods':results,'ai_today':ai_stats(today_ai),'ai_all':ai_stats(ai),
        'evaluation_cohort':cohort,'cohort_scope':cohort_scope,'evaluated_version':engine_version if cohort_scope=='current' else None,
        'available_versions':versions(c),'ai_scope':'TODAS_LAS_VERSIONES_EN_TABLA_SIN_IDENTIDAD_PROPIA',
        'generated_at':now.isoformat(),'authority':'NONE','official_signals':False}

def audit_temporal(c,*,include_rows=False,cohort=None,cohort_scope='all',engine_version=None):
    """Use immutable entry + final label, never train on this report."""
    raw_cache={}; timing=[]; ft=defaultdict(list); corners=Counter(); model=Counter(); ai=Counter(); count=0
    cut,args=cohort_condition(cohort,cohort_scope,engine_version=engine_version)
    where=' WHERE '+cut if cut else ''
    for r in c.execute('SELECT * FROM decision_event_v3'+where+' ORDER BY id',args):
        row=dict(r);e=obj(row['entry_json']); o=obj(row['outcome_json']);count+=1
        model[str((e.get('model_validation') or {}).get('status','UNKNOWN'))]+=1
        ai[str(e.get('openai_status_at_freeze','UNKNOWN'))]+=1
        if row['brain']=='FT':ft[ft_window(e.get('entry_minute'))].append(row)
        elif row['brain']=='CORNERS':corners[row['fixture_id']]+=1
        elif row['brain']=='GOLES':
            fid=row['fixture_id']; raw=raw_cache.get(fid)
            if raw is None:
                rec=c.execute('SELECT raw_json FROM fixture WHERE id=?',(fid,)).fetchone();raw=obj(rec[0]) if rec else {};raw_cache[fid]=raw
            t=goal_chronology(e,raw,o) if row['status'] in ('WON','LOST') else {'status':'PENDING','horizons':{str(h):None for h in HORIZONS}}
            timing.append({'entry_id':row['id'],'fixture_id':fid,'entry_minute':e.get('entry_minute'),
                'fixture':{k:(e.get('fixture') or {}).get(k) for k in ('home','away','league','country')},
                'ft_status':row['status'],'timing':t,'hypothesis':hypothesis(e)})
    windows={}
    for h in HORIZONS:
        k=str(h); known=[r for r in timing if r['timing'].get('horizons',{}).get(k) is not None]
        # Compare reference and challenger on exactly same rows, not cherry-picked outcomes.
        common=[r for r in known if (r['hypothesis']['horizons'].get(k) or {}).get('p_xg_challenger') is not None]
        def brier(name):return round(sum((r['hypothesis']['horizons'][k][name]-r['timing']['horizons'][k])**2 for r in common)/len(common),6) if common else None
        wins=sum(r['timing']['horizons'][k] for r in known)
        windows[k]={'known':len(known),'within':wins,'outside':len(known)-wins,'unknown_or_boundary':len(timing)-len(known),
            'common_comparison_n':len(common),'common_unique_fixtures':len({r['fixture_id'] for r in common}),
            'reference_brier':brier('p_reference'),'challenger_brier':brier('p_xg_challenger')}
    out={'scope':'RETROSPECTIVE_ADMITTED_CONTRACTS_NOT_PROSPECTIVE_VALIDATION','total_contracts':count,
        'cohort_scope':cohort_scope,'evaluation_cohort':cohort,'goal_contracts':len(timing),'goal_timing_status':dict(Counter(r['timing']['status'] for r in timing)),
        'goal_timing_unknown_reasons':dict(Counter(r['timing'].get('reason') for r in timing if r['timing'].get('reason'))),
        'goal_horizons':windows,'ft_by_window':{k:stats(v) for k,v in ft.items()},
        'corner_contracts':sum(corners.values()),'corner_unique_fixtures':len(corners),'max_corner_contracts_one_fixture':max(corners.values(),default=0),
        'model_status':dict(model),'ai_freeze_status':dict(ai),'official_signals':False}
    if include_rows:out['goal_details']=timing
    return out
