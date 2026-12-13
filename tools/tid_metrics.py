"""Calibration by comparable event and match cluster, with recorded labels only."""
from collections import Counter, defaultdict
from itertools import groupby
import math
import random

from tools.audit_evidence import timestamp


def probability(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1


def stats(samples, *, bootstrap=False):
    """Each fixture contributes its own mean rather than one vote per re-entry."""
    grouped = defaultdict(list)
    for fid, p, y in samples:
        if probability(p) and type(y) is int and y in (0, 1):
            grouped[fid].append((p, y))
    points = []
    for group in grouped.values():
        p_log = [min(1 - 1e-12, max(1e-12, p)) for p, _ in group]
        points.append((
            sum((p - y)**2 for p, y in group) / len(group),
            sum(-math.log(p if y else 1 - p) for p, (_, y) in zip(p_log, group)) / len(group),
            sum(p for p, _ in group) / len(group),
            sum(y for _, y in group) / len(group),
        ))
    size = len(points)
    means = [round(sum(x[i] for x in points) / size, 8) for i in range(4)] if size else [None] * 4
    intervals = {}
    if bootstrap and size >= 2:
        rng = random.Random(402)
        trials = []
        for _ in range(250):
            draw = rng.choices(points, k=size)
            trials.append([sum(x[i] for x in draw) / size for i in (0, 1)])
        for i, name in enumerate(('brier', 'log_loss')):
            scores = sorted(x[i] for x in trials)
            intervals[name] = [round(scores[5], 8), round(scores[243], 8)]
    return {
        'contratos': sum(map(len, grouped.values())), 'partidos': size, 'brier': means[0],
        'log_loss': means[1], 'probabilidad_media': means[2], 'frecuencia_observada': means[3],
        'intervalo_95_por_partido': intervals or None,
        'incertidumbre': 'EXPLORATORIA_BOOTSTRAP_POR_PARTIDO' if intervals else 'MUESTRA_SIN_INTERVALO',
        'ponderacion': 'MISMO_PESO_POR_PARTIDO',
    }


def intervals(samples):
    buckets = [[] for _ in range(5)]
    for fid, p, y in samples:
        buckets[min(int(p * 5), 4)].append((fid, p, y))
    return [
        {'limite_inferior': i / 5, 'limite_superior': (i + 1) / 5, **stats(bucket)}
        for i, bucket in enumerate(buckets)
    ]


def minute_band(minute):
    if type(minute) is not int or minute < 0:
        return 'SIN_DATO'
    if minute >= 90:
        return '90+'
    start = minute // 15 * 15
    return f'{start:02d}–{start + 14:02d}'


def report(contracts, timing):
    segments = defaultdict(list)
    for c in contracts:
        key = (c['version'], c['modo'], c['cerebro'], c['evento'], c['horizonte'], c['modelo'] or 'SIN_MODELO_REGISTRADO')
        for field, value in (
            ('evento', 'todos'), ('minuto', minute_band(c['minuto'])),
            ('competicion', c['liga'].get('id') or c['liga'].get('nombre') or 'SIN_DATO'),
            ('calidad', c['calidad'].get('state') or 'SIN_DATO'),
            ('entrada', 'Reentrada' if c['reentrada']['ordinal'] > 1 else 'Primera'),
            ('mercado', c['entrada'].get('price_market_id') or 'SIN_CUOTA_ACREDITADA'),
        ):
            segments[(*key, field, str(value))].append(c)
    result, curves = [], []
    for key, group in sorted(segments.items()):
        version, mode, brain, event, horizon, model, dimension, level = key
        y = [(c['partido_id'], c['probabilidad'], int(c['resultado']['estado'] == 'WON'))
             for c in group if c['resultado']['comprobacion'] == 'COINCIDE'
             and probability(c['probabilidad'])]
        cohort = dict(version=version, modo=mode, cerebro=brain, evento=event, horizonte=horizon,
                      modelo=model, segmento=dimension, valor=level)
        row = {**cohort, 'elegibles': len(group), 'partidos_elegibles': len({c['partido_id'] for c in group}),
               'estados': dict(Counter(c['resultado']['estado'] for c in group)),
               **stats(y, bootstrap=dimension == 'evento')}
        row['cobertura_cierre'] = round(row['contratos'] / len(group), 6)
        result.append(row)
        if dimension == 'evento' and y:
            curves.append({**cohort, 'intervalos': intervals(y)})
    horizons = []
    for key, records in groupby(sorted(timing, key=timing_key), key=timing_key):
        group = list(records)
        for field in ('p_xg_challenger', 'p_pressure_challenger'):
            pairs = [r for r in group if probability(r.get(field)) and probability(r.get('p_reference'))]
            horizons.append({
                'version': key[0], 'modo':key[1], 'minutos': key[2], 'alternativa': field, 'etiquetas_validas': len(group),
                'referencia': stats([(r['fixture_id'], r['p_reference'], r['y']) for r in pairs], bootstrap=True),
                'alternativa_evaluada': stats([(r['fixture_id'], r[field], r['y']) for r in pairs], bootstrap=True),
            })
    return {'segmentos': result, 'fiabilidad': curves, 'horizontes_goals': horizons,
            'criterio': 'CUADRE_ARITMETICO_Y_FUENTE_CERTIFICADA; COHORTES_POR_EVENTO_Y_VERSION',
            'promocion_autorizada': False}


def timing_key(row):
    return row['version'], row['modo'], row['minutos']


def matched_ai(contracts):
    """Same-match, same event/model/line/score/minute pairs, without causal attribution."""
    groups = defaultdict(dict)
    for c in contracts:
        if (not c['openai']['comparison_eligible'] or c['resultado']['comprobacion'] != 'COINCIDE'
            or not probability(c['probabilidad']) or c['analisis']['estado'] != 'ENLACE_EXACTO'
            or not c['captura']['enlace_verificado']):
            continue
        score = c['marcador']
        key = (c['version'], c['modo'], c['cerebro'], c['evento'], c['horizonte'], c['modelo'],
               c['partido_id'], c['captura']['id'], c['entrada'].get('line'), c['minuto'], score.get('home'), score.get('away'))
        mode = 'asistida' if c['openai']['aplicada_acreditada'] else 'local'
        groups[key].setdefault(mode, c)
    pairs = []
    for matched in groups.values():
        local, assisted = matched.get('local'), matched.get('asistida')
        if local and assisted and local['resultado']['estado'] == assisted['resultado']['estado']:
            pairs.append((local, assisted))
    output = []
    by_key = defaultdict(list)
    for local, assisted in pairs:
        by_key[(local['version'], local['modo'], local['cerebro'], local['evento'], local['horizonte'])].append((local, assisted))
    for (version, mode, brain, event, horizon), group in sorted(by_key.items()):
        def metric(index):
            return stats([(pair[index]['partido_id'], pair[index]['probabilidad'],
                          int(pair[index]['resultado']['estado'] == 'WON')) for pair in group], bootstrap=True)
        output.append({'version':version, 'modo':mode, 'cerebro':brain, 'evento':event, 'horizonte':horizon,
                       'local':metric(0), 'asistida':metric(1),
                       'pares':[{'local':a['id'], 'asistida':b['id']} for a,b in group]})
    return {'pares_validos':len(pairs), 'estratos':output,
            'alcance':'DESCRIPTIVO; MISMO PARTIDO Y CONTRATO, SIN ASIGNACIÓN ALEATORIA',
            'causalidad_probada':False}
