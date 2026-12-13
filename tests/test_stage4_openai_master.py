"""Stage 1.3 regression: no network calls, no API tokens, no sensitive values."""
import asyncio,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from elite_next.config import Settings
from elite_next.storage import Store,utcnow
from elite_next.openai_review import Reviewer
from elite_next.engine import EliteEngine
from elite_next.results import freeze,report

class DummyResponse:
    def raise_for_status(self):pass
    def json(self):
        return {'status':'completed','model':'gpt-4.1-mini','usage':{'input_tokens':230,'output_tokens':70},
           'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps({
              'status':'REASSESS','focus_brain':'GOLES','explanation':'Reloj sin prueba externa',
              'evidence_refs':['quality.state'],'contradictions':['Fuente temporal incierta'],
              'check':'VERIFY_SCORE','uncertainties':['Timestamp no verificado']})}]}]}

class DummyHTTP:
    def __init__(self):self.calls=0
    async def __aenter__(self):return self
    async def __aexit__(self,*x):pass
    async def post(self,*a,**kw):
        self.calls+=1
        assert 'api.openai.com/v1/responses' in a[0]
        return DummyResponse()

class BrokenHTTP(DummyHTTP):
    async def post(self,*a,**kw):
        self.calls+=1
        raise httpx.ConnectTimeout('offline simulation')

class CancelHTTP(DummyHTTP):
    async def post(self,*a,**kw):
        self.calls+=1
        raise asyncio.CancelledError()

DOSSIER={'fixture':{'minute':66,'score':{'home':1,'away':1}},
        'quality':{'state':'HIGH'},'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG',
          'line':2.5,'probability':.67},'FT':{'state':'OBSERVE'}},
        'snapshot_fingerprint':'abc123','research':{'sources':[]}}

