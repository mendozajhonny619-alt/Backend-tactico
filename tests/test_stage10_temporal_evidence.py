"""NEXT 1.5.4 stage 1. Safety-oriented temporal regression, fully offline."""
import hashlib
import json
import unittest
from datetime import datetime,timezone,timedelta

from elite_next.datatruth import evaluate, momentum
from elite_next.brains import evaluate as evaluate_brains
from elite_next.coverage_matrix import per_brain


def stamp(seconds_ago=0):
    return (datetime.now(timezone.utc)-timedelta(seconds=seconds_ago)).isoformat()


def fixture(minute=80):
    return {'fixture':{'id':900,'status':{'short':'2H','elapsed':minute}},
            'goals':{'home':1,'away':0},
            'league':{'id':39,'name':'Premier League','country':'England','season':2026},
            '_next_seen_at':stamp(),
            'teams':{'home':{'id':1,'name':'Local'},'away':{'id':2,'name':'Visita'}}}


def stats(shots=5,on=1,corners=3,passes=100):
    return {'home':{'shots_total':shots,'shots_on':on,'corners':corners,
                    'shots_inside':3,'blocked':2,'passes':passes,'red':0},
            'away':{'shots_total':shots-2,'shots_on':max(0,on-1),'corners':corners-1,
                    'shots_inside':2,'blocked':1,'passes':passes-10,'red':0}}


def snap(minute, values, age=1):
    received=stamp(age)
    return {'id':minute,'observation_id':'test-http-'+str(minute),
            'minute':minute,'period':'2H','stats':values,'received_at':received,
            'clock_received_at':received,'session_id':'stage10-contiguous',
            'source_fresh':True,'origin':'API_FOOTBALL_HTTP',
            'upstream_timestamp_verified':False,'score':{'home':1,'away':0},
            'fingerprint':hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()}


def sequence(*points):
    """Minute-spaced HTTP replies; new values first become visible at each point."""
    first,last=points[0][0],points[-1][0]
    values=points[0][1];by_minute=dict(points);rows=[]
    for minute in range(first,last+1):
        values=by_minute.get(minute,values)
        rows.append(snap(minute,values,age=(last-minute)*60+1))
    return rows


