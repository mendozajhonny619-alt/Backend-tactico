"""Synthetic 1A checks: no network, no credentials, no live installation."""
import copy
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from elite_next.version import VERSION
from elite_next.storage import Store, jd
from elite_next.datatruth import normalize_stats
from elite_next.brains import _contract
from elite_next.opportunity_recovery import classify, contract_ok, label
from tools.audit_opportunity_recovery_v31 import run, verify, sha

T=datetime(2026,11,23,0,30,tzinfo=timezone.utc)

def at(seconds=0): return (T+timedelta(seconds=seconds)).isoformat()

def example(store,fid=100,minute=80,score=None):
    score=score or {'home':1,'away':0}
    identity={'fixture_id':fid,'league_id':39,'season':2026,'kickoff':at(-6000),'home_team_id':1,'away_team_id':2}
    raw=[{'team':{'id':i},'statistics':[{'type':'Total Shots','value':8},{'type':'Shots on Goal','value':3},{'type':'Corner Kicks','value':4}]} for i in (1,2)]
    stats=normalize_stats(raw,1,2)
    provider={'origin':'API_FOOTBALL_HTTP','source_fresh':True,'cache_hit':False,'received_at':at()}
    oid=store.record_observation('fixtures/statistics',raw,fixture_id=fid,received_at=at(),provenance=provider)
    p={**provider,'observation_id':oid,'clock_received_at':at(-10),'period':'2H','session_id':'synthetic','fixture_identity':identity}
    sid=store.add_snapshot(fid,minute,score,stats,received_at=at(),provenance=p)
    snap=store.snapshots(fid)[-1]
    total=sum(score.values())
    def desk(brain, event, line, corners=None):
        return {'event_type':event,'state':'CANDIDATE','strength':'STRONG','reason':'TEST_RECORDED_STRONG','probability':.8,'line':line,'event_contract':_contract(event,line,score,minute,current_corners=corners)}
    brains={'GOLES':desk('GOLES','GOALS_OVER',total+.5),'FT':desk('FT','NO_MORE_GOALS',total+.5),'CORNERS':desk('CORNERS','CORNERS_OVER',9.5,8)}
    brains['FT']['secondary_under']={'line':total+1.5,'probability':.9,'event_contract':_contract('UNDER_LINE',total+1.5,score,minute)}
    a={'fixture_id':fid,'versions':{'engine':VERSION},'fixture':{**identity,'period':'2H','minute':minute,'score':score,'demo':False},'coverage':{'eligible':True},'quality':{'state':'HIGH','temporal_evidence_usable':True,'global_problems':[],'clock':{'clock_received_at':at(-10)},'per_brain':{b:{'usable':True} for b in brains}},'coverage_matrix':{b:{'state':'DATA_READY','ready':True,'reasons':[]} for b in brains},'brains':brains,'candidate_lifecycle':{'state':'RESEARCH_READY','ready':True,'freezing_authorized':True},'scout':{'state':'PRE_CANDIDATE'},'data_provenance':{**p,'snapshot_id':sid,'stats_received_at':at()},'data_observed_at':at(),'snapshot_fingerprint':snap['fingerprint'],'observed_stats':stats}
    return a

def add_decision(store,a,seconds=5):
    from elite_next.opportunity_recovery import digest
    raw=jd(a)
    with store.conn() as c:
        cur=c.execute('INSERT INTO decision(fixture_id,analysis_hash,decided_at,payload_json) VALUES(?,?,?,?)',(a['fixture_id'],digest(raw),at(seconds),raw)); return cur.lastrowid

def final_row(**extra):
    return {'score_verified_at':at(2000),'final_home':2,'final_away':0,'score_source':'API_FOOTBALL_FIXTURE_FT','last_provider_status':'FT','last_reason':'VERIFIED','corners_verified_at':at(2001),'final_corners':10,**extra}

