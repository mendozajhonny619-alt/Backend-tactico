"""Documents, CSVs and reliability curves for Total Intelligence Diagnostic."""
from collections import Counter, defaultdict
import csv
import html
import json

from tools.audit_architecture import COLUMNS
from tools.audit_evidence import as_dict


FORMULAS = {
    'elite_next/models.py': 'Tasas restantes, escenarios de duración y distribución de Poisson.',
    'elite_next/datatruth.py': 'Normalización bilateral, deltas, continuidad y exposición.',
    'elite_next/temporal_v32.py': 'Horizontes nominales, ritmo bilateral, riesgo FT y cronología.',
    'elite_next/market_assessment.py': 'Coincidencia de líneas, cotización y valor de referencia.',
    'elite_next/markets.py': 'Mercado, línea, hora, periodo y vigencia del precio.',
    'elite_next/brains.py': 'Candidatura, evidencia ofensiva, contexto y evaluación de Master.',
    'elite_next/coordination.py': 'Criterios de autorización, esperas y comprobaciones.',
    'elite_next/event_ledger.py': 'Identidad, reentrada, comparación de línea y resultado certificado.',
    'elite_next/learned_models.py': 'Ajuste por conteo y validación de artefactos.',
    'tools/tid_metrics.py': 'Brier, Log Loss, fiabilidad y remuestreo por partido.',
}
AUTHORITIES = {
    'elite_next/engine.py':'ORQUESTACIÓN Y APLICACIÓN DE POLÍTICA',
    'elite_next/brains.py':'MODELOS AUXILIARES Y VEREDICTO DE MASTER',
    'elite_next/coordination.py':'CRITERIOS DE ADMISIÓN DE MASTER',
    'elite_next/event_ledger.py':'PERSISTENCIA AUTORIZADA Y CERTIFICACIÓN',
    'elite_next/storage.py':'PERSISTENCIA TRANSACCIONAL',
    'elite_next/final_queue.py':'COMPROBACIÓN Y LIQUIDACIÓN',
    'elite_next/openai_review.py':'ASESORÍA Y COMPROBACIONES',
    'elite_next/opportunity_recovery.py':'ETIQUETADO EXPERIMENTAL',
    'elite_next/temporal_runtime_v32.py':'OBSERVADOR PROSPECTIVO',
    'elite_next/recovery_runtime_v31.py':'OBSERVADOR DE DESCARTES',
}


def table(headers, rows):
    def cell(value):
        return '—' if value is None else html.escape(str(value)).replace('|','\\|').replace('\n',' ').replace('\r',' ')
    def line(values):
        return '| ' + ' | '.join(map(cell,values)) + ' |'
    return '\n'.join([line(headers),line(['---']*len(headers)),*(line(row) for row in rows)])


def csv_rows(path, rows, columns=()):
    columns=list(dict.fromkeys([*columns,*(k for row in rows for k in row)]))
    with path.open('w',encoding='utf-8-sig',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=columns,delimiter=';')
        writer.writeheader()
        for row in rows:
            values={}
            for k,v in row.items():
                if isinstance(v,(list,dict)):
                    v=json.dumps(v,ensure_ascii=False,separators=(',',':'))
                if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):
                    v="'"+v
                values[k]=v
            writer.writerow(values)