class LocalAICases(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'candidate.sqlite')
        self.cfg=Settings(mode='live',api_key='NO_REAL_KEY',openai_key='NO_REAL_KEY',
                          openai_enabled=True,openai_calls_day=24,openai_daily_budget_usd=0.10)
        self.rev=Reviewer(self.cfg,self.store)
    async def asyncTearDown(self):self.tmp.cleanup()

    async def test_24_attempt_limit_not_six(self):
        self.assertEqual(self.cfg.openai_calls_day,24)
        self.assertEqual(self.cfg.openai_daily_budget_usd,0.10)
        for idx in range(23):
            out,reason=self.store.claim_ai_attempt(500+idx,str(idx),'gpt-4.1-mini',0.002,24,.10)
            self.assertIsNotNone(out)
        out,reason=self.store.claim_ai_attempt(999,'999','gpt-4.1-mini',0.002,24,.10)
        self.assertIsNotNone(out)
        out,reason=self.store.claim_ai_attempt(1000,'1000','gpt-4.1-mini',0.002,24,.10)
        self.assertIsNone(out)
        self.assertEqual(reason,'DAILY_CALL_LIMIT')
        self.assertEqual(self.store.count_calls('openai'),24)

    async def test_budget_usd_blocks_before_network(self):
        cfg=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True,
                     openai_calls_day=24,openai_daily_budget_usd=0.000001)
        dummy=DummyHTTP()
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=dummy):
            result=await Reviewer(cfg,self.store).review(1,DOSSIER)
        self.assertEqual(result['reason'],'LOCAL_USD_BUDGET')
        self.assertEqual(dummy.calls,0)

    async def test_only_candidates_get_paid_review(self):
        obs=json.loads(json.dumps(DOSSIER));obs['brains']['GOLES']['state']='OBSERVE'
        fake=DummyHTTP()
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=fake):
            result=await self.rev.review(2,obs)
        self.assertEqual(result['reason'],'NOT_STRONG_CANDIDATE')
        self.assertEqual(fake.calls,0)

    async def test_success_dedupe_with_real_usage_recorded(self):
        fake=DummyHTTP()
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=fake):
            first=await self.rev.review(3,DOSSIER)
            second=await self.rev.review(3,DOSSIER)
        self.assertEqual(first['status'],'SUCCESS')
        self.assertEqual(second['deduplicated'],True)
        self.assertEqual(fake.calls,1)
        self.assertEqual(self.store.ai_budget_status()['requests_total'],1)
        self.assertEqual(self.store.daily_openai_usage()['successful_responses'],1)
        self.assertEqual(self.store.provider_activity('openai')['last_success']['status'],'SUCCESS')
        self.assertEqual(self.store.ai_budget_status()['local_reserved_usd'],0)
        self.assertGreater(self.store.ai_budget_status()['local_estimated_usd'],0)

    async def test_timeout_is_not_a_success(self):
        broken=BrokenHTTP()
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=broken):
            result=await self.rev.review(7,DOSSIER)
        self.assertEqual(result['status'],'ERROR')
        activity=self.store.provider_activity('openai')
        self.assertIsNone(activity['last_success'])
        self.assertEqual(activity['failed_in_recent_log'],1)
        engine=EliteEngine(self.cfg,self.store)
        self.assertEqual(engine.health()['openai']['state'],'SIN_RESPUESTA_EXITOSA')
        self.assertEqual(engine.health()['openai']['successful_response_verified'],False)
        await engine.provider.close()

    async def test_cancel_is_recorded_interrupted_not_left_pending(self):
        broken=CancelHTTP()
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=broken):
            with self.assertRaises(asyncio.CancelledError):
                await self.rev.review(8,DOSSIER)
        self.assertEqual(self.store.provider_activity('openai')['last_attempt']['status'],'INTERRUPTED')
        self.assertEqual(self.store.count_calls('openai'),1)
        self.assertEqual(self.store.ai_budget_status()['unfinished'],0)

    async def test_old_unfinished_requests_recovered_and_preserved(self):
        old=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
        with self.store.conn() as c:
            c.execute('INSERT INTO call_log(called_at,provider,endpoint,fixture_id,status) '
                      'VALUES(?,?,?,?,?)',(old,'openai','responses',1,'REQUESTED'))
        self.assertEqual(self.store.recover_openai_unfinished(),1)
        self.assertEqual(self.store.provider_activity('openai')['last_attempt']['status'],'INTERRUPTED')
        # The historical attempt may belong to the previous UTC billing date.
        self.assertEqual(self.store.count_calls('openai',day=old[:10]),1)
        self.assertTrue(self.store.ai_budget_status(day=old[:10])['unknown_legacy_cost'])

    async def test_collaboration_audit_stores_master_unchanged(self):
        self.store.collaboration_event(18,'REVIEW_CONSIDERED_BY_MASTER',
             digest='myhash',verdict='REASSESS',check='VERIFY_SCORE',
             master_before='NO_BET',master_after='NO_BET',
             details={'changed_decision':False})
        log=self.store.collaborations(fixture_id=18)
        self.assertEqual(len(log),1)
        self.assertEqual(log[0]['master_before'],log[0]['master_after'])
        self.assertFalse(log[0]['details']['changed_decision'])

    async def test_cannot_bypass_per_fixture_limits(self):
        i,reason=self.store.claim_ai_attempt(13,'a','gpt-4.1-mini',0.002,24,.1)
        self.assertIsNotNone(i)
        self.store.finish_ai_attempt(i,'ERROR',error_code='TEST')
        j,reason=self.store.claim_ai_attempt(13,'b','gpt-4.1-mini',0.002,24,.1)
        self.assertIsNone(j)
        self.assertEqual(reason,'PER_FIXTURE_MIN_INTERVAL_300S')

    async def test_conflict_result_has_price_snapshot_optional(self):
        a={'fixture_id':15,'fixture':{'minute':75,'score':{'home':1,'away':0},'demo':False},
           'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':1.5,'probability':.7}},
           'presentation':{'GOLES':{'price':1.7,'price_provider':'TEST',
                      'price_time':datetime.now(timezone.utc).isoformat(),'price_fresh':True,'market_status':'MARKET_OBSERVED'}},
           'quality':{'state':'HIGH'}}
        self.assertTrue(freeze(self.store,a,'GOLES'))
        frozen=report(self.store)['entries'][0]['frozen']
        self.assertEqual(frozen['price_at_entry'],1.7)
        self.assertEqual(frozen['entry_score'],{'home':1,'away':0})
        a['brains']['GOLES']['line']=4.5
        self.assertFalse(freeze(self.store,a,'GOLES'))
        self.assertEqual(report(self.store)['entries'][0]['frozen']['line'],1.5)

if __name__=='__main__':unittest.main()
