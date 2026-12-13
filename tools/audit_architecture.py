"""Static source inventory and dependency maps for the local diagnostic."""
from __future__ import annotations

import ast
import csv
import hashlib
import importlib.util
import os
import re
import sys
from collections import defaultdict


EXCLUDED = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "site-packages",
            "node_modules", "backups", "migration_backups", "reports", ".runtime", "data"}
EXTENSIONS = {".py", ".pyw", ".bat", ".cmd", ".ps1", ".sh", ".html", ".js", ".css", ".json",
              ".md", ".txt", ".toml", ".ini", ".cfg", ".yaml", ".yml", ".xml", ".sql",
              ".png", ".jpg", ".jpeg", ".webp", ".svg", ".pkl", ".joblib", ".onnx", ".npz"}
ENTRIES = {"run.py", "elite_next/app.py"}
LEGACY = {"app_next31", "app_next32", "install_r5", "install_repair_v32", "apply_update_r5",
          "prepare_complete_v31", "prepare_complete_v32", "build_release_v3", "verify_release_r5"}

EFFECTS = {
    "engine": ("Reloj, capturas, revisiones y plan de adquisición", "Autoriza con Master o registra cada motivo de bloqueo por cerebro"),
    "match_state": ("Estado precedente, fase y orden de recepción", "Descarta respuestas anteriores y admite correcciones trazables del proveedor"),
    "config": ("Parámetros privados y valores de la versión", "Aplica límites de API, cadencia, reserva y modo SHADOW a los consumidores"),
    "provider": ("Endpoint, parámetros y presupuesto", "Entrega observaciones crudas con llamada, recepción y huella verificables"),
    "scanner": ("Partidos elegibles, edad y necesidad de ventanas", "Ordena capturas estadísticas dentro del presupuesto"),
    "coverage": ("Liga, temporada y catálogo autorizado", "Admite o excluye el partido antes de consumir el análisis de su mercado"),
    "datatruth": ("Capturas bilaterales y reloj del proveedor", "Verifica deltas, ventanas continuas y campos utilizables de cada cerebro"),
    "brains": ("Estadísticas, contexto, modelos y revisión vigente", "Produce tres candidaturas y el veredicto contextual central"),
    "models": ("Reloj, acumulados, tasas y evidencia bilateral", "Estima conteos futuros y probabilidades de cada evento"),
    "match_clock": ("Fase, minuto y añadido observado", "Determina exposición reglamentaria y limita horizontes"),
    "openai_review": ("Expediente acotado, referencias y presupuesto autorizado", "Devuelve veredicto vinculado al contenido exacto recibido"),
    "coordination": ("Candidatura, evidencia vigente y comprobaciones", "Calcula admisión por cerebro y conserva el motivo atribuible a Master"),
    "event_ledger": ("Autorización, análisis persistente, reloj y resultado verificado", "Congela entradas inmutables y certifica sus desenlaces"),
    "storage": ("Observaciones, decisiones y modificaciones transaccionales", "Guarda evidencia y aplica comparaciones atómicas contra el estado actual"),
    "temporal_runtime_v32": ("Contratos persistidos y cierres posteriores a la captura", "Sella pronósticos de los tres cerebros y calcula medidas pareadas"),
    "temporal_v32": ("Ventanas bilaterales, calidad y perfil del partido", "Proyecta GOLES 5/10/15 y aporta riesgos selectivos para FT"),
    "final_queue": ("Contratos pendientes y lecturas reglamentarias", "Certifica marcador y córners mediante comprobación posterior al partido"),
    "markets": ("Cuotas de API-Football y catálogo LIVE", "Normaliza y verifica partido, selección, línea, periodo y marca de tiempo"),
    "market_assessment": ("Probabilidades por línea y ofertas verificadas", "Vincula cada línea a su precio y registra alternativas de córners en SHADOW"),
    "learned_models": ("Muestras as-of o artefacto de investigación explícito", "Entrena y mide alternativas cronológicas fuera de la inferencia desplegada"),
    "presentation": ("Estado del motor y precio de la línea exacta", "Proyecta la evidencia y las limitaciones visibles en el panel"),
    "recovery_runtime_v31": ("Análisis existentes y cierres certificados", "Supervisa bases de investigación que conservan muestras, sellos y etiquetas"),
    "training_validation_r55": ("Evidencia con cortes cronológicos", "Compara desempeño fuera de muestra para decidir una futura validación"),
    "diagnostic_core_r5": ("Corte SQLite, fuentes y endpoints en localhost", "Publica inventario, riesgos, trazas y pruebas de procedencia"),
    "manage": ("Configuración local, manifiesto y ZIP verificado", "Prepara el entorno, respalda SQLite y puede revertir el código en una actualización"),
    "panel.js": ("Respuestas JSON de la API y selección del operador", "Actualiza vistas y filtra contratos por versión, periodo y cerebro"),
    "panel_ui.js": ("Contrato congelado, precio y estado de seguimiento", "Muestra las entradas, reentradas y liquidaciones de la versión seleccionada"),
    "recovery.js": ("Lecturas de los tres observadores de investigación", "Presenta cobertura, grupos capturados y desenlaces"),
    "index.html": ("Plantilla principal y recursos estáticos", "Define el panel, sus controles y los recursos que carga"),
    "coverage_catalog.json": ("Catálogo distribuido de ligas y niveles", "Delimita competiciones que se pueden verificar"),
    "coverage_verified_next2.json": ("Evidencia local acumulada por liga y temporada", "Aporta cobertura comprobada al resolver admisión"),
    "news_evidence.json": ("Noticias locales aportadas y fechadas", "Adjunta contexto externo solo si es pertinente y vigente"),
    ".env": ("Configuración y claves locales", "Selecciona modo, credenciales, rutas y techos operativos"),
    ".env.example": ("Nombres y valores iniciales de configuración", "Guía la instalación y el ajuste manual"),
    "requirements.txt": ("Declaración de dependencias de producción", "Fija las bibliotecas que instala el entorno"),
    "requirements-test.txt": ("Declaración de dependencias de verificación", "Fija las bibliotecas del entorno de pruebas"),
    "VERSION.json": ("Identidad declarada del paquete", "Sirve para verificar instalación, manifiesto y actualización"),
    "MANIFIESTO.json": ("Rutas y huellas de la distribución", "Vincula cada archivo con la versión y verifica su integridad"),
}

