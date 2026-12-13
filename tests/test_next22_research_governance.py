"""NEXT 2.2: deterministic tests, zero network or API credit usage."""
import asyncio
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path

from elite_next.calibration_lab import report as calibration_report
from elite_next.candidate_lifecycle import assess_research
from elite_next.config import Settings
from elite_next.context_intelligence import bilateral_profile
from elite_next.datatruth import now
from elite_next.engine import EliteEngine
from elite_next.league_intelligence import season_summary,build_league_profile
from elite_next.markets import assess,extract,quote_is_fresh
from elite_next.provider import ProviderUnavailable,background_research
from elite_next.storage import Store,jd
from elite_next.version import VERSION


def match(fid=221001):
    kickoff=(datetime.now(timezone.utc)-timedelta(minutes=70)).isoformat()
    return {'fixture':{'id':fid,'date':kickoff,'status':{'short':'2H','elapsed':70}},
            'league':{'id':39,'name':'Premier League','country':'England','season':2026},
            'teams':{'home':{'id':11,'name':'A'},'away':{'id':22,'name':'B'}},
            'goals':{'home':1,'away':0},'_next_seen_at':now()}


def previous(f,team_id,n=6):
    kickoff=datetime.fromisoformat(f['fixture']['date'])
    rows=[]
    for j in range(n):
        rows.append({'fixture':{'id':team_id*100+j,'date':(kickoff-timedelta(days=j+7)).isoformat(),
                    'status':{'short':'FT'}},
                     'teams':{'home':{'id':team_id},'away':{'id':999}},
                     'goals':{'home':2 if j%2 else 1,'away':1}})
    return rows


