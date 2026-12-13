"""Offline regressions for the SHADOW 3.4.1 changes."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from elite_next.event_ledger import freeze_event, observe_progress
from elite_next.final_queue import FinalVerifier
from elite_next.opportunity_sampling_v31 import hash_value
from elite_next.storage import Store, jd, observation_payload_text
from elite_next.temporal_v32 import next_team_watch, goal_chronology
from tools.compact_live_copy import compact_copy
from tools.tid_diagnostics import recovery
from tools.tid_scope import Scope


class Update341(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)
        self.store=Store(self.dir/'live.sqlite')
        self.now=datetime.now(timezone.utc)
        self.t=lambda sec:(self.now+timedelta(seconds=sec)).isoformat()

    def insert(self, brain='CORNERS', line=5.5):
        with self.store.conn() as c:
            return c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json) '
                'VALUES(?,?,?,?,?,?,?)',('k',11,brain,'CORNERS_OVER','REGULATION_90_PLUS',self.t(-1500),
                    jd({'line':line,'selection':'OVER','entry_score':{'home':1,'away':0},
                        'provenance':{'snapshot_id':1}}))).lastrowid

    def test_revalidated_live_keeps_history_pending_and_initial_anchor(self):
        event=self.insert('GOLES',1.5)
        def see(at,ident,score):
            observe_progress(self.store,{'fixture_id':11,'fixture':{'minute':60,'period':'2H','score':score},
                'data_provenance':{'received_at':self.t(at),'observation_id':ident,'source_fresh':True}},
                verified_clock=True)
        def read():
            with self.store.conn() as c:
                row=c.execute('SELECT * FROM decision_event_v3 WHERE id=?',(event,)).fetchone()
            self.assertEqual(row['status'],'PENDING')
            return row['tracking_state'],json.loads(row['tracking_evidence_json'])
        see(-128,3,{'home':2,'away':0})
        see(-8,3,{'home':2,'away':0}) # stale identity, even if timestamp advanced
        self.assertNotIn('followup',read()[1])
        see(-9,4,{'home':2,'away':0}) # distinct but only 119 s later
        self.assertNotIn('followup',read()[1])
        see(-7,5,{'home':2,'away':0})
        state,evidence=read()
        self.assertEqual(state,'TARGET_REACHED_PENDING_FINAL')
        self.assertEqual(evidence['observation_id'],3)
        self.assertEqual(evidence['followup']['observation_id'],5)
        see(-1,6,{'home':1,'away':0})
        self.assertEqual(read()[0],'CORRECTION_REVIEW')

    def test_transaction_rejects_old_attacks_then_allows_new_post_event_window(self):
        self.insert()
        self.store.enforce_master_shadow=True
        self.store.strict_progress_v32=True
        f={'fixture':{'id':11},'goals':{'home':1,'away':0},'teams':{}}
        self.store.save_fixture(f)
        auth={'policy':'MASTER_SHADOW_ADMISSION_3_4','by_brain':{'CORNERS':{'allowed':True}}}
        with self.store.conn() as c:
            digest=sha256(c.execute('SELECT raw_json FROM fixture WHERE id=11').fetchone()[0].encode()).hexdigest()
            c.execute("UPDATE decision_event_v3 SET tracking_state='TARGET_REACHED_PENDING_FINAL', tracking_evidence_json=?",
                      (jd({'received_at':self.t(-605),'snapshot_id':2}),))
        a={'fixture_id':11,'fixture_state_sha256':digest,'master':{'shadow_admission':auth},
           'fixture':{'score':{'home':1,'away':0},'minute':75,'period':'2H'},
           'quality':{'state':'HIGH','clock':{'usable':True},'corners_usable':True,'temporal_evidence_usable':True},
           'observed_stats':{'home':{'corners':5},'away':{'corners':3}},
           'brains':{'CORNERS':{'event_contract':{'event_type':'CORNERS_OVER'},
                                'observed_evidence':{'corners_10m':3}}}}
        entry={'fixture_id':11,'line':9.5,'entry_score':{'home':1,'away':0},'model_version':'test',
               'engine_version':'test','selection':'OVER'}
        a['data_provenance']={'source_fresh':True,'stats_received_at':self.t(-5),
          'snapshot_id':self.store.add_snapshot(11,75,{'home':1,'away':0},a['observed_stats'],received_at=self.t(-5))}
        # Store.add_snapshot returns a row id; keep the sample distinct from entry.
        with self.store.conn() as c: a['data_provenance']['snapshot_id']=c.execute('SELECT MAX(id) FROM snapshot').fetchone()[0]
        with self.store.conn() as c:
            c.execute('UPDATE decision_event_v3 SET entry_json=?',(jd({'line':5.5,'selection':'OVER',
                         'provenance':{'snapshot_id':0}}),))
        def try_freeze(start):
            a['momentum']={'10':{'temporal_verified':True,'phase':'2H','start_received_at':self.t(start),'end_received_at':self.t(-5),
                                  'verified_fields':{'corners':True}}}
            a['analysis_id']=self.store.decision(11,{k:v for k,v in a.items() if k!='analysis_id'},include_existing=True)
            return freeze_event(self.store,a,'CORNERS',entry,cooldown_seconds=0)
        self.assertFalse(try_freeze(-605))
        self.assertFalse(try_freeze(-606))
        self.assertTrue(try_freeze(-604))

    def test_recovery_state_and_evidence_are_both_signed(self):
        scope=Scope.build('all','3.4.1-FINAL-SHADOW')
        g={'brain':'CORNERS','id':1,'primary_link':'HASH_MATCH','fixture_id':2,'included':True,
           'decided_at':self.t(-700),'captured_at':self.t(-600),'sealed_at':self.t(-500)}
        ev={'score_verified_at':self.t(-200),'corners_verified_at':self.t(-100)}
        l={'id':1,'group_id':1,'state':'WON','recorded_at':self.t(-30),'evidence_json':jd(ev),
           'evidence_hash':hash_value(['WON',ev])}
        def valid():
            return recovery({'sample_1b_groups.jsonl':[g],'sample_1b_labels.jsonl':[l]},scope)['candidatos_para_evaluar']
        self.assertEqual(valid(),1)
        l['state']='LOST'
        self.assertEqual(valid(),0)

    def test_terminal_observation_advances_budgeted_probe_not_settlement(self):
        self.insert('GOLES',1.5)
        from elite_next.config import Settings
        q=FinalVerifier(Settings(mode='demo'),self.store,None,clock=lambda:self.now)
        terminal={'fixture':{'id':11,'status':{'short':'FT'}},'_next_clock_provenance':
                  {'received_at':self.t(-10),'source_fresh':True,'observation_id':6}}
        self.assertTrue(q.note_terminal_receipt(terminal))
        self.assertEqual(q._record(11)['next_attempt_at'],self.t(110))
        self.assertIsNone(q._record(11)['score_verified_at'])

    def test_first_team_requires_probability_and_bilateral_corroboration(self):
        f={'remaining_lambdas':{'home':2,'away':1}}
        w={'5':{'temporal_verified':True,'verified_fields':{'shots_on':True,'shots_inside':True},
                'exposure_minutes':5,'deltas':{'home':{'shots_on':2,'shots_inside':2},
                                                'away':{'shots_on':1,'shots_inside':1}}}}
        watch=next_team_watch(.30,f,w)
        self.assertEqual(watch['favored_side'],'home')
        self.assertAlmostEqual(watch['p_home_first']+watch['p_away_first']+watch['p_no_goal'],1)
        self.assertIsNone(next_team_watch(.30,f,{})['favored_side'])
        entry={'entry_minute':54,'entry_score':{'home':0,'away':0},'fixture':{'period':'2H'}}
        final={'home':0,'away':1}
        raw={'fixture':{'status':{'short':'FT'}},'goals':final,'score':{'halftime':{'home':0,'away':0}},
             'teams':{'home':{'id':1},'away':{'id':2}},
             'events':[{'type':'Goal','detail':'Normal Goal','team':{'id':2},'time':{'elapsed':61}}]}
        self.assertEqual(goal_chronology(entry,raw,{'final_score':final})['first_team_by_horizon'],
                         {'5':'no_goal','10':'away','15':'away'})

    def test_compact_copy_preserves_ids_payloads_and_source(self):
        p={'demo':['measurement']*900}
        raw=jd(p)
        self.store.record_observation('fixtures',[],fixture_id=11)
        for _ in range(3):
            with self.store.conn() as c:
                c.execute('INSERT INTO observation_v3(fixture_id,endpoint,received_at,content_hash,payload_json,provenance_json) '
                          'VALUES(?,?,?,?,?,?)',(11,'odds/live',self.t(-5),sha256(raw.encode()).hexdigest(),raw,'{}'))
        with self.store.conn() as c:
            c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        before=self.store.path.read_bytes()
        target=self.dir/'copy.sqlite'
        r=compact_copy(self.store.path,target)
        self.assertEqual(r['converted_odds_payloads'],3)
        self.assertGreater(r['payload_bytes_saved'],0)
        self.assertEqual(self.store.path.read_bytes(),before)
        import sqlite3
        with sqlite3.connect(target) as c:
            c.row_factory=sqlite3.Row
            rows=c.execute("SELECT * FROM observation_v3 WHERE endpoint='odds/live' ORDER BY id").fetchall()
            self.assertEqual([x['id'] for x in rows],[2,3,4])
            self.assertTrue(all(observation_payload_text(c,x)==raw for x in rows))
            self.assertEqual(c.execute('SELECT COUNT(*) FROM observation_payload_archive_v34').fetchone()[0],1)
