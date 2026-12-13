#!/usr/bin/env python3
"""Offline, redacted NEXT 3 audit from one consistent SQLite read snapshot.

No application startup, environment-file parsing, network calls, or writes to
source state. Raw evidence is exported in full; optional dates select event
entry cohorts in Bolivia, never by settlement time.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time as timer
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import uuid
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from elite_next.storage import decode_decision_payload, jd

VERSION = 'NEXT3_OFFLINE_AUDIT_V1_R5_COMPRESSED_DECISIONS'
BOLIVIA = timezone(timedelta(hours=-4), 'America/La_Paz')
TABLES = (
    'fixture', 'snapshot', 'decision', 'decision_payload_archive', 'call_log', 'ai_review', 'ai_attempt',
    'ai_collaboration', 'ai_recheck', 'event_log', 'candidate_result',
    'final_verification', 'next2_scan_trace', 'next22_ai_dispatch',
    'market_observation', 'observation_v3', 'ai_dossier_v3',
    'competition_verification_v3', 'decision_event_v3', 'result_revision_v3',
    'schema_migration_v3',
)
REDACTED = '[REDACTED]'
TOKEN_COUNTS = {'inputtokens', 'outputtokens', 'totaltokens', 'cachedtokens',
                'reasoningtokens', 'maxtokens', 'maxoutputtokens', 'tokencount',
                'tokensaccountedinput', 'tokensaccountedoutput'}
SEMANTIC_KEYS = {'eventkey', 'scopekey', 'cachekey', 'analysiskey', 'partitionkey'}


def now():
    return datetime.now(timezone.utc)


def stamp(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (ValueError, OverflowError):
        return None


def object_value(value):
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def json_text(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def secret_name(name, value=None):
    key = re.sub(r'[^a-z0-9]', '', str(name).lower())
    if key in SEMANTIC_KEYS:
        return False
    if key in TOKEN_COUNTS and isinstance(value, (int, float)) and not isinstance(value, bool):
        return False
    return (key in {'key', 'token', 'auth', 'authorization', 'proxyauthorization', 'password',
            'passwd', 'secret', 'clientsecret', 'apikey', 'xapikey', 'xapisportskey',
            'xrapidapikey', 'openaikey', 'jeopenaikey', 'jeapifootballkey', 'cookie',
            'setcookie', 'credential', 'credentials', 'bearer', 'sig', 'signature'}
            or any(fragment in key for fragment in ('accesstoken', 'refreshtoken',
                        'securitytoken', 'apikey', 'password', 'authorization', 'credential'))
            or key.endswith(('secret', 'signature', 'token')))


class Redactor:
    """Redact credentials while keeping football text and usage counts intact."""
    def __init__(self):
        self.counts = Counter()

    def _url(self, match):
        value = match.group(0)
        try:
            parts = urlsplit(value)
            query = []
            changed = False
            for key, item in parse_qsl(parts.query, keep_blank_values=True):
                if secret_name(key, item):
                    item = REDACTED; changed = True; self.counts['url_parameters'] += 1
                query.append((key, item))
            host = parts.netloc
            if '@' in host:
                host = host.rsplit('@', 1)[1]; changed = True; self.counts['url_credentials'] += 1
            fragment = parts.fragment
            if any(secret_name(k, v) for k, v in parse_qsl(fragment, keep_blank_values=True)):
                fragment = REDACTED; changed = True; self.counts['url_fragments'] += 1
            return urlunsplit((parts.scheme, host, parts.path, urlencode(query), fragment)) if changed else value
        except ValueError:
            return value

    def text(self, value):
        value = re.sub(r'https?://[^\s<>"\']+', self._url, value)
        patterns = (
            (r'\bsk-[A-Za-z0-9_-]{8,}\b', REDACTED),
            (r'(?i)\bBearer\s+[A-Za-z0-9_.~+/=-]+', 'Bearer '+REDACTED),
            (r'(?i)\b((?:api[_ -]?key|x-apisports-key|x-rapidapi-key|authorization|password|access[_ -]?token|refresh[_ -]?token)\s*[:=]\s*)["\']?[^\s,;"\'<>}{]+', r'\1'+REDACTED),
        )
        for pattern, replacement in patterns:
            value, count = re.subn(pattern, replacement, value)
            self.counts['text_credentials'] += count
        return value

    def value(self, value, depth=0):
        if depth > 80:
            self.counts['depth_limit'] += 1
            return '[REDACTED_DEPTH_LIMIT]'
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if secret_name(key, item):
                    result[str(key)] = REDACTED; self.counts['credential_fields'] += 1
                else:
                    result[str(key)] = self.value(item, depth+1)
            return result
        if isinstance(value, (list, tuple)):
            return [self.value(x, depth+1) for x in value]
        if isinstance(value, str):
            # Providers and stored dossiers sometimes embed a second JSON
            # envelope as a string. Redact its fields without flattening safe
            # legitimate analyst text or changing the original string layout.
            if value.lstrip().startswith(('{', '[')):
                try:
                    parsed = json.loads(value)
                    clean = self.value(parsed, depth+1)
                    return value if clean == parsed else json_text(clean)
                except (ValueError, TypeError, RecursionError):
                    pass
            return self.text(value)
        if isinstance(value, float) and not math.isfinite(value):
            self.counts['nonfinite_numbers'] += 1
            return None
        if isinstance(value, bytes):
            self.counts['uninterpreted_blobs'] += 1
            return {'not_exported': 'BINARY_PAYLOAD', 'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
        return value

    def row(self, record):
        result, changed = {}, []
        for key, value in dict(record).items():
            if secret_name(key, value):
                result[key] = REDACTED; self.counts['credential_fields'] += 1; changed.append(key); continue
            if key == 'compressed_rows' and isinstance(value, bytes):
                try:
                    decoder = zlib.decompressobj()
                    plain = decoder.decompress(value, 16*1024*1024)
                    if decoder.unconsumed_tail or not decoder.eof:
                        raise ValueError('Compressed trace too large or incomplete')
                    parsed = json.loads(plain)
                    result[key] = {'encoding': 'DECOMPRESSED_JSON', 'rows': self.value(parsed)}
                    continue
                except (ValueError, zlib.error, UnicodeError):
                    self.counts['unreadable_compressed_rows'] += 1
            if key.endswith('_json') and isinstance(value, str):
                try:
                    parsed = json.loads(value)
                    clean = self.value(parsed)
                    # Keep the exact original dossier string when redaction is
                    # unnecessary, so its stored content_hash remains checkable.
                    result[key] = value if clean == parsed else json_text(clean)
                except (ValueError, TypeError, RecursionError):
                    self.counts['malformed_json_columns'] += 1
                    result[key] = self.text(value)
            else:
                result[key] = self.value(value)
            if result[key] != value:
                changed.append(key)
        if changed:
            result['_audit_export'] = {'changed_columns': changed,
                'reason': 'CREDENTIAL_REDACTION_OR_SAFE_NORMALIZATION',
                'stored_hashes_refer_to_original_content': True}
        return result


def cohort_bounds(date_from=None, date_to=None):
    def boundary(value, end=False):
        if value is None:
            return None
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('Las fechas deben tener formato YYYY-MM-DD.')
        day = date.fromisoformat(value) + (timedelta(days=1) if end else timedelta())
        return datetime.combine(day, time.min, BOLIVIA).astimezone(timezone.utc)
    start, end = boundary(date_from), boundary(date_to, True)
    if start and end and start >= end:
        raise ValueError('La fecha inicial debe ser anterior o igual a la final.')
    return {'basis': 'ENTRY_TIME_NOT_SETTLEMENT_TIME', 'timezone': 'America/La_Paz',
        'utc_offset': '-04:00', 'date_from_inclusive': date_from, 'date_to_inclusive': date_to,
        'utc_start_inclusive': start.isoformat() if start else None,
        'utc_end_exclusive': end.isoformat() if end else None,
        'raw_jsonl_scope': 'FULL_RETAINED_SNAPSHOT_UNFILTERED',
        'event_cohort_scope': 'ENTRY_TIMESTAMPS_WITHIN_OPTIONAL_BOLIVIA_DATES'}


def in_cohort(value, cohort):
    when = stamp(value)
    if when is None:
        return False
    start, end = stamp(cohort['utc_start_inclusive']), stamp(cohort['utc_end_exclusive'])
    return (start is None or when >= start) and (end is None or when < end)


def tables_in(connection):
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def rows(connection, table):
    if table not in TABLES:
        raise ValueError('Table is not in the export whitelist')
    if table not in tables_in(connection):
        return iter(())
    if table == 'decision':
        def decoded_rows():
            for row in connection.execute('SELECT * FROM decision'):
                item=dict(row)
                item['payload_json']=jd(decode_decision_payload(connection,row))
                yield item
        return decoded_rows()
    if table == 'decision_payload_archive':
        def archive_rows():
            for row in connection.execute('SELECT * FROM decision_payload_archive'):
                item=dict(row);blob=item.get('payload_zlib') or b''
                item['payload_zlib']={'binary_bytes':len(blob),
                    'binary_sha256':hashlib.sha256(blob).hexdigest() if blob else None,
                    'raw_payload_sha256':item.get('sha256')}
                yield item
        return archive_rows()
    return (dict(row) for row in connection.execute('SELECT * FROM '+table))


def consistent_snapshot(source, target):
    started = now()
    with sqlite3.connect(source.as_uri()+'?mode=ro', uri=True, timeout=20) as original:
        original.execute('PRAGMA query_only=ON')
        original.execute('BEGIN')
        names = tables_in(original)
        established = now()
        counts = {table: original.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]
                  for table in TABLES if table in names}
        with sqlite3.connect(target) as copied:
            original.backup(copied, pages=256)
            integrity = [r[0] for r in copied.execute('PRAGMA integrity_check')]
            after = {table: copied.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in counts}
        original.rollback()
    if integrity != ['ok'] or counts != after:
        raise ValueError('La copia SQLite no superó integridad o recuentos.')
    return {'method': 'SQLITE_BACKUP_FROM_READ_ONLY_TRANSACTION',
        'read_snapshot_established_between_utc': [started.isoformat(), established.isoformat()],
        'backup_completed_at_utc': now().isoformat(), 'integrity_check': 'ok',
        'table_counts': counts, 'unlisted_tables_not_exported': sorted(names-set(TABLES)-{'sqlite_sequence'}),
        'snapshot_sha256': digest(target), 'source_open_mode': 'ro',
        'source_migrations_applied': False, 'sqlite_file_included_in_deliverable': False}


def artifact_summary(path):
    from elite_next.learned_models import validate_artifact
    captured = now().isoformat()
    result = {'file_name': path.name, 'captured_at_utc': captured,
        'transaction_scope': 'SEPARATE_FILE_CAPTURE_NOT_SQLITE_SNAPSHOT',
        'file_present': path.is_file(), 'artifact_valid': False, 'calibration_fitted': False,
        'promoted': False, 'prospective_validated': False, 'loaded_by_running_engine': 'NOT_OBSERVED'}
    if not path.is_file():
        return {**result, 'status': 'NOT_FOUND'}
    if path.stat().st_size > 8*1024*1024:
        return {**result, 'status': 'FILE_EXCEEDS_JSON_ARTIFACT_LIMIT'}
    try:
        raw = path.read_bytes(); result['file_sha256'] = hashlib.sha256(raw).hexdigest()
        artifact = json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return {**result, 'status': 'UNREADABLE_OR_MALFORMED_JSON'}
    if not validate_artifact(artifact):
        return {**result, 'status': 'INVALID_ARTIFACT_SCHEMA_HASH_OR_VALUES'}
    branches = [{'head': head, 'branch': branch, 'status': model.get('status'),
                 'calibrator': model.get('calibrator'), 'training_scope': model.get('training_scope'),
                 'test': model.get('test')} for head, values in artifact.get('heads', {}).items()
                for branch, model in values.items()]
    fitted = [x for x in branches if x['status']=='FITTED_OFFLINE_UNVALIDATED']
    return {**result, 'status': 'VALID_OFFLINE_ARTIFACT' if fitted else 'VALID_WITHOUT_FITTED_HEADS',
        'artifact_valid': True, 'artifact_id': artifact.get('artifact_id'),
        'model_version': artifact.get('model_version'), 'schema': artifact.get('schema'),
        'feature_version': artifact.get('feature_version'), 'horizon': artifact.get('horizon'),
        'training_scope': artifact.get('training_scope'), 'created_at': artifact.get('created_at'),
        'artifact_available_after': artifact.get('artifact_available_after'),
        'split': artifact.get('split'), 'heads': branches,
        'calibration_fitted': any(object_value(x['calibrator']).get('fitted') is True for x in fitted)}


def identity(entry, fixture_index):
    context = object_value(entry.get('competition_context'))
    fixture = object_value(entry.get('fixture'))
    league = object_value(fixture.get('league'))
    lid = context.get('league_id', context.get('competition_id', fixture.get('league_id', league.get('id'))))
    season = context.get('season', fixture.get('season', league.get('season')))
    origin = 'FROZEN_ENTRY'
    if lid is None or season is None:
        current = fixture_index.get(entry.get('fixture_id')) or {}
        stable = object_value(current.get('league'))
        lid = lid if lid is not None else stable.get('id')
        season = season if season is not None else stable.get('season')
        origin = 'STABLE_COMPETITION_ID_FROM_RETAINED_FIXTURE_NOT_DYNAMIC_FEATURES'
    return lid, season, origin


def event_samples(connection, cohort, fixture_index, redactor, output, files):
    reports = {}
    for table in ('decision_event_v3', 'candidate_result'):
        selected, invalid_time, totals, seen, closed_seen = 0, 0, Counter(), set(), set()
        groups = {}
        cohort_file = output/'cohort'/f'{table}.jsonl';cohort_file.parent.mkdir(exist_ok=True)
        with cohort_file.open('x', encoding='utf8') as writer:
            for row in rows(connection, table):
                if stamp(row.get('entry_at')) is None:
                    invalid_time += 1;continue
                if not in_cohort(row.get('entry_at'), cohort):
                    continue
                writer.write(json_text(redactor.row(row))+'\n');selected += 1
                entry = object_value(row.get('entry_json' if table=='decision_event_v3' else 'frozen_json'))
                entry = {**entry, 'fixture_id': row.get('fixture_id')}
                contract, outcome = object_value(entry.get('event_contract')), object_value(row.get('outcome_json'))
                brain, status = row.get('brain'), row.get('status')
                event = row.get('event_type') or contract.get('event_type') or ('UNDER_LINE_LEGACY' if brain=='FT' else str(brain)+'_OVER_LEGACY')
                horizon = row.get('horizon') or contract.get('horizon') or 'LEGACY_HORIZON_NOT_LOGGED'
                model = entry.get('model_version') or object_value(entry.get('forecast')).get('model_version') or 'MODEL_VERSION_NOT_LOGGED'
                validation = object_value(entry.get('model_validation'))
                lid, season, id_origin = identity(entry, fixture_index)
                target = ('ADDITIONAL_GOALS=0' if event=='NO_MORE_GOALS' else
                          'ADDITIONAL_EVENTS>='+str(contract['additional_events_required']) if contract.get('additional_events_required') is not None else
                          'ADDITIONAL_GOALS<='+str(contract['maximum_additional_goals']) if contract.get('maximum_additional_goals') is not None else
                          str(entry.get('selection', row.get('selection')))+'_'+str(entry.get('line', row.get('line'))))
                mode = entry.get('mode', row.get('mode')) or 'MODE_NOT_LOGGED'
                selector = contract.get('line_policy_version') or entry.get('selector_version') or 'SELECTOR_NOT_LOGGED'
                key = (mode, brain, event, horizon, selector, target, model, validation.get('artifact_id'), lid, season)
                if key not in groups:
                    groups[key] = {'mode': mode, 'brain': brain, 'event_type': event, 'horizon': horizon,
                        'selector_version': selector, 'target_definition': target, 'model_version': model,
                        'artifact_id': validation.get('artifact_id'), 'league_id': lid, 'season': season,
                        'events': 0, 'status_counts': Counter(), 'entry_identity_sources': Counter(),
                        '_fixtures': set(), '_closed': set(), 'verified_closed_events': 0,
                        'status_closed_but_evidence_unverified': 0, 'predictive_validation': 'NOT_ESTABLISHED_BY_EXPORT'}
                group = groups[key];group['events'] += 1;group['status_counts'][str(status)] += 1
                group['entry_identity_sources'][id_origin] += 1
                fid = row.get('fixture_id');group['_fixtures'].add(fid);seen.add(fid);totals[str(status)] += 1
                if table=='decision_event_v3':
                    score = object_value(outcome.get('final_score'))
                    verified = (status in ('WON', 'LOST') and outcome.get('status')==status
                        and all(type(score.get(side)) is int and score[side]>=0 for side in ('home', 'away'))
                        and stamp(outcome.get('verified_at') or row.get('settled_at')) is not None
                        and bool(outcome.get('source')) and outcome.get('horizon')==horizon)
                    if brain=='CORNERS':
                        verified = verified and type(outcome.get('final_corners')) is int and outcome['final_corners']>=0
                else:
                    verified = (status in ('WON','LOST') and stamp(row.get('final_verified_at')) is not None
                        and bool(row.get('settlement_source')) and all(type(row.get('final_'+side)) is int for side in ('home','away')))
                    if brain=='CORNERS':verified = verified and type(row.get('final_corners')) is int
                if verified:
                    group['verified_closed_events'] += 1;group['_closed'].add(fid);closed_seen.add(fid)
                elif status in ('WON','LOST'):
                    group['status_closed_but_evidence_unverified'] += 1
        files.append(cohort_file)
        for group in groups.values():
            group['independent_fixtures'] = len(group.pop('_fixtures'))
            group['verified_closed_independent_fixtures'] = len(group.pop('_closed'))
        reports[table] = {'source_present': table in tables_in(connection), 'cohort_events': selected,
            'independent_fixtures': len(seen), 'verified_closed_independent_fixtures': len(closed_seen),
            'status_counts': totals, 'invalid_entry_timestamp_rows_excluded': invalid_time,
            'groups': list(groups.values()), 'overall_hit_rate': None,
            'group_fixture_counts_are_not_additive': True,
            'note': 'Contracts, models, modes, horizons, selectors and competition seasons remain separate.'}
    return reports


def latest_analyses(connection):
    if 'decision' not in tables_in(connection):
        return {}, {'status': 'DECISION_TABLE_NOT_PRESENT'}
    found = connection.execute('SELECT d.id,d.fixture_id,d.decided_at,d.payload_json FROM decision d '
        'JOIN (SELECT fixture_id,MAX(id) last_id FROM decision GROUP BY fixture_id) x ON d.id=x.last_id')
    result, malformed = {}, 0
    for row in found:
        payload = decode_decision_payload(connection,row)
        if not payload:
            malformed += 1;continue
        result[row['fixture_id']] = {**payload, 'recorded_decision_at': row['decided_at']}
    return result, {'status': 'LATEST_RECORDED_PER_FIXTURE', 'fixtures': len(result), 'malformed_payloads': malformed}


def operations(connection, analyses, cutoff):
    global_blocks, brain_blocks, master_blocks = Counter(), {b: Counter() for b in ('GOLES','FT','CORNERS')}, Counter()
    ages, fresh = [], 0
    for analysis in analyses.values():
        q = object_value(analysis.get('quality'))
        global_blocks.update(str(x) for x in q.get('global_problems', []))
        master_blocks.update(str(x) for x in object_value(analysis.get('master')).get('reason_codes', []))
        for brain in brain_blocks:
            desk = object_value(object_value(analysis.get('brains')).get(brain))
            if desk.get('state')!='CANDIDATE' and desk.get('reason'):
                brain_blocks[brain][str(desk['reason'])] += 1
            health = object_value(object_value(q.get('per_brain')).get(brain))
            brain_blocks[brain].update(str(x) for x in health.get('problems', []))
        when = stamp(analysis.get('recorded_decision_at'))
        if when:
            age = (cutoff-when).total_seconds();ages.append(age)
            fresh += int(0<=age<=210)
    providers, daily = {}, {}
    for row in rows(connection, 'call_log'):
        provider, status = str(row.get('provider')), str(row.get('status'))
        when = stamp(row.get('called_at'))
        if provider not in providers:
            providers[provider] = {'requests_recorded': 0, 'status_counts': Counter(),
                'latest_request_at': None, 'latest_success_at': None, 'state': 'RECORDED_HISTORY_NOT_CONNECTION_TEST'}
        p = providers[provider];p['requests_recorded'] += 1;p['status_counts'][status] += 1
        if when:
            iso = when.isoformat()
            p['latest_request_at'] = max(p['latest_request_at'], iso) if p['latest_request_at'] else iso
            if status=='SUCCESS':p['latest_success_at'] = max(p['latest_success_at'], iso) if p['latest_success_at'] else iso
            day = when.date().isoformat();key=(day,provider)
            if key not in daily:daily[key] = {'day_utc': day, 'provider': provider, 'requests': 0, 'status_counts': Counter()}
            daily[key]['requests'] += 1;daily[key]['status_counts'][status] += 1
    usage = {}
    for row in rows(connection, 'ai_attempt'):
        when=stamp(row.get('created_at'))
        if not when:continue
        day=when.date().isoformat()
        group=usage.setdefault(day, {'day_utc':day,'attempts':0,'outcomes':Counter(),
            'input_tokens':0,'output_tokens':0,'local_estimated_usd':0.0,'not_provider_invoice':True})
        group['attempts']+=1;group['outcomes'][str(row.get('outcome'))]+=1
        for key in ('input_tokens','output_tokens'):
            if type(row.get(key)) is int and row[key]>=0:group[key]+=row[key]
        cost=row.get('spent_estimated_usd')
        if isinstance(cost,(int,float)) and not isinstance(cost,bool) and math.isfinite(cost) and cost>=0:
            group['local_estimated_usd']+=cost
    dispatch=Counter(str(x.get('reason')) for x in rows(connection,'next22_ai_dispatch'))
    verification=Counter()
    for row in rows(connection,'competition_verification_v3'):
        verification[str(object_value(row.get('state_json')).get('status','UNKNOWN'))]+=1
    next_reset=(cutoff+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
    return {'status':'OFFLINE_RECONSTRUCTION_FROM_RECORDED_EVIDENCE',
        'running_worker_state':'NOT_OBSERVED','provider_connectivity':'NOT_TESTED',
        'latest_analyses_scope':'LATEST_RECORDED_ANALYSIS_PER_FIXTURE_NOT_A_LIVE_POLL',
        'latest_analyses_count':len(analyses),'analyses_recorded_within_210_seconds':fresh,
        'minimum_recorded_analysis_age_seconds':min(ages) if ages else None,
        'recorded_global_block_reasons':global_blocks,'recorded_per_brain_block_reasons':brain_blocks,
        'recorded_master_block_reasons':master_blocks,'recorded_ai_dispatch_reasons':dispatch,
        'providers':providers,'calls_by_utc_day':list(daily.values()),'ai_usage_by_utc_day':list(usage.values()),
        'competition_verification_states':verification,
        'budget_clock':{'boundary':'UTC','cutoff_day_utc':cutoff.date().isoformat(),
            'next_reset_utc':next_reset.isoformat(),'next_reset_bolivia':next_reset.astimezone(BOLIVIA).isoformat(),
            'local_config_limits':'NOT_READ_NO_ENV_FILE_ACCESS',
            'empty_log_means':'NO_RECORDED_EVIDENCE_NOT_HEALTHY_OR_UNLIMITED'},
        'zero_conflicts_does_not_prove_current_health':True}


def coverage_from_snapshot(derived_path, source_connection, analyses, cutoff):
    from elite_next.storage import Store
    from elite_next.coverage_observed import summary
    from elite_next.competition_registry import verify_league_response
    class AuditStore(Store):
        def fixtures(self):
            with self.conn() as connection:
                data=connection.execute('SELECT id,raw_json FROM fixture ORDER BY id').fetchall()
            return [f for row in data if (f:=object_value(row['raw_json'])) and
                    object_value(f.get('fixture')).get('id') is not None]
    store=AuditStore(derived_path)
    catalog_path=ROOT/'coverage_catalog.json'
    raw=catalog_path.read_bytes();catalog=object_value(raw.decode('utf8'))
    fixtures=store.fixtures();by_scope={}
    for f in fixtures:
        league=object_value(f.get('league'));by_scope[(league.get('id'),league.get('season'))]=f
    proofs=0
    for observation in rows(source_connection,'observation_v3'):
        if observation.get('endpoint')!='leagues':continue
        try:payload=json.loads(observation.get('payload_json') or 'null')
        except (ValueError,TypeError):continue
        if isinstance(payload,dict):payload=payload.get('response')
        if not isinstance(payload,list) or stamp(observation.get('received_at')) is None:continue
        for item in payload:
            if not isinstance(item,dict):continue
            lid=object_value(item.get('league')).get('id')
            for season in item.get('seasons') or []:
                if not isinstance(season,dict):continue
                f=by_scope.get((lid,season.get('year')))
                if not f:continue
                record=verify_league_response(f,[item],catalog=catalog,now_at=observation['received_at'])
                if not record:continue
                old=catalog.get(str(lid)) or {}
                merged=dict(old or record)
                merged['provider_verifications']={**(old.get('provider_verifications') or {}),**record['provider_verifications']}
                if not old or old.get('source')=='API_FOOTBALL_LEAGUES_ID_VERIFIED':
                    merged['seasons']=sorted(int(x) for x in merged['provider_verifications'])
                catalog[str(lid)]=merged;proofs+=1
    validation={fid:{brain:object_value(value).get('model_validation') or
                    object_value(object_value(value).get('forecast')).get('model_validation') or {}
                    for brain,value in object_value(a.get('brains')).items()}
                for fid,a in analyses.items()}
    output=summary(store,now_at=cutoff,model_validation=validation,catalog=catalog)
    return {'status':'DERIVED_FROM_CONSISTENT_SNAPSHOT',
        'scope':'ALL_RETAINED_FIXTURES_NOT_DATE_FILTERED_NOT_RANDOM_LEAGUE_SAMPLE',
        'registry_fixture_limit_removed_for_export':True,'as_of_utc':cutoff.isoformat(),
        'model_validation_source':'LATEST_RECORDED_FORECAST_NOT_LIVE_ENGINE_STATE',
        'public_catalog':{'file_name':catalog_path.name,'sha256':hashlib.sha256(raw).hexdigest(),
            'scope':'STATIC_APPLICATION_REFERENCE_CAPTURE_NOT_SQLITE_TRANSACTION'},
        'provider_proofs_recovered_from_observation_v3':proofs,
        'runtime_json_cache_loaded':False,'competitions':output}


def write_json(path,value,redactor,files):
    with path.open('x',encoding='utf8') as handle:
        json.dump(redactor.value(value),handle,ensure_ascii=False,indent=2,allow_nan=False)
        handle.write('\n')
    files.append(path)


def export_audit(db, output, *, date_from=None, date_to=None, make_zip=False, model_artifact=None):
    started, monotonic=now(),timer.monotonic()
    cohort=cohort_bounds(date_from,date_to)
    source=Path(db).expanduser().resolve(strict=True)
    if not source.is_file():raise ValueError('Se requiere un archivo SQLite existente.')
    # Validate read-only SQLite before creating any user-facing output directory.
    with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as check:
        check.execute('PRAGMA query_only=ON');check.execute('SELECT name FROM sqlite_master LIMIT 1').fetchone()
    base=Path(output).expanduser().resolve();base.mkdir(parents=True,exist_ok=True)
    folder=base/('INFORME_NEXT3_'+started.strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8])
    folder.mkdir(exist_ok=False);(folder/'tables').mkdir()
    files=[];redactor=Redactor();warnings=[]
    try:
        with tempfile.TemporaryDirectory(prefix='jhonny_next3_audit_') as temp:
            snapshot=Path(temp)/'source_snapshot.sqlite'
            snapshot_meta=consistent_snapshot(source,snapshot)
            cutoff=stamp(snapshot_meta['read_snapshot_established_between_utc'][1])
            with sqlite3.connect(snapshot) as connection:
                connection.row_factory=sqlite3.Row;connection.execute('PRAGMA query_only=ON')
                inventory=[]
                for table in TABLES:
                    destination=folder/'tables'/f'{table}.jsonl';count=0
                    with destination.open('x',encoding='utf8') as handle:
                        for row in rows(connection,table):
                            handle.write(json_text(redactor.row(row))+'\n');count+=1
                    files.append(destination)
                    inventory.append({'table':table,'source_state':'PRESENT' if table in snapshot_meta['table_counts'] else 'NOT_PRESENT_IN_SOURCE',
                        'source_snapshot_rows':snapshot_meta['table_counts'].get(table),
                        'exported_rows':count,'file':'tables/'+destination.name,'scope':'FULL_RETAINED_SNAPSHOT'})
                fixture_index={row['id']:object_value(row['raw_json']) for row in rows(connection,'fixture')}
                analyses,analysis_meta=latest_analyses(connection)
                samples=event_samples(connection,cohort,fixture_index,redactor,folder,files)
                operational=operations(connection,analyses,cutoff)
                derived=Path(temp)/'derived_migrated.sqlite'
                with sqlite3.connect(derived) as helper:connection.backup(helper)
                try:coverage=coverage_from_snapshot(derived,connection,analyses,cutoff)
                except Exception as error:
                    coverage={'status':'DERIVATION_UNAVAILABLE','exception_type':type(error).__name__,
                        'raw_evidence_preserved':True,'competitions':[]}
                    warnings.append('COVERAGE_DERIVATION_UNAVAILABLE_REVIEW_RAW_TABLES')
            artifact=artifact_summary(Path(model_artifact).expanduser().resolve() if model_artifact else ROOT/'models/probabilistic_model.json')
            write_json(folder/'model_artifact_summary.json',artifact,redactor,files)
            write_json(folder/'coverage_by_competition.json',coverage,redactor,files)
        finished=now()
        report={'schema_version':VERSION,'created_at_utc':finished.isoformat(),
            'created_at_bolivia':finished.astimezone(BOLIVIA).isoformat(),
            'export_started_at_utc':started.isoformat(),'duration_seconds':round(timer.monotonic()-monotonic,3),
            'source_database_name':source.name,'snapshot':snapshot_meta,'cohort':cohort,
            'tables':inventory,'operational':operational,'recorded_analyses':analysis_meta,
            'model_artifact':artifact,'event_samples_v3':samples['decision_event_v3'],
            'legacy_samples_separate':samples['candidate_result'],'coverage':coverage,
            'policy':{'prices_required':False,'official_signal_authorization':'NOT_GRANTED_BY_EXPORT',
                'legacy_prices': 'PRESERVED_ONLY_IN_LEGACY_RAW_TABLES',
                'independence_unit':'DISTINCT_FIXTURE_WITHIN_EXPLICIT_EVENT_MODEL_COMPETITION_COHORT',
                'future_outcomes_not_used_to_rewrite_entries':True},
            'redaction':{'credential_field_and_string_patterns_enabled':True,
                'raw_json_string_preserved_when_unchanged':True,
                'redacted_rows_mark_hashes_as_original':True,'counts':dict(redactor.counts)},
            'warnings':warnings,'limits':[
                'El informe es una lectura offline; no comprueba conectividad ni confirma el estado del proceso actual.',
                'Los JSONL contienen la evidencia retenida completa. Las fechas filtran cohortes por entrada, no los archivos crudos.',
                'Cero errores registrados o cero muestras no demuestran ausencia de problemas.',
                'La cobertura observada describe esta muestra, sin garantía para toda una liga.',
                'Las muestras del mismo partido comparten información; no se suman como partidos independientes.',
                'FT sin más goles, UNDER secundario, versiones y legacy se mantienen separados.',
                'Un artefacto ajustado offline o un número de resultados no autoriza promoción prospectiva.',
                'Los hashes guardados de expedientes pertenecen al original; una redacción se marca en su fila.',
                'No se incluye la base SQLite, configuración local, claves, dependencias ni archivos ZIP previos.'],
            'files':[{'file':str(path.relative_to(folder)).replace('\\','/'),'bytes':path.stat().st_size,'sha256':digest(path)} for path in files]}
        write_json(folder/'report.json',report,redactor,files)
        leeme=folder/'LEEME.txt'
        with leeme.open('x',encoding='utf8') as handle:
            handle.write('JHONNY ELITE NEXT 3 — INFORME OFFLINE\n\n'
                'Abra report.json para el resumen operativo, muestras, modelos y bloqueos.\n'
                'coverage_by_competition.json contiene la matriz por ID de liga y temporada.\n'
                'model_artifact_summary.json distingue archivo presente, JSON válido, modelo ajustado y calibrador.\n\n'
                'COHORTE: fecha de entrada en America/La_Paz (UTC-04:00).\n'
                f'Desde: {date_from or "todo el histórico"}; hasta inclusiva: {date_to or "sin fecha final"}.\n'
                f'UTC inicial: {cohort["utc_start_inclusive"] or "sin límite"}; UTC final exclusiva: {cohort["utc_end_exclusive"] or "sin límite"}.\n'
                'cohort/ contiene únicamente las entradas incluidas. Sus cierres pueden ser posteriores a la fecha final.\n'
                'tables/ conserva TODAS las filas retenidas de las tablas permitidas en el mismo corte SQLite.\n'
                'Cada JSONL contiene una fila por línea. Las columnas *_json conservan su texto original si no necesitan redacción.\n'
                'La evidencia original de AI se puede comparar con content_hash cuando no hay marca de redacción.\n'
                'Una fila marcada _audit_export fue normalizada o redactada; su hash almacenado sigue identificando al original.\n\n'
                'CONSISTENCIA: origen abierto en lectura; backup SQLite con transacción consistente, incluyendo WAL.\n'
                'Las migraciones auxiliares se aplican sólo a una segunda copia temporal, destruida al terminar.\n'
                'El catálogo público y el artefacto JSON son referencias externas identificadas por hash y alcance.\n'
                'No se incluyeron .env, SQLite, claves, venv ni ZIP anteriores.\n'
                'Las tablas de cuotas antiguas se conservan como evidencia LEGACY; el sistema V3 funciona sin cuotas.\n\n'
                'INTERPRETACIÓN: los presupuestos cuentan días UTC; las cohortes de resultados usan Bolivia.\n'
                'Las estadísticas de contratos distintos no se mezclan en una tasa global.\n'
                'Sin registros no significa sin alertas. El informe no hace llamadas remotas ni publica señales.\n'
                'Conserve el historial local. Para revisión, comparta el ZIP generado o esta carpeta completa.\n')
        files.append(leeme)
        archive=None
        if make_zip:
            archive=base/(folder.name+'.zip')
            with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as package:
                for path in files:package.write(path,str(Path(folder.name)/path.relative_to(folder)))
        return {'report_directory':str(folder),'report':str(folder/'report.json'),
            'zip_file':str(archive) if archive else None,'warnings':warnings,
            'tables_exported':len(inventory),'source_modified':False}
    except Exception as error:
        with (folder/'INCOMPLETE.json').open('x',encoding='utf8') as handle:
            json.dump({'status':'INCOMPLETE','exception_type':type(error).__name__,
                       'source_opened_read_only':True},handle,ensure_ascii=False)
        raise


def main(argv=None):
    parser=argparse.ArgumentParser(description='Informe offline NEXT 3 sin modificar el SQLite de origen.')
    parser.add_argument('--db',required=True,type=Path,help='Archivo SQLite existente, abierto sólo para lectura.')
    parser.add_argument('--output',type=Path,default=ROOT/'REPORTES_NEXT3',help='Carpeta padre; siempre se crea una subcarpeta nueva.')
    parser.add_argument('--date-from',help='Primera fecha de entrada en Bolivia, YYYY-MM-DD.')
    parser.add_argument('--date-to',help='Última fecha de entrada inclusiva en Bolivia, YYYY-MM-DD.')
    parser.add_argument('--model-artifact',type=Path,help='Artefacto JSON específico; no carga configuración ni ejecuta modelos.')
    parser.add_argument('--zip',action='store_true',help='Crear también ZIP sólo con los archivos de este informe.')
    args=parser.parse_args(argv)
    try:
        result=export_audit(args.db,args.output,date_from=args.date_from,date_to=args.date_to,
                           make_zip=args.zip,model_artifact=args.model_artifact)
    except (OSError,ValueError,sqlite3.Error) as error:
        parser.exit(1,'No se pudo completar el informe ('+type(error).__name__+'). Revise ruta, fechas e integridad de SQLite.\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
