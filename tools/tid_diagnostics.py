"""Evidence-based incidents, component activity, protocol compliance and recovery."""
from __future__ import annotations

from collections import Counter, defaultdict
from tools.audit_evidence import as_dict, digest, table_names, timestamp
from elite_next.opportunity_sampling_v31 import hash_value
from tools.tid_forensics import keyed, linked_reviews
from tools.tid_metrics import matched_ai, probability, report as calibration_report

STATUS_OK = 'Cumplido y comprobado'
STATUS_PENDING = 'Implementado, pendiente de validación'
STATUS_PARTIAL = 'Cumplido parcialmente'
STATUS_FAIL = 'Incumplido'
STATUS_UNKNOWN = 'No verificable con la evidencia disponible'


def timed_rows(conn, available, table, column, scope, *, fixture_scope=True):
    if table not in available:
        return
    # Date membership is evaluated against the same normalized UTC clock used for contracts.
    for row in conn.execute(f'SELECT * FROM "{table}"'):
        if fixture_scope and scope.fixture_id is not None and 'fixture_id' in row.keys() and row['fixture_id'] != scope.fixture_id:
            continue
        if scope.includes_time(row[column]):
            yield dict(row)


def retained_observations(conn, scope):
    available = table_names(conn)
    events = list(timed_rows(conn, available, 'event_log', 'created_at', scope))
    checks = list(timed_rows(conn, available, 'ai_recheck', 'created_at', scope, fixture_scope=False))
    # A check opened before the report period can still overlap a selected contract.
    if scope.period != 'all' and 'ai_recheck' in available:
        checks = [dict(r) for r in conn.execute('SELECT * FROM ai_recheck')
                  if (t := timestamp(r['created_at'])) and t <= scope.requested_at]
    collaboration = list(timed_rows(conn, available, 'ai_collaboration', 'created_at', scope))
    calls = list(timed_rows(conn, available, 'ai_attempt', 'created_at', scope))
    dos = keyed(conn, available, 'ai_dossier_v3', 'call_id', [a['call_id'] for a in calls])
    reviews = linked_reviews(conn, available, [a['call_id'] for a in calls])
    ai_log = []
    for a in calls:
        d, reply = dos.get(a['call_id'], {}), reviews.get(a['call_id'], {})
        payload = d.get('payload_json')
        response = as_dict(reply.get('payload_json'))
        valid_bytes = isinstance(payload, str) and digest(payload) == d.get('content_hash')
        ai_log.append({'llamada':a, 'dossier_sha256':d.get('content_hash'), 'dossier_utc':d.get('captured_at'),
                       'decision_digest':d.get('decision_digest'), 'hash_verificado':valid_bytes,
                       'expediente':as_dict(payload) if valid_bytes else None, 'respuesta':response or None,
                       'razonamiento_registrado':response.get('reasoning') or response.get('reasoning_effort'),
                       'estado_traza_respuesta':'VINCULADA_POR_LLAMADA' if reply else 'SIN_RESPUESTA_VINCULADA'})
    requests = Counter()
    for row in timed_rows(conn, available, 'call_log', 'called_at', scope):
        requests[(str(row.get('provider')), str(row.get('endpoint')), str(row.get('status')))] += 1
    return {
        'events':events, 'checks':checks, 'collaboration':collaboration, 'ai':ai_log,
        'provider_counts':[{'proveedor':p,'endpoint':e,'estado':s,'n':n} for (p,e,s),n in sorted(requests.items())],
        'scope':'CONTEOS DE TABLAS OPERATIVAS POR FECHA; VERSIÓN SOLO SI LA FILA LA REGISTRA',
        'collaboration_counts':dict(Counter(str(r.get('phase')) for r in collaboration)),
    }


