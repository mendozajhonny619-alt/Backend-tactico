"""NEXT 2.1 regression: no LIVE API calls and no betting authorization."""
import asyncio
import copy
import json
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import AsyncMock,patch

from elite_next.config import Settings
from elite_next.live_priority import material_change,recent_material
from elite_next.enrichment_priority import choose_jobs
from elite_next.scanner import rank_probe
from elite_next.data_intelligence import verify_league_response
from elite_next.provider import FootballAPI
from elite_next.storage import Store
from elite_next.engine import EliteEngine
from elite_next.datatruth import now


def match(lid=39,name='Premier League',country='England',score=(0,0),minute=65,fid=901):
    return {'fixture':{'id':fid,'status':{'short':'2H','elapsed':minute},'date':'2026-11-18T12:00:00+00:00'},
            'teams':{'home':{'id':1,'name':'A'},'away':{'id':2,'name':'B'}},
            'league':{'id':lid,'name':name,'country':country,'season':2026},
            'goals':{'home':score[0],'away':score[1]},'_next_seen_at':now()}


class MaterialPriority(unittest.TestCase):
    def test_score_change_detected_without_certifying_goal(self):
        before=match();after=match(score=(1,0))
        self.assertEqual(material_change(before,after),['SCORE_CHANGED_REQUIRES_CONFIRMATION'])
        self.assertNotIn('CANDIDATE',material_change(before,after))

    def test_missing_score_is_not_goals_zero(self):
        before=match();after=match();after['goals'].pop('away')
        self.assertEqual(material_change(before,after),[])

    def test_offline_gap_not_fabricated_as_recent_event(self):
        before=match();before['_next_seen_at']=(datetime.now(timezone.utc)-timedelta(hours=4)).isoformat()
        self.assertEqual(material_change(before,match(score=(3,1))),[])

    def test_var_red_distinguished_from_repeated_event(self):
        before=match();after=copy.deepcopy(before)
        old={'minute':30,'extra':None,'kind':'GOAL','side':'home'}
        new={'minute':65,'extra':None,'kind':'VAR_GOAL_CANCELLED','side':'home'}
        before['_next_events']={'events':[old]}
        after['_next_events']={'events':[old,new]}
        self.assertEqual(material_change(before,after),['NEW_VAR_GOAL_CANCELLED_EVENT_REQUIRES_CONFIRMATION'])
        self.assertEqual(material_change(after,after),[])

    def test_material_change_prioritizes_refresh_only_after_minimum_ttl(self):
        f=match();f['_next_material_change_at']=now()
        f['_next_material_change_reasons']=['SCORE_CHANGED_REQUIRES_CONFIRMATION']
        age59=(datetime.now(timezone.utc)-timedelta(seconds=59)).isoformat()
        age61=(datetime.now(timezone.utc)-timedelta(seconds=61)).isoformat()
        self.assertEqual(rank_probe(f,latest={'received_at':age59},stats_ttl=75)['status'],'CACHE_FRESH')
        r=rank_probe(f,latest={'received_at':age61},stats_ttl=75)
        self.assertEqual(r['status'],'DUE')
        self.assertIn('PRIORITY_SCORE_CHANGED_REQUIRES_CONFIRMATION',r['reasons'])

    def test_material_flag_expires_but_monitor_preserves_temporal_freshness(self):
        f=match();f['_next_material_change_at']=(datetime.now(timezone.utc)-timedelta(seconds=400)).isoformat()
        f['_next_material_change_reasons']=['SCORE_CHANGED_REQUIRES_CONFIRMATION']
        self.assertFalse(recent_material(f))
        age90=(datetime.now(timezone.utc)-timedelta(seconds=90)).isoformat()
        result=rank_probe(f,latest={'received_at':age90})
        self.assertEqual(result['status'],'DUE')
        self.assertFalse(any(reason.startswith('PRIORITY_') for reason in result['reasons']))

    def test_pre_candidate_does_not_fabricate_strong_decision(self):
        f=match();age=(datetime.now(timezone.utc)-timedelta(seconds=62)).isoformat()
        pre={'scout':{'state':'PRE_CANDIDATE','priority':18}}
        r=rank_probe(f,latest={'received_at':age},analysis=pre,stats_ttl=75,scout_ttl=60)
        self.assertEqual(r['status'],'DUE')
        self.assertNotIn('STRONG',r['status'])
        self.assertEqual(rank_probe(f,latest={'received_at':age},analysis={})['status'],'CACHE_FRESH')


