"""FastAPI local dashboard. No external access / no API keys sent to browser."""
from contextlib import asynccontextmanager, ExitStack
import asyncio
import threading
import sqlite3
import sys
import time
from pathlib import Path
from fastapi import FastAPI,HTTPException,Query,Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from .config import Settings
from .version import VERSION
from .storage import Store
from .engine import EliteEngine
from .coverage import load_catalog,classify
from .coverage_observed import summary
from .coverage_matrix import per_brain
from .ai_audit_r54 import build_daily_impact, fixture_impact
from .datatruth import evaluate,momentum
from .presentation import candidate_view
from .results import report as result_report, detail as result_detail
from .daily_results import PERIODS, overview as daily_overview
from .competition_registry import competition_context
from .recovery_runtime_v31 import RecoveryWorker
from .temporal_runtime_v32 import TemporalWorker
from .evaluation_v32 import start as start_evaluation
from .audit_v32 import read_source, overview, audit_temporal
from .temporal_v32 import hypothesis, context_summary, ft_window, count_sensitivity

BASE=Path(__file__).resolve().parent
settings=Settings.load()
store=Store(settings.db_path)
engine=EliteEngine(settings,store)

observer=RecoveryWorker(settings.db_path, BASE.parent)
temporal=TemporalWorker(settings.db_path)
engine.reviewer.next32_protocol=True
store.strict_progress_v32=True
store.enforce_master_shadow=True
_overview_lock=threading.Lock()
_cached=None
_cache_at=0.0
VERSION_QUERY=r'^[A-Za-z0-9][A-Za-z0-9._+-]{0,95}$'
REPORT_NAME='DIAGNOSTICO_CORE_R5_ACTUAL.zip'

@asynccontextmanager
async def life(application):
    global _cached, _cache_at
    application.state.evaluation_v32=start_evaluation(store)
    application.state.diagnostic_task=None
    application.state.diagnostic_status='IDLE'
    application.state.diagnostic_period='all'
    application.state.diagnostic_progress=None
    with _overview_lock:
        _cached, _cache_at = None, 0.0
    with ExitStack() as keeper:
        if settings.live_ready:
            connection=keeper.enter_context(store.conn())
            connection.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone()
            observer.start()
            temporal.start()
        else:
            observer.update(status='DISABLED_DEMO_OR_NOT_CONFIGURED')
            temporal.update({'status':'DISABLED_DEMO_OR_NOT_CONFIGURED','official_signals':False})
        try:
            await engine.start()
            yield
        finally:
            report_task=application.state.diagnostic_task
            if report_task and not report_task.done():
                report_task.cancel()
                await asyncio.gather(report_task,return_exceptions=True)
            await asyncio.to_thread(temporal.stop)
            await asyncio.to_thread(observer.stop)
            await engine.stop()

app=FastAPI(title='JHONNY ELITE',version=VERSION,lifespan=life,
            docs_url=None,redoc_url=None)
app.state.next32_integrated_panel=True
app.mount('/assets',StaticFiles(directory=BASE/'static'),name='assets')

@app.get('/')
@app.get('/panel')
def panel():
    return FileResponse(BASE/'templates'/'index.html',media_type='text/html',headers={'Cache-Control':'no-store'})

def verify_local_report_request(request):
    if getattr(request.state,'nexus_cloud_owner',False) is True:
        return
    if request.url.hostname not in ('localhost','127.0.0.1','::1'):
        raise HTTPException(403,detail='LOCAL_PANEL_REQUIRED')
    origin=request.headers.get('origin')
    if origin and origin.rstrip('/')!=str(request.base_url).rstrip('/'):
        raise HTTPException(403,detail='LOCAL_ORIGIN_REQUIRED')


