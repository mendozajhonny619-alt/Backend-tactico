"""Stage 2 contracts: conservative evidence, no live network and no signal promotion."""
import unittest,tempfile,asyncio,datetime
from pathlib import Path
from unittest.mock import patch
from elite_next.scanner import rank_probe,build_scan_plan
from elite_next.presentation import candidate_view,needed
from elite_next.datatruth import now,evaluate,momentum
from elite_next.config import Settings
from elite_next.storage import Store
from elite_next.engine import EliteEngine
from elite_next.coverage_observed import summary
from elite_next.demo import seed
from elite_next.brains import evaluate as brain_eval,master
from elite_next.openai_review import Reviewer
from elite_next.markets import extract


def fix(i,league_id=39,name='Premier League',minute=70,home='Alpha',away='Beta'):
    return {'fixture':{'id':i,'status':{'short':'2H','elapsed':minute}},
      'league':{'id':league_id,'name':name,'country':'England','season':2026},
      'teams':{'home':{'id':i*10+1,'name':home},'away':{'id':i*10+2,'name':away}},
      'goals':{'home':2,'away':0},'_next_seen_at':now()}

def stats(c1=3,c2=4,shots1=8,shots2=5):
    return {'home':{'shots_total':shots1,'shots_on':2,'corners':c1},
            'away':{'shots_total':shots2,'shots_on':1,'corners':c2}}

class SchedulerStage2Tests(unittest.TestCase):
    def setUp(self):self.cfg=Settings(mode='demo',stats_per_tick=2,stats_ttl=75)
    def test_eligible_selected(self):
        f=fix(100)
        p=build_scan_plan([f],{}, {},self.cfg)
        self.assertEqual(p['selected_ids'],[100])
    def test_no_third_division_probe(self):
        f=fix(10,436,'Primera Division RFEF')
        p=build_scan_plan([f],{}, {},self.cfg)
        self.assertEqual(p['selected_ids'],[])
        self.assertEqual(p['rows'][0]['status'],'EXCLUDED_OR_REVIEW')
    def test_friendlies_adult_excluded(self):
        f=fix(10,10,'Friendlies')
        f['league']['country']='World'
        self.assertEqual(len(build_scan_plan([f],{},{},self.cfg)['selected_ids']),0)
    def test_friendlies_u21_excluded(self):
        f=fix(10,10,'Friendlies',home='Spain U21')
        self.assertEqual(build_scan_plan([f],{},{},self.cfg)['selected_ids'],[])
    def test_select_diverse_leagues(self):
        a=fix(1);b=fix(2);c=fix(3,40,'Championship')
        p=build_scan_plan([a,b,c],{},{},self.cfg)
        self.assertEqual(len(p['selected_ids']),2)
        self.assertIn(3,p['selected_ids'])
    def test_budget_blocks(self):
        p=build_scan_plan([fix(1)],{},{},self.cfg,budget_available=False)
        self.assertEqual(p['selected_ids'],[])
        self.assertEqual(p['rows'][0]['status'],'WAIT_BUDGET')
    def test_reuse_fresh_stats(self):
        p=build_scan_plan([fix(1)],{1:[{'received_at':now()}]},{},self.cfg)
        self.assertEqual(p['rows'][0]['status'],'CACHE_FRESH')
    def test_cooldown(self):
        import time
        p=build_scan_plan([fix(1)],{},{},self.cfg,cooldowns={1:time.time()+300})
        self.assertEqual(p['rows'][0]['status'],'BACKOFF_EMPTY_OR_ERROR')
    def test_clock_missing_blocks(self):
        f=fix(1);f['fixture']['status']['elapsed']=None
        self.assertEqual(rank_probe(f)['status'],'CLOCK_UNVERIFIED')

