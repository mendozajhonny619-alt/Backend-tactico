"""NEXT 1.5.4 stage 2: deterministic tests without real API or billable calls."""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import AsyncMock

from elite_next.config import Settings
from elite_next.context_intelligence import (team_history,bilateral_profile,normalize_events,
                                              build_context,lineup_excerpt)
from elite_next.datatruth import now
from elite_next.engine import EliteEngine
from elite_next.openai_review import Reviewer
from elite_next.provider import background_research
from elite_next.storage import Store


def stamp(minutes=0):
    return (datetime.now(timezone.utc)+timedelta(minutes=minutes)).isoformat()


def fixture(i=41000,minute=70):
    return {'fixture':{'id':i,'date':stamp(-70),'status':{'short':'2H','elapsed':minute}},
            'league':{'id':39,'name':'Premier League','country':'England'},
            'teams':{'home':{'id':11,'name':'Equipo A'},'away':{'id':22,'name':'Equipo B'}},
            'goals':{'home':1,'away':0},'_next_seen_at':now(),
            '_next_odds_at':now(),'_next_research_at':now()}


def historic(i,minute_diff, home_id,away_id,home_goals,away_goals,status='FT'):
    return {'fixture':{'id':i,'date':stamp(minute_diff),'status':{'short':status}},
            'teams':{'home':{'id':home_id},'away':{'id':away_id}},
            'goals':{'home':home_goals,'away':away_goals}}


def raw_events():
    return [
        {'time':{'elapsed':51,'extra':None},'team':{'id':22},'type':'Card','detail':'Second Yellow card'},
        {'time':{'elapsed':55,'extra':0},'team':{'id':11},'type':'Goal','detail':'Normal Goal'},
        {'time':{'elapsed':59},'team':{'id':11},'type':'subst','detail':'Substitution 1'},
        {'time':{'elapsed':62},'team':{'id':22},'type':'Var','detail':'Goal cancelled'},
    ]


