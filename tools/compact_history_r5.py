#!/usr/bin/env python3
"""Lossless compression of repeated NEXT decision payloads.

Run only against a stopped-system COPY. The original source installation is never
modified by the R5 installer. Legacy rows remain readable; new rows are archived
with zlib and transparently reconstructed by Store.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
import zlib
from pathlib import Path


def jd(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str,
                      separators=(',', ':'))


def quick_check(conn):
    result = [row[0] for row in conn.execute('PRAGMA quick_check')]
    if result != ['ok']:
        raise RuntimeError('SQLITE_QUICK_CHECK_FAILED: ' + '; '.join(result[:5]))


def ensure_archive(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS decision_payload_archive (
        decision_id INTEGER PRIMARY KEY, codec TEXT NOT NULL,
        payload_zlib BLOB NOT NULL, sha256 TEXT NOT NULL,
        raw_bytes INTEGER NOT NULL, compressed_bytes INTEGER NOT NULL,
        archived_at TEXT NOT NULL,
        FOREIGN KEY(decision_id) REFERENCES decision(id) ON DELETE CASCADE)''')
    decision_columns={row[1] for row in conn.execute('PRAGMA table_info(decision)')}
    if 'decision_signature' not in decision_columns:
        conn.execute('ALTER TABLE decision ADD COLUMN decision_signature TEXT')
    conn.execute('CREATE INDEX IF NOT EXISTS decision_archive_date ON decision_payload_archive(archived_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS decision_signature_lookup ON decision(fixture_id,decision_signature,id)')


def is_stub(text):
    try:
        value = json.loads(text)
        return isinstance(value, dict) and value.get('_je_payload_archive') == 'zlib-v1'
    except (ValueError, TypeError):
        return False


def migrate(db_path: Path, *, batch_size=1000, vacuum=True):
    db_path = db_path.resolve()
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    before_size = db_path.stat().st_size
    conn = sqlite3.connect(db_path, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=60000')
    try:
        quick_check(conn)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'decision' not in tables:
            return {'status': 'NO_DECISION_TABLE', 'database': db_path.name}
        ensure_archive(conn)
        conn.commit()
        total = conn.execute('SELECT COUNT(*) FROM decision').fetchone()[0]
        compressed_rows = conn.execute('SELECT COUNT(*) FROM decision_payload_archive').fetchone()[0]
        cursor = 0
        converted = skipped_hash = 0
        already = conn.execute('SELECT COUNT(*) FROM decision_payload_archive').fetchone()[0]
        raw_bytes = packed_bytes = 0
        started = time.time()
        while True:
            rows = conn.execute('SELECT d.id,d.analysis_hash,d.payload_json FROM decision d '
                                'LEFT JOIN decision_payload_archive a ON a.decision_id=d.id '
                                'WHERE d.id>? AND a.decision_id IS NULL ORDER BY d.id LIMIT ?',
                                (cursor, batch_size)).fetchall()
            if not rows:
                break
            conn.execute('BEGIN IMMEDIATE')
            try:
                for row in rows:
                    cursor = row['id']
                    text = row['payload_json'] or ''
                    if is_stub(text):
                        raise RuntimeError('DECISION_STUB_WITHOUT_ARCHIVE: ' + str(row['id']))
                    try:
                        parsed = json.loads(text)
                    except (ValueError, TypeError):
                        skipped_hash += 1
                        continue
                    plain = text.encode('utf-8')
                    digest = hashlib.sha256(plain).hexdigest()
                    if row['analysis_hash'] and digest != row['analysis_hash']:
                        # Keep the original row untouched; never archive unverified content.
                        skipped_hash += 1
                        continue
                    packed = zlib.compress(plain, 1)
                    stamp = __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()
                    conn.execute('''INSERT OR REPLACE INTO decision_payload_archive
                        (decision_id,codec,payload_zlib,sha256,raw_bytes,compressed_bytes,archived_at)
                        VALUES(?,?,?,?,?,?,?)''',
                        (row['id'], 'zlib-v1', packed, digest, len(plain), len(packed), stamp))
                    stub = jd({'_je_payload_archive': 'zlib-v1', 'decision_id': row['id'], 'sha256': digest})
                    conn.execute('UPDATE decision SET payload_json=? WHERE id=?', (stub, row['id']))
                    # Verify the compressed bytes before committing the reference.
                    if hashlib.sha256(zlib.decompress(packed)).hexdigest() != digest:
                        raise RuntimeError('ARCHIVE_HASH_VERIFY_FAILED: ' + str(row['id']))
                    converted += 1
                    raw_bytes += len(plain)
                    packed_bytes += len(packed)
                conn.commit()
                print(f'Compresion de decisiones nuevas: {converted} / {total-already}', flush=True)
            except Exception:
                conn.rollback()
                raise
        # Verify every archive row can be reconstructed and matches its stored digest.
        archive_total = 0
        for row in conn.execute('SELECT decision_id,payload_zlib,sha256,raw_bytes FROM decision_payload_archive'):
            plain = zlib.decompress(row['payload_zlib'])
            if len(plain) != row['raw_bytes'] or hashlib.sha256(plain).hexdigest() != row['sha256']:
                raise RuntimeError('ARCHIVE_RECONSTRUCTION_FAILED: ' + str(row['decision_id']))
            archive_total += 1
        quick_check(conn)
        conn.commit()
        vacuum_status = 'NOT_REQUESTED'
        if vacuum:
            # VACUUM INTO builds a compact replacement beside the working copy.
            # If space is insufficient, the compressed archive remains valid and
            # the installer reports that physical shrinking can be retried later.
            free = shutil.disk_usage(db_path.parent).free
            estimated_need = max(256 * 1024 * 1024, int(before_size * 0.35))
            if free < estimated_need:
                vacuum_status = 'SKIPPED_LOW_DISK_SPACE'
            else:
                temp_path = db_path.with_name(db_path.name + '.r5vacuum.tmp')
                try:
                    if temp_path.exists():
                        temp_path.unlink()
                    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                    conn.execute('PRAGMA journal_mode=DELETE')
                    conn.execute('VACUUM INTO ?', (str(temp_path),))
                    conn.close()
                    check = sqlite3.connect(temp_path, timeout=60)
                    try:
                        quick_check(check)
                        new_count = check.execute('SELECT COUNT(*) FROM decision').fetchone()[0]
                        if new_count != total:
                            raise RuntimeError('VACUUM_DECISION_COUNT_MISMATCH')
                    finally:
                        check.close()
                    os.replace(temp_path, db_path)
                    vacuum_status = 'COMPLETED'
                    conn = sqlite3.connect(db_path, timeout=60)
                    conn.row_factory = sqlite3.Row
                    conn.execute('PRAGMA busy_timeout=60000')
                    conn.execute('PRAGMA journal_mode=WAL')
                except Exception as exc:
                    try:
                        if conn is not None:
                            conn.close()
                    except Exception:
                        pass
                    if temp_path.exists():
                        try: temp_path.unlink()
                        except OSError: pass
                    # Re-open the valid, compressed working database if VACUUM failed.
                    conn = sqlite3.connect(db_path, timeout=60)
                    conn.row_factory = sqlite3.Row
                    conn.execute('PRAGMA busy_timeout=60000')
                    vacuum_status = 'FAILED_BUT_ARCHIVE_VALID:' + type(exc).__name__
        quick_check(conn)
        after_size = db_path.stat().st_size
        final_archive = conn.execute('SELECT COUNT(*),COALESCE(SUM(raw_bytes),0),COALESCE(SUM(compressed_bytes),0) FROM decision_payload_archive').fetchone()
        return {'status': 'OK', 'database': db_path.name, 'decisions_total': total,
            'decisions_compressed_this_run': converted, 'decisions_already_archived': already,
            'rows_skipped_hash_mismatch': skipped_hash, 'archive_rows_total': final_archive[0],
            'raw_payload_bytes_archived': final_archive[1], 'compressed_payload_bytes': final_archive[2],
            'estimated_payload_bytes_saved': final_archive[1] - final_archive[2],
            'database_bytes_before': before_size, 'database_bytes_after': after_size,
            'database_size_saved_bytes': before_size - after_size,
            'vacuum': vacuum_status, 'integrity': 'ok', 'duration_seconds': round(time.time()-started, 2),
            'lossless': True, 'source_folder_untouched_by_installer': True}
    finally:
        try: conn.close()
        except Exception: pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True, help='SQLite copy in the new R5 folder')
    ap.add_argument('--no-vacuum', action='store_true')
    ap.add_argument('--batch-size', type=int, default=1000)
    args = ap.parse_args()
    result = migrate(Path(args.db), batch_size=max(100,min(5000,args.batch_size)), vacuum=not args.no_vacuum)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get('status') == 'OK' else 1

if __name__ == '__main__':
    raise SystemExit(main())