# Archivo | función | participación | evidencia que admite una afirmación de actividad.
ROLES = {}
for line in """
run|Servidor local y entrada de proceso|Arranque|RUNTIME_IDENTIFICADO
app|FastAPI, panel y arranque de observadores|Control del ciclo|RUNTIME_IDENTIFICADO
engine|Adquisición, análisis, enriquecimiento y coordinación|Orquestación|NEXT21_WORKER_START
config|Parámetros, perfiles, presupuesto y rutas|Configuración|
provider|API-Football, caché y procedencia|Adquisición|API_FOOTBALL
scanner|Planificación y continuidad temporal|Adquisición|TRAZAS_ESCANER
coverage|Catálogo de competiciones|Admisión|COMPETITION_FILTER_SUMMARY
competition_registry|Identidad y verificación por liga y temporada|Admisión|LEAGUE_VERIFIED_BY_PROVIDER
coverage_matrix|Matriz de preparación por cerebro|Evidencia|
coverage_observed|Lectura de cobertura observada|Auditoría|
datatruth|Normalización, calidad y ventanas de datos|Evidencia|CAPTURAS
match_clock|Fase y exposición reglamentaria|Evidencia temporal|
live_priority|Detección de cambios materiales|Planificación|NEXT21_MATERIAL_LIVE_CHANGE
scout|Selección de precandidatos|Investigación|
enrichment_priority|Reparto de slots de enriquecimiento|Planificación|
candidate_lifecycle|Compuerta de historia antes de congelar|Admisión|NEXT22_BILATERAL_RESEARCH_COMPLETE
data_intelligence|Compatibilidad de expedientes e historia|Contexto|
league_intelligence|Perfil de liga y temporada|Contexto|
context_intelligence|Historia bilateral, alineaciones y eventos|Contexto|NEXT22_BILATERAL_RESEARCH_COMPLETE
tactics|Comparador de criterios tácticos|Contexto para Master|
news_evidence|Lectura de noticias locales fechadas|Contexto opcional|
brains|GOLES, FT, CÓRNERS y MasterDecisionAI|Probabilidad, selección y autoridad|CONTRATOS
models|Distribuciones de conteos|Probabilidad|CONTRATOS
reference_models_v154|Modelo de referencia histórica|Investigación manual|
learned_models|Ajuste, validación y carga de artefactos|Inferencia condicional|
neural|MLP experimental y lector de pesos|Hipótesis SHADOW|
markets|Normalización y vigencia de precios|Referencia de mercado|MERCADO
market_assessment|Evaluación de cuota para la línea exacta|Evidencia de mercado|
openai_review|Expediente, presupuesto y referencias de IA|Revisión auxiliar|LLAMADAS_IA
ai_contracts|Valida contrato de evidencia|Revisión auxiliar|
coordination|Etapas del candidato y rechecks|Coordinación de Master|ETAPA_MASTER
ai_audit|Traza antes y después de la revisión|Auditoría|
ai_audit_r54|Agregados de colaboración|Consulta del panel|
storage|Persistencia SQLite, WAL y compresión|Registro central|ANALISIS
event_ledger|Contrato, seguimiento y resultado|Registro y liquidación|CONTRATOS
results|Congelamiento y compatibilidad de resultados|Registro y liquidación|CONTRATOS
final_queue|Agenda de comprobación reglamentaria|Liquidación|FINAL_VERIFY_PROVIDER_PROBE
daily_results|Resúmenes por periodo|Lectura histórica|
recovery_runtime_v31|Supervisor 1B/1C|Laboratorio separado|RECOVERY
opportunity_sampling_v31|Sorteo, estratos y claves|Muestreo lateral|
opportunity_policy_v31|Admisión experimental CÓRNERS temprano|Laboratorio lateral|
opportunity_recovery|Clasificación y etiquetas de oportunidades|Investigación lateral|
temporal_runtime_v32|Observador, capturas y sellos|Validación lateral|TEMPORAL
temporal_v32|Alternativas de GOLES y contexto bilateral FT|Hipótesis SHADOW|HIPOTESIS_TEMPORAL
timing_shadow|Proyecciones temporales de referencia|Hipótesis SHADOW|
evaluation_v32|Frontera de evaluación|Cohortes|
calibration_lab|Brier, Log Loss y fiabilidad|Evaluación descriptiva|
audit_v32|Lectura y cronología de evidencia|Evaluación|
readiness|Condiciones de preparación|Diagnóstico|
presentation|Proyección del panel y cuota observada|Lectura y presentación|
demo|Estado sintético en DEMO|Simulación|
version|Identidad del motor|Separación de versiones|
manage|Instalación, actualización, verificación e informes|Operación manual|
release_integrity|Manifiesto y verificación de hashes|Integridad|
local_runtime|Bloqueo local, instancia y parada|Operación|
diagnostic_core_r5|Recolector del diagnóstico local|Informe de solo lectura|DIAGNOSTICO
audit_architecture|Inventario y dependencias de código|Análisis estático|DIAGNOSTICO
audit_evidence|Cohortes, laboratorios y recorrido de partido|Evidencia de auditoría|DIAGNOSTICO
audit_presentation|Informe portátil y diagramas|Salida de auditoría|DIAGNOSTICO
collect_opportunity_sample_v31|Captura y conciliación 1B|Investigación lateral|RECOVERY
collect_policy_v31|Captura y conciliación 1C|Investigación lateral|RECOVERY
audit_opportunity_recovery_v31|Comprueba procedencia de grupos|Investigación lateral|
import_news_v3|Importa noticias aportadas por el operador|CLI manual|
train_probabilistic|Entrena modelos con datos cronológicos|CLI manual|
export_training_v3|Exporta evidencia para ajuste|CLI manual|
calibrate_goals_corners_r53|Ajuste y validación experimental|CLI manual|
learning_validation_r55|Comprobaciones cronológicas y causalidad|Auditoría manual|
compact_history_r5|Compresión retrospectiva|Mantenimiento|
migrate_v3|Copia y preservación de bases|Migración|
audit_next32|Inspección temporal y de cohortes|Auditoría manual|
export_audit_v3|Exportación forense offline|Auditoría manual|
report_summary_r5|Resumen operativo|Auditoría manual|
health_check_r5|Verifica código y SQLite|Mantenimiento|
offline_test|Pruebas en estado aislado|Validación offline|
r54_openai_master|Chequeos de referencias y autoridad|Validación offline|
""".strip().splitlines():
    name, role, effect, proof = line.split("|")
    ROLES[name] = (role, effect, proof)

