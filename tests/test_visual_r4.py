"""R4: no model changes; preserve the original evaluation and report filters."""
from pathlib import Path
from datetime import datetime,timezone
import json,shutil,subprocess
import pytest
from elite_next.storage import Store,jd
from elite_next.evaluation_v32 import start
from elite_next.audit_v32 import overview,read_source
from elite_next.event_ledger import report

ROOT=Path(__file__).resolve().parents[1]

def test_overview_retains_cohort_metadata(tmp_path):
    store=Store(tmp_path/'data.sqlite');cohort=start(store)
    with read_source(store.path) as c:
        assert overview(c,cohort=cohort,cohort_scope='current')['evaluation_cohort']==cohort

def test_missing_price_does_not_replace_requested_brain(tmp_path):
    store=Store(tmp_path/'data.sqlite');cohort=start(store)
    with store.conn() as c:
        c.execute('INSERT INTO decision_event_v3(event_key,fixture_id,brain,event_type,horizon,entry_at,entry_json,status) VALUES(?,?,?,?,?,?,?,?)',('r4-test',42,'CORNERS','CORNERS_OVER','REGULATION_90_PLUS',datetime.now(timezone.utc).isoformat(),jd({'event_contract':{'line':9.5}}),'PENDING'))
    r=report(store,brain='all',period='today',cohort=cohort,cohort_scope='current')
    assert r['filters']['brain']=='all' and r['matching_events']==1
    assert r['events'][0]['brain']=='CORNERS'

def render(expr,**globals):
    node=shutil.which('node')
    if not node:pytest.skip('Node unavailable')
    script=r'''const fs=require('fs'),vm=require('vm');const input=JSON.parse(fs.readFileSync(0,'utf8'));const c=vm.createContext({Intl,Date,Number,Object,JSON,Map,Set});let app=fs.readFileSync(process.argv[1],'utf8');vm.runInContext(app.slice(0,app.indexOf("window.addEventListener('click'")),c);vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),c);for(const [k,v] of Object.entries(input.globals))vm.runInContext(k+'='+JSON.stringify(v),c);process.stdout.write(JSON.stringify(vm.runInContext(input.expr,c)));'''
    r=subprocess.run([node,'-e',script,str(ROOT/'elite_next/static/panel.js'),str(ROOT/'elite_next/static/panel_ui.js')],input=json.dumps({'expr':expr,'globals':globals}),text=True,capture_output=True,check=True)
    return json.loads(r.stdout)

def test_home_contains_no_result_recovery_or_radar():
    h=render('visualHome()',dashboard={'scan':{'discovered':3,'eligible':2,'research_candidates':1}})
    assert 'Partidos descubiertos' in h and 'Ver oportunidades' in h
    for term in ['Radar','Aciertos','RecoveryAI','GOAL 15','CÓRNERS']:
        assert term not in h

def test_result_buttons_and_filtered_counts_are_server_grounded():
    ledger={'cohort_scope':'current','evaluation_cohort':{'started_at':'2026-12-04T01:00:00+00:00'},'filters':{'period':'today','brain':'all','state':'all'},'events':[],'groups':[{'brain':'GOLES','status':'WON','n':2},{'brain':'FT','status':'LOST','n':1}],'matching_events':3,'unique_fixtures':2,'truncated':True}
    html=render('visualResults()',eventLedger=ledger)
    for key in ('today','yesterday','day3','day7','3d','7d','30d','all'):
        assert f'data-ledger-period="{key}"' in html
    assert '66.7%' in html and 'Mostrando 0 de 3' in html
    stale=render('visualResults()',eventLedger=ledger,ledgerPeriod='yesterday')
    assert 'Consultando resultados' in stale and '66.7%' not in stale

def test_opportunity_line_exact_and_missing_price_explicit():
    c={'brain':'CORNERS','fixture_id':1,'fixture':{'home':'A','away':'B','minute':65,'score':{'home':1,'away':0}},'state':'CANDIDATE','line':9.5,'event_contract':{'event_type':'CORNERS_OVER','line':9.5,'entry_corners_total':6},'corners_total':6,'price':1.5,'price_fresh':True}
    html=render('viCandidateCard('+json.dumps(c)+')')
    assert 'OVER 9.5 CÓRNERS' in html and '1.50' in html and 'Faltan 4 córners' in html
    c['price_fresh']=False
    html=render('viCandidateCard('+json.dumps(c)+')')
    assert '1.50' not in html and 'Motivo de cuota no disponible' in html