class PresentationStage2Tests(unittest.TestCase):
    def base(self,desk='CORNERS',line=9.5):
        return {'fixture_id':4,'fixture':{'minute':75,'home':'A','away':'B','score':{'home':2,'away':0}},
        'quality':{'state':'HIGH','stats_age_seconds':12},
        'observed_stats':stats(3,4), 'brains':{desk:{'state':'CANDIDATE','line':line,
        'probability':.6,'reason':'CORNERS_BASELINE_UNCALIBRATED','forecast':{
          'projected_ft_mean':10.2},'market_assessment':{'status':'NO_VERIFIED_PRICE'}}},
        'master':{'official_status':'NO_BET','reason_codes':['PROSPECTIVE_MODEL_CALIBRATION_GATE_NOT_PASSED']}}
    def test_corners_current_observed(self):
        c=candidate_view(self.base(),'CORNERS')
        self.assertEqual((c['corners_home'],c['corners_away'],c['current_total']),(3,4,7))
        self.assertEqual(c['required_additional'],3)
        self.assertIn('CÓRNERS',c['market_label'])
    def test_missing_corners_not_fabricated(self):
        a=self.base();a['observed_stats']['home']['corners']=None
        c=candidate_view(a,'CORNERS')
        self.assertIsNone(c['current_total'])
        self.assertIsNone(c['required_additional'])
    def test_goal_event_is_explicit(self):
        a=self.base('GOLES',2.5)
        c=candidate_view(a,'GOLES')
        self.assertIn('OVER 2.5 GOLES',c['market_label'])
        self.assertEqual(c['required_additional'],1)
        self.assertFalse(c['can_publish'])
    def test_ft_top2(self):
        a=self.base('FT',3.5)
        a['brains']['FT'].update(top_2_scores=[{'score':'2-0','probability':.61},
                                               {'score':'2-1','probability':.22}],p_score_stays=.55)
        c=candidate_view(a,'FT')
        self.assertEqual(c['ft_top_2_scores'][0]['score'],'2-0')
        self.assertIn('UNDER',c['market_label'])
        self.assertEqual(c['required_additional'],2)
    def test_no_value_without_quote(self):
        c=candidate_view(self.base(),'CORNERS')
        self.assertIsNone(c['ev_confirmed'])
        self.assertIsNone(c['price'])
    def test_required_outside_threshold(self):
        self.assertEqual(needed(2.5,3),0)
        self.assertIsNone(needed(None,3))

class PersistenceStage2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'stage2.sqlite')
    def tearDown(self):self.tmp.cleanup()
    def test_local_requests_are_not_counted_twice(self):
        ident=self.store.log_call('api-football','fixtures')
        self.store.finish_call(ident,'SUCCESS')
        self.assertEqual(self.store.count_calls('api-football'),1)
        self.assertEqual(self.store.provider_activity('api-football')['last_success']['status'],'SUCCESS')
    def test_last_failure_separate(self):
        first=self.store.log_call('openai','responses');self.store.finish_call(first,'ERROR')
        s=self.store.provider_activity('openai')
        self.assertIsNone(s['last_success']);self.assertEqual(s['last_failure']['status'],'ERROR')
    def test_history_by_fixture_not_global_limit(self):
        for i in range(5):self.store.decision(1,{'seq':i})
        for i in range(550):self.store.decision(2,{'seq':i})
        rows=self.store.decisions_for_fixture(1)
        self.assertEqual(len(rows),5)
        self.assertEqual([r['seq'] for r in rows],list(range(5)))
    def test_coverage_no_query_is_not_zero_percent(self):
        self.store.save_fixture(fix(1))
        row=summary(self.store)[0]
        self.assertIsNone(row['goals_coverage_observed_pct'])
        self.assertEqual(row['fixtures_not_probed'],1)
    def test_ai_old_snapshot_is_not_master_evidence(self):
        self.store.save_fixture(fix(1))
        self.store.add_snapshot(1,70,{'home':2,'away':0},stats())
        cfg=Settings(mode='demo')
        engine=EliteEngine(cfg,self.store)
        # Persist response from a different evidence fingerprint.
        self.store.save_review(1,'old-digest','dummy','SUCCESS',
           {'status':'SUCCESS','snapshot_hash':'old-digest',
            'answer':{'status':'BLOCK_RECOMMENDED'}})
        a=engine.analyze_fixture(self.store.fixture(1))
        self.assertEqual(a['openai']['status'],'STALE_REVIEW')
        self.assertNotIn('OPENAI_REVIEW_REQUIRES_VERIFICATION',a['master']['reason_codes'])
        asyncio.run(engine.provider.close())
    def test_master_never_promotes_uncalibrated(self):
        d={'state':'CANDIDATE','probability':.96,'market_assessment':{'can_value':True}}
        res=master({'eligible':True},{'state':'HIGH'},{'GOLES':d},'live')
        self.assertFalse(res['can_publish'])

if __name__=='__main__':unittest.main()
