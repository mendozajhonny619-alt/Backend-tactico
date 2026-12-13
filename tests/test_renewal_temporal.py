"""Real failure modes and positive controls for the V3 temporal contracts.

These are software-integrity checks, not evidence of predictive calibration.
"""
import copy
import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone

from elite_next.datatruth import evaluate, momentum, normalize_stats
from elite_next.match_clock import assess_clock, normalize_clock, regulation_horizon

END = datetime(2026, 11, 21, 0, 49, 0, tzinfo=timezone.utc)


def values(n=0):
    return {
        'home': {'shots_total': 10+n, 'shots_on': 3+n//3, 'corners': 3+n//2,
                 'shots_inside': 5+n//2, 'blocked': 2+n//4, 'xg': round(.6+n*.05, 3),
                 'possession': 55, 'passes': 200+n*4, 'passes_accurate': 170+n*3,
                 'pass_accuracy': 85, 'red': 0, 'yellow': 1},
        'away': {'shots_total': 5+n//2, 'shots_on': 2+n//6, 'corners': 2+n//5,
                 'shots_inside': 3+n//3, 'blocked': 1+n//5, 'xg': round(.3+n*.02, 3),
                 'possession': 45, 'passes': 180+n*3, 'passes_accurate': 150+n*2,
                 'pass_accuracy': 83, 'red': 0, 'yellow': 1}}


def snapshot(identifier, minute, received, stats=None, period='2H', session='run-1'):
    stats = values(identifier) if stats is None else copy.deepcopy(stats)
    return {'id': identifier, 'minute': minute, 'period': period, 'extra': None,
            'received_at': received.isoformat(),
            'clock_received_at': (received-timedelta(seconds=10)).isoformat(),
            'session_id': session, 'observation_id': 'fixture-321/http-'+str(identifier),
            'source_fresh': True, 'origin': 'API_FOOTBALL_HTTP',
            'upstream_timestamp_verified': False,
            'score': {'home': 1, 'away': 0}, 'stats': stats,
            'fingerprint': hashlib.sha256(json.dumps(stats, sort_keys=True).encode()).hexdigest()}


def fixture(minute=80, period='2H'):
    return {'fixture': {'id': 321, 'status': {'short': period, 'elapsed': minute, 'extra': None}},
            '_next_seen_at': END.isoformat(), 'goals': {'home': 1, 'away': 0}}


def sequence(first=65, last=80):
    return [snapshot(100+i, minute, END-timedelta(minutes=last-minute), values(i))
            for i, minute in enumerate(range(first, last+1))]


