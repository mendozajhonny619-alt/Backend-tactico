"""Phase 1B safety and prospective bookkeeping, with synthetic fixture data."""
import copy
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from elite_next.storage import Store, jd
from elite_next.opportunity_recovery import BRAINS, classify
from elite_next.opportunity_sampling_v31 import draw, group_key, stratum
from tools.collect_opportunity_sample_v31 import init, capture, reconcile, report, source
from tools.audit_opportunity_recovery_v31 import sha
from test_opportunity_recovery_v31 import T, at, example, add_decision, add_final


class ProspectiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.store=Store(self.root/'champion'/'data'/'live.sqlite'); self.db=self.store.path
        self.lab=self.root/'laboratory'/'sample.sqlite'; self.a=example(self.store)
        # A deterministic test seed for which the three synthetic groups are included.
        for i in range(1000):
            seed=f'{i:064x}'
            if all(draw(seed,group_key(100,b,self.a['brains'][b]['event_contract']),stratum(self.a,b,*classify(self.a,b,'VERIFIED_LINKS')))[0] for b in BRAINS):
                self.seed=seed; break
    def tearDown(self): self.tmp.cleanup()
    def clock(self,seconds): return lambda:T+timedelta(seconds=seconds)
    def start(self):
        with patch('tools.collect_opportunity_sample_v31.secrets.token_hex',return_value=self.seed):
            return init(self.db,self.lab,clock=self.clock(1))
    def enroll(self):
        self.start(); add_decision(self.store,self.a); return capture(self.db,self.lab,clock=self.clock(10))
    def groups(self):
        with sqlite3.connect(self.lab) as c:
            c.row_factory=sqlite3.Row; return [dict(x) for x in c.execute('SELECT * FROM groups_v31 ORDER BY id')]
    def labels(self):
        with sqlite3.connect(self.lab) as c:
            return dict(c.execute('SELECT g.brain,l.state FROM label_v31 l JOIN groups_v31 g ON g.id=l.group_id ORDER BY l.id'))
    def raw_final(self,seconds=2000,score=None,status='FT',valid=True):
        f=self.a['fixture']; score=score or {'home':2,'away':0}
        with self.store.conn() as c:
            cid=c.execute("INSERT INTO call_log(called_at,provider,endpoint,fixture_id,status) VALUES(?,?,?,?,?)",(at(seconds-1),'api-football','fixtures',100,'SUCCESS')).lastrowid
        match={'fixture':{'id':100,'date':f['kickoff'],'status':{'short':status}},'league':{'id':f['league_id'],'season':f['season']},'teams':{'home':{'id':f['home_team_id']},'away':{'id':f['away_team_id']}},'goals':score,'score':{'fulltime':score}}
        if not valid: match['teams']['away']['id']=999
        return self.store.record_observation('fixtures',[match],fixture_id=100,received_at=at(seconds),provenance={'origin':'API_FOOTBALL_HTTP','source_fresh':True,'cache_hit':False,'received_at':at(seconds),'params':{'id':100},'call_id':cid})
    def test_source_unchanged_network_forbidden(self):
        self.start(); add_decision(self.store,self.a); before=sha(self.db)
        with patch('socket.socket',side_effect=AssertionError('network')),patch('elite_next.storage.Store.__init__',side_effect=AssertionError('Store forbidden')):
            stats=capture(self.db,self.lab,clock=self.clock(10)); reconcile(self.db,self.lab,clock=self.clock(20))
        self.assertEqual(stats['GROUP_INCLUDED'],3); self.assertEqual(sha(self.db),before)
        self.assertEqual(report(self.lab)['counts']['PENDING_LABEL'],3)
        with self.store.conn() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM decision_event_v3').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM candidate_result').fetchone()[0],0)
    def test_historical_watermark_and_stale_future(self):
        add_decision(self.store,self.a,0); self.start(); a=copy.deepcopy(self.a); a['note']='stale'; add_decision(self.store,a,5)
        a['note']='future'; add_decision(self.store,a,200)
        stats=capture(self.db,self.lab,clock=self.clock(100)); self.assertEqual(stats['STALE_PRE_COHORT_OR_FUTURE'],2); self.assertEqual(self.groups(),[])
    def test_no_redraw_for_duplicate_even_if_not_included(self):
        self.start(); a=copy.deepcopy(self.a)
        for b,d in a['brains'].items(): d.update(state='OBSERVE',strength='NONE',reason='TEST_SAFE')
        add_decision(self.store,a); capture(self.db,self.lab,clock=self.clock(10)); first=self.groups(); self.assertEqual(len(first),3)
        self.assertTrue(any(g['included']==0 for g in first) or all(g['inclusion_d']==4 for g in first))
        a['note']='repeat'; add_decision(self.store,a,6); stats=capture(self.db,self.lab,clock=self.clock(11)); self.assertEqual(stats['DUPLICATE_GROUP'],3); self.assertEqual(self.groups(),first)
        for g in first:
            self.assertEqual(g['inclusion_d'],4)
            expected=draw(self.seed,g['group_key'],json.loads(g['strata_json']))
            self.assertEqual((bool(g['included']),g['inclusion_n'],g['inclusion_d'],g['draw_hash']),expected)
    def test_unsafe_data_even_with_high_p(self):
        self.start(); a=copy.deepcopy(self.a); a['quality']['global_problems']=['SCORE_CORRECTION_PENDING']; a['brains']['GOLES']['probability']=.99
        add_decision(self.store,a); result=capture(self.db,self.lab,clock=self.clock(10)); self.assertEqual(result['CLASS:GOLES:TEMPORAL_UNSAFE'],1); self.assertEqual(self.groups(),[])
    def test_raw_hash_tamper_rejected(self):
        self.start(); add_decision(self.store,self.a)
        with self.store.conn() as c: c.execute("UPDATE observation_v3 SET payload_json='[]'")
        capture(self.db,self.lab,clock=self.clock(10)); self.assertEqual(self.groups(),[])
    def test_future_and_known_final_never_enrolled(self):
        self.start(); add_decision(self.store,self.a); add_final(self.store,100,score_verified_at=at(8),corners_verified_at=at(9)); result=capture(self.db,self.lab,clock=self.clock(10)); self.assertEqual(result['TERMINAL_ALREADY_KNOWN'],1); self.assertFalse(self.groups())
    def test_known_raw_terminal_never_enrolled(self):
        self.start(); add_decision(self.store,self.a); self.raw_final(8); result=capture(self.db,self.lab,clock=self.clock(10)); self.assertEqual(result['TERMINAL_ALREADY_KNOWN'],1)
    def test_labels_independent_of_champion_and_after_capture(self):
        self.enroll(); add_final(self.store,100); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(self.labels(),{'GOLES':'WON','FT':'LOST','CORNERS':'WON'})
        with self.store.conn() as c: self.assertEqual(c.execute('SELECT count(*) FROM decision_event_v3').fetchone()[0],0)
    def test_raw_label_without_final_or_candidate_row(self):
        self.enroll(); self.raw_final(); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(self.labels(),{'GOLES':'WON','FT':'LOST','CORNERS':'PENDING_LABEL'})
    def test_raw_identity_mismatch(self):
        self.enroll(); self.raw_final(valid=False); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(set(self.labels().values()),{'PENDING_LABEL'})
    def test_raw_extra_time_regular_score_only(self):
        self.enroll(); self.raw_final(status='AET',score={'home':1,'away':0}); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(self.labels(),{'GOLES':'LOST','FT':'WON','CORNERS':'PENDING_LABEL'})
    def test_conflicting_raw_scores_and_final_rows(self):
        self.enroll(); self.raw_final(score={'home':2,'away':0}); self.raw_final(2001,score={'home':1,'away':0}); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(set(self.labels().values()),{'UNKNOWN'})
    def test_future_or_pre_enrollment_label_rejected(self):
        self.enroll(); add_final(self.store,100,score_verified_at=at(7),corners_verified_at=at(8)); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(set(self.labels().values()),{'UNKNOWN'})
    def test_later_champion_match_does_not_remove_group(self):
        self.enroll(); before=self.groups(); d=self.a['brains']['GOLES']; e={'mode':'LIVE_SHADOW','event_contract':d['event_contract']}
        with self.store.conn() as c:
            c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json) VALUES(?,?,?,?,?,?,?)',('key',100,'GOLES','GOALS_OVER','REGULATION_90_PLUS',at(20),jd(e)))
        add_final(self.store,100); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(before,self.groups())
        with sqlite3.connect(self.lab) as c:
            ev=json.loads(c.execute("SELECT evidence_json FROM label_v31 l JOIN groups_v31 g ON l.group_id=g.id WHERE g.brain='GOLES'".replace('SELECT evidence_json','SELECT l.evidence_json')).fetchone()[0]); self.assertTrue(ev['champion_same_contract_by_label_check'])
    def test_preexisting_champion_contract_excluded(self):
        self.start(); add_decision(self.store,self.a); d=self.a['brains']['GOLES']; e={'mode':'LIVE_SHADOW','event_contract':d['event_contract']}
        with self.store.conn() as c:
            c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json) VALUES(?,?,?,?,?,?,?)',('key',100,'GOLES','GOALS_OVER','REGULATION_90_PLUS',at(6),jd(e)))
        r=capture(self.db,self.lab,clock=self.clock(10)); self.assertEqual(r['CHAMPION_CONTRACT_ALREADY_RECORDED'],1); self.assertNotIn('GOLES',[g['brain'] for g in self.groups()])
    def test_revision_is_append_only_and_invalidates_label(self):
        self.enroll(); add_final(self.store,100); reconcile(self.db,self.lab,clock=self.clock(2002)); reconcile(self.db,self.lab,clock=self.clock(2003))
        with self.store.conn() as c:
            c.execute('INSERT INTO result_revision_v3(fixture_id,observed_at,source,previous_json,current_json) VALUES(?,?,?,?,?)',(100,at(2004),'test','{}','{}'))
        reconcile(self.db,self.lab,clock=self.clock(2005)); self.assertEqual(set(self.labels().values()),{'UNKNOWN'})
        with sqlite3.connect(self.lab) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM label_v31').fetchone()[0],6)
            with self.assertRaises(sqlite3.IntegrityError): c.execute('DELETE FROM groups_v31')
            with self.assertRaises(sqlite3.IntegrityError): c.execute('UPDATE label_v31 SET state="WON"')
    def test_source_reset_or_design_change_fails_closed(self):
        self.enroll()
        with self.store.conn() as c: c.execute("UPDATE decision SET analysis_hash='changed'")
        with self.assertRaisesRegex(ValueError,'watermark'): capture(self.db,self.lab,clock=self.clock(11))
    def test_protected_output_and_no_overwrite(self):
        with self.assertRaises(ValueError): init(self.db,self.db.parent/'new.sqlite',clock=self.clock(1))
        self.start()
        with self.assertRaises(ValueError): init(self.db,self.lab,clock=self.clock(2))
    def test_ai_hold_recorded_not_invented_capacity(self):
        self.start(); a=copy.deepcopy(self.a); a['openai']={'valid_for_current_snapshot':True}; a['master']={'candidate_review':{'status':'AI_CRITICAL_RISK_ON_HOLD'}}
        add_decision(self.store,a); capture(self.db,self.lab,clock=self.clock(10))
        self.assertTrue(all(json.loads(g['strata_json'])['class']=='STRONG_WAIT_AI_REVIEW' for g in self.groups()))
    def test_near_rule_missing_temporal_not_sampled(self):
        self.start(); a=copy.deepcopy(self.a); a['brains']['GOLES'].update(state='OBSERVE',strength='NONE',reason='GOAL_PRESSURE_NOT_STRONG')
        a['coverage_matrix']['GOLES']={'state':'WAIT_TEMPORAL_EVIDENCE','ready':False,'reasons':['TEMPORAL_SHOTS_NOT_CERTIFIED']}
        add_decision(self.store,a); capture(self.db,self.lab,clock=self.clock(10)); self.assertNotIn('GOLES',[g['brain'] for g in self.groups()])
    def test_unsealed_capture_never_reused(self):
        self.enroll()
        # Simulate a crash before the durable seal, without bypassing production code.
        with sqlite3.connect(self.lab) as c:
            c.execute('DROP TRIGGER seal_no_delete'); c.execute('DELETE FROM seals_v31')
        self.assertEqual(report(self.lab)['counts']['UNSEALED'],3)
        add_final(self.store,100); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(set(self.labels().values()),{'UNKNOWN'})
    def test_design_hash_mismatch_blocks(self):
        self.enroll()
        with sqlite3.connect(self.lab) as c:
            c.execute("UPDATE meta SET v=? WHERE k='design_hash'",(json.dumps('bad'),))
        with self.assertRaisesRegex(ValueError,'design changed'): capture(self.db,self.lab,clock=self.clock(11))
    def test_bounded_batch_and_repeated_groups(self):
        self.start(); a=copy.deepcopy(self.a)
        for i in range(30):
            a['note']=i; add_decision(self.store,a,5)
        r=capture(self.db,self.lab,clock=self.clock(10)); self.assertEqual(r['DECISIONS_READ'],24)
        r=capture(self.db,self.lab,clock=self.clock(11)); self.assertEqual(r['DECISIONS_READ'],6); self.assertEqual(len(self.groups()),3)
    def test_phase2_result_after_sample_but_before_durable_seal(self):
        self.start(); add_decision(self.store,self.a)
        calls=iter([2,5,6,7,8,20])
        capture(self.db,self.lab,clock=lambda:T+timedelta(seconds=next(calls,20)))
        add_final(self.store,100,score_verified_at=at(12),corners_verified_at=at(13)); reconcile(self.db,self.lab,clock=self.clock(2002)); self.assertEqual(set(self.labels().values()),{'UNKNOWN'})
    def test_live_wal_read_with_open_writer(self):
        # Separate live read against a synthetic WAL while a writer connection remains open.
        self.start(); add_decision(self.store,self.a)
        with sqlite3.connect(self.db) as writer:
            writer.execute('PRAGMA journal_mode=WAL'); writer.execute('BEGIN IMMEDIATE')
            try:
                self.assertTrue(Path(str(self.db)+'-shm').exists())
                with self.assertRaises(ValueError): capture(self.db,self.lab,clock=self.clock(10))
                result=capture(self.db,self.lab,live=True,clock=self.clock(10)); self.assertEqual(result['GROUP_INCLUDED'],3)
            finally: writer.rollback()

if __name__=='__main__': unittest.main()
