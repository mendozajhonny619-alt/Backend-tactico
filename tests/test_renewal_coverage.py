"""NEXT 3 coverage regressions: identity, retry, populations and per-brain health."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from elite_next.coverage import classify, load_catalog
from elite_next.competition_registry import (
    competition_context, verification_candidate, verify_league_response,
    verification_due, record_verification, save_verified_catalog,
)
from elite_next.coverage_matrix import per_brain
from elite_next.coverage_observed import summary
from elite_next.league_intelligence import build_league_profile
from elite_next.storage import Store


T0 = datetime(2026, 11, 20, 23, 0, tzinfo=timezone.utc)


def fixture(lid=39, name='Premier League', country='England', season=2026, fid=1, minute=77):
    return {'fixture': {'id': fid, 'status': {'short': '2H', 'elapsed': minute}},
        'league': {'id': lid, 'name': name, 'country': country, 'season': season, 'round': 'Regular Season - 20'},
        'teams': {'home': {'id': 11, 'name': 'Home FC'}, 'away': {'id': 22, 'name': 'Away FC'}},
        'goals': {'home': 1, 'away': 1}, '_next_seen_at': T0.isoformat()}


def windows():
    return {str(n): {'verified': True, 'verified_fields': {'shots_total': True, 'shots_on': True, 'corners': True},
        'start_snapshot_id': n, 'end_snapshot_id': 100,
        'deltas': {'home': {'shots_total': 1, 'shots_on': 0, 'corners': 1},
                   'away': {'shots_total': 0, 'shots_on': 0, 'corners': 1}},
        'calm_certification': 'SUPPORTED_BY_CHANGED_PAYLOAD', 'payload_change_count': 3} for n in (5, 10, 15)}


def quality():
    return {'state': 'HIGH', 'problems': [], 'global_problems': [], 'temporal_evidence_usable': True,
        'bilateral_fields': ['shots_total', 'shots_on', 'corners'],
        'field_health': {f: {'bilateral': True, 'usable': True, 'problems': []}
                         for f in ('shots_total', 'shots_on', 'corners')},
        'per_brain': {b: {'usable': True, 'problems': []} for b in ('GOLES', 'FT', 'CORNERS')}}


class RegistryTests(unittest.TestCase):
    def test_argentina_observed_alias_is_admitted_by_identity(self):
        f = fixture(128, 'Liga Profesional Argentina', 'Argentina')
        c = classify(f)
        self.assertTrue(c['eligible'])
        self.assertTrue(c['identity_verified'])
        self.assertFalse(c['model_validated'])
        self.assertIsNone(c['declared_provider_coverage'])
        # Only the exact Argentine identity could be recovered from the supplied historical evidence.
        self.assertFalse(classify(fixture(128, 'Primera División', 'Argentina'))['eligible'])

    def test_known_second_divisions_have_scoped_identity(self):
        for lid, name, country in ((219, '2. Liga', 'Austria'), (204, '1. Lig', 'Turkey')):
            with self.subTest(lid=lid):
                self.assertEqual(classify(fixture(lid, name, country))['tier'], 'SECOND')

    def test_women_id_is_excluded_before_major_name(self):
        got = classify(fixture(525, 'UEFA Champions League', 'World'))
        self.assertEqual(got['status'], 'EXCLUDED')
        self.assertEqual(got['reason'], 'WOMENS_COMPETITION_ID')
        self.assertIsNone(verification_candidate(fixture(525, 'UEFA Champions League', 'World')))

    def test_women_names_and_youth_do_not_inherit_major_or_known_id(self):
        self.assertEqual(classify(fixture(39, 'UEFA Champions League Women', 'World'))['status'], 'EXCLUDED')
        f = fixture()
        f['teams']['away']['name'] = 'Away U21'
        self.assertEqual(classify(f)['reason'], 'AGE_OR_RESERVE')

    def test_country_and_season_required(self):
        self.assertFalse(classify(fixture(country='Global'))['eligible'])
        self.assertFalse(classify(fixture(season=None))['eligible'])
        self.assertEqual(classify(fixture(country='Poland'))['reason'], 'CATALOG_ID_COUNTRY_MISMATCH')

    def test_major_name_only_requires_provider_identity(self):
        f = fixture(2222, 'UEFA Nations League', 'World')
        self.assertFalse(classify(f)['eligible'])
        proposal = verification_candidate(f)
        self.assertEqual(proposal['proposed_tier'], 'INTERNATIONAL')
        response = [{'league': {'id': 2222, 'name': 'UEFA Nations League', 'type': 'Cup'},
            'country': {'name': 'World'}, 'seasons': [{'year': 2026, 'coverage': {'fixtures': {'events': True}}}]}]
        record = verify_league_response(f, response, now_at=T0)
        self.assertTrue(classify(f, {'2222': record})['eligible'])
        response[0]['league']['id'] = 3333
        self.assertIsNone(verify_league_response(f, response, now_at=T0))

    def test_season_specific_provider_evidence(self):
        f = fixture(305, 'Stars League', 'Qatar')
        response = [{'league': {'id': 305, 'name': 'Stars League', 'type': 'League'},
            'country': {'name': 'Qatar'}, 'seasons': [{'year': 2025, 'coverage': {}}]}]
        self.assertIsNone(verify_league_response(f, response, now_at=T0))
        response[0]['seasons'][0]['year'] = 2026
        self.assertIsNotNone(verify_league_response(f, response, now_at=T0))

    def test_friendlies_are_excluded_by_master_policy(self):
        f = fixture(10, 'Friendlies', 'World')
        self.assertFalse(classify(f)['eligible'])
        f['teams']['home']['name'] = 'Home Women'
        self.assertFalse(classify(f)['eligible'])

    def test_timeout_retries_without_restart(self):
        state = record_verification(None, 'TIMEOUT', now_at=T0, league_id=305, season=2026)
        self.assertEqual(state['status'], 'RETRYABLE')
        self.assertFalse(state['restart_required'])
        self.assertFalse(verification_due(state, now_at=T0 + timedelta(seconds=59)))
        self.assertTrue(verification_due(state, now_at=T0 + timedelta(seconds=60)))
        resolved = record_verification(state, 'SUCCESS', now_at=T0 + timedelta(seconds=61))
        self.assertFalse(verification_due(resolved, now_at=T0 + timedelta(hours=23)))
        self.assertTrue(verification_due(resolved, now_at=T0 + timedelta(days=2)))

    def test_missing_retry_deadline_is_due_not_permanently_checked(self):
        self.assertTrue(verification_due({'status': 'RETRYABLE'}, now_at=T0))
        self.assertTrue(verification_due(None, now_at=T0))

    def test_provider_cache_preserves_proofs_by_season(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'verification.json'
            for year in (2025, 2026):
                record = {'name': 'Stars League', 'country': 'Qatar', 'tier': 'FIRST', 'enabled': True,
                    'seasons': [year], 'source': 'API_FOOTBALL_LEAGUES_ID_VERIFIED',
                    'provider_verifications': {str(year): {'verified_at': T0.isoformat(),
                        'coverage_declaration': {'year': year}}}}
                save_verified_catalog(path, 305, record)
            data = json.loads(path.read_text())['305']
            self.assertEqual(data['seasons'], [2025, 2026])
            self.assertEqual(set(data['provider_verifications']), {'2025', '2026'})

    def test_disabled_catalog_cannot_be_overridden_by_major_name(self):
        f = fixture(2, 'UEFA Champions League', 'World')
        self.assertFalse(classify(f, {'2': {'enabled': False, 'tier': 'INTERNATIONAL'}})['eligible'])

    def test_rules_are_phase_and_edition_specific(self):
        def context(lid, name, phase, year=2026):
            f = fixture(lid, name, 'World', year)
            f['league']['round'] = phase
            record = {'name': name, 'country': 'World', 'tier': 'INTERNATIONAL', 'enabled': True}
            return competition_context(f, {str(lid): record})
        self.assertFalse(context(13, 'CONMEBOL Libertadores', 'Semi-finals')['rules']['extra_time_on_tie'])
        self.assertTrue(context(13, 'CONMEBOL Libertadores', 'Final')['rules']['extra_time_on_tie'])
        self.assertTrue(context(2, 'UEFA Champions League', 'Quarter-finals')['rules']['extra_time_on_tie'])
        self.assertTrue(context(16, 'CONCACAF Champions Cup', 'Semi-finals')['rules']['away_goals_rule'])
        self.assertIsNone(context(13, 'CONMEBOL Libertadores', 'Final', 2027)['rules']['extra_time_on_tie'])
        self.assertIsNone(context(13, 'CONMEBOL Libertadores', 'Unknown round')['rules']['extra_time_on_tie'])

    def test_context_does_not_fabricate_aggregate_or_neutral_venue(self):
        out = competition_context(fixture())
        self.assertIsNone(out['aggregate_score'])
        self.assertIsNone(out['venue']['neutral'])
        self.assertFalse(out['model_context_complete'])
        self.assertTrue(out['identity_and_phase_verified'])
        self.assertFalse(out['regional_style_assumed'])
        self.assertIsNone(out['numeric_style_multiplier'])


class MatrixTests(unittest.TestCase):
    def test_data_ready_is_not_predictive_validation(self):
        f = fixture()
        states = per_brain(f, classify(f), quality(), windows())
        self.assertTrue(all(x['ready'] for x in states.values()))
        self.assertTrue(all(not x['signal_certified'] and not x['prediction_validated'] for x in states.values()))

    def test_corner_correction_does_not_block_goals(self):
        f, q = fixture(), quality()
        q['field_health']['corners'] = {'bilateral': True, 'usable': False, 'problems': ['CORNERS_CORRECTION']}
        q['per_brain']['CORNERS'] = {'usable': False, 'problems': ['CORNERS_CORRECTION']}
        states = per_brain(f, classify(f), q, windows())
        self.assertTrue(states['GOLES']['ready'])
        self.assertTrue(states['FT']['ready'])
        self.assertFalse(states['CORNERS']['ready'])

    def test_clock_problem_blocks_all_brains(self):
        f, q = fixture(), quality()
        q['global_problems'] = ['CLOCK_STALLED_WITH_ACTIVITY']
        states = per_brain(f, classify(f), q, windows())
        self.assertTrue(all(not x['ready'] for x in states.values()))

    def test_same_interval_cannot_certify_ft_horizons(self):
        f, w = fixture(), windows()
        w['10']['start_snapshot_id'] = w['5']['start_snapshot_id']
        states = per_brain(f, classify(f), quality(), w)
        self.assertFalse(states['FT']['ready'])
        self.assertIn('DUPLICATED_TEMPORAL_INTERVAL', states['FT']['reasons'])

    def test_field_specific_verification_is_used(self):
        f, w = fixture(), windows()
        w['10']['verified_fields']['corners'] = False
        states = per_brain(f, classify(f), quality(), w)
        self.assertFalse(states['CORNERS']['ready'])
        self.assertTrue(states['GOLES']['ready'])

    def test_first_twenty_minutes_not_an_automatic_goals_blackout(self):
        f = fixture(minute=12)
        states = per_brain(f, classify(f), quality(), windows())
        self.assertTrue(states['GOLES']['ready'])
        self.assertFalse(states['FT']['ready'])
        self.assertFalse(states['CORNERS']['ready'])

    def test_offline_calibration_does_not_claim_prospective_validation(self):
        f = fixture()
        model = {'GOLES': {'status': 'TRAINED_OFFLINE_UNVALIDATED', 'artifact_id': 'test-artifact',
            'calibrated': True, 'competition_supported': True, 'prospective_validated': False}}
        states = per_brain(f, classify(f), quality(), windows(), model_validation=model)
        self.assertTrue(states['GOLES']['ready'])
        self.assertFalse(states['GOLES']['prediction_validated'])

    def test_regular_time_scope_rejects_extra_time(self):
        f = fixture()
        f['fixture']['status']['short'] = 'ET'
        states = per_brain(f, classify(f), quality(), windows())
        self.assertTrue(all(not x['ready'] for x in states.values()))


class ObservedPopulationTests(unittest.TestCase):
    def test_red_card_public_field_accepts_normalized_red_counter(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / 'db.sqlite')
            st.save_fixture(fixture())
            stats = {side: {'red': 0} for side in ('home', 'away')}
            st.add_snapshot(1, 77, {'home': 1, 'away': 1}, stats, received_at=T0.isoformat())
            out = summary(st, now_at=T0)[0]
        self.assertEqual(out['field_observations']['red_cards']['fixtures_with_field'], 1)
        self.assertEqual(out['field_observations']['red_cards']['pct_of_probed_fixtures'], 100.0)

    def test_probe_without_snapshot_is_counted_as_probed(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / 'db.sqlite')
            st.save_fixture(fixture(fid=1))
            st.save_fixture(fixture(fid=2))
            st.log_call('api-football', 'fixtures/statistics', 1)
            out = summary(st, now_at=T0)[0]
        self.assertEqual(out['sampled_fixtures'], 2)
        self.assertEqual(out['fixtures_with_stats_probe'], 1)
        self.assertEqual(out['fixtures_not_probed'], 1)
        self.assertEqual(out['probed_without_stored_snapshot'], 1)
        self.assertEqual(out['coverage_denominator'], 1)
        self.assertEqual(out['goals_coverage_observed_pct'], 0.0)

    def test_unqueried_league_has_unknown_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / 'db.sqlite')
            st.save_fixture(fixture())
            out = summary(st, now_at=T0)[0]
        self.assertIsNone(out['goals_coverage_observed_pct'])
        self.assertEqual(out['sample_sufficiency'], 'NOT_SAMPLED')

    def test_repeated_snapshots_are_one_fixture_and_presence_is_not_freshness(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(Path(d) / 'db.sqlite')
            st.save_fixture(fixture())
            stats = {side: {'shots_total': 3, 'shots_on': 1, 'corners': 2, 'xg': 0.4} for side in ('home', 'away')}
            for minute in (65, 70, 75):
                st.add_snapshot(1, minute, {'home': 1, 'away': 1}, stats,
                    received_at=(T0 - timedelta(days=2, minutes=80-minute)).isoformat())
            out = summary(st, now_at=T0)[0]
        self.assertEqual(out['sampled_fixtures'], 1)
        self.assertEqual(out['goals_with_observed_bilateral_stats'], 1)
        self.assertEqual(out['field_observations']['xg']['fixtures_with_field'], 1)
        self.assertEqual(out['goals_coverage_observed_pct'], 100.0)
        self.assertEqual(out['brain_data_ready']['GOLES'], 0)
        self.assertFalse(out['sample_sufficiency_is_predictive_validation'])

    def test_legacy_team_samples_never_claim_league_training(self):
        history = [{'league_id': 39}, {'goals_for': 2}, {'league_id': 40}]
        out = build_league_profile(fixture(), {'teams': {'home': {'last_20': history,
            'profile': {'last_5': {'sample': 3}}}}})
        self.assertEqual(out['historical_provenance']['home']['same_competition_rows'], 1)
        self.assertEqual(out['historical_provenance']['home']['competition_unknown_rows'], 1)
        self.assertFalse(out['numeric_model_changed_here'])
        self.assertFalse(out['goals_baseline_calibrated'])
        self.assertEqual(out['competition_context']['scope_key'], '39:2026')


if __name__ == '__main__':
    unittest.main()