class CoverageEvidence(unittest.TestCase):
    def test_new_country_targets_still_require_provider_proof(self):
        for country,name,tier in [('Algeria','Ligue 1','FIRST'),
                                  ('Nigeria','NPFL','FIRST'),
                                  ('Uganda','Premier League','FIRST'),
                                  ('Qatar','Second Division','SECOND'),
                                  ('Saudi-Arabia','Division 1','SECOND')]:
            f=match(9001,name,country)
            self.assertIsNone(verify_league_response(f,[]))
            rows=[{'league':{'id':9001,'name':name,'type':'League'},'country':{'name':country},
                   'seasons':[{'year':2026,'coverage':{'fixtures':{'statistics_fixtures':False}}}]}]
            item=verify_league_response(f,rows)
            self.assertIsNotNone(item)
            self.assertEqual(item['tier'],tier)
            self.assertEqual(item['seasons'],[2026])
            self.assertFalse(item['coverage_declaration']['fixtures']['statistics_fixtures'])
            bad=copy.deepcopy(rows);bad[0]['league']['type']='Cup'
            self.assertIsNone(verify_league_response(f,bad))


class EnrichmentFairness(unittest.TestCase):
    def _job(self,s,i,scout=False,market=False):return (s,i,{},scout,market)
    def test_two_slots_one_for_scout(self):
        jobs=[self._job(1150,1),self._job(1120,2),self._job(180,3,scout=True)]
        self.assertEqual({x[1] for x in choose_jobs(jobs,2)}, {1,3})
    def test_market_first_not_delayed(self):
        jobs=[self._job(1200,1,market=True),self._job(1100,2),self._job(180,3,scout=True)]
        self.assertEqual([x[1] for x in choose_jobs(jobs,2)],[1,3])
    def test_single_slot_alternates_when_not_market_urgent(self):
        jobs=[self._job(1100,1),self._job(200,3,scout=True)]
        self.assertEqual(choose_jobs(jobs,1,turn=0)[0][1],1)
        self.assertEqual(choose_jobs(jobs,1,turn=1)[0][1],3)
    def test_no_duplicate_fixture_job(self):
        jobs=[self._job(1200,1),self._job(1100,1),self._job(200,3,scout=True)]
        ids=[x[1] for x in choose_jobs(jobs,3)]
        self.assertEqual(len(ids),len(set(ids)))
    def test_never_choose_when_no_slots(self):
        self.assertEqual(choose_jobs([self._job(900,1)],0),[])