SQL = re.compile(r'\b(CREATE\s+(?:TABLE|VIEW|TRIGGER|INDEX)|ALTER\s+TABLE|INSERT\s+(?:OR\s+\w+\s+)?INTO|'
                 r'UPDATE|DELETE\s+FROM|FROM|JOIN|REFERENCES|PRAGMA)\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?'
                 r'["\x60\[]?([a-zA-Z_]\w*)', re.I)
SQL_START = re.compile(r'^\s*(SELECT|WITH|CREATE|ALTER|DELETE|UPDATE|INSERT|PRAGMA|DROP|VACUUM)\b', re.I)
TASKS = {"create_task", "gather", "as_completed", "wait_for", "add_done_callback", "to_thread", "Thread", "Popen"}
PANEL = re.compile(r'/((?:api|assets)/[a-zA-Z0-9_./-]+)')


def own_files(root):
    """Do not descend into generated state, environments or links."""
    root = root.resolve()
    output = []
    for folder, dirs, files in os.walk(root, followlinks=False):
        parent = root / folder
        dirs[:] = [d for d in dirs if d not in EXCLUDED and not d.startswith((".", "$"))
                   and not (parent / d).is_symlink() and (parent / d).resolve().is_relative_to(root)]
        for name in files:
            p = parent / name
            if not p.is_symlink() and p.resolve().is_relative_to(root):
                if name in {".env", ".env.example", ".gitignore", "PAUSAR_RECOVERY_NEXT31.flag"} or (
                    not name.startswith(".") and p.suffix.lower() in EXTENSIONS
                ):
                    output.append(p)
    for name in ("coverage_verified_next2.json","news_evidence.json"):
        evidence = root / "data" / name
        if evidence.is_file() and not evidence.is_symlink() and evidence.resolve().is_relative_to(root):
            output.append(evidence)
    return sorted(output, key=lambda p: p.relative_to(root).as_posix().casefold())


