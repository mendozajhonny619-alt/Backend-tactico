import json,os,subprocess,sys,sqlite3,hashlib
from datetime import datetime,timezone,timedelta
from pathlib import Path
from types import SimpleNamespace
from elite_next.temporal_v32 import hypothesis,goal_chronology,ft_window,count_sensitivity,context_summary
from elite_next.openai_review import Reviewer
from elite_next.ai_contracts import resolve,validate_references
from elite_next.event_ledger import certified_progress_v32
from elite_next.audit_v32 import read_source,overview,audit_temporal
from elite_next.temporal_runtime_v32 import init,cycle
from elite_next.storage import Store
ROOT=Path(__file__).resolve().parents[1]

def data():
    q={'state':'HIGH','clock':{'usable':True},'goals_usable':True,'corners_usable':True,'temporal_evidence_usable':True,'global_problems':[]}
    m={str(w):{'temporal_verified':True,'verified_fields':{'shots_total':True,'shots_on':True,'xg':True,'corners':True},'exposure_minutes':w,'start_snapshot_id':100-w,'deltas':{'home':{'shots_total':4,'shots_on':2,'xg':.5,'corners':2},'away':{'shots_total':2,'shots_on':1,'xg':.3,'corners':1}}} for w in (5,10)}
    g={'remaining_total':1.5,'horizon':{'remaining_minutes':60,'reason':'ADDED_TIME_UNMODELED'}}
    return {'fixture_id':1,'fixture':{'minute':30,'period':'1H','score':{'home':0,'away':0}},'entry_minute':30,'entry_score':{'home':0,'away':0},'quality':q,'momentum':m,'forecast':g,'observed_stats':{'home':{'corners':3},'away':{'corners':3}},'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','forecast':g,'event_contract':{'event_type':'GOALS_OVER'}},'FT':{'forecast':g},'CORNERS':{'forecast':{'current':6,'remaining_mu':2,'market_lines':{'7.5':{'p_over':.6}}}}}}

def test_goal_horizon_monotonic_and_no_cross_half():
    a=data();h=hypothesis(a);assert h['status']=='EXPERIMENTAL';assert h['horizons']['5']['p_reference']<h['horizons']['10']['p_reference']<h['horizons']['15']['p_reference'];assert h['authority']=='NONE'
    a['entry_minute']=35;assert hypothesis(a)['horizons']['15']['status']=='PERIOD_BOUNDARY'

def test_missing_xg_never_zero_and_unsafe_windows_block():
    a=data();a['momentum']['10']['verified_fields']['xg']=False;assert hypothesis(a)['horizons']['15']['p_xg_challenger'] is None
    a['momentum']['5']['verified_fields']['shots_on']=False;assert hypothesis(a)['status']=='INSUFFICIENT_EVIDENCE'

def test_reconcile_nominal_and_boundary():
    a=data();raw={'fixture':{'status':{'short':'FT'}},'goals':{'home':1,'away':0},'teams':{'home':{'id':1},'away':{'id':2}},'score':{'halftime':{'home':1,'away':0}},'events':[{'type':'Goal','detail':'Normal Goal','team':{'id':1},'time':{'elapsed':40,'extra':None}}]}
    t=goal_chronology(a,raw,{'final_score':raw['goals']});assert t['horizons']=={'5':0,'10':None,'15':1};assert t['delay']==10
    raw['events']=[];assert goal_chronology(a,raw,{'final_score':raw['goals']})['status']=='UNKNOWN'

def test_ft_window_and_sensitivity():
    assert [ft_window(n) for n in (59,60,69,74,75,80,81)]==['OBSERVE','EARLY_EVIDENCE_60_74','EARLY_EVIDENCE_60_74','EARLY_EVIDENCE_60_74','PREFERRED_75_80','PREFERRED_75_80','LATE_HIGH_SCRUTINY']
    s=count_sensitivity(data());p=s['ft_added_time'];assert p[0]['p_score_stays']>p[1]['p_score_stays']>p[2]['p_score_stays'];assert s['corner_dispersion']['line']==7.5;assert 0<s['corner_dispersion']['p_negative_binomial']<1

