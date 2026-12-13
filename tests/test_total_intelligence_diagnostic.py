"""Regression tests for read-only diagnosis, evidence attribution and report scope."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from elite_next.storage import Store, jd
from tools.diagnostic_core_r5 import build_reports, decode_decision, redact
from tools.tid_diagnostics import causal
from tools.tid_forensics import contract_bundle, math_trace, quote_evidence
from tools.tid_metrics import stats
from tools.tid_scope import Scope, private_report_copy


VERSION = '3.4.0-FINAL-SHADOW'
AT = '2026-12-09T20:00:00+00:00'
BEFORE = '2026-12-09T19:59:58+00:00'
AFTER = '2026-12-09T20:30:00+00:00'
NOW = datetime(2026,12,10,5,tzinfo=timezone.utc)


def scope(period='historico'):
    return Scope.build(period, VERSION, requested_at=NOW)


def sample():
    score={'home':2,'away':0}
    return {'fixture_id':70,'engine_version':VERSION,'mode':'LIVE_SHADOW','entry_minute':80,
            'entry_score':score,'entry_at':AT,'line':2.5,'probability':0.60653066,
            'model_version':'NEXT3_REGULATION_COUNT_REFERENCE_UNCALIBRATED',
            'fixture':{'minute':80,'period':'2H','score':score,'home':'Local','away':'Visita'},
            'forecast':{'remaining_distribution':[{'weight':1.0,'home':.3,'away':.2}]},
            'quality':{'state':'HIGH'},'event_type':'NO_MORE_GOALS'}


def ledger(entry,id=1):
    return {'id':id,'fixture_id':entry['fixture_id'],'brain':'FT','entry_at':entry['entry_at'],
            'event_key':f'FT-{id}','engine_version':entry['engine_version'],'horizon':'REGULATION_90_PLUS',
            'event_type':'NO_MORE_GOALS','status':'WON','settled_at':AFTER,'entry_json':jd(entry),
            'outcome_json':jd({'source':'API_FOOTBALL_FIXTURE_FT','final_score':entry['entry_score']})}


def test_local_period_uses_bolivia_boundaries_and_version():
    data=ledger(sample())
    yesterday=scope('ayer')
    assert yesterday.includes(data)
    assert yesterday.description()['range_start_utc']=='2026-12-09T04:00:00+00:00'
    assert not yesterday.includes({**data,'entry_at':'2026-12-10T04:00:00+00:00'})
    assert not scope('hoy').includes(data)
    assert not yesterday.includes({**data,'engine_version':'3.3.0-FINAL-SHADOW'})
    assert scope().includes(data)


def test_sqlite_snapshot_releases_original_and_keeps_a_committed_wal_cut(tmp_path):
    path=tmp_path/'state.sqlite'
    with sqlite3.connect(path) as src:
        src.execute('PRAGMA journal_mode=WAL')
        src.execute('CREATE TABLE values_at_cut (x int)')
        src.execute('INSERT INTO values_at_cut VALUES(1)')
        src.commit()
        with private_report_copy(path) as (cut, metadata):
            assert metadata['source_released_before_analysis']
            src.execute('INSERT INTO values_at_cut VALUES(2)')
            src.commit()
            assert cut.execute('SELECT x FROM values_at_cut').fetchall()[0][0]==1
            assert cut.execute('SELECT COUNT(*) FROM values_at_cut').fetchone()[0]==1
            with pytest.raises(sqlite3.OperationalError):
                cut.execute('INSERT INTO values_at_cut VALUES(3)')
        assert src.execute('SELECT COUNT(*) FROM values_at_cut').fetchone()[0]==2


def test_exact_and_compatible_analysis_are_different_claims(tmp_path):
    s=Store(tmp_path/'state.sqlite')
    e=sample()
    ad={'policy':'MASTER_SHADOW_ADMISSION_3_4','by_brain':{'FT':{'allowed':True}},
        'review_disposition':'LOCAL_MASTER_NOT_REVIEWED'}
    obs=s.record_observation('fixtures/statistics',[{'tracked':True}],fixture_id=70,received_at=BEFORE)
    shot=s.add_snapshot(70,80,e['entry_score'],{'home':{'shots_total':6},'away':{'shots_total':4}},
                        received_at=BEFORE,provenance={'observation_id':obs})
    e['provenance']={'snapshot_id':shot,'observation_id':obs}
    payload={'fixture':e['fixture'],'versions':{'engine':VERSION},'fixture_state_sha256':'recorded',
             'data_provenance':{'snapshot_id':shot},'tactics':{'state':'recorded'},
             'master':{'shadow_admission':ad},
             'brains':{'FT':{'line':e['line'],'probability':e['probability'],'reason':'REFERENCE'}}}
    aid=s.decision(70,payload)
    with s.conn() as c:
        c.execute('UPDATE decision SET decided_at=? WHERE id=?',(BEFORE,aid))
        live={**e,'decision_trace':{'analysis_id':aid,'fixture_state_sha256':'recorded','snapshot_id':shot,
                                    'observation_id':obs,'master_admission':ad,'review_applied':False}}
        values=contract_bundle(c,[ledger(live),ledger(e,2)],[],scope(),decode_decision)
    exact, before=values
    assert exact['analisis']['estado']=='ENLACE_EXACTO'
    assert exact['tactica']=={'state':'recorded'}
    assert exact['observacion']['respuesta_estadistica']==[{'tracked':True}]
    assert exact['matematica']['estado']=='COINCIDE'
    assert exact['resultado']['comprobacion']=='COINCIDE'
    assert exact['resultado']['explicacion_del_desenlace']['causa_proxima']=='MARCADOR_SE_CONSERVO'
    assert exact['linea_de_tiempo'][-1]['momento']=='Liquidación registrada'
    assert before['analisis']['estado']=='ANALISIS_COMPATIBLE_SIN_ENLACE_DE_CONGELAMIENTO'
    assert before['tactica'] is None


def test_causal_report_flags_denied_and_missing_evidence_separately(tmp_path):
    s=Store(tmp_path/'state.sqlite')
    e=sample()
    e['decision_trace']={'master_admission':{'by_brain':{'FT':{'allowed':False}}}}
    with s.conn() as c:
        contracts=contract_bundle(c,[ledger(e)],[],scope(),decode_decision)
    report=causal(contracts,{'checks':[]},{'database':{'errors':[]}})
    assert {f['id'] for f in report}=={'AUTH-01','TRACE-01'}
    assert next(f['prioridad'] for f in report if f['id']=='AUTH-01')=='CRÍTICA'


def test_same_match_reentries_receive_one_match_weight():
    measures=stats([(100,.99,1),(100,.99,1),(100,.99,1),(200,.99,0)],bootstrap=True)
    assert measures['partidos']==2 and measures['contratos']==4
    assert measures['frecuencia_observada']==.5
    assert measures['brier']==.4901
    assert measures['intervalo_95_por_partido']


def test_math_separates_under_from_exact_stability():
    e=sample()
    e['line']=3.5
    p=math_trace(e,'UNDER_LINE',e['forecast'])
    q=math_trace(e,'NO_MORE_GOALS',e['forecast'])
    assert q['estado']=='COINCIDE'
    assert p['recalculada']>q['recalculada']
    assert p['estado']=='DISCREPA'


def test_quote_proof_requires_the_same_market_line_and_prior_receipt():
    entry={'price_at_entry':1.8,'price_time':BEFORE,'line':9.5,'price_observation_id':10,
           'selection':'OVER','price_market_id':33}
    quote={'fixture_id':70,'desk':'CORNERS','selection':'OVER','line':9.5,'price':1.8,
           'provider_timestamp':BEFORE,'observed_at':BEFORE,'market_id':'33',
           'market_name':'Total Corners','horizon':'REGULATION_90_PLUS','timestamp_verified':1}
    entry_time=datetime.fromisoformat(AT)
    assert quote_evidence(entry,'CORNERS',70,entry_time,{(70,10):[quote]})['estado']=='COTIZACION_COMPATIBLE_VINCULADA'
    wrong={**quote,'market_id':'31','observed_at':AFTER}
    assert quote_evidence(entry,'CORNERS',70,entry_time,{(70,10):[wrong]})['estado']=='OFERTA_ARCHIVADA_SIN_EVIDENCIA_COMPATIBLE'


def test_single_report_archives_requested_documents_and_protects_secrets(tmp_path):
    root=tmp_path/'release'
    root.mkdir()
    (root/'VERSION.json').write_text(json.dumps({'version':VERSION}))
    key='fixture-test-secret-97286'
    (root/'.env').write_text('JE_OPENAI_KEY='+key+'\n')
    s=Store(root/'next_demo.sqlite')
    e=sample()
    d=ledger(e)
    d.pop('engine_version')
    with s.conn() as conn:
        conn.execute('INSERT INTO decision_event_v3 ('+','.join(d)+') VALUES ('+','.join('?' for _ in d)+')',tuple(d.values()))
        conn.execute('INSERT INTO event_log(created_at,code,fixture_id,info_json) VALUES(?,?,?,?)',
                     (AT,'FIXTURE_ANALYSIS_FAILED',70,jd({'secret':key,'file':'engine.py','message':'Leak '+key})))
    before=sha256(s.path.read_bytes()).hexdigest()
    phases=[]
    result=build_reports(root,SimpleNamespace(db=str(s.path),base_url=None,no_runtime=True,
                         fixture=None,period='historico',analysis_version=VERSION),progress=phases.append)
    assert sha256(s.path.read_bytes()).hexdigest()==before
    assert result['report']['total_intelligence']['contratos']==1
    assert not result['report']['database']['errors']
    assert phases==['INVENTARIO','CAPTURA_SQLITE','TRAZABILIDAD_Y_CALIBRACION','EMPAQUETADO']
    with ZipFile(result['zip_path']) as archive:
        expected=('INFORME_EJECUTIVO.md','INFORME_TECNICO_INTEGRAL.md','DIAGNOSTICO_CAUSAL.md',
                  'AUDITORIA_ARQUITECTURA.md','DIAGNOSTICO_GOLES.md','DIAGNOSTICO_FT.md',
                  'DIAGNOSTICO_CORNERS.md','DIAGNOSTICO_OPENAI_MASTER.md','INFORME_CALIBRACION.md',
                  'MATRIZ_CUMPLIMIENTO_PROTOCOLos.csv','PLAN_CORRECTIVO_PRIORIZADO.md','INDICE.md')
        for filename in expected:
            assert 'DIAGNOSTICO/'+filename in archive.namelist()
        assert all(key.encode() not in archive.read(i) for i in archive.namelist())
        assert archive.testzip() is None


def test_redaction_masks_credentials_in_nested_strings():
    credential='local-secret-4720'
    safe=redact({'history':('logged '+credential, '{"authorization":"private"}')},[credential])
    assert credential not in str(safe)
    assert 'private' not in str(safe)