class VerifiedIntervals(unittest.TestCase):
    def test_positive_control_real_windows_and_disjoint_acceleration(self):
        rows = sequence()
        result = momentum(rows, 80, fixture=fixture())
        for w in (5, 10, 15):
            self.assertTrue(result[str(w)]['verified'])
            self.assertEqual(result[str(w)]['minute_span'], w)
            self.assertEqual(result[str(w)]['wall_span_seconds'], w*60)
            self.assertEqual(result[str(w)]['exposure_basis'], 'MATCH_CLOCK_MINUTES_NOT_BALL_IN_PLAY_TIME')
        self.assertEqual(len({result[str(w)]['interval_id'] for w in (5, 10, 15)}), 3)
        adjacent = result['adjacent_5']
        self.assertTrue(adjacent['verified_fields']['corners'])
        self.assertEqual(adjacent['prior']['end_snapshot_id'], adjacent['recent']['start_snapshot_id'])
        self.assertNotEqual(adjacent['prior']['interval_id'], adjacent['recent']['interval_id'])
        self.assertTrue(evaluate(fixture(), rows, now_at=END)['goals_usable'])

    def test_palestino_eight_minutes_cross_halftime_is_not_five_or_ten(self):
        before = datetime(2026, 11, 21, 0, 9, 22, tzinfo=timezone.utc)
        after = datetime(2026, 11, 21, 0, 38, 46, tzinfo=timezone.utc)
        rows = [snapshot(586, 38, before, values(0), '1H'),
                snapshot(620, 46, after, values(5), '2H')]
        result = momentum(rows, 46, fixture=fixture(46))
        self.assertFalse(result['5']['verified'])
        self.assertFalse(result['10']['verified'])
        self.assertFalse(result['adjacent_5']['verified'])

    def test_nearby_nominal_window_still_cannot_cross_halftime(self):
        rows = [snapshot(1, 44, END-timedelta(minutes=22), values(0), '1H'),
                snapshot(2, 49, END, values(4), '2H')]
        result = momentum(rows, 49)
        self.assertFalse(result['5']['verified'])
        self.assertIn('CROSS_PHASE_WINDOW', result['5']['problems'])

    def test_observation_gap_has_an_explicit_policy(self):
        rows = [snapshot(1, 70, END-timedelta(minutes=10), values(0)),
                snapshot(2, 80, END, values(5))]
        window = momentum(rows, 80)['10']
        self.assertFalse(window['verified'])
        self.assertIn('OBSERVATION_GAP', window['problems'])
        self.assertEqual(window['deltas']['home']['shots_total'], 5)

    def test_receipt_time_cannot_be_rewritten_as_past_exposure(self):
        rows = sequence()
        for row in rows:
            row['received_at'] = END.isoformat()
            row['clock_received_at'] = END.isoformat()
        window = momentum(rows, 80)['10']
        self.assertFalse(window['verified'])
        self.assertIn('NON_MONOTONIC_RECEIPTS', window['problems'])

    def test_restart_boundary_requires_new_temporal_evidence(self):
        rows = sequence()
        rows[-2]['session_id'] = rows[-1]['session_id'] = 'run-2'
        self.assertIn('SESSION_BOUNDARY', momentum(rows, 80)['5']['problems'])
        self.assertTrue(evaluate(fixture(), rows, now_at=END)['goals_usable'])

    def test_legacy_deltas_are_descriptive_but_not_certified(self):
        rows = [{'minute': 65, 'stats': values(0)}, {'minute': 75, 'stats': values(4)}]
        window = momentum(rows, 75)['10']
        self.assertEqual(window['deltas']['home']['shots_total'], 4)
        self.assertFalse(window['verified'])
        self.assertIn('WINDOW_PHASE_UNVERIFIED', window['problems'])

    def test_a_cached_reply_is_not_another_observation(self):
        rows = sequence()
        rows[-2]['source_fresh'] = False
        window = momentum(rows, 80)['5']
        self.assertFalse(window['verified'])
        self.assertIn('CACHED_RESPONSE_IS_NOT_NEW_OBSERVATION', window['problems'])

    def test_duplicate_observation_id_is_rejected(self):
        rows = sequence()
        rows[-1]['observation_id'] = rows[-2]['observation_id']
        window = momentum(rows, 80)['5']
        self.assertFalse(window['verified'])
        self.assertIn('DUPLICATE_OBSERVATION_ID', window['problems'])

    def test_correction_in_middle_invalidates_only_affected_counter(self):
        rows = sequence()
        rows[-3]['stats']['home']['corners'] = 1
        window = momentum(rows, 80)['5']
        self.assertFalse(window['verified_fields']['corners'])
        self.assertTrue(window['verified_fields']['shots_total'])
        self.assertIn('COUNTER_CORRECTION_IN_WINDOW', window['field_problems']['corners'])

    def test_current_corner_revision_does_not_disable_goals(self):
        rows = sequence()
        rows[-1]['stats']['home']['corners'] = 1
        quality = evaluate(fixture(), rows, now_at=END)
        self.assertTrue(quality['goals_usable'])
        self.assertFalse(quality['corners_usable'])
        self.assertIn('COUNTER_CORRECTION_OBSERVED', quality['field_health']['corners']['problems'])

    def test_missing_shots_do_not_turn_into_zero_or_disable_corners(self):
        rows = sequence()
        rows[-1]['stats']['away']['shots_on'] = None
        quality = evaluate(fixture(), rows, now_at=END)
        self.assertFalse(quality['goals_usable'])
        self.assertTrue(quality['corners_usable'])
        self.assertIsNone(momentum(rows, 80)['5']['deltas']['away']['shots_on'])

    def test_identical_payload_is_not_certified_calm(self):
        rows = sequence()
        for row in rows:
            row['stats'] = values(0)
            row['fingerprint'] = 'same-source-payload'
        window = momentum(rows, 80)['10']
        self.assertTrue(window['verified_fields']['shots_total'])
        self.assertEqual(window['payload_change_count'], 0)
        self.assertEqual(window['calm_certification'], 'PROVISIONAL')
        self.assertFalse(window['upstream_timestamp_verified'])

    def test_zero_prior_rate_is_not_an_infinite_acceleration_ratio(self):
        rows = sequence(70, 80)
        for index, row in enumerate(rows):
            row['stats']['home']['corners'] = 3 if index <= 5 else 4
            row['stats']['away']['corners'] = 2
        rates = momentum(rows, 80)['adjacent_5']['rates_per_minute']['corners']
        self.assertEqual(rates['prior'], 0)
        self.assertIsNone(rates['ratio'])
        self.assertGreater(rates['delta'], 0)