def recovery(evidence, scope):
    records = []
    excluded = Counter()
    for kind in ('sample_1b','policy_1c'):
        groups = evidence.get(kind + '_groups.jsonl', ())
        labels = {}
        for row in evidence.get(kind + '_labels.jsonl', ()):
            gid = row['group_id']
            if gid not in labels or row['id'] > labels[gid]['id']:
                labels[gid] = row
        for group in groups:
            if scope.fixture_id is not None and group.get('fixture_id') != scope.fixture_id:
                continue
            if not scope.includes_time(group.get('decided_at')):
                continue
            label = labels.get(group['id'], {})
            decided, captured, seal, labeled = map(timestamp, (
                group.get('decided_at'), group.get('captured_at'), group.get('sealed_at'), label.get('recorded_at')))
            material = as_dict(group.get('evidence_json'))
            label_material = as_dict(label.get('evidence_json'))
            if group.get('brain') == 'CORNERS':
                observed = timestamp(label_material.get('corners_verified_at'))
            else:
                observed = timestamp(label_material.get('score_verified_at') or label_material.get('result_verified_at')
                                     or label_material.get('certified_at') or label_material.get('verified_at'))
            valid_hash = False
            if label.get('evidence_hash') and isinstance(label.get('evidence_json'),str):
                try:
                    # sample_1b signs the state and canonical evidence together,
                    # not the JSON text in the evidence column in isolation.
                    valid_hash = hash_value([label.get('state'),label_material]) == label['evidence_hash']
                except (TypeError, ValueError):
                    pass
            linked = group.get('primary_link') == 'HASH_MATCH'
            ordered = bool(decided and captured and seal and labeled and decided <= captured <= seal < labeled)
            prospective = bool(group.get('included') and ordered and linked and valid_hash and observed and seal < observed <= labeled)
            valid_outcome = prospective and label.get('state') in ('WON','LOST','SUCCESS','FAILURE')
            disposition = ('CIERRE_PROSPECTIVO_VINCULADO' if valid_outcome else
                           'CAPTURA_SELLADA_CIERRE_PENDIENTE_DE_PRUEBA' if ordered and linked else 'EVIDENCIA_PARCIAL')
            excluded[disposition] += 1
            records.append({'id':f'{kind}:{group["id"]}','fixture_id':group.get('fixture_id'),
                            'cerebro':group.get('brain'),'decision_id':group.get('decision_id'),
                            'firma_analisis':group.get('analysis_hash'),'decidido_utc':group.get('decided_at'),
                            'capturado_utc':group.get('captured_at'),'sellado_utc':group.get('sealed_at'),
                            'motivo':as_dict(group.get('strata_json')).get('reason') or material.get('reason_codes'),
                            'evidencia_original':material,'probabilidad_muestreo':{
                                'numerador':group.get('inclusion_n'),'denominador':group.get('inclusion_d')},
                            'incluido':bool(group.get('included')), 'etiqueta':label.get('state') or group.get('label_state'),
                            'etiqueta_utc':label.get('recorded_at'),'etiqueta_evidencia':label_material,
                            'enlace_al_principal':group.get('primary_link'),'estado_auditoria':disposition})
    return {'registros':records,'estados':dict(excluded),
            'etiquetas_reportadas':dict(Counter(r['etiqueta'] or 'SIN_ETIQUETA' for r in records)),
            'candidatos_para_evaluar':excluded['CIERRE_PROSPECTIVO_VINCULADO'],
            'alcance':'Grupos retenidos en las bases de investigación. La captura y el cierre deben ser cronológicos.',
            'entrenamiento_aprobado':False}


def certified_timing(evidence, contracts):
    captures = {c['clave_contrato']:c for c in contracts if c['cerebro'] == 'GOLES' and c['clave_contrato']}
    result = []
    for r in evidence.get('temporal_v32_captures.jsonl', ()):
        contract = captures.get(r.get('event_key'))
        label = as_dict(r.get('label'))
        seal, closed = timestamp(r.get('sealed_at')), timestamp(label.get('source_settled_at'))
        before = timestamp((contract or {}).get('entrada_utc'))
        observed = timestamp(r.get('recorded_at'))
        if not (contract and r.get('eligible') and type(r['entry_id']) is int and r['entry_id'] == contract['fila_sqlite']
                and r.get('engine_version') == contract['version'] and observed and before and seal and closed
                and before <= observed <= seal < closed and label.get('source_settled_at') == contract['resultado']['cierre_utc']
                and label.get('status') == contract['resultado']['estado'] and contract['resultado']['comprobacion'] == 'COINCIDE'):
            continue
        chronology = as_dict(label.get('timing'))
        labels = as_dict(chronology.get('horizons'))
        preds = as_dict(as_dict(r.get('hypothesis_json')).get('horizons'))
        for span in (5, 10, 15):
            y, p = labels.get(str(span)), as_dict(preds.get(str(span)))
            if type(y) is int and y in (0, 1) and probability(p.get('p_reference')):
                result.append({'id':contract['id'],'fixture_id':contract['partido_id'],'minutos':span,
                               'version':contract['version'],'modo':contract['modo'],'y':y,
                               'p_reference':p['p_reference'],'p_xg_challenger':p.get('p_xg_challenger'),
                               'p_pressure_challenger':p.get('p_pressure_challenger'),
                               'antelacion_minutos':chronology.get('delay'),'sello_utc':r['sealed_at'],'cierre_utc':label['source_settled_at']})
    return result