async def run_diagnostic(period, *, cloud=False):
    process=None
    runtime=('--no-runtime',) if cloud else ('--base-url',f'http://127.0.0.1:{settings.port}')
    try:
        process=await asyncio.create_subprocess_exec(
            sys.executable,'-B','-m','tools.diagnostic_core_r5','--db',str(settings.db_path),
            *runtime,'--period',period,cwd=BASE.parent,
            stdout=asyncio.subprocess.PIPE)
        allowed={'INVENTARIO','CAPTURA_SQLITE','TRAZABILIDAD_Y_CALIBRACION','EMPAQUETADO','COMPLETO'}
        while line:=await process.stdout.readline():
            message=line.decode('utf-8',errors='replace').strip()
            stage=message.removeprefix('TID_PROGRESS ')
            if message.startswith('TID_PROGRESS ') and stage in allowed:
                app.state.diagnostic_progress=stage
        app.state.diagnostic_status='READY' if await process.wait()==0 else 'ERROR'
    except OSError:
        app.state.diagnostic_status='ERROR'
    except asyncio.CancelledError:
        if process and process.returncode is None:
            process.terminate()
            await process.wait()
        raise


@app.post('/api/diagnostic',status_code=202)
async def start_diagnostic(request:Request,period:str=Query('all',pattern=r'^(all|today|yesterday|3d|7d|30d)$')):
    verify_local_report_request(request)
    if request.headers.get('x-jhonny-report')!='local':
        raise HTTPException(403,detail='PANEL_ACTION_REQUIRED')
    if not app.state.diagnostic_task or app.state.diagnostic_task.done():
        app.state.diagnostic_status='RUNNING'
        app.state.diagnostic_progress='INVENTARIO'
        app.state.diagnostic_period=period
        app.state.diagnostic_task=asyncio.create_task(run_diagnostic(period,cloud=getattr(request.state,'nexus_cloud_owner',False)),name='JHONNY_TOTAL_INTELLIGENCE_DIAGNOSTIC')
    return {'status':app.state.diagnostic_status,'period':app.state.diagnostic_period,
            'progress':app.state.diagnostic_progress}


@app.get('/api/diagnostic')
def diagnostic_status(request:Request):
    verify_local_report_request(request)
    return {'status':app.state.diagnostic_status,'period':app.state.diagnostic_period,
            'progress':app.state.diagnostic_progress}


@app.get('/api/diagnostic/download')
def diagnostic_download(request:Request):
    verify_local_report_request(request)
    path=BASE.parent/'reports'/REPORT_NAME
    if app.state.diagnostic_status!='READY' or path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise HTTPException(404,detail='DIAGNOSTIC_NOT_READY')
    return FileResponse(path,media_type='application/zip',filename=REPORT_NAME,headers={'Cache-Control':'no-store'})


@app.get('/next31', include_in_schema=False)
def legacy_panel():
    return RedirectResponse('/panel')

@app.get('/api/recovery')
@app.get('/api/next31/recovery', include_in_schema=False)
def recovery_status():
    return observer.snapshot()

@app.post('/api/refresh')
async def refresh_live_now():
    return await engine.request_manual_refresh()

@app.get('/api/analysis/overview')
@app.get('/api/next32/overview', include_in_schema=False)
def overview_v32(version:str|None=Query(None,pattern=VERSION_QUERY)):
    global _cached, _cache_at
    selected=version or VERSION
    with _overview_lock:
        current_cache=selected==VERSION
        if not current_cache or _cached is None or time.monotonic()-_cache_at>=15:
            try:
                cohort=app.state.evaluation_v32
                with read_source(settings.db_path) as c:
                    report=overview(c,cohort=cohort,cohort_scope='current',engine_version=selected)
                    report['temporal_history']=audit_temporal(c,include_rows=True,cohort=cohort,
                                                            cohort_scope='current',engine_version=selected)
                report['temporal_history']['goal_details']=report['temporal_history']['goal_details'][-500:]
                if current_cache:
                    _cached, _cache_at = report, time.monotonic()
            except (OSError, ValueError, AttributeError, sqlite3.Error) as error:
                raise HTTPException(503,detail='REPORT_UNAVAILABLE_'+type(error).__name__) from error
        return {**(_cached if current_cache else report),'release':VERSION,'engine_version':VERSION,
                'temporal_observer':temporal.snapshot(),'recovery_observer':observer.snapshot(),
                'model_training_status':'NO_NEW_MODEL_PROMOTED','official_signals':False}