class TemporalSafety(unittest.TestCase):
    def test_recent_receipt_but_ten_minutes_behind_is_unusable(self):
        f=fixture(80);r=[snap(70,stats(),age=5)]
        q=evaluate(f,r)
        self.assertEqual(q['stats_clock_gap_minutes'],10)
        self.assertEqual(q['stats_sample_minute'],70)
        self.assertIn('STATISTICS_CLOCK_BEHIND',q['problems'])
        self.assertEqual(q['state'],'INSUFFICIENT')
        self.assertFalse(q['goals_usable']);self.assertFalse(q['corners_usable'])
        self.assertFalse(q['temporal_evidence_usable'])
        self.assertFalse(momentum(r,80)['10']['verified'])
        ff=dict(f,_latest_stats=r[-1]['stats'])
        ds=evaluate_brains(ff,q,momentum(r,80))
        self.assertEqual(ds['GOLES']['reason'],'GOAL_INPUT_TEMPORALLY_UNSAFE')
        self.assertEqual(ds['FT']['reason'],'FT_INPUT_TEMPORALLY_UNSAFE')
        self.assertEqual(ds['CORNERS']['reason'],'CORNER_INPUT_TEMPORALLY_UNSAFE')

    def test_fixture_clock_slightly_ahead_uses_actual_sample_minutes(self):
        r=sequence((69,stats(shots=3,on=0)),(74,stats(shots=4,on=1)),
                   (79,stats(shots=5,on=1)))
        q=evaluate(fixture(80),r)
        self.assertTrue(q['goals_usable'])
        self.assertEqual(q['stats_clock_gap_minutes'],1)
        m=momentum(r,80)
        self.assertTrue(m['10']['verified'])
        self.assertEqual(m['10']['minute_span'],10)
        self.assertEqual(m['5']['minute_span'],5)
        self.assertEqual(m['10']['sample_minute'],79)

    def test_future_stat_clock_rejected(self):
        q=evaluate(fixture(60),[snap(66,stats())])
        self.assertIn('STATISTICS_CLOCK_AHEAD',q['problems'])
        self.assertFalse(q['corners_usable'])

    def test_missing_sample_minute_rejected(self):
        r=snap(80,stats());r['minute']=None
        q=evaluate(fixture(),[r])
        self.assertIn('STATISTICS_CLOCK_UNVERIFIED',q['problems'])
        self.assertFalse(q['goals_usable'])

    def test_old_timestamp_not_relabelled_as_current(self):
        q=evaluate(fixture(),[snap(80,stats(),age=200)])
        self.assertIn('STATISTICS_RECEIPT_OLD',q['problems'])
        self.assertFalse(q['goals_usable'])

    def test_receipt_in_far_future_not_usable(self):
        r=snap(80,stats());r['received_at']=stamp(-600)
        q=evaluate(fixture(),[r])
        self.assertIn('STATISTICS_RECEIPT_IN_FUTURE',q['problems'])
        self.assertFalse(q['goals_usable'])

    def test_identical_payloads_not_safe_evidence_of_calm(self):
        a=stats();r=sequence((70,a),(75,a),(80,a))
        q=evaluate(fixture(),r);m=momentum(r,80)
        self.assertTrue(q['goals_usable'])
        self.assertTrue(m['5']['verified'])
        self.assertEqual(m['10']['calm_certification'],'PROVISIONAL')
        self.assertEqual(m['10']['payload_change_count'],0)
        out=evaluate_brains(dict(fixture(),_latest_stats=a),q,m)
        self.assertEqual(out['FT']['state'],'OBSERVE')
        self.assertEqual(out['FT']['reason'],'FT_CALM_PROVIDER_REFRESH_UNVERIFIED')
        self.assertEqual(out['FT']['threat_state'],'LOW_PROVISIONAL')
        cover=per_brain(fixture(),{'eligible':True},q,m)
        self.assertTrue(cover['FT']['verified_temporal_window'])
        self.assertFalse(cover['FT']['ready']) # provisional calm is not FT data readiness
        self.assertFalse(cover['FT']['ft_calm_payload_support'])
        self.assertIn('FT_PROVISIONAL_PROVIDER_PAYLOAD',cover['FT']['reasons'])

    def test_one_changed_payload_is_not_two_refreshes(self):
        a=stats();b=stats(passes=110)
        r=sequence((70,a),(75,a),(80,b))
        m=momentum(r,80)
        self.assertEqual(m['10']['payload_change_count'],1)
        out=evaluate_brains(dict(fixture(),_latest_stats=b),evaluate(fixture(),r),m)
        self.assertEqual(out['FT']['state'],'OBSERVE')
        self.assertEqual(out['FT']['reason'],'FT_CALM_PROVIDER_REFRESH_UNVERIFIED')

    def test_two_independent_payload_updates_support_low_threat_candidate(self):
        a=stats();b=stats(passes=110);c=stats(passes=120)
        r=sequence((70,a),(75,b),(80,c))
        q=evaluate(fixture(),r);m=momentum(r,80)
        self.assertEqual(m['10']['payload_change_count'],2)
        self.assertEqual(m['10']['calm_certification'],'SUPPORTED_BY_CHANGED_PAYLOAD')
        out=evaluate_brains(dict(fixture(),_latest_stats=c),q,m)
        self.assertTrue(out['FT']['observed_evidence']['calm_supported_by_refresh'])
        self.assertEqual(out['FT']['state'],'CANDIDATE')
        self.assertEqual(out['FT']['threat_state'],'LOW_WITH_UPDATED_PAYLOAD')
        cover=per_brain(fixture(),{'eligible':True},q,m)
        self.assertTrue(cover['FT']['ready'])
        self.assertTrue(cover['FT']['ft_calm_payload_support'])

    def test_corners_only_payload_still_has_temporal_coverage(self):
        def cx(x):return {'home':{'corners':x},'away':{'corners':x-1}}
        r=sequence((60,cx(2)),(65,cx(3)),(70,cx(4)))
        f=fixture(70);q=evaluate(f,r);m=momentum(r,70)
        self.assertTrue(q['corners_usable']);self.assertFalse(q['goals_usable'])
        self.assertTrue(m['10']['verified'])
        self.assertTrue(m['10']['verified_fields']['corners'])
        cover=per_brain(f,{'eligible':True},q,m)
        self.assertTrue(cover['CORNERS']['ready'])
        self.assertFalse(cover['GOLES']['ready'])

    def test_missing_shot_value_does_not_turn_null_into_zero(self):
        a=stats();a['away']['shots_total']=None
        q=evaluate(fixture(),[snap(80,a)])
        self.assertFalse(q['goals_usable'])
        self.assertTrue(q['corners_usable'])


if __name__=='__main__': unittest.main()