class ContextPureTests(unittest.TestCase):
    def test_prematch_excludes_current_future_unfinished_and_wrong_team(self):
        f=fixture()
        raw=[historic(1,-10000,11,55,2,1),historic(2,-5000,77,11,3,0),
             historic(3,-90,11,99,4,0,status='NS'),historic(4,20,11,12,2,0),
             historic(41000,-100,11,22,1,0),historic(5,-10000,90,91,2,0),
             historic(1,-10000,11,55,2,1)]
        records=team_history(raw,11,f['fixture']['date'],41000)
        self.assertEqual({r['id'] for r in records},{1,2})
        self.assertEqual(records[0]['outcome'],'L')  # played away, lost 0-3
        profile=bilateral_profile(records,'home')
        self.assertEqual(profile['last_5']['sample'],2)
        self.assertEqual(profile['last_5']['wins'],1)
        self.assertEqual(profile['last_5']['losses'],1)
        self.assertEqual(profile['venue_split']['sample'],1)
        self.assertEqual(profile['venue_split']['wins'],1)
        self.assertEqual(profile['venue_split']['goals_for_per_game'],2)

    def test_unavailable_history_does_not_invent_zero_rates(self):
        self.assertEqual(team_history([historic(1,-200,11,33,1,0)],11,'INVALID'),[])
        p=bilateral_profile([],'away')
        self.assertEqual(p['last_5']['sample'],0)
        self.assertIsNone(p['last_5']['goals_for_per_game'])
        self.assertIsNone(p['venue_split']['goals_against_per_game'])

    def test_normalizer_reports_events_and_deduplicates(self):
        payload=raw_events()
        normalized=normalize_events(payload+payload[:1],11,22,65,captured_at=now())
        self.assertEqual(normalized['event_count'],4)
        self.assertIn('RED_CARD',{x['kind'] for x in normalized['events']})
        self.assertIn('VAR_GOAL_CANCELLED',{x['kind'] for x in normalized['events']})
        self.assertTrue(normalized['origin_timestamp_verified'] is False)
        later=normalize_events(payload,11,22,65,captured_at=stamp(1))
        self.assertEqual(later['digest'],normalized['digest'])

    def test_future_event_and_unknown_types_do_not_leak(self):
        data=raw_events()+[
          {'time':{'elapsed':83},'team':{'id':11},'type':'Goal','detail':'Normal Goal'},
          {'time':{'elapsed':30},'team':{'id':11},'type':'Artificial','detail':'untrusted'}]
        ev=normalize_events(data,11,22,65)
        self.assertEqual(ev['event_count'],4)
        self.assertEqual(ev['filtered_invalid_or_future'],1)
        self.assertNotIn(83,[x['minute'] for x in ev['events']])
        self.assertEqual(normalize_events(None,11,22,65)['status'],'UNAVAILABLE')
        self.assertEqual(normalize_events([],11,22,65)['status'],'NO_EVENTS_REPORTED')

    def test_current_events_are_context_hypotheses_not_odds(self):
        f=fixture(minute=65)
        ev=normalize_events(raw_events(),11,22,65,captured_at=now())
        context=build_context(f,{},ev,{'temporal_evidence_usable':True})
        self.assertEqual(context['events']['status'],'EVENTS_REPORTED')
        self.assertTrue(context['events']['temporally_current'])
        self.assertEqual(len(context['hypotheses']),3)
        self.assertFalse(context['per_brain']['FT']['numerical_model_changed'])
        self.assertEqual(context['status'],'OBSERVED_CONTEXT_ONLY_NOT_MODEL_INPUT')

    def test_stale_timeline_must_not_be_used_for_current_hypotheses(self):
        f=fixture(minute=76)
        ev=normalize_events(raw_events(),11,22,65,captured_at=stamp(-10))
        ctx=build_context(f,{},ev,{'temporal_evidence_usable':True})
        self.assertEqual(ctx['events']['status'],'STALE_NOT_CURRENT_EVIDENCE')
        self.assertEqual(ctx['events']['timeline'],[])
        self.assertEqual(ctx['hypotheses'],[])
        self.assertIn('EVENTS_NOT_CURRENT_DO_NOT_INFER_NO_RED_CARD',ctx['warnings'])

    def test_lineups_are_structure_only_no_injuries_inferred(self):
        lines=[{'team':{'id':11},'formation':'4-3-3','startXI':[1,2,3],
                'substitutes':[1,2],'coach':{'name':'X'}},
               {'team':{'id':22},'formation':'5-4-1'}]
        excerpt=lineup_excerpt(lines,11,22)
        self.assertEqual(excerpt['home']['formation'],'4-3-3')
        self.assertEqual(excerpt['home']['starting_players_reported'],3)
        self.assertNotIn('coach',excerpt['home'])
        self.assertNotIn('injuries',excerpt['away'])

    def test_reviewer_keeps_compact_context_and_stable_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'s.db')
            rev=Reviewer(Settings(),store)
            f=fixture(minute=65)
            ev=normalize_events(raw_events(),11,22,65,captured_at=now())
            history=team_history([historic(8,-9000,11,13,2,0)],11,f['fixture']['date'])
            research={'fixture_start':f['fixture']['date'],'teams':{
                'home':{'actual_sample':1,'last_5':history,
                        'profile':bilateral_profile(history,'home')},
                'away':{'actual_sample':0,'last_5':[],
                        'profile':bilateral_profile([],'away')}},'sources':['fixtures_last_home']}
            context=build_context(f,research,ev,{'temporal_evidence_usable':True})
            dossier={'fixture':{'minute':65,'score':f['goals']},
                     'quality':{'state':'HIGH'},'brains':{
                       'FT':{'state':'CANDIDATE','strength':'STRONG','line':1.5,
                             'probability':.75,'observed_evidence':{}}},
                     'research':research,'evidence_context':context,'odds':[],
                     'tactics':{'covered':0,'rows':[]},'snapshot_fingerprint':'abc'}
            blob,digest=rev.dossier(41000,dossier)
            self.assertLessEqual(len(blob.encode()),12000)
            obj=json.loads(blob)
            self.assertIn('evidence_context',obj)
            self.assertIn('last_5',obj['research']['teams']['home'])
            self.assertEqual(obj['evidence_context']['events']['status'],'EVENTS_REPORTED')
            self.assertEqual(digest,rev.dossier(41000,dossier)[1])
            ev2=normalize_events(raw_events()[:1],11,22,65)
            dossier['evidence_context']=build_context(f,research,ev2,{'temporal_evidence_usable':True})
            self.assertNotEqual(digest,rev.dossier(41000,dossier)[1])


class ContextAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/'sandbox.sqlite')
        self.settings=Settings(mode='live',api_key='TEST_KEY_NO_NETWORK',openai_enabled=False,
                               context_events_daily_cap=2,context_events_per_fixture_cap=1)
        self.engine=EliteEngine(self.settings,self.store)
        self.f=fixture()
        self.store.save_fixture(self.f)

    async def asyncTearDown(self):
        await self.engine.provider.close()
        self.temp.cleanup()

    async def test_event_budget_and_ttl(self):
        self.assertTrue(self.engine._events_due(self.f))
        self.f['_next_events_at']=now()
        self.assertFalse(self.engine._events_due(self.f))
        self.f.pop('_next_events_at')
        c=self.store.log_call('api-football','fixtures/events',41000,'REQUESTED')
        self.assertFalse(self.engine._events_due(self.f))
        self.store.finish_call(c,'ERROR')
        self.f['fixture'].pop('date')
        self.assertFalse(self.engine._events_due(self.f))

    async def test_event_fetch_runs_only_after_strong_candidate(self):
        # Mock an already checked odds snapshot, no research due.
        self.engine.analyze_fixture=lambda f:{
            'fixture_id':41000,'fixture':{'minute':70,'score':f['goals']},
            'coverage':{'eligible':True},'quality':{'state':'HIGH'},
            'brains':{'GOLES':{'state':'CANDIDATE','strength':'STRONG'}},
            'master':{'official_status':'NO_BET'},'presentation':{},
            'evidence_context':build_context(f,f.get('_next_research'),
                                  f.get('_next_events'),{'temporal_evidence_usable':True})}
        self.engine._ready_for_candidate_freeze=lambda f,a:False
        called=[]
        async def fake(endpoint,params=None,**kwargs):
            called.append((endpoint,params))
            if endpoint!='fixtures/events':raise AssertionError('unexpected endpoint '+endpoint)
            return raw_events()
        self.engine.provider.get=fake
        await self.engine._run_enrichment(41000,self.f)
        latest=self.store.fixture(41000)
        self.assertEqual([x[0] for x in called],['fixtures/events'])
        self.assertEqual(latest['_next_events']['event_count'],4)
        self.assertEqual(latest['_next_events']['status'],'EVENTS_REPORTED')
        await self.engine._run_enrichment(41000,latest)
        self.assertEqual(len(called),1) # context TTL prevents repeated spend

    async def test_candidate_derived_models_unchanged_by_context(self):
        stats={'home':{'shots_total':11,'shots_on':4,'shots_inside':5,'corners':4,'red':0},
               'away':{'shots_total':7,'shots_on':2,'shots_inside':3,'corners':3,'red':0}}
        self.store.add_snapshot(41000,65,self.f['goals'],stats)
        original=self.engine.analyze_fixture(self.f)
        changed=dict(self.f)
        changed['_next_events']=normalize_events(raw_events(),11,22,70)
        changed['_next_research']={'teams':{'home':{'profile':bilateral_profile([], 'home')}}}
        updated=self.engine.analyze_fixture(changed)
        # R5.2 adds explicitly non-authoritative FT contextual observations.
        # Remove only this extra metadata and keep the entire old forecast contract comparison.
        from copy import deepcopy
        left,right=deepcopy(original['brains']),deepcopy(updated['brains'])
        first=left['FT'].get('observed_evidence',{}).pop('context_shadow',None)
        second=right['FT'].get('observed_evidence',{}).pop('context_shadow',None)
        self.assertIsNotNone(first);self.assertIsNotNone(second)
        self.assertEqual(first['authority'],'NONE');self.assertEqual(second['authority'],'NONE')
        self.assertEqual(left,right)
        self.assertEqual(original['master']['official_status'],updated['master']['official_status'])
        self.assertNotEqual(original['evidence_context']['context_digest'],updated['evidence_context']['context_digest'])

    async def test_research_keeps_only_historical_matches_and_predictor_is_separate(self):
        expected=[historic(88,-2000,11,99,2,1),historic(89,-2000,77,22,0,2),
                  historic(90,80,11,33,3,1)]
        requested=[]
        async def fake(endpoint,params=None,**kwargs):
            requested.append(endpoint)
            if endpoint=='fixtures':return expected
            if endpoint=='predictions':return [{'predictions':{'percent':{'home':'45%'}},
                                               'comparison':{'form':{'home':'1.2'}}}]
            if endpoint=='fixtures/lineups':return [{'team':{'id':11},'formation':'4-3-3'}]
            raise AssertionError(endpoint)
        self.engine.provider.get=fake
        data=await background_research(self.engine.provider,self.f)
        self.assertEqual(data['teams']['home']['actual_sample'],1)
        self.assertEqual(data['teams']['away']['actual_sample'],1)
        self.assertEqual(data['teams']['home']['profile']['last_5']['wins'],1)
        self.assertEqual(data['teams']['away']['profile']['last_5']['wins'],1)
        self.assertFalse(data['external_predictor']['captured_pre_kickoff_verified'])
        self.assertTrue(data['external_predictor']['independent_prematch_only'])
        self.assertEqual(data['lineups']['home']['formation'],'4-3-3')
        self.assertEqual(requested,['fixtures','fixtures','predictions','fixtures/lineups'])


if __name__=='__main__':unittest.main()
