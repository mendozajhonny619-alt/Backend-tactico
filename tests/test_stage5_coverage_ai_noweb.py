"""NEXT 1.4 offline regression. No external API, no user keys."""
import asyncio,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from elite_next.coverage import classify,load_catalog
from elite_next.coverage_matrix import per_brain
from elite_next.coverage_observed import summary
from elite_next.ai_audit import compare_review, build_daily_impact,fixture_impact
from elite_next.storage import Store
from elite_next.config import Settings
from elite_next.openai_review import Reviewer
from elite_next.demo import fixtures


def fix(i=39,name='Premier League',country='England'):
    return {'fixture':{'id':1001,'status':{'short':'2H','elapsed':77}},
        'league':{'id':i,'name':name,'country':country,'season':2026},
        'teams':{'home':{'id':11,'name':'Adult Home FC'},'away':{'id':12,'name':'Adult Away FC'}},
        'goals':{'home':0,'away':0}}


class CoverageV14Tests(unittest.TestCase):
    def test_catalog_includes_reviewable_legacy_pairs(self):
        self.assertGreaterEqual(len(load_catalog()),20)
        self.assertTrue(classify(fix(39,'Premier League','England'))['eligible'])
        self.assertTrue(classify(fix(141,'Segunda Division','Spain'))['eligible'])
    def test_mismatched_country_does_not_inherit_id(self):
        got=classify(fix(39,'Premier League','Poland'))
        self.assertFalse(got['eligible'])
        self.assertEqual(got['reason'],'CATALOG_ID_COUNTRY_MISMATCH')
    def test_id_with_wrong_name_not_eligible(self):
        self.assertEqual(classify(fix(39,'III Liga','England'))['status'],'EXCLUDED')
    def test_youth_friendlies_blocked(self):
        f=fix(10,'Friendlies','World');f['teams']['home']['name']='Spain U19'
        self.assertEqual(classify(f)['reason'],'AGE_OR_RESERVE')
    def test_adult_friendlies_excluded(self):
        self.assertFalse(classify(fix(667,'Friendlies Clubs','World'))['eligible'])
    def test_unknown_verified_never_inferred_from_name(self):
        self.assertFalse(classify(fix(99998,'Premier League','England'))['eligible'])
    def test_perbrain_independence(self):
        quality={'state':'HIGH','problems':[],'bilateral_fields':['corners','shots_total','shots_on']}
        m={'5':{'verified':True,'calm_certification':'SUPPORTED_BY_CHANGED_PAYLOAD','deltas':{'home':{'shots_total':1,'shots_on':0,'corners':1},'away':{'shots_total':0,'shots_on':0,'corners':1}}},
           '10':{'verified':True,'calm_certification':'SUPPORTED_BY_CHANGED_PAYLOAD','payload_change_count':2,'deltas':{'home':{'shots_total':1,'shots_on':0,'corners':2},'away':{'shots_total':0,'shots_on':0,'corners':1}}}}
        d=per_brain(fix(),classify(fix()),quality,m)
        self.assertTrue(all(d[n]['ready'] for n in ('GOLES','FT','CORNERS')))
        self.assertTrue(all(not d[n]['signal_certified'] for n in d))
        m['10']['deltas']['home']['corners']=None
        d=per_brain(fix(),classify(fix()),quality,m)
        self.assertFalse(d['CORNERS']['ready']);self.assertTrue(d['GOLES']['ready'])
    def test_unknown_competition_still_no_probes(self):
        data=per_brain(fix(90000,'Unknown League','Mars'),classify(fix(90000,'Unknown League','Mars')),
                      {'state':'HIGH'}, {})
        self.assertTrue(all(x['state']=='NOT_ELIGIBLE' for x in data.values()))
    def test_unqueried_coverage_not_zero_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=Store(Path(tmp)/'x.sqlite');st.save_fixture(fix())
            x=summary(st)[0]
        self.assertEqual(x['fixtures_not_probed'],1)
        self.assertIsNone(x['goals_coverage_observed_pct'])
        self.assertEqual(x['sample_sufficiency'],'NOT_SAMPLED')


class AIAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'x.sqlite')
    def tearDown(self):self.tmp.cleanup()
    def test_comparison_does_not_attribute_wins(self):
        before={'fixture_id':33,'brains':{'GOLES':{'state':'CANDIDATE','line':2.5,'probability':.62}},
                'master':{'official_status':'NO_BET','reason_codes':['NO_CALIBRATION']}}
        after={'fixture_id':33,**before}
        review={'snapshot_hash':'h','answer':{'status':'REASSESS','focus_brain':'GOLES',
             'explanation':'Datos ofensivos discutibles','check':'REFRESH_STATS',
             'evidence_refs':['quality.state','web.fake'],
             'contradictions':['Muestra corta'], 'uncertainties':['Sin xG']}}
        from elite_next.ai_contracts import validate_references
        review['reference_validation']=validate_references(review['answer'],{'quality':{'state':'HIGH'}})
        r=compare_review(before,after,review)
        self.assertFalse(r['claim_improved_accuracy'])
        self.assertEqual(r['openai']['unrecognized_evidence_refs'],['web.fake'])
        self.assertFalse(r['openai']['reference_validation']['valid'])
        self.assertEqual(r['openai']['reference_validation']['scope'],'EXACT_TRANSMITTED_JSON')
        self.assertEqual(r['policy'],'NO_WEB_TOOLS_EXPEDIENT_ONLY')
    def test_daily_impact_no_success_when_only_requested(self):
        i=self.store.log_call('openai','responses',33)
        r=build_daily_impact(self.store)
        self.assertEqual(r['verified_reviews'],0)
        self.assertFalse(r['web_navigation_enabled'])
        self.assertEqual(r['legacy_unmetered_requests'],1)
        self.assertFalse(r['genuine_improvement_proven'])
        self.store.finish_call(i,'ERROR')
        r=build_daily_impact(self.store)
        self.assertEqual(r['verified_reviews'],0)
    def test_fixture_report_links_outcome_and_ai(self):
        self.store.save_fixture(fix())
        self.store.collaboration_event(1001,'REVIEW_CONSIDERED_BY_MASTER',
           verdict='CONSISTENT',master_before='NO_BET',master_after='NO_BET')
        item=fixture_impact(self.store,1001)
        self.assertTrue(item['found']);self.assertEqual(len(item['collaboration']),1)
        self.assertIn('NO SE ATRIBUYEN',item['conclusion'])


class VerifyNoWebCalls(unittest.IsolatedAsyncioTestCase):
    async def test_weak_candidate_never_calls_remote_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            st=Store(Path(tmp)/'fake.sqlite')
            cfg=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True)
            result=await Reviewer(cfg,st).review(7,{
                'fixture':{'minute':60,'score':{'home':1,'away':0}},
                'quality':{'state':'HIGH'},'snapshot_fingerprint':'a',
                'brains':{'GOLES':{'state':'CANDIDATE','strength':'UNCONFIRMED','line':1.5,'probability':.7}}})
            self.assertEqual(result['reason'],'NOT_STRONG_CANDIDATE')
            self.assertEqual(st.count_calls('openai'),0)

    async def test_request_has_no_tools_and_is_selective(self):
        class FakeResponse:
            def raise_for_status(self):pass
            def json(self):
                answer={'status':'CONSISTENT','focus_brain':'GOLES',
                    'explanation':'Coincide con evidencia','evidence_refs':['quality.state'],
                    'contradictions':[],'check':'NONE','uncertainties':[]}
                return {'status':'completed','model':'gpt-4.1-mini','usage':{'input_tokens':25,'output_tokens':25},
                  'output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(answer)}]}]}
        class FakeHTTP:
            def __init__(self):self.params=[]
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def post(self,*args,**kwargs):
                self.params.append(kwargs['json']);return FakeResponse()
        with tempfile.TemporaryDirectory() as tmp:
            st=Store(Path(tmp)/'fake.sqlite')
            cfg=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True)
            f=FakeHTTP()
            with patch('elite_next.openai_review.httpx.AsyncClient',return_value=f):
                review=await Reviewer(cfg,st).review(7,{
                  'fixture':{'minute':60,'score':{'home':1,'away':0}},
                  'quality':{'state':'HIGH'},'snapshot_fingerprint':'a',
                  'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG','line':1.5,'probability':.65}}})
            self.assertEqual(review['status'],'SUCCESS')
            self.assertEqual(len(f.params),1)
            self.assertNotIn('tools',f.params[0])
            self.assertNotIn('web_search',json.dumps(f.params[0]))

if __name__=='__main__':unittest.main()
