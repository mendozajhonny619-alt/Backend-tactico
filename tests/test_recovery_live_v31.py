import copy
import json
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from elite_next.brains import _contract
from elite_next.datatruth import normalize_stats
from elite_next.opportunity_policy_v31 import eligible
from elite_next.recovery_runtime_v31 import RecoveryWorker
from elite_next.storage import Store
from tools.audit_opportunity_recovery_v31 import sha
from tools.collect_policy_v31 import policy_init,policy_capture,policy_report
from tools.collect_opportunity_sample_v31 import reconcile
from test_opportunity_recovery_v31 import T,at,example,add_decision,add_final


def early(store):
    a=example(store); f=a['fixture']; f.update(period='1H',minute=25,extra=None)
    identity={k:f[k] for k in ('fixture_id','league_id','season','kickoff','home_team_id','away_team_id')}
    refs=[]; obs=[]
    for i,(h,v) in enumerate([(2,3),(2,3),(3,3),(3,4),(4,4),(4,4)]):
        t=-600+i*120; raw=[{'team':{'id':team},'statistics':[{'type':'Total Shots','value':8},{'type':'Shots on Goal','value':3},{'type':'Corner Kicks','value':corners}]} for team,corners in ((1,h),(2,v))]
        stats=normalize_stats(raw,1,2); prov={'origin':'API_FOOTBALL_HTTP','source_fresh':True,'cache_hit':False,'received_at':at(t)}
        oid=store.record_observation('fixtures/statistics',raw,fixture_id=100,received_at=at(t),provenance=prov)
        p={**prov,'observation_id':oid,'clock_received_at':at(t-10),'period':'1H','session_id':'early','fixture_identity':identity}
        sid=store.add_snapshot(100,15+2*i,f['score'],stats,received_at=at(t),provenance=p); refs.append(sid);obs.append(oid)
    a.update(data_provenance={**p,'snapshot_id':sid,'stats_received_at':at()},snapshot_fingerprint=store.snapshots(100)[-1]['fingerprint'],observed_stats=stats,data_observed_at=at())
    a['quality']['corners_usable']=True
    a['coverage_matrix']['CORNERS']={'state':'DATA_READY','ready':True,'reasons':[],'verified_temporal_window':True}
    a['brains']['CORNERS'].update(state='OBSERVE',strength='UNCONFIRMED',reason='CORNER_WAIT_MINUTE_SAMPLE',event_contract=_contract('CORNERS_OVER',9.5,f['score'],25,current_corners=8),observed_evidence={'temporal_window_verified':True,'corners_10m':3})
    a['momentum']={'10':{'phase':'1H','temporal_verified':True,'verified_fields':{'corners':True},'snapshot_ids':refs,'observation_ids':obs,'start_snapshot_id':refs[0],'end_snapshot_id':refs[-1],'exposure_minutes':10,'deltas':{'home':{'corners':2},'away':{'corners':1}}}}
    return a

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.store=Store(self.root/'champion'/'data'/'live.sqlite');self.db=self.store.path;self.lab=self.root/'observer'/'policy.sqlite';self.a=early(self.store)
    def tearDown(self):self.tmp.cleanup()
    def clock(self,s): return lambda:T+timedelta(seconds=s)
    def init(self):policy_init(self.db,self.lab,clock=self.clock(1))
    def test_frozen_policy_and_verified_window(self):
        self.init(); add_decision(self.store,self.a); before=sha(self.db)
        with patch('socket.socket',side_effect=AssertionError('network forbidden')):
            self.assertEqual(policy_capture(self.db,self.lab,clock=self.clock(10))['POLICY_MATCH'],1)
        self.assertEqual(before,sha(self.db)); self.assertEqual(policy_report(self.lab)['fixtures'],1)
        add_final(self.store,100); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(policy_report(self.lab)['counts'],{'WON':1})
        with self.store.conn() as c: self.assertEqual(c.execute('SELECT count(*) FROM decision_event_v3').fetchone()[0],0)
    def test_only_minute_gate_and_minimum_intensity(self):
        for changes in ('minute','weak','missing','unsafe','probability','contract','matrix'):
            a=copy.deepcopy(self.a)
            if changes=='minute': a['fixture']['minute']=30
            if changes=='weak': a['momentum']['10']['deltas']['home']['corners']=1
            if changes=='missing': a['momentum']['10']['verified_fields']['corners']=False
            if changes=='unsafe': a['quality']['global_problems']=['VAR']
            if changes=='probability': a['brains']['CORNERS']['probability']=.59
            if changes=='contract': a['brains']['CORNERS']['event_contract']['line']=8.5
            if changes=='matrix':a['coverage_matrix']['CORNERS']['reasons'].append('CORNERS_10_MIN_WINDOW_NOT_CERTIFIED')
            self.assertFalse(eligible(a,'VERIFIED_LINKS'),changes)
    def test_tampered_window_deltas_or_raw_payload(self):
        self.init(); a=copy.deepcopy(self.a);a['momentum']['10']['deltas']['home']['corners']=3;a['brains']['CORNERS']['observed_evidence']['corners_10m']=4
        add_decision(self.store,a); self.assertEqual(policy_capture(self.db,self.lab,clock=self.clock(10))['EVIDENCE_NOT_CERTIFIED'],1)
        with self.store.conn() as c:c.execute('UPDATE observation_v3 SET payload_json=? WHERE id=?',('[]',self.a['momentum']['10']['observation_ids'][0]))
        add_decision(self.store,self.a,6);self.assertEqual(policy_capture(self.db,self.lab,clock=self.clock(11))['EVIDENCE_NOT_CERTIFIED'],1)
        self.assertEqual(policy_report(self.lab)['fixtures'],0)
    def test_no_duplicates_even_if_analysis_changes(self):
        self.init();add_decision(self.store,self.a);policy_capture(self.db,self.lab,clock=self.clock(10));a=copy.deepcopy(self.a);a['note']='another';add_decision(self.store,a,6)
        self.assertEqual(policy_capture(self.db,self.lab,clock=self.clock(11))['DUPLICATE_FIXTURE'],1);self.assertEqual(policy_report(self.lab)['fixtures'],1)
    def test_no_historical_or_future_enrollment(self):
        add_decision(self.store,self.a,0);self.init();a=copy.deepcopy(self.a);a['note']='future';add_decision(self.store,a,200);policy_capture(self.db,self.lab,clock=self.clock(10));self.assertEqual(policy_report(self.lab)['fixtures'],0)
    def test_policy_metadata_mismatch(self):
        self.init()
        with sqlite3.connect(self.lab) as c:c.execute('UPDATE meta SET v=? WHERE k=?',(json.dumps('bad'),'policy_hash'))
        with self.assertRaises(ValueError):policy_capture(self.db,self.lab,clock=self.clock(10))
    def test_worker_wal_and_pause(self):
        worker=RecoveryWorker(self.db,self.root/'champion',self.root/'worker')
        with self.store.conn() as keeper:
            keeper.execute('SELECT name FROM sqlite_master LIMIT 1').fetchone()
            self.assertFalse(keeper.in_transaction)
            worker.cycle(0);self.assertEqual(worker.snapshot()['status'],'RUNNING')
            worker.pause.touch();worker.cycle(1);self.assertEqual(worker.snapshot()['status'],'PAUSED_BY_USER')
            worker.pause.unlink();worker.cycle(2);self.assertEqual(worker.snapshot()['status'],'RUNNING')
        self.assertFalse(Path(str(self.db)+'-wal').exists())
    def test_worker_failure_is_contained(self):
        worker=RecoveryWorker(self.db,self.root/'champion',self.root/'worker')
        worker.cycle(0);self.assertEqual(worker.snapshot()['status'],'DEGRADED_CHAMPION_UNCHANGED')
        self.assertEqual(worker.snapshot()['authority'],'NONE')

if __name__=='__main__':unittest.main()
