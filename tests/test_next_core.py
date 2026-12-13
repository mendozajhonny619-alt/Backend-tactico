import unittest,tempfile,math,asyncio,json
from pathlib import Path
from datetime import datetime,timezone,timedelta
from elite_next.coverage import classify
from elite_next.models import goal_forecast,corners_forecast,poisson_tail
from elite_next.datatruth import evaluate,momentum,normalize_stats,now
from elite_next.storage import Store
from elite_next.config import Settings
from elite_next.engine import EliteEngine
from elite_next.brains import master
from elite_next.markets import extract,assess
from elite_next.neural import TinyMLP,features,train_time_split
from elite_next.demo import fixtures,seed


def fixture(league_id,league,home='Home FC',away='Away FC',country='England'):
    return {'fixture':{'id':1234,'status':{'short':'2H','elapsed':72}},'league':{'id':league_id,'name':league,'country':country,'season':2026},
      'teams':{'home':{'id':11,'name':home},'away':{'id':12,'name':away}},'goals':{'home':1,'away':0}}

class CoverageTests(unittest.TestCase):
    def test_first(self):self.assertTrue(classify(fixture(39,'Premier League'))['eligible'])
    def test_second(self):self.assertTrue(classify(fixture(40,'Championship'))['eligible'])
    def test_bogus_id_not_promoted(self):self.assertFalse(classify(fixture(39,'French Third League'))['eligible'])
    def test_unknown_remains_review(self):self.assertEqual(classify(fixture(99999,'Liga Desconocida'))['status'],'REVIEW')
    def test_major_name_without_verified_id_remains_review(self):
        result=classify(fixture(2222,'UEFA Nations League',country='World'))
        self.assertFalse(result['eligible']);self.assertEqual(result['status'],'REVIEW')
    def test_friendlies_teams(self):self.assertFalse(classify(fixture(10,'Friendlies',country='World'))['eligible'])
    def test_friendlies_clubs(self):self.assertFalse(classify(fixture(667,'Friendlies Clubs',country='World'))['eligible'])
    def test_friendlies_unknown_id(self):self.assertFalse(classify(fixture(12345,'Friendlies'))['eligible'])
    def test_youth(self):self.assertFalse(classify(fixture(10,'Friendlies','Spain U21','France U21'))['eligible'])
    def test_reserves(self):self.assertFalse(classify(fixture(667,'Friendlies Clubs','Boca Reservas','Team B'))['eligible'])
    def test_mexico_false_positive(self):self.assertFalse(classify(fixture(722,'Liga Premier Serie A'))['eligible'])
    def test_spain_r_fef(self):self.assertFalse(classify(fixture(436,'Primera Division RFEF'))['eligible'])
    def test_poland_iii(self):self.assertFalse(classify(fixture(888,'III Liga'))['eligible'])
    def test_chile(self):self.assertFalse(classify(fixture(888,'Segunda Division',country='Chile'))['eligible'])
    def test_demo(self):
        f=fixture(0,'Simulator');f['_demo']=True
        self.assertEqual(classify(f)['tier'],'DEMO')
    def test_catalog_manual(self):self.assertTrue(classify(fixture(5555,'Regional Top'),{'5555':{'tier':'FIRST','name':'Regional Top','country':'England','seasons':[2026]}})['eligible'])
    def test_catalog_mismatch(self):self.assertFalse(classify(fixture(5555,'Regional Wrong'),{'5555':{'tier':'FIRST','name':'Regional Top','country':'England','seasons':[2026]}})['eligible'])

class ProbTests(unittest.TestCase):
    def test_poisson_tail(self):self.assertAlmostEqual(poisson_tail(1.,1),1-math.exp(-1))
    def test_probability_one_goal_and_no_goal(self):
        g=goal_forecast(63,{'home':1,'away':1},{'home':{},'away':{}})
        self.assertAlmostEqual(g['p_next_goal_any']+g['p_no_more_goals'],1.,places=4)
    def test_next_goal_exclusive(self):
        g=goal_forecast(63,{'home':1,'away':1},{'home':{},'away':{}})
        self.assertAlmostEqual(g['p_next_home']+g['p_next_away']+g['p_no_more_goals'],1.,places=4)
    def test_over_under_complement(self):
        g=goal_forecast(55,{'home':2,'away':0},{'home':{},'away':{}})
        for t in g['market_lines'].values():self.assertAlmostEqual(t['over']+t['under'],1.,places=4)
    def test_scores_top_two_are_valid(self):
        g=goal_forecast(65,{'home':2,'away':0},{'home':{},'away':{}})
        self.assertEqual(len(g['top_2_scores']),2)
        self.assertTrue(all(int(x['score'].split('-')[0])>=2 for x in g['top_2_scores']))
    def test_corners_missing(self):self.assertIsNone(corners_forecast(75,{'home':{},'away':{}}))
    def test_corners_already_hit_line_excluded(self):
        c=corners_forecast(76,{'home':{'corners':6},'away':{'corners':5}})
        self.assertNotIn('8.5',c['market_lines']);self.assertIn('11.5',c['market_lines'])
    def test_corners_nonneutral(self):
        c=corners_forecast(76,{'home':{'corners':3},'away':{'corners':4}})
        self.assertTrue(c['projected_ft_mean']>=7)
    def test_master_blocks(self):
        result=master({'eligible':True},{'state':'HIGH'},
              {'GOLES':{'state':'CANDIDATE','market_assessment':{'can_value':False}}},'live')
        self.assertFalse(result['can_publish']);self.assertEqual(result['official_status'],'NO_BET')
    def test_market_parsing(self):
        inp=[{'status':{'blocked':False},'bets':[{'id':36,'name':'Over/Under Line',
             'values':[{'value':'Over','odd':'1.95','handicap':'2.5','suspended':False}]}]}]
        m=extract(inp);self.assertEqual(len(m),1);self.assertEqual(m[0]['line'],2.5)
    def test_market_ignores_half(self):
        self.assertFalse(extract([{'bets':[{'name':'Over/Under First Half','values':[{'value':'Over 1.5','odd':'1.8'}]}]}]))
    def test_ev_requires_calibration(self):
        m={'odds':2.3,'source_timestamp_verified':True}
        self.assertFalse(assess(m,.55,False)['can_value'])