def module(rel):
    return rel.rsplit(".", 1)[0].replace("/", ".").removesuffix(".__init__")


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return ".".join(filter(None, (dotted(node.value), node.attr)))
    return ""


class SourceMap(ast.NodeVisitor):
    def __init__(self, rel, modules, maps):
        self.rel, self.modules, self.maps = rel, modules, maps
        self.scope = []
        self.classes = []
        self.bindings = [{}]

    def add(self, key, node, *data):
        self.maps[key].append((self.rel, node.lineno, ".".join(self.scope) or "<módulo>", *data))

    def target(self, name):
        while name:
            if name in self.modules:
                return self.modules[name]
            name = name.rpartition(".")[0]
        return ""

    def register(self, node, name, alias, bound):
        target = self.target(name)
        self.bindings[-1][alias] = bound
        category = "PROPIO" if target else "ESTÁNDAR" if name.split(".")[0] in sys.stdlib_module_names else "EXTERNO"
        self.add("IMPORTS", node, name, alias, target, category)

    def visit_Import(self, node):
        for item in node.names:
            alias = item.asname or item.name.split(".")[0]
            self.register(node, item.name, alias, item.name if item.asname else alias)

    def visit_ImportFrom(self, node):
        base = node.module or ""
        if node.level:
            package = module(self.rel)
            if not self.rel.endswith("__init__.py"):
                package = package.rpartition(".")[0]
            try:
                base = importlib.util.resolve_name("." * node.level + base, package)
            except ImportError:
                return
        for item in node.names:
            name = ".".join(filter(None, (base, item.name)))
            self.register(node, name, item.asname or item.name, name)

    def body(self, node, kind):
        qualname = ".".join([*self.scope, node.name])
        self.add("SIMBOLOS", node, qualname, kind, node.end_lineno)
        self.scope.append(node.name)
        self.bindings.append({})
        for child in node.body:
            self.visit(child)
        self.bindings.pop()
        self.scope.pop()

    def visit_ClassDef(self, node):
        self.add("CLASES", node, node.name, " | ".join(dotted(b) or "<dinámica>" for b in node.bases))
        self.classes.append(node.name)
        self.body(node, "CLASE")
        self.classes.pop()

    def visit_FunctionDef(self, node):
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.args:
                method = dec.func.attr.upper()
                arg = dec.args[0]
                if method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} and isinstance(arg, ast.Constant):
                    if isinstance(arg.value, str) and arg.value.startswith("/"):
                        self.add("ENDPOINTS", dec, method, arg.value, node.name)
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]
        if sum(isinstance(x, ast.stmt) for stmt in body for x in ast.walk(stmt)) >= 4:
            identity = repr([ast.dump(x, include_attributes=False) for x in body]).encode()
            self.add("DUPLICADOS_AST", node, node.name, hashlib.sha256(identity).hexdigest())
        self.body(node, "ASYNC" if isinstance(node, ast.AsyncFunctionDef) else "FUNCIÓN")

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        call = dotted(node.func) or "<dinámica>"
        first, _, tail = call.partition(".")
        bound = next((frame[first] for frame in reversed(self.bindings) if first in frame), "")
        if bound:
            target = ".".join(filter(None, (bound, tail)))
        elif first == "self" and self.classes and tail and "." not in tail:
            target = ".".join([module(self.rel), *self.classes, tail])
        else:
            target = ""
        path = self.target(target)
        self.add("LLAMADAS", node, call, target, path, "CANDIDATO ESTÁTICO" if path else "SIN ENLACE PROPIO")
        action = call.rsplit(".", 1)[-1]
        if action in TASKS:
            subjects = [dotted(x.func if isinstance(x, ast.Call) else x) for x in node.args]
            subjects.extend(dotted(k.value) for k in node.keywords if k.arg == "target")
            self.add("TAREAS", node, call, " | ".join(filter(None, subjects)))
        if action in {"event", "collaboration_event", "_trace_ai_dispatch"}:
            i = {"event": 0, "collaboration_event": 1, "_trace_ai_dispatch": 2}[action]
            arg = node.args[i] if i < len(node.args) else None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and re.fullmatch(r"[A-Z0-9_]+", arg.value):
                self.add("EVENTOS", node, call, arg.value)
        if action in {"execute", "executemany", "executescript"} and node.args and not any(
            isinstance(x, ast.Constant) and isinstance(x.value, str) and SQL_START.search(x.value)
            for x in ast.walk(node.args[0])
        ):
            self.add("SQLITE", node, "SQL DINÁMICO", "<tabla por resolver>", "INDETERMINADO")
        self.generic_visit(node)

    def visit_Constant(self, node):
        if not isinstance(node.value, str) or not SQL_START.search(node.value):
            return
        for verb, table in dict.fromkeys(SQL.findall(node.value)):
            op = " ".join(verb.upper().split())
            if table.upper() in {"ON", "SELECT", "SET"}:
                continue
            access = "LECTURA" if op in {"FROM", "JOIN", "REFERENCES"} else "ESCRITURA"
            if op.startswith(("CREATE", "ALTER", "PRAGMA")):
                access = "ESQUEMA O INSPECCIÓN"
            self.add("SQLITE", node, op, table, access)