@app.get('/api/analysis/match/{fixture_id}')
@app.get('/api/next32/match/{fixture_id}', include_in_schema=False)
def match_v32(fixture_id:int):
    analysis=engine.analyses.get(fixture_id)
    if not analysis:
        raise HTTPException(404,'Partido sin análisis activo')
    return {'fixture_id':fixture_id,'context':context_summary(analysis),
            'timing':analysis.get('temporal_prediction') or hypothesis(analysis),
            'ft_context_shadow':(((analysis.get('brains') or {}).get('FT') or {}).get('observed_evidence') or {}).get('context_shadow'),
            'count_sensitivity':count_sensitivity(analysis),'ft_window':ft_window((analysis.get('fixture') or {}).get('minute')),
            'official_signals':False,'authority':'NONE','scope':'UNTRAINED_RESEARCH'}

@app.get('/api/status')
def status():
    return {'version':VERSION,'mode':settings.mode,
            'worker_active':engine.active,'ai_enabled':settings.ai_ready,
            'live_ready':settings.live_ready,'official_signals_enabled':False,'openai_web_navigation_enabled':False}

@app.get('/api/dashboard')
def dashboard():return engine.dashboard()

@app.get('/api/health')
def health():return engine.health()

@app.get('/api/readiness')
def readiness():
    from .readiness import report
    return report(store,engine.analyses,settings)

@app.get('/api/event-ledger')
def event_ledger(limit:int=Query(100,ge=1,le=500),
            brain:str=Query('all',pattern='^(all|GOLES|FT|CORNERS)$'),
            event_type:str=Query('all',pattern='^(all|GOALS_OVER|NO_MORE_GOALS|UNDER_LINE|CORNERS_OVER)$'),
            state:str=Query('all',pattern='^(all|PENDING|WON|LOST|VOID)$'),
            period:str=Query('all',pattern='^(all|today|yesterday|3d|7d|30d|day3|day7)$'),
            cohort:str=Query('default',pattern='^(default|current|archive|all)$'),
            version:str|None=Query(None,pattern=VERSION_QUERY)):
    from .event_ledger import report
    evaluation=getattr(app.state,'evaluation_v32',None)
    scope=('current' if getattr(app.state,'next32_integrated_panel',False) else 'all') if cohort=='default' else cohort
    if version:
        scope='current'
    return report(store,limit,brain=brain,event_type=event_type,status=state,period=period,cohort=evaluation,
                  cohort_scope=scope,engine_version=version or VERSION,include_reference_alias=False)

@app.get('/api/news/{fixture_id}')
def news_evidence(fixture_id:int):
    from .news_evidence import load_for_fixture
    fixture=store.fixture(fixture_id)
    if fixture is None:raise HTTPException(404,'Fixture not found')
    return load_for_fixture(fixture)

@app.get('/api/matches')
def matches():return engine.dashboard()['matches']

@app.get('/api/matches/{fixture_id}')
def match(fixture_id:int):
    a=engine.analyses.get(fixture_id)
    if not a:raise HTTPException(404,'Not tracked or not active')
    return a

@app.get('/api/replay/{fixture_id}')
def replay(fixture_id:int):
    f=store.fixture(fixture_id)
    if not f:raise HTTPException(404,'Not found')
    return {'fixture_id':fixture_id,'observations':store.snapshots(fixture_id),
       'decisions':store.decisions_for_fixture(fixture_id),
       'old_historical_db_not_merged':True}

@app.get('/api/history')
def history(limit:int=Query(50,ge=1,le=200),
            kind:str=Query('all',pattern='^(all|candidates|observations)$'),
            brain:str=Query('all',pattern='^(all|GOLES|FT|CORNERS)$')):
    rows=store.recent_decisions(max(500,limit))
    if kind=='candidates':
        rows=[x for x in rows if any(b.get('state')=='CANDIDATE' for b in
                                  (x.get('brains') or {}).values())]
    if kind=='observations':
        rows=[x for x in rows if not any(b.get('state')=='CANDIDATE' for b in
                                      (x.get('brains') or {}).values())]
    if brain!='all':
        rows=[x for x in rows if (x.get('brains') or {}).get(brain,{}).get('state')=='CANDIDATE'
              or kind=='all' and brain in (x.get('brains') or {})]
    return {'scope':'SHADOW_MODEL_DECISIONS_NOT_OFFICIAL_SIGNALS',
      'entries':rows[:limit], 'sampled_recent_records':len(rows),
      'legacy_history_imported':False}

