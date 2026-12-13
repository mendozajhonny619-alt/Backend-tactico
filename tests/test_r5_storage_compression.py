import hashlib
import json
import sqlite3

from elite_next.storage import Store, decode_decision_payload, jd
from tools.compact_history_r5 import migrate


def test_new_decisions_are_losslessly_archived(tmp_path):
    store = Store(tmp_path / 'live.sqlite')
    payload = {'fixture_id': 77, 'fixture': {'score': {'home': 1, 'away': 0}},
               'research': {'teams': {'home': {'last_5': [{'goals_for': 2}]}}},
               'brains': {'GOLES': {'probability': 0.73}}}
    decision_id = store.decision(77, payload)
    assert decision_id
    with store.conn() as conn:
        row = conn.execute('SELECT * FROM decision WHERE id=?', (decision_id,)).fetchone()
        stub = json.loads(row['payload_json'])
        assert stub['_je_payload_archive'] == 'zlib-v1'
        archive = conn.execute('SELECT * FROM decision_payload_archive WHERE decision_id=?', (decision_id,)).fetchone()
        assert archive['raw_bytes'] > archive['compressed_bytes']
        assert decode_decision_payload(conn, row) == payload
    assert store.recent_decisions(1)[0]['brains'] == payload['brains']
    assert store.decisions_for_fixture(77, 1)[0]['research'] == payload['research']


def test_legacy_raw_decisions_remain_readable(tmp_path):
    store = Store(tmp_path / 'live.sqlite')
    payload = {'fixture_id': 8, 'legacy': True}
    raw = jd(payload)
    with store.conn() as conn:
        conn.execute('INSERT INTO decision(fixture_id,analysis_hash,decided_at,payload_json) VALUES(?,?,?,?)',
                     (8, hashlib.sha256(raw.encode()).hexdigest(), '2026-12-05T00:00:00+00:00', raw))
    assert store.recent_decisions(1)[0]['legacy'] is True


def test_compactor_preserves_rows_and_reconstructs_payloads(tmp_path):
    db = tmp_path / 'history.sqlite'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE decision(id INTEGER PRIMARY KEY, fixture_id INTEGER, analysis_hash TEXT, decided_at TEXT, payload_json TEXT)')
    rows = []
    for i in range(1, 8):
        payload = {'fixture_id': i, 'research': {'last_5': [{'score': '1-0'}] * 20}, 'brain': 'GOLES'}
        raw = jd(payload)
        rows.append((i, i, hashlib.sha256(raw.encode()).hexdigest(), '2026-12-05T00:00:00+00:00', raw))
    conn.executemany('INSERT INTO decision VALUES(?,?,?,?,?)', rows)
    conn.commit(); conn.close()
    result = migrate(db, batch_size=2, vacuum=True)
    assert result['status'] == 'OK'
    assert result['decisions_total'] == 7
    assert result['archive_rows_total'] == 7
    conn = sqlite3.connect(db); conn.row_factory = sqlite3.Row
    assert conn.execute('SELECT COUNT(*) FROM decision').fetchone()[0] == 7
    assert conn.execute('SELECT COUNT(*) FROM decision_payload_archive').fetchone()[0] == 7
    for row in conn.execute('SELECT * FROM decision ORDER BY id'):
        assert decode_decision_payload(conn, row)['fixture_id'] == row['fixture_id']
    assert conn.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
    conn.close()


def test_engine_queues_share_one_material_decision_record(tmp_path):
    from elite_next.config import Settings
    from elite_next.engine import EliteEngine
    store=Store(tmp_path/'live.sqlite')
    engine=EliteEngine(Settings(),store)
    base={'fixture_id':55,'fixture':{'minute':61,'period':'2H','score':{'home':1,'away':0}},
          'data_provenance':{'snapshot_id':101},'quality':{'state':'HIGH'},
          'brains':{'GOLES':{'state':'OBSERVE','probability':.72}},
          'master':{'official_status':'NO_BET'}}
    assert engine._record_analysis(55,base)
    assert not engine._record_analysis(55,{**base,'generated_at':'2026-12-05T20:00:30+00:00'})
    assert engine._record_analysis(55,{**base,'data_provenance':{'snapshot_id':102}})
    assert engine._record_analysis(55,{**base,'openai':{'status':'SUCCESS','detail':{'snapshot_hash':'new'}}})
    assert len(store.decisions_for_fixture(55))==3
