"""NEXT 2.0 engineering regressions. All network responses are simulated."""
import asyncio
import copy
import json
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from elite_next.config import Settings
from elite_next.context_intelligence import bilateral_profile
from elite_next.data_intelligence import (research_compatible, verify_league_response,
                                          save_verified_catalog)
from elite_next.models import goal_forecast,corners_forecast
from elite_next.provider import FootballAPI,BudgetBlocked
from elite_next.scout import identify
from elite_next.scanner import rank_probe
from elite_next.storage import Store
from elite_next.openai_review import Reviewer
from elite_next.brains import evaluate as brains_evaluate,master
from elite_next.datatruth import now


def fixture(minute=65,fid=881):
    return {'fixture':{'id':fid,'date':'2026-11-17T12:00:00+00:00',
        'status':{'elapsed':minute,'short':'2H'}},
        'league':{'id':39,'name':'Premier League','country':'England','season':2026},
        'teams':{'home':{'id':1,'name':'A'},'away':{'id':2,'name':'B'}},
        'goals':{'home':0,'away':0},'_next_seen_at':now()}


def stats(shots=12,on=4,corners=5):
    return {'home':{'shots_total':shots,'shots_on':on,'shots_inside':6,
                    'corners':corners,'red':0},
            'away':{'shots_total':3,'shots_on':1,'shots_inside':1,
                    'corners':2,'red':0}}


def history_rows(n=5,scored=2,conceded=1):
    return [{'id':100+i,'date':f'2026-10-{1+i:02d}T10:00:00+00:00',
            'goals_for':scored,'goals_against':conceded,'outcome':'W' if scored>conceded else 'D',
            'played_home':bool(i%2)} for i in range(n)]


class CoverageAndHistory(unittest.TestCase):
    def test_legacy_read_compatibility_does_not_rewrite_input(self):
        old={'teams':{'home':{'actual_sample':19,'last_5':history_rows()},
                      'away':{'actual_sample':6,'last_5':history_rows(scored=0,conceded=0)}}}
        snapshot=copy.deepcopy(old)
        result=research_compatible(old)
        self.assertEqual(old,snapshot)
        self.assertTrue(result['teams']['home']['profile']['recovered_from_legacy_cache'])
        self.assertEqual(result['teams']['home']['profile']['last_5']['sample'],5)
        self.assertEqual(result['teams']['away']['profile']['last_5']['goals_for_per_game'],0)
        self.assertFalse('profile' in old['teams']['home'])

    def test_unreconstructable_profile_never_invents_history(self):
        result=research_compatible({'teams':{'home':{'actual_sample':19,'last_5':[]}}})
        self.assertEqual(result['teams']['home']['profile']['status'],'INSUFFICIENT_HISTORY')

    def test_explicit_verified_league_identity_only(self):
        f=fixture();f['league']={'id':5555,'name':'Primera B','country':'Chile','season':2026}
        official=[{'league':{'id':5555,'name':'Primera B','type':'League'},
            'country':{'name':'Chile'}, 'seasons':[{'year':2026,
            'coverage':{'fixtures':{'statistics_fixtures':True}}}]}]
        record=verify_league_response(f,official)
        self.assertEqual(record['tier'],'SECOND')
        self.assertEqual(record['seasons'],[2026])
        self.assertIn('coverage_declaration',record)
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'verification.json'
            save_verified_catalog(file,5555,record)
            self.assertIn('5555',json.loads(file.read_text(encoding='utf8')))
        mismatch=copy.deepcopy(official);mismatch[0]['country']['name']='Peru'
        self.assertIsNone(verify_league_response(f,mismatch))
        mismatch=copy.deepcopy(official);mismatch[0]['league']['id']=5556
        self.assertIsNone(verify_league_response(f,mismatch))
        mismatch=copy.deepcopy(official);mismatch[0]['seasons'][0]['year']=2024
        self.assertIsNone(verify_league_response(f,mismatch))

    def test_uncorroborated_league_name_not_enough(self):
        f=fixture();f['league']={'id':3333,'name':'Apertura','country':'Uruguay','season':2026}
        self.assertIsNone(verify_league_response(f,[]))


