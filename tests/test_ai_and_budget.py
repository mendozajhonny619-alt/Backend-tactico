"""No external HTTP traffic: all AI/network operations are mocked."""
import json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from elite_next.config import Settings
from elite_next.storage import Store
from elite_next.openai_review import Reviewer
from elite_next.brains import master
from elite_next.provider import FootballAPI,BudgetBlocked

class FakeResponse:
    def raise_for_status(self):pass
    def json(self):return {'model':'gpt-4.1-mini','usage':{'input_tokens':45,'output_tokens':25},
          'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps({
          'status':'REASSESS','focus_brain':'GOLES','explanation':'Verify shots timestamp',
          'evidence_refs':['quality.state'],'contradictions':['Freshness not verified'],
          'check':'REFRESH_STATS','uncertainties':['No source timestamp']})}]}]}
class FakeHTTP:
    calls=0
    async def __aenter__(self):return self
    async def __aexit__(self,*exc):pass
    async def post(self,*a,**kw):
        self.calls+=1
        return FakeResponse()

class TestReviewer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'a.sqlite')
        self.cfg=Settings(mode='live',api_key='NO_ACTUAL_KEY',openai_key='NO_ACTUAL_KEY',openai_enabled=True)
        self.reviewer=Reviewer(self.cfg,self.store)
    async def asyncTearDown(self):self.tmp.cleanup()
    async def test_review_produces_structured_recheck_and_dedup(self):
        dossier={'fixture':{'minute':66,'score':{'home':1,'away':1}},
           'quality':{'state':'MEDIUM','stats_age_seconds':4},
           'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':2.5,'probability':.63}},
           'snapshot_fingerprint':'abc123'}
        fake=FakeHTTP()
        with patch('elite_next.openai_review.httpx.AsyncClient',return_value=fake):
            first=await self.reviewer.review(601,dossier)
            self.assertEqual(first['answer']['check'],'REFRESH_STATS')
            dossier['quality']['stats_age_seconds']=22
            second=await self.reviewer.review(601,dossier)
            self.assertTrue(second['deduplicated'])
            self.assertEqual(fake.calls,1)
            self.assertEqual(self.store.count_calls('openai'),1)
    async def test_review_never_decides_signals(self):
        r=master({'eligible':True},{'state':'HIGH'},{'GOLES':{'state':'CANDIDATE'}},'live',
                 {'status':'BLOCK_RECOMMENDED'})
        self.assertFalse(r['can_publish'])
        self.assertIn('OPENAI_REVIEW_REQUIRES_VERIFICATION',r['reason_codes'])
    async def test_budget_hard_stop_without_http(self):
        cfg=Settings(mode='live',api_key='NO_ACTUAL_KEY',daily_limit=1,reserve=0)
        client=FootballAPI(cfg,self.store)
        self.store.log_call('api-football','fixtures')
        with self.assertRaises(BudgetBlocked):
            await client.get('fixtures',{'live':'all'},ttl=60)
        await client.close()

if __name__=='__main__':unittest.main()