class ClockIntegrity(unittest.TestCase):
    def test_medellin_clock_stall_with_real_counter_changes_is_blocked(self):
        first, last = values(0), values(0)
        first['home']['corners'], first['away']['corners'] = 2, 2
        last['home']['corners'], last['away']['corners'] = 5, 4
        first['home']['shots_total'], first['away']['shots_total'] = 5, 3
        last['home']['shots_total'], last['away']['shots_total'] = 8, 4
        rows = [snapshot(570, 52, END-timedelta(seconds=2816.801348), first),
                snapshot(629, 52, END, last)]
        quality = evaluate(fixture(52), rows, now_at=END)
        self.assertIn('CLOCK_STALLED_WITH_STAT_CHANGES', quality['global_problems'])
        self.assertEqual(quality['state'], 'CONFLICTED')
        self.assertFalse(quality['goals_usable'])
        self.assertFalse(quality['corners_usable'])

    def test_stall_checks_the_whole_contiguous_run_not_only_last_pair(self):
        rows = [snapshot(i, 52, END-timedelta(minutes=5-i), values(i)) for i in range(6)]
        report = assess_clock(fixture(52), rows, now_at=END)
        self.assertEqual(report['stall_span_seconds'], 300)
        self.assertFalse(report['usable'])

    def test_explicit_suspension_is_a_pause_not_a_promotable_clock(self):
        rows = [snapshot(1, 52, END-timedelta(minutes=10), values(0), 'SUSP'),
                snapshot(2, 52, END, values(1), 'SUSP')]
        report = assess_clock(fixture(52, 'SUSP'), rows, now_at=END)
        self.assertIn('CLOCK_PHASE_PAUSED', report['problems'])
        self.assertNotIn('CLOCK_STALLED_WITH_STAT_CHANGES', report['problems'])
        self.assertFalse(report['usable'])

    def test_current_progress_recovers_clock_without_certifying_old_windows(self):
        rows = [snapshot(1, 52, END-timedelta(minutes=20), values(0)),
                snapshot(2, 52, END-timedelta(minutes=1), values(1)),
                snapshot(3, 53, END, values(2))]
        quality = evaluate(fixture(53), rows, now_at=END)
        self.assertTrue(quality['goals_usable'])
        self.assertFalse(momentum(rows, 53)['5']['verified'])

    def test_old_fixture_clock_is_not_refreshed_by_a_new_stats_receipt(self):
        rows = sequence()
        rows[-1]['clock_received_at'] = (END-timedelta(minutes=5)).isoformat()
        quality = evaluate(fixture(), rows, now_at=END)
        self.assertIn('STATISTICS_CLOCK_ORIGIN_STALE', quality['global_problems'])
        self.assertFalse(quality['goals_usable'])

    def test_score_correction_is_not_activity(self):
        rows = sequence()
        rows[-2]['score'] = {'home': 2, 'away': 0}
        quality = evaluate(fixture(), rows, now_at=END)
        self.assertIn('SCORE_CORRECTION_PENDING', quality['global_problems'])
        self.assertFalse(momentum(rows, 80)['5']['verified'])

    def test_receipts_missing_in_legacy_snapshot_do_not_become_current(self):
        rows = [{'minute': 80, 'stats': values(0)}]
        quality = evaluate(fixture(), rows, now_at=END)
        self.assertEqual(quality['state'], 'INSUFFICIENT')
        self.assertFalse(quality['temporal_evidence_usable'])