def activity(report):
    db = report["database"]
    m = db["metrics"]
    rt = report["runtime"]
    proofs = dict(m.get("event_codes", {}))
    labs = db.get("sidecars", {}).get("databases", {})
    values = {
        "RUNTIME_IDENTIFICADO": sum(x["status"] == "OK" for x in rt.get("endpoint_status", {}).values())
        if rt.get("attribution") == "MODE_VERSION_MATCH" else 0,
        "API_FOOTBALL": m.get("provider_calls_recent_5000", {}).get("by_provider", {}).get("api-football", 0),
        "CAPTURAS": m.get("snapshots", {}).get("total", 0),
        "ANALISIS": m.get("decision_rows", 0),
        "TRAZAS_ESCANER": m.get("scan_trace_rows", 0),
        "CONTRATOS": m.get("cohorts", {}).get("selected_rows", 0),
        "LLAMADAS_IA": m.get("openai_attempts", {}).get("total", 0),
        "ETAPA_MASTER": m.get("openai_master_collaboration", {}).get("candidate_stage_changed_records", 0),
        "MERCADO": m.get("market_observations", {}).get("total", 0),
        "HIPOTESIS_TEMPORAL": m.get("analytical_evidence", {}).get("goal_timing_experimental", 0),
        "TEMPORAL": labs.get("temporal_v32.sqlite", {}).get("tables", {}).get("captures", 0),
        "RECOVERY": sum(labs.get(n, {}).get("tables", {}).get("groups_v31", 0)
                        for n in ("sample_1b.sqlite", "policy_1c.sqlite")),
        "DIAGNOSTICO": 1,
    }
    proofs.update(values)
    return proofs