class ResearchGates(unittest.TestCase):
    def test_missing_research_blocks_freeze(self):
        self.assertEqual(assess_research(match(),{},True)['state'],'RESEARCH_PENDING')
        self.assertFalse(assess_research(match(),{},True)['ready'])

    def test_bilateral_history_required_both_sides(self):
        f=match();start=f['fixture']['date']
        from elite_next.context_intelligence import team_history
        histories={}
        for side,tid,n in (('home',11,5),('away',22,4)):
            rows=team_history(previous(f,tid,n),tid,start,f['fixture']['id'])
            histories[side]={'last_20':rows,'profile':bilateral_profile(rows,side)}
        research={'captured_for_fixture':f['fixture']['id'],'fixture_start':start,'teams':histories}
        self.assertEqual(assess_research(f,research,True)['state'],'RESEARCH_INCOMPLETE')
        histories['away']['last_20']=team_history(previous(f,22,5),22,start,f['fixture']['id'])
        histories['away']['profile']=bilateral_profile(histories['away']['last_20'],'away')
        self.assertEqual(assess_research(f,research,True)['state'],'RESEARCH_READY')

    def test_wrong_fixture_and_kickoff_fail_closed(self):
        f=match();r={'captured_for_fixture':22,'fixture_start':f['fixture']['date'],'teams':{}}
        self.assertEqual(assess_research(f,r,True)['state'],'RESEARCH_MISMATCH')
        r['captured_for_fixture']=f['fixture']['id'];r['fixture_start']='INVALID'
        self.assertFalse(assess_research(f,r,True)['freezing_authorized'])

    def test_future_history_not_leaked_even_if_sample_five(self):
        f=match();start=f['fixture']['date']
        rows=[{'date':(datetime.fromisoformat(start)+timedelta(minutes=10)).isoformat(),
               'goals_for':1,'goals_against':0,'outcome':'W','played_home':True} for _ in range(5)]
        r={'captured_for_fixture':f['fixture']['id'],'fixture_start':start,
           'teams':{side:{'last_20':rows,'profile':{'last_5':{'sample':5}}}
                    for side in ('home','away')}}
        self.assertIn('HOME_HISTORY_NOT_STRICTLY_BEFORE_KICKOFF',assess_research(f,r,True)['missing'])

    def test_season_summary_does_not_masquerade_as_last_five(self):
        f=match();start=f['fixture']['date']
        report={'status':'AS_OF_HISTORICAL_PROVIDER_REPORT','played_total':22}
        research={'captured_for_fixture':f['fixture']['id'],'fixture_start':start,
            'teams':{side:{'season_statistics':report,'profile':{'last_5':{'sample':0}}}
                     for side in ('home','away')}}
        assessed=assess_research(f,research,True)
        self.assertEqual(assessed['state'],'RESEARCH_INCOMPLETE')
        self.assertFalse(assessed['freezing_authorized'])
        self.assertEqual(assessed['season_reference_available'],{'home':True,'away':True})

    def test_profile_claim_without_historical_rows_cannot_freeze(self):
        f=match();r={'captured_for_fixture':f['fixture']['id'],
            'fixture_start':f['fixture']['date'],
            'teams':{side:{'profile':{'last_5':{'sample':5}},'last_20':[]}
                     for side in ('home','away')}}
        self.assertFalse(assess_research(f,r,True)['freezing_authorized'])

    def test_ai_dispatch_audit_survives_reopening_database(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'actual.sqlite'
            store=Store(path)
            store.log_ai_dispatch(42,'PRE_CANDIDATE_SCOUT','INSUFFICIENT_EVIDENCE',
                                  {'missing':['LIVE_STATS']})
            read=Store(path).ai_dispatch_history(limit=5)
            self.assertEqual(len(read),1)
            self.assertEqual(read[0]['fixture_id'],42)
            self.assertEqual(read[0]['reason'],'INSUFFICIENT_EVIDENCE')
            self.assertEqual(read[0]['detail']['missing'],['LIVE_STATS'])

    def test_season_report_is_descriptive_not_trained(self):
        raw={'league':{'id':39,'season':2026},'team':{'id':11},
             'fixtures':{'played':{'total':15,'home':7,'away':8}},
             'goals':{'for':{'average':{'home':'1.2','away':'1.0','total':'1.1'}},
                      'against':{'average':{'home':'0.8','away':'1.1','total':'1.0'}}}}
        out=season_summary(raw,39,11,2026,'2026-11-17')
        self.assertEqual(out['played_total'],15)
        self.assertEqual(out['goals_for_per_game']['home'],1.2)
        self.assertNotIn('calibrated',out)
        self.assertEqual(season_summary(raw,38,11,2026,'2026-11-17')['status'],'ID_MISMATCH')
        report=build_league_profile(match(),{'teams':{'home':{'season_statistics':out}}})
        self.assertFalse(report['regional_style_assumed'])
        self.assertFalse(report['goals_baseline_calibrated'])


class OddsAndCalibration(unittest.TestCase):
    def test_unidentified_bookmaker_never_exec_certified(self):
        payload=[{'fixture':{'id':221001},'update':now(),
                  'odds':[{'id':36,'name':'Goals Over/Under',
                           'values':[{'value':'Over 2.5','odd':'1.80','main':True}]}]}]
        quotes=extract(payload)
        self.assertEqual(len(quotes),1)
        self.assertTrue(quote_is_fresh(quotes[0]))
        self.assertIsNone(quotes[0]['bookmaker_id'])
        self.assertFalse(quotes[0]['execution_certified'])
        self.assertFalse(assess(quotes[0],.65,calibrated=True)['can_value'])

    def test_no_new_probability_calibration_from_two_outcomes(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.sqlite')
            with store.lock,store.conn() as c:
                for fid,p,status in ((1,.75,'WON'),(2,.75,'LOST')):
                    c.execute('INSERT INTO candidate_result(fixture_id,brain,selection,line,probability,'
                              'entry_minute,entry_home,entry_away,mode,entry_at,frozen_json,status) '
                              'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                              (fid,'GOLES','OVER',2.5,p,45,1,1,'LIVE_SHADOW',now(),
                               jd({'fixture':{'league':'Premier League'},'model_version':'experimental'}),status))
            r=calibration_report(store)
            self.assertEqual(r['total_resolved'],2)
            self.assertAlmostEqual(r['brains']['GOLES']['brier_score'],.3125)
            self.assertEqual(r['brains']['GOLES']['calibration_status'],'INSUFFICIENT_UNIQUE_FIXTURES')
            self.assertFalse(r['models_fitted_here'])


class IntegratedResearchFirst(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'test.sqlite')
        self.fixture=match()
        self.store.save_fixture(self.fixture)
        self.cfg=Settings(mode='live',api_key='FAKE_KEY',openai_enabled=False,
                          context_events_daily_cap=0)
        self.engine=EliteEngine(self.cfg,self.store)
        self.history=[]

    async def asyncTearDown(self):
        await self.engine.provider.close()
        self.tmp.cleanup()

    def _analysis(self,f):
        from elite_next.markets import select_quote
        from elite_next.candidate_lifecycle import assess_research
        research=f.get('_next_research') or {}
        stage=assess_research(f,research,strong=True)
        q=select_quote(f.get('_next_odds') or [],'GOLES','OVER',2.5)
        quote={'price':q['odds'] if q else None,'price_time':q['source_updated_at'] if q else None,
               'price_fresh':bool(q),'price_provider':'API_FOOTBALL_LIVE',
               'price_market_id':36,'price_market_name':'Goals Over/Under',
               'price_bookmaker_id':None,'price_bookmaker_name':None,
               'price_observed_at':q.get('observed_at') if q else None,
               'market_status':'EXPERIMENTAL_UNCALIBRATED','corners_total':3}
        return {'fixture_id':f['fixture']['id'],
            'fixture':{'minute':f['fixture']['status']['elapsed'], 'home':'A','away':'B',
                       'score':f['goals'],'period':'2H','league':'Premier League','demo':False},
            'coverage':{'eligible':True,'status':'ELIGIBLE'},'quality':{'state':'HIGH'},
            'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':2.5,
                     'probability':.76,'research_priority':75,'forecast':{'model_version':'TEST_MODEL'}}},
            'candidate_lifecycle':stage,
            'master':{'official_status':'NO_BET','candidate_review':{'status':'LOCAL_STRONG_AWAITING_AI_REVIEW'}},
            'market_sync':{'state':'QUOTE_OBSERVED' if q else 'CHECKED_NO_VERIFIED_QUOTE',
                           'checked_at':f.get('_next_odds_at'),
                           'check_result':f.get('_next_odds_check_result')},
            'presentation':{'GOLES':quote},'research':research,
            'scout':{'state':'OBSERVATION'},'snapshot_fingerprint':'test'
        }

    async def test_frozen_entry_requires_research_without_requesting_prices(self):
        self.engine.analyze_fixture=self._analysis
        self.engine.analyses[self.fixture['fixture']['id']]=self._analysis(self.fixture)
        self.assertFalse(self.engine._ready_for_candidate_freeze(self.fixture,self._analysis(self.fixture)))
        async def fake(endpoint,params=None,**kwargs):
            self.history.append(endpoint)
            if endpoint=='fixtures':return previous(self.fixture,params['team'],8)
            if endpoint=='predictions':return [{'predictions':{'percent':{'home':'50%'}}}]
            if endpoint=='fixtures/lineups':return []
            if endpoint=='teams/statistics':return {
                'league':{'id':39,'season':2026},'team':{'id':params['team']},
                'fixtures':{'played':{'total':8,'home':4,'away':4}},
                'goals':{'for':{'average':{'home':'1.2','away':'1.1','total':'1.15'}},
                         'against':{'average':{'home':'1.0','away':'1.1','total':'1.05'}}}}
            if endpoint=='odds/live':return [{'fixture':{'id':221001},'update':now(),
                'odds':[{'id':36,'name':'Goals Over/Under','values':[{'value':'Over 2.5','odd':'1.80'}]}]}]
            raise AssertionError(endpoint)
        self.engine.provider.get=fake
        await self.engine._run_enrichment(self.fixture['fixture']['id'],self.fixture)
        self.assertIn('teams/statistics',self.history)
        self.assertNotIn('odds/live',self.history)
        from elite_next.results import report
        entries=report(self.store)['entries']
        self.assertEqual(len(entries),1)
        self.assertEqual(entries[0]['frozen']['research_lifecycle']['state'],'RESEARCH_READY')
        self.assertEqual(entries[0]['frozen']['engine_version'],VERSION)
        self.assertIsNone(entries[0]['frozen']['price_at_entry'])
        self.assertFalse(entries[0]['frozen']['price_execution_certified'])

    async def test_bad_history_remains_pending_and_does_not_fetch_odds(self):
        self.engine.analyze_fixture=self._analysis
        self.engine.analyses[self.fixture['fixture']['id']]=self._analysis(self.fixture)
        async def fake(endpoint,params=None,**kwargs):
            self.history.append(endpoint)
            if endpoint=='fixtures':return previous(self.fixture,params['team'],2)
            if endpoint=='predictions':return []
            if endpoint=='fixtures/lineups':return []
            if endpoint=='teams/statistics':return {}
            raise AssertionError('unexpected market/request '+endpoint)
        self.engine.provider.get=fake
        await self.engine._run_enrichment(self.fixture['fixture']['id'],self.fixture)
        self.assertNotIn('odds/live',self.history)
        self.assertEqual(self.engine.analyses[self.fixture['fixture']['id']]['candidate_lifecycle']['state'],
                         'RESEARCH_INCOMPLETE')
        self.assertEqual(self.store.integrity(),'ok')
        from elite_next.results import report
        self.assertEqual(report(self.store)['summary']['total'],0)


if __name__=='__main__':unittest.main()