@app.get('/api/results')
def results(limit:int=Query(100,ge=1,le=300),
            brain:str=Query('all',pattern='^(all|GOLES|FT|CORNERS)$'),
            state:str=Query('all',pattern='^(all|PENDING|WON|LOST|VOID)$'),
            period:str=Query('all',pattern='^(all|today|yesterday|3d|7d|30d|day3|day7)$')):
    return result_report(store,limit=limit,brain=brain,status=state,period=period)

@app.get('/api/results/daily-summary')
def result_days():
    return daily_overview(store)

@app.get('/api/market-observations')
def market_observations(fixture_id:int=Query(...,ge=1),limit:int=Query(150,ge=1,le=500)):
    return {'scope':'OBSERVED_PRICES_ONLY_NOT_OFFICIAL_VALUE',
            'fixture_id':fixture_id,'entries':store.market_observations(fixture_id,limit),
            'warning':'Quote timestamps may be unverified. No historical entry price is invented.'}

@app.get('/api/results/{entry_id}')
def result_entry(entry_id:int):
    row=result_detail(store,entry_id)
    if row is None:raise HTTPException(404,'Result entry not found')
    return row

@app.get('/api/scanner')
def scanner():
    return engine.scan_plan

@app.get('/api/next2/scan-history')
def next2_scan_history(limit:int=Query(10,ge=1,le=50),expand:bool=False):
    """Read-only historic selection ledger, INCLUDING dismissed fixtures."""
    return {'version':VERSION,'entries':store.scan_history(limit,expand),
            'scope':'ALL_ELIGIBILITY_AND_SCHEDULER_DECISIONS_NOT_A_SUCCESS_METRIC'}

@app.get('/api/next2/pre-candidates')
def next2_pre_candidates():
    return {'version':VERSION,'entries':engine.dashboard()['pre_candidates'],
            'warning':'Pre-candidates are research priorities, NOT betting signals.'}

@app.get('/api/next2/capabilities')
def next2_capabilities():
    return {'version':VERSION,'source':'CURRENT_RUNTIME',
       'data_intelligence':{'competition_id_verification':True,
         'scout_enabled':settings.scout_enabled,'time_source_verified_by_provider':False,
         'legacy_history_read_compatibility':True,
         'provisional_score_correction_guard':True,
         'historical_candidate_selection_logged':True},
       'models':{'goal_context_prior':'UNTRAINED_BILATERAL_SHRINKAGE',
         'corner_temporal':'UNTRAINED_RATE_BLEND',
         'ft_calibration':'NOT_CALIBRATED', 'official_signals':False},
       'openai':{'web_navigation':False,'scout_daily_budget':settings.scout_ai_daily_reserve,
         'first_review_cooldown_seconds':0,'repeat_cooldown_seconds':300},
       'next21':{'material_event_priority':True,'coverage_verification_by_id_season':True,
         'scout_fairness':True,'forced_master_refresh_bypasses_cache':True},
       'next22':{'strong_freeze_requires_bilateral_research':True,
         'season_asof_profiles_after_live_candidate':True,
         'league_profile_descriptive_only':True,'ai_no_call_reason_trace':True,
         'calibration_metrics_read_only':True,'models_trained_and_calibrated':False,
         'price_execution_certified':False},
       'master_authority':'NO_BET_UNTIL_PROSPECTIVE_VALIDATION'}

