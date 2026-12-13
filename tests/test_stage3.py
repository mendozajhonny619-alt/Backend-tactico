"""NEXT 1.2: independent evidence gates, immutable results, and API thrift."""
import hashlib,json,unittest,tempfile
from pathlib import Path
from datetime import datetime,timezone,timedelta
from elite_next.brains import evaluate as evaluate_brains
from elite_next.datatruth import momentum,now,normalize_stats
from elite_next.storage import Store
from elite_next.results import freeze,settle,report,detail,final_stats_corners
from elite_next.scanner import rank_probe


def sample_fixture(minute=80,goals=None,ident=301):
    return {'fixture':{'id':ident,'status':{'elapsed':minute,'short':'1H' if minute<=45 else '2H'}},
            'goals':goals or {'home':0,'away':0},
            'league':{'id':39,'name':'Premier League','country':'England','season':2026},
            'teams':{'home':{'name':'Home','id':1},'away':{'name':'Away','id':2}},
            '_next_seen_at':now()}


def q():return {'state':'HIGH','goals_usable':True,'corners_usable':True}


def snaps(minute,prev_a,prev_b,current):
    t=datetime.now(timezone.utc)
    rows=[]
    for past in range(10,-1,-1):
        stats=prev_a if past>5 else prev_b if past>0 else current
        sample_minute=minute-past
        received=(t-timedelta(minutes=past)).isoformat()
        rows.append({'id':sample_minute,'observation_id':'stage3-http-'+str(sample_minute),
                     'minute':sample_minute,'period':'1H' if sample_minute<=45 else '2H',
                     'stats':stats,'score':{'home':0,'away':0},'session_id':'stage3-contiguous',
                     'source_fresh':True,'origin':'API_FOOTBALL_HTTP',
                     'clock_received_at':received,'upstream_timestamp_verified':False,
                     'fingerprint':hashlib.sha256(json.dumps(stats,sort_keys=True).encode()).hexdigest(),
                     'received_at':received})
    return rows


def stats(shots=8,on=2,corners=5,inside=3,red=0):
    return {'home':{'shots_total':shots,'shots_on':on,'shots_inside':inside,'corners':corners,'red':red},
            'away':{'shots_total':shots-2,'shots_on':max(0,on-1),'shots_inside':inside-1,
                    'corners':max(0,corners-2),'red':0}}


def forecast(minute,arr,goals=None):
    f=sample_fixture(minute,goals)
    f['_latest_stats']=arr[-1]['stats']
    return evaluate_brains(f,q(),momentum(arr,minute))


class IndependentBrains(unittest.TestCase):
    def test_early_goals_require_verified_pressure_not_a_minute_blackout(self):
        arr=snaps(12,stats(2,0,1),stats(6,2,2),stats(9,4,3))
        self.assertEqual(forecast(12,arr)['GOLES']['state'],'CANDIDATE')
        for row in arr:row.pop('period')
        self.assertEqual(forecast(12,arr)['GOLES']['state'],'OBSERVE')
    def test_goals_pressure_at_25(self):
        arr=snaps(25,stats(3,0,1),stats(6,2,2),stats(10,4,3))
        x=forecast(25,arr)['GOLES']
        self.assertEqual(x['state'],'CANDIDATE')
        self.assertEqual(x['threat_state'],'HIGH')
    def test_goals_percentage_without_momentum_not_enough(self):
        f=sample_fixture(35);f['_latest_stats']=stats(20,8,8)
        x=evaluate_brains(f,q(),{})
        self.assertEqual(x['GOLES']['state'],'OBSERVE')
    def test_ft_calm_two_windows_without_payload_change(self):
        a=stats(5,1,2)
        arr=snaps(80,a,a,a)
        # Identical stats sent with newer fixture minutes are not certified calm.
        x=forecast(80,arr)['FT']
        self.assertEqual(x['state'],'OBSERVE')
        self.assertEqual(x['reason'],'FT_CALM_PROVIDER_REFRESH_UNVERIFIED')
        self.assertEqual(x['threat_state'],'LOW_PROVISIONAL')
    def test_ft_calm_too_early(self):
        a=stats(5,1,2)
        self.assertEqual(forecast(65,snaps(65,a,a,a))['FT']['state'],'OBSERVE')
    def test_ft_missing_temporal_not_calm(self):
        f=sample_fixture(82);f['_latest_stats']=stats(4,1,2)
        self.assertEqual(evaluate_brains(f,q(),{})['FT']['state'],'OBSERVE')
    def test_ft_threat_high_rejects(self):
        arr=snaps(82,stats(5,1,2),stats(8,4,3),stats(13,6,4))
        self.assertEqual(forecast(82,arr)['FT']['state'],'OBSERVE')
    def test_corners_early_reject(self):
        arr=snaps(18,stats(2,0,1),stats(5,1,3),stats(7,2,6))
        self.assertEqual(forecast(18,arr)['CORNERS']['state'],'OBSERVE')
    def test_corners_hot_and_over_only(self):
        arr=snaps(70,stats(5,1,3),stats(6,2,5),stats(8,3,7))
        x=forecast(70,arr)['CORNERS']
        self.assertEqual(x['state'],'CANDIDATE')
        self.assertIn(x['heat_state'],('HOT','RISING'))
        self.assertTrue(x['line']>sum(arr[-1]['stats'][k]['corners'] for k in ('home','away')))
    def test_corners_cold_waits(self):
        a=stats(7,2,4)
        self.assertEqual(forecast(72,snaps(72,a,a,a))['CORNERS']['state'],'OBSERVE')
    def test_corner_only_future_over(self):
        x=forecast(70,snaps(70,stats(5,1,3),stats(6,2,5),stats(8,3,7)))['CORNERS']
        self.assertGreater(x['forecast']['projected_ft_mean'],0)
        self.assertEqual(x['forecast']['calibrated'],False)