class HorizonContracts(unittest.TestCase):
    def test_extra_is_preserved_and_not_blindly_added_to_elapsed(self):
        raw = fixture(90)
        raw['fixture']['status']['extra'] = 5
        clock = normalize_clock(raw)
        self.assertEqual(clock['elapsed_minute'], 90)
        self.assertEqual(clock['reported_added_minutes'], 5)
        self.assertFalse(regulation_horizon(90, raw)['supported'])

    def test_before_ninety_is_an_explicit_uncalibrated_lower_bound(self):
        horizon = regulation_horizon(80, fixture())
        self.assertEqual(horizon['remaining_minutes'], 10)
        self.assertEqual(horizon['duration_source'], 'REGULATION_LOWER_BOUND_ONLY')
        self.assertEqual(horizon['reason'], 'ADDED_TIME_UNMODELED')
        self.assertFalse(horizon['calibrated'])

    def test_live_after_ninety_never_gets_zero_remaining_by_default(self):
        horizon = regulation_horizon(96, fixture(96))
        self.assertFalse(horizon['supported'])
        self.assertIsNone(horizon['remaining_minutes'])
        self.assertEqual(horizon['scenarios'], [])

    def test_duration_distribution_is_conditioned_on_still_playing(self):
        context = dict(fixture(96), duration_scenarios=[
            {'final_minute': 93, 'weight': .2}, {'final_minute': 97, 'weight': .4},
            {'final_minute': 100, 'weight': .4}], duration_source='TRAIN_ONLY_ARTIFACT')
        horizon = regulation_horizon(96, context)
        self.assertTrue(horizon['supported'])
        self.assertAlmostEqual(horizon['remaining_minutes'], 2.5)
        self.assertAlmostEqual(sum(row['weight'] for row in horizon['scenarios']), 1)
        self.assertTrue(all(row['remaining_minutes'] > 0 for row in horizon['scenarios']))

    def test_extra_time_is_not_regulation_prediction(self):
        for phase in ('ET', 'BT', 'P', 'AET', 'PEN', 'HT'):
            horizon = regulation_horizon(100, fixture(100, phase))
            self.assertFalse(horizon['supported'])
            self.assertEqual(horizon['reason'], 'OUTSIDE_REGULATION_LIVE')

    def test_zero_is_a_value_but_boolean_and_absence_are_not(self):
        raw = [{'team': {'id': 1}, 'statistics': [{'type': 'Total Shots', 'value': 0},
               {'type': 'Shots on Goal', 'value': False}]}]
        normalized = normalize_stats(raw, 1, 2)
        self.assertEqual(normalized['home']['shots_total'], 0)
        self.assertIsNone(normalized['home']['shots_on'])
        self.assertIsNone(normalized['away']['shots_total'])


if __name__ == '__main__':
    unittest.main()
