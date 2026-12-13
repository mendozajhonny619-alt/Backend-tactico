#!/usr/bin/env python3
"""Export traceable regulation-count training rows from SQLite without writes.

Only contemporaneous V3 observations qualify. Legacy captures are retained in
the operational database, but missing phase/session/source provenance is never
reconstructed into verified training evidence. No network or credentials are
needed. An empty dataset is a valid, explicitly reported audit outcome.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from elite_next.datatruth import evaluate, momentum, COUNTER_FIELDS, STAT_NAMES
from elite_next.learned_models import DATA_SCHEMA, HORIZON, timestamp, number, validate_rows
from elite_next.match_clock import normalize_clock

EXPORT_VERSION = 'NEXT3_READ_ONLY_ASOF_EXPORT_V1'
FEATURE_FIELDS = tuple(STAT_NAMES)
SOURCE = 'API_FOOTBALL_HTTP'
FINAL_SOURCES = ('API_FOOTBALL_FIXTURE_FT', 'API_FOOTBALL_REGULAR_FULLTIME')


def _object(raw):
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def _columns(conn, table):
    # All table identifiers passed here are fixed program constants.
    return {r[1] for r in conn.execute('PRAGMA table_info(' + table + ')')}


def _count(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def _identity(fixture_id, fixture, provenance):
    frozen = provenance.get('fixture_identity')
    if isinstance(frozen, dict):
        out = {key: frozen.get(key) for key in ('fixture_id', 'kickoff', 'league_id',
                    'season', 'home_team_id', 'away_team_id')}
        origin = 'FROZEN_WITH_OBSERVATION'
    else:
        # These stable identifiers are the ONLY fields borrowed from the
        # current fixture. Dynamic score/status/statistics never come from it.
        fix, league, teams = (_object(fixture.get(key)) for key in ('fixture', 'league', 'teams'))
        out = {'fixture_id': fixture_id, 'kickoff': fix.get('date'),
               'league_id': league.get('id'), 'season': league.get('season'),
               'home_team_id': _object(teams.get('home')).get('id'),
               'away_team_id': _object(teams.get('away')).get('id')}
        origin = 'STABLE_IDS_FROM_FIXTURE_RECORD'
    reasons = []
    for key in ('fixture_id', 'league_id', 'season', 'home_team_id', 'away_team_id'):
        if not isinstance(out.get(key), (int, str)) or isinstance(out.get(key), bool) or not str(out[key]):
            reasons.append('IDENTITY_MISSING_' + key.upper())
    if str(out.get('fixture_id')) != str(fixture_id):
        reasons.append('IDENTITY_FIXTURE_MISMATCH')
    if timestamp(out.get('kickoff')) is None:
        reasons.append('KICKOFF_UNVERIFIED')
    return out, origin, reasons


def _final(final, fixture):
    reasons = []
    if not final or timestamp(final.get('score_verified_at')) is None:
        return ['FINAL_SCORE_NOT_VERIFIED']
    if final.get('score_source') not in FINAL_SOURCES:
        reasons.append('FINAL_SOURCE_UNVERIFIED')
    if not all(_count(final.get('final_' + side), 30) for side in ('home', 'away')):
        reasons.append('FINAL_SCORE_INVALID')
    status = final.get('last_provider_status')
    if status not in ('FT', 'AET', 'PEN'):
        reasons.append('FINAL_REGULATION_STATUS_UNVERIFIED')
    if final.get('last_reason') in ('PROVIDER_SCORE_CONFLICT', 'PROVIDER_SCORE_CORRECTION_REVIEW',
                                   'NON_REGULAR_FINISH_REVIEW'):
        reasons.append('FINAL_RESULT_REQUIRES_REVIEW')
    if status in ('AET', 'PEN'):
        fulltime = _object(_object(fixture.get('score')).get('fulltime'))
        if (final.get('score_source') != 'API_FOOTBALL_REGULAR_FULLTIME'
                or not all(_count(fulltime.get(s), 30) and fulltime[s] == final.get('final_' + s)
                           for s in ('home', 'away'))):
            reasons.append('EXTRA_TIME_WITHOUT_CONFIRMED_REGULATION_SCORE')
    return reasons


def _snapshot(raw):
    p = _object(raw.get('provenance_json'))
    return {'id': raw['id'], 'fixture_id': raw['fixture_id'], 'minute': raw['minute'],
            'score': {'home': raw['score_home'], 'away': raw['score_away']},
            'received_at': raw['received_at'], 'fingerprint': raw.get('fingerprint'),
            'stats': _object(raw.get('stats_json')), 'provenance': p,
            'period': p.get('period'), 'extra': p.get('extra'),
            'extra_semantics': p.get('extra_semantics'),
            'clock_received_at': p.get('clock_received_at'),
            'clock_source': p.get('clock_origin'), 'session_id': p.get('session_id'),
            'origin': p.get('origin'), 'source_fresh': p.get('source_fresh'),
            'observation_id': p.get('observation_id'),
            'upstream_timestamp_verified': p.get('upstream_timestamp_verified') is True}


def _source_reasons(row, observation):
    p = row['provenance']
    reasons = []
    if row.get('period') not in ('1H', '2H'):
        reasons.append('PHASE_NOT_VERIFIED_REGULATION')
    if not isinstance(row.get('session_id'), str) or not row['session_id']:
        reasons.append('SESSION_PROVENANCE_MISSING')
    if (row.get('origin') != SOURCE or row.get('source_fresh') is not True
            or p.get('cache_hit') is True):
        reasons.append('FRESH_HTTP_SOURCE_NOT_VERIFIED')
    observed, clock = timestamp(row['received_at']), timestamp(row.get('clock_received_at'))
    source_time = timestamp(p.get('received_at'))
    if observed is None:
        reasons.append('OBSERVATION_TIMESTAMP_INVALID')
    if clock is None:
        reasons.append('CLOCK_RECEIPT_PROVENANCE_MISSING')
    elif observed and (clock > observed or (observed - clock).total_seconds() > 180):
        reasons.append('CLOCK_RECEIPT_NOT_ASOF_OR_STALE')
    if observed is None or source_time != observed:
        reasons.append('SOURCE_RECEIPT_MISMATCH')
    if not observation:
        reasons.append('SOURCE_OBSERVATION_REFERENCE_MISSING')
    elif (observation.get('endpoint') != 'fixtures/statistics'
          or str(observation.get('fixture_id')) != str(row['fixture_id'])
          or timestamp(observation.get('received_at')) != observed):
        reasons.append('SOURCE_OBSERVATION_REFERENCE_MISMATCH')
    supplied = p.get('feature_timestamps', {})
    if not isinstance(supplied, dict):
        reasons.append('FEATURE_TIMESTAMPS_INVALID')
    else:
        for when in supplied.values():
            t = timestamp(when)
            if t is None or (observed and t > observed):
                reasons.append('FEATURE_NOT_AVAILABLE_ASOF')
    return list(dict.fromkeys(reasons))


def _asof_fixture(row, identity):
    return {'fixture': {'id': row['fixture_id'], 'date': identity.get('kickoff'),
                        'status': {'short': row['period'], 'elapsed': row['minute'],
                                   'extra': row.get('extra')}},
            'league': {'id': identity.get('league_id'), 'season': identity.get('season')},
            'teams': {'home': {'id': identity.get('home_team_id')},
                      'away': {'id': identity.get('away_team_id')}},
            'goals': row['score'], 'clock_received_at': row['clock_received_at'],
            'clock_source': row.get('clock_source'), 'session_id': row['session_id']}


def _feature_usable(field, health, window, selected):
    if not health.get(field, {}).get('usable'):
        return False
    if field in window.get('verified_fields', {}):
        return window['verified_fields'][field] is True
    if field in COUNTER_FIELDS:
        for side in ('home', 'away'):
            values = [_object(r.get('stats', {}).get(side)).get(field) for r in selected]
            if not all(number(v) and v >= 0 for v in values):
                return False
            if any(b < a for a, b in zip(values, values[1:])):
                return False
    return True


def _row_from_prefix(row, prefix, identity, origin, final, source_errors):
    fixture = _asof_fixture(row, identity)
    quality = evaluate(fixture, prefix, now_at=row['received_at'])
    recent = momentum(prefix, row['minute'], fixture=fixture)
    window = recent.get('5', {})
    reasons = []
    if not quality.get('temporal_evidence_usable'):
        reasons.extend('QUALITY_' + issue for issue in quality.get('global_problems', []))
        if not reasons:
            reasons.append('TEMPORAL_QUALITY_NOT_VERIFIED')
    if not window.get('temporal_verified'):
        reasons.append('FIVE_MINUTE_TEMPORAL_WINDOW_NOT_VERIFIED')
    ids = set(window.get('snapshot_ids') or [])
    selected = [r for r in prefix if r['id'] in ids]
    if len(selected) < 3:
        reasons.append('FEWER_THAN_THREE_VERIFIED_CAPTURES')
    if any(source_errors.get(r['id']) for r in selected):
        reasons.append('WINDOW_SOURCE_PROVENANCE_NOT_VERIFIED')
    if not any(window.get('verified_fields', {}).values()):
        reasons.append('NO_VERIFIED_FEATURE_WINDOW')
    if not all(_count(row['score'].get(s), 30) for s in ('home', 'away')):
        reasons.append('SNAPSHOT_SCORE_INVALID')
    elif any(final['final_' + s] < row['score'][s] for s in ('home', 'away')):
        reasons.append('NEGATIVE_REMAINING_GOALS')
    observed = timestamp(row['received_at'])
    if not observed or timestamp(identity.get('kickoff')) > observed:
        reasons.append('KICKOFF_AFTER_OBSERVATION')
    if not observed or timestamp(final['score_verified_at']) <= observed:
        reasons.append('LABEL_NOT_AFTER_OBSERVATION')
    if reasons:
        return None, list(dict.fromkeys(reasons)), None
    health = quality.get('field_health', {})
    usable = {field: _feature_usable(field, health, window, selected) for field in FEATURE_FIELDS}
    features = {field + '_' + side:
                row['stats'].get(side, {}).get(field) if usable[field] else None
                for field in FEATURE_FIELDS for side in ('home', 'away')}
    corner_reason = None
    corners = None
    label_at = timestamp(final['score_verified_at'])
    corner_at = timestamp(final.get('corners_verified_at'))
    if final.get('last_provider_status') != 'FT':
        corner_reason = 'REGULATION_CORNERS_UNVERIFIED_AFTER_EXTRA_TIME'
    elif not usable['corners']:
        corner_reason = 'ENTRY_CORNERS_NOT_VERIFIED'
    elif corner_at is None or not _count(final.get('final_corners'), 80):
        corner_reason = 'FINAL_CORNERS_NOT_VERIFIED'
    elif corner_at <= observed:
        corner_reason = 'CORNERS_LABEL_NOT_AFTER_OBSERVATION'
    else:
        current_corners = sum(features['corners_' + side] for side in ('home', 'away'))
        remaining = final['final_corners'] - current_corners
        if remaining < 0 or not float(remaining).is_integer():
            corner_reason = 'NEGATIVE_OR_INVALID_REMAINING_CORNERS'
        else:
            corners = int(remaining)
            label_at = max(label_at, corner_at)
    # Feature timestamps are availability/receipt timestamps, explicitly not
    # claims about when each provider counter was updated on the pitch.
    row_out = {**identity, 'schema': DATA_SCHEMA, 'observed_at': observed.isoformat(),
        'features_available_at': observed.isoformat(), 'label_available_at': label_at.isoformat(),
        'minute': row['minute'], 'phase': row['period'], 'horizon': HORIZON,
        'quality_verified': True, 'score': row['score'], 'features': features,
        'feature_timestamps': {k: observed.isoformat() for k, v in features.items() if v is not None},
        'xg_verified': usable['xg'], 'xg_observation_usable': usable['xg'],
        'targets': {'home_goals_remaining': final['final_home'] - row['score']['home'],
                    'away_goals_remaining': final['final_away'] - row['score']['away'],
                    'corners_remaining': corners},
        'provenance': {'export_version': EXPORT_VERSION, 'snapshot_id': row['id'],
            'observation_id': row['observation_id'], 'origin': row['origin'],
            'clock_received_at': row['clock_received_at'], 'session_id': row['session_id'],
            'identity_source': origin, 'window_snapshot_ids': sorted(ids),
            'window_contract_version': window.get('contract_version'),
            'field_health_usable': usable,
            'field_timestamp_meaning': 'LOCAL_RECEIPT_AVAILABILITY_NOT_UPSTREAM_EVENT_TIME',
            'upstream_timestamp_verified': window.get('upstream_timestamp_verified') is True,
            'xg_verification_meaning': 'BILATERAL_COUNTERS_COHERENT_IN_VERIFIED_OBSERVATION_WINDOW',
            'score_label_source': final['score_source'],
            'score_label_available_at': final['score_verified_at'],
            'corners_label_available_at': final.get('corners_verified_at') if corners is not None else None}}
    valid, errors = validate_rows([row_out])
    if not valid:
        return None, [reason for error in errors for reason in error['reasons']], corner_reason
    return valid[0], [], corner_reason


def export_dataset(db, output):
    """Read a stable SQLite transaction, write sanitized JSONL and return audit."""
    db, output = Path(db).resolve(), Path(output).resolve()
    if db == output:
        raise ValueError('OUTPUT_CANNOT_REPLACE_INPUT_DATABASE')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + '.tmp')
    if temporary == db:
        raise ValueError('TEMPORARY_OUTPUT_CANNOT_REPLACE_DATABASE')
    reasons, fixture_reasons, corner_exclusions = Counter(), defaultdict(set), Counter()
    seen_fixtures, included_fixtures, with_xg, with_corners = set(), set(), set(), set()
    included_rows = total = xg_rows = corner_rows = 0
    digest = hashlib.sha256()
    conn = sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'fixture', 'snapshot'} <= tables:
            raise ValueError('REQUIRED_OBSERVATION_TABLES_MISSING')
        snapshot_columns = _columns(conn, 'snapshot')
        final_columns = _columns(conn, 'final_verification') if 'final_verification' in tables else set()
        has_provenance = 'provenance_json' in snapshot_columns
        has_observations = 'observation_v3' in tables
        fixtures = conn.execute('SELECT id,raw_json FROM fixture ORDER BY id')
        with temporary.open('w', encoding='utf-8', newline='\n') as handle:
            for fixture_record in fixtures:
                fid = fixture_record['id']
                fixture = _object(fixture_record['raw_json'])
                snapshots = conn.execute('SELECT * FROM snapshot WHERE fixture_id=? ORDER BY id', (fid,)).fetchall()
                if not snapshots:
                    continue
                seen_fixtures.add(fid)
                final_record = (conn.execute('SELECT * FROM final_verification WHERE fixture_id=?', (fid,)).fetchone()
                                if final_columns else None)
                final = dict(final_record) if final_record else {}
                final_reasons = _final(final, fixture)
                prefix, source_errors = [], {}
                for raw in snapshots:
                    total += 1
                    row = _snapshot(dict(raw))
                    prefix.append(row)  # Original capture order, never minute-sorted.
                    identity, origin, id_reasons = _identity(fid, fixture, row['provenance'])
                    observation = None
                    if has_observations and isinstance(row.get('observation_id'), (int, str)):
                        ref = conn.execute('SELECT id,fixture_id,endpoint,received_at FROM observation_v3 WHERE id=?',
                                           (row['observation_id'],)).fetchone()
                        observation = dict(ref) if ref else None
                    source = _source_reasons(row, observation)
                    source_errors[row['id']] = source
                    exclusions = list(dict.fromkeys(final_reasons + id_reasons + source))
                    eligible = corner_reason = None
                    if not exclusions:
                        eligible, exclusions, corner_reason = _row_from_prefix(
                            row, prefix, identity, origin, final, source_errors)
                    if exclusions:
                        reasons.update(set(exclusions))
                        for reason in exclusions:
                            fixture_reasons[reason].add(fid)
                        continue
                    line = json.dumps(eligible, sort_keys=True, ensure_ascii=False, allow_nan=False) + '\n'
                    handle.write(line)
                    digest.update(line.encode('utf-8'))
                    included_rows += 1
                    included_fixtures.add(fid)
                    if eligible['xg_verified']:
                        xg_rows += 1
                        with_xg.add(fid)
                    if eligible['targets']['corners_remaining'] is not None:
                        corner_rows += 1
                        with_corners.add(fid)
                    elif corner_reason:
                        corner_exclusions[corner_reason] += 1
        conn.rollback()
        os.replace(temporary, output)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    finally:
        conn.close()
    return {'export_version': EXPORT_VERSION, 'dataset_schema': DATA_SCHEMA,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'status': 'EXPORTED_UNVALIDATED_TRAINING_DATA' if included_rows else 'NO_ELIGIBLE_V3_ROWS',
        'input_open_mode': 'SQLITE_READ_ONLY_QUERY_ONLY', 'database_modified': False,
        'source_schema': {'snapshot_provenance_present': has_provenance,
                          'source_observations_present': has_observations,
                          'final_verification_present': bool(final_columns)},
        'input_rows': total, 'included_rows': included_rows, 'excluded_rows': total - included_rows,
        'input_unique_fixtures': len(seen_fixtures), 'included_unique_fixtures': len(included_fixtures),
        'with_xg_rows': xg_rows, 'with_xg_unique_fixtures': len(with_xg),
        'with_corners_label_rows': corner_rows, 'with_corners_label_unique_fixtures': len(with_corners),
        'rejection_counts': dict(sorted(reasons.items())),
        'rejected_fixture_counts': {k: len(v) for k, v in sorted(fixture_reasons.items())},
        'corner_label_exclusions': dict(sorted(corner_exclusions.items())),
        'dataset_sha256': digest.hexdigest(), 'prospective_validated': False,
        'official_signals': False, 'legacy_data_certified': False,
        'requirements': {'minimum_captures': 3, 'window_minutes': 5, 'window_tolerance_minutes': 1,
            'phase_session_source_required': True, 'feature_availability_at_or_before_observation': True,
            'final_regulation_label_must_be_verified_after_observation': True,
            'xg_verification_is_observation_quality_not_proven_predictive_value': True},
        'next_step': ('FIT_WITH_CHRONOLOGICAL_FIXTURE_PARTITIONS' if len(included_fixtures) >= 3
                      else 'COLLECT_MORE_VERIFIABLE_COMPLETE_FIXTURES'),
        'sample_size_is_not_validation': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if len({p.resolve() for p in (args.db, args.output, args.report)}) != 3:
        parser.error('Database, dataset and report must be distinct paths.')
    code = 0
    try:
        report = export_dataset(args.db, args.output)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        report = {'export_version': EXPORT_VERSION, 'status': 'EXPORT_FAILED',
                  'error_type': type(exc).__name__, 'reason': str(exc),
                  'database_modified': False, 'official_signals': False}
        code = 2
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({k: report.get(k) for k in ('status', 'input_rows', 'included_rows',
                     'included_unique_fixtures', 'with_xg_rows', 'error_type')}, ensure_ascii=False))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