class DynamicModelsAndScout(unittest.TestCase):
    def test_bilateral_priors_change_probabilities_but_remain_uncalibrated(self):
        neutral=goal_forecast(62,{'home':0,'away':0},stats())
        research={'teams':{'home':{'last_5':history_rows(scored=3,conceded=0)},
                          'away':{'last_5':history_rows(scored=1,conceded=3)}}}
        prior=goal_forecast(62,{'home':0,'away':0},stats(),research=research)
        self.assertEqual(prior['prior_source'],'BILATERAL_HISTORY_SHRUNK')
        self.assertNotEqual(prior['remaining_lambdas']['home'],neutral['remaining_lambdas']['home'])
        self.assertFalse(prior['calibrated'])

    def test_score_state_is_not_treated_as_identical_context(self):
        home=goal_forecast(74,{'home':0,'away':0},stats())
        ahead=goal_forecast(74,{'home':3,'away':0},stats())
        self.assertNotEqual(home['remaining_lambdas']['home'],ahead['remaining_lambdas']['home'])
        self.assertFalse(ahead['calibrated'])

    def test_no_real_xg_or_future_event_is_inferred(self):
        r=goal_forecast(61,{'home':1,'away':0},stats())
        self.assertFalse(any('REAL_XG' in x for x in r['evidence']))
        self.assertEqual(r['interpretation'],'EXPERIMENTAL_UNCALIBRATED_NOT_AN_OFFICIAL_SIGNAL')

    def test_cumulative_pressure_is_only_pre_candidate(self):
        f=fixture(42);f['_latest_stats']=stats(shots=14,on=5)
        q={'state':'HIGH'};coverage={'eligible':True}
        brains={'GOLES':{'state':'OBSERVE'},'FT':{'state':'OBSERVE'},
                'CORNERS':{'state':'OBSERVE'}}
        result=identify(f,coverage,q,{},brains)
        self.assertEqual(result['state'],'PRE_CANDIDATE')
        self.assertTrue(result['by_brain']['GOLES']['not_certified_recent_pressure'])
        self.assertFalse(result['officially_authorized'])
        self.assertFalse(result['calibrated'])

    def test_insufficient_quality_never_pre_candidate(self):
        f=fixture(42);f['_latest_stats']=stats(20,10)
        result=identify(f,{'eligible':True},{'state':'INSUFFICIENT'}, {},{})
        self.assertEqual(result['state'],'NOT_EVALUABLE')

    def test_corners_steady_cannot_be_strong(self):
        f=fixture(65);f['_latest_stats']=stats()
        deltas={'home':{'corners':1,'shots_total':3,'shots_on':1},
                'away':{'corners':1,'shots_total':1,'shots_on':0}}
        m={'10':{'verified':True,'deltas':deltas}}
        q={'goals_usable':True,'corners_usable':True}
        desk=brains_evaluate(f,q,m)['CORNERS']
        self.assertEqual(desk['heat_state'],'STEADY')
        self.assertEqual(desk['state'],'OBSERVE')

    def test_adaptive_scheduler_accelerates_only_documented_pre_candidate(self):
        f=fixture(60)
        prev=(datetime.now(timezone.utc)-timedelta(seconds=65)).isoformat()
        first=rank_probe(f,latest={'received_at':prev},analysis={'scout':{'state':'PRE_CANDIDATE','priority':42}},stats_ttl=75)
        normal=rank_probe(f,latest={'received_at':prev},analysis={},stats_ttl=75)
        self.assertEqual(first['status'],'DUE')
        self.assertEqual(normal['status'],'CACHE_FRESH')

    def test_master_still_no_bet_despite_provisional_candidate(self):
        decision=master({'eligible':True},{'state':'HIGH'},
                        {'GOLES':{'state':'CANDIDATE','strength':'STRONG',
                                  'market_assessment':{'can_value':False}}},'live')
        self.assertFalse(decision['can_publish'])
        self.assertEqual(decision['official_status'],'NO_BET')