def cross_brain(contracts):
    groups = defaultdict(dict)
    for c in contracts:
        score = c['marcador']
        line = c['entrada'].get('line')
        capture = c['captura']['id']
        if not (c['analisis']['estado']=='ENLACE_EXACTO' and c['captura']['enlace_verificado'] and capture
                and c['modelo'] and probability(c['probabilidad'])
                and all(type(score.get(side)) is int for side in ('home','away'))):
            continue
        target = score['home'] + score['away'] + .5
        if c['evento'] not in ('GOALS_OVER','NO_MORE_GOALS') or line != target:
            continue
        k=(c['partido_id'],c['version'],c['modo'],c['horizonte'],c['modelo'],c['minuto'],
           score['home'],score['away'],capture,c['analisis']['id'])
        groups[k].setdefault(c['evento'],c)
    return [{'goles':g['GOALS_OVER']['id'], 'ft':g['NO_MORE_GOALS']['id'],
             'suma_probabilidades':round(g['GOALS_OVER']['probabilidad']+g['NO_MORE_GOALS']['probabilidad'],8)}
            for g in groups.values() if 'GOALS_OVER' in g and 'NO_MORE_GOALS' in g]


def causal(contracts, observed, report):
    items=[]
    n=len(contracts)

    def add(code, comp, expected, actual, location, rows, denominator, certainty, impact, priority, solution, test, risk):
        if rows:
            items.append({'id':code,'componente':comp,'esperado':expected,'observado':actual,
                          'archivo_funcion':location,'evidencia':rows[:100],
                          'frecuencia':{'casos':len(rows),'evaluados':denominator},
                          'certeza_causa':certainty,'impacto':impact,'prioridad':priority,
                          'solucion':solution,'prueba':test,'riesgo':risk})

    checks=defaultdict(list)
    for task in observed['checks']:
        checks[task['fixture_id']].append(task)

    denied=[]; overlap=[]; unauditable=[]; late=[]; drift=[]; authority_mismatch=[]
    for c in contracts:
        auth=as_dict(as_dict(c['master']['autorizacion']).get('by_brain')).get(c['cerebro']) or {}
        ref={'contrato':c['id'],'partido_id':c['partido_id'],'version':c['version']}
        if auth.get('allowed') is False:
            denied.append({**ref,'autorizacion':auth})
        if c['master'].get('coincide_con_analisis') is False:
            authority_mismatch.append({**ref,'analisis_id':c['analisis']['id']})
        if not auth or c['analisis']['estado'] != 'ENLACE_EXACTO':
            unauditable.append({**ref,'analisis':c['analisis']['estado'],'autorizacion_conservada':bool(auth)})
        if 'CAPTURA_POSTERIOR_O_DE_OTRO_PARTIDO' in c['faltantes'] or c['analisis']['estado']=='ANALISIS_POSTERIOR_O_DE_OTRO_PARTIDO' or (
            c['observacion'] and c['observacion']['fixture_id']==c['partido_id'] and
            c['observacion']['sha256_coincide'] and not c['observacion']['anterior_a_entrada']):
            late.append({**ref,'analisis':c['analisis'],'observacion_id':(c['observacion'] or {}).get('id')})
        if c['openai']['aplicada_reportada'] is True and not c['openai']['aplicada_acreditada']:
            drift.append({**ref,'llamada':c['openai']['llamada_id'],'estado':c['openai']['estado_al_congelar']})
        at=timestamp(c['entrada_utc'])
        for task in checks[c['partido_id']]:
            requested, finished=timestamp(task.get('created_at')),timestamp(task.get('finished_at'))
            if at and requested and requested<=at and ((finished and at<finished) or (not finished and task.get('status')=='PENDING')):
                overlap.append({**ref,'comprobacion':task.get('dossier_hash'),'inicio_utc':task.get('created_at'),
                                'fin_utc':task.get('finished_at'),'estado_en_el_corte':task.get('status')})
                break
    add('AUTH-01','MasterDecisionAI','Toda entrada experimental requiere autorización positiva',
        'Contrato congelado con autorización explícita negativa','elite_next/event_ledger.py · freeze_event',
        denied,n,'CONFIRMADA_EN_REGISTRO','Entrada registrada pese a rechazo de Master','CRÍTICA',
        'Reproducir el camino de persistencia y bloquear la transición cuando el veredicto es negativo.',
        'Insertar una autorización negativa en la prueba de integración y verificar ausencia de la fila.',
        'Bajo si se restringe a nuevas entradas; preservar historial.')
    add('AUTH-02','Comprobaciones','La comprobación bloquea el congelamiento desde su solicitud hasta su cierre',
        'Entrada en un intervalo con comprobación registrada como activa','elite_next/engine.py · process_rechecks; elite_next/event_ledger.py · freeze_event',
        overlap,n,'PROBABLE; CONCILIAR RELOJ Y VERSIÓN DEL PROCESO','Riesgo de congelar evidencia pendiente','ALTA',
        'Reproducir el solapamiento con petición detenida y cotejar el reloj de ambos registros.',
        'Suspender la respuesta de red, volver a evaluar y comprobar que SQLite mantiene la fila pendiente.',
        'Una regla general podría retrasar entradas válidas si el proveedor deja tareas huérfanas.')
    add('AUTH-03','Contrato y análisis','La autorización congelada coincide con el análisis persistido',
        'Difieren las decisiones en dos registros vinculados por ID y estado','elite_next/event_ledger.py · freeze_event',
        authority_mismatch,sum(c['master'].get('coincide_con_analisis') is not None for c in contracts),
        'DISCREPANCIA CONFIRMADA; INVESTIGAR ESCRITURA','Invalida la atribución de Master','CRÍTICA',
        'Cotejar ambos registros y probar la transacción de congelamiento.',
        'Cambiar el veredicto entre archivar y congelar; la inserción debe bloquearse.',
        'Conservar las entradas originales para reconstruir la secuencia.')
    add('TRACE-01','Cadena de mando','Cada contrato conserva autorización y enlace exacto a su análisis',
        'Falta al menos uno de los enlaces exigidos para esta auditoría','elite_next/results.py · freeze',
        unauditable,n,'DESCONOCIDA; PUEDE SER FORMATO HISTÓRICO O CORTE INCOMPLETO',
        'Impide atribuir la autorización de los casos afectados','MEDIA',
        'Capturar nuevas entradas con los identificadores persistentes y conservar los expedientes históricos.',
        'Cotejar ID, huella del estado y momento del análisis con el próximo contrato.',
        'Asignar retrospectivamente identificadores puede producir trazabilidad falsa.')
    add('TRACE-02','Reloj de evidencia','La entrada solo puede referirse a evidencia anterior del mismo partido',
        'Referencia temporal incompatible o hacia otro partido','elite_next/storage.py · add_snapshot; elite_next/results.py · freeze',
        late,n,'INCOMPATIBILIDAD CONFIRMADA; ORIGEN PENDIENTE','Riesgo de usar información posterior o de otro partido','ALTA',
        'Confrontar los IDs con timestamp del proveedor, sesión y reloj usado para congelar.',
        'Repetir dos capturas de partidos diferentes y una observación tardía.',
        'Distinguir recepción tardía de errores de zona horaria antes de ajustar umbrales.')
    add('AI-01','OpenAI y Master','Toda revisión aplicada debe conservar solicitud, respuesta y huellas vigentes',
        'La entrada indica revisión aplicada y faltan enlaces que lo acrediten','elite_next/openai_review.py · review; elite_next/storage.py · verified_review_dossier',
        drift,n,'DESCONOCIDA; NO EQUIVALE A ERROR DE OPENAI','Impide atribuir la influencia de la IA','MEDIA',
        'Recuperar intento, expediente y respuesta por el identificador de llamada.',
        'Probar una revisión exitosa, una incompatible y una que llega tras una corrección de marcador.',
        'Una clave histórica sin expediente completo debe conservar su estado indeterminado.')
    prices=[{'contrato':c['id'],'verificacion':c['verificacion_cuota']} for c in contracts
            if c['verificacion_cuota']['estado']=='OFERTA_ARCHIVADA_SIN_EVIDENCIA_COMPATIBLE']
    add('MARKET-01','Cuotas','La referencia de precio corresponde al mismo contrato y existía al congelar',
        'Hay registros de la observación citada pero ninguno coincide con la cuota congelada',
        'elite_next/markets.py · select_quote; elite_next/results.py · freeze',prices,
        sum(c['verificacion_cuota']['estado'] in ('COTIZACION_COMPATIBLE_VINCULADA','OFERTA_ARCHIVADA_SIN_EVIDENCIA_COMPATIBLE') for c in contracts),
        'DIFERENCIA EN EL CORTE; PUEDE FALTAR UNA FILA DEL MERCADO',
        'Impide certificar precio de entrada','MEDIA','Cotejar hora, línea, periodo y huella de la respuesta original.',
        'Simular dos líneas y una cuota tardía para el mismo partido.',
        'El cambio debe conservar el contrato emitido y su resultado.')
    math_rows=[{'contrato':c['id'],'delta':c['matematica']['diferencia'],'modelo':c['modelo']} for c in contracts if c['matematica']['estado']=='DISCREPA']
    add('MATH-01','Probabilidades','La fórmula del contrato coincide con los escenarios congelados',
        'Diferencia superior a la tolerancia de 0,000001','elite_next/models.py · goal_forecast y corners_forecast; elite_next/results.py · freeze',
        math_rows,sum(c['matematica']['estado'] in ('DISCREPA','COINCIDE') for c in contracts),
        'DIFERENCIA ARITMÉTICA CONFIRMADA; REVISAR CAPAS DE AJUSTE',
        'Puede alterar selección y calibración','ALTA','Rastrear la transformación entre cálculo y congelamiento.',
        'Reproducir el mismo evento y conservar la regla de ajuste si fue explícita y verificable.',
        'Cambiar la fórmula sin encontrar la transformación rompería el contrato reproducible.')
    settlement=[{'contrato':c['id'],'fuente':c['resultado']['detalle'].get('source')} for c in contracts if c['resultado']['comprobacion']=='DISCREPA']
    add('SET-01','Liquidación','El resultado se reproduce con el contrato original y la evidencia reglamentaria',
        'Resultado incompatible con la regla aritmética registrada','elite_next/event_ledger.py · settle_events',
        settlement,sum(c['resultado']['comprobacion'] in ('COINCIDE','DISCREPA') for c in contracts),
        'DISCREPANCIA CONFIRMADA EN EL CORTE','Distorsiona aciertos y entrenamiento','CRÍTICA',
        'Auditar cada discrepancia desde la primera certificación y registrar la revisión por separado.',
        'Liquidar un caso OVER, un UNDER y una revisión con la entrada inmutable.',
        'Conservar el cierre histórico y emitir evidencia de revisión.')
    comparisons=cross_brain(contracts)
    conflicting=[r for r in comparisons if abs(r['suma_probabilidades']-1)>1e-6]
    add('FT-01','GOLES y FT','Eventos complementarios con escenario, captura y modelo idénticos suman uno',
        'Suma incompatible para el mismo evento y su complemento','elite_next/models.py · goal_forecast; elite_next/brains.py · evaluate',
        conflicting,len(comparisons),'DIFERENCIA CONFIRMADA; TRANSFORMACIÓN POR IDENTIFICAR',
        'Afecta interpretación conjunta','ALTA','Aislar la función que ajustó la probabilidad antes del congelamiento.',
        'Evaluar ambos cerebros con los mismos datos y verificar complementariedad solo para la línea equiparable.',
        'Líneas UNDER diferentes pueden acertar aunque haya otro gol.')
    pending_rechecks=[{'contrato':c['id'],'motivo':c['diagnostico_cerebro']['reevaluacion']} for c in contracts
                      if c['cerebro']=='FT' and as_dict(c['diagnostico_cerebro'].get('reevaluacion')).get('decision')=='RECHECK']
    add('FT-02','FT','La política explícita de reevaluación condiciona el cierre de la candidatura',
        'Contrato conservado con decisión RECHECK en su propia evidencia','elite_next/coordination.py · authorize_shadow',
        pending_rechecks,sum(c['cerebro']=='FT' for c in contracts),
        'HECHO EN CONTRATO; VALIDAR POLÍTICA DE LA VERSIÓN',
        'Puede congelar estabilidad con peligro corroborado','ALTA',
        'Revisar el veredicto y el análisis exacto de los contratos listados.',
        'Reproducir la candidatura con y sin el riesgo temporal corroborado.',
        'Evitar retener cada recomendación genérica REASSESS_FT.')
    duplicates=defaultdict(list)
    for c in contracts:
        if c['registro'] != 'decision_event_v3' or not c['modelo'] or not c['marcador']:
            continue
        score=c['marcador']
        key=(c['partido_id'],c['version'],c['modo'],c['modelo'],c['cerebro'],c['evento'],c['horizonte'],
             c['entrada']['line'],score.get('home'),score.get('away'))
        duplicates[key].append(c)
    repeated=[{'contrato':g[0]['id'],'relacionados':[c['id'] for c in g[1:]],'clave_igual':len({c['clave_contrato'] for c in g})==1}
              for g in duplicates.values() if len(g)>1]
    add('DUP-01','Libro de contratos','Una misma identidad de evento se distingue de una reentrada material',
        'Grupos con partido, cerebro, modelo, línea y marcador iguales','elite_next/event_ledger.py · freeze_event',
        repeated,len(duplicates),'IDENTIDAD OBSERVADA; REVISAR SEMÁNTICA DE VERSIONES',
        'Puede sesgar la evaluación si se cuentan entradas como independientes','MEDIA',
        'Verificar el selector y el código de reentrada antes de retirar registros.',
        'Comparar un duplicado exacto con una reentrada por cambio material.',
        'La deduplicación retrospectiva puede eliminar eventos legítimos.')
    problems=report.get('database',{}).get('errors',[])
    add('CUT-01','SQLite','Se dispone de un corte coherente y legible para inspección',
        'La captura o la inspección de SQLite registró errores','tools/tid_scope.py · private_report_copy',
        [{'detalle':p} for p in problems],None,'CAUSA LIMITADA AL ERROR REGISTRADO','Auditoría incompleta','ALTA',
        'Recuperar SQLite y sus sidecars coherentes o repetir la copia cuando pueda estabilizarse.',
        'Ejecutar el diagnóstico y confirmar quick_check y los conteos por periodo.',
        'Trabajar sobre una copia y conservar WAL y SHM originales.')
    return items


