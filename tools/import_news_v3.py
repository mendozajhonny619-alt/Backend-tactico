#!/usr/bin/env python3
"""Import local, sourced news into NEXT3; no scraping and no API calls.

Example: python tools/import_news_v3.py --input news.json --report import.json
Use --example to print a synthetic format example. Input is a JSON list, an
object with an items list, or JSONL. All timestamps require explicit UTC offsets.
URLs require HTTPS and no credentials, query or fragment. FACT_REPORTED,
ANALYST_OPINION and RUMOR remain distinct. Same fact_id and contradictory scalar
claim_value are marked DISPUTED when applicable to the same fixture context.

An OFFICIALLY_VERIFIED status additionally requires verification={status,
method:HUMAN_ATTESTATION,verified_source_url,verified_at,verified_by,attestation}.
The attestation must explicitly describe the human check; URL reputation is
never automatic verification. Records become available no earlier than import
time, so backdated source timestamps cannot alter a historical decision.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from elite_next.news_evidence import import_items, example_record, DEFAULT_PATH, MAX_FILE_BYTES


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path, default=DEFAULT_PATH)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--example', action='store_true')
    args = parser.parse_args()
    if args.example:
        print(json.dumps([example_record()], ensure_ascii=False, indent=2))
        return 0
    if args.input is None:
        parser.error('--input is required unless --example is used')
    paths = [p.resolve() for p in (args.input, args.output, args.report) if p is not None]
    if len(set(paths)) != len(paths):
        parser.error('Input, store and report must be distinct files.')
    code = 0
    try:
        if args.input.stat().st_size > MAX_FILE_BYTES:
            raise ValueError('IMPORT_FILE_TOO_LARGE')
        raw = args.input.read_text(encoding='utf-8-sig')
        try:
            rows = json.loads(raw)
        except ValueError:
            rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if isinstance(rows, dict):
            rows = rows.get('items')
        report = import_items(rows, path=args.output)
        if report['status'] != 'IMPORTED':
            code = 2
    except (OSError, ValueError, TypeError, OverflowError, KeyError) as exc:
        report = {'status': 'IMPORT_FAILED', 'reason': str(exc),
                  'official_signals': False, 'numerical_probability_changes': False,
                  'previous_store_unchanged': True}
        code = 2
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
