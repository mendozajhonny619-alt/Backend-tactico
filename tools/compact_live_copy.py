"""Create a verified compact SQLite copy. Never write to the source."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elite_next.storage import OBSERVATION_ARCHIVE_LIMIT, jd, observation_payload_text


def _check(conn):
    if [r[0] for r in conn.execute('PRAGMA quick_check')] != ['ok']:
        raise ValueError('SQLITE_QUICK_CHECK_FAILED')


def compact_copy(source, target):
    source, target=Path(source).resolve(strict=True),Path(target).resolve()
    if target.exists() or target.suffix.lower() not in ('.sqlite','.db') or not target.parent.is_dir():
        raise ValueError('Usa un nombre de archivo nuevo .sqlite o .db y una carpeta existente.')
    # Keep all intermediate pages on the destination disk. No changes, even
    # journal-mode changes, are issued against the source.
    with TemporaryDirectory(prefix='.jhonny-copy-',dir=target.parent) as tmp:
        path=Path(tmp)/'working.sqlite'
        result=Path(tmp)/'verified.sqlite'
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as ro, closing(sqlite3.connect(path)) as c:
            ro.backup(c,pages=512)
            _check(c)
            # Source may have been in WAL mode. Work and publish one closed file.
            c.execute('PRAGMA journal_mode=DELETE')
            c.row_factory=sqlite3.Row
            c.execute('''CREATE TABLE IF NOT EXISTS observation_payload_archive_v34 (
                sha256 TEXT PRIMARY KEY,payload_zlib BLOB NOT NULL,
                raw_bytes INTEGER NOT NULL,compressed_bytes INTEGER NOT NULL)''')
            count=0
            saved=0
            last=0
            while True:
                rows=c.execute("SELECT * FROM observation_v3 WHERE id>? AND endpoint='odds/live' "
                               "AND LENGTH(CAST(payload_json AS BLOB)) BETWEEN 4096 AND ? ORDER BY id LIMIT 16",
                               (last,OBSERVATION_ARCHIVE_LIMIT)).fetchall()
                if not rows:break
                with c:
                    for row in rows:
                        last=row['id']
                        raw=row['payload_json'].encode('utf-8')
                        digest=sha256(raw).hexdigest()
                        if digest!=row['content_hash']:
                            if row['payload_json'].startswith('{\"_je_observation_archive\":'):
                                observation_payload_text(c,row)
                            else:
                                raise ValueError('OBSERVATION_HASH_MISMATCH')
                            continue
                        block=zlib.compress(raw,3)
                        if len(block)+192>=len(raw):continue
                        ptr=jd({'_je_observation_archive':'zlib-v1','sha256':digest})
                        new=c.execute('INSERT OR IGNORE INTO observation_payload_archive_v34 VALUES (?,?,?,?)',
                                      (digest,block,len(raw),len(block))).rowcount
                        c.execute('UPDATE observation_v3 SET payload_json=? WHERE id=?',(ptr,last))
                        updated=c.execute('SELECT * FROM observation_v3 WHERE id=?',(last,)).fetchone()
                        if observation_payload_text(c,updated)!=row['payload_json']:
                            raise ValueError('OBSERVATION_ROUNDTRIP_MISMATCH')
                        count+=1
                        saved+=len(raw)-len(ptr.encode('utf-8'))-(len(block) if new else 0)
            c.commit()
            c.execute('VACUUM INTO ?',(str(result),))
        with closing(sqlite3.connect(result.as_uri()+'?mode=ro',uri=True)) as c:
            _check(c)
        # Atomic creation; never replace an existing destination (including a
        # concurrent file). Requires a filesystem supporting hard links.
        os.link(result,target)
    return {'converted_odds_payloads':count,'payload_bytes_saved':saved,
            'source_main_bytes':source.stat().st_size,'copy_bytes':target.stat().st_size,
            'status':'VERIFIED_COPY_ONLY_NO_INSTALLATION_CHANGE'}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',help='Copia estable de next_live.sqlite; no se modifica')
    p.add_argument('target',help='Archivo nuevo en una carpeta local, por ejemplo NTFS')
    a=p.parse_args()
    print(json.dumps(compact_copy(a.source,a.target),ensure_ascii=False,indent=2))