def components(maps, observed, contradictions, contracts, installed):
    names=COLUMNS['INVENTARIO_ARCHIVOS']
    invoked, calls, symbols, proof, duplicates=(defaultdict(set) for _ in range(5))
    for origin,line,scope,_,_,target,_ in maps.get('LLAMADAS',[]):
        if target and target!=origin:
            invoked[target].add(f'{origin}:{line} {scope}')
            calls[origin].add(target)
    for r in maps.get('SIMBOLOS',[]):
        symbols[r[0]].add(r[3])
    for r in maps.get('EVENTOS',[]):
        proof[r[0]].add(r[4])
    for r in maps.get('DUPLICADOS_AST',[]):
        duplicates[r[0]].add(f'{r[3]}:{r[1]}')
    counts=Counter(str(e.get('code')) for e in observed['events'])
    versioned=Counter(str(e.get('code')) for e in observed['events']
                     if as_dict(e.get('info_json')).get('version')==installed)
    exact=[c for c in contracts if c['version']==installed and c['analisis']['estado']=='ENLACE_EXACTO']
    effects={
        'elite_next/coordination.py':sum(c['master']['coincide_con_analisis'] is True for c in exact),
        'elite_next/engine.py':len(exact),
        'elite_next/datatruth.py':sum(c['captura']['enlace_verificado'] and bool(c['estadisticas_entrada']) for c in exact),
        'elite_next/openai_review.py':sum(c['openai']['aplicada_acreditada'] for c in exact),
        'elite_next/results.py':len(exact),
        'elite_next/event_ledger.py':len(exact),
    }
    equations=sum(c['matematica']['estado']=='COINCIDE' for c in contracts)
    failures=defaultdict(list)
    for r in observed['events']:
        detail=as_dict(r.get('info_json'))
        if r.get('code') not in ('FIXTURE_ANALYSIS_FAILED','NETWORK_REFRESH_FAILED','LOOP_ERROR'):
            continue
        file=detail.get('file')
        stack=detail.get('trace')
        if not file and isinstance(stack,list) and stack:
            file=as_dict(stack[-1]).get('file')
        if isinstance(file,str):
            failures[file.replace('\\','/').rsplit('/',1)[-1]].append(r.get('id'))
    result=[]
    for values in maps.get('INVENTARIO_ARCHIVOS',[]):
        inv=dict(zip(names,values))
        path=inv['Ruta']
        codes={code:counts[code] for code in sorted(proof[path]) if counts[code]}
        errors=failures.get(path.rsplit('/',1)[-1],[])
        launches=versioned.get('NEXT21_WORKER_START') if path=='elite_next/engine.py' and versioned.get('NEXT21_WORKER_START') else None
        grade=('INFLUENCIA ACREDITADA' if effects.get(path) else
               'REPRODUCCIÓN ARITMÉTICA PROBADA' if path=='elite_next/models.py' and equations else
               'EJECUCIÓN OBSERVADA EN LA VERSIÓN' if any(versioned.get(code) for code in codes) else
               'TRAZA SIN VERSIÓN DEL ESCRITOR VERIFICADA' if codes or errors else
               'INSPECCIÓN ESTÁTICA')
        result.append({
            'ruta':path,'responsabilidad':inv['Función'],'estado':inv['Estado'],
            'funciones_principales':', '.join(sorted(symbols[path])[:14]),
            'invocadores_estaticos':', '.join(sorted(invoked[path])[:14]),
            'dependencias':inv['Dependencias propias'],'entradas':inv['Entradas'],
            'calculos':FORMULAS.get(path,'Símbolos y operaciones disponibles en MAPAS. Cálculo específico sin atribución.'),
            'salidas':inv['Salidas'],'consumidores':', '.join(sorted(invoked[path])[:14]),
            'llamadas_salientes':', '.join(sorted(calls[path])[:14]),
            'autoridad':AUTHORITIES.get(path,'SIN AUTORIDAD DE CONGELAMIENTO ATRIBUIDA'),
            'grado_de_evidencia':grade,
            'contratos_con_influencia_acreditada':effects.get(path),
            'calculos_reproducidos':equations if path=='elite_next/models.py' else None,
            'trazas_del_periodo':codes,'ejecuciones_registradas':launches,
            'unidad_de_cuenta':'Arranques del motor' if launches is not None else 'Número de invocaciones sin instrumentación exacta',
            'errores_localizados':len(errors) if errors else None,'ids_errores':errors,
            'influencia':inv['Influencia observada'],'pruebas_declaradas':inv['Referencias de pruebas'],
            'funciones_duplicadas_estaticas':sorted(duplicates[path]),
            'contradicciones':[f['id'] for f in contradictions if path in f['archivo_funcion']],
            'conexion':inv['Conexión al arranque'],'sha256':inv['SHA-256'],
            'evidencia':'MAPAS/INVENTARIO_ARCHIVOS.csv, MAPAS/LLAMADAS.csv, EVIDENCIA/eventos_del_periodo.jsonl',
        })
    return result


