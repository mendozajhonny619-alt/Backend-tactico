"""NEXT 1.5: simulated integrations, no billable requests or credentials."""
import asyncio,json,tempfile,unittest
from pathlib import Path
from unittest.mock import AsyncMock,Mock,patch
import httpx
from elite_next.config import Settings
from elite_next.storage import Store
from elite_next.engine import EliteEngine
from elite_next.brains import master
from elite_next.coordination import candidate_stage,master_response
from elite_next.openai_review import Reviewer
from elite_next.ai_audit import compare_review,fixture_impact,build_daily_impact
from elite_next.datatruth import now

STRONG={'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':2.5,
                'probability':.55,'research_priority':66,'reason':'GOAL_REAL_PRESSURE_CANDIDATE'}}
REASSESS={'status':'REASSESS','focus_brain':'GOLES','explanation':'Remates recientes no verificables',
          'evidence_refs':['quality.state'],'contradictions':['Datos no coherentes'],
          'check':'VERIFY_SCORE','uncertainties':['Revisar reloj']}

def fixture():
    return {'fixture':{'id':1001,'status':{'short':'2H','elapsed':70}},
       'league':{'id':39,'name':'Premier League','country':'England','season':2026},
       'teams':{'home':{'id':11,'name':'Local'},'away':{'id':12,'name':'Visita'}},
       'goals':{'home':1,'away':0},'_next_seen_at':now(),
       '_next_odds':[],'_next_odds_at':now(),
       '_next_research':{'sources':[]},'_next_research_at':now()}

def analysis(review=None):
    return {'fixture_id':1001,'fixture':{'minute':70,'score':{'home':1,'away':0}},
        'coverage':{'eligible':True},'quality':{'state':'HIGH'},
        'brains':STRONG,'master':master({'eligible':True},{'state':'HIGH'},STRONG,'live',review),
        'research':{'sources':[]},'odds':[], 'presentation':{},
        'snapshot_fingerprint':'abc'}

class AIErrorResponse:
    def __init__(self,status,code=None):
        self.status_code=status
        self.headers={}
        self.request=httpx.Request('POST','https://api.openai.com/v1/responses')
        self._code=code
    def json(self):return {'error':{'code':self._code}}
    def raise_for_status(self):
        raise httpx.HTTPStatusError('safe fake HTTP failure',request=self.request,response=self)

class FakeRemote:
    def __init__(self,status=401,code=None):
        self.status=status;self.code=code;self.calls=0
    async def __aenter__(self):return self
    async def __aexit__(self,*a):return False
    async def post(self,*a,**kw):
        self.calls+=1
        return AIErrorResponse(self.status,self.code)

class TestMasterResponse(unittest.TestCase):
    def test_review_has_real_candidate_stage_without_authorizing_bet(self):
        original=analysis()
        audited=analysis(REASSESS)
        self.assertEqual(original['master']['official_status'],'NO_BET')
        self.assertEqual(audited['master']['official_status'],'NO_BET')
        self.assertEqual(audited['master']['candidate_review']['status'],'AI_REASSESSMENT_ON_HOLD')
        r=compare_review(original,audited,{'snapshot_hash':'abc','answer':REASSESS})
        self.assertTrue(r['changed_candidate_review_state'])
        self.assertFalse(r['changed_master_status'])
        self.assertFalse(r['claim_improved_accuracy'])
    def test_ai_cannot_set_calibrated_probability_or_publish(self):
        review={**REASSESS,'status':'CONSISTENT','check':'NONE'}
        m=master({'eligible':True},{'state':'HIGH'},STRONG,'live',review)
        self.assertEqual(m['candidate_review']['status'],'AI_CONSISTENT_REVIEWED')
        self.assertFalse(m['can_publish']);self.assertFalse(m['candidate_review']['officially_authorized'])
    def test_downgrade_is_candidate_change_not_official_signal(self):
        before=analysis()
        after=analysis()
        after['brains']={'GOLES':{'state':'OBSERVE','strength':'UNCONFIRMED'}}
        r=master_response(before,after,'REFRESH_STATS',True,'API_FOOTBALL_FRESH_STATS')
        self.assertEqual(r['master_response'],'CANDIDATURA_DEGRADADA_TRAS_RECALCULO')
        self.assertFalse(r['changed_official_status'])
    def test_failed_check_never_approves(self):
        r=master_response(analysis(),analysis(),'VERIFY_ODDS',False,'NO_ODDS_RETURNED')
        self.assertEqual(r['master_response'],'MANTENER_EN_ESPERA_SIN_EVIDENCIA_NUEVA')

