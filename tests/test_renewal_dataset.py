"""Exporter tests use only synthetic SQLite fixtures; no network or credentials."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tools.export_training_v3 import export_dataset
from elite_next.learned_models import validate_rows


def build_database(path, *, legacy=False):
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE fixture(id INTEGER PRIMARY KEY,raw_json TEXT,updated_at TEXT);
        CREATE TABLE snapshot(id INTEGER PRIMARY KEY,fixture_id INTEGER,minute INTEGER,
            score_home INTEGER,score_away INTEGER,received_at TEXT,fingerprint TEXT,
            stats_json TEXT,provenance_json TEXT);
        CREATE TABLE observation_v3(id INTEGER PRIMARY KEY,fixture_id INTEGER,
            endpoint TEXT,received_at TEXT);
        CREATE TABLE final_verification(fixture_id INTEGER PRIMARY KEY,
            score_verified_at TEXT,final_home INTEGER,final_away INTEGER,score_source TEXT,
            corners_verified_at TEXT,final_corners INTEGER,last_provider_status TEXT,last_reason TEXT);
    ''')
    kickoff = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    final_time = (kickoff + timedelta(hours=3)).isoformat()
    fixture = {'fixture': {'id': 1, 'date': kickoff.isoformat(),
                           'status': {'short': 'FT', 'elapsed': 90}},
               'league': {'id': 39, 'season': 2026},
               'teams': {'home': {'id': 11}, 'away': {'id': 22}},
               'goals': {'home': 2, 'away': 1},
               '_unused_private_note': 'MUST_NOT_BE_EXPORTED'}
    conn.execute('INSERT INTO fixture VALUES(?,?,?)', (1, json.dumps(fixture), final_time))
    identity = {'fixture_id': 1, 'kickoff': kickoff.isoformat(), 'league_id': 39,
                'season': 2026, 'home_team_id': 11, 'away_team_id': 22}
    for index, minute in enumerate((60, 62, 65), 1):
        observed = kickoff + timedelta(minutes=minute+15)
        stats = {side: {'shots_total': 7+index, 'shots_on': index, 'corners': 2+index,
                        'red': 0, 'yellow': 1, 'xg': .3*index, 'passes': 150+index,
                        'possession': 50} for side in ('home', 'away')}
        p = {} if legacy else {'period': '2H', 'session_id': 'synthetic-session',
            'origin': 'API_FOOTBALL_HTTP', 'source_fresh': True, 'cache_hit': False,
            'received_at': observed.isoformat(), 'observation_id': index,
            'clock_received_at': (observed-timedelta(seconds=20)).isoformat(),
            'clock_origin': 'FIXTURE_DISCOVERY', 'fixture_identity': identity,
            'upstream_timestamp_verified': False}
        conn.execute('INSERT INTO snapshot VALUES(?,?,?,?,?,?,?,?,?)',
            (index, 1, minute, 1, 1, observed.isoformat(), 'sample-'+str(index),
             json.dumps(stats), json.dumps(p)))
        conn.execute('INSERT INTO observation_v3 VALUES(?,?,?,?)',
            (index, 1, 'fixtures/statistics', observed.isoformat()))
    conn.execute('INSERT INTO final_verification VALUES(?,?,?,?,?,?,?,?,?)',
        (1, final_time, 2, 1, 'API_FOOTBALL_FIXTURE_FT', final_time, 12, 'FT', 'FINAL_VERIFIED'))
    conn.commit()
    conn.close()


class DatasetExport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db, self.output = self.root/'input.sqlite', self.root/'dataset.jsonl'
        build_database(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def mutate(self, sql, values=()):
        with sqlite3.connect(self.db) as conn:
            conn.execute(sql, values)

    def mutate_snapshot_json(self, column, index, callback):
        with sqlite3.connect(self.db) as conn:
            raw = json.loads(conn.execute('SELECT '+column+' FROM snapshot WHERE id=?', (index,)).fetchone()[0])
            callback(raw)
            conn.execute('UPDATE snapshot SET '+column+'=? WHERE id=?', (json.dumps(raw), index))

    def run_export(self):
        report = export_dataset(self.db, self.output)
        rows = [json.loads(line) for line in self.output.read_text().splitlines() if line]
        return report, rows

    def test_verified_prefix_exports_counts_without_modifying_database(self):
        before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        report, rows = self.run_export()
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), before)
        self.assertEqual(report['input_rows'], 3)
        self.assertEqual(report['included_rows'], 1)
        self.assertEqual(report['included_unique_fixtures'], 1)
        row = rows[0]
        self.assertEqual(row['score'], {'home': 1, 'away': 1})
        self.assertEqual(row['targets'], {'home_goals_remaining': 1,
                         'away_goals_remaining': 0, 'corners_remaining': 2})
        self.assertTrue(row['xg_verified'])
        self.assertFalse(row['provenance']['upstream_timestamp_verified'])
        self.assertEqual(row['provenance']['window_snapshot_ids'], [1, 2, 3])
        self.assertEqual(row['provenance']['identity_source'], 'FROZEN_WITH_OBSERVATION')
        self.assertNotIn('MUST_NOT_BE_EXPORTED', self.output.read_text())
        self.assertFalse(validate_rows(rows)[1])

    def test_legacy_missing_phase_cannot_be_certified(self):
        self.mutate("UPDATE snapshot SET provenance_json='{}'")
        report, rows = self.run_export()
        self.assertFalse(rows)
        self.assertEqual(report['status'], 'NO_ELIGIBLE_V3_ROWS')
        self.assertEqual(report['rejection_counts']['PHASE_NOT_VERIFIED_REGULATION'], 3)
        self.assertFalse(report['legacy_data_certified'])

    def test_future_feature_timestamp_is_rejected(self):
        self.mutate_snapshot_json('provenance_json', 3,
            lambda p: p.update(feature_timestamps={'xg_home': '2027-01-01T00:00:00+00:00'}))
        report, rows = self.run_export()
        self.assertFalse(rows)
        self.assertEqual(report['rejection_counts']['FEATURE_NOT_AVAILABLE_ASOF'], 1)

    def test_missing_final_verification_is_not_a_target(self):
        self.mutate('DELETE FROM final_verification')
        report, rows = self.run_export()
        self.assertFalse(rows)
        self.assertEqual(report['rejection_counts']['FINAL_SCORE_NOT_VERIFIED'], 3)

    def test_xg_presence_alone_does_not_enable_xg_branch(self):
        self.mutate_snapshot_json('stats_json', 2, lambda s: s['home'].update(xg=8.0))
        report, rows = self.run_export()
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]['xg_verified'])
        self.assertIsNone(rows[0]['features']['xg_home'])
        self.assertEqual(report['with_xg_rows'], 0)

    def test_source_reference_and_three_captures_are_required(self):
        self.mutate('DELETE FROM observation_v3 WHERE id=2')
        report, rows = self.run_export()
        self.assertFalse(rows)
        self.assertEqual(report['rejection_counts']['WINDOW_SOURCE_PROVENANCE_NOT_VERIFIED'], 1)

    def test_later_correction_does_not_change_an_earlier_asof_row(self):
        original_report, original = self.run_export()
        with sqlite3.connect(self.db) as conn:
            values = list(conn.execute('SELECT * FROM snapshot WHERE id=3').fetchone())
            p = json.loads(values[8]); stats = json.loads(values[7])
            values[0], values[2], values[5] = 4, 67, '2026-01-01T13:22:00+00:00'
            p.update(observation_id=4, received_at=values[5],
                     clock_received_at='2026-01-01T13:21:40+00:00')
            stats['home']['shots_total'] = 1
            values[7], values[8] = json.dumps(stats), json.dumps(p)
            conn.execute('INSERT INTO snapshot VALUES(?,?,?,?,?,?,?,?,?)', values)
            conn.execute('INSERT INTO observation_v3 VALUES(?,?,?,?)', (4, 1, 'fixtures/statistics', values[5]))
        report, rows = self.run_export()
        self.assertEqual(rows[0], original[0])
        self.assertEqual(rows[0]['provenance']['window_snapshot_ids'], [1, 2, 3])

    def test_aet_uses_only_explicit_regulation_score_and_no_aggregate_corners(self):
        with sqlite3.connect(self.db) as conn:
            f = json.loads(conn.execute('SELECT raw_json FROM fixture WHERE id=1').fetchone()[0])
            f['fixture']['status']['short'] = 'AET'
            f['goals'] = {'home': 3, 'away': 2}
            f['score'] = {'fulltime': {'home': 2, 'away': 1}}
            conn.execute('UPDATE fixture SET raw_json=? WHERE id=1', (json.dumps(f),))
            conn.execute("UPDATE final_verification SET last_provider_status='AET',score_source='API_FOOTBALL_REGULAR_FULLTIME'")
        report, rows = self.run_export()
        self.assertEqual(rows[0]['targets']['home_goals_remaining'], 1)
        self.assertIsNone(rows[0]['targets']['corners_remaining'])
        self.assertIn('REGULATION_CORNERS_UNVERIFIED_AFTER_EXTRA_TIME', report['corner_label_exclusions'])
        self.mutate("UPDATE final_verification SET score_source='API_FOOTBALL_FIXTURE_FT'")
        self.assertFalse(self.run_export()[1])

    def test_negative_corner_target_is_excluded_from_corner_head(self):
        self.mutate('UPDATE final_verification SET final_corners=8')
        report, rows = self.run_export()
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]['targets']['corners_remaining'])
        self.assertEqual(report['corner_label_exclusions']['NEGATIVE_OR_INVALID_REMAINING_CORNERS'], 1)

    def test_future_clock_and_session_boundary_are_not_repaired(self):
        self.mutate_snapshot_json('provenance_json', 3,
            lambda p: p.update(clock_received_at='2026-01-01T13:21:00+00:00'))
        report, rows = self.run_export()
        self.assertFalse(rows)
        self.assertIn('CLOCK_RECEIPT_NOT_ASOF_OR_STALE', report['rejection_counts'])


if __name__ == '__main__':
    unittest.main()