class ResultsAudit(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'test.sqlite')
    def tearDown(self):self.tmp.cleanup()
    def entry(self,brain,fixture_id=33,line=2.5,score=None):
        score=score or {'home':1,'away':0}
        a={'fixture_id':fixture_id,
           'fixture':{'home':'A','away':'B','league':'Test','minute':70,'score':score,'demo':False},
           'brains':{brain:{'state':'CANDIDATE','line':line,'probability':.64,
                     'observed_evidence':{'shots_10m':4}}},
           'presentation':{brain:{'corners_total':8}},
           'quality':{'state':'HIGH'},'master':{'official_status':'NO_BET'},
           'snapshot_fingerprint':'hash'}
        return a
    def final(self,score=None,status='FT',ident=33):
        return {'fixture':{'id':ident,'status':{'short':status}},'goals':score or {'home':2,'away':1}}
    def test_only_candidates_frozen(self):
        a=self.entry('GOLES');a['brains']['GOLES']['state']='OBSERVE'
        self.assertFalse(freeze(self.store,a,'GOLES'))
        self.assertEqual(report(self.store)['summary']['total'],0)
    def test_freeze_exactly_once_per_fixture_brain(self):
        a=self.entry('GOLES')
        self.assertTrue(freeze(self.store,a,'GOLES'))
        self.assertFalse(freeze(self.store,a,'GOLES'))
        a['fixture']['minute']=78;a['brains']['GOLES']['probability']=.99
        self.assertFalse(freeze(self.store,a,'GOLES'))
        x=report(self.store)['entries'][0]
        self.assertEqual(x['entry_minute'],70)
        self.assertAlmostEqual(x['probability'],.64)
    def test_win_and_loss_immutable(self):
        self.assertTrue(freeze(self.store,self.entry('GOLES',line=2.5),'GOLES'))
        self.assertTrue(freeze(self.store,self.entry('FT',line=2.5),'FT'))
        self.assertEqual(settle(self.store,self.final())['settled'],2)
        data=report(self.store)
        self.assertEqual(data['by_brain']['GOLES']['won'],1)
        self.assertEqual(data['by_brain']['FT']['lost'],1)
        self.assertEqual(data['summary']['unique_fixtures'],1)
        self.assertEqual(data['summary']['hit_rate'],.5)
        self.assertEqual(settle(self.store,self.final({'home':5,'away':5}))['settled'],0)
        self.assertEqual(report(self.store)['by_brain']['GOLES']['won'],1)
    def test_no_settlement_at_half_time(self):
        freeze(self.store,self.entry('GOLES'),'GOLES')
        self.assertEqual(settle(self.store,self.final(status='HT'))['settled'],0)
        self.assertEqual(report(self.store)['summary']['pending'],1)
    def test_corners_need_final_post_ft_stats(self):
        freeze(self.store,self.entry('CORNERS',line=9.5),'CORNERS')
        self.assertEqual(settle(self.store,self.final())['settled'],0)
        self.assertEqual(report(self.store)['summary']['pending'],1)
        self.assertEqual(settle(self.store,self.final(),final_corners=11)['settled'],1)
        self.assertEqual(report(self.store)['by_brain']['CORNERS']['won'],1)
    def test_final_corners_only_bilateral(self):
        self.assertIsNone(final_stats_corners({'home':{'corners':9},'away':{'corners':None}}))
        self.assertEqual(final_stats_corners({'home':{'corners':4},'away':{'corners':6}}),10)
    def test_results_filter(self):
        freeze(self.store,self.entry('GOLES'),'GOLES')
        freeze(self.store,self.entry('FT'),'FT')
        self.assertEqual(len(report(self.store,brain='GOLES')['entries']),1)
        self.assertEqual(len(report(self.store,status='WON')['entries']),0)
        with self.assertRaises(ValueError):report(self.store,brain='DROP TABLE')
    def test_detail_exposes_entry_and_source(self):
        freeze(self.store,self.entry('GOLES'),'GOLES')
        ident=report(self.store)['entries'][0]['id']
        self.assertEqual(detail(self.store,ident)['frozen']['snapshot_fingerprint'],'hash')
        self.assertIsNone(detail(self.store,99999))
    def test_database_integrity(self):
        freeze(self.store,self.entry('GOLES'),'GOLES')
        self.assertEqual(self.store.integrity(),'ok')


class SelectiveScanner(unittest.TestCase):
    def test_first_sample_is_requested_before_a_candidate_can_be_known(self):
        result=rank_probe(sample_fixture(10))
        self.assertEqual(result['status'],'DUE')
        self.assertIn('SELECTIVE_FIRST_SAMPLE',result['reasons'])
    def test_candidate_refresh_before_regular_monitor(self):
        f=sample_fixture(70)
        latest={'received_at':(datetime.now(timezone.utc)-timedelta(seconds=90)).isoformat()}
        no=rank_probe(f,latest=latest)
        yes=rank_probe(f,latest=latest,analysis={'brains':{'FT':{'state':'CANDIDATE',
                                'research_priority':60}}})
        self.assertEqual(no['status'],'DUE')
        self.assertEqual(yes['status'],'DUE')
        self.assertGreater(yes['score'],no['score'])
    def test_excluded_never_deep_probed(self):
        f=sample_fixture(70);f['league']['id']=436;f['league']['name']='Primera Division RFEF'
        self.assertEqual(rank_probe(f)['status'],'EXCLUDED_OR_REVIEW')

if __name__=='__main__':unittest.main()