def specialized(contracts, timing):
    result={}
    for brain in ('GOLES','FT','CORNERS'):
        rows=[c for c in contracts if c['cerebro']==brain]
        certified=[c for c in rows if c['resultado']['comprobacion']=='COINCIDE']
        result[brain]={
            'contratos':len(rows),'partidos':len({c['partido_id'] for c in rows}),
            'cierres_evaluables':len(certified),'partidos_cerrados':len({c['partido_id'] for c in certified}),
            'estados':dict(Counter(c['resultado']['estado'] for c in rows)),
            'motivos_registrados':dict(Counter(c['diagnostico_cerebro']['razon_registrada'] or 'SIN_MOTIVO_EXACTO' for c in rows)),
            'faltantes':dict(Counter(x for c in rows for x in c['faltantes'])),
            'fallos':[{k:c[k] for k in ('id','partido_id','version','minuto','probabilidad','marcador','faltantes')}
                      for c in certified if c['resultado']['estado']=='LOST'],
            'madurez':'EXPLORATORIA EN SHADOW' if certified else 'EVIDENCIA INSUFICIENTE',
            'promocion':False,
        }
        if brain=='GOLES':
            times={r['id']:r['antelacion_minutos'] for r in timing if type(r.get('antelacion_minutos')) is int}
            result[brain]['antelacion_reglamentaria']={
                'contratos_con_minuto_del_gol':len(times),'por_minuto':dict(sorted(Counter(times.values()).items()))}
        elif brain=='FT':
            result[brain]['contexto']={
                'recomendaciones':dict(Counter(c['diagnostico_cerebro']['recomendacion'] or 'SIN_COMPARADOR' for c in rows)),
                'alta_probabilidad_mayor_igual_070':sum(probability(c['probabilidad']) and c['probabilidad']>=.70 for c in rows),
                'fallos_alta_probabilidad':sum(c['resultado']['estado']=='LOST' and probability(c['probabilidad']) and c['probabilidad']>=.70 for c in certified),
                'riesgos':dict(Counter(r for c in rows for r in c['diagnostico_cerebro']['riesgos'] or []))}
        else:
            result[brain]['mercado_y_memoria']={
                'estados':dict(Counter(c['diagnostico_cerebro']['estado_mercado'] or 'SIN_ESTADO' for c in rows)),
                'dos_adicionales':sum(c['diagnostico_cerebro']['linea_fija_observada'] is True for c in rows),
                'con_ventana_usada':sum(type(c['diagnostico_cerebro']['ventana_usada']) is int for c in rows),
                'cuotas_cotejadas':dict(Counter(c['verificacion_cuota']['estado'] for c in rows)),
                'con_alternativas':sum(bool(c['diagnostico_cerebro']['alternativas']) for c in rows)}
    return result