def build_maps(root, files, code, report, checksum):
    paths = {p.relative_to(root).as_posix(): p for p in files}
    modules = {module(rel): rel for rel in paths if rel.endswith(".py")}
    maps = defaultdict(list)
    parsed = {item["file"]: item for item in code["files"]}
    for rel, path in paths.items():
        if rel in parsed and parsed[rel]["syntax"] == "OK":
            try:
                tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
            except (OSError, SyntaxError):
                continue
            SourceMap(rel, modules, maps).visit(tree)
        if path.suffix.lower() in {".js", ".html", ".css", ".bat", ".cmd", ".ps1", ".sh"}:
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for index, line in enumerate(lines, 1):
                if path.suffix.lower() in {".js", ".html", ".css"}:
                    for match in sorted(set(PANEL.findall(line))):
                        maps["PANEL_API"].append((rel, index, "/" + match))
                else:
                    for match in re.findall(r"[a-zA-Z0-9_/\\.-]+\.py", line, re.I):
                        maps["LANZADORES"].append((rel, index, match.replace("\\", "/")))
    local, external, test_refs = defaultdict(set), defaultdict(set), defaultdict(set)
    for origin, _, _, name, _, target, kind in maps["IMPORTS"]:
        if target and target != origin:
            local[origin].add(target)
            if origin.startswith("tests/"):
                test_refs[target].add(origin)
        if kind == "EXTERNO":
            external[origin].add(name.split(".")[0])
    queue = list(ENTRIES & paths.keys())
    reached = set()
    while queue:
        item = queue.pop()
        if item not in reached:
            reached.add(item)
            queue.extend(local[item] - reached)
    for origin, _, target in maps["LANZADORES"]:
        if target in paths:
            local[origin].add(target)
    for origin, _, ref in maps["PANEL_API"]:
        if ref.startswith("/assets/"):
            target = "elite_next/static/" + ref.removeprefix("/assets/")
            if target in paths:
                local[origin].add(target)
    definitions = {(r[0], r[3]) for r in maps["SIMBOLOS"] if "." not in r[3]}
    maps["LLAMADAS"] = [
        (rel, ln, scope, call, module(rel) + "." + call, rel, "DEFINICIÓN LOCAL")
        if (rel, call) in definitions and not dst else (rel, ln, scope, call, name, dst, confidence)
        for rel, ln, scope, call, name, dst, confidence in maps["LLAMADAS"]
    ]
    activity_counts = activity(report)
    by_path = defaultdict(lambda:defaultdict(list))
    for kind in ("SIMBOLOS","SQLITE","EVENTOS","ENDPOINTS","PANEL_API","LANZADORES"):
        for mapped in maps[kind]:
            by_path[mapped[0]][kind].append(mapped)
    invoked_by=defaultdict(set)
    for origin, targets in local.items():
        for target in targets:
            invoked_by[target].add(origin)
    runtime_attributed={"run","app","engine","provider","scanner","final_queue",
                        "temporal_runtime_v32","recovery_runtime_v31","diagnostic_core_r5"}
    linked_findings = defaultdict(list)
    for item in report.get("findings", []):
        for rel in item.get("files", []):
            linked_findings[rel].append(item["id"])
    declared = set(report["code"]["manifest"].get("declared_files", []))
    for rel, path in paths.items():
        scope = rel.split("/")[0]
        role, influence, proof = ROLES.get(path.stem, ("Archivo propio por tipo o símbolos", "Auxiliar", ""))
        state = "CONECTADO POR IMPORT" if rel in reached else "FUERA DEL GRAFO DE ARRANQUE"
        count = activity_counts.get(proof, 0)
        directly_attributed=bool(count and path.stem in runtime_attributed)
        if directly_attributed:
            state = "ACTIVIDAD CON EVIDENCIA"
        if rel.startswith("tests/"):
            role, influence, state, count = "Prueba de " + path.stem.removeprefix("test_").replace("_", " "), "Pruebas", "PRUEBA DECLARADA", 0
        if path.stem in LEGACY or "/legacy_reference/" in rel:
            role, influence, state, count = "Componente de una arquitectura anterior", "Compatibilidad", "LEGADO IDENTIFICADO", 0
        elif rel == ".env":
            role, influence, state = "Configuración privada, contenido omitido", "Configuración", "PRESENCIA PRIVADA"
        elif scope in {"models", "docs"}:
            role, influence, state = "Artefacto local o documentación", scope, "RECURSO LOCAL"
        elif rel.startswith(("elite_next/static/", "elite_next/templates/")):
            role, influence, state = "Recurso del panel local", "Presentación", "PANEL O RECURSO"
        elif path.suffix in {".bat", ".cmd", ".ps1", ".sh"}:
            role, influence, state = "Lanzador de " + path.stem.replace("_", " ").lower(), "Operación", "LANZADOR"
        elif scope == "tools" and state == "FUERA DEL GRAFO DE ARRANQUE":
            state = "CLI MANUAL O AUXILIAR"
        elif path.suffix.lower() not in {".py", ".pyw"}:
            role, influence, state = "Configuración, catálogo, requisitos o documentación", "Soporte", "RECURSO LOCAL"
        row = parsed.get(rel, {})
        try:
            size = "" if rel == ".env" else path.stat().st_size
            sha = "" if rel == ".env" else row.get("sha256") or checksum(path)
        except OSError:
            size = sha = ""
            state = "ARCHIVO NO LEGIBLE DURANTE EL CORTE"
        issues = ", ".join(linked_findings[rel])
        disposition = ("Revisar archivo legado antes de archivar" if state == "LEGADO IDENTIFICADO"
                       else "Revisar hallazgos" if issues else "Conservar o validar según su función")
        evidence_scope = ("VERSION O RUTA VIGENTE" if proof in {
            "CONTRATOS", "RUNTIME_IDENTIFICADO", "HIPOTESIS_TEMPORAL", "RECOVERY", "DIAGNOSTICO"
        } else "CORTE GENERAL; PUEDE INCLUIR HISTORIAL") if count else "SIN TRAZA ATRIBUIDA"
        references=by_path[rel]
        names=[r[3] for r in references["SIMBOLOS"]][:5]
        reads=sorted({r[4] for r in references["SQLITE"] if r[-1]=="LECTURA"})
        writes=sorted({r[4] for r in references["SQLITE"] if r[-1]=="ESCRITURA"})
        inputs, effect=EFFECTS.get(path.name,EFFECTS.get(path.stem,("","")))
        if rel.startswith("tests/"):
            test_names=[n for n in names if n.startswith("test_") or ".test_" in n]
            inputs="Casos offline y dependencias enlazadas"
            effect="Comprueba "+(", ".join(test_names) if test_names else path.stem.removeprefix("test_").replace("_"," "))
        elif references["LANZADORES"]:
            inputs="Acción manual en Windows"
            effect="Invoca "+", ".join(f"{r[-1]} (línea {r[1]})" for r in references["LANZADORES"][:3])
        elif not effect and path.suffix==".md":
            inputs="Documentación de la distribución"
            effect="Describe instrucciones y criterios de "+path.stem.replace("_"," ").lower()
        elif not effect and path.suffix in {".css",".png",".jpg",".jpeg",".webp",".svg"}:
            inputs="Plantilla o recurso de presentación"
            effect="Define el aspecto visual de "+path.name
        elif not effect and scope=="models":
            inputs="Artefacto o referencia del laboratorio"
            effect="Proporciona "+path.name+" a las herramientas que lo cargan explícitamente"
        elif not effect:
            inputs=", ".join(reads) or ", ".join(sorted(local[rel])[:4]) or "Constantes o contenido propio"
            effect=("Expone "+", ".join(names) if names else
                    "Inicializa el paquete "+scope if path.name=="__init__.py" else "Proporciona el recurso "+path.name)
        locations=[f"{r[4]}:{r[1]}" for r in references["EVENTOS"]][:3]
        locations+= [f"{r[4]}:{r[1]}" for r in references["ENDPOINTS"]][:3]
        influence_proof=("TRAZA DEL COMPONENTE: "+effect if directly_attributed else
                         "FUNCIÓN ESTÁTICA: "+effect)
        trace=(f"{proof} = {count}" if directly_attributed else
               f"{proof} = {count}, evidencia relacionada" if count else "Sin prueba de actividad atribuida")
        connection=("IMPORT DESDE EL MOTOR" if rel in reached else
                    "REFERENCIA DESDE "+", ".join(sorted(invoked_by[rel])[:3]) if invoked_by[rel] else
                    "SIN ENLACE ESTÁTICO DESDE EL MOTOR")
        maps["INVENTARIO_ARCHIVOS"].append((
            rel, "PROGRAMA" if rel in declared else "FUERA DE MANIFIESTO", state, role, influence,
            trace,
            " | ".join(sorted(local[rel])), " | ".join(sorted(external[rel])),
            " | ".join(sorted(test_refs[rel])), size, sha,
            row.get("syntax", ""), issues or "Sin hallazgo específico detectado", disposition,
            connection, evidence_scope, influence_proof, inputs, ", ".join(writes) or effect,
            ", ".join(locations) or ", ".join(names),
        ))
        if issues or state in {"LEGADO IDENTIFICADO", "FUERA DEL GRAFO DE ARRANQUE", "CLI MANUAL O AUXILIAR"}:
            maps["REVISION_ARCHIVOS"].append((rel, state, issues, disposition))
    copies = defaultdict(list)
    for row in maps.pop("DUPLICADOS_AST", []):
        copies[row[-1]].append(row)
    for group in copies.values():
        if len({row[0] for row in group}) > 1:
            maps["DUPLICADOS_AST"].extend(group)
    report["architecture"] = {"files": len(paths), "reachable_modules": len(reached),
                              "map_rows": {key: len(rows) for key, rows in maps.items()},
                              "entrypoints": sorted(ENTRIES & paths.keys())}
    return maps


