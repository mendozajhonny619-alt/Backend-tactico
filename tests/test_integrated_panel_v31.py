"""Integrated panel: no forecast changes, no external traffic, honest status."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
NODE=shutil.which('node')

@pytest.fixture
def running():
    t='2026-11-28T02:58:35+00:00'
    return {'status':'RUNNING','last_cycle_at':t,'provider_calls':0,'openai_calls':0,
            'cohorts':{'sample_1b':{'status':'RUNNING','summary_at':t,'initial_cursor':28616,'cursor':28662,
              'counts':{'groups_seen':2,'included':1,'not_included':1,'PENDING_LABEL':1}},
              'policy_1c':{'status':'RUNNING','summary_at':t,'initial_cursor':28616,'cursor':28663,
                'counts':{},'closed_n':0,'champion_overlap':{}}}}

def render(state,err='',detail=True,now='2026-11-28T02:59:00+00:00'):
    if not NODE:pytest.skip('Node required')
    script="const fs=require('fs'),vm=require('vm'); const d=JSON.parse(fs.readFileSync(0,'utf8')); const ctx=vm.createContext({Intl,Date,Number,Object,JSON}); vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx); ctx.d=d; process.stdout.write(vm.runInContext('RecoveryPanel.render(d.state,d.err,d.detail,Date.parse(d.now))',ctx));"
    return subprocess.run([NODE,'-e',script,str(ROOT/'elite_next/static/recovery.js')],input=json.dumps(dict(state=state,err=err,detail=detail,now=now)),text=True,capture_output=True,check=True).stdout

def test_running_summary_reports_actual_zero_and_counts(running):
    text=render(running,detail=False)
    assert 'En ejecución' in text and '<strong>2</strong>' in text and '<strong>1</strong>' in text
    assert '<strong>0</strong>' in text and 'Ver aprendizaje' in text
    assert 'Fase 1C · Retador CÓRNERS' not in text

def test_detail_keeps_pending_separate_from_losses(running):
    text=render(running)
    assert 'Pendientes de resultado</dt><dd>1</dd>' in text
    assert 'Fallos observados</dt><dd>0</dd>' in text
    assert 'Fase 1C · Retador CÓRNERS' in text and 'Coincidencia no comprobada' in text
    assert 'no es entrenamiento' in text.lower() and '/next31' in text

@pytest.mark.parametrize('state,err,now',[('PAUSED_BY_USER','','2026-11-28T02:59:00+00:00'),('RUNNING','offline','2026-11-28T02:59:00+00:00'),('RUNNING','','2026-11-28T03:09:00+00:00')])
def test_no_false_zero_on_pause_error_or_stale(running,state,err,now):
    running['status']=state
    text=render(running,err=err,now=now)
    assert '<strong>0</strong>' not in text and 'Pendientes de resultado</dt><dd>—</dd>' in text
    assert 'No se muestran cifras como actuales' in text

def test_missing_cohort_not_fabricated(running):
    del running['cohorts']['policy_1c'];text=render(running)
    assert 'Cierres del retador</span><strong>—</strong>' in text
    assert 'Alguna cohorte todavía no tiene un resumen reciente' in text

def test_default_launcher_and_single_panel():
    assert "elite_next.app:app" in (ROOT/'run.py').read_text()
    current=(ROOT/'elite_next/templates/index.html').read_text()
    assert 'data-view="recovery"' in current and '/assets/recovery.js' in current
    assert len(list((ROOT/'elite_next/templates').glob('*.html')))==1


def test_routes_are_integrated_but_diagnostic_preserved(tmp_path):
    env=dict(os.environ,JE_MODE='demo',JE_OPENAI_ENABLED='false',JE_OFFLINE_TEST='true',JE_DATA_DIR=str(tmp_path))
    code='''from fastapi.testclient import TestClient
from elite_next.app import app
c=TestClient(app)
for path in ('/','/panel'):
 r=c.get(path);assert r.status_code==200 and 'data-view="recovery"' in r.text and r.headers['Cache-Control']=='no-store'
for path in ('/assets/recovery.js','/assets/recovery.css','/next31','/api/next31/recovery'):
 assert c.get(path).status_code==200
assert c.get('/api/next31/recovery').json()['official_signals'] is False
'''
    subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=env,check=True,capture_output=True,text=True)