def compliance(contracts, items, report, observed, labs, timing):
    findings={r['id'] for r in items}
    n=len(contracts)
    conditions=[
        ('P01','Filtro mundial y adquisición en presupuesto','elite_next/engine.py · discover; elite_next/scanner.py',
         STATUS_PARTIAL if observed['provider_counts'] else STATUS_PENDING,'Llamadas por proveedor y estado de cobertura registrados. Los límites necesitan presupuesto y contadores compatibles.'),
        ('P02','DataTruth y captura bilateral anterior a la entrada','elite_next/datatruth.py · evaluate; elite_next/storage.py · add_snapshot',
         STATUS_FAIL if 'TRACE-02' in findings else STATUS_OK if n and all(c['captura']['enlace_verificado'] for c in contracts) else STATUS_PARTIAL if n else STATUS_UNKNOWN,'Cotejo de ID, partido y recepción de captura en cada expediente.'),
        ('P03','Master autoriza todas las entradas y conserva los bloqueos','elite_next/event_ledger.py · freeze_event',
         STATUS_FAIL if {'AUTH-01','AUTH-03'}&findings else STATUS_PARTIAL if {'TRACE-01','AUTH-02'}&findings else STATUS_OK if n else STATUS_PENDING,'Autorizaciones exactas y solapamiento con comprobaciones registrados.'),
        ('P04','GOLES evalúa final reglamentario y horizontes 5/10/15','elite_next/temporal_v32.py · hypothesis; elite_next/temporal_runtime_v32.py',
         STATUS_OK if {r['minutos'] for r in timing}=={5,10,15} else STATUS_PARTIAL if timing else STATUS_PENDING,'Sellos compatibles con etiquetas posteriores y muestras por horizonte.'),
        ('P05','FT diferencia estabilidad exacta de UNDER y reevalúa riesgo material','elite_next/temporal_v32.py · ft_admission_review',
         STATUS_FAIL if 'FT-02' in findings else STATUS_PARTIAL if any(c['cerebro']=='FT' for c in contracts) else STATUS_PENDING,'Contratos FT, reevaluaciones y capacidad para reproducir su regla.'),
        ('P06','CÓRNERS conserva cuotas exactas, mercado, horizonte y alternativas','elite_next/markets.py · select_quote; elite_next/market_assessment.py',
         STATUS_PARTIAL if any(c['cerebro']=='CORNERS' for c in contracts) else STATUS_PENDING,'Cuotas y memoria por contrato con estado explícito de ausencia.'),
        ('P07','OpenAI consume presupuesto y vincula cada revisión aplicable al expediente','elite_next/openai_review.py · review; elite_next/storage.py · verified_review_dossier',
         STATUS_PARTIAL if 'AI-01' in findings else STATUS_OK if any(c['openai']['aplicada_acreditada'] for c in contracts) else STATUS_PENDING,'Intentos, resultados, integridad y vigencia de la revisión.'),
        ('P08','Seguimiento provisional y liquidación certificada preservan la entrada','elite_next/event_ledger.py · observe_progress y settle_events',
         STATUS_FAIL if 'SET-01' in findings else STATUS_OK if n and all(c['resultado']['comprobacion']=='COINCIDE' for c in contracts) else STATUS_PARTIAL if n else STATUS_PENDING,'Reproducción con contrato, fuente y marcador originales.'),
        ('P09','Evaluación separada por versión, mercado y partido','tools/tid_metrics.py · report',
         STATUS_OK if n else STATUS_PENDING,'Métricas estratificadas y ponderadas por partido con tamaños efectivos.'),
        ('P10','Recovery conserva descartes y sellos anteriores al resultado','tools/collect_opportunity_sample_v31.py; tools/tid_diagnostics.py · recovery',
         STATUS_PARTIAL if labs['registros'] else STATUS_UNKNOWN,'Grupos vinculados y límites de verificación publicados.'),
        ('P11','Auditoría en copia privada sin acciones de proveedor','tools/tid_scope.py · private_report_copy',
         STATUS_OK if report.get('database',{}).get('snapshot',{}).get('source_released_before_analysis') else STATUS_UNKNOWN,'Método de captura registrado para este informe.'),
        ('P12','Promoción con prueba cronológica y prospectiva separada','elite_next/learned_models.py; tools/tid_metrics.py',
         STATUS_PENDING,'Las métricas del informe son descriptivas y las hipótesis se conservan en SHADOW.'),
        ('P13','Informe por periodo, modo y versión con faltantes explícitos','tools/tid_scope.py · Scope.includes; tools/tid_forensics.py',
         STATUS_OK if report.get('database',{}).get('integrity')=='ok' else STATUS_UNKNOWN,'Límites UTC, corte de datos y catálogo de versiones en el índice.'),
        ('P14','Seguridad de credenciales y prioridad a la evidencia almacenada','tools/diagnostic_core_r5.py · redact y fetch_runtime',
         STATUS_PENDING,'Exportación saneada y acceso GET de diagnóstico limitado a localhost.'),
        ('P15','Autodiagnóstico de componentes con atribución verificable','tools/tid_reports.py · components',
         STATUS_OK if report.get('architecture',{}).get('files') else STATUS_UNKNOWN,'Inventario, fórmulas conocidas, llamadores y trazas con versión atribuible.'),
        ('P16','Causa, frecuencia, solución, verificación y riesgo por hallazgo','tools/tid_diagnostics.py · causal',
         STATUS_OK if items else STATUS_PENDING,'La matriz incluye denominador observable y enlaza los registros de cada hallazgo.'),
        ('P17','Progreso de generación y ZIP íntegro','elite_next/app.py · run_diagnostic; tools/diagnostic_core_r5.py · publish_report',
         STATUS_PENDING,'Etapas de progreso, índice de expedientes y prueba CRC de empaquetado.'),
    ]
    return [{'id':i,'requisito':q,'ubicacion':f,'estado':s,'evidencia':e} for i,q,f,s,e in conditions]


def audit(contracts, evidence, observed, scope, report):
    labels=certified_timing(evidence,contracts)
    labs=recovery(evidence,scope)
    problems=causal(contracts,observed,report)
    return {'alcance':scope.description(), 'contratos':len(contracts),
            'por_version':dict(Counter(c['version'] for c in contracts)),
            'evidencia_operativa':{'fuente':observed['scope'],'eventos':len(observed['events']),
                                  'llamadas_localizadas':observed['provider_counts'],'colaboracion':observed['collaboration_counts']},
            'especialidades':specialized(contracts,labels),'calibracion':calibration_report(contracts,labels),
            'openai':{'aplicadas_verificadas':sum(c['openai']['aplicada_acreditada'] for c in contracts),
                      'intentos_del_periodo':len(observed['ai']),'estados':dict(Counter(c['openai']['estado_al_congelar'] or 'SIN_TRAZA' for c in contracts)),
                      'comparacion':matched_ai(contracts)},
            'recovery':{k:v for k,v in labs.items() if k!='registros'},'causas':problems,
            'protocolos':compliance(contracts,problems,report,observed,labs,labels),
            'correspondencia_GOLES_FT':cross_brain(contracts)},labs['registros'],labels
