#!/usr/bin/env python3
"""R5.3 read-only calibration workflow for GOLES and CORNERS.

Exports only verified as-of observations from SQLite, fits chronological
fixture-disjoint shadow candidates, and refuses to save a candidate unless
both markets have adequate held-out fixture support and beat the same-state
constant reference on Brier and log loss. Nothing is connected to production.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from elite_next.learned_models import train, validate_rows, save_artifact, artifact_hash
from tools.export_training_v3 import export_dataset

VERSION = 'R5.3-GOALS-CORNERS-CALIBRATION-SHADOW-1.0'
MIN_GOAL_FIXTURES = 40
MIN_CORNER_FIXTURES = 25
MIN_TEST_FIXTURES = 20
MIN_CALIBRATION_FIXTURES = 10


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(text, encoding='utf-8')
    os.replace(temp, path)


def _branch_result(model: dict, head: str, branch: str) -> dict:
    model = model if isinstance(model, dict) else {}
    test = model.get('test') or {}
    metrics = test.get('model') or {}
    reference = test.get('same_states_constant_reference') or {}
    model_fixtures = int(metrics.get('unique_fixtures') or 0)
    reference_fixtures = int(reference.get('unique_fixtures') or 0)
    calibration_fixtures = int((model.get('calibrator') or {}).get('unique_fixtures') or 0)
    brier = metrics.get('brier')
    ref_brier = reference.get('brier')
    log_loss = metrics.get('log_loss')
    ref_log_loss = reference.get('log_loss')
    metrics_valid = all(isinstance(v, (int, float)) for v in (brier, ref_brier, log_loss, ref_log_loss))
    enough = (model.get('status') == 'FITTED_OFFLINE_UNVALIDATED'
              and model_fixtures >= MIN_TEST_FIXTURES
              and reference_fixtures >= MIN_TEST_FIXTURES
              and calibration_fixtures >= MIN_CALIBRATION_FIXTURES
              and metrics_valid)
    beats_reference = bool(enough and brier <= ref_brier and log_loss <= ref_log_loss
                           and (brier < ref_brier or log_loss < ref_log_loss))
    reasons = []
    if model.get('status') != 'FITTED_OFFLINE_UNVALIDATED':
        reasons.append('MODEL_BRANCH_NOT_FITTED_ON_ALL_PARTITIONS')
    if calibration_fixtures < MIN_CALIBRATION_FIXTURES:
        reasons.append('CALIBRATION_FIXTURE_SUPPORT_BELOW_MINIMUM')
    if model_fixtures < MIN_TEST_FIXTURES or reference_fixtures < MIN_TEST_FIXTURES:
        reasons.append('HELD_OUT_TEST_FIXTURE_SUPPORT_BELOW_MINIMUM')
    if not metrics_valid:
        reasons.append('HELD_OUT_METRICS_MISSING')
    if enough and not beats_reference:
        reasons.append('CANDIDATE_DID_NOT_BEAT_CONSTANT_REFERENCE_ON_BOTH_METRICS')
    return {
        'branch': branch,
        'status': model.get('status', 'MISSING'),
        'calibration_fixtures': calibration_fixtures,
        'test_fixtures_model': model_fixtures,
        'test_fixtures_reference': reference_fixtures,
        'test_rows_model': metrics.get('rows'),
        'candidate_brier': brier,
        'reference_brier': ref_brier,
        'candidate_log_loss': log_loss,
        'reference_log_loss': ref_log_loss,
        'brier_interval_95': metrics.get('brier_cluster_interval_95'),
        'log_loss_interval_95': metrics.get('log_loss_cluster_interval_95'),
        'beats_reference': beats_reference,
        'ready_for_shadow_use': beats_reference,
        'reasons': reasons,
    }


def _head_result(artifact: dict, head: str) -> dict:
    branches = ((artifact.get('heads') or {}).get(head) or {})
    base = _branch_result(branches.get('base') or {}, head, 'base')
    with_xg = _branch_result(branches.get('with_xg') or {}, head, 'with_xg')
    return {
        'head': head.upper(),
        'target': ('AT_LEAST_ONE_ADDITIONAL_GOAL' if head == 'goals'
                   else 'AT_LEAST_TWO_ADDITIONAL_CORNERS'),
        'training_fixtures': ((artifact.get('split') or {}).get('parts') or {}).get('train', {}).get('unique_fixtures'),
        'base': base,
        'with_xg': with_xg,
        'ready_for_shadow_artifact': base['ready_for_shadow_use'],
        'production_effect': 'NONE',
    }


def _markdown(report: dict) -> str:
    lines = [
        '# JHONNY ELITE R5.3 - GOLES / CORNERS calibration shadow', '',
        f"- Generated: `{report['generated_at']}`",
        f"- Status: **{report['status']}**",
        f"- Database modified: **{report['database_modified']}**",
        f"- Production models modified: **{report['production_models_modified']}**",
        f"- Official signals enabled: **{report['official_signals']}**", '',
        '## Data quality', '',
        f"- Exported rows: {report.get('included_rows', 0)}",
        f"- Unique fixtures: {report.get('included_unique_fixtures', 0)}",
        f"- Fixtures with verified corner labels: {report.get('with_corners_label_unique_fixtures', 0)}",
        f"- Fixtures with verified xG: {report.get('with_xg_unique_fixtures', 0)}", '',
        '## Market heads', '',
        '| Head | Test fixtures | Candidate Brier | Reference Brier | Candidate LogLoss | Reference LogLoss | Ready |',
        '|---|---:|---:|---:|---:|---:|---|',
    ]
    for item in report.get('heads', []):
        base = item.get('base') or {}
        lines.append('| {head} | {fixtures} | {brier} | {refb} | {ll} | {refll} | {ready} |'.format(
            head=item['head'], fixtures=base.get('test_fixtures_model'),
            brier=base.get('candidate_brier'), refb=base.get('reference_brier'),
            ll=base.get('candidate_log_loss'), refll=base.get('reference_log_loss'),
            ready='YES' if item.get('ready_for_shadow_artifact') else 'NO'))
    lines += ['', '## Interpretation', '',
        'This is an offline, fixture-disjoint research fit. It is not prospective validation.',
        'The candidate is never copied to `models/probabilistic_model.json` and never changes live probabilities.',
        'A head is ready only when the held-out fixture sample meets the minimum and both Brier and LogLoss beat the same-state constant reference.',
        'Different entries from one fixture are clustered; they are not independent matches.', '',
        '## Exclusions', '', '```json',
        json.dumps(report.get('rejection_counts', {}), ensure_ascii=False, indent=2), '```', '',
        '## Next action', '', report.get('next_action', 'Review the evidence before any change.')]
    return '\n'.join(lines) + '\n'


def run(db_path: Path | None = None, reports_dir: Path | None = None) -> dict:
    db_path = Path(db_path or (ROOT / 'data' / 'next_live.sqlite')).resolve()
    reports_dir = Path(reports_dir or (ROOT / 'reports' / 'calibration_r53')).resolve()
    report = {
        'schema': 'JHONNY_ELITE_R53_CALIBRATION_REPORT_V1',
        'version': VERSION,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'status': 'NOT_RUN',
        'database': db_path.name,
        'database_modified': False,
        'production_models_modified': False,
        'official_signals': False,
        'minimums': {'goal_unique_fixtures': MIN_GOAL_FIXTURES,
                     'corner_label_unique_fixtures': MIN_CORNER_FIXTURES,
                     'held_out_test_fixtures_per_head': MIN_TEST_FIXTURES,
                     'calibration_fixtures_per_head': MIN_CALIBRATION_FIXTURES},
        'heads': [],
    }
    if not db_path.is_file():
        report.update(status='DATABASE_NOT_FOUND', next_action='Check data/next_live.sqlite.')
    else:
        with tempfile.TemporaryDirectory(prefix='je_r53_calibration_') as temp_dir:
            temp = Path(temp_dir)
            dataset = temp / 'asof_training.jsonl'
            export_report = export_dataset(db_path, dataset)
            report['export_version'] = export_report.get('export_version')
            report['input_rows'] = export_report.get('input_rows', 0)
            report['included_rows'] = export_report.get('included_rows', 0)
            report['excluded_rows'] = export_report.get('excluded_rows', 0)
            report['included_unique_fixtures'] = export_report.get('included_unique_fixtures', 0)
            report['with_xg_unique_fixtures'] = export_report.get('with_xg_unique_fixtures', 0)
            report['with_corners_label_unique_fixtures'] = export_report.get('with_corners_label_unique_fixtures', 0)
            report['rejection_counts'] = export_report.get('rejection_counts', {})
            report['corner_label_exclusions'] = export_report.get('corner_label_exclusions', {})
            report['dataset_sha256'] = export_report.get('dataset_sha256')
            report['source_open_mode'] = export_report.get('input_open_mode')
            report['source_schema'] = export_report.get('source_schema')
            goal_ok = report['included_unique_fixtures'] >= MIN_GOAL_FIXTURES
            corner_ok = report['with_corners_label_unique_fixtures'] >= MIN_CORNER_FIXTURES
            if export_report.get('included_rows', 0) == 0:
                report.update(status='NO_VERIFIED_TRAINING_ROWS',
                              next_action='Continue collecting fresh, source-verified observations and final labels.')
            elif not goal_ok or not corner_ok:
                report.update(status='INSUFFICIENT_FIXTURE_SUPPORT',
                    next_action=('Collect more source-verified completed matches. Do not lower provenance rules. '
                                 'Required: at least 40 GOLES fixtures and 25 fixtures with verified corner labels.'))
            else:
                rows = []
                with dataset.open('r', encoding='utf-8') as handle:
                    for line in handle:
                        if line.strip():
                            rows.append(json.loads(line))
                valid, errors = validate_rows(rows)
                report['validated_rows'] = len(valid)
                report['validation_exclusions'] = len(errors)
                try:
                    artifact = train(valid)
                    report['heads'] = [_head_result(artifact, 'goals'), _head_result(artifact, 'corners')]
                    both_ready = all(x['ready_for_shadow_artifact'] for x in report['heads'])
                    if both_ready:
                        # An xG branch is retained only when it independently passes
                        # the same held-out fixture and same-state metric gate.
                        for head in ('goals', 'corners'):
                            xg_result = next(x for x in report['heads'] if x['head'] == head.upper())['with_xg']
                            if not xg_result['ready_for_shadow_use']:
                                artifact['heads'][head]['with_xg'] = {'status': 'NOT_APPROVED_FOR_SHADOW_USE',
                                    'reason_codes': xg_result['reasons'], 'with_xg': True}
                        artifact['artifact_id'] = artifact_hash(artifact)
                        shadow_path = ROOT / 'models' / 'shadow_r53' / 'probabilistic_model.json'
                        save_artifact(artifact, shadow_path)
                        report['status'] = 'SHADOW_CANDIDATE_SAVED_NOT_PROMOTED'
                        report['shadow_artifact'] = str(shadow_path.relative_to(ROOT))
                        report['shadow_artifact_id'] = artifact['artifact_id']
                        report['next_action'] = ('Keep in SHADOW. Collect a new prospective cohort and compare it later; '
                                                 'do not copy it into the production model path.')
                    else:
                        report['status'] = 'FIT_COMPLETED_BUT_VALIDATION_SUPPORT_INSUFFICIENT_OR_NO_GAIN'
                        report['next_action'] = ('Keep the production reference unchanged. Collect more independent '
                                                 'fixtures and repeat the same predeclared evaluation.')
                except (ValueError, TypeError, KeyError, OverflowError) as exc:
                    report.update(status='FIT_NOT_POSSIBLE', fit_error_type=type(exc).__name__,
                                  fit_reason=str(exc),
                                  next_action='Keep the current models. Inspect exclusions and collect verified labels.')
    report_json = reports_dir / 'INFORME_CALIBRACION_R53.json'
    report_md = reports_dir / 'INFORME_CALIBRACION_R53.md'
    _write_atomic(report_json, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    _write_atomic(report_md, _markdown(report))
    return report


def self_test() -> bool:
    sample = {
        'heads': {
            'goals': {'base': {'status': 'FITTED_OFFLINE_UNVALIDATED',
                'calibrator': {'unique_fixtures': 12},
                'test': {'model': {'unique_fixtures': 25, 'rows': 40, 'brier': .10,
                    'log_loss': .30, 'brier_cluster_interval_95': [.08, .12],
                    'log_loss_cluster_interval_95': [.25, .35]},
                    'same_states_constant_reference': {'unique_fixtures': 25, 'brier': .12, 'log_loss': .32}}}},
            'corners': {'base': {'status': 'FITTED_OFFLINE_UNVALIDATED',
                'calibrator': {'unique_fixtures': 11},
                'test': {'model': {'unique_fixtures': 22, 'rows': 33, 'brier': .11,
                    'log_loss': .31},
                    'same_states_constant_reference': {'unique_fixtures': 22, 'brier': .12, 'log_loss': .33}}}},
        }
    }
    return (_head_result(sample, 'goals')['ready_for_shadow_artifact'] is True
            and _head_result(sample, 'corners')['ready_for_shadow_artifact'] is True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT / 'data' / 'next_live.sqlite')
    parser.add_argument('--reports-dir', type=Path, default=ROOT / 'reports' / 'calibration_r53')
    args = parser.parse_args()
    if not self_test():
        print('SELF_TEST_FAILED')
        return 2
    report = run(args.db, args.reports_dir)
    print(json.dumps({k: report.get(k) for k in ('status', 'included_unique_fixtures',
          'with_corners_label_unique_fixtures', 'shadow_artifact', 'next_action')}, ensure_ascii=False))
    return 0 if report.get('status') not in ('DATABASE_NOT_FOUND', 'NO_VERIFIED_TRAINING_ROWS', 'FIT_NOT_POSSIBLE') else 2


if __name__ == '__main__':
    raise SystemExit(main())
