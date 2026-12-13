"""NEXT 1.5.2: recovered legacy live-odds shape and daily results, offline only."""
import tempfile, unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from elite_next.daily_results import bounds, overview, metadata
from elite_next.engine import fixture_market_quotes
from elite_next.markets import extract
from elite_next.results import report, freeze
from elite_next.storage import Store


class LegacyOddsRecovery(unittest.TestCase):
    def test_api_football_old_odds_key_goals(self):
        payload=[{'fixture':{'id':876},'update':'2026-11-15T19:30:00+00:00',
                  'status':{'stopped':False},
                  'odds':[{'id':36,'name':'Goals Over/Under',
                           'values':[{'value':'Over 2.5','odd':'1.90'},
                                     {'value':'Under 2.5','odd':'2.05'}]}]}]
        found=extract(payload)
        self.assertEqual(len(found),2)
        self.assertEqual(found[0]['desk'],'GOLES')
        self.assertTrue(all(q['source_timestamp_verified'] for q in found))
        self.assertEqual(found[0]['market_id'],36)
        self.assertEqual(found[0]['line'],2.5)

    def test_api_football_legacy_shape_corners(self):
        payload=[{'fixture':{'id':42},'update':'2026-11-15T19:33:00Z',
                 'odds':[{'id':55,'name':'Total Corners',
                          'values':[{'value':'Over 8.5','odd':'1,75'},
                                    {'value':'Under 8.5','odd':'2.10'}]}]}]
        found=extract(payload)
        self.assertEqual([(r['desk'],r['line'],r['odds']) for r in found],
                         [('CORNERS',8.5,1.75),('CORNERS',8.5,2.1)])

    def test_new_bets_shape_and_handicap(self):
        payload=[{'fixture':{'id':12},'bets':[{'id':36,'name':'Over/Under Line',
           'values':[{'value':'Over','odd':'1.95','handicap':'2.5'}]}]}]
        found=extract(payload)
        self.assertEqual(len(found),1)
        self.assertFalse(found[0]['source_timestamp_verified'])

    def test_skip_unrelated_odds_and_suspended(self):
        payload=[{'fixture':{'id':12},'odds':[
          {'id':1,'name':'Asian Handicap','values':[{'value':'Over 1.5','odd':'2.3'}]},
          {'id':2,'name':'1st Half Corners Over/Under','values':[{'value':'Over 4.5','odd':'1.88'}]},
          {'id':3,'name':'Team Goals Over/Under','values':[{'value':'Over 1.5','odd':'1.88'}]},
          {'id':4,'name':'Goals Over/Under','values':[{'value':'Over 1.5','odd':'1.88','suspended':True}]},
          {'id':5,'name':'Total Corners','values':[{'value':'Over 6.5','odd':'0.8'},
                                                  {'value':'Over 7.5','odd':'NaN'},
                                                  {'value':'Over 8.0','odd':'1.9'}]}]}]
        self.assertEqual(extract(payload),[])

    def test_filter_fixture_to_prevent_cross_game_quote(self):
        inp=[{'fixture':{'id':1},'odds':[{'name':'Total Goals','values':[{'value':'Over 1.5','odd':'1.9'}]}]},
             {'fixture':{'id':2},'odds':[{'name':'Total Goals','values':[{'value':'Over 1.5','odd':'1.3'}]}]}]
        self.assertEqual([q['odds'] for q in fixture_market_quotes(inp,2)],[1.3])

    def test_market_quote_tape_is_additive_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'db.sqlite')
            payload=[{'fixture':{'id':50},'update':'2026-11-15T19:33:00Z',
                'odds':[{'id':77,'name':'Total Corners','values':[{'value':'Over 8.5','odd':'1.8'}]}]}]
            quotes=fixture_market_quotes(payload,50)
            store.record_market_quotes(50,quotes)
            store.record_market_quotes(50,quotes)
            self.assertEqual(len(store.market_observations(50)),1)
            self.assertEqual(store.market_observations(50)[0]['timestamp_verified'],1)
            self.assertEqual(store.integrity(),'ok')

    def test_valid_provider_price_frozen_only_at_entry(self):
        from datetime import datetime,timezone
        from elite_next.storage import utcnow
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'db.sqlite')
            stamp=utcnow()
            entry={'fixture_id':112,'fixture':{'minute':55,'score':{'home':0,'away':0},'demo':False},
                   'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':1.5,'probability':.6}},
                   'presentation':{'GOLES':{'price':1.84,'price_fresh':True,
                     'price_time':stamp,'price_provider':'API_FOOTBALL_LIVE',
                     'price_market_id':36,'price_market_name':'Total Goals'}},
                   'master':{'official_status':'NO_BET'}}
            self.assertTrue(freeze(store,entry,'GOLES'))
            saved=report(store)['entries'][0]['frozen']
            self.assertEqual(saved['price_at_entry'],1.84)
            self.assertEqual(saved['price_market_id'],36)
            self.assertFalse(saved['market_price_at_entry_verified'])
            self.assertTrue(saved['price_source_timestamp_verified'])
            self.assertEqual(saved['price_snapshot_relation'],'CAPTURED_DURING_CONTRACT_FREEZE')

    def test_price_freeze_only_with_fresh_authenticated_provider_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'db.sqlite')
            entry={'fixture_id':111,'fixture':{'minute':55,'score':{'home':0,'away':0},'demo':False},
                   'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':1.5,'probability':.6}},
                   'presentation':{'GOLES':{'price':1.84,'price_fresh':True,
                     'price_time':'2020-01-01T00:00:00Z','price_provider':'API_FOOTBALL_LIVE'}},
                   'master':{'official_status':'NO_BET'}}
            freeze(store,entry,'GOLES')
            self.assertIsNone(report(store)['entries'][0]['frozen']['price_at_entry'])
            self.assertFalse(report(store)['entries'][0]['frozen']['market_price_at_entry_verified'])