@app.get('/api/next21/diagnostics')
def next21_diagnostics():
    """Read-only investigation progress; never requests paid provider data."""
    from collections import Counter
    from .live_priority import recent_material
    from .datatruth import now as utc_now, parse_ts
    from datetime import datetime,timezone
    plan=engine.scan_plan or {}
    items=list(engine.analyses.values())
    active=list(engine.store.fixtures())
    active=[f for f in active if (f.get('fixture') or {}).get('status',{}).get('short')
            in ('1H','2H','LIVE','ET','BT','P') and
            (lambda d: d is not None and 0<=(datetime.now(timezone.utc)-d).total_seconds()<=210)(
                parse_ts(f.get('_next_seen_at')))]
    coverage_counts=Counter(classify(f)['status'] for f in active)
    now_day=datetime.now(timezone.utc).date().isoformat()
    openai_reviews=[r for r in store.recent_reviews(200) if r['at'].startswith(now_day)
                    and r['status']=='SUCCESS']
    openai_by_brain=dict(Counter((r.get('answer') or {}).get('focus_brain') or 'UNSPECIFIED'
                   for r in openai_reviews))
    return {'version':VERSION,'scope':'LIVE_LOCAL_ONLY_SHADOW',
      'utc_at':utc_now(),'scanner':{'cycles':engine.cycles,
          'selected_ids':plan.get('selected_ids') or [],
          'status_counts':plan.get('status_counts') or {},
          'active_fixtures':len(active),'coverage':dict(coverage_counts),
          'recent_material_change_fixtures':sum(bool(recent_material(f)) for f in active)},
      'analysis':{'pre_candidates':sum((x.get('scout') or {}).get('state')=='PRE_CANDIDATE' for x in items),
          'strong_by_brain':{name:sum((x.get('brains') or {}).get(name,{}).get('state')=='CANDIDATE'
                                       for x in items) for name in ('GOLES','FT','CORNERS')},
          'unverified_model_probabilities':True},
      'openai':{'reviews_today_utc':len(openai_reviews),'reviews_by_brain_today_utc':openai_by_brain,
          'scout_reviews_today_utc':store.scout_reviews_today(),
          'inflight_investigations':len(engine._enrichment_running),
          'pending_master_checks':len(engine._pending_rechecks)},
      'restrictions':{'official_signals':False,'price_execution_certified':False,
          'probabilities_calibrated':False,'no_missing_data_inferred_as_zero':True},
      'note':'More pre-candidates do NOT imply more strong opportunities; unknown provider coverage remains REVIEW.'}

@app.get('/api/reviews')
def reviews():
    return {'scope':'EXTERNAL_REVIEWS_SHADOW_ONLY',
            'entries':store.recent_reviews(50),'providers':engine.health()['openai'],
            'warning':'Configured is not a verified successful response.',
            'collaboration':store.collaborations(limit=80),
            'budget':engine.health()['openai_budget'],
            'daily_impact':build_daily_impact(store)}

@app.get('/api/next22/diagnostics')
def next22_diagnostics():
    """Read-only, no remote calls or new expenses."""
    from collections import Counter
    stages=Counter((a.get('candidate_lifecycle') or {}).get('state','NOT_CLASSIFIED')
                   for a in engine.analyses.values())
    events=store.ai_dispatch_history(limit=200)
    return {'version':VERSION,'scope':'SHADOW_RESEARCH_ORCHESTRATION_NOT_SIGNALS',
        'candidate_lifecycle':dict(stages),
        'research_pending':engine.dashboard().get('research_pending',[]),
        'ai_dispatch_recent_reasons':dict(Counter(e['reason'] for e in events)),
        'ai_dispatch_recent':events[:30],
        'league_context_policy':'DESCRIPTIVE_NO_COUNTRY_COEFFICIENT_WITHOUT_TRAINING',
        'calibration_policy':'NO_TRAINING_FROM_FOUR_OR_FIVE_PREDICTIONS',
        'market_policy':('LIVE_REFERENCE_DISPLAY_ONLY' if getattr(app.state,'next32_integrated_panel',False) else 'DISABLED_BY_USER_POLICY'),
        'official_signals_enabled':False,'openai_web_navigation_enabled':False}

