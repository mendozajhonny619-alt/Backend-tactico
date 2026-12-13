"""Render the portable, offline Total Intelligence Audit."""
from __future__ import annotations

from html import escape
import json


STYLE = """
:root{color-scheme:light;background:#edf2f8;color:#182b42;font:16px/1.55 system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0}main{width:min(96vw,1120px);margin:24px auto;padding:clamp(16px,4vw,50px);
background:#fff;border:1px solid #d5e0ed;border-radius:18px}
h1{font-size:clamp(34px,5vw,54px);letter-spacing:-.04em;line-height:1.07;margin:0 0 .35em}
h2{font-size:1.55rem;color:#153954;margin:1.7em 0 .5em}h3{font-size:1.11rem}
a{color:#075a93;text-underline-offset:3px}a:focus-visible,summary:focus-visible{outline:3px solid #2e81b0}
nav{display:flex;flex-wrap:wrap;gap:.6rem 1rem;padding:14px 17px;margin:24px 0;background:#edf6fd;border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:.92rem;margin:12px 0 22px}th{background:#21496c;color:#fff;text-align:left}
td,th{padding:8px 10px;vertical-align:top;border:1px solid #d8e3ee;overflow-wrap:anywhere}
tbody tr:nth-child(2n){background:#f5f9fc}.table{overflow-x:auto}
code{font: .91em ui-monospace,Consolas,monospace;overflow-wrap:anywhere}
.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:9px;list-style:none;padding:0}
.flow li{background:#edf6fc;border:1px solid #cbdfea;border-radius:10px;padding:12px}
.flow b{display:block;color:#173e62}.muted{color:#435e76}
summary{cursor:pointer;color:#075a93;font-weight:600}details{margin:16px 0}
@media(max-width:600px){main{width:100%;margin:0;border-radius:0}.flow{grid-template-columns:1fr}}
@media print{main{margin:0;padding:0;border:0}nav{display:none}tr{break-inside:avoid}}
"""

ARCHITECTURE = (
    ("Arranque", "run.py y FastAPI", "BAT → tools/manage.py → run.py → elite_next.app"),
    ("Adquisición", "Escáner, cobertura y API-Football", "Fixture → elegibilidad → observación cruda → captura normalizada"),
    ("Análisis", "DataTruth, modelos y contexto", "Capturas → ventanas → GOLES, FT y CÓRNERS"),
    ("Autoridad", "OpenAI auxiliar y Master", "Expediente vigente → veredicto → comprobación si procede"),
    ("Persistencia", "SQLite principal", "Capturas, análisis, contratos SHADOW y resultados finales"),
    ("Laboratorios", "RecoveryAI y observador temporal", "Lectura de base principal → escritura en bases laterales"),
    ("Interfaz", "Panel y generador local", "GET de lectura. El panel tiene POST de refresco independiente."),
)
CHAIN = (
    ("1. Descubrir", "Motor y proveedor", "Descubrimiento → filtro de competiciones → asignación de slots"),
    ("2. Formar evidencia", "DataTruth y reloj", "Estadísticas de ambos equipos → deltas y ventanas 5/10/15"),
    ("3. Proponer", "GOLES, FT y CÓRNERS", "Cada cerebro entrega contrato, probabilidad y estado al motor"),
    ("4. Investigar", "Enriquecimiento opcional y compuerta LIVE", "Historia bilateral y otras fuentes → revisión según presupuesto y vigencia"),
    ("5. Verificar", "MasterDecisionAI", "Una revisión aplicable puede detener la candidatura para verificar y recalcular"),
    ("6. Registrar", "Motor y ledger", "Con la compuerta experimental superada, persiste la entrada SHADOW"),
    ("7. Liquidar", "FinalVerifier", "Resultado reglamentario y córners cuando corresponde → cierre verificable"),
    ("Investigación separada", "RecoveryAI y tiempo SHADOW", "Observan decisiones o contratos y conservan grupos, sellos y etiquetas"),
)


def fmt(value):
    if value is None or value == "":
        return "Sin dato"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if type(value) is bool:
        return "Sí" if value else "No"
    return str(value)


def esc(value):
    return escape(fmt(value), quote=True)