class StorageAndAI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'next2test.sqlite')
    def tearDown(self):self.tmp.cleanup()

    def test_scan_history_compressed_preserves_rejected_reasons(self):
        self.store.log_scan_plan({'version':'NEXT2','selected_ids':[123],
            'status_counts':{'EXCLUDED_OR_REVIEW':1},'total_discovered':2,'eligible':1,
            'budget_available':True,'rows':[{'fixture_id':456,'status':'EXCLUDED_OR_REVIEW',
            'reasons':['CATALOG_ID_COUNTRY_MISMATCH'],'selected':False}]})
        log=self.store.scan_history(3,True)[0]
        self.assertEqual(log['rows'][0]['fixture_id'],456)
        self.assertEqual(log['rows'][0]['reasons'],['CATALOG_ID_COUNTRY_MISMATCH'])
        self.assertEqual(self.store.integrity(),'ok')

    def test_semantic_review_reuses_minute_bucket_but_not_new_prediction_or_score(self):
        reviewer=Reviewer(Settings(),self.store)
        data={'fixture':{'minute':61,'period':'2H','score':{'home':0,'away':0}},
              'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':1.5,
                                  'probability':.65,'reason':'A'}},
              'quality':{'state':'HIGH'},'scout':{'state':'OBSERVATION'}}
        _,h1=reviewer.dossier(100,data)
        data['fixture']['minute']=62
        _,h2=reviewer.dossier(100,data)
        self.assertEqual(h1,h2)
        data['brains']['GOLES']['probability']=.64
        _,changed_prediction=reviewer.dossier(100,data)
        self.assertNotEqual(changed_prediction,h1)
        data['fixture']['score']={'home':1,'away':0}
        _,h3=reviewer.dossier(100,data)
        self.assertNotEqual(h3,h1)
        self.assertNotEqual(h3,changed_prediction)

    def test_real_reviews_never_called_with_no_strong_or_scout(self):
        async def check():
            c=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True)
            reviewer=Reviewer(c,self.store)
            return await reviewer.review(101,{'fixture':{'minute':75,'score':{'home':0,'away':0}},
                 'brains':{'GOLES':{'state':'OBSERVE'}}, 'quality':{'state':'HIGH'}})
        result=asyncio.run(check())
        self.assertEqual(result['status'],'SKIPPED')

    def test_provider_parallel_different_fixtures_budget_safe(self):
        async def check():
            c=Settings(mode='live',api_key='FAKE',daily_limit=2,reserve=0,timeout=3)
            provider=FootballAPI(c,self.store)
            active=0;peak=0
            class Resp:
                def raise_for_status(self):pass
                def json(self):return {'response':[{'foo':'bar'}], 'errors':{}}
            async def fake(*args,**kwargs):
                nonlocal active,peak
                active+=1;peak=max(peak,active)
                await asyncio.sleep(.08)
                active-=1
                return Resp()
            provider.client.get=fake
            got=await asyncio.gather(provider.get('fixtures/statistics',{'fixture':1},ttl=0),
                provider.get('fixtures/statistics',{'fixture':2},ttl=0))
            self.assertEqual(len(got),2)
            self.assertGreaterEqual(peak,2)
            self.assertEqual(self.store.count_calls('api-football'),2)
            with self.assertRaises(BudgetBlocked):
                await provider.get('fixtures',{'live':'all'},ttl=0)
            await provider.close()
        asyncio.run(check())

    def test_provider_deduplicates_same_inflight_key(self):
        async def check():
            c=Settings(mode='live',api_key='FAKE',daily_limit=10,reserve=0)
            provider=FootballAPI(c,self.store)
            calls=0
            class Resp:
                def raise_for_status(self):pass
                def json(self):return {'response':[],'errors':{}}
            async def fake(*args,**kwargs):
                nonlocal calls
                calls+=1;await asyncio.sleep(.05);return Resp()
            provider.client.get=fake
            res=await asyncio.gather(provider.get('fixtures',{'live':'all'},ttl=90),
                                    provider.get('fixtures',{'live':'all'},ttl=90))
            self.assertEqual(calls,1)
            self.assertEqual(res,[[],[]])
            await provider.close()
        asyncio.run(check())


if __name__=='__main__':unittest.main()
