"""Legacy quotation parsing and read-only tape migration contracts retained in NEXT3.

All HTTP responses are simulated. No actual provider calls or tokens.
"""
import asyncio
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from elite_next.config import Settings
from elite_next.engine import EliteEngine, fixture_market_quotes
from elite_next.markets import select_quote
from elite_next.results import report, freeze
from elite_next.storage import Store, utcnow


def recent(seconds=0):
    return (datetime.now(timezone.utc)-timedelta(seconds=seconds)).isoformat()


def fixture(i=801, minute=51, home=0, away=0):
    return {'fixture':{'id':i,'status':{'short':'2H','elapsed':minute}},
            'league':{'id':39,'name':'Premier League','country':'England'},
            'teams':{'home':{'id':100,'name':'A'},'away':{'id':200,'name':'B'}},
            'goals':{'home':home,'away':away},
            '_next_seen_at':recent(), '_next_research_at':recent()}


def quote_payload(i, timestamp=None, market=36, price='1.91'):
    return [{'fixture':{'id':i},'update':timestamp or recent(),
             'odds':[{'id':market,'name':'Goals Over/Under',
                      'values':[{'value':'Over 1.5','odd':price}]}]}]


class ContractSelection(unittest.TestCase):
    def _q(self,age=0,price=1.83,desk='GOLES',selection='OVER',line=1.5,main=False,fixture_id=70):
        return {'fixture_id':fixture_id,'desk':desk,'selection':selection,'line':line,
                'odds':price,'provider':'API_FOOTBALL_LIVE',
                'source_updated_at':recent(age),'source_timestamp_verified':True,
                'main':main,'suspended':False}

    def test_newest_source_time_beats_larger_price(self):
        quotes=[self._q(age=30,price=3.7),self._q(age=2,price=1.65)]
        self.assertEqual(select_quote(quotes,'GOLES','OVER',1.5)['odds'],1.65)

    def test_main_only_tiebreak_and_price_not_primary(self):
        stamp=recent()
        a=self._q(price=2.3);b=self._q(price=1.85,main=True)
        a['source_updated_at']=b['source_updated_at']=stamp
        self.assertIs(select_quote([a,b],'GOLES','OVER',1.5),b)

    def test_refuse_stale_unverified_and_wrong_contract(self):
        for quote in (self._q(age=400),self._q(desk='CORNERS'),
                      self._q(selection='UNDER'),self._q(line=2.5),self._q(price=1.0)):
            self.assertIsNone(select_quote([quote],'GOLES','OVER',1.5))
        q=self._q();q['source_timestamp_verified']=False
        self.assertIsNone(select_quote([q],'GOLES','OVER',1.5))

    def test_preserve_two_bookmakers_in_normalizer(self):
        raw=[{'fixture':{'id':83},'update':recent(), 'odds':[
          {'id':36,'bookmaker':{'id':4,'name':'A'},'name':'Total Goals','values':[{'value':'Over 1.5','odd':'1.8'}]},
          {'id':36,'bookmaker':{'id':7,'name':'B'},'name':'Total Goals','values':[{'value':'Over 1.5','odd':'1.9'}]}]}]
        found=fixture_market_quotes(raw,83)
        self.assertEqual(len(found),2)
        self.assertEqual({x['bookmaker_name'] for x in found},{'A','B'})

    def test_additive_market_tape_migrates_legacy_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'original.sqlite'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE market_observation (fingerprint TEXT PRIMARY KEY,fixture_id INTEGER,desk TEXT,selection TEXT,market_name TEXT,market_id TEXT,line REAL,price REAL,provider_timestamp TEXT,timestamp_verified INTEGER,observed_at TEXT)')
                db.execute('INSERT INTO market_observation VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                  ('old',83,'GOLES','OVER','Total Goals','36',1.5,1.7,recent(),1,recent()))
            store=Store(path)
            self.assertEqual(store.integrity(),'ok')
            old=store.market_observations(83)[0]
            self.assertEqual(old['price'],1.7)
            self.assertIsNone(old['bookmaker_name'])
            q=fixture_market_quotes(quote_payload(83),83)[0]
            q['bookmaker_id']=7;q['bookmaker_name']='BetA'
            store.record_market_quotes(83,[q])
            new=store.market_observations(83)
            self.assertEqual(len(new),2)
            self.assertEqual(new[0]['bookmaker_name'],'BetA')
            self.assertEqual(store.integrity(),'ok')



# CandidateMarketTiming required prices before freezing. Its unchanged source
# is preserved in legacy_reference; NEXT3 disallows price requests entirely.
if __name__ == "__main__": unittest.main()

class LiveMarketDisplayTests(unittest.TestCase):
    def test_live_catalog_maps_goal_corner_and_correct_score(self):
        from elite_next.markets import extract,normalize_catalog,select_score_quote
        catalog=normalize_catalog([{'id':36,'name':'Over/Under Line'},
                                   {'id':37,'name':'Total Corners'},
                                   {'id':55,'name':'Correct Score'}])
        raw=[{'fixture':{'id':801},'update':recent(),'status':{'blocked':False,'stopped':False,'finished':False},
              'odds':[{'id':36,'name':'Over/Under Line','values':[{'value':'Over 2.5','odd':'1.63'}]},
                      {'id':37,'name':'Total Corners','values':[{'value':'Over 9.5','odd':'1.50'}]},
                      {'id':55,'name':'Correct Score','values':[{'value':'1:2','odd':'8.50'}]}]}]
        quotes=extract(raw,catalog=catalog,observed_at=recent())
        self.assertTrue(any(q['desk']=='GOLES' and q['selection']=='OVER' and q['line']==2.5 for q in quotes))
        self.assertTrue(any(q['desk']=='CORNERS' and q['selection']=='OVER' and q['line']==9.5 for q in quotes))
        score=select_score_quote(quotes,'1-2')
        self.assertIsNotNone(score);self.assertEqual(score['odds'],8.5)
        self.assertTrue(all(q['catalog_verified'] for q in quotes))
        self.assertTrue(all(q['bookmaker_id'] is None for q in quotes))

    def test_exact_line_and_under_ft_matching(self):
        from elite_next.markets import extract,select_quote
        raw=[{'fixture':{'id':802},'update':recent(),'odds':[{'id':36,'name':'Over/Under Line',
             'values':[{'value':'Under 2.5','odd':'1.71'},{'value':'Over 2.5','odd':'2.10'}]}]}]
        quotes=extract(raw,catalog={'36':'Over/Under Line'})
        self.assertEqual(select_quote(quotes,'GOLES','UNDER',2.5)['odds'],1.71)
        self.assertIsNone(select_quote(quotes,'GOLES','UNDER',3.5))

    def test_unverified_provider_timestamp_is_not_current(self):
        from elite_next.markets import extract,select_quote
        raw=[{'fixture':{'id':803},'odds':[{'id':36,'name':'Over/Under Line',
             'values':[{'value':'Over 1.5','odd':'1.80'}]}]}]
        q=extract(raw,catalog={'36':'Over/Under Line'})
        self.assertEqual(len(q),1)
        self.assertFalse(q[0]['source_timestamp_verified'])
        self.assertIsNone(select_quote(q,'GOLES','OVER',1.5))

    def test_suspended_fixture_does_not_publish_prices(self):
        from elite_next.markets import extract
        raw=[{'fixture':{'id':804},'status':{'blocked':True},'update':recent(),
             'odds':[{'id':36,'name':'Over/Under Line','values':[{'value':'Over 1.5','odd':'1.8'}]}]}]
        self.assertEqual(extract(raw,catalog={'36':'Over/Under Line'}),[])

    def test_market_catalog_cache_persists_between_store_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'cache.sqlite'
            store=Store(path)
            store.save_provider_reference('live-bets',[{'id':36,'name':'Over/Under Line'}])
            reopened=Store(path).get_provider_reference('live-bets',86400)
            self.assertEqual(reopened['payload'][0]['id'],36)

    def test_presentation_attaches_only_exact_fresh_reference_price(self):
        from elite_next.presentation import candidate_view
        q={'fixture_id':901,'desk':'GOLES','selection':'OVER','line':2.5,'odds':1.63,
           'provider':'API_FOOTBALL_LIVE','source_updated_at':recent(),
           'source_timestamp_verified':True,'observed_at':recent(),
           'market_name':'Over/Under Line','market_id':36,'catalog_verified':True}
        a={'fixture_id':901,'fixture':{'home':'A','away':'B','minute':63,'score':{'home':0,'away':2}},
           'brains':{'GOLES':{'state':'CANDIDATE','line':2.5,'probability':.65,'event_contract':{'line':2.5,'event_type':'GOALS_OVER'}}},
           'market_quotes':[q],'market_sync':{'state':'QUOTES_AVAILABLE','quote_ttl_seconds':90},
           'quality':{},'master':{},'candidate_lifecycle':{},'observed_stats':{}}
        view=candidate_view(a,'GOLES')
        self.assertTrue(view['price_fresh']);self.assertEqual(view['price'],1.63)
        self.assertEqual(view['market_status'],'REFERENCE_PRICE_ONLY')
        self.assertEqual(view['probability'],.65)  # the price does not alter the brain probability
        a['brains']['GOLES']['line']=3.5;a['brains']['GOLES']['event_contract']['line']=3.5
        wrong=candidate_view(a,'GOLES')
        self.assertFalse(wrong['price_fresh']);self.assertIsNone(wrong['price'])
        self.assertEqual(wrong['market_sync_state'],'NO_EXACT_LINE_MATCH')
        under={**q,'desk':'GOLES','selection':'UNDER','line':2.5,'odds':1.71}
        ft={**a,'brains':{'FT':{'state':'CANDIDATE','line':2.5,'probability':.72,
             'event_contract':{'line':2.5,'event_type':'NO_MORE_GOALS'}}},'market_quotes':[under]}
        ft_view=candidate_view(ft,'FT')
        self.assertTrue(ft_view['price_fresh']);self.assertEqual(ft_view['price'],1.71)
        corner={**q,'desk':'CORNERS','selection':'OVER','line':9.5,'odds':1.50}
        co={**a,'brains':{'CORNERS':{'state':'CANDIDATE','line':9.5,'probability':.61,
             'event_contract':{'line':9.5,'event_type':'CORNERS_OVER'}}},'market_quotes':[corner]}
        co_view=candidate_view(co,'CORNERS')
        self.assertTrue(co_view['price_fresh']);self.assertEqual(co_view['price'],1.50)

class LiveOddsEngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'live-odds.sqlite')
        settings=Settings(mode='live',api_key='TEST_ONLY',odds_enabled=True,
                          odds_poll_seconds=60,odds_daily_limit=120,odds_quote_ttl_seconds=90)
        self.engine=EliteEngine(settings,self.store)

    async def asyncTearDown(self):
        await self.engine.stop()
        self.tmp.cleanup()

    async def test_global_live_odds_are_fetched_only_for_candidate_and_attached_by_fixture(self):
        f=fixture(905,minute=63,home=0,away=2)
        self.store.save_fixture(f)
        brain={'state':'CANDIDATE','line':2.5,'probability':.65,
               'event_contract':{'event_type':'GOALS_OVER','line':2.5}}
        self.engine.analyses={905:{'fixture_id':905,'brains':{'GOLES':brain}}}
        calls=[]
        catalog=[{'id':36,'name':'Over/Under Line'},{'id':37,'name':'Total Corners'}]
        live=[{'fixture':{'id':905},'update':recent(),'status':{'blocked':False,'stopped':False,'finished':False},
               'odds':[{'id':36,'name':'Over/Under Line','values':[{'value':'Over 2.5','odd':'1.63'}]}]},
              {'fixture':{'id':906},'update':recent(),'status':{'blocked':False,'stopped':False,'finished':False},
               'odds':[{'id':36,'name':'Over/Under Line','values':[{'value':'Over 2.5','odd':'1.80'}]}]}]
        async def fake_get(endpoint,params=None,ttl=60,critical=False,fixture_id=None):
            calls.append(endpoint)
            return catalog if endpoint=='odds/live/bets' else live
        self.engine.provider.get=fake_get
        self.engine.provider.provenance=lambda endpoint,params=None:{'received_at':recent()}
        self.engine.analyze_fixture=lambda current:{'fixture_id':905,'fixture':current,
            'brains':{'GOLES':brain},'market_quotes':fixture_market_quotes(current.get('_next_odds'),905)}
        result=await self.engine.refresh_live_odds()
        self.assertEqual(result['state'],'REFERENCE_SNAPSHOT_RECEIVED')
        self.assertEqual(calls,['odds/live/bets','odds/live'])
        saved=self.store.fixture(905)
        self.assertEqual(len(saved['_next_odds']),1)
        self.assertEqual(saved['_next_odds'][0]['odds'],1.63)
        self.assertEqual(self.store.market_observations(905)[0]['price'],1.63)
        self.assertEqual(self.engine.analyses[905]['market_quotes'][0]['fixture_id'],905)
        # The other fixture's quote is never attached to fixture 905.
        self.assertNotIn(906,[q['fixture_id'] for q in saved['_next_odds']])

    async def test_no_candidate_means_no_live_odds_request(self):
        self.engine.analyses={}
        calls=[]
        async def fake_get(*args,**kwargs):
            calls.append(args[0]);return []
        self.engine.provider.get=fake_get
        result=await self.engine.refresh_live_odds()
        self.assertEqual(result['state'],'WAITING_FOR_CANDIDATE')
        self.assertEqual(calls,[])

    async def test_daily_odds_cap_blocks_request_without_touching_brain(self):
        f=fixture(907,minute=63)
        self.store.save_fixture(f)
        brain={'state':'CANDIDATE','line':2.5,'probability':.65}
        self.engine.analyses={907:{'fixture_id':907,'brains':{'GOLES':brain}}}
        self.store.count_endpoint_calls_today=lambda provider,endpoint:120 if endpoint=='odds/live' else 0
        calls=[]
        async def fake_get(*args,**kwargs):calls.append(args[0]);return []
        self.engine.provider.get=fake_get
        result=await self.engine.refresh_live_odds()
        self.assertEqual(result['state'],'DAILY_ODDS_CAP_REACHED')
        self.assertEqual(calls,[])
        self.assertEqual(brain['probability'],.65)

    def test_frozen_event_keeps_reference_price_as_non_executable_metadata(self):
        from elite_next.event_ledger import freeze_event,report as event_report
        analysis={'fixture_id':908,'brains':{'GOLES':{'event_contract':{
                    'event_type':'GOALS_OVER','line':2.5}}},'quality':{},'momentum':{},
                  'data_provenance':{},'competition_context':None}
        entry={'fixture_id':908,'brain':'GOLES','selection':'OVER','line':2.5,
               'probability':.65,'entry_minute':63,'entry_score':{'home':0,'away':2},
               'model_version':'test-v1','price_at_entry':1.63,
               'price_provider':'API_FOOTBALL_LIVE','price_time':recent(),
               'price_market_name':'Over/Under Line','price_bookmaker_name':None,
               'price_execution_certified':False}
        self.assertTrue(freeze_event(self.store,analysis,'GOLES',entry))
        saved=event_report(self.store)['events'][0]['entry']
        self.assertEqual(saved['price_at_entry'],1.63)
        self.assertTrue(saved['market_price_display_only'])
        self.assertFalse(saved['market_execution_certified'])

    def test_report_links_nearest_exact_contract_price_without_mutating_entry(self):
        from elite_next.event_ledger import freeze_event,report as event_report
        analysis={'fixture_id':909,'brains':{'GOLES':{'event_contract':{
                    'event_type':'GOALS_OVER','line':2.5}}},'quality':{},'momentum':{},
                  'data_provenance':{},'competition_context':None}
        entry={'fixture_id':909,'brain':'GOLES','selection':'OVER','line':2.5,
               'probability':.65,'entry_minute':63,'entry_score':{'home':0,'away':2},
               'model_version':'test-v1'}
        self.assertTrue(freeze_event(self.store,analysis,'GOLES',entry))
        self.store.record_market_quotes(909,[{'fixture_id':909,'desk':'GOLES','selection':'OVER',
            'line':2.5,'odds':1.63,'source_updated_at':recent(),
            'source_timestamp_verified':True,'market_id':36,'market_name':'Over/Under Line',
            'provider':'API_FOOTBALL_LIVE'}])
        result=event_report(self.store)['events'][0]['entry']
        self.assertEqual(result['price_at_entry'],1.63)
        self.assertEqual(result['price_snapshot_relation'],'NEAREST_EXACT_CONTRACT_OBSERVATION_WITHIN_90S')
        self.assertFalse(result['price_at_entry_verified'])

    async def test_live_catalog_failure_is_negative_cached_for_24h(self):
        from elite_next.provider import ProviderUnavailable
        calls=[]
        async def fail(*args,**kwargs):
            calls.append(args[0]);raise ProviderUnavailable('catalog unavailable')
        self.engine.provider.get=fail
        first=await self.engine._live_odds_catalog()
        second=await self.engine._live_odds_catalog()
        self.assertEqual(first[1],'CATALOG_UNAVAILABLE_ProviderUnavailable')
        self.assertEqual(second[1],'CATALOG_UNAVAILABLE_ProviderUnavailable')
        self.assertEqual(calls,['odds/live/bets'])