def table(columns, data):
    headers = "".join(f"<th scope=\"col\">{esc(h)}</th>" for h in columns)
    body = "".join("<tr>" + "".join(f"<td>{esc(cell)}</td>" for cell in row) + "</tr>" for row in data)
    if not body:
        body = f'<tr><td colspan="{len(columns)}">Sin registros en este corte.</td></tr>'
    return f'<div class="table"><table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div>'


def diagram(stages):
    return '<ol class="flow">' + "".join(
        f"<li><b>{esc(stage)}</b><strong>{esc(actor)}</strong><br>{esc(flow)}</li>"
        for stage, actor, flow in stages
    ) + "</ol>"


def page(title, body):
    return ('<!doctype html><html lang="es"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{esc(title)}</title><style>{STYLE}</style></head><body><main>{body}</main></body></html>")


def pct(value):
    return f"{value:.2%}" if type(value) in (int, float) else "Sin dato"


def overview_html(report):
    db = report["database"]
    m = db["metrics"]
    rt = report["runtime"]
    a = report["architecture"]
    case = report["fixture_trace"]
    cohort = m.get("cohorts", {})
    ev = m.get("decision_events_v3", {})
    labs = db.get("sidecars", {})
    sizing = db.get("sizes", {})
    resources = report["system"].get("resources", {})
    by_version = cohort.get("by_version", {})
    validation = m.get("chronological_validation", {}).get("by_contract_and_model", [])
    temporal = labs.get("databases", {}).get("temporal_v32.sqlite", {}).get("metrics", {})
    flow = [
        ("arquitectura", "Arquitectura"), ("mando", "Cadena de mando"), ("resultados", "Resultados"),
        ("sqlite", "SQLite"), ("ia", "OpenAI y Master"), ("laboratorios", "Laboratorios"),
        ("partido", "Partido auditado"), ("hallazgos", "Hallazgos"),
    ]
    nav = '<nav aria-label="Secciones">' + " ".join(f'<a href="#{key}">{label}</a>' for key, label in flow) + '</nav>'
    details = [
        "<h1>Total Intelligence Audit</h1>",
        f"<p><strong>JHONNY ELITE {esc(report['system']['release_version'])}</strong> · {esc(report['generated_local'])}</p>",
        "<p>Diagnóstico generado en la instalación, con corte SQLite de solo lectura y trazas locales. "
        "Las cifras predictivas describen los contratos observados y su versión registrada.</p>",
        nav,
        '<p><a href="MAPAS/INVENTARIO_ARCHIVOS.csv">Matriz completa de archivos</a> · '
        '<a href="ARQUITECTURA.html">Diagrama de arquitectura</a> · '
        '<a href="CADENA_DE_MANDO.html">Diagrama de cadena de mando</a> · '
        '<a href="DIAGNOSTICO_COMPLETO.json">Diagnóstico estructurado</a> · '
        '<a href="GUIA_EVIDENCIA_FORENSE.md">Guía forense</a></p>',
        '<h2 id="arquitectura">Arquitectura e inventario</h2>',
        f"<p>{esc(a['files'])} archivos propios y {esc(a['reachable_modules'])} módulos alcanzables en el mapa de imports. "
        f"Manifiesto del programa: <strong>{esc(report['code']['manifest'].get('state'))}</strong>.</p>",
        diagram(ARCHITECTURE),
        "<p>El diagrama describe la arquitectura de esta familia de versiones. El inventario identifica los archivos "
        "presentes y las capacidades respaldadas por evidencia. Un import o una prueba declarada representa conexión, "
        "con alcance distinto a ejecución observada o efecto de una revisión de Master.</p>",
        table(("Mapa", "Registros"), [(f"MAPAS/{key}.csv", count) for key, count in sorted(a["map_rows"].items())]),
        '<p><a href="MAPAS/IMPORTS.csv">Imports</a> · <a href="MAPAS/LLAMADAS.csv">Llamadas</a> · '
        '<a href="MAPAS/SQLITE.csv">Accesos SQLite</a> · <a href="MAPAS/TAREAS.csv">Tareas</a> · '
        '<a href="MAPAS/ENDPOINTS.csv">Endpoints</a> · <a href="MAPAS/DUPLICADOS_AST.csv">Duplicados</a> · '
        '<a href="MAPAS/EVENTOS.csv">Eventos</a> · <a href="MAPAS/CLASES.csv">Clases</a> · '
        '<a href="MAPAS/REVISION_ARCHIVOS.csv">Archivos para revisión</a></p>',
        '<h2 id="mando">Cadena de mando</h2>',
        diagram(CHAIN),
        "<p>Master conserva la autoridad oficial. El congelamiento experimental puede preceder a una revisión externa "
        "cuando la política permite registrar el candidato. El expediente del partido cruza las horas disponibles.</p>",
        table(("Endpoint consultado", "Respuesta", "Código", "Hora UTC"),
              [(key, val.get("status"), val.get("http_status"), val.get("observed_at"))
               for key, val in rt.get("endpoint_status", {}).items()]),
        f"<p>Identidad del runtime para este informe: <strong>{esc(rt.get('attribution'))}</strong>. "
        "Los endpoints se consultan por separado del corte de SQLite.</p>",
        '<h2 id="resultados">Resultados por versión</h2>',
        table(("Versión registrada", "Contratos", "Aciertos", "Fallos", "Pendientes", "Partidos cerrados"),
              [(v, c["rows"], c["outcomes"].get("WON", 0), c["outcomes"].get("LOST", 0),
                c["outcomes"].get("PENDING", 0), c["closed_fixtures"]) for v, c in sorted(by_version.items())]),
        "<h3>Cerebros de la versión del motor</h3>",
        table(("Cerebro", "Aciertos", "Fallos", "Pendientes", "Brier", "Log Loss", "Primeras y reentradas"),
              [(brain, c["WON"], c["LOST"], c["PENDING"],
                ev["brier_logloss_by_brain"][brain]["brier"], ev["brier_logloss_by_brain"][brain]["log_loss"],
                ev["first_vs_reentry"][brain]) for brain, c in ev.get("by_brain", {}).items()]),
        f"<p>Reproducción de cierres: {esc(m.get('settlement_reproduction'))}. "
        "Brier y Log Loss son descriptivos. Las reentradas de un mismo partido están correlacionadas.</p>",
        table(("Seguimiento de pendientes", "Corte de SQLite"), list(m.get("pending_current_queue", {}).items())),
        table(("Condición al congelar", "Distribución en la versión actual"),
              [(name, ev.get(key)) for name, key in (
                  ("Horizonte oficial del contrato", "horizons"), ("Línea elegida por cerebro", "lines_by_brain"),
                  ("Resultado de buscar cuota", "market_lookup_at_freeze"), ("Cuota y certificación", "price_flags_at_freeze"),
                  ("Vigencia de OpenAI", "openai_status_at_freeze"))]),
        "<h3>Validación cronológica por contrato y versión del modelo</h3>",
        table(("Cerebro", "Contrato", "Horizonte", "Modelo", "Filas elegibles", "Estado", "Partidos de prueba",
               "Brier del modelo", "Log Loss del modelo", "Brier de referencia", "Log Loss de referencia"),
              [(v["brain"], v["event"], v["horizon"], v["model_version"], v["rows"], v["status"],
                v.get("test_fixtures"), (v.get("model_test") or {}).get("brier"),
                (v.get("model_test") or {}).get("log_loss"), (v.get("constant_baseline_test") or {}).get("brier"),
                (v.get("constant_baseline_test") or {}).get("log_loss")) for v in validation]),
        "<p>La separación se hace por fecha y por partido. Se excluyen las etiquetas posteriores al corte de cada tramo. "
        "El análisis no cambia el modelo ni activa señales oficiales.</p>",
        "<h3>Memoria temporal en decisiones de esta versión</h3>",
        table(("Medición", "Resultado"), [(k, v) for k, v in m.get("analytical_evidence", {}).items()]),
        '<h2 id="sqlite">SQLite y recursos</h2>',
        f"<p>Base {esc(db.get('path_name'))} · quick_check {esc(db.get('integrity'))} · "
        f"corte {esc(db.get('snapshot'))}.</p>",
        table(("Componente", "Bytes"), [(k, sizing.get(k)) for k in ("database_bytes", "wal_bytes", "shm_bytes")]),
        table(("Tabla", "Filas"), sorted(db.get("tables", {}).items())),
        table(("Endpoint de observación cruda", "Registros", "Bytes de payload"),
              [(n, x["rows"], x["bytes"]) for n, x in m.get("raw_observation_sizes", {}).items()]),
        f"<p>RAM global: {esc(resources.get('ram_load_percent'))}% cuando la fuente del sistema la ofrece. "
        "El valor representa el equipo y depende del momento de medición.</p>",
        '<h2 id="ia">OpenAI y Master</h2>',
        table(("Dato medido", "Tramo de registros exportados"),
              [("Intentos", m.get("openai_attempts")), ("Colaboración", m.get("openai_master_collaboration")),
               ("Actividad por tramo de arranque", m.get("versioned_activity"))]),
        "<p>Las tablas sin versión explícita se muestran por tramo de último arranque registrado, con atribución inferida. "
        "El expediente del partido permite comprobar digest, respuesta y consecuencia de Master. "
        "Una comprobación vigente acredita colaboración y tiene alcance diferente a una mejora predictiva.</p>",
        '<h2 id="laboratorios">RecoveryAI y observador temporal</h2>',
        table(("Comprobación", "Runtime y SQLite"), list(m.get("observer_comparison", {}).items())),
        table(("Base lateral esperada", "Presencia", "Integridad", "Tablas", "Vínculos y muestra"),
              [(name, x["exists"], x["integrity"], x["tables"], x["metrics"])
               for name, x in labs.get("databases", {}).items()]),
        f"<p>Ubicaciones históricas excluidas: {esc(list(labs.get('historical', {})))}. El runtime y la base lateral "
        "se leen en instantes independientes. Las discrepancias deben contrastarse con los cursores y los sellos.</p>",
        table(("Horizonte", "Pares", "Partidos", "Positivos", "Brier referencia", "Brier alternativo"),
              [(h, q["paired_n"], q["unique_fixtures"], q["positives"], q["reference_brier"], q["challenger_brier"])
               for h, q in temporal.get("horizons", {}).items()]),
        '<h2 id="partido">Recorrido de un partido</h2>',
        f"<p><strong>{esc(case.get('status'))}</strong> · Fixture {esc(case.get('fixture_id'))} · "
        f"{esc(case.get('teams'))}.</p>",
    ]
    if case.get("fixture_id") is not None:
        details.extend([
            '<p><a href="EVIDENCIA/partido_trazado.json">Expediente del partido con fuentes enlazadas</a></p>',
            table(("ID", "Versión", "Cerebro", "Minuto", "Línea", "Probabilidad", "OpenAI al congelar", "Resultado", "Verificación"),
                  [(c["id"], c["engine_version"], c["brain"], c["minute"], c["line"], pct(c["probability"]),
                    c["openai_at_freeze"], c["status"], c["settlement_check"]) for c in case.get("contracts", [])]),
            f"<p>Fuentes de detalle: {esc(case.get('evidence_counts'))}. "
            f"Tablas faltantes: {esc(case.get('missing_tables'))}. {esc(case.get('links_scope'))}</p>",
            '<details><summary>Cronología de las fuentes disponibles</summary>',
            table(("UTC", "Etapa", "Tabla", "Identificador", "Dato"),
                  [(t["at"], t["phase"], t["source"], t["id"], t["detail"]) for t in case.get("timeline", [])]),
            "</details>",
        ])
    details.extend([
        '<h2 id="hallazgos">Hallazgos, riesgos y alcance</h2>',
        table(("Comprobación", "Grado de evidencia", "Archivos", "Resultado"),
              [(r["title"], r["grade"], r["files"], r["evidence"]) for r in report.get("findings", [])]),
        '<p>Los riesgos estáticos necesitan una prueba de ejecución antes de atribuirles una incidencia LIVE. '
        'Las referencias de tests indican cobertura declarada; este diagnóstico no ejecuta la suite en producción.</p>',
        '<ul>' + "".join("<li>" + esc(x) + "</li>" for x in report.get("limitations", [])) + "</ul>",
    ])
    return page("Total Intelligence Audit", "\n".join(details))


def write_diagrams(directory):
    for name, title, layout in (
        ("ARQUITECTURA.html", "Arquitectura JHONNY ELITE", ARCHITECTURE),
        ("CADENA_DE_MANDO.html", "Cadena de mando JHONNY ELITE", CHAIN),
    ):
        (directory / name).write_text(page(title, f"<h1>{esc(title)}</h1>" + diagram(layout)), encoding="utf-8")