def heading(title, model):
    s=model['alcance']
    return [f'# {title}','',
            f"**Versión instalada** {s['version_instalada']} · **Evaluada** {s['version_evaluada']}",
            f"**Periodo** {s['period_label']} · America/La_Paz",
            f"**Inicio UTC** {s['range_start_utc'] or 'Histórico'} · **Fin exclusivo UTC** {s['range_end_utc_exclusive'] or 'Corte disponible'}",
            f"**Origen** {s['origen_de_evidencia']} · **Partido** {s['fixture_id'] or 'Todos los del corte'}",'']


def reliability_html(model):
    figures=[]
    for curve in model['calibracion']['fiabilidad']:
        points=[]; markers=[]
        for band in curve['intervalos']:
            p,q=band['probabilidad_media'],band['frecuencia_observada']
            if p is None or q is None:
                continue
            x,y=28+190*p,218-190*q
            points.append(f'{x:.2f},{y:.2f}')
            title=html.escape(f"{band['partidos']} partidos, p={p:.3f}, observado={q:.3f}")
            markers.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4"><title>{title}</title></circle>')
        label=html.escape(f"{curve['cerebro']} · {curve['evento']} · {curve['version']} · {curve['modo']}")
        line=' '.join(points)
        figures.append(f'<figure><svg viewBox="0 0 248 248" role="img" aria-label="{label}">'
                       '<path class="axis" d="M28 28V218H218"/><path class="ideal" d="M28 218L218 28"/>'
                       f'<polyline points="{line}"/>{"".join(markers)}'
                       '<text x="75" y="245">Probabilidad</text><text x="42" y="20">Frecuencia</text>'
                       '</svg><figcaption>'+label+'</figcaption></figure>')
    charts=''.join(figures) or '<p>El corte carece de cierres certificados evaluables.</p>'
    return ('<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>Curvas de fiabilidad</title><style>body{font:16px system-ui;margin:28px;color:#13241f}'
            'main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:16px}'
            'figure{margin:0;padding:12px;border:1px solid #cad8d0;border-radius:8px}svg{width:100%;max-width:250px}'
            'svg path,polyline{fill:none;stroke:#167053;stroke-width:2}svg .axis{stroke:#333}'
            'svg .ideal{stroke:#888;stroke-dasharray:5 3}svg circle{fill:#167053}svg text{font-size:12px}</style>'
            '<h1>Curvas de fiabilidad</h1><p>Cada punto representa un intervalo evaluable. '
            'La diagonal marca la frecuencia ideal. Consulta el tamaño de la muestra sobre cada punto.</p><main>'
            +charts+'</main></html>')