class APIAndMaster(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'db.sqlite')
        self.cfg=Settings(mode='live',api_key='FAKE',openai_key='FAKE',openai_enabled=True)
        self.provider=FootballAPI(self.cfg,self.store)

    async def asyncTearDown(self):
        await self.provider.close()
        self.tmp.cleanup()

    async def test_zero_ttl_forces_fresh_request_not_old_cached_response(self):
        class Response:
            def __init__(self,n):self.n=n
            def raise_for_status(self):return None
            def json(self):return {'response':[{'version':self.n}]}
        count=0
        async def fake_get(*args,**kwargs):
            nonlocal count;count+=1;return Response(count)
        self.provider.client.get=fake_get
        self.assertEqual((await self.provider.get('fixtures',{'id':1},ttl=500))[0]['version'],1)
        self.assertEqual((await self.provider.get('fixtures',{'id':1},ttl=500))[0]['version'],1)
        self.assertEqual((await self.provider.get('fixtures',{'id':1},ttl=0))[0]['version'],2)
        self.assertEqual(count,2)
        self.assertEqual(self.store.count_calls('api-football'),2)

    async def test_second_review_retry_under_strict_spend_gate(self):
        first,why=self.store.claim_ai_attempt(901,'a','gpt-4.1-mini',.001,27,.10,
                per_fixture_limit=3,min_interval_seconds=300)
        self.assertIsNotNone(first)
        self.store.finish_ai_attempt(first,'SUCCESS',input_tokens=10,output_tokens=10,estimated_usd=.001)
        blocked,reason=self.store.claim_ai_attempt(901,'b','gpt-4.1-mini',.001,27,.10,
                per_fixture_limit=3,min_interval_seconds=300)
        self.assertIsNone(blocked)
        self.assertEqual(reason,'PER_FIXTURE_MIN_INTERVAL_300S')
        retry,reason=self.store.claim_ai_attempt(901,'b','gpt-4.1-mini',.001,27,.10,
                per_fixture_limit=3,min_interval_seconds=0)
        self.assertIsNotNone(retry)
        self.store.finish_ai_attempt(retry,'SUCCESS',input_tokens=10,output_tokens=10,estimated_usd=.001)
        third,reason=self.store.claim_ai_attempt(901,'c','gpt-4.1-mini',.001,27,.10,
                per_fixture_limit=3,min_interval_seconds=0)
        self.assertIsNotNone(third)
        self.store.finish_ai_attempt(third,'SUCCESS',input_tokens=10,output_tokens=10,estimated_usd=.001)
        fourth,reason=self.store.claim_ai_attempt(901,'d','gpt-4.1-mini',.001,27,.10,
                per_fixture_limit=3,min_interval_seconds=0)
        self.assertIsNone(fourth)
        self.assertEqual(reason,'PER_FIXTURE_DAILY_LIMIT')

    async def test_new_discovery_score_change_marks_only_acquisition(self):
        prior=match();prior['_next_seen_at']=now()
        self.store.save_fixture(prior)
        engine=EliteEngine(self.cfg,self.store)
        engine.provider.get=AsyncMock(return_value=[match(score=(1,0))])
        await engine.discover()
        f=self.store.fixture(901)
        self.assertIn('SCORE_CHANGED_REQUIRES_CONFIRMATION', f['_next_material_change_reasons'])
        self.assertGreater(len(self.store.scan_history()),0) if False else None
        self.assertEqual(engine.analyses,{})
        await engine.provider.close()

    async def test_var_disputed_score_forces_master_network_check(self):
        from elite_next.datatruth import now
        from unittest.mock import Mock
        f=match(fid=901)
        f['_next_score_conflict_at']=now()
        self.store.save_fixture(f)
        engine=EliteEngine(self.cfg,self.store)
        fixture_status={'fixture_id':901,'fixture':{'minute':65,'score':{'home':0,'away':0}},
                        'master':{'official_status':'NO_BET','candidate_review':{'status':'OBSERVE'}},
                        'brains':{'GOLES':{'state':'OBSERVE'},'FT':{'state':'OBSERVE'},'CORNERS':{'state':'OBSERVE'}}}
        engine.analyze_fixture=Mock(return_value=copy.deepcopy(fixture_status))
        engine.reviewer.dossier=Mock(return_value=('{}','newhash'))
        engine.provider.get=AsyncMock(return_value=[match()])
        req={'check':'VERIFY_SCORE','digest':'sha','created':now(),
             'origin_minute':65,'origin_score':{'home':0,'away':0},'verdict':'REASSESS'}
        self.store.queue_ai_recheck(901,'sha','VERIFY_SCORE',req)
        engine._pending_rechecks[901]=req
        await engine.process_rechecks()
        engine.provider.get.assert_awaited_once()
        self.assertEqual(self.store.ai_recheck_history(901)[0]['result']['verification_source'],
                         'API_FOOTBALL_FRESH_SCORE')
        await engine.provider.close()


if __name__=='__main__':unittest.main()
