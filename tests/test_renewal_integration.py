"""Behavioral V3 integration regressions. No credential or remote service required."""
import asyncio
import copy
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import AsyncMock,Mock,patch

import httpx
from elite_next.config import Settings
from elite_next.storage import Store
from elite_next.engine import EliteEngine
from elite_next.demo import seed
from elite_next.provider import ProviderUnavailable
from elite_next.results import freeze,settle,pending_fixture_ids
from elite_next.event_ledger import report,freeze_event,observe_progress
from elite_next.ai_contracts import resolve,validate_references
from elite_next.openai_review import Reviewer,SCHEMA
from elite_next.readiness import report as readiness_report
from elite_next.tactics import compare23


class IntegratedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'next.sqlite')
        self.engine=EliteEngine(Settings(),self.store)
        seed(self.store)

    async def asyncTearDown(self):
        await self.engine.stop()
        self.tmp.cleanup()

    def analysis(self,ident=900001):
        return self.engine.analyze_fixture(self.store.fixture(ident))

    async def test_demo_full_loop_is_bounded_and_explicit(self):
        await self.engine.tick()
        self.assertEqual(len(self.engine.analyses),3)
        ledger=report(self.store)
        self.assertGreater(len(ledger['events']),0)
        self.assertLessEqual(len(ledger['events']),6)
        self.assertEqual(self.store.count_calls('api-football'),0)
        self.assertEqual(self.store.count_calls('openai'),0)
        self.assertTrue(all(x['entry']['mode']=='DEMO' for x in ledger['events']))
        with self.store.conn() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM candidate_result').fetchone()[0],0)
        self.assertEqual(self.engine.dashboard()['official_signals'],[])

    async def test_ft_contract_loses_when_score_changes_even_if_secondary_under_wins(self):
        a=self.analysis(900002)
        self.assertEqual(a['brains']['FT']['event_contract']['event_type'],'NO_MORE_GOALS')
        self.assertTrue(freeze(self.store,a,'FT'))
        immutable=report(self.store)['events'][0]['entry']
        out=settle(self.store,{'fixture':{'id':900002,'status':{'short':'FT'}},'goals':{'home':2,'away':1}})
        self.assertEqual(out['events_v3_settled'],1)
        event=report(self.store)['events'][0]
        self.assertEqual(event['status'],'LOST')
        self.assertEqual(event['entry'],immutable)
        self.assertLess(3,a['brains']['FT']['secondary_under']['line'])
        self.assertEqual(len(report(self.store)['events']),1)

    async def test_ledger_reentry_requires_progress_and_preserves_correlation(self):
        a=self.analysis();self.assertTrue(freeze(self.store,a,'GOLES'))
        first=report(self.store)['events'][0]['entry']
        self.assertFalse(freeze(self.store,a,'GOLES'))
        newer=copy.deepcopy(a);newer['fixture']['score']={'home':2,'away':1}
        observe_progress(self.store,newer)
        self.assertEqual(report(self.store)['events'][0]['tracking_state'],'TARGET_REACHED_PENDING_FINAL')
        newer['brains']['GOLES']['event_contract'].update(line=3.5,entry_score={'home':2,'away':1})
        entry={**first,'line':3.5,'entry_score':{'home':2,'away':1},'entry_minute':63}
        self.assertTrue(freeze_event(self.store,newer,'GOLES',entry,cooldown_seconds=0))
        ledger=report(self.store)
        self.assertEqual(len(ledger['events']),2)
        self.assertEqual(ledger['unique_fixtures'],1)
        self.assertEqual(ledger['events'][-1]['entry'],first)
        self.assertEqual(pending_fixture_ids(self.store),[900001])

    async def test_six_active_global_limit(self):
        a=self.analysis();self.assertTrue(freeze(self.store,a,'GOLES'))
        entry=report(self.store)['events'][0]['entry']
        for ident in range(1,8):
            new=copy.deepcopy(a);new['fixture_id']=ident
            freeze_event(self.store,new,'GOLES',{**entry,'fixture_id':ident},cooldown_seconds=0)
        self.assertEqual(len(report(self.store)['events']),6)

    async def test_final_queue_recovers_v3_and_never_settles_from_live(self):
        a=self.analysis();self.assertTrue(freeze(self.store,a,'GOLES'))
        f=copy.deepcopy(self.store.fixture(900001));f['goals']={'home':3,'away':1}
        self.assertEqual(settle(self.store,f)['settled'],0)
        self.engine.final_verifier.bootstrap()
        self.assertEqual(self.engine.final_verifier.status()['pending_fixtures'],1)
        self.assertEqual(self.engine.final_verifier._pending_by_brain(900001),{'GOLES'})

    async def test_due_batch_settles_v3_without_legacy_rows(self):
        from elite_next.final_queue import FinalVerifier
        a=self.analysis(900002);freeze(self.store,a,'FT')
        f=copy.deepcopy(self.store.fixture(900002));f['fixture']['status']['short']='FT'
        provider=AsyncMock();provider.get.return_value=[f];provider.provenance=Mock(return_value={})
        verifier=FinalVerifier(Settings(mode='live',api_key='TEST'),self.store,provider)
        verifier.bootstrap()
        with self.store.conn() as c:
            c.execute("UPDATE final_verification SET next_attempt_at='2020-01-01T00:00:00+00:00'")
            self.assertEqual(c.execute('SELECT COUNT(*) FROM candidate_result').fetchone()[0],0)
        self.assertEqual(await verifier.process_batch(),1)
        self.assertEqual(report(self.store)['events'][0]['status'],'WON')
        self.assertEqual(verifier.status()['pending_predictions'],0)

    async def test_confirmed_final_revision_preserves_immutable_entry(self):
        a=self.analysis(900002);freeze(self.store,a,'FT')
        before=report(self.store)['events'][0]['entry']
        ft={'fixture':{'id':900002,'status':{'short':'FT'}},'goals':{'home':2,'away':0}}
        settle(self.store,ft);ft['goals']={'home':2,'away':1};settle(self.store,ft)
        r=report(self.store)
        self.assertEqual(r['revisions'],1)
        self.assertEqual(r['events'][0]['entry'],before)
        self.assertEqual(r['events'][0]['status'],'LOST')

    async def test_only_live_odds_endpoints_are_allowed(self):
        self.engine.provider.client.get=AsyncMock(side_effect=AssertionError('HTTP forbidden'))
        for endpoint in ('odds','odds/pre-match','odds/mapping'):
            with self.assertRaises(ProviderUnavailable):
                await self.engine.provider.get(endpoint,{},ttl=0)
        self.engine.provider.client.get.assert_not_awaited()
        self.assertEqual(self.store.count_calls('api-football'),0)
        self.assertEqual(self.engine.provider.provenance('odds/live',{}),{})

    async def test_live_odds_endpoints_are_allowed_with_simulated_response(self):
        from types import SimpleNamespace
        response=SimpleNamespace(raise_for_status=lambda:None,
                                  json=lambda:{'response':[],'errors':[]})
        self.engine.settings=Settings(mode='live',api_key='TEST_ONLY')
        self.engine.provider.settings=self.engine.settings
        self.engine.provider.client.get=AsyncMock(return_value=response)
        self.assertEqual(await self.engine.provider.get('odds/live',{},ttl=0),[])
        self.assertEqual(await self.engine.provider.get('odds/live/bets',{},ttl=0),[])
        self.assertEqual(self.engine.provider.client.get.await_count,2)
        self.assertEqual(self.store.count_calls('api-football'),2)

    async def test_ai_dossier_roundtrip_current_and_references_exact(self):
        a=self.analysis();blob,digest=self.engine.reviewer.dossier(a['fixture_id'],a)
        self.assertIsInstance(blob,str);self.assertLessEqual(len(blob.encode()),20000)
        document=json.loads(blob)
        self.assertEqual(document['event_definitions']['horizon'].split('.')[0],'REGULATION_90_PLUS')
        self.assertTrue(document['policy']['prices_reference_enabled'])
        self.assertFalse(document['policy']['prices_execution_enabled'])
        self.assertFalse(document['policy']['official_signals_enabled'])
        report_={'snapshot_hash':digest,'answer':{'status':'CONSISTENT','check':'NONE'}}
        self.store.save_review(a['fixture_id'],digest,'fixture-test','SUCCESS',report_)
        current=self.analysis()
        self.assertTrue(current['openai']['valid_for_current_snapshot'])
        changed=copy.deepcopy(current);changed['brains']['GOLES']['probability']=.999
        self.assertNotEqual(self.engine.reviewer.dossier(changed['fixture_id'],changed)[1],digest)

    async def test_cached_statistics_never_create_new_observation(self):
        f=self.store.fixture(900001);before=len(self.store.snapshots(900001))
        with patch.object(self.engine.provider,'provenance',return_value={'cache_hit':True,'source_fresh':False}):
            self.assertFalse(self.engine._record_statistics(f,{'home':{},'away':{}}))
        self.assertEqual(len(self.store.snapshots(900001)),before)

    async def test_http_observation_records_phase_session_and_identity(self):
        f=self.store.fixture(900001);stamp=datetime.now(timezone.utc).isoformat()
        stats=self.store.snapshots(900001)[-1]['stats']
        meta={'cache_hit':False,'source_fresh':True,'received_at':stamp,'observation_id':'TEST_HTTP_1','origin':'API_FOOTBALL_HTTP'}
        with patch.object(self.engine.provider,'provenance',return_value=meta):
            self.assertTrue(self.engine._record_statistics(f,stats))
        row=self.store.snapshots(900001)[-1]
        self.assertEqual(row['period'],'2H')
        self.assertEqual(row['session_id'],self.engine.session_id)
        self.assertEqual(row['provenance']['fixture_identity']['fixture_id'],900001)
        self.assertFalse(row['provenance']['upstream_timestamp_verified'])

    async def test_disabled_legacy_check_retires_without_network(self):
        req={'check':'VERIFY_ODDS','digest':'legacy','origin_score':{'home':1,'away':1}}
        with self.store.conn() as c:
            c.execute("INSERT INTO ai_recheck(fixture_id,dossier_hash,check_type,created_at,status,request_json) VALUES(?,?,?,?,?,?)",(900001,'legacy','VERIFY_ODDS',datetime.now(timezone.utc).isoformat(),'PENDING',json.dumps(req)))
        self.engine._pending_rechecks[900001]=req
        self.engine.provider.get=AsyncMock(side_effect=AssertionError('HTTP forbidden'))
        await self.engine.process_rechecks()
        self.engine.provider.get.assert_not_awaited()
        self.assertEqual(self.store.ai_recheck_history(900001)[0]['status'],'RETIRED_POLICY')

    async def test_readiness_never_equates_code_or_demo_to_calibration(self):
        await self.engine.tick()
        r=readiness_report(self.store,self.engine.analyses)
        self.assertFalse(r['official_signals_enabled'])
        self.assertFalse(r['model']['promoted'])
        self.assertEqual(r['model']['status'],'NOT_TRAINED')
        self.assertEqual(r['budget_clock']['result_cohorts_timezone'],'America/La_Paz')

    async def test_var_reversal_reclaims_attention_without_settling(self):
        a=self.analysis();freeze(self.store,a,'GOLES')
        entry=report(self.store)['events'][0]['entry']
        changed=copy.deepcopy(a);changed['fixture']['score']={'home':2,'away':1}
        observe_progress(self.store,changed)
        observe_progress(self.store,a)
        ev=report(self.store)['events'][0]
        self.assertEqual(ev['status'],'PENDING')
        self.assertEqual(ev['tracking_state'],'CORRECTION_REVIEW')
        other=copy.deepcopy(a);other['fixture_id']=31
        self.assertFalse(freeze_event(self.store,other,'GOLES',{**entry,'fixture_id':31},max_active=1))

    async def test_temporal_delta_changes_review_identity(self):
        a=self.analysis();_,first=self.engine.reviewer.dossier(a['fixture_id'],a)
        b=copy.deepcopy(a);b['momentum']['5']['deltas']['home']['shots_total']+=8
        blob,second=self.engine.reviewer.dossier(b['fixture_id'],b)
        self.assertNotEqual(first,second)
        doc=json.loads(blob)
        if 'adjacent_5' in doc['momentum']:
            self.assertIn('rates_per_minute',doc['momentum']['adjacent_5'])

    async def test_observed_spend_exceeding_reservation_blocks_next_call(self):
        call,_=self.store.claim_ai_attempt(1,'a','test',.001,20,.005,min_interval_seconds=0)
        self.assertIsNotNone(call)
        self.store.finish_ai_attempt(call,'SUCCESS',estimated_usd=.01)
        next_call,why=self.store.claim_ai_attempt(2,'b','test',.001,20,.005,min_interval_seconds=0)
        self.assertIsNone(next_call);self.assertEqual(why,'LOCAL_USD_BUDGET')

    async def test_ledger_filters_use_entry_date_bolivia_and_full_matching_population(self):
        a=self.analysis();freeze(self.store,a,'GOLES')
        b=self.analysis(900002);freeze(self.store,b,'FT')
        with self.store.conn() as c:
            c.execute("UPDATE decision_event_v3 SET entry_at='2026-11-21T03:59:00+00:00' WHERE brain='GOLES'")
            c.execute("UPDATE decision_event_v3 SET entry_at='2026-11-21T04:01:00+00:00' WHERE brain='FT'")
        at='2026-11-21T12:00:00+00:00'
        yesterday=report(self.store,period='yesterday',now_at=at)
        today=report(self.store,period='today',now_at=at)
        self.assertEqual(yesterday['events'][0]['brain'],'GOLES')
        self.assertEqual(today['events'][0]['brain'],'FT')
        self.assertEqual(today['matching_events'],1)
        all_=report(self.store,limit=1)
        self.assertTrue(all_['truncated']);self.assertEqual(all_['matching_events'],2)