def publish(stage, model, contracts, observed, maps, report, *, sanitize):
    def write(file,title,lines):
        (stage/file).write_text('\n'.join(heading(title,model)+lines)+'\n',encoding='utf-8')

    evidence=stage/'EVIDENCIA'
    matrix=sanitize(components(maps,observed,model['causas'],contracts,model['alcance']['version_instalada']))
    csv_rows(evidence/'auditoria_componentes.csv',matrix,('ruta','responsabilidad'))
    csv_rows(evidence/'matriz_causal.csv',model['causas'],('id','componente','esperado','observado','evidencia'))
    csv_rows(evidence/'calibracion_segmentada.csv',model['calibracion']['segmentos'],('version','modo','cerebro','evento'))
    csv_rows(stage/'MATRIZ_CUMPLIMIENTO_PROTOCOLos.csv',model['protocolos'])
    (stage/'CURVAS_FIABILIDAD.html').write_text(reliability_html(model),encoding='utf-8')
    counts=Counter(c['analisis']['estado'] for c in contracts)
    write('INFORME_EJECUTIVO.md','Total Intelligence Diagnostic',[
        f"**{model['contratos']} contratos** de **{len({c['partido_id'] for c in contracts})} partidos únicos**.",
        f"**{counts['ENLACE_EXACTO']} análisis enlazados con precisión** y **{len(model['causas'])} hallazgos**.", '',
        table(['Cerebro','Contratos','Partidos','Cierres comprobables','Madurez'],
              [(b,s['contratos'],s['partidos'],s['cierres_evaluables'],s['madurez']) for b,s in model['especialidades'].items()]),
        '', '[Índice de informes y expedientes](INDICE.md)',
    ])
    cut=report.get('database',{}).get('snapshot',{})
    write('INFORME_TECNICO_INTEGRAL.md','Informe técnico integral',[
        '## Captura y alcance','',
        f"**SQLite** {report.get('database',{}).get('integrity')} · **Método** {cut.get('method','Sin captura')} · **Hora UTC** {cut.get('acquired_utc','Sin dato')}",
        f"**Errores de captura o análisis** {report.get('database',{}).get('errors',[])}",
        'El periodo selecciona entradas inmutables. Un cierre puede ser posterior al periodo de entrada. Los gastos se atribuyen por fecha y con versión cuando la tabla la conserva.',
        'Las tablas de almacenamiento y los anexos de compatibilidad describen el corte completo. Los expedientes y las trazas de este diagnóstico indican su periodo.',
        '', '## Cadena de mando','',
        'Escáner y cobertura → DataTruth → cerebros → investigación y revisión → Master → contrato → seguimiento → verificación final → observadores.',
        '', '## Operación y cuota','',
        table(['Proveedor','Endpoint','Estado','Llamadas'],[(r['proveedor'],r['endpoint'],r['estado'],r['n']) for r in observed['provider_counts']]),
        '', '## RecoveryAI','',
        f"{model['recovery']['candidatos_para_evaluar']} oportunidades tienen cierre posterior al sello acreditado por la evidencia exportada.",
        table(['Estado del expediente','Grupos'],sorted(model['recovery']['estados'].items())),
        '', 'Etiquetas declaradas por el observador, con su alcance original. '
        + json.dumps(model['recovery']['etiquetas_reportadas'],ensure_ascii=False),
        'Una etiqueta favorable posterior requiere procedencia y sello anteriores para que pueda evaluarse.',
        '', '[Casos RecoveryAI](EVIDENCIA/recovery_oportunidades.jsonl) · [Lectura técnica ampliada](INFORME_TECNICO.md)',
    ])
    write('AUDITORIA_ARQUITECTURA.md','Auditoría de arquitectura y autoridad',[
        f'{len(matrix)} rutas examinadas. Los eventos con escritor atribuible acreditan actividad registrada. '
        'Los enlaces exactos a contratos acreditan participación. Las referencias de pruebas identifican cobertura declarada.',
        '',table(['Grado de evidencia','Archivos'],sorted(Counter(r['grado_de_evidencia'] for r in matrix).items())),
        '',f"**Duplicaciones AST candidatas** {len(maps.get('DUPLICADOS_AST',[]))} referencias para revisión.",
        'Una llamada dinámica puede quedar sin atribución. Las herramientas manuales pueden quedar fuera del grafo de arranque.',
        '', '[Matriz de componentes](EVIDENCIA/auditoria_componentes.csv) · [Funciones y líneas](MAPAS/SIMBOLOS.csv) · [Llamadas](MAPAS/LLAMADAS.csv) · [Operaciones SQLite](MAPAS/SQLITE.csv) · [Diagrama de mando](CADENA_DE_MANDO.html)',
    ])
    priorities={'CRÍTICA':0,'ALTA':1,'MEDIA':2,'BAJA':3}
    findings=sorted(model['causas'],key=lambda r:(priorities.get(r['prioridad'],9),r['id']))
    lines=[]
    for f in findings:
        lines += [f"## {f['id']} · {f['componente']}",'',
                  f"Esperado. {f['esperado']}. Observado. {f['observado']}.",
                  f"Ubicación. {f['archivo_funcion']}. Certeza. {f['certeza_causa']}.",
                  f"Frecuencia. {f['frecuencia']['casos']} casos. Denominador del corte {f['frecuencia']['evaluados']}.",
                  f"Impacto y prioridad. {f['impacto']}. {f['prioridad']}.",
                  f"Corrección propuesta. {f['solucion']}",
                  f"Prueba de cierre. {f['prueba']}",
                  f"Riesgo. {f['riesgo']}",'']
    write('DIAGNOSTICO_CAUSAL.md','Diagnóstico causal',
          (lines or ['El corte carece de hallazgos para las reglas comprobables.'])+
          ['','[Frecuencia, evidencia y referencias por hallazgo](EVIDENCIA/matriz_causal.csv)'])
    focus={
        'GOLES':'Final reglamentario y ventanas 5/10/15. La antelación requiere cronología reconciliada. Los minutos de recepción describen detección registrada.',
        'FT':'Estabilidad exacta, UNDER, riesgo bilateral, VAR y añadido. Las señales de peligro tienen valor contextual y necesitan evidencia para explicar la causa de un fallo.',
        'CORNERS':'Ritmo, números acumulados y adicionales, ventanas verificadas, línea y cuota. Los precios se evalúan por partido y periodo.',
    }
    for brain,d in model['especialidades'].items():
        details=d.get('contexto') or d.get('mercado_y_memoria') or d['antelacion_reglamentaria']
        write(f'DIAGNOSTICO_{brain}.md',f'Diagnóstico de {brain}',[
            focus[brain],'',f"**Madurez** {d['madurez']} · **Cierres comprobables** {d['cierres_evaluables']} de {d['contratos']}.",
            '',table(['Estado','Contratos'],sorted(d['estados'].items())),
            '', '## Evidencia y motivos','',
            table(['Concepto','Conteo'],[*sorted(d['motivos_registrados'].items()),*sorted(d['faltantes'].items())]),
            '',table(['Medida especializada','Valor'],[(k,json.dumps(v,ensure_ascii=False)) for k,v in details.items()]),
            '', '## Fallos certificados','',
            table(['Contrato','Partido','Minuto','Probabilidad','Evidencia faltante'],
                  [(r['id'],r['partido_id'],r['minuto'],r['probabilidad'],', '.join(r['faltantes'])) for r in d['fallos'][:30]]),
            '', '[Expedientes y cálculos congelados](EVIDENCIA/expedientes_contratos.jsonl) · [Horizontes sellados](EVIDENCIA/horizontes_etiquetados.jsonl)',
        ])
    ai=model['openai']
    write('DIAGNOSTICO_OPENAI_MASTER.md','Diagnóstico de OpenAI y MasterDecisionAI',[
        f"{ai['intentos_del_periodo']} intentos registrados. {ai['aplicadas_verificadas']} contratos acreditan una revisión aplicada.",
        '',table(['Estado al congelar','Contratos'],sorted(ai['estados'].items())),
        '',f"**Comparación descriptiva** {ai['comparacion']['pares_validos']} pares del mismo partido, evento, línea y captura.",
        'La atribución causal requiere un contraste prospectivo. Una reevaluación matemática necesita probabilidades anteriores y posteriores comparables.',
        'El razonamiento figura cuando el intento lo conserva. Los expedientes, las referencias y los campos omitidos se vinculan por llamada. La huella se coteja antes de sanear el texto exportado.',
        '', '[Intentos y expedientes](EVIDENCIA/openai_intentos_del_periodo.jsonl) · [Colaboración](EVIDENCIA/master_colaboracion_del_periodo.jsonl) · [Comparaciones](EVIDENCIA/calibracion_y_comparaciones.json)',
    ])
    write('INFORME_CALIBRACION.md','Informe de calibración y matemática',[
        'La unidad de ponderación es el partido. Las reentradas quedan agrupadas. Las cohortes se distinguen por modo, versión, modelo, horizonte y evento.',
        'Brier promedia (p − y)². Log Loss promedia −ln(p) para aciertos y −ln(1 − p) para fallos. Los intervalos exploratorios del 95 % remuestrean partidos completos.',
        '', '## Fórmulas y parámetros de la distribución inspeccionada','',
        table(['Cerebro','Fórmula y variables','Implementación'],[
            ('GOLES','Mezcla de Poisson local y visitante. Factor heurístico acotado de 0,65 a 1,35 con 0,85 + 0,012·tasa de tiros + 0,022·tasa de tiros a puerta.','elite_next/models.py · _reference_components y goal_forecast'),
            ('FT','Estabilidad exacta mediante Σ w·exp(−μ). UNDER usa el complemento de la cola de la línea concreta.','elite_next/models.py · goal_forecast'),
            ('CÓRNERS','Cola de Poisson. La tasa heurística combina 55 % base neutral y 45 % ritmo acumulado. Si se verifica el intervalo, el ritmo reciente aporta 20 % en 10 minutos o 12 % en 5.','elite_next/models.py · corners_forecast'),
        ]),
        '', 'Para GOLES, los perfiles bilaterales válidos de los últimos cinco partidos aportan un 32 % a la tasa previa heurística. '
        'Una expulsión aplica un factor de 0,88. La diferencia de marcador introduce ajustes acotados desde los minutos 55 y 65.',
        'El expediente indica las variables congeladas y el artefacto utilizado cuando consta. La presencia de una variable táctica '
        'acredita contexto registrado. Su influencia en la probabilidad requiere un cálculo rastreable.',
        '',table(['Versión','Modo','Cerebro','Evento','Modelo','Cierres','Partidos','Brier','Log Loss'],
                 [(r['version'],r['modo'],r['cerebro'],r['evento'],r['modelo'],r['contratos'],r['partidos'],r['brier'],r['log_loss'])
                  for r in model['calibracion']['segmentos'] if r['segmento']=='evento']),
        '', '[Segmentos de mercado, minuto, calidad y competición](EVIDENCIA/calibracion_segmentada.csv) · [Curvas](CURVAS_FIABILIDAD.html) · [Horizontes pareados](EVIDENCIA/calibracion_y_comparaciones.json)',
    ])
    passes=[p['id'] for p in model['protocolos'] if p['estado']=='Cumplido y comprobado']
    write('PLAN_CORRECTIVO_PRIORIZADO.md','Plan correctivo priorizado',[
        '## Reparaciones y comprobaciones','',
        table(['Prioridad','Hallazgo','Dónde intervenir','Prueba'],[(f['prioridad'],f['id'],f['archivo_funcion'],f['prueba']) for f in findings]),
        '', '## Calibración y experimentos','',
        *[f"- **{b}** · {d['cierres_evaluables']} cierres evaluables. Comparar el mismo evento sobre partidos disjuntos y cronológicos."
          for b,d in model['especialidades'].items()],
        '', '## Controles con respaldo para conservar','',
        ', '.join(passes) if passes else 'La evidencia del corte resulta insuficiente para clasificar un control como comprobado.',
        '', '## Evidencia necesaria','',
        'Recuperar los IDs, sellos y observaciones enumerados en los expedientes antes de atribuir una causa.',
        '', '[Protocolos](MATRIZ_CUMPLIMIENTO_PROTOCOLos.csv) · [Matriz causal](DIAGNOSTICO_CAUSAL.md)',
    ])
    files=[
        ('Informe ejecutivo','INFORME_EJECUTIVO.md'),('Informe técnico','INFORME_TECNICO_INTEGRAL.md'),
        ('Diagnóstico causal','DIAGNOSTICO_CAUSAL.md'),('Arquitectura','AUDITORIA_ARQUITECTURA.md'),
        ('GOLES','DIAGNOSTICO_GOLES.md'),('FT','DIAGNOSTICO_FT.md'),('CÓRNERS','DIAGNOSTICO_CORNERS.md'),
        ('OpenAI y Master','DIAGNOSTICO_OPENAI_MASTER.md'),('Calibración','INFORME_CALIBRACION.md'),
        ('Protocolos','MATRIZ_CUMPLIMIENTO_PROTOCOLos.csv'),('Plan correctivo','PLAN_CORRECTIVO_PRIORIZADO.md'),
        ('Índice de contratos','EVIDENCIA/indice_expedientes.jsonl'),('Expedientes','EVIDENCIA/expedientes_contratos.jsonl'),
    ]
    write('INDICE.md','Índice del diagnóstico',[f'- [{name}]({file})' for name,file in files])