class TestDurableQueue(unittest.TestCase):
    def test_survives_restart_and_not_duplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'s.sqlite'
            store=Store(path)
            req={'created':now(),'origin_minute':70,'origin_score':{'home':1,'away':0}}
            self.assertTrue(store.queue_ai_recheck(1001,'hash1','VERIFY_SCORE',req))
            self.assertFalse(store.queue_ai_recheck(1001,'hash1','VERIFY_SCORE',req))
            other=Store(path)
            entries=other.pending_ai_rechecks()
            self.assertEqual(len(entries),1)
            self.assertEqual(entries[0]['check'],'VERIFY_SCORE')
            other.finish_ai_recheck(1001,'hash1','VERIFY_SCORE','COMPLETED',{'source':'CACHE'})
            self.assertEqual(other.pending_ai_rechecks(),[])
            self.assertEqual(other.ai_recheck_history(1001)[0]['status'],'COMPLETED')

class TestSessionCircuit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'s.sqlite')
        self.cfg=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True,
                          openai_calls_day=24,openai_daily_budget_usd=.10)
        self.rev=Reviewer(self.cfg,self.store)
        self.payload={'fixture':{'minute':70,'score':{'home':1,'away':0}},
                      'brains':STRONG,'quality':{'state':'HIGH'},'snapshot_fingerprint':'abc'}
    async def asyncTearDown(self):self.tmp.cleanup()
    async def test_401_stops_more_calls_same_session(self):
        remote=FakeRemote(401)
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=remote):
            first=await self.rev.review(1001,self.payload)
            second=await self.rev.review(1002,self.payload)
        self.assertEqual(first['reason'],'HTTP_401')
        self.assertEqual(second['status'],'DEFERRED')
        self.assertEqual(remote.calls,1)
        self.assertEqual(self.store.count_calls('openai'),1)
        self.assertEqual(self.rev.available()['blocked_reason'],'HTTP_401')
    async def test_429_quota_stops_more_calls(self):
        remote=FakeRemote(429,'insufficient_quota')
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=remote):
            first=await self.rev.review(1001,self.payload)
            second=await self.rev.review(1002,self.payload)
        self.assertEqual(first['reason'],'HTTP_429_QUOTA')
        self.assertEqual(remote.calls,1)
        self.assertEqual(second['status'],'DEFERRED')
    async def test_429_rate_limiter_sets_pause_without_spending_more(self):
        remote=FakeRemote(429,'rate_limit_exceeded')
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=remote):
            await self.rev.review(1001,self.payload)
            result=await self.rev.review(1002,self.payload)
        self.assertEqual(remote.calls,1)
        self.assertEqual(result['status'],'DEFERRED')
        self.assertGreater(self.rev.available()['retry_after_seconds'],0)
    async def test_no_web_enabled_in_request(self):
        self.assertEqual(self.rev.available()['allowed'],True)
        self.assertNotIn('web_search',json.dumps(self.rev.dossier(1001,self.payload)))

class TestEngineChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'s.sqlite')
        self.store.save_fixture(fixture())
        cfg=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True)
        self.engine=EliteEngine(cfg,self.store)
        self.engine.analyze_fixture=Mock(return_value=analysis())
        self.engine.reviewer.dossier=Mock(return_value=('{}','next-digest'))
        self.engine.provider.get=AsyncMock(side_effect=AssertionError('Provider should not be queried'))
    async def asyncTearDown(self):
        await self.engine.provider.close()
        self.tmp.cleanup()
    async def test_master_verifies_fresh_score_without_new_api(self):
        request={'check':'VERIFY_SCORE','digest':'hash','created':now(),
            'origin_minute':70,'origin_score':{'home':1,'away':0},'verdict':'REASSESS'}
        self.assertTrue(self.store.queue_ai_recheck(1001,'hash','VERIFY_SCORE',request))
        self.engine._pending_rechecks[1001]=request
        await self.engine.process_rechecks()
        self.engine.provider.get.assert_not_called()
        last=self.store.ai_recheck_history(1001)[0]
        self.assertEqual(last['status'],'COMPLETED')
        self.assertEqual(last['result']['verification_source'],'API_FOOTBALL_RECENT_SCORE_REUSED')
        self.assertIn('MASTER_RECONCILED_AFTER_CHECK',
            [x['phase'] for x in self.store.collaborations(1001)])
        self.assertEqual(self.engine.analyses[1001]['master']['official_status'],'NO_BET')
    async def test_stale_after_goal_skips_without_api_spend(self):
        request={'check':'VERIFY_SCORE','digest':'hash','created':now(),
            'origin_minute':70,'origin_score':{'home':0,'away':0},'verdict':'REASSESS'}
        self.store.queue_ai_recheck(1001,'hash','VERIFY_SCORE',request)
        self.engine._pending_rechecks[1001]=request
        await self.engine.process_rechecks()
        self.engine.provider.get.assert_not_called()
        self.assertEqual(self.store.ai_recheck_history(1001)[0]['status'],'STALE')
    async def test_queued_master_check_from_real_review_mock(self):
        before=analysis()
        after=analysis(REASSESS)
        self.engine.analyze_fixture=Mock(side_effect=[before,before,after,after])
        self.engine._top_candidate_ids=Mock(return_value={1001})
        self.engine.reviewer.dossier=Mock(return_value=('{}','stable'))
        self.engine.reviewer.review=AsyncMock(return_value={
            'status':'SUCCESS','answer':REASSESS,'model':'gpt-4.1-mini','snapshot_hash':'stable'})
        await self.engine._run_enrichment(1001,self.store.fixture(1001))
        self.assertEqual(len(self.store.pending_ai_rechecks()),1)
        entries=self.store.collaborations(1001)
        phases=[x['phase'] for x in entries]
        self.assertIn('REVIEW_CONSIDERED_BY_MASTER',phases)
        self.assertIn('MASTER_CHECK_ACCEPTED',phases)
        review=next(x for x in entries if x['phase']=='REVIEW_CONSIDERED_BY_MASTER')
        self.assertEqual(review['master_before'],'NO_BET')
        self.assertEqual(review['master_after'],'NO_BET')
        self.assertFalse(review['details']['changed_decision'])
        self.assertTrue(review['details']['changed_candidate_stage'])
    async def test_no_check_requested_for_stale_fixture(self):
        before=analysis();after=analysis(REASSESS)
        self.engine.analyze_fixture=Mock(side_effect=[before,before,after,after])
        self.engine._top_candidate_ids=Mock(return_value={1001})
        self.engine.reviewer.dossier=Mock(return_value=('{}','changed'))
        self.engine.reviewer.review=AsyncMock(return_value={
            'status':'SUCCESS','answer':REASSESS,'model':'gpt-4.1-mini','snapshot_hash':'original'})
        await self.engine._run_enrichment(1001,self.store.fixture(1001))
        self.assertEqual(self.store.pending_ai_rechecks(),[])
        self.assertIn('STALE_REVIEW',[x['phase'] for x in self.store.collaborations(1001)])
    async def test_master_checks_report_without_claiming_accuracy(self):
        x=fixture_impact(self.store,1001)
        self.assertEqual(x['fixture']['home'],'Local')
        self.assertFalse(build_daily_impact(self.store)['genuine_improvement_proven'])

if __name__=='__main__':unittest.main()