COLUMNS = {
    "INVENTARIO_ARCHIVOS": ("Ruta", "Manifiesto", "Estado", "Función", "Participación", "Prueba o traza",
                           "Dependencias propias", "Imports externos", "Referencias de pruebas", "Bytes", "SHA-256",
                           "Análisis Python", "Hallazgos", "Disposición propuesta", "Conexión al arranque",
                           "Alcance de la traza", "Influencia observada", "Entradas", "Salidas", "Puntos verificables"),
    "REVISION_ARCHIVOS": ("Ruta", "Estado", "Hallazgos", "Disposición propuesta"),
    "IMPORTS": ("Archivo", "Línea", "Ámbito", "Import", "Alias", "Archivo destino", "Tipo"),
    "LLAMADAS": ("Archivo", "Línea", "Ámbito", "Llamada", "Destino estimado", "Archivo destino", "Resolución"),
    "SQLITE": ("Archivo", "Línea", "Ámbito", "Operación", "Objeto", "Dirección"),
    "TAREAS": ("Archivo", "Línea", "Ámbito", "Operación", "Objetivos"),
    "EVENTOS": ("Archivo", "Línea", "Ámbito", "Escritor", "Código"),
    "SIMBOLOS": ("Archivo", "Línea", "Ámbito", "Símbolo", "Tipo", "Última línea"),
    "CLASES": ("Archivo", "Línea", "Ámbito", "Clase", "Bases"),
    "ENDPOINTS": ("Archivo", "Línea", "Ámbito", "Método", "Ruta", "Función"),
    "PANEL_API": ("Archivo", "Línea", "Ruta o prefijo literal"),
    "LANZADORES": ("Archivo", "Línea", "Entrada referenciada"),
    "DUPLICADOS_AST": ("Archivo", "Línea", "Ámbito", "Función", "SHA de cuerpo"),
}


def export_maps(directory, maps, sanitize):
    directory.mkdir()
    for name, fields in COLUMNS.items():
        with (directory / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file, delimiter=";")
            writer.writerow(fields)
            for row in maps.get(name, []):
                cleaned = (sanitize(x) for x in row)
                writer.writerow(["'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x
                                 for x in cleaned])
