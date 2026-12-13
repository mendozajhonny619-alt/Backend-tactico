"""Reconstruct the information recorded at contract entry without replaying inference."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
import sqlite3

from elite_next.temporal_v32 import goal_chronology
from tools.audit_evidence import as_dict, decoded, digest, engine_version, reproduced_result, table_names, timestamp
from tools.tid_metrics import probability


def keyed(conn, available, table, column, ids):
    if table not in available:
        return {}
    target = sorted({i for i in ids if type(i) is int})
    result = {}
    for start in range(0, len(target), 300):
        batch = target[start:start + 300]
        sql = f'SELECT * FROM "{table}" WHERE "{column}" IN ({",".join("?" for _ in batch)})'
        result.update((r[column], dict(r)) for r in conn.execute(sql, batch))
    return result


def linked_reviews(conn, available, ids):
    result=keyed(conn,available,'ai_review_attempt_v34','call_id',ids)
    missing=sorted({i for i in ids if type(i) is int}-result.keys())
    if 'ai_review' not in available:
        return result
    key="CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.dossier_call_id') END"
    for start in range(0,len(missing),300):
        batch=missing[start:start+300]
        sql=f"SELECT *, {key} AS call_id FROM ai_review WHERE ({key}) IN ({','.join('?' for _ in batch)})"
        for row in conn.execute(sql,batch):
            result.setdefault(row['call_id'],dict(row))
    return result


def recorded_quotes(conn, available, ids):
    groups=defaultdict(list)
    if 'market_observation' not in available:
        return groups
    schema={row[1] for row in conn.execute('PRAGMA table_info(market_observation)')}
    if 'observation_id' not in schema:
        return groups
    ids=sorted({v for v in ids if type(v) is int})
    for start in range(0,len(ids),300):
        batch=ids[start:start+300]
        query=f"SELECT * FROM market_observation WHERE observation_id IN ({','.join('?' for _ in batch)})"
        for quote in conn.execute(query,batch):
            groups[(quote['fixture_id'],quote['observation_id'])].append(dict(quote))
    return groups


def quote_evidence(entry, brain, fid, entry_time, groups):
    from elite_next.markets import REGULATION, quote_horizon

    def check(reference, selection):
        if reference['price'] is None:
            return {'estado':'SIN_CUOTA_AL_CONGELAR'}
        obs=reference['observation_id']
        candidates=groups.get((fid,obs),[])
        desk='CORNERS' if brain=='CORNERS' else 'GOLES'
        for r in candidates:
            age=seconds_between(r.get('provider_timestamp'),entry_time)
            if (r['desk']==desk and r['selection']==selection and r['line']==reference['line']
                and r['price']==reference['price'] and quote_horizon(r)==REGULATION
                and str(r.get('market_id'))==str(reference['market_id'])
                and age is not None
                and r.get('provider_timestamp')==reference['time'] and r.get('timestamp_verified')
                and same_fixture_time(r,fid,'observed_at',entry_time)):
                return {'estado':'COTIZACION_COMPATIBLE_VINCULADA','observacion_id':obs,
                        'huella_de_precio':r.get('fingerprint'),'edad_s':age}
        return {'estado':'OFERTA_ARCHIVADA_SIN_EVIDENCIA_COMPATIBLE' if candidates else 'FUENTE_DE_PRECIO_SIN_VINCULO',
                'observacion_id':obs}

    main=check({'price':entry.get('price_at_entry'),'line':entry.get('line'),
                'time':entry.get('price_time'),'observation_id':entry.get('price_observation_id'),
                'market_id':entry.get('price_market_id')},entry.get('selection'))
    alternatives=[]
    for option in as_dict(entry.get('market_shadow')).get('offers') or []:
        quote=as_dict(option.get('quote'))
        alternatives.append({'linea':option.get('line'),**check({'price':quote.get('odds'),
            'line':option.get('line'),'time':quote.get('source_updated_at'),'observation_id':quote.get('observation_id'),
            'market_id':quote.get('market_id')},
            option.get('selection'))})
    return {**main,'alternativas_verificadas':alternatives}


def identity(entry, row):
    return row.get('fixture_id'), row.get('brain'), engine_version(entry), entry.get('mode') or 'SIN_MODO_REGISTRADO'


def row_entry(row):
    return as_dict(row.get('entry_json') or row.get('frozen_json'))


def legacy_records(rows):
    """Only expose recorded legacy fields. Do not assign an engine version from folder name."""
    for original in rows:
        row = dict(original)
        frozen = row_entry(row)
        for field in ('line', 'probability', 'entry_minute', 'selection', 'mode'):
            if field not in frozen and row.get(field) is not None:
                frozen[field] = row[field]
        if 'entry_score' not in frozen and row.get('entry_home') is not None and row.get('entry_away') is not None:
            frozen['entry_score'] = {'home': row['entry_home'], 'away': row['entry_away']}
        row['entry_json'] = json.dumps(frozen, ensure_ascii=False)
        row['engine_version'] = engine_version(frozen)
        row['registro'] = 'candidate_result'
        yield row


def same_fixture_time(row, fid, field, entry_time):
    observed = timestamp(row.get(field)) if row else None
    return bool(row and row.get('fixture_id') == fid and observed and entry_time and observed <= entry_time)


def seconds_between(a, b):
    left, right = timestamp(a), timestamp(b)
    return round((right - left).total_seconds(), 3) if left and right and right >= left else None


def compatible_analyses(conn, decoder, row, entry, snapshot_id, limit=12):
    """Bounded references for legacy entries. These never supply attributed inputs."""
    if not snapshot_id or not probability(entry.get('probability')):
        return []
    results=[]
    for found in conn.execute('SELECT id,decided_at,fixture_id,analysis_hash,payload_json '
                              'FROM decision WHERE fixture_id=? AND decided_at<=? '
                              'ORDER BY decided_at DESC,id DESC LIMIT ?',
                              (row['fixture_id'],row['entry_at'],limit)):
        payload, verification=decoder(conn,dict(found))
        a=as_dict(payload)
        f=as_dict(a.get('fixture'))
        d=as_dict(as_dict(a.get('brains')).get(row['brain']))
        if (as_dict(a.get('versions')).get('engine')==engine_version(entry) and
            as_dict(a.get('data_provenance')).get('snapshot_id')==snapshot_id and
            f.get('minute')==entry.get('entry_minute') and f.get('score')==entry.get('entry_score') and
            d.get('line')==entry.get('line') and d.get('probability')==entry.get('probability')):
            results.append({'id':found['id'],'decidido_utc':found['decided_at'],'sha256':found['analysis_hash'],
                            'verificacion_archivo':verification,'alcance':'COMPATIBLE; INFLUENCIA SIN ACREDITAR'})
    return results


def timeline(row, trace, observation, capture, ai, analysis, tracking):
    events=[
        ('Observación API', (observation or {}).get('received_at'), (observation or {}).get('id')),
        ('Captura normalizada', (capture or {}).get('received_at'), (capture or {}).get('id')),
        ('Análisis vinculado', analysis.get('decided_at'), analysis.get('id')),
        ('Solicitud registrada de OpenAI', ai['solicitud_utc'], ai['llamada_id']),
        ('Respuesta registrada de OpenAI', ai['respuesta_utc'], ai['llamada_id']),
        ('Veredicto al congelar', row.get('entry_at') if trace.get('master_admission') else None, trace.get('analysis_id')),
        ('Entrada congelada', row.get('entry_at'), row['id']),
        ('Última transición provisional conservada', tracking.get('transition_at'), row['id']),
        ('Liquidación registrada', row.get('settled_at'), row['id']),
    ]
    return [{'momento':name,'utc':at,'registro_id':ident}
            for name,at,ident in sorted((e for e in events if timestamp(e[1])),key=lambda e:timestamp(e[1]))]


def result_explanation(event, entry, outcome, verdict):
    if verdict!='COINCIDE':
        return {'causa_proxima':'CIERRE_NO_ACREDITADO_EN_EL_CORTE'}
    before, final=as_dict(entry.get('entry_score')),as_dict(outcome.get('final_score'))
    change=sum(final[side]-before[side] for side in ('home','away'))
    line=entry.get('line')
    if event=='CORNERS_OVER':
        return {'causa_proxima':'TOTAL_FINAL_VS_LINEA','linea':line,
                'corners_finales':outcome.get('final_corners'),'corners_entrada':entry.get('entry_corners_total')}
    if event=='NO_MORE_GOALS':
        return {'causa_proxima':'MARCADOR_SE_CONSERVO' if change==0 else 'GOL_ADICIONAL_ROMPIO_ESTABILIDAD',
                'goles_posteriores':change,'marcador_final':final}
    return {'causa_proxima':'TOTAL_REGLAMENTARIO_VS_LINEA','linea':line,
            'goles_posteriores':change,'marcador_final':final}


def receipt_observation(row, fid, entry_time, snapshot, decode_payload, conn):
    if not row:
        return None
    try:
        raw = decode_payload(conn, row)
        valid = digest(raw) == row.get('content_hash')
    except (sqlite3.Error, ValueError, UnicodeError, TypeError):
        valid = False
        raw = None
    temporal = same_fixture_time(row, fid, 'received_at', entry_time)
    return {'id': row['id'], 'fixture_id': row.get('fixture_id'), 'endpoint': row.get('endpoint'),
            'received_at': row.get('received_at'), 'sha256': row.get('content_hash'),
            'sha256_coincide': valid, 'anterior_a_entrada': temporal,
            'respuesta_estadistica': decoded(raw) if valid and temporal and row.get('endpoint') == 'fixtures/statistics' else None,
            'asignada_a_captura': (as_dict(snapshot.get('provenance_json')).get('observation_id') == row['id']) if snapshot else False,
            'procedencia': as_dict(row.get('provenance_json'))}


def replace_truth(frozen, analysis, field, default=None):
    if field in frozen and frozen[field] is not None:
        return frozen[field]
    return analysis.get(field, default)


def math_trace(entry, event, forecast):
    """Reproduce the probability from frozen Poisson scenarios when its event is explicit."""
    model = entry.get('model_version') or forecast.get('model_version')
    kind = ('ENTRENADOS_REGISTRADOS' if forecast.get('calibration_fitted') or forecast.get('artifact_id')
            else 'HEURISTICOS_DE_REFERENCIA' if isinstance(model, str) and 'REFERENCE_' in model
            else 'SIN_CLASIFICACION_DOCUMENTADA')
    recorded = entry.get('probability')
    scenarios = forecast.get('remaining_distribution')
    line, starting = entry.get('line'), as_dict(entry.get('entry_score'))
    used = {'modelo': model, 'tipo_parametros': kind, 'artifact_id': forecast.get('artifact_id'),
            'variables_registradas': forecast, 'escenarios': scenarios, 'recalculada': None, 'diferencia': None,
            'estado': 'ESCENARIOS_O_EVENTO_INSUFICIENTES'}
    if not isinstance(scenarios, list) or not scenarios or len(scenarios) > 64:
        return used
    rates = []
    for s in scenarios:
        if not isinstance(s, dict):
            return used
        mu = s.get('mu') if event == 'CORNERS_OVER' else (
            s['home'] + s['away'] if all(valid_count(s.get(k)) for k in ('home', 'away')) else None)
        if not valid_count(mu) or not probability(s.get('weight')):
            return used
        rates.append((s['weight'], mu))
    if not math.isclose(sum(weight for weight, _ in rates), 1, abs_tol=1e-5):
        return used
    from elite_next.models import poisson_tail
    if event == 'NO_MORE_GOALS':
        expected = sum(weight * math.exp(-mu) for weight, mu in rates)
        formula = 'Σ w·exp(−μ)'
    elif event in ('GOALS_OVER', 'CORNERS_OVER', 'UNDER_LINE') and valid_count(line) and line % 1 == .5:
        current = entry.get('entry_corners_total') if event == 'CORNERS_OVER' else (
            sum(starting[k] for k in ('home', 'away')) if all(type(starting.get(k)) is int for k in ('home', 'away')) else None)
        if type(current) is not int or current < 0:
            return used
        threshold = math.floor(line) - current + 1
        if not -120 <= threshold <= 120:
            return used
        over = sum(weight * poisson_tail(mu, threshold) for weight, mu in rates)
        expected = 1 - over if event == 'UNDER_LINE' else over
        formula = '1 − Σ w·P(Poisson(μ) ≥ k)' if event == 'UNDER_LINE' else 'Σ w·P(Poisson(μ) ≥ k)'
    else:
        return used
    delta = round(abs(expected - recorded), 8) if probability(recorded) else None
    return {**used, 'formula': formula, 'recalculada': round(expected, 8), 'diferencia': delta,
            'estado': 'COINCIDE' if delta is not None and delta <= 1e-6 else 'DISCREPA' if delta is not None else 'SIN_PROBABILIDAD'}


def valid_count(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 <= x <= 10000


def freeze_ai(entry, trace, dossier, attempt, review, entry_time, decoded_analysis):
    call_id = trace.get('review_dossier_call_id')
    raw = dossier.get('payload_json') if dossier else None
    fixed_dossier = bool(isinstance(raw, str) and digest(raw) == dossier.get('content_hash'))
    document = as_dict(raw)
    response = as_dict((review or {}).get('payload_json'))
    answer = as_dict(response.get('answer'))
    meta = as_dict(as_dict(decoded_analysis.get('openai')).get('detail'))
    when = response.get('reviewed_at') or (attempt or {}).get('finished_at') or (review or {}).get('created_at')
    age = seconds_between(when, entry.get('entry_at') or (entry_time.isoformat() if entry_time else None))
    linked = bool(call_id and fixed_dossier and dossier.get('fixture_id') == entry.get('fixture_id')
                  and trace.get('expected_review_digest') == dossier.get('decision_digest') == trace.get('review_evidence_digest')
                  and trace.get('review_dossier_sha256') == dossier.get('content_hash')
                  and review and review.get('status') == 'SUCCESS' and response.get('dossier_call_id') == call_id
                  and response.get('dossier_content_hash') == dossier.get('content_hash')
                  and meta.get('dossier_call_id') == call_id and meta.get('answer') == answer
                  and as_dict(decoded_analysis.get('openai')).get('valid_for_current_snapshot') is True
                  and attempt and attempt.get('outcome') == 'SUCCESS')
    applied = bool(trace.get('review_applied') is True and linked and age is not None and age <= 180)
    recorded_status = entry.get('openai_review_state_at_freeze') or entry.get('openai_status_at_freeze')
    admission = as_dict(trace.get('master_admission'))
    local = isinstance(admission.get('review_disposition'), str) and admission['review_disposition'].startswith('LOCAL_MASTER_')
    return {
        'llamada_id': call_id, 'estado_al_congelar': recorded_status, 'aplicada_reportada': trace.get('review_applied'),
        'aplicada_acreditada': applied, 'comparison_eligible': bool(applied or local and trace.get('review_applied') is False),
        'expediente_sha256': (dossier or {}).get('content_hash'), 'expediente_hash_valido': fixed_dossier,
        'dossier_exacto': document if fixed_dossier else None, 'campos_omitidos': document.get('omitted_sections'),
        'modelo': response.get('model') or (attempt or {}).get('model') or (review or {}).get('model'),
        'razonamiento_registrado': response.get('reasoning') or response.get('reasoning_effort') or document.get('reasoning'),
        'solicitud_utc': response.get('request_started_at') or (attempt or {}).get('created_at'),
        'respuesta_utc': when, 'edad_al_congelar_s': age, 'respuesta': answer or None,
        'evidencia_citada': answer.get('evidence_refs'), 'contradicciones': answer.get('contradictions'),
        'comprobacion': answer.get('check'), 'latencia_ms': response.get('response_latency_ms'),
        'tokens': response.get('usage'), 'coste_local_estimado_usd': response.get('local_estimated_usd'),
        'validacion_de_referencias': response.get('reference_validation'),
        'aportacion_comprobable': ('RECOMENDACION_VIGENTE_CONSUMIDA_POR_MASTER' if applied
                                    else 'ALCANCE_DE_APLICACION_NO_ACREDITADO'),
    }


def brain_facts(brain, entry, desk, analysis, moment):
    evidence = as_dict(entry.get('evidence')) or as_dict(desk.get('observed_evidence'))
    forecast = as_dict(entry.get('forecast')) or as_dict(desk.get('forecast'))
    ctx = as_dict(evidence.get('context_shadow'))
    windows = {span: as_dict(moment.get(span)) for span in ('5', '10', '15', 'adjacent_5')}
    base = {'razon_registrada': desk.get('reason'), 'evidencia_favorable_y_riesgos': evidence,
            'ventanas': windows, 'perfil_previo_usado': forecast.get('prior_source'),
            'calidad_tactica': as_dict(analysis.get('tactics')).get('quality')}
    if brain == 'GOLES':
        home, away = forecast.get('p_next_home'), forecast.get('p_next_away')
        measured = (('home' if home > away else 'away' if away > home else 'igual')
                    if probability(home) and probability(away) else None)
        base.update(equipo_mayor_probabilidad_de_siguiente_gol=measured,
                    p_siguiente_local=home, p_siguiente_visitante=away,
                    hipotesis_temporal=entry.get('temporal_prediction'),
                    criterio_anticipacion='Minutos del reloj del partido con cronología reconciliada')
    if brain == 'FT':
        base.update(equipos=ctx.get('teams'), recomendacion=ctx.get('recommendation'), riesgos=ctx.get('risks'),
                    reevaluacion=ctx.get('admission_review'), proyeccion_tactica=ctx.get('projection'),
                    estabilidad_certificada=ctx.get('qualified_calm'),
                    tiempo_restante=forecast.get('horizon'), linea_under_secundaria=desk.get('secondary_under'),
                    objetivo='Conservar el marcador exacto si el evento es NO_MORE_GOALS')
    if brain == 'CORNERS':
        current = entry.get('entry_corners_total')
        line = entry.get('line')
        needed = math.floor(line) - current + 1 if type(current) is int and valid_count(line) else None
        adj = windows['adjacent_5']
        delta = as_dict(as_dict(adj.get('rates_per_minute')).get('corners')).get('delta')
        trend = ('ACELERA' if delta > 1e-9 else 'DESACELERA' if delta < -1e-9 else 'ESTABLE'
                 ) if adj.get('verified') is True and as_dict(adj.get('verified_fields')).get('corners') is True and type(delta) in (int, float) and math.isfinite(delta) else 'SIN_INTERVALOS_VERIFICADOS'
        base.update(corners_entrada=current, corners_adicionales=needed, futuro_mu=forecast.get('remaining_mu'),
                    ventana_usada=forecast.get('recent_corners_window_minutes'),
                    ritmo=trend, historial_usado=forecast.get('historical_team_competition_model_used'),
                    alternativas=as_dict(entry.get('market_shadow')).get('offers'),
                    linea_fija_observada=needed == 2 if needed is not None else None,
                    estado_mercado=entry.get('market_lookup_status'), selector=entry.get('selector_version'))
    return base


def contract_bundle(conn, ledger, legacy, scope, decode_analysis):
    from elite_next.storage import observation_payload_text

    available = table_names(conn)
    resolved = sorted([*ledger, *legacy_records(legacy)],
                      key=lambda r: (timestamp(r.get('entry_at')) or scope.requested_at, r.get('id') or 0))
    identities = Counter()
    selected = []
    for r in resolved:
        entry = row_entry(r)
        ident = identity(entry, r)
        if timestamp(r.get('entry_at')) is None:
            continue
        identities[ident] += 1
        if scope.includes(r):
            selected.append((r, entry, identities[ident]))
    traces = [as_dict(e.get('decision_trace')) for _, e, _ in selected]
    snapshots = keyed(conn, available, 'snapshot', 'id', [
        t.get('snapshot_id') or as_dict(e.get('provenance')).get('snapshot_id')
        for (_, e, _), t in zip(selected, traces)])
    decisions = keyed(conn, available, 'decision', 'id', [t.get('analysis_id') for t in traces])
    observations = keyed(conn, available, 'observation_v3', 'id', [
        t.get('observation_id') or as_dict(e.get('provenance')).get('observation_id')
        for (_, e, _), t in zip(selected, traces)])
    fixtures = keyed(conn, available, 'fixture', 'id', [r['fixture_id'] for r, _, _ in selected])
    calls = [t.get('review_dossier_call_id') for t in traces]
    dossiers = keyed(conn, available, 'ai_dossier_v3', 'call_id', calls)
    attempts = keyed(conn, available, 'ai_attempt', 'call_id', calls)
    reviews = linked_reviews(conn, available, calls)
    quote_ids=[e.get('price_observation_id') for _,e,_ in selected]
    for _,e,_ in selected:
        quote_ids.extend(as_dict(o.get('quote')).get('observation_id')
                         for o in as_dict(e.get('market_shadow')).get('offers') or [])
    prices=recorded_quotes(conn,available,quote_ids)
    output = []
    compatibility_cache={}
    for (row, entry, ordinal), trace in zip(selected, traces):
        fid, brain, version, mode = identity(entry, row)
        schema = row.get('registro', 'decision_event_v3')
        ident = ('V3:' if schema == 'decision_event_v3' else 'LEGACY:') + str(row['id'])
        entry_time = timestamp(row.get('entry_at'))
        shot_id = trace.get('snapshot_id') or as_dict(entry.get('provenance')).get('snapshot_id')
        obs_id = trace.get('observation_id') or as_dict(entry.get('provenance')).get('observation_id')
        shot = snapshots.get(shot_id)
        observation = observations.get(obs_id)
        a = decisions.get(trace.get('analysis_id'))
        g = as_dict(entry.get('fixture'))
        missing = []
        exact = {}
        source_analysis = {'id': trace.get('analysis_id'), 'estado': 'SIN_ENLACE_EXACTO'}
        if same_fixture_time(a, fid, 'decided_at', entry_time):
            payload, codec = decode_analysis(conn, a)
            match = as_dict(as_dict(payload).get('fixture'))
            archived = as_dict(payload)
            version_match = as_dict(archived.get('versions')).get('engine') == version
            ref = as_dict(archived.get('data_provenance')).get('snapshot_id')
            sha = trace.get('fixture_state_sha256')
            agreement = bool(archived and version_match and sha and sha == archived.get('fixture_state_sha256')
                             and ref == shot_id and match.get('minute') == entry.get('entry_minute')
                             and match.get('score') == entry.get('entry_score'))
            if agreement:
                exact = archived
            source_analysis.update(decided_at=a['decided_at'], analysis_hash=a.get('analysis_hash'), decode=codec,
                                   estado='ENLACE_EXACTO' if agreement else 'ENLACE_INCOMPATIBLE')
        elif a:
            source_analysis['estado'] = 'ANALISIS_POSTERIOR_O_DE_OTRO_PARTIDO'
        if not exact:
            missing.append('ANALISIS_NO_ATRIBUIDO_CON_PRECISION')
            if not a and 'decision' in available and row.get('entry_at') and shot_id:
                key=(fid,brain,version,row['entry_at'],shot_id)
                if key not in compatibility_cache:
                    compatibility_cache[key]=compatible_analyses(conn,decode_analysis,row,entry,shot_id)
                source_analysis['compatibles']=compatibility_cache[key]
                if source_analysis['compatibles']:
                    source_analysis['estado']='ANALISIS_COMPATIBLE_SIN_ENLACE_DE_CONGELAMIENTO'
        shot_ok = same_fixture_time(shot, fid, 'received_at', entry_time)
        if not shot_ok:
            missing.append('CAPTURA_EXACTA_NO_DISPONIBLE')
        if shot and not shot_ok:
            missing.append('CAPTURA_POSTERIOR_O_DE_OTRO_PARTIDO')
        try:
            provider = receipt_observation(observation, fid, entry_time, shot if shot_ok else None,
                                           observation_payload_text, conn)
        except sqlite3.Error:
            provider = None
        if not (provider and provider['sha256_coincide'] and provider['anterior_a_entrada'] and provider['asignada_a_captura']):
            missing.append('OBSERVACION_API_NO_VERIFICADA')
        desk = as_dict(as_dict(exact.get('brains')).get(brain))
        forecast = as_dict(entry.get('forecast')) or as_dict(desk.get('forecast'))
        stats = replace_truth(entry, exact, 'observed_stats')
        if not stats:
            stats = as_dict(shot['stats_json']) if shot_ok else None
        quote = {k:v for k,v in entry.items() if k.startswith(('price_', 'market_')) and k != 'market_shadow'}
        call = trace.get('review_dossier_call_id')
        ai = freeze_ai({**entry,'fixture_id':fid}, trace, dossiers.get(call), attempts.get(call), reviews.get(call),
                       entry_time, exact)
        if ai['aplicada_reportada'] is True and not ai['aplicada_acreditada']:
            missing.append('IA_APLICADA_SIN_VINCULO_VERIFICABLE')
        competition = as_dict(entry.get('competition_context')) or as_dict(exact.get('competition_context'))
        outcome = as_dict(row.get('outcome_json'))
        tracking = as_dict(row.get('tracking_evidence_json'))
        event = row.get('event_type') or entry.get('event_type') or 'SIN_EVENTO_REGISTRADO'
        if schema == 'candidate_result' and 'outcome_json' not in row:
            outcome = {k:row[k] for k in ('final_home','final_away','final_corners','settled_at','settlement_reason') if row.get(k) is not None}
        cert = reproduced_result(row) if schema == 'decision_event_v3' else 'CIERRE_LEGACY_SIN_REGLA_COMPATIBLE'
        source = outcome.get('source')
        if cert == 'COINCIDE' and (not isinstance(source, str) or not source.startswith('API_FOOTBALL_')):
            cert = 'CUADRA_PERO_FUENTE_FINAL_NO_CERTIFICADA'
        if cert == 'COINCIDE' and brain == 'CORNERS' and source != 'API_FOOTBALL_FINAL_POST_FT_STATS':
            cert = 'CIERRE_DE_CORNERS_SIN_ESTADISTICA_POST_FT_CERTIFICADA'
        raw = as_dict((fixtures.get(fid) or {}).get('raw_json'))
        chronology = goal_chronology(entry, raw, outcome) if brain in ('GOLES','FT') and cert == 'COINCIDE' else None
        if chronology and not chronology.get('delay') and chronology['status'] == 'UNKNOWN':
            missing.append('CRONOLOGIA_DE_GOL_INDETERMINADA')
        horizon = row.get('horizon') or as_dict(entry.get('event_contract')).get('horizon') or 'SIN_PERIODO_REGISTRADO'
        moment = as_dict(replace_truth(entry, exact, 'momentum'))
        context = as_dict(exact.get('evidence_context'))
        if not exact and not entry.get('research_sources'):
            missing.append('CONTEXTO_PREVIO_NO_ACREDITADO')
        output.append({
            'id':ident, 'fila_sqlite':row['id'], 'clave_contrato':row.get('event_key'), 'registro':schema,
            'partido_id':fid,'version':version,'modo':mode,'cerebro':brain,'evento':event,'horizonte':horizon,
            'modelo':entry.get('model_version') or forecast.get('model_version'),
            'liga':{'id':competition.get('league_id') or g.get('league_id'), 'nombre':competition.get('name') or g.get('league'),
                    'pais':competition.get('country') or g.get('country'),'temporada':competition.get('season') or g.get('season')},
            'equipos':{'local':g.get('home'),'visitante':g.get('away'),
                       'local_id':g.get('home_team_id'),'visitante_id':g.get('away_team_id')},
            'minuto':entry.get('entry_minute'),'marcador':as_dict(entry.get('entry_score')),
            'periodo':g.get('period'),'entrada_utc':row.get('entry_at'),'probabilidad':entry.get('probability'),
            'entrada':{**quote,'line':entry.get('line'),'seleccion':entry.get('selection'),'corners':entry.get('entry_corners_total')},
            'verificacion_cuota':quote_evidence(entry,brain,fid,entry_time,prices),
            'calidad':as_dict(replace_truth(entry, exact, 'quality')),'estadisticas_entrada':stats,
            'observacion':provider, 'captura':{'id':shot_id,'enlace_verificado':shot_ok,
                'recibida_utc':shot.get('received_at') if shot_ok else None,
                'edad_al_congelar_s':seconds_between(shot.get('received_at'),row.get('entry_at')) if shot_ok else None,
                'minuto':shot.get('minute') if shot_ok else None,
                'marcador':{'home':shot.get('score_home'),'away':shot.get('score_away')} if shot_ok else None},
            'analisis':source_analysis,'contexto_bilateral':exact.get('research'),
            'fuentes_de_contexto':entry.get('research_sources'),'tactica':exact.get('tactics'),
            'eventos_conocidos_a_entrada':context.get('events'),
            'matematica':math_trace(entry,event,forecast),
            'diagnostico_cerebro':brain_facts(brain,entry,desk,exact,moment),
            'openai':ai,'master':{'autorizacion':trace.get('master_admission'),'motivos':trace.get('master_reason_codes'),
                                  'comprobacion':trace.get('recheck_resolution'),'etapa':trace.get('master_candidate_stage'),
                                  'estado_registrado':entry.get('master_status'),
                                  'coincide_con_analisis':(as_dict(exact.get('master')).get('shadow_admission')==trace['master_admission'])
                                  if exact and 'master_admission' in trace else None},
            'reentrada':{'ordinal':ordinal,'politica':entry.get('selector_version'),'motivo_ejecutado':desk.get('reason')},
            'resultado_provisional':{'estado':row.get('tracking_state'),'evidencia':tracking or None},
            'resultado':{'estado':row.get('status'),'comprobacion':cert,'cierre_utc':row.get('settled_at'),
                         'detalle':outcome,'segundos_hasta_certificacion':seconds_between(row.get('entry_at'),row.get('settled_at')),
                         'segundos_hasta_transicion_observada':seconds_between(row.get('entry_at'),tracking.get('transition_at')),
                         'cronologia_reglamentaria':chronology,
                         'explicacion_del_desenlace':result_explanation(event,entry,outcome,cert)},
            'linea_de_tiempo':timeline(row,trace,provider,shot if shot_ok else None,ai,source_analysis,tracking),
            'faltantes':missing,'grava_historial':False,
        })
    return output
