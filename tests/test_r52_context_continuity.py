"""R5.2 targeted contracts; no paid providers, no real wagering."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace
import asyncio,json
from unittest.mock import AsyncMock
from elite_next.config import Settings
from elite_next.scanner import build_scan_plan
from elite_next.temporal_v32 import ft_match_context
from elite_next.openai_review import Reviewer
from elite_next.ai_contracts import resolve
from elite_next.storage import Store
from elite_next.engine import EliteEngine

T=datetime(2026,12,6,12,tzinfo=timezone.utc)
FIELDS=('shots_total','shots_on','shots_inside','xg','corners')
def window(w,h=0,a=0,home_on=0,away_on=0):
    return {'verified':True,'temporal_verified':True,'verified_fields':{k:True for k in FIELDS},
      'exposure_minutes':w,'calm_certification':'SUPPORTED_BY_CHANGED_PAYLOAD',
      'deltas':{'home':dict(shots_total=h,shots_on=home_on,shots_inside=0,xg=0,corners=0),
                'away':dict(shots_total=a,shots_on=away_on,shots_inside=0,xg=0,corners=0)}}
def evidence():
    return {'fixture':{'minute':77,'score':{'home':1,'away':0},'period':'2H'},
      'quality':{'state':'HIGH','goals_usable':True,'temporal_evidence_usable':True,
                 'clock':{'usable':True},'field_health':{'red':{'usable':True}}},
      'observed_stats':{'home':{'red':0},'away':{'red':0}},
      'evidence_context':{'events':{'temporally_current':True,'timeline':[]}},
      'momentum':{'5':window(5),'10':window(10),'15':window(15),
                  'adjacent_5':{'verified':True,'verified_fields':{k:True for k in FIELDS},'prior':window(5),'recent':window(5)}},
      'brains':{'FT':{'state':'CANDIDATE','probability':.75,'strength':'STRONG','event_contract':{'event_type':'NO_MORE_GOALS'}}}}

def test_ft_does_not_mutate_baseline_and_recognizes_home_away():
    a=evidence();a['momentum']['5']=window(5,a=2,away_on=1);a['momentum']['10']=window(10,a=2,away_on=1);a['momentum']['15']=window(15,a=2,away_on=1);a['momentum']['adjacent_5']['recent']=window(5,a=2,away_on=1)
    before=deepcopy(a);r=ft_match_context(a)
    assert a==before and r['authority']=='NONE' and r['probability_effect']=='NONE'
    assert r['state']=='AWAY_CHANCE_ACTIVITY' and r['teams']['away']['rhythm']=='RISING'
    assert r['recommendation']=='REASSESS_FT' and not r['qualified_calm']
    assert r['teams']['home']['rhythm']=='STABLE'

def test_ft_calm_is_not_certified_by_missing_or_busy_data():
    a=evidence();assert ft_match_context(a)['qualified_calm']
    a['momentum']['5']['verified_fields']['shots_on']=False
    r=ft_match_context(a);assert r['state']=='INSUFFICIENT_EVIDENCE' and not r['qualified_calm']
    a=evidence();a['quality']['temporal_evidence_usable']=False
    assert ft_match_context(a)['teams']['away']['rates_per_minute']['5']['shots_total'] is None
    a=evidence();a['momentum'].update({'5':window(5,4),'10':window(10,8),'15':window(15,12)})
    a['momentum']['adjacent_5']['prior']=window(5,4);a['momentum']['adjacent_5']['recent']=window(5,4)
    assert not ft_match_context(a)['qualified_calm']
    a=evidence();a['observed_stats']['away']['red']=None
    assert not ft_match_context(a)['qualified_calm']

def test_ft_detects_verified_context_events_and_red_card_without_inventing_transitions():
    a=evidence();a['evidence_context']['events']['timeline']=[{'kind':'SUBSTITUTION','minute':73}]
    r=ft_match_context(a);assert 'RECENT_SUBSTITUTION_REASSESS_CONTEXT' in r['risks'] and r['recommendation']=='REASSESS_FT'
    a['observed_stats']['away']['red']=1
    assert 'RED_CARD_PRESENT_REASSESS_CONTEXT' in ft_match_context(a)['risks']
    assert r['teams']['away']['transition_threat']=='UNKNOWN_NO_DIRECT_TRANSITION_DATA'

def fixture(i,phase='2H',lid=39,name='Premier League'):
    return {'fixture':{'id':i,'status':{'elapsed':76,'short':phase}},'goals':{'home':1,'away':0},
        'league':{'id':lid,'name':name,'country':'England','season':2026},
        'teams':{'home':{'id':10,'name':'A'},'away':{'id':20,'name':'B'}}}

def test_cohort_lease_stable_and_released_on_phase_change():
    f=[fixture(i) for i in range(1,8)];f.append(fixture(90,lid=183,name='League One'))
    a={i:{'scout':{'state':'PRE_CANDIDATE','priority':40-i}} for i in range(1,8)}
    s=Settings(stats_per_tick=3);p=build_scan_plan(f,{},a,s,now=T)
    first=set(p['temporal_cohort_ids']);assert len(first)==3 and len(p['selected_ids'])==3 and 90 not in p['selected_ids']
    a[7]['scout']['priority']=1000
    p2=build_scan_plan(f,{},a,s,now=T+timedelta(seconds=45),previous_plan=p)
    assert set(p2['temporal_cohort_ids'])==first
    retired=next(iter(first));f=[fixture(retired,'HT') if x['fixture']['id']==retired else x for x in f]
    p3=build_scan_plan(f,{},a,s,now=T+timedelta(seconds=90),previous_plan=p2)
    assert retired not in p3['temporal_cohort_ids'] and len(p3['temporal_cohort_ids'])==3
    assert len(p3['selected_ids'])<=3
    p4=build_scan_plan(f,{},a,s,now=T+timedelta(minutes=20),previous_plan=p3,budget_available=False)
    assert not p4['selected_ids'] and all(row['fixture_id']!=90 for row in p4['rows'] if row['selected'])

def test_cohort_simulated_gap_and_budget():
    f=[fixture(i) for i in range(1,13)];a={i:{'scout':{'state':'PRE_CANDIDATE','priority':80-i}} for i in range(1,13)}
    snapshots={};p={};by={};general=0;cohort=None
    for n in range(24):
        now=T+timedelta(seconds=n*45)
        p=build_scan_plan(f,snapshots,a,Settings(stats_per_tick=3),now=now,previous_plan=p)
        if n==0:cohort=set(p['temporal_cohort_ids'])
        assert set(p['temporal_cohort_ids'])==cohort and len(p['selected_ids'])<=3
        general+=p['general_selected_count']
        for ident in p['selected_ids']:
            snapshots[ident]=[{'received_at':now.isoformat()}]
            by.setdefault(ident,[]).append(n*45)
    assert general>0
    assert all(max(b-a for a,b in zip(by[i],by[i][1:]))<=135 for i in cohort)

def test_dossier_keeps_verified_windows_exact_references_and_no_duplicate_forecast():
    a=evidence();a['brains']['FT']['forecast']={'big_raw':'x'*70000}
    a['brains']['FT']['observed_evidence']={'context_shadow':ft_match_context(a)}
    a['master']={'candidate_review':{'evidence_by_brain':{'big_raw':'x'*70000},'status':'OBSERVE'}}
    r=Reviewer(SimpleNamespace(),None);r.next32_protocol=True
    blob,d=r.dossier(1,a);obj=json.loads(blob)
    assert len(blob.encode())<=20000 and 'forecast' not in obj['brains']['FT']
    assert 'evidence_by_brain' not in obj['master_initial']['candidate_review']
    assert all(k in obj['momentum'] for k in ('5','10','15','adjacent_5'))
    assert obj['brains']['FT']['observed_evidence']['context_shadow']['authority']=='NONE'
    assert all(resolve(obj,p)[0] for p in obj['reference_catalog'])
    assert r.dossier(1,a)[1]==d

def test_health_no_full_sqlite_scan_and_candidate_selection_no_dashboard(tmp_path):
    store=Store(tmp_path/'demo.sqlite');e=EliteEngine(Settings(mode='demo'),store)
    def blocked():raise AssertionError('Full SQLite scan or dashboard invoked in the hot path')
    store.quick_integrity=blocked;e.dashboard=blocked
    try:
        assert 'VERIFICAR_SISTEMA.bat' in e.health()['database_integrity']
        assert e._top_candidate_ids()==set()
    finally:asyncio.run(e.provider.close())
