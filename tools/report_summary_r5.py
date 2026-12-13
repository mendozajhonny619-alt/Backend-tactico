#!/usr/bin/env python3
"""Generate one compact, overwrite-in-place system report (no report accumulation)."""
from __future__ import annotations
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from elite_next.config import Settings
from elite_next.version import VERSION
from elite_next.competition_registry import load_catalog


def exists(conn,name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone() is not None


def count(conn,name):
    return conn.execute(f' SELECT COUNT(*) FROM "{name}"').fetchone()[0] if exists(conn,name) else None


def columns(conn,name):
    return {r[1] for r in conn.execute(f'PRAGMA table_info("{name}")')} if exists(conn,name) else set()


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--db',default=None)
    args=ap.parse_args()
    settings=Settings.load()
    db=Path(args.db) if args.db else Path(settings.db_path)
    db=db.resolve()
    if not db.exists():
        raise SystemExit('No se encontró la base de datos: '+str(db))
    conn=sqlite3.connect(f'file:{db}?mode=ro',uri=True,timeout=30)
    conn.row_factory=sqlite3.Row
    try:
        integrity=conn.execute('PRAGMA quick_check').fetchone()[0]
        names=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        table_counts={name:count(conn,name) for name in names}
        archive={'rows':0,'raw_bytes':0,'compressed_bytes':0,'saved_bytes':0}
        if exists(conn,'decision_payload_archive'):
            row=conn.execute('SELECT COUNT(*),COALESCE(SUM(raw_bytes),0),COALESCE(SUM(compressed_bytes),0) FROM decision_payload_archive').fetchone()
            archive={'rows':row[0],'raw_bytes':row[1],'compressed_bytes':row[2],'saved_bytes':row[1]-row[2]}
        top_tables=[]
        try:
            for r in conn.execute('SELECT name,SUM(pgsize) AS bytes FROM dbstat GROUP BY name ORDER BY bytes DESC LIMIT 10'):
                top_tables.append({'table':r['name'],'bytes':r['bytes']})
        except sqlite3.DatabaseError:
            pass
        results={}
        for table in ('candidate_result','decision_event_v3','event_ledger'):
            if exists(conn,table):
                cols=columns(conn,table)
                status_col=next((x for x in ('status','result','settlement_status','outcome') if x in cols),None)
                if status_col:
                    results[table]={r[0]:r[1] for r in conn.execute(f'SELECT "{status_col}",COUNT(*) FROM "{table}" GROUP BY "{status_col}"')}
                else:
                    results[table]={'rows':count(conn,table)}
        openai={}
        for table in ('ai_attempt','ai_review','ai_collaboration'):
            if exists(conn,table):openai[table]=count(conn,table)
        calls={}
        if exists(conn,'call_log'):
            cols=columns(conn,'call_log')
            if 'endpoint' in cols:
                calls={r[0]:r[1] for r in conn.execute('SELECT endpoint,COUNT(*) FROM call_log GROUP BY endpoint')}
            else:calls={'rows':count(conn,'call_log')}
        catalog=load_catalog()
        catalog_summary={}
        for record in catalog.values():
            tier=record.get('tier','UNKNOWN')
            state='ENABLED' if record.get('enabled') is True else 'DISABLED'
            catalog_summary[tier+'_'+state]=catalog_summary.get(tier+'_'+state,0)+1
        report={
            'generated_at':datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=-4))).isoformat(),
            'version':VERSION,'database':db.name,'database_bytes':db.stat().st_size,
            'wal_bytes':Path(str(db)+'-wal').stat().st_size if Path(str(db)+'-wal').exists() else 0,
            'sqlite_quick_check':integrity,'table_counts':table_counts,
            'decision_archive':archive,'largest_tables':top_tables,
            'results':results,'openai':openai,'provider_calls_by_endpoint':calls,
            'competition_catalog':catalog_summary,
            'privacy':'No API keys or .env values are included.',
            'notes':['Reporte resumido: reemplaza el informe anterior en cada ejecución.',
                     'Decisiones y observaciones no equivalen a pronósticos oficiales.',
                     'La precisión se calcula únicamente sobre eventos resueltos y con su contrato correcto.']}
    finally:
        conn.close()
    reports=ROOT/'reports';reports.mkdir(exist_ok=True)
    json_path=reports/'INFORME_ACTUAL.json';md_path=reports/'INFORME_ACTUAL.md'
    json_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=[f"# JHONNY ELITE — Informe actual",'',f"- Versión: `{VERSION}`",f"- Generado: {report['generated_at']}",
           f"- Base: `{db.name}` · {report['database_bytes']:,} bytes",f"- SQLite quick_check: **{integrity}**",'',
           '## Almacenamiento','',f"- Decisiones comprimidas: {archive['rows']:,}",
           f"- Payload original: {archive['raw_bytes']:,} bytes",f"- Payload comprimido: {archive['compressed_bytes']:,} bytes",
           f"- Ahorro estimado: {archive['saved_bytes']:,} bytes",'', '## Registros por tabla','']
    for name,n in table_counts.items():lines.append(f'- `{name}`: {n:,}')
    lines += ['', '## Resultados y revisiones','', '```json',json.dumps(results,ensure_ascii=False,indent=2),'```','',
              '## OpenAI y consumo','', '```json',json.dumps({'openai':openai,'provider_calls_by_endpoint':calls},ensure_ascii=False,indent=2),'```','',
              '## Catálogo de competiciones','', '```json',json.dumps(catalog_summary,ensure_ascii=False,indent=2),'```','',
              '## Notas','',*[f'- {x}' for x in report['notes']],'']
    md_path.write_text('\n'.join(lines),encoding='utf-8')
    print(str(md_path))
    print(json.dumps({'database_bytes':report['database_bytes'],'quick_check':integrity,
                      'decision_archive':archive,'tables':len(table_counts)},ensure_ascii=False))

if __name__=='__main__':main()