class DailyResultsRecovery(unittest.TestCase):
    NOW=datetime(2026,11,15,14,0,tzinfo=timezone.utc) # 10 am Bolivia
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/'test.sqlite')
    def tearDown(self):
        self.temp.cleanup()
    def put(self,fixture,entry_at,brain,status):
        with self.store.conn() as c:
            c.execute('INSERT INTO candidate_result(fixture_id,brain,selection,line,probability,'
               'entry_minute,entry_home,entry_away,mode,entry_at,frozen_json,status) '
               'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
               (fixture,brain,'OVER',1.5,.6,32,0,0,'LIVE_SHADOW',entry_at,'{}',status))

    def test_today_boundary_exact_midnight_bo(self):
        start,end=bounds('today',self.NOW)
        self.assertEqual(start.isoformat(),'2026-11-15T04:00:00+00:00')
        self.assertEqual(end.isoformat(),'2026-11-16T04:00:00+00:00')
        self.put(1,'2026-11-15T03:59:59+00:00','GOLES','LOST')
        self.put(2,'2026-11-15T04:00:00+00:00','GOLES','WON')
        self.put(3,'2026-11-15T12:00:00+00:00','CORNERS','PENDING')
        s=report(self.store,period='today',now=self.NOW)
        self.assertEqual((s['summary']['won'],s['summary']['lost'],s['summary']['pending']), (1,0,1))
        self.assertEqual(report(self.store,period='yesterday',now=self.NOW)['summary']['lost'],1)
        self.assertEqual(report(self.store,period='all',now=self.NOW)['summary']['total'],3)
        self.assertEqual(metadata('today',self.NOW)['cutoff_local'],'00:00')

    def test_exact_three_and_seven_days_and_rolling(self):
        self.put(11,'2026-11-12T16:00:00+00:00','GOLES','WON') # 3 days ago
        self.put(12,'2026-11-08T12:00:00+00:00','FT','LOST') # 7 days ago
        self.put(13,'2026-11-14T12:00:00+00:00','FT','WON')
        self.assertEqual(report(self.store,period='day3',now=self.NOW)['summary']['won'],1)
        self.assertEqual(report(self.store,period='day7',now=self.NOW)['summary']['lost'],1)
        self.assertEqual(report(self.store,period='3d',now=self.NOW)['summary']['won'],1)
        self.assertEqual(report(self.store,period='7d',now=self.NOW)['summary']['total'],2)
        self.assertEqual(report(self.store,period='all',now=self.NOW)['summary']['total'],3)

    def test_late_result_credited_to_original_entry_day(self):
        self.put(30,'2026-11-14T05:00:00+00:00','FT','PENDING')
        with self.store.conn() as c:
            c.execute("UPDATE candidate_result SET status='WON' WHERE fixture_id=30")
        d=overview(self.store,now=self.NOW)
        self.assertEqual(d['periods']['yesterday']['summary']['won'],1)
        self.assertEqual(d['periods']['today']['summary']['total'],0)
        self.assertEqual(d['last_7_calendar_days'][0]['total'],0)
        self.assertFalse(d['history_deleted_at_rollover'])

    def test_zero_today_does_not_delete_old_history(self):
        self.put(100,'2026-11-14T21:00:00+00:00','CORNERS','WON')
        self.assertEqual(report(self.store,period='today',now=self.NOW)['summary']['total'],0)
        self.assertEqual(report(self.store)['summary']['won'],1)
        with self.assertRaises(ValueError):bounds('invalid',self.NOW)


if __name__=='__main__':unittest.main()