class QualityTests(unittest.TestCase):
    def test_zero_not_none(self):
        x=normalize_stats([{'team':{'id':10},'statistics':[{'type':'Total Shots','value':0},{'type':'Shots on Goal','value':0}]},
             {'team':{'id':20},'statistics':[{'type':'Total Shots','value':4},{'type':'Shots on Goal','value':2}]}],10,20)
        self.assertEqual(x['home']['shots_total'],0)
    def test_no_snapshots_insufficient(self):
        self.assertEqual(evaluate(fixture(39,'Premier League'),[])['state'],'INSUFFICIENT')
    def test_momentum_requires_true_old_sample(self):
        self.assertFalse(momentum([{'minute':80,'stats':{}}],80).get('10',{}).get('verified'))
    def test_momentum_numeric_delta(self):
        old={'minute':65,'fingerprint':'a','stats':{'home':{'shots_total':4,'shots_on':2,'corners':1},'away':{'shots_total':3,'shots_on':1,'corners':1}}}
        new={'minute':75,'fingerprint':'b','stats':{'home':{'shots_total':6,'shots_on':3,'corners':2},'away':{'shots_total':3,'shots_on':1,'corners':1}}}
        m=momentum([old,new],75)
        self.assertEqual(m['10']['deltas']['home']['shots_total'],2)
        self.assertIsNone(m['10']['deltas']['home']['shots_inside'])

class StoreTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'x.sqlite')
    def tearDown(self):self.tmp.cleanup()
    def test_integrity(self):self.assertEqual(self.store.integrity(),'ok')
    def test_snapshots(self):
        self.store.add_snapshot(3,60,{'home':0,'away':1},{'home':{'corners':0},'away':{'corners':2}})
        x=self.store.snapshots(3)
        self.assertEqual(len(x),1);self.assertEqual(x[0]['stats']['home']['corners'],0)
    def test_decisions_preserved(self):
        self.store.decision(3,{'status':'NO BET'});self.store.decision(3,{'status':'NO BET'})
        self.assertEqual(len(self.store.recent_decisions()),1)
    def test_demo_seed(self):
        seed(self.store);self.assertEqual(len(self.store.fixtures()),3)
        self.assertGreater(len(self.store.snapshots(900001)),1)
    def test_budget(self):
        self.store.log_call('api-football','fixtures');self.assertEqual(self.store.count_calls('api-football'),1)

class NeuralTests(unittest.TestCase):
    def test_model_forward(self):
        p=TinyMLP().prob([0.2]*10)
        self.assertGreater(p,0);self.assertLess(p,1)
    def test_model_roundtrip(self):
        a=TinyMLP();b=TinyMLP.from_payload(a.payload())
        self.assertEqual(a.prob([.2]*10),b.prob([.2]*10))
    def test_no_training_without_independent_matches(self):
        with self.assertRaises(ValueError):train_time_split([{'fixture_id':1,'timestamp':now(),'x':[.1]*10,'y':1}])
    def test_feature_missing(self):
        self.assertIsNone(features({'minute':65,'score':{'home':1,'away':0},'stats':{}}))

class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'x.sqlite')
        self.cfg=Settings(mode='demo');self.engine=EliteEngine(self.cfg,self.store)
        await self.engine.start()
    async def asyncTearDown(self):await self.engine.stop();self.tmp.cleanup()
    async def test_demo_dashboard(self):
        d=self.engine.dashboard()
        self.assertEqual(d['mode'],'demo');self.assertEqual(d['scan']['discovered'],3)
        self.assertEqual(d['official_signals'],[])
        self.assertTrue(all(not a['master']['can_publish'] for a in d['matches']))
    async def test_fixture_detail(self):
        d=self.engine.analyses[900001]
        self.assertIn('GOLES',d['brains']);self.assertIn('FT',d['brains']);self.assertIn('CORNERS',d['brains'])
        self.assertEqual(d['tactics']['rows'][0]['id'],1)
    async def test_no_paid_network_in_demo(self):
        self.assertEqual(self.store.count_calls('api-football'),0)
        self.assertEqual(self.store.count_calls('openai'),0)

if __name__=='__main__':unittest.main()