class AIReferenceTests(unittest.IsolatedAsyncioTestCase):
    def test_nested_paths_json_pointer_indexes_and_missing_fields(self):
        d={'evidence_context':{'events':{'timeline':[{'kind':'GOAL'}]}},'scout':{'by_brain':{'FT':{'p':None}}}}
        for path in ('evidence_context.events.timeline[0].kind','/evidence_context/events/timeline/0/kind'):
            self.assertEqual(resolve(d,path),(True,'GOAL'))
        self.assertEqual(resolve(d,'scout.by_brain.FT.p'),(True,None))
        self.assertFalse(resolve(d,'evidence_context.temporal_evidence_usable')[0])
        self.assertFalse(resolve(d,'evidence_context.events.timeline[1].kind')[0])
        self.assertFalse(validate_references({'status':'CONSISTENT','evidence_refs':['scout.by_brain.FT.p']},d)['valid'])
        self.assertTrue(validate_references({'status':'INSUFFICIENT_EVIDENCE','evidence_refs':['scout.by_brain.FT.p']},d)['valid'])

    async def test_response_with_nonexistent_path_is_metered_and_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            store=Store(Path(t)/'ai.sqlite')
            reviewer=Reviewer(Settings(mode='live',api_key='TEST',openai_key='TEST',openai_enabled=True),store)
            answer={'status':'CONSISTENT','focus_brain':'FT','explanation':'Synthetic test response.',
                    'evidence_refs':['brains.FT.nonexistent'], 'contradictions':[], 'check':'NONE','uncertainties':[]}
            body={'status':'completed','model':'gpt-6-luna','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(answer)}]}],
                  'usage':{'input_tokens':100,'output_tokens':30}}
            class FakeClient:
                async def __aenter__(self):return self
                async def __aexit__(self,*args):pass
                async def post(self,url,**kwargs):
                    self.request=kwargs['json']
                    return httpx.Response(200,json=body,request=httpx.Request('POST',url))
            data={'fixture':{'minute':78,'period':'2H','score':{'home':0,'away':0}},
                  'quality':{'state':'HIGH'},'brains':{'FT':{'state':'CANDIDATE','strength':'STRONG','line':.5,'probability':.5}}}
            with patch('elite_next.openai_review.httpx.AsyncClient',return_value=FakeClient()):
                result=await reviewer.review(1,data)
            self.assertEqual(result['status'],'REJECTED_EVIDENCE')
            self.assertEqual(result['reference_validation']['invalid_paths'],['brains.FT.nonexistent'])
            with store.conn() as c:
                saved=c.execute('SELECT payload_json,content_hash FROM ai_dossier_v3').fetchone()
                attempt=c.execute('SELECT outcome,input_tokens FROM ai_attempt').fetchone()
            self.assertEqual(hashlib.sha256(saved['payload_json'].encode()).hexdigest(),saved['content_hash'])
            self.assertEqual(attempt['outcome'],'REJECTED_EVIDENCE')
            self.assertEqual(attempt['input_tokens'],100)
            self.assertNotIn('VERIFY_ODDS',SCHEMA['properties']['check']['enum'])

    def test_tactical_availability_is_not_invented(self):
        a=compare23({'home':{'shots_total':0,'shots_on':0,'xg':0},'away':{'shots_total':0,'shots_on':0,'xg':0}})
        self.assertEqual(len(a['rows']),23)
        self.assertEqual(a['rows'][9]['quality'],'ND')
        self.assertEqual(a['rows'][20]['quality'],'R')
        self.assertLess(a['covered'],23)
        self.assertTrue(all(row['score_home'] is None for row in a['rows']))


class V3APITests(unittest.TestCase):
    def test_v3_readonly_routes_in_demo_without_external_calls(self):
        from fastapi.testclient import TestClient
        from elite_next.app import app
        with TestClient(app) as client:
            for path in ('/api/readiness','/api/event-ledger','/api/news/900001','/api/coverage'):
                response=client.get(path)
                self.assertEqual(response.status_code,200,path)
                self.assertNotIn('JE_OPENAI_KEY',response.text)
            state=client.get('/api/readiness').json()
            self.assertFalse(state['official_signals_enabled'])
            self.assertTrue(state['policy']['prices_enabled'])
            self.assertTrue(state['policy']['prices_display_only'])
            self.assertEqual(client.get('/api/news/900001').json()['status'],'NO_NEWS_CONFIGURED')
            self.assertEqual(client.get('/api/news/999999').status_code,404)


if __name__=='__main__':unittest.main()
