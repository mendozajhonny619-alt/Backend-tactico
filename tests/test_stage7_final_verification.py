"""NEXT 1.5.1: offline regressions of real pending-fixture failure modes."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from elite_next.final_queue import FinalVerifier
from elite_next.provider import ProviderUnavailable
from elite_next.results import freeze,report,detail
from elite_next.storage import Store
from elite_next.config import Settings


def fixture(ident, status='2H', elapsed=37, score=None):
    return {'fixture':{'id':ident,'status':{'short':status,'elapsed':elapsed}},
            'league':{'id':39,'name':'Premier League','country':'England'},
            'teams':{'home':{'id':ident+100,'name':'Casa'},
                     'away':{'id':ident+200,'name':'Fuera'}},
            'goals':score or {'home':0,'away':0},
            '_next_seen_at':(datetime.now(timezone.utc)-timedelta(hours=21)).isoformat()}


def analysis(ident,brain,line=1.5,score=None,minute=37):
    return {'fixture_id':ident,'fixture':{'home':'Casa','away':'Fuera',
            'league':'Premier League','minute':minute,
            'score':score or {'home':0,'away':0},'demo':False},
            'brains':{brain:{'state':'CANDIDATE','strength':'STRONG',
              'line':line,'probability':.65,'observed_evidence':{'test':'real_data_required'}}},
            'presentation':{brain:{'corners_total':4}},
            'quality':{'state':'HIGH'},'master':{'official_status':'NO_BET'}}


def final_stats(home,away,ident):
    return [{'team':{'id':ident+100},'statistics':[{'type':'Corner Kicks','value':home}]},
            {'team':{'id':ident+200},'statistics':[{'type':'Corner Kicks','value':away}]}]


class DummyProvider:
    def __init__(self):
        self.matches={}
        self.statistics={}
        self.calls=[]
    async def get(self,endpoint,params=None,**kwargs):
        ident=params.get('id') if endpoint=='fixtures' else params.get('fixture')
        self.calls.append((endpoint,ident,kwargs))
        what=self.matches.get(ident) if endpoint=='fixtures' else self.statistics.get(ident)
        if isinstance(what,Exception):raise what
        return what or []


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'next_live.sqlite')
        self.provider=DummyProvider()
        self.settings=Settings(mode='live',api_key='TEST_NOT_REAL',
                              final_checks_per_cycle=2,final_checks_daily_cap=120)
        self.q=FinalVerifier(self.settings,self.store,self.provider)

    async def asyncTearDown(self):
        self.tmp.cleanup()

    def put(self,ident,brain='GOLES',line=1.5,entry_score=None,status='2H',minute=37):
        self.store.save_fixture(fixture(ident,status,elapsed=minute,score=entry_score))
        self.assertTrue(freeze(self.store,analysis(ident,brain,line,entry_score,minute),brain))
        yesterday=(datetime.now(timezone.utc)-timedelta(hours=21)).isoformat()
        with self.store.lock,self.store.conn() as c:
            c.execute('UPDATE candidate_result SET entry_at=? WHERE fixture_id=?',(yesterday,ident))
        self.q.bootstrap()

    def output(self,ident,goals=None,status='FT'):
        d=fixture(ident,status,90,goals or {'home':1,'away':1})
        d['fixture']['date']=(datetime.now(timezone.utc)-timedelta(hours=20)).isoformat()
        return d

    async def test_old_missing_feed_below_minute65_is_settled(self):
        self.put(101,minute=37)
        self.provider.matches[101]=[self.output(101)]
        self.assertEqual(await self.q.process_batch(),1)
        r=report(self.store)['entries'][0]
        self.assertEqual(r['status'],'WON')
        self.assertEqual(r['entry_minute'],37)
        self.assertEqual(r['frozen']['entry_score'],{'home':0,'away':0})
        self.assertEqual(self.q.status()['pending_predictions'],0)
        self.assertEqual(self.provider.calls[0][0],'fixtures')

    async def test_one_corner_stall_does_not_starve_second_fixture(self):
        self.put(201,'CORNERS',line=6.5)
        self.put(202,'GOLES',line=1.5)
        self.provider.matches[201]=[self.output(201)]
        self.provider.matches[202]=[self.output(202)]
        self.provider.statistics[201]=[]
        self.assertEqual(await self.q.process_batch(),2)
        by_id={x['fixture_id']:x for x in report(self.store)['entries']}
        self.assertEqual(by_id[201]['status'],'PENDING')
        self.assertEqual(by_id[201]['settlement']['reason'],'POST_FT_CORNERS_UNAVAILABLE')
        self.assertEqual(by_id[202]['status'],'WON')
        self.assertIn(('fixtures',202),[(x[0],x[1]) for x in self.provider.calls])
        self.assertTrue(by_id[201]['settlement']['score_verified_at'])

    async def test_corner_resume_after_restart_no_refetch_final_score(self):
        self.put(301,'CORNERS',line=6.5)
        self.provider.matches[301]=[self.output(301)]
        self.provider.statistics[301]=[]
        await self.q.process_batch()
        self.provider.statistics[301]=final_stats(5,4,301)
        # Database is durable and new process may continue pending check.
        self.q=FinalVerifier(self.settings,self.store,self.provider)
        with self.store.lock,self.store.conn() as c:
            c.execute('UPDATE final_verification SET next_attempt_at=? WHERE fixture_id=?',
                      ('2000-01-01T00:00:00+00:00',301))
        await self.q.process_batch()
        r=report(self.store)['entries'][0]
        self.assertEqual(r['status'],'WON')
        self.assertEqual(r['final_corners'],9)
        self.assertEqual(sum(x[0]=='fixtures' for x in self.provider.calls),1)
        self.assertEqual(sum(x[0]=='fixtures/statistics' for x in self.provider.calls),2)

    async def test_same_fixture_multiple_brains_share_one_ft_query(self):
        self.put(401,'GOLES',line=1.5)
        self.assertTrue(freeze(self.store,analysis(401,'FT',line=1.5),'FT'))
        self.assertTrue(freeze(self.store,analysis(401,'CORNERS',line=6.5),'CORNERS'))
        self.provider.matches[401]=[self.output(401)]
        self.provider.statistics[401]=final_stats(4,4,401)
        await self.q.process_batch()
        rows=report(self.store)['entries']
        self.assertEqual(sorted(x['status'] for x in rows),['LOST','WON','WON'])
        self.assertEqual(sum(x[0]=='fixtures' for x in self.provider.calls),1)
        self.assertEqual(sum(x[0]=='fixtures/statistics' for x in self.provider.calls),1)

    async def test_mismatch_entry_score_never_generates_false_win(self):
        self.put(501,'GOLES',line=2.5,entry_score={'home':2,'away':0})
        self.provider.matches[501]=[self.output(501,{'home':1,'away':0})]
        await self.q.process_batch()
        row=report(self.store)['entries'][0]
        self.assertEqual(row['status'],'PENDING')
        self.assertEqual(row['settlement']['reason'],'PROVIDER_SCORE_CONFLICT')
        self.assertEqual(row['frozen']['entry_score'],{'home':2,'away':0})
        self.assertIsNone(row['final_verified_at'])

    async def test_provider_unknown_or_non_ft_does_not_guess_outcome(self):
        self.put(601,'GOLES')
        self.provider.matches[601]=[self.output(601,{'home':2,'away':0},status='2H')]
        await self.q.process_batch()
        row=report(self.store)['entries'][0]
        self.assertEqual(row['status'],'PENDING')
        self.assertEqual(row['settlement']['reason'],'WAITING_REGULAR_FT')
        self.assertFalse(row['settlement']['score_verified_at'])

    async def test_provider_fixture_id_mismatch_is_rejected(self):
        self.put(701)
        self.provider.matches[701]=[self.output(702)]
        await self.q.process_batch()
        self.assertEqual(report(self.store)['entries'][0]['status'],'PENDING')
        self.assertEqual(report(self.store)['entries'][0]['settlement']['reason'],'PROVIDER_ID_MISMATCH')
        self.assertIsNone(self.store.fixture(702))

    async def test_historic_twelve_calls_do_not_exhaust_final_verification(self):
        self.put(801)
        self.provider.matches[801]=[self.output(801)]
        for _ in range(20):self.store.log_call('api-football','fixtures',801,'SUCCESS')
        await self.q.process_batch()
        self.assertEqual(report(self.store)['entries'][0]['status'],'WON')

    async def test_daily_cap_zero_disables_probes_without_losing_pending(self):
        self.settings=Settings(mode='live',api_key='TEST_NOT_REAL',
                              final_checks_per_cycle=2,final_checks_daily_cap=0)
        self.q=FinalVerifier(self.settings,self.store,self.provider)
        self.put(901)
        await self.q.process_batch()
        self.assertEqual(self.provider.calls,[])
        self.assertEqual(report(self.store)['entries'][0]['settlement']['reason'],
                         'LOCAL_DAILY_BUDGET_PAUSE')

    async def test_failed_provider_call_backoff_does_not_spin(self):
        self.put(1001)
        self.provider.matches[1001]=ProviderUnavailable('fake')
        await self.q.process_batch()
        self.assertEqual(len(self.provider.calls),1)
        await self.q.process_batch()
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(report(self.store)['entries'][0]['settlement']['reason'],'PROVIDER_UNAVAILABLE')

    async def test_extra_time_score_uses_regulation_only_without_corner_claim(self):
        self.put(1101,'GOLES',line=1.5)
        freeze(self.store,analysis(1101,'CORNERS',line=7.5),'CORNERS')
        d=self.output(1101,{'home':4,'away':3},'AET')
        d['score']={'fulltime':{'home':1,'away':1}}
        self.provider.matches[1101]=[d]
        await self.q.process_batch()
        rows={x['brain']:x for x in report(self.store)['entries']}
        self.assertEqual(rows['GOLES']['status'],'WON')
        self.assertEqual(rows['CORNERS']['status'],'PENDING')
        self.assertEqual(rows['CORNERS']['settlement']['reason'],'EXTRA_TIME_CORNERS_REVIEW')
        self.assertEqual([c[0] for c in self.provider.calls],['fixtures'])

    async def test_provisional_line_reached_is_not_automatic_win(self):
        self.put(1201,'GOLES',line=1.5)
        self.store.save_fixture(fixture(1201,'2H',70,{'home':2,'away':0}))
        data=report(self.store)['entries'][0]
        self.assertEqual(data['status'],'PENDING')
        self.assertTrue(data['settlement']['provisional_line_reached'])

    async def test_bulk_backlog_thirty_four_predictions_across_sixteen_fixtures(self):
        # Synthetic replay of the user's *counts*, not a claim of resolving their local DB.
        for i in range(16):
            ident=2000+i
            self.put(ident,'GOLES',line=1.5,minute=37)
            self.assertTrue(freeze(self.store,analysis(ident,'CORNERS',line=6.5),'CORNERS'))
            if i<2:
                self.assertTrue(freeze(self.store,analysis(ident,'FT',line=2.5),'FT'))
            self.provider.matches[ident]=[self.output(ident,{'home':2,'away':1})]
            self.provider.statistics[ident]=final_stats(5,4,ident)
        self.assertEqual(report(self.store)['summary']['pending'],34)
        for _ in range(16):
            await self.q.process_batch()
        summary=report(self.store)['summary']
        self.assertEqual(summary['pending'],0)
        self.assertEqual(summary['resolved'],34)
        self.assertEqual(summary['unique_fixtures'],16)
        self.assertEqual(sum(x[0]=='fixtures' for x in self.provider.calls),16)
        self.assertEqual(sum(x[0]=='fixtures/statistics' for x in self.provider.calls),16)
        self.assertEqual(self.store.integrity(),'ok')

    async def test_conflicting_goal_entry_does_not_block_corner_verification(self):
        self.put(2190,'GOLES',line=2.5,entry_score={'home':3,'away':1})
        self.assertTrue(freeze(self.store,analysis(2190,'CORNERS',line=6.5,score={'home':3,'away':1}),'CORNERS'))
        self.provider.matches[2190]=[self.output(2190,{'home':2,'away':1})]
        self.provider.statistics[2190]=final_stats(5,4,2190)
        await self.q.process_batch()
        rows={r['brain']:r for r in report(self.store)['entries']}
        self.assertEqual(rows['GOLES']['status'],'PENDING')
        self.assertEqual(rows['CORNERS']['status'],'WON')
        self.assertEqual(rows['GOLES']['settlement']['reason'],'PROVIDER_SCORE_CONFLICT')

    async def test_new_live_candidate_not_queried_before_expected_ft(self):
        ident=2200
        self.store.save_fixture(fixture(ident,'1H',20))
        freeze(self.store,analysis(ident,'GOLES',line=1.5,minute=20),'GOLES')
        self.q.bootstrap()
        self.assertEqual(await self.q.process_batch(),0)
        self.assertEqual(self.provider.calls,[])

    async def test_completed_queue_is_idempotent(self):
        self.put(1301)
        self.provider.matches[1301]=[self.output(1301)]
        await self.q.process_batch()
        count=len(self.provider.calls)
        await self.q.process_batch()
        self.assertEqual(len(self.provider.calls),count)
        self.assertEqual(self.q.status()['pending_fixtures'],0)
        self.assertEqual(self.store.integrity(),'ok')

if __name__=='__main__':unittest.main()