@app.get('/api/next22/ai-dispatch')
def next22_ai_dispatch(limit:int=Query(100,ge=1,le=500)):
    return {'version':VERSION,'scope':'LOCAL_SCHEDULER_DECISIONS_ONLY',
            'entries':store.ai_dispatch_history(limit)}

@app.get('/api/next22/calibration')
def next22_calibration():
    from .calibration_lab import report as calibration_report
    return calibration_report(store)

@app.get('/api/ai-collaboration')
def ai_collaboration(fixture_id:int|None=None,limit:int=Query(100,ge=1,le=300)):
    return {'scope':'EVIDENCE_AUDIT_ONLY_NOT_AUTOMATED_BETS',
            'entries':store.collaborations(fixture_id=fixture_id,limit=limit),
            'verified_reviews':store.recent_reviews(50),
            'budget':engine.health()['openai_budget'],
            'daily_impact':build_daily_impact(store),
            'note':'Master can maintain NO BET after a useful OpenAI review; no web tools are enabled.'}

@app.get('/api/final-verification')
def final_verification():
    return engine.final_verifier.status(limit=100)

@app.get('/api/coverage')
def coverage():
    output=[]
    for f in store.fixtures():
        c=classify(f)
        shots=store.snapshots(f['fixture']['id'],limit=50)
        q=evaluate(f,shots)
        m=momentum(shots,(f.get('fixture',{}).get('status') or {}).get('elapsed'),fixture=f)
        research=f.get('_next_research') or {}
        observed_events=f.get('_next_events') or {}
        context=(engine.analyses.get(f['fixture']['id']) or {}).get('evidence_context') or {}
        models={k:d.get('model_validation') for k,d in
                (engine.analyses.get(f['fixture']['id'],{}).get('brains') or {}).items()}
        output.append({**c,'per_brain':per_brain(f,c,q,m,model_validation=models),
                       'competition_context':competition_context(f),
                       'verification':f.get('_next_competition_verification'),
                       'context_coverage':{
                          'prematch':{side:((research.get('teams') or {}).get(side) or {}).get('actual_sample')
                                      for side in ('home','away')},
                          'events_status':(context.get('events') or {}).get('status','NOT_INVESTIGATED'),
                          'events_source':observed_events.get('source'),
                          'event_timestamp_verified':False,
                          'scope':'OBSERVED_FIXTURE_DATA_NOT_LEAGUE_COVERAGE_GUARANTEE'},
                       'fixture_id':f['fixture']['id'],'teams':[
          f.get('teams',{}).get(s,{}).get('name') for s in ('home','away')]})
    return {'policy':'VERIFIED_ELIGIBLE_WITH_ADULT_FRIENDLIES','catalog_entries':len(load_catalog()),
            'fixtures':output,'observed_competitions':summary(store,model_validation={
                 ident:{k:d.get('model_validation') for k,d in a['brains'].items()}
                 for ident,a in engine.analyses.items()}),
            'warning':'Observed sample is not a provider coverage guarantee; UNKNOWN requires validation before deep spend.',
            'no_web_navigation':True}


@app.get('/api/ai-impact')
def ai_impact(day:str|None=Query(None,pattern=r'^\d{4}-\d{2}-\d{2}$')):
    # Read-only report from recorded OpenAI and Master events; never makes API calls.
    return build_daily_impact(store,day=day)

@app.get('/api/ai-impact/{fixture_id}')
def ai_impact_fixture(fixture_id:int):
    return fixture_impact(store,fixture_id)

@app.get('/api/config/public')
def public_config():
    return {'mode':settings.mode,'tick_seconds':settings.tick_sec,
     'max_signals':settings.max_signals,'discovery_seconds':settings.discovery_ttl,
     'stats_seconds':settings.stats_ttl,'api_daily_limit':settings.daily_limit,
     'source':'LOCAL_ENV_NOT_EXPOSED','openai_web_navigation_enabled':False,
     'context_events_daily_cap':settings.context_events_daily_cap,
     'scout_enabled':settings.scout_enabled,
     'concurrent_enrichments':settings.concurrent_enrichments}