def test_dossier_catalog_actual_paths_and_stable_prelim():
    r=Reviewer(SimpleNamespace(),None);a=data();_,d0=r.dossier(1,a);r.next32_protocol=True;blob,d=r.dossier(1,a);doc=json.loads(blob);assert d!=d0;assert doc['reference_catalog'];assert all(resolve(doc,p)[0] and resolve(doc,p)[1] is not None for p in doc['reference_catalog']);assert validate_references({'status':'CONSISTENT','evidence_refs':doc['reference_catalog'][:1]},doc)['valid'];assert r.dossier(1,a)[1]==d
    assert len(blob.encode())<=20000

def test_reentry_rejects_stale_or_same_snapshot():
    a=data();a['data_provenance']={'stats_received_at':datetime.now(timezone.utc).isoformat(),'source_fresh':True,'snapshot_id':2};entry={'provenance':{'snapshot_id':1}};assert certified_progress_v32(a,'CORNERS',entry)
    a['data_provenance']['snapshot_id']=1;assert not certified_progress_v32(a,'CORNERS',entry)
    a['data_provenance']['snapshot_id']=3;a['data_provenance']['stats_received_at']=(datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat();assert not certified_progress_v32(a,'CORNERS',entry)

def test_observer_starts_empty_and_read_only(tmp_path):
    p=tmp_path/'source.sqlite';Store(p).init();before=hashlib.sha256(p.read_bytes()).hexdigest();side=tmp_path/'side.sqlite';init(p,side);r=cycle(p,side);assert r['status']=='RUNNING' and r['closed_captures']==0 and r['provider_calls']==0;assert hashlib.sha256(p.read_bytes()).hexdigest()==before
    with read_source(p) as c:assert overview(c)['periods']['all']['summary']['hit_rate'] is None;assert audit_temporal(c)['total_contracts']==0

def test_integrated_routes(tmp_path):
    env=dict(os.environ,JE_MODE='demo',JE_OPENAI_ENABLED='false',JE_OFFLINE_TEST='true',JE_DATA_DIR=str(tmp_path))
    code='''from fastapi.testclient import TestClient
from elite_next.app import app,engine,store
with TestClient(app) as c:
 assert '3.4.0 SHADOW' in c.get('/panel').text
 for p in ('/assets/panel.js','/assets/panel.css','/api/next32/overview','/api/recovery'):
  assert c.get(p).status_code==200,p
 x=c.get('/api/next32/overview').json();assert x['official_signals'] is False and x['model_training_status']=='NO_NEW_MODEL_PROMOTED'
 assert engine.reviewer.next32_protocol and store.strict_progress_v32
 assert c.get('/api/next32/match/99999999').status_code==404
'''
    subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=env,check=True,capture_output=True,text=True,timeout=30)

def test_prospective_seal_and_reconciliation(tmp_path):
    from elite_next.storage import jd,utcnow
    p=tmp_path/'source.sqlite';store=Store(p);side=tmp_path/'side.sqlite';init(p,side)
    a=data();raw={'fixture':{'id':1,'status':{'short':'1H','elapsed':30}},'goals':a['entry_score']}
    with store.conn() as c:
        c.execute('INSERT INTO fixture VALUES(?,?,?)',(1,jd(raw),utcnow()))
        c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json) VALUES(?,?,?,?,?,?,?)',('t1',1,'GOLES','GOALS_OVER','REGULATION_90_PLUS',utcnow(),jd(a)))
    x=cycle(p,side);assert x['captured_eligible']=={'GOLES':1} and x['closed_captures']==0
    raw={'fixture':{'id':1,'status':{'short':'FT'}},'goals':{'home':1,'away':0},'teams':{'home':{'id':1},'away':{'id':2}},'score':{'halftime':{'home':1,'away':0}},'events':[{'type':'Goal','detail':'Normal Goal','team':{'id':1},'time':{'elapsed':33}}]}
    with store.conn() as c:
        c.execute('UPDATE fixture SET raw_json=? WHERE id=1',(jd(raw),));c.execute("UPDATE decision_event_v3 SET status='WON',outcome_json=?,settled_at=? WHERE id=1",(jd({'final_score':raw['goals']}),utcnow()))
    x=cycle(p,side);assert x['closed_captures']==1 and x['horizons']['15']['within']==1
    with store.conn() as c:c.execute("UPDATE decision_event_v3 SET status='PENDING',settled_at=NULL WHERE id=1")
    assert cycle(p,side)['closed_captures']==0
