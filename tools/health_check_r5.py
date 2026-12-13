#!/usr/bin/env python3
"""Quick, read-only local health check; no provider calls and no full integrity scan."""
import argparse, hashlib, json, sqlite3, zlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--db',default=str(ROOT/'data'/'next_live.sqlite'));args=ap.parse_args()
    db=Path(args.db).resolve()
    if not db.is_file():print('DB_MISSING');return 2
    catalog=ROOT/'coverage_catalog.json'
    try:
        value=json.loads(catalog.read_text(encoding='utf-8'))
        if not isinstance(value,dict):raise ValueError('catalog root is not an object')
    except Exception as exc:
        print('COMPETITION_CATALOG_INVALID',str(exc));return 7
    c=sqlite3.connect(f'file:{db}?mode=ro',uri=True,timeout=30);c.row_factory=sqlite3.Row
    try:
        check=c.execute('PRAGMA quick_check').fetchone()[0]
        if check!='ok':print('SQLITE_QUICK_CHECK_FAILED',check);return 3
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        decisions=c.execute('SELECT COUNT(*) FROM decision').fetchone()[0] if 'decision' in tables else 0
        archived=c.execute('SELECT COUNT(*) FROM decision_payload_archive').fetchone()[0] if 'decision_payload_archive' in tables else 0
        stub_rows=0;missing_archive=0;legacy_raw=decisions
        if 'decision' in tables and 'decision_payload_archive' in tables:
            try:
                stub_rows=c.execute("SELECT COUNT(*) FROM decision WHERE json_extract(payload_json,'$._je_payload_archive')='zlib-v1'").fetchone()[0]
                missing_archive=c.execute("SELECT COUNT(*) FROM decision d LEFT JOIN decision_payload_archive a ON a.decision_id=d.id WHERE json_extract(d.payload_json,'$._je_payload_archive')='zlib-v1' AND a.decision_id IS NULL").fetchone()[0]
                legacy_raw=decisions-stub_rows
            except sqlite3.DatabaseError:pass
        decision_cols={r[1] for r in c.execute('PRAGMA table_info(decision)')} if 'decision' in tables else set()
        samples=[]
        if archived:
            for row in c.execute('SELECT decision_id,payload_zlib,sha256,raw_bytes FROM decision_payload_archive ORDER BY decision_id DESC LIMIT 5'):
                plain=zlib.decompress(row['payload_zlib'])
                if len(plain)!=row['raw_bytes'] or hashlib.sha256(plain).hexdigest()!=row['sha256']:
                    print('DECISION_ARCHIVE_SAMPLE_FAILED',row['decision_id']);return 4
                samples.append(row['decision_id'])
        if missing_archive:print('DECISION_ARCHIVE_MISSING',missing_archive);return 5
        if 'decision_signature' not in decision_cols:print('DECISION_SIGNATURE_COLUMN_MISSING');return 6
        print(json.dumps({'status':'OK','sqlite_quick_check':check,'decisions':decisions,
            'compressed_decisions':archived,'archive_stubs':stub_rows,'legacy_raw_decisions':legacy_raw,
            'archive_samples_verified':len(samples),'database_bytes':db.stat().st_size,'provider_calls':0},ensure_ascii=False))
        return 0
    finally:c.close()
if __name__=='__main__':raise SystemExit(main())
