"""Integration checks are forced to DEMO: never spend API credits on test runs."""
import os,unittest
os.environ['JE_MODE']='demo'
os.environ['JE_OPENAI_ENABLED']='false'
from fastapi.testclient import TestClient
from elite_next.app import app
from elite_next.version import VERSION

class APITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(app);cls.client.__enter__()
    @classmethod
    def tearDownClass(cls):cls.client.__exit__(None,None,None)
    def test_status(self):
        d=self.client.get('/api/status').json()
        self.assertEqual(d['mode'],'demo')
        self.assertFalse(d['official_signals_enabled'])
    def test_dashboard_contract(self):
        r=self.client.get('/api/dashboard');self.assertEqual(r.status_code,200)
        d=r.json();self.assertIn('top_candidates',d);self.assertEqual(d['official_signals'],[])
    def test_details(self):
        d=self.client.get('/api/matches/900001').json()
        self.assertEqual(len(d['tactics']['rows']),23)
        self.assertIn('neural_shadow',d)
    def test_history(self):self.assertEqual(self.client.get('/api/history').status_code,200)
    def test_replay(self):
        d=self.client.get('/api/replay/900001').json()
        self.assertGreaterEqual(len(d['observations']),2)
    def test_coverage(self):
        d=self.client.get('/api/coverage').json()
        self.assertIn('observed_competitions',d)
    def test_no_private_config(self):
        text=self.client.get('/api/config/public').text
        self.assertNotIn('JE_API_FOOTBALL_KEY',text)
        self.assertNotIn('JE_OPENAI_KEY',text)
    def test_public_panel(self):self.assertEqual(self.client.get('/panel').status_code,200)
    def test_results_contract(self):
        r=self.client.get('/api/results');self.assertEqual(r.status_code,200)
        d=r.json();self.assertIn('summary',d);self.assertIn('by_brain',d)
        self.assertEqual(set(d['by_brain']),{'GOLES','FT','CORNERS'})
        self.assertEqual(d['scope'],'FROZEN_RESEARCH_CANDIDATES_NOT_OFFICIAL_BETS')
    def test_results_filters_and_unknown_detail(self):
        self.assertEqual(self.client.get('/api/results?brain=FT&state=PENDING').status_code,200)
        self.assertEqual(self.client.get('/api/results?brain=INVALID').status_code,422)
        self.assertEqual(self.client.get('/api/results/99999999').status_code,404)
    def test_daily_results_and_market_readonly_endpoints(self):
        d=self.client.get('/api/results/daily-summary')
        self.assertEqual(d.status_code,200)
        self.assertEqual(d.json()['cutoff_local'],'00:00')
        self.assertEqual(d.json()['timezone'],'America/La_Paz')
        self.assertEqual(len(d.json()['last_7_calendar_days']),7)
        self.assertEqual(self.client.get('/api/results?period=day3').status_code,200)
        self.assertEqual(self.client.get('/api/results?period=day7').status_code,200)
        self.assertEqual(self.client.get('/api/results?period=notvalid').status_code,422)
        quotes=self.client.get('/api/market-observations?fixture_id=900001')
        self.assertEqual(quotes.status_code,200)
        self.assertEqual(quotes.json()['fixture_id'],900001)
        self.assertEqual(self.client.get('/api/market-observations').status_code,422)

    def test_ai_impact_endpoint(self):
        d=self.client.get('/api/ai-impact').json()
        self.assertFalse(d['web_navigation_enabled'])
        self.assertEqual(self.client.get('/api/ai-impact/900001').status_code,200)
    def test_final_verification_queue_endpoint(self):
        r=self.client.get('/api/final-verification')
        self.assertEqual(r.status_code,200)
        d=r.json()
        self.assertEqual(d['scope'],'FT_90_MINUTES_VERIFICATION_ONLY')
        self.assertIn('pending_predictions',d)
        self.assertIn('daily_checks_cap',d)
        self.assertEqual(d['daily_checks_probed'],0)  # DEMO never contacts API-Football.
    def test_next21_diagnostics_read_only(self):
        r=self.client.get('/api/next21/diagnostics')
        self.assertEqual(r.status_code,200)
        item=r.json()
        self.assertFalse(item['restrictions']['official_signals'])
        self.assertTrue(item['restrictions']['unverified_model_probabilities']
                        if 'unverified_model_probabilities' in item['restrictions']
                        else item['analysis']['unverified_model_probabilities'])
        self.assertIn('active_fixtures',item['scanner'])
        self.assertIn('scout_reviews_today_utc',item['openai'])
        self.assertNotIn('api_key',r.text)

    def test_status_version_15(self):
        self.assertEqual(self.client.get('/api/status').json()['version'],VERSION)

if __name__=='__main__':unittest.main()