def add_final(store,fid,**extra):
    d={'fixture_id':fid,'first_pending_at':at(5),'updated_at':at(2001),**final_row(**extra)}
    with store.conn() as c: c.execute('INSERT INTO final_verification('+','.join(d)+') VALUES('+','.join('?' for _ in d)+')',tuple(d.values()))

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.store=Store(self.root/'source'/'test.sqlite'); self.db=self.store.path
        self.a=example(self.store); self.out=self.root/'reports'/'first'
    def tearDown(self): self.tmp.cleanup()
    def test_source_integrity_and_no_network(self):
        add_decision(self.store,self.a); add_final(self.store,100)
        before=sha(self.db)
        with patch('socket.socket',side_effect=AssertionError('network forbidden')),patch('elite_next.storage.Store.__init__',side_effect=AssertionError('Store on audit forbidden')):
            r=run(self.db,self.out)
        self.assertEqual(sha(self.db),before); self.assertTrue(r['source_unchanged']); self.assertEqual(r['funnel']['linked_capture'],1)
        self.assertEqual(r['counts']['first_group:WON'],2); self.assertEqual(r['counts']['first_group:LOST'],1)
        self.assertEqual(r['counts']['secondary_group:WON'],1)
        self.assertFalse(Path(str(self.db)+'-wal').exists()); self.assertTrue((self.out/'states.csv').is_file())
        with self.store.conn() as c: self.assertEqual(c.execute('SELECT COUNT(*) FROM decision_event_v3').fetchone()[0],0)
    def test_duplicate_observation(self):
        add_decision(self.store,self.a); a=copy.deepcopy(self.a); a['arbitrary_note']='different analysis hash'; add_decision(self.store,a,6)
        r=run(self.db,self.out); self.assertEqual(r['counts']['duplicate_states'],3); self.assertEqual(r['counts']['strong_evaluations'],6); self.assertEqual(r['counts']['first_group:PENDING_LABEL'],3)
    def test_frozen_and_later_contract_match_are_distinct(self):
        add_decision(self.store,self.a)
        d=self.a['brains']['GOLES']; e={'mode':'LIVE_SHADOW','event_contract':d['event_contract'],'entry_minute':80,'provenance':self.a['data_provenance'],'probability':d['probability']}
        with self.store.conn() as c:
            c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json) VALUES(?,?,?,?,?,?,?)',('key',100,'GOLES','GOALS_OVER','REGULATION_90_PLUS',at(6),jd(e)))
        r=run(self.db,self.out); self.assertEqual(r['counts']['state:FROZEN'],1); self.assertEqual(r['ledger']['GOLES/PENDING'],1)
    def test_no_probe_is_not_a_forecast(self):
        self.store.log_scan_plan({'version':'NEXT3_COVERAGE_AND_EVIDENCE_SCAN','total_discovered':1,'rows':[{'fixture_id':222,'status':'WAIT_SLOT','selected':False}]})
        r=run(self.db,self.out); self.assertEqual(r['discovered_without_recorded_statistics_call'],1); self.assertNotIn('first_group:WON',r['counts'])
    def test_research_vs_unknown_capacity(self):
        a=copy.deepcopy(self.a); a['candidate_lifecycle']={'state':'RESEARCH_PENDING','freezing_authorized':False}
        self.assertEqual(classify(a,'GOLES','VERIFIED_LINKS')[0],'STRONG_WAIT_RESEARCH')
        self.assertEqual(classify(self.a,'GOLES','VERIFIED_LINKS')[0],'STRONG_NO_FREEZE_UNKNOWN')
        self.assertEqual(classify(self.a,'GOLES','VERIFIED_LINKS',wait='RECHECK')[0],'STRONG_WAIT_RECHECK')
    def test_hard_gate_even_high_probability(self):
        for issue in ('SCORE_CORRECTION_PENDING','STATISTICS_RECEIPT_OLD','CLOCK_PHASE_MINUTE_CONFLICT'):
            a=copy.deepcopy(self.a); a['quality']['global_problems']=[issue]; a['brains']['GOLES']['probability']=.99
            self.assertEqual(classify(a,'GOLES','VERIFIED_LINKS')[0],'TEMPORAL_UNSAFE')
        self.assertEqual(classify(self.a,'GOLES','MISSING_SNAPSHOT')[0],'UNRECONSTRUCTABLE')
        self.assertEqual(classify(self.a,'GOLES','SESSION_OR_FRESHNESS_UNVERIFIED')[0],'TEMPORAL_UNSAFE')
    def test_no_fabricated_near_rule(self):
        a=copy.deepcopy(self.a); d=a['brains']['GOLES']; d.update(state='OBSERVE',strength='UNCONFIRMED',reason='GOAL_PRESSURE_NOT_STRONG')
        self.assertEqual(classify(a,'GOLES','VERIFIED_LINKS')[0],'NEAR_RULE')
        a['coverage_matrix']['GOLES']={'state':'WAIT_TEMPORAL_EVIDENCE','ready':False,'reasons':['TEMPORAL_SHOTS_NOT_CERTIFIED']}
        self.assertEqual(classify(a,'GOLES','VERIFIED_LINKS')[0],'NO_VALID_DATA')
    def test_contract_tampering(self):
        for b in ('GOLES','FT','CORNERS'):
            a=copy.deepcopy(self.a); d=a['brains'][b]; self.assertTrue(contract_ok(a,b,d)); d['line']+=1; d['event_contract']['line']+=1
            self.assertFalse(contract_ok(a,b,d))
    def test_labels_regular_time_pending_correction(self):
        a=self.a; d=a['brains']['CORNERS']
        self.assertEqual(label(a,'CORNERS',d,final_row(),at(5)),'WON')
        self.assertEqual(label(a,'CORNERS',d,final_row(final_corners=None),at(5)),'PENDING_LABEL')
        self.assertEqual(label(a,'CORNERS',d,final_row(last_provider_status='AET',score_source='API_FOOTBALL_REGULAR_FULLTIME'),at(5)),'UNKNOWN')
        self.assertEqual(label(a,'CORNERS',d,final_row(final_corners=7),at(5)),'UNKNOWN')
        self.assertEqual(label(a,'CORNERS',d,final_row(),at(5),True),'UNKNOWN')
        self.assertEqual(label(a,'GOLES',a['brains']['GOLES'],final_row(score_verified_at=at(-1)),at(5)),'PENDING_LABEL')
        self.assertEqual(label(a,'GOLES',a['brains']['GOLES'],final_row(final_home=0),at(5)),'UNKNOWN')
    def test_raw_hash_and_future_reference(self):
        add_decision(self.store,self.a)
        with self.store.conn() as c:
            c.execute("UPDATE observation_v3 SET payload_json='[]'")
        r=run(self.db,self.out); self.assertEqual(r['source_issues']['RAW_OBSERVATION_UNVERIFIED'],1); self.assertNotIn('first_group:WON',r['counts'])
    def test_future_snapshot_is_rejected(self):
        add_decision(self.store,self.a,-1)
        r=run(self.db,self.out); self.assertEqual(r['source_issues']['RECEIPT_OR_CLOCK_UNSAFE'],1); self.assertEqual(r['counts']['state:TEMPORAL_UNSAFE'],3)
    def test_incomplete_source_and_existing_output(self):
        p=self.root/'empty'/'missing.sqlite'; p.parent.mkdir()
        with sqlite3.connect(p) as c: c.execute('CREATE TABLE junk(x)')
        with self.assertRaisesRegex(ValueError,'Missing source tables'): run(p,self.out)
        self.assertFalse(self.out.exists()); self.out.mkdir()
        with self.assertRaises(ValueError): run(self.db,self.out)
    def test_sidecar_and_protected_path(self):
        with self.assertRaises(ValueError): run(self.db,self.db.parent/'new')
        p=Path(str(self.db)+'-wal'); p.write_bytes(b'test')
        with self.assertRaisesRegex(ValueError,'sidecars'): run(self.db,self.out)
        self.assertEqual(p.read_bytes(),b'test'); p.unlink()
    def test_bolivia_cohort_and_legacy_filter(self):
        add_decision(self.store,self.a); other=copy.deepcopy(self.a); other['versions']={}; add_decision(self.store,other,6)
        r=run(self.db,self.out,'2026-11-22','2026-11-22'); self.assertEqual(r['counts']['decision_rows'],1); self.assertEqual(r['counts']['legacy_or_demo_decisions_excluded'],1)
        r=run(self.db,self.root/'reports'/'next','2026-11-23','2026-11-23'); self.assertNotIn('decision_rows',r['counts'])

if __name__=='__main__': unittest.main()
