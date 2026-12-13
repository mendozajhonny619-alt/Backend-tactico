#!/usr/bin/env python3
"""JHONNY ELITE R5 Diagnostic Core 1.0.

Read-only system diagnosis. It inspects source code, the local SQLite database,
existing logs, and optional localhost API endpoints. It never calls a sports
provider or OpenAI, never changes models, and never writes to the application DB.
Only its own reports folder is replaced on each run.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import math
import os
import platform
import re
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.audit_architecture import build_maps, export_maps, own_files
from tools.audit_evidence import (analytical_summary, findings, group_contracts, inspect_labs,
                                  chronological_audit, observer_comparison, pending_queue, reproduced_result,
                                  sqlite_cut, trace_fixture, versioned_activity)
from tools.audit_presentation import overview_html, write_diagrams
from tools.release_integrity import manifest_at
from tools.tid_scope import PERIOD_CHOICES, Scope, private_report_copy
from tools.tid_forensics import contract_bundle
from tools.tid_diagnostics import audit as total_audit, retained_observations
from tools.tid_reports import publish as publish_total

TOOL_VERSION = "TOTAL_INTELLIGENCE_DIAGNOSTIC_1.0"
DESKS = ("GOLES", "FT", "CORNERS")
MAX_JSON_RESPONSE = 2_000_000

PIPELINE = [
    ("Arranque", "run.py", ()),
    ("Aplicación", "elite_next/app.py", ("life", "refresh_live_now", "overview_v32", "match_v32", "start_diagnostic")),
    ("API local", "elite_next/app.py", ("panel", "status", "dashboard", "health", "scanner", "next21_diagnostics", "next22_diagnostics", "ai_collaboration", "results", "replay")),
    ("Motor central", "elite_next/engine.py", ("start", "tick", "_refresh_live_network", "discover", "acquire_stats", "analyze_fixture", "start_enrichment_if_needed", "_run_enrichment", "refresh_live_odds", "process_final_settlements", "dashboard", "health")),
    ("Proveedor", "elite_next/provider.py", ("get", "provenance", "background_research")),
    ("Cobertura", "elite_next/competition_registry.py", ("classify_competition", "verification_candidate", "verify_league_response", "competition_context")),
    ("Calidad y memoria", "elite_next/datatruth.py", ("evaluate", "momentum", "normalize_stats")),
    ("Tactica", "elite_next/tactics.py", ("compare23",)),
    ("Modelos", "elite_next/models.py", ("goal_forecast", "remaining_rates", "corners_forecast")),
    ("Tres cerebros y autoridad", "elite_next/brains.py", ("evaluate", "master")),
    ("Mercado", "elite_next/market_assessment.py", ("assess_candidates",)),
    ("OpenAI", "elite_next/openai_review.py", ("review", "dossier", "available")),
    ("Coordinación Master", "elite_next/coordination.py", ("candidate_stage", "authorize_shadow", "master_response")),
    ("Estado de partido", "elite_next/match_state.py", ("provider_state", "clock_identity")),
    ("Historial y settlement", "elite_next/storage.py", ("decision", "event", "log_call", "finish_call", "collaboration_event", "quick_integrity")),
    ("Ledger de eventos", "elite_next/event_ledger.py", ("observe_progress", "report")),
    ("Liquidacion final", "elite_next/final_queue.py", ("process_batch", "bootstrap", "status")),
    ("RecoveryAI", "elite_next/app.py", ("life",)),
    ("Tiempo SHADOW", "elite_next/temporal_v32.py", ("hypothesis", "context_summary", "ft_window")),
    ("Worker temporal", "elite_next/temporal_runtime_v32.py", ("cycle", "run", "start", "stop")),
]

RUNTIME_ENDPOINTS = [
    ("status", "/api/status"),
    ("health", "/api/health"),
    ("scanner", "/api/scanner"),
    ("next21_diagnostics", "/api/next21/diagnostics"),
    ("next32_overview", "/api/analysis/overview"),
    ("next22_calibration", "/api/next22/calibration"),
    ("next22_ai_dispatch", "/api/next22/ai-dispatch?limit=100"),
    ("readiness", "/api/readiness"),
    ("final_verification", "/api/final-verification"),
    ("scan_history", "/api/next2/scan-history?limit=30&expand=true"),
    ("results", "/api/results?limit=300&brain=all&state=all&period=all"),
    ("event_ledger", "/api/event-ledger?limit=300&brain=all&event_type=all&state=all&period=all&cohort=all"),
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def local_now():
    return datetime.now().astimezone().isoformat()


def sha256_file(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def safe_json(value, default=None):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def json_line(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in row) + " |")
    return "\n".join(out)



SENSITIVE_KEYS = {"api_key", "openai_api_key", "je_api_football_key", "je_openai_key",
                  "authorization", "access_token", "refresh_token", "password", "secret",
                  "credential", "credentials", "x-apisports-key", "x-rapidapi-key", "x-api-key"}

def redact(value, secrets=()):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            low = str(key).lower()
            if low in SENSITIVE_KEYS or low.endswith("_api_key") or low.endswith(("_access_token", "_secret", "_password")):
                out[key] = "[REDACTED]"
            else:
                out[key] = redact(item, secrets)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(x, secrets) for x in value]
    if isinstance(value, str):
        if value[:1] in ("{", "["):
            original = safe_json(value)
            if isinstance(original, (dict, list)):
                clean = redact(original, secrets)
                return json_line(clean) if clean != original else value
        for secret in secrets:
            value = value.replace(secret, "[REDACTED]")
        value = re.sub(r"(?i)\bsk-[A-Za-z0-9_-]{12,}\b", "[REDACTED]", value)
        value = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~-]+", "Bearer [REDACTED]", value)
        value = re.sub(r"(?i)(x-apisports-key\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", value)
        value = re.sub(r"(?i)(api[_-]?key\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", value)
    return value


def safe_operational_config(root: Path):
    keys = ("JE_MODE", "JE_INTERNAL_TICK_SEC", "JE_DAILY_API_LIMIT", "JE_DAILY_API_RESERVE",
            "JE_DISCOVERY_TTL_SEC", "JE_STATS_TTL_SEC", "JE_DEEP_STATS_PER_TICK",
            "JE_MAX_PUBLIC_SIGNALS", "JE_OPENAI_ENABLED", "JE_OPENAI_MAX_CALLS_DAILY",
            "JE_OPENAI_DAILY_BUDGET_USD", "JE_LOCAL_PORT", "JE_LEAGUE_VERIFY_MAX_CALLS_DAILY",
            "JE_CONCURRENT_ENRICHMENTS", "JE_LIVE_ODDS_ENABLED", "JE_LIVE_ODDS_POLL_SEC",
            "JE_LIVE_ODDS_MAX_CALLS_DAILY")
    out = {}
    for key in keys:
        value = read_env_scalar(root, key)
        if value is not None:
            out[key] = value
    return out


def resource_snapshot(root: Path, db_path: Path):
    result = {"cpu_logical_count": os.cpu_count(), "ram_total_bytes": None,
              "ram_available_bytes": None, "ram_source": "NOT_AVAILABLE", "disks": {}}
    try:
        if os.name == "nt":
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            mem = MEMORYSTATUSEX(); mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                result.update(ram_total_bytes=int(mem.ullTotalPhys), ram_available_bytes=int(mem.ullAvailPhys),
                              ram_load_percent=int(mem.dwMemoryLoad), ram_source="Windows_GlobalMemoryStatusEx")
        else:
            page = os.sysconf("SC_PAGE_SIZE")
            total = os.sysconf("SC_PHYS_PAGES") * page
            available = os.sysconf("SC_AVPHYS_PAGES") * page
            result.update(ram_total_bytes=int(total), ram_available_bytes=int(available),
                          ram_load_percent=round((total-available)/total*100, 1), ram_source="sysconf")
    except Exception as exc:
        result["ram_error"] = type(exc).__name__
    for name, path in (("program_disk", root), ("database_disk", db_path.parent)):
        try:
            usage = shutil.disk_usage(path)
            result["disks"][name] = {"total_bytes": usage.total, "free_bytes": usage.free,
                                     "used_percent": round((usage.used / usage.total) * 100, 1) if usage.total else None}
        except OSError as exc:
            result["disks"][name] = {"error": type(exc).__name__}
    return result

def read_env_scalar(root: Path, name: str, default=None):
    """Read a setting for local operation or redaction."""
    value = os.environ.get(name)
    env_path = root / ".env"
    if value is None and env_path.is_file():
        try:
            for line in env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                s = line.strip()
                if s.startswith(name + "="):
                    value = s.split("=", 1)[1].strip().strip('"').strip("'")
                    break
        except OSError:
            pass
    return value if value not in (None, "") else default


def resolve_db(root: Path, args):
    if args.db:
        return Path(args.db).expanduser().resolve()
    data_dir = read_env_scalar(root, "JE_DATA_DIR")
    base = Path(data_dir).expanduser() if data_dir else root / "data"
    mode = (read_env_scalar(root, "JE_MODE", "demo") or "demo").lower()
    preferred = base / ("next_live.sqlite" if mode == "live" else "next_demo.sqlite")
    return (root / preferred).resolve()


def table_exists(conn, table):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def table_columns(conn, table):
    if not table_exists(conn, table):
        return set()
    return {r[1] for r in conn.execute('PRAGMA table_info("' + table.replace('"', '""') + '")')}


def table_count(conn, table):
    if not table_exists(conn, table):
        return None
    return int(conn.execute('SELECT COUNT(*) FROM "' + table.replace('"', '""') + '"').fetchone()[0])


def grouped_counts(conn, table, col):
    if col not in table_columns(conn, table):
        return {}
    sql = 'SELECT "' + col + '",COUNT(*) n FROM "' + table + '" GROUP BY "' + col + '" ORDER BY n DESC'
    return {str(r[0] if r[0] is not None else "NULL"): int(r[1]) for r in conn.execute(sql)}


def parse_code(root: Path, source_files):
    files = []
    modules = {}
    errors = []
    function_index = defaultdict(list)
    module_imports = defaultdict(set)
    tests = {"files": 0, "test_functions": 0, "classes": 0}
    routes = []
    todo_hits = []
    exception_handlers = []
    for path in source_files:
        if path.suffix.lower() not in {".py", ".pyw"}:
            continue
        rel = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding="utf-8-sig", errors="replace")
            tree = ast.parse(source, filename=rel)
            parse_status = "OK"
        except Exception as exc:
            source = ""
            tree = None
            parse_status = type(exc).__name__ + ": " + str(exc)[:180]
            errors.append({"file": rel, "error": parse_status})
        lines = source.splitlines()
        if "tests" in path.relative_to(root).parts:
            tests["files"] += 1
        funcs, classes, imports, calls = [], [], [], []
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    local_calls = set()
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call):
                            fn = sub.func
                            if isinstance(fn, ast.Name):
                                local_calls.add(fn.id)
                            elif isinstance(fn, ast.Attribute):
                                local_calls.add(fn.attr)
                    funcs.append({"name": node.name, "line": node.lineno, "end_line": getattr(node, "end_lineno", node.lineno),
                                  "async": isinstance(node, ast.AsyncFunctionDef), "calls": sorted(local_calls)[:100]})
                    function_index[node.name].append({"file": rel, "line": node.lineno})
                    if node.name.startswith("test_"):
                        tests["test_functions"] += 1
                    calls.extend(sorted(local_calls))
                elif isinstance(node, ast.ClassDef):
                    classes.append({"name": node.name, "line": node.lineno})
                    if "tests" in path.relative_to(root).parts:
                        tests["classes"] += 1
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        base = "elite_next" if rel.startswith("elite_next/") else ""
                        if node.module:
                            imports.append(base + "." + node.module if base else node.module)
                        else:
                            for alias in node.names:
                                imports.append(base + "." + alias.name if base else alias.name)
                    elif node.module:
                        imports.append(node.module)
                if isinstance(node, ast.ExceptHandler):
                    has_traceback = False
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call):
                            fn = sub.func
                            name = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else ""
                            if name in ("format_exc", "extract_tb", "exception"):
                                has_traceback = True
                            if isinstance(fn, ast.Name) and fn.id == "print":
                                if any(isinstance(a, ast.keyword) and a.arg == "exc_info" for a in sub.keywords):
                                    has_traceback = True
                    exception_handlers.append({"file": rel, "line": node.lineno,
                        "exception_type": ast.unparse(node.type) if node.type is not None else "BARE_EXCEPT",
                        "traceback_captured": has_traceback})
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                            if dec.func.attr in ("get", "post", "put", "delete", "patch"):
                                args = [ast.literal_eval(x) if isinstance(x, ast.Constant) else None for x in dec.args[:1]]
                                routes.append({"file": rel, "function": node.name, "method": dec.func.attr.upper(),
                                               "path": args[0] if args else None, "line": dec.lineno})
        for n, line in enumerate(lines, 1):
            if re.search(r"\b(TODO|FIXME|PLACEHOLDER|NotImplementedError)\b", line, re.I):
                todo_hits.append({"file": rel, "line": n, "marker": "TODO_O_PENDIENTE"})
        module = rel[:-3].replace("/", ".") if rel.endswith(".py") else rel
        modules[module] = imports
        module_imports[module].update(imports)
        files.append({"file": rel, "bytes": path.stat().st_size, "sha256": sha256_file(path),
                      "lines": len(lines), "syntax": parse_status, "functions": funcs,
                      "classes": classes, "imports": sorted(set(imports)),
                      "calls_unique": sorted(set(calls))[:180]})
    hash_groups = defaultdict(list)
    for f in files:
        hash_groups[f["sha256"]].append(f["file"])
    duplicates = [v for v in hash_groups.values() if len(v) > 1]
    return {"files": files, "modules": modules, "module_imports": module_imports,
            "function_index": function_index, "syntax_errors": errors, "tests": tests,
            "routes": routes, "todo_hits": todo_hits, "duplicate_content_groups": duplicates,
            "exception_observability": {"handlers_total": len(exception_handlers),
                "handlers_with_traceback": sum(1 for x in exception_handlers if x["traceback_captured"]),
                "handlers_without_traceback": [x for x in exception_handlers if not x["traceback_captured"]][:250],
            "critical_files": ["elite_next/engine.py", "elite_next/provider.py", "elite_next/openai_review.py",
                               "elite_next/app.py", "elite_next/app.py", "elite_next/final_queue.py", "elite_next/storage.py"],
            "critical_handlers_without_traceback": [x for x in exception_handlers if not x["traceback_captured"] and
                x["file"] in ("elite_next/engine.py", "elite_next/provider.py", "elite_next/openai_review.py",
                              "elite_next/app.py", "elite_next/app.py", "elite_next/final_queue.py", "elite_next/storage.py")][:150]}}


def module_reachability(code):
    graph = code["module_imports"]
    known = set(graph)
    seeds = {"elite_next.app", "elite_next.engine", "run"}
    reached = set()
    todo = list(seeds)
    while todo:
        mod = todo.pop()
        if mod in reached:
            continue
        reached.add(mod)
        for imp in graph.get(mod, set()):
            candidate = imp
            if candidate in known and candidate not in reached:
                todo.append(candidate)
            elif candidate.startswith("elite_next.") and candidate in known and candidate not in reached:
                todo.append(candidate)
    return {"static_reachable": sorted(reached & known),
            "not_seen_in_static_import_graph": sorted(known - reached),
            "note": "Imports dinamicos, plugins y referencias por nombre pueden no aparecer en el grafo estatico; no eliminar archivos solo por esta lista."}


def manifest_check(root: Path):
    path = root / "MANIFIESTO.json"
    if not path.is_file():
        return {"state": "MISSING_MANIFEST", "checked": 0, "failures": []}
    try:
        manifest = manifest_at(root)
    except (OSError, ValueError) as exc:
        return {"state": "INVALID_MANIFEST", "checked": 0, "failures": [type(exc).__name__]}
    failures, checked = [], 0
    for rel, expected in manifest["files"].items():
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            failures.append({"file": rel, "reason": "PATH_ESCAPE"})
            continue
        if not target.is_file():
            failures.append({"file": rel, "reason": "MISSING"})
            continue
        checked += 1
        try:
            actual = sha256_file(target)
        except OSError:
            failures.append({"file": rel, "reason": "UNREADABLE"})
            continue
        if actual != expected:
            failures.append({"file": rel, "reason": "HASH_MISMATCH", "actual": actual, "expected": expected})
    return {"state": "OK" if not failures else "MISMATCH", "version": manifest.get("version"),
            "declared_count": len(manifest["files"]), "declared_files": sorted(manifest["files"]), "checked": checked,
            "failures": failures[:300]}


def find_symbol(code, file_rel, name):
    for f in code["files"]:
        if f["file"] == file_rel:
            for fn in f["functions"]:
                if fn["name"] == name:
                    return {"file": file_rel, "function": name, "line": fn["line"], "end_line": fn["end_line"], "async": fn["async"]}
    return None


def pipeline_map(code, root):
    rows = []
    for stage, file_rel, symbols in PIPELINE:
        found = [find_symbol(code, file_rel, s) for s in symbols]
        rows.append({"stage": stage, "file": file_rel, "exists": (root / file_rel).is_file(),
                     "module_entrypoint": (file_rel == "run.py"),
                     "symbols": [{**x, "calls": next((fn.get("calls", []) for f in code["files"] if f["file"] == file_rel
                        for fn in f["functions"] if fn["name"] == x["function"] and fn["line"] == x["line"]), [])} for x in found if x],
                    "missing_symbols": [s for s, x in zip(symbols, found) if x is None]})
    return rows


class LocalOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_runtime(base_url):
    result = {"base_url": None, "connected": False, "endpoints": {}}
    try:
        parsed = urllib.parse.urlsplit(base_url)
        allowed = (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
                   and parsed.username is None and parsed.password is None and not parsed.query
                   and not parsed.fragment and parsed.path in ("", "/") and parsed.port is not None)
    except ValueError:
        allowed = False
    if not allowed:
        result["blocked"] = "SOLO_HTTP_LOOPBACK_SIN_REDIRECCIONES"
        return result
    result["base_url"] = base_url
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), LocalOnlyRedirects())
    for name, path in RUNTIME_ENDPOINTS:
        item = {"path": path, "status": "NOT_QUERIED", "observed_at": utc_now()}
        try:
            req = urllib.request.Request(base_url.rstrip("/") + path,
                                         headers={"Accept": "application/json", "User-Agent": TOOL_VERSION})
            with opener.open(req, timeout=2.0) as response:
                raw = response.read(MAX_JSON_RESPONSE + 1)
                if len(raw) > MAX_JSON_RESPONSE:
                    item.update(status="RESPONSE_TOO_LARGE", http_status=response.status)
                else:
                    data = json.loads(raw)
                    item.update(status="OK", http_status=response.status, data=data)
                    result["connected"] = True
        except urllib.error.HTTPError as exc:
            item.update(status="HTTP_ERROR", http_status=exc.code)
        except (OSError, ValueError) as exc:
            item.update(status="UNAVAILABLE", error_type=type(exc).__name__)
        item["observed_at"] = utc_now()
        result["endpoints"][name] = item
    return result


def rows_to_dicts(conn, sql, args=(), limit=None):
    try:
        cur = conn.execute(sql, args)
        rows = cur.fetchall()
        if limit is not None:
            rows = rows[:limit]
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []


def parse_event_entry(row):
    entry = safe_json(row.get("entry_json"), {}) or {}
    outcome = safe_json(row.get("outcome_json"), {}) or {}
    if not isinstance(entry, dict): entry = {}
    if not isinstance(outcome, dict): outcome = {}
    return entry, outcome


def score_metrics(pairs):
    vals = []
    for probability, outcome in pairs:
        if isinstance(probability, (int, float)) and not isinstance(probability, bool) and 0 <= probability <= 1:
            y = 1.0 if outcome == "WON" else 0.0
            vals.append((float(probability), y))
    if not vals:
        return {"n": 0, "brier": None, "log_loss": None}
    brier = sum((p - y) ** 2 for p, y in vals) / len(vals)
    ll = -sum(math.log(max(1e-12, p if y else 1-p)) for p, y in vals) / len(vals)
    bins = []
    for i in range(10):
        lo, hi = i / 10, (i + 1) / 10
        subset = [(p, y) for p, y in vals if lo <= p < hi or (i == 9 and p == 1.0)]
        if subset:
            avg_p = sum(p for p, _ in subset) / len(subset)
            observed = sum(y for _, y in subset) / len(subset)
            bins.append({"range": f"{lo:.1f}-{hi:.1f}", "n": len(subset),
                         "mean_probability": round(avg_p, 4), "observed_rate": round(observed, 4),
                         "absolute_gap": round(abs(avg_p-observed), 4)})
    return {"n": len(vals), "brier": round(brier, 6), "log_loss": round(ll, 6),
            "reliability_bins": bins,
            "note": "Metricas descriptivas de contratos resueltos; no demuestran rentabilidad ni independencia entre partidos."}


def summarize_events(rows):
    by_brain = {d: {"WON": 0, "LOST": 0, "VOID": 0, "PENDING": 0, "other": 0,
                    "unique_fixtures": 0, "first_entries": 0, "reentries": 0} for d in DESKS}
    fixtures_by_brain = defaultdict(set)
    per_brain_scores = defaultdict(list)
    per_minute = defaultdict(Counter)
    model_status = Counter()
    model_version = Counter()
    openai_status = Counter()
    market_status = Counter()
    market_lookup = Counter()
    price_flags = Counter()
    quality_status = Counter()
    coverage_tier = Counter()
    competition = Counter()
    horizons = Counter()
    lines = Counter()
    temporal_flags = Counter()
    by_fixture_brain = defaultdict(list)
    first_reentry = {d: {"first": Counter(), "reentry": Counter()} for d in DESKS}
    for row in rows:
        entry, outcome = parse_event_entry(row)
        brain = row.get("brain") or entry.get("brain") or "UNKNOWN"
        if brain not in by_brain:
            continue
        status = row.get("status") or "UNKNOWN"
        if status in by_brain[brain]: by_brain[brain][status] += 1
        else: by_brain[brain]["other"] += 1
        fid = row.get("fixture_id")
        fixtures_by_brain[brain].add(fid)
        by_fixture_brain[(brain, fid)].append(row)
        if status in ("WON", "LOST"):
            per_brain_scores[brain].append((entry.get("probability"), status))
        minute = entry.get("entry_minute")
        if isinstance(minute, (int, float)):
            bucket = "<30" if minute < 30 else "30-44" if minute < 45 else "45-59" if minute < 60 else "60-74" if minute < 75 else "75-84" if minute < 85 else "85+"
            per_minute[brain][bucket + "_" + status] += 1
        model_status[str(entry.get("model_status") or "UNKNOWN")] += 1
        model_version[str(entry.get("model_version") or "UNKNOWN")] += 1
        openai_status[str(entry.get("openai_status_at_freeze") or "UNKNOWN")] += 1
        market_status[str(entry.get("market_status") or "UNKNOWN")] += 1
        market_lookup[str(entry.get("market_lookup_status") or "UNKNOWN")] += 1
        price_flags["contracts_with_price"] += entry.get("price_at_entry") is not None
        price_flags["price_at_entry_verified"] += entry.get("market_price_at_entry_verified") is True
        price_flags["market_execution_certified"] += entry.get("market_execution_certified") is True
        quality_status[str(((entry.get("quality") or {}).get("state")) or "UNKNOWN")] += 1
        cc = entry.get("competition_context") or {}
        elig = cc.get("eligibility") or {}
        coverage_tier[str(elig.get("tier") or cc.get("tier") or "UNKNOWN")] += 1
        competition_key = str(elig.get("league_id") or cc.get("league_id") or "?") + ":" + str(elig.get("league") or cc.get("name") or "UNKNOWN")
        competition[competition_key] += 1
        horizons[str(row.get("horizon") or entry.get("event_contract", {}).get("horizon") or "UNKNOWN")] += 1
        line_value = entry.get("line")
        if line_value is None:
            line_value = (entry.get("event_contract") or {}).get("line")
        lines[brain + ":" + str(line_value if line_value is not None else "UNKNOWN")] += 1
        evidence = entry.get("evidence") or {}
        clock = entry.get("clock") or {}
        temporal = evidence.get("temporal_window_verified")
        if temporal is None:
            temporal = evidence.get("two_windows_verified")
        temporal_flags["VERIFIED" if temporal is True else "NOT_VERIFIED" if temporal is False else "NOT_RECORDED"] += 1
        if clock:
            temporal_flags["CLOCK_VALID" if clock.get("usable", clock.get("valid")) is True else "CLOCK_INVALID_OR_UNKNOWN"] += 1
    for brain, fid in by_fixture_brain:
        items = sorted(by_fixture_brain[(brain, fid)], key=lambda x: x.get("entry_at") or "")
        if brain in by_brain and items:
            by_brain[brain]["first_entries"] += 1
            by_brain[brain]["reentries"] += max(0, len(items) - 1)
            first_reentry[brain]["first"][items[0].get("status") or "UNKNOWN"] += 1
            for later in items[1:]:
                first_reentry[brain]["reentry"][later.get("status") or "UNKNOWN"] += 1
    for brain, info in by_brain.items():
        info["unique_fixtures"] = len(fixtures_by_brain[brain])
        resolved = info["WON"] + info["LOST"]
        info["resolved"] = resolved
        info["hit_rate"] = round(info["WON"] / resolved, 4) if resolved else None
    merged = {k: sum(v[k] for v in by_brain.values()) for k in ("WON", "LOST", "VOID", "PENDING", "other")}
    resolved = merged["WON"] + merged["LOST"]
    return {"by_brain": by_brain, "totals": {**merged, "resolved": resolved,
            "hit_rate": round(merged["WON"] / resolved, 4) if resolved else None,
            "unique_fixture_brain_pairs": len(by_fixture_brain)},
            "brier_logloss_by_brain": {b: score_metrics(per_brain_scores[b]) for b in DESKS},
            "minute_buckets": {b: dict(v) for b, v in per_minute.items()},
            "first_vs_reentry": {b: {k: dict(v) for k, v in val.items()} for b, val in first_reentry.items()},
            "model_status": dict(model_status), "model_version": dict(model_version),
            "openai_status_at_freeze": dict(openai_status), "market_status": dict(market_status),
            "market_lookup_at_freeze": dict(market_lookup), "price_flags_at_freeze": dict(price_flags),
            "quality_status": dict(quality_status), "competition_tier": dict(coverage_tier),
            "competition": dict(competition.most_common(100)), "horizons": dict(horizons),
            "lines_by_brain": dict(lines), "evidence_flags": dict(temporal_flags)}


def summarize_candidate_result(rows):
    by_brain = {d: Counter() for d in DESKS}
    fixtures = {d: set() for d in DESKS}
    scores = defaultdict(list)
    for row in rows:
        brain = row.get("brain")
        if brain not in by_brain:
            continue
        status = row.get("status") or "UNKNOWN"
        by_brain[brain][status] += 1
        fixtures[brain].add(row.get("fixture_id"))
        if status in ("WON", "LOST"):
            scores[brain].append((row.get("probability"), status))
    out = {}
    for brain in DESKS:
        c = by_brain[brain]
        resolved = c.get("WON", 0) + c.get("LOST", 0)
        out[brain] = {"statuses": dict(c), "unique_fixtures": len(fixtures[brain]),
                      "resolved": resolved, "hit_rate": round(c.get("WON", 0) / resolved, 4) if resolved else None,
                      "brier_logloss": score_metrics(scores[brain])}
    return out


def unpack_zlib(blob):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(blob, 8 * 1024 * 1024 + 1)
    if not decoder.eof or len(raw) > 8 * 1024 * 1024 or decoder.unused_data:
        raise ValueError("INVALID_OR_OVERSIZE_ZLIB")
    return raw


def decode_decision(conn, row):
    payload = safe_json(row.get("payload_json"), {}) or {}
    if not isinstance(payload, dict) or payload.get("_je_payload_archive") != "zlib-v1":
        return payload, "RAW_JSON"
    if not table_exists(conn, "decision_payload_archive"):
        return None, "ARCHIVE_TABLE_MISSING"
    archive = conn.execute("SELECT codec,payload_zlib,sha256 FROM decision_payload_archive WHERE decision_id=?", (row["id"],)).fetchone()
    if not archive:
        return None, "ARCHIVE_ROW_MISSING"
    try:
        plain = unpack_zlib(archive["payload_zlib"])
        digest = hashlib.sha256(plain).hexdigest()
        if digest != archive["sha256"] or digest != payload.get("sha256"):
            return None, "ARCHIVE_HASH_MISMATCH"
        return json.loads(plain.decode("utf-8")), "ZLIB_SHA256_OK"
    except Exception as exc:
        return None, "ARCHIVE_DECODE_" + type(exc).__name__


def inspect_database(db_path: Path, release, *, research_dir=None, fixture_id=None, scope=None):
    result = {"path_name": db_path.name, "exists": db_path.is_file(), "tables": {}, "integrity": "NOT_RUN",
              "sizes": {}, "metrics": {}, "errors": []}
    if not db_path.is_file():
        result["errors"].append("DATABASE_NOT_FOUND")
        return result, {}
    result["sizes"]["database_bytes"] = db_path.stat().st_size
    for suffix in ("-wal", "-shm"):
        side = Path(str(db_path) + suffix)
        try:
            result["sizes"][suffix[1:] + "_bytes"] = side.stat().st_size
        except FileNotFoundError:
            result["sizes"][suffix[1:] + "_bytes"] = 0
    evidence = {}
    cut_stack = ExitStack()
    try:
        cut = private_report_copy(db_path) if scope else sqlite_cut(db_path)
        conn, result["snapshot"] = cut_stack.enter_context(cut)
    except (sqlite3.Error, OSError) as exc:
        cut_stack.close()
        result["errors"].append("DATABASE_OPEN_" + type(exc).__name__ + ":" + str(exc)[:160])
        return result, evidence
    try:
        result["integrity"] = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
        table_names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        result["tables"] = {name: table_count(conn, name) for name in table_names}
        try:
            result["sizes"]["page_count"] = int(conn.execute("PRAGMA page_count").fetchone()[0])
            result["sizes"]["page_size"] = int(conn.execute("PRAGMA page_size").fetchone()[0])
            result["sizes"]["freelist_pages"] = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        except sqlite3.Error:
            pass
        try:
            result["sizes"]["largest_tables"] = [{"name": r[0], "bytes": int(r[1])} for r in conn.execute(
                "SELECT name,SUM(pgsize) FROM dbstat GROUP BY name ORDER BY SUM(pgsize) DESC LIMIT 15")]
        except sqlite3.Error:
            result["sizes"]["largest_tables"] = []
        if table_exists(conn, "decision"):
            cols = table_columns(conn, "decision")
            result["metrics"]["decision_rows"] = table_count(conn, "decision")
            if "fixture_id" in cols:
                row = conn.execute("SELECT COUNT(DISTINCT fixture_id),AVG(n),MAX(n) FROM (SELECT fixture_id,COUNT(*) n FROM decision GROUP BY fixture_id)").fetchone()
                result["metrics"]["decision_unique_fixtures"] = int(row[0] or 0)
                result["metrics"]["decision_avg_per_fixture"] = round(float(row[1] or 0), 2)
                result["metrics"]["decision_max_per_fixture"] = int(row[2] or 0)
            if table_exists(conn, "decision_payload_archive"):
                row = conn.execute("SELECT COUNT(*),COALESCE(SUM(raw_bytes),0),COALESCE(SUM(compressed_bytes),0) FROM decision_payload_archive").fetchone()
                result["metrics"]["decision_archive"] = {"rows": int(row[0]), "raw_bytes": int(row[1]),
                    "compressed_bytes": int(row[2]), "saved_bytes": int(row[1] - row[2])}
        if table_exists(conn, "fixture"):
            result["metrics"]["fixture_rows"] = table_count(conn, "fixture")
            active, tiers, reasons = 0, Counter(), Counter()
            for row in conn.execute("SELECT id,raw_json,updated_at FROM fixture"):
                f = safe_json(row["raw_json"], {}) or {}
                status = ((f.get("fixture") or {}).get("status") or {}).get("short")
                if status in ("1H", "2H", "HT", "LIVE", "ET", "BT", "P"):
                    active += 1
                cc = f.get("_next_competition") or {}
                tiers[str(cc.get("tier") or cc.get("status") or "UNCLASSIFIED")] += 1
                reasons[str(cc.get("reason") or "NO_REASON")] += 1
            result["metrics"]["fixtures_marked_live_now"] = active
            result["metrics"]["persisted_competition_labels"] = dict(tiers)
            result["metrics"]["persisted_competition_reasons"] = dict(reasons)
        legacy = []
        if table_exists(conn, "candidate_result"):
            legacy = rows_to_dicts(conn, "SELECT * FROM candidate_result ORDER BY id")
            result["metrics"]["legacy_candidate_results"] = summarize_candidate_result(legacy)
            evidence["candidate_results.jsonl"] = legacy
        ledger = rows_to_dicts(conn, "SELECT * FROM decision_event_v3 ORDER BY id") if "decision_event_v3" in table_names else []
        cohorts, summary, selected = group_contracts(ledger, release, summarize_events)
        if scope:
            in_period = [r for r in ledger if scope.includes_time(r.get("entry_at")) and
                         (scope.fixture_id is None or r["fixture_id"] == scope.fixture_id)]
            cohorts, summary, selected = group_contracts(in_period, release, summarize_events)
        else:
            in_period = ledger
        result["metrics"]["cohorts"] = cohorts
        result["metrics"]["decision_events_v3"] = summary
        result["metrics"]["settlement_reproduction"] = dict(Counter(reproduced_result(row) for row in selected))
        pending = pending_queue(conn, selected)
        evidence["pending_current_queue.jsonl"] = pending.pop("records")
        result["metrics"]["pending_current_queue"] = pending
        if scope is None or (scope.period == "all" and scope.fixture_id is None):
            result["metrics"]["chronological_validation"] = chronological_audit(conn, release)
        evidence["decision_events_v3.jsonl"] = in_period
        if table_exists(conn, "event_log"):
            top = rows_to_dicts(conn, "SELECT code,COUNT(*) AS n FROM event_log GROUP BY code ORDER BY n DESC LIMIT 100")
            result["metrics"]["event_log_rows"] = table_count(conn, "event_log")
            result["metrics"]["event_codes"] = {x["code"] or "NULL": x["n"] for x in top}
            event_rows = rows_to_dicts(conn, "SELECT * FROM event_log ORDER BY id DESC LIMIT 2500")
            evidence["event_log.jsonl"] = event_rows
            filter_summaries = []
            analysis_locations = Counter()
            analysis_types = Counter()
            analysis_samples = []
            for event in event_rows:
                info = safe_json(event.get("info_json"), {}) or {}
                code = event.get("code")
                if code == "COMPETITION_FILTER_SUMMARY":
                    filter_summaries.append({"at": event.get("created_at"), "fixture_id": event.get("fixture_id"), "summary": info})
                if code == "FIXTURE_ANALYSIS_FAILED":
                    analysis_types[str(info.get("type") or "UNKNOWN")] += 1
                    location = ":".join(str(info.get(k) or "?") for k in ("file", "function", "line"))
                    analysis_locations[location] += 1
                    analysis_samples.append({"at": event.get("created_at"), "fixture_id": event.get("fixture_id"), "info": info})
            result["metrics"]["competition_filter_summary"] = filter_summaries[:30]
            result["metrics"]["analysis_failures"] = {"sampled": len(analysis_samples),
                "by_type": dict(analysis_types), "by_location": dict(analysis_locations.most_common(50)),
                "samples": analysis_samples[:100],
                "note": "Solo incluye eventos conservados en los ultimos 2500 event_log leidos."}
        if table_exists(conn, "next2_scan_trace"):
            traces = rows_to_dicts(conn, "SELECT * FROM next2_scan_trace ORDER BY id DESC LIMIT 200")
            expanded, summaries = [], []
            for tr in traces:
                summary = safe_json(tr.get("summary_json"), {}) or {}
                summaries.append(summary)
                try:
                    detail = json.loads(unpack_zlib(tr.get("compressed_rows") or b"").decode("utf-8"))
                except Exception as exc:
                    detail = [{"decode_error": type(exc).__name__}]
                expanded.append({"id": tr.get("id"), "created_at": tr.get("created_at"), "summary": summary, "rows": detail})
            result["metrics"]["scan_trace_rows"] = table_count(conn, "next2_scan_trace")
            result["metrics"]["recent_scan_trace"] = summarize_scan_traces(summaries, expanded)
            evidence["scan_traces_expanded.jsonl"] = expanded
        if table_exists(conn, "call_log"):
            rows = rows_to_dicts(conn, "SELECT * FROM call_log ORDER BY id DESC LIMIT 5000")
            provider = Counter(); endpoint = Counter(); status = Counter()
            for row in rows:
                provider[row.get("provider") or "UNKNOWN"] += 1
                endpoint[(row.get("provider") or "UNKNOWN") + ":" + (row.get("endpoint") or "UNKNOWN")] += 1
                status[(row.get("provider") or "UNKNOWN") + ":" + (row.get("status") or "UNKNOWN")] += 1
            result["metrics"]["provider_calls_recent_5000"] = {"by_provider": dict(provider),
                "by_provider_status": dict(status), "top_endpoints": dict(endpoint.most_common(40)),
                "sampled_rows": len(rows), "table_total": table_count(conn, "call_log")}
            evidence["provider_calls_recent.jsonl"] = rows
        if table_exists(conn, "ai_attempt"):
            rows = rows_to_dicts(conn, "SELECT * FROM ai_attempt ORDER BY call_id")
            outcomes = Counter(); models = Counter(); tokens_in = tokens_out = 0; usd = 0.0
            for row in rows:
                outcomes[row.get("outcome") or "UNKNOWN"] += 1
                models[row.get("model") or "UNKNOWN"] += 1
                tokens_in += int(row.get("input_tokens") or 0); tokens_out += int(row.get("output_tokens") or 0)
                usd += float(row.get("spent_estimated_usd") or 0)
            result["metrics"]["openai_attempts"] = {"total": len(rows), "outcomes": dict(outcomes),
                "models": dict(models), "input_tokens": tokens_in, "output_tokens": tokens_out,
                "estimated_cost_usd": round(usd, 6)}
            evidence["openai_attempts.jsonl"] = rows
        if table_exists(conn, "ai_review"):
            history="ai_review_history_v34" if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='ai_review_history_v34'").fetchone() else "ai_review"
            rows = rows_to_dicts(conn, f"SELECT * FROM {history} ORDER BY created_at,id")
            result["metrics"]["openai_reviews"] = {"total": len(rows), "statuses": dict(Counter(r.get("status") or "UNKNOWN" for r in rows)),
                "models": dict(Counter(r.get("model") or "UNKNOWN" for r in rows))}
            safe_rows = []
            for row in rows:
                payload = safe_json(row.get("payload_json"), {}) or {}
                answer = payload.get("answer") if isinstance(payload, dict) else None
                safe_rows.append({k: row.get(k) for k in ("id", "fixture_id", "dossier_hash", "created_at", "model", "status")} |
                                 {"answer": answer,"call_id":payload.get("dossier_call_id"),
                                  "dossier_content_hash":payload.get("dossier_content_hash")})
            evidence["openai_reviews_sanitized.jsonl"] = safe_rows
        if table_exists(conn, "ai_collaboration"):
            rows = rows_to_dicts(conn, "SELECT * FROM ai_collaboration ORDER BY id")
            phases = Counter(); changed = 0; stale = 0; stages = 0
            for row in rows:
                phases[row.get("phase") or "UNKNOWN"] += 1
                detail = safe_json(row.get("details_json"), {}) or {}
                if detail.get("changed_decision") is True or (row.get("master_before") is not None and row.get("master_after") is not None and row.get("master_before") != row.get("master_after")):
                    changed += 1
                if row.get("phase") == "STALE_REVIEW": stale += 1
                if row.get("phase") == "REVIEW_CONSIDERED_BY_MASTER" and detail.get("changed_candidate_stage") is True:
                    stages += 1
            result["metrics"]["openai_master_collaboration"] = {"total": len(rows), "phases": dict(phases),
                "master_decision_changed_records": changed, "candidate_stage_changed_records": stages,
                "stale_review_records": stale}
            evidence["openai_master_collaboration.jsonl"] = rows
        if table_exists(conn, "next22_ai_dispatch"):
            rows = rows_to_dicts(conn, "SELECT * FROM next22_ai_dispatch ORDER BY id DESC LIMIT 3000")
            result["metrics"]["openai_dispatch"] = {"total": table_count(conn, "next22_ai_dispatch"),
                "sampled": len(rows), "reasons": dict(Counter(r.get("reason") or "UNKNOWN" for r in rows)),
                "scopes": dict(Counter(r.get("scope") or "UNKNOWN" for r in rows))}
            evidence["openai_dispatch.jsonl"] = rows
        if table_exists(conn, "market_observation"):
            rows = rows_to_dicts(conn, "SELECT * FROM market_observation ORDER BY observed_at DESC LIMIT 3000")
            result["metrics"]["market_observations"] = {"total": table_count(conn, "market_observation"),
                "timestamp_verified": sum(1 for r in rows if r.get("timestamp_verified")),
                "sampled": len(rows), "by_desk": dict(Counter(r.get("desk") or "UNKNOWN" for r in rows))}
            evidence["market_observations.jsonl"] = rows
        if table_exists(conn, "observation_v3"):
            rows = rows_to_dicts(conn, "SELECT id,fixture_id,endpoint,received_at,content_hash,provenance_json,LENGTH(CAST(payload_json AS BLOB)) AS payload_bytes FROM observation_v3 ORDER BY id DESC LIMIT 3000")
            result["metrics"]["provider_observations"] = {"total": table_count(conn, "observation_v3"), "sampled": len(rows),
                "by_endpoint": dict(Counter(r.get("endpoint") or "UNKNOWN" for r in rows))}
            evidence["provider_observation_metadata.jsonl"] = rows
            result["metrics"]["raw_observation_sizes"] = {
                row[0]: {"rows": row[1], "bytes": row[2]}
                for row in conn.execute("SELECT endpoint,COUNT(*),SUM(LENGTH(CAST(payload_json AS BLOB))) FROM observation_v3 GROUP BY endpoint")
            }
            if table_exists(conn,"observation_payload_archive_v34"):
                stats=conn.execute("SELECT COUNT(*),COALESCE(SUM(raw_bytes),0),COALESCE(SUM(compressed_bytes),0) "
                                   "FROM observation_payload_archive_v34").fetchone()
                logical=conn.execute("SELECT COALESCE(SUM(p.raw_bytes),0) FROM observation_v3 o "
                                     "JOIN observation_payload_archive_v34 p ON p.sha256=o.content_hash "
                                     "WHERE o.endpoint='odds/live' AND INSTR(o.payload_json,'_je_observation_archive')=3").fetchone()[0]
                result["metrics"]["odds_lossless_archive"]={"unique_frames":stats[0],"unique_raw_bytes":stats[1],
                    "compressed_blobs_bytes":stats[2],"logical_archived_bytes":logical,
                    "scope":"Frames comprimidos. El tamaño de SQLite incluye metadatos, índices y páginas."}
        if table_exists(conn, "snapshot"):
            fixture_ids = set()
            for table in ("decision_event_v3", "candidate_result"):
                if table_exists(conn, table):
                    for r in conn.execute(f'SELECT DISTINCT fixture_id FROM "{table}" ORDER BY fixture_id DESC LIMIT 120'):
                        fixture_ids.add(int(r[0]))
            snap_rows = []
            if fixture_ids:
                ids = sorted(fixture_ids)
                placeholders = ",".join("?" for _ in ids)
                snap_rows = rows_to_dicts(conn, f"SELECT * FROM snapshot WHERE fixture_id IN ({placeholders}) ORDER BY id DESC", ids)
                # Bound evidence size: keep the newest 20 snapshots per fixture.
                kept, per_fixture = [], Counter()
                for row in snap_rows:
                    fid = row.get("fixture_id")
                    if per_fixture[fid] < 20:
                        kept.append(row); per_fixture[fid] += 1
                snap_rows = kept
            result["metrics"]["snapshots"] = {"total": table_count(conn, "snapshot"),
                "fixtures_with_sampled_snapshots": len(set(r.get("fixture_id") for r in snap_rows)),
                "sampled": len(snap_rows)}
            evidence["temporal_snapshots_sample.jsonl"] = snap_rows
        if table_exists(conn, "decision"):
            rows = rows_to_dicts(conn, "SELECT id,fixture_id,analysis_hash,decided_at,payload_json FROM decision ORDER BY id DESC LIMIT 300")
            decoded = []
            decode_status = Counter()
            for row in rows:
                payload, state = decode_decision(conn, row)
                decode_status[state] += 1
                decoded.append({"id": row["id"], "fixture_id": row["fixture_id"], "analysis_hash": row["analysis_hash"],
                                "decided_at": row["decided_at"], "decode_status": state, "payload": payload})
            result["metrics"]["decision_samples"] = {"sampled": len(rows), "decode_status": dict(decode_status),
                "table_total": table_count(conn, "decision")}
            evidence["decision_samples_decoded.jsonl"] = decoded
            result["metrics"]["analytical_evidence"] = analytical_summary(decoded, release)
        if table_exists(conn, "evaluation_cohort_v32"):
            rows = rows_to_dicts(conn, "SELECT * FROM evaluation_cohort_v32")
            result["metrics"]["evaluation_cohort"] = rows
        if table_exists(conn, "final_verification"):
            rows = rows_to_dicts(conn, "SELECT * FROM final_verification ORDER BY updated_at DESC LIMIT 1000")
            result["metrics"]["final_verification"] = {"total": table_count(conn, "final_verification"),
                "last_reasons": dict(Counter(r.get("last_reason") or "NONE" for r in rows)),
                "last_errors": dict(Counter(r.get("last_error") or "NONE" for r in rows))}
            evidence["final_verification.jsonl"] = rows
        if table_exists(conn, "competition_verification_v3"):
            rows = rows_to_dicts(conn, "SELECT * FROM competition_verification_v3 ORDER BY updated_at DESC")
            evidence["competition_verification.jsonl"] = rows
            result["metrics"]["competition_verification"] = {"total": len(rows),
                "states": dict(Counter((safe_json(r.get("state_json"), {}) or {}).get("state", "UNKNOWN") for r in rows))}
        # Schema evidence is compact and contains no row payloads.
        schema = []
        for table in table_names:
            cols = rows_to_dicts(conn, 'PRAGMA table_info("' + table.replace('"', '""') + '")')
            quoted = '"' + table.replace('"', '""') + '"'
            schema.append({"table": table,
                "columns": [{k: c.get(k) for k in ("name", "type", "notnull", "pk")} for c in cols],
                "foreign_keys": rows_to_dicts(conn, "PRAGMA foreign_key_list(" + quoted + ")"),
                "indexes": rows_to_dicts(conn, "PRAGMA index_list(" + quoted + ")")})
        evidence["sqlite_schema.json"] = schema
        evidence["sqlite_views_and_triggers.jsonl"] = rows_to_dicts(conn, "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE type IN ('view','trigger') ORDER BY name")
        result["sidecars"], research_evidence = inspect_labs(conn, db_path, release, ledger, research_dir)
        evidence.update(research_evidence)
        result["fixture_trace"], case = trace_fixture(conn, in_period, selected, fixture_id, decode_decision)
        if case:
            result["case_evidence"] = case
        trace_index=[]
        for event in selected:
            entry,_=parse_event_entry(event)
            trace=entry.get("decision_trace") or {}
            trace_index.append({"event_id":event["id"],"fixture_id":event["fixture_id"],
                "brain":event["brain"],"entry_at":event["entry_at"],"engine_version":event["engine_version"],
                "status":event["status"],"settled_at":event.get("settled_at"),
                "analysis_id":trace.get("analysis_id"),"observation_id":trace.get("observation_id"),
                "snapshot_id":trace.get("snapshot_id") or (entry.get("provenance") or {}).get("snapshot_id"),
                "dossier_call_id":trace.get("review_dossier_call_id"),"master":trace.get("master_admission"),
                "review_state":entry.get("openai_review_state_at_freeze"),"tracking":event.get("tracking_state")})
        evidence["indice_trazabilidad_contratos.jsonl"]=trace_index
        if fixture_id is None:
            examples={}
            for event in reversed(selected):
                if event["status"] in {"WON","LOST"}:
                    examples.setdefault((event["brain"],event["status"]),event["fixture_id"])
            records=[]
            for ident in sorted(set(examples.values())-{result["fixture_trace"]["fixture_id"]}):
                trace,materials=trace_fixture(conn,in_period,selected,ident,decode_decision)
                records.append({"reason":"CERTIFIED_CASE","trace":trace,"tables":materials})
            for cohort in ("sample_1b","policy_1c"):
                groups=research_evidence.get(cohort+"_groups.jsonl") or []
                group=next((r for r in reversed(groups) if r.get("included") and
                            type(r.get("fixture_id")) is int and type(r.get("decision_id")) is int),None)
                if group:
                    trace,materials=trace_fixture(conn,in_period,selected,group["fixture_id"],decode_decision,
                                                  extra_analysis_ids=(group["decision_id"],))
                    records.append({"reason":"RECOVERY_"+cohort,"group":group,"trace":trace,"tables":materials})
            if records:
                evidence["expedientes_referencia.jsonl"]=records
        result["metrics"]["versioned_activity"] = versioned_activity(evidence)
        if scope:
            result["total_intelligence_material"] = {
                "contracts":contract_bundle(conn,ledger,legacy,scope,decode_decision),
                "observed":retained_observations(conn,scope),
            }
    except Exception as exc:
        result["errors"].append("DATABASE_INSPECTION_" + type(exc).__name__ + ":" + str(exc)[:220])
    finally:
        cut_stack.close()
    return result, evidence


def summarize_scan_traces(summaries, expanded):
    totals = Counter(); reasons = Counter(); tiers = Counter(); selected = 0; rows_seen = 0
    for s in summaries:
        for k, v in (s.get("status_counts") or {}).items():
            totals[k] += int(v or 0)
    for trace in expanded:
        for row in trace.get("rows") or []:
            rows_seen += 1
            if row.get("selected"):
                selected += 1
            for reason in row.get("reasons") or []:
                reasons[str(reason)] += 1
            tiers[str(row.get("tier") or row.get("coverage") or "UNKNOWN")] += 1
    return {"recent_traces": len(summaries), "aggregated_status_counts": dict(totals),
            "expanded_rows_sampled": rows_seen, "selected_rows_in_sample": selected,
            "tiers_in_sample": dict(tiers), "reasons_in_sample": dict(reasons.most_common(40)),
            "note": "Muestra de trazas retenidas; no equivale al universo total del proveedor."}


def runtime_summary(runtime):
    endpoints = runtime.get("endpoints") or {}
    out = {"connected": runtime.get("connected"), "base_url": runtime.get("base_url"), "endpoint_status": {}}
    for name, item in endpoints.items():
        out["endpoint_status"][name] = {k: item.get(k) for k in ("status", "http_status", "error_type", "detail", "observed_at") if k in item}
    for name in ("status", "health", "scanner", "next21_diagnostics", "next22_calibration", "next22_ai_dispatch", "next32_overview", "readiness"):
        item = endpoints.get(name) or {}
        if item.get("status") == "OK":
            out[name] = item.get("data")
    return out


def build_recommendations(db, runtime, code, manifest):
    recs = []
    metrics = db.get("metrics") or {}
    if db.get("integrity") not in ("ok", "NOT_RUN"):
        recs.append({"priority": "CRITICA", "area": "SQLite", "diagnosis": "La comprobacion rapida de integridad no devolvio OK.",
            "evidence": db.get("integrity"), "confidence": "ALTA", "risk": "Riesgo de lectura o consistencia de datos.",
            "recommended_test": "Detener escrituras, hacer una copia consistente y ejecutar una verificacion offline sobre la copia.", "change_authorized": False})
    if manifest.get("state") != "OK":
        recs.append({"priority": "CRITICA", "area": "Integridad del codigo", "diagnosis": "El manifiesto no coincide completamente con los archivos del programa.",
            "evidence": manifest.get("failures", [])[:20], "confidence": "ALTA", "risk": "Una modificacion no controlada puede alterar el comportamiento.",
            "recommended_test": "Revisar cada diferencia y regenerar el manifiesto solo despues de aprobar el cambio.", "change_authorized": False})
    if code.get("syntax_errors"):
        recs.append({"priority": "CRITICA", "area": "Codigo", "diagnosis": "Hay archivos Python que no se pueden analizar sintacticamente.",
            "evidence": code["syntax_errors"][:20], "confidence": "ALTA", "risk": "El modulo afectado podria no cargarse.",
            "recommended_test": "Corregir y ejecutar pruebas unitarias e integracion del modulo.", "change_authorized": False})
    if not runtime.get("connected") and not runtime.get("disabled"):
        recs.append({"priority": "ALTA", "area": "Runtime LIVE", "diagnosis": "No se pudo consultar el servidor local durante el informe.",
            "evidence": "No hay respuesta en los endpoints localhost configurados.", "confidence": "ALTA", "risk": "El informe solo puede evaluar codigo y base de datos; no confirma el estado del worker en vivo.",
            "recommended_test": "Mantener el servidor abierto y volver a ejecutar el diagnostico.", "change_authorized": False})
    events = metrics.get("decision_events_v3") or {}
    totals = events.get("totals") or {}
    if totals.get("resolved", 0) < 30:
        recs.append({"priority": "ALTA", "area": "Calibracion", "diagnosis": "La muestra de contratos resueltos aun es pequena para aprobar una recalibracion.",
            "evidence": {"resolved_contracts": totals.get("resolved", 0), "unique_fixture_brain_pairs": totals.get("unique_fixture_brain_pairs", 0)},
            "confidence": "ALTA", "risk": "Ajustar con pocos casos puede sobreajustar el modelo.",
            "recommended_test": "Seguir registrando prospectivamente; comparar por cerebro, mercado, minuto y liga sin mezclar reentradas.", "change_authorized": False})
    model_status = events.get("model_status") or {}
    unvalidated = sum(v for k, v in model_status.items() if "UNVALIDATED" in k or "UNCALIBRATED" in k or "NOT_CALIBRATED" in k)
    if unvalidated:
        recs.append({"priority": "ALTA", "area": "Modelos", "diagnosis": "Hay contratos congelados con estado de modelo no validado o no calibrado.",
            "evidence": {"unvalidated_status_count": unvalidated, "model_status": model_status}, "confidence": "ALTA",
            "risk": "Una probabilidad no calibrada puede dar una falsa sensacion de precision.",
            "recommended_test": "Calcular Brier y Log Loss por modelo y horizonte en datos posteriores al entrenamiento; no promover por hit-rate aislado.", "change_authorized": False})
    ai = metrics.get("openai_master_collaboration") or {}
    phases = ai.get("phases") or {}
    if phases.get("STALE_REVIEW", 0):
        recs.append({"priority": "ALTA", "area": "OpenAI-Master", "diagnosis": "Existen revisiones que llegaron con un expediente ya desactualizado.",
            "evidence": {"stale_reviews": phases.get("STALE_REVIEW"), "phases": phases}, "confidence": "ALTA",
            "risk": "Una respuesta sobre un estado anterior no debe influir en la decision actual.",
            "recommended_test": "Auditar hash del expediente, edad de respuesta y reconciliacion antes de Master.", "change_authorized": False})
    first_vs_reentry = events.get("first_vs_reentry") or {}
    for brain, groups in first_vs_reentry.items():
        first = groups.get("first") or {}; reentry = groups.get("reentry") or {}
        first_resolved = first.get("WON", 0) + first.get("LOST", 0)
        reentry_resolved = reentry.get("WON", 0) + reentry.get("LOST", 0)
        if first_resolved >= 8 and reentry_resolved >= 5:
            first_rate = first.get("WON", 0) / first_resolved
            reentry_rate = reentry.get("WON", 0) / reentry_resolved
            if first_rate - reentry_rate >= 0.15:
                recs.append({"priority": "ALTA", "area": "Reentradas " + brain,
                    "diagnosis": "Las reentradas muestran una tasa de acierto al menos 15 puntos inferior a la primera entrada en la muestra disponible.",
                    "evidence": {"first": dict(first), "reentry": dict(reentry),
                                 "first_hit_rate": round(first_rate, 4), "reentry_hit_rate": round(reentry_rate, 4)},
                    "confidence": "MEDIA", "risk": "La muestra puede ser pequena y los episodios no son independientes.",
                    "recommended_test": "Auditar new_context, new_edge, cooldown, cambio de linea y evidencia posterior al primer contrato; reproducir los casos fallidos.",
                    "change_authorized": False})
    evidence_flags = events.get("evidence_flags") or {}
    temporal_not_verified = evidence_flags.get("NOT_VERIFIED", 0) + evidence_flags.get("NOT_RECORDED", 0)
    temporal_total = sum(evidence_flags.values())
    if temporal_total >= 20 and temporal_not_verified / max(1, temporal_total) > 0.20:
        recs.append({"priority": "ALTA", "area": "Memoria temporal",
            "diagnosis": "Una parte material de los contratos no acredita ventanas temporales verificadas en el expediente congelado.",
            "evidence": {"temporal_flags": evidence_flags, "not_verified_ratio": round(temporal_not_verified / temporal_total, 4)},
            "confidence": "MEDIA", "risk": "Puede confundir una fotografia acumulada con aceleracion o desaceleracion real.",
            "recommended_test": "Verificar timestamps de snapshots, ventanas 5/10/15 y cobertura por estadistica antes de permitir que el tiempo cambie la decision.",
            "change_authorized": False})
    if code.get("exception_observability", {}).get("critical_handlers_without_traceback") and metrics.get("event_log_rows", 0):
        recs.append({"priority": "ALTA", "area": "Trazabilidad de errores",
            "diagnosis": "Varios manejadores de excepcion no conservan traceback; los registros pueden indicar el tipo de error, pero no el archivo y la linea exactos.",
            "evidence": {"handlers_total": code.get("exception_observability", {}).get("handlers_total"),
                         "critical_handlers_without_traceback": code.get("exception_observability", {}).get("critical_handlers_without_traceback", [])[:30]},
            "confidence": "ALTA", "risk": "La causa raiz de errores LIVE puede quedar ambigua y ser mas lenta de reproducir.",
            "recommended_test": "Agregar logging estructurado y traceback sanitizado en un cambio separado; nunca registrar claves, prompts privados ni cabeceras.",
            "change_authorized": False})
    if ai.get("total", 0) and ai.get("master_decision_changed_records", 0) == 0:
        recs.append({"priority": "MEDIA", "area": "OpenAI-Master", "diagnosis": "En la muestra registrada no se observa un cambio de estado Master atribuido a la colaboracion.",
            "evidence": {"collaboration_records": ai.get("total"), "master_changed": 0, "phases": phases}, "confidence": "MEDIA",
            "risk": "No significa que OpenAI no aporte; puede recomendar verificaciones sin cambiar el estado. No se puede atribuir mejora de aciertos.",
            "recommended_test": "Comparacion pareada: mismo expediente, antes/despues de revision, y resultado posterior; incluir aceptaciones, rechazos y respuestas obsoletas.", "change_authorized": False})
    temporal_sidecar = ((db.get("sidecars") or {}).get("databases") or {}).get("temporal_v32.sqlite") or {}
    temporal_metrics = temporal_sidecar.get("metrics") or {}
    if temporal_sidecar.get("exists"):
        horizons = temporal_metrics.get("horizons") or {}
        for h, values in horizons.items():
            n = values.get("paired_n", 0)
            if n >= 20 and values.get("reference_brier") is not None and values.get("challenger_brier") is not None and values["challenger_brier"] > values["reference_brier"]:
                recs.append({"priority": "ALTA", "area": "Horizonte temporal " + str(h) + " minutos",
                    "diagnosis": "El modelo temporal challenger tiene un Brier peor que la referencia en la muestra comun disponible.",
                    "evidence": {"horizon": h, **values},
                    "confidence": "MEDIA", "risk": "Promover el challenger podria empeorar la calibracion temporal.",
                    "recommended_test": "Mantener SHADOW, revisar etiquetas y segmentos; no sustituir la referencia hasta una mejora fuera de muestra.",
                    "change_authorized": False})
            elif n < 20:
                recs.append({"priority": "MEDIA", "area": "Horizonte temporal " + str(h) + " minutos",
                    "diagnosis": "La cohorte temporal aun no tiene suficientes etiquetas comunes para decidir si el challenger mejora.",
                    "evidence": {"horizon": h, **values},
                    "confidence": "ALTA", "risk": "Una muestra pequena puede dar una mejora aparente por azar.",
                    "recommended_test": "Continuar capturas prospectivas y comparar los mismos fixtures etiquetados.",
                    "change_authorized": False})
    calls = metrics.get("provider_calls_recent_5000") or {}
    statuses = calls.get("by_provider_status") or {}
    api_total = sum(v for k, v in statuses.items() if k.startswith("api-football:"))
    api_bad = sum(v for k, v in statuses.items() if k.startswith("api-football:") and not k.endswith(":SUCCESS"))
    if api_total >= 20 and api_bad / max(1, api_total) > 0.05:
        recs.append({"priority": "ALTA", "area": "Proveedor API", "diagnosis": "La proporcion de solicitudes API no exitosas supera el 5 por ciento en la muestra reciente.",
            "evidence": {"sampled_api_calls": api_total, "non_success": api_bad, "statuses": statuses}, "confidence": "MEDIA",
            "risk": "Datos ausentes o retrasados pueden debilitar la memoria temporal y la decision.",
            "recommended_test": "Separar rate limit, timeout, respuesta vacia, error de red y fallo de analisis por endpoint.", "change_authorized": False})
    error_codes = metrics.get("event_codes") or {}
    internal_errors = {k: v for k, v in error_codes.items() if any(x in k for x in ("FAILED", "ERROR", "EXCEPTION"))}
    if internal_errors:
        recs.append({"priority": "ALTA", "area": "Errores internos", "diagnosis": "El registro contiene eventos de error que requieren clasificacion por archivo, funcion y fixture.",
            "evidence": internal_errors, "confidence": "ALTA", "risk": "Pueden interrumpir analisis, enriquecimiento o liquidacion.",
            "recommended_test": "Cruzar cada evento con el expediente, el timestamp y la traza de ejecucion; reproducir primero en simulacion.", "change_authorized": False})
    filter_rows = metrics.get("competition_filter_summary") or []
    if filter_rows:
        latest_filter = filter_rows[0].get("summary") or {}
        if latest_filter.get("filtered_before_storage") is not True:
            recs.append({"priority": "CRITICA", "area": "Filtro de competiciones",
                "diagnosis": "El ultimo resumen registrado no confirma que los partidos excluidos se filtren antes de guardarse.",
                "evidence": latest_filter, "confidence": "ALTA", "risk": "Ligas no autorizadas podrian entrar en almacenamiento o analisis.",
                "recommended_test": "Reproducir un lote con primera, segunda, tercera, juvenil y competicion desconocida; verificar que solo las autorizadas se persistan.",
                "change_authorized": False})
    elif db.get("exists"):
        recs.append({"priority": "MEDIA", "area": "Filtro de competiciones",
            "diagnosis": "No hay un evento COMPETITION_FILTER_SUMMARY conservado para verificar desde SQLite el filtro previo al almacenamiento.",
            "evidence": "COMPETITION_FILTER_SUMMARY ausente en la muestra de event_log.", "confidence": "MEDIA",
            "risk": "No se puede probar con el historial si las ligas inferiores se descartaron antes de persistir.",
            "recommended_test": "Comprobar el endpoint scanner y registrar el resumen de admision en cada cambio de poblacion.",
            "change_authorized": False})
    analysis_failures = metrics.get("analysis_failures") or {}
    if analysis_failures.get("sampled", 0):
        recs.append({"priority": "ALTA", "area": "Analisis de partidos",
            "diagnosis": "Se registraron fallos de analisis de fixtures; el sistema ya guarda archivo, funcion y linea cuando el manejador principal captura la traza.",
            "evidence": {"by_type": analysis_failures.get("by_type"), "by_location": analysis_failures.get("by_location"),
                         "samples": analysis_failures.get("samples", [])[:10]},
            "confidence": "ALTA", "risk": "Un fixture puede quedar sin analisis aunque el escaner y la API sigan activos.",
            "recommended_test": "Reproducir cada ubicacion dominante con el mismo snapshot y corregir solo la causa confirmada.",
            "change_authorized": False})
    scans = metrics.get("recent_scan_trace") or {}
    if scans.get("reasons_in_sample", {}).get("UNVERIFIED_COMPETITION", 0):
        recs.append({"priority": "MEDIA", "area": "Cobertura", "diagnosis": "El escaner sigue encontrando competiciones cuya identidad no esta verificada; deben permanecer fuera del analisis profundo.",
            "evidence": scans.get("reasons_in_sample", {}).get("UNVERIFIED_COMPETITION"), "confidence": "ALTA",
            "risk": "Si se admiten por nombre sin ID/temporada, puede entrar una competicion no autorizada.",
            "recommended_test": "Revisar los IDs pendientes y el catalogo; no ampliar la lista automaticamente.", "change_authorized": False})
    if not recs:
        recs.append({"priority": "BAJA", "area": "Seguimiento", "diagnosis": "No surgieron alertas automaticas con los umbrales de este diagnostico.",
            "evidence": "Esto no demuestra que el sistema este libre de errores; revisar expedientes y cobertura.", "confidence": "BAJA",
            "risk": "Los problemas no instrumentados pueden no aparecer.",
            "recommended_test": "Mantener observacion y repetir el informe despues de acumular mas contratos resueltos.", "change_authorized": False})
    recs.sort(key=lambda x: {"CRITICA": 0, "ALTA": 1, "MEDIA": 2, "BAJA": 3}.get(x["priority"], 9))
    return recs


def write_jsonl(path: Path, rows, sanitize):
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows or []:
            f.write(json_line(sanitize(row)) + "\n")


def build_reports(root: Path, args, *, progress=lambda _step: None):
    secret_values = tuple(v for key in ("JE_API_FOOTBALL_KEY", "JE_OPENAI_KEY")
                          if (v := read_env_scalar(root, key)) and len(v) >= 8)
    def sanitize(value):
        return redact(value, secret_values)
    version = read_release_version(root)
    scope = Scope.build(getattr(args, "period", "all"), version, getattr(args, "analysis_version", None),
                        fixture_id=getattr(args,"fixture",None), source_label=getattr(args,"source_label",None))
    evaluated_release = version if scope.version == "todas" else scope.version
    progress("INVENTARIO")
    source_files = own_files(root)
    port = read_env_scalar(root, "JE_LOCAL_PORT", "8000")
    try: port = int(port)
    except (ValueError, TypeError): port = 8000
    base_url = args.base_url or "http://127.0.0.1:" + str(port)
    db_path = resolve_db(root, args)
    code = parse_code(root, source_files)
    reach = module_reachability(code)
    manifest = manifest_check(root)
    runtime_raw = {"connected": False, "base_url": base_url, "endpoints": {}, "disabled": args.no_runtime}
    if not args.no_runtime:
        runtime_raw = fetch_runtime(base_url)
    runtime_raw = sanitize(runtime_raw)
    runtime = runtime_summary(runtime_raw)
    identity = runtime.get("status")
    if not isinstance(identity, dict):
        identity = {}
    expected_mode = (read_env_scalar(root, "JE_MODE", "demo") or "demo").casefold()
    runtime["attribution"] = (
        "LECTURA LOCAL DESACTIVADA" if args.no_runtime else
        "MODE_VERSION_MATCH" if identity.get("version") == version
        and identity.get("mode") == expected_mode and db_path == resolve_db(root, argparse.Namespace(db=None)) else
        "RUNTIME SIN IDENTIDAD COMPATIBLE"
    )
    progress("CAPTURA_SQLITE")
    db, evidence = inspect_database(
        db_path, evaluated_release, research_dir=read_env_scalar(root, "JE_RESEARCH_DIR"),
        fixture_id=getattr(args, "fixture", None), scope=scope,
    )
    db["metrics"]["observer_comparison"] = observer_comparison(runtime, db.get("sidecars", {}))
    case_evidence = db.pop("case_evidence", {})
    material = db.pop("total_intelligence_material", {"contracts":[], "observed":{
        "events":[], "checks":[], "collaboration":[], "ai":[], "provider_counts":[],
        "scope":"SIN TABLAS OPERATIVAS VERIFICADAS","collaboration_counts":{}}})
    fixture_trace = db.pop("fixture_trace", {"status": "SIN CASO VERIFICABLE", "fixture_id": None, "timeline": []})
    recommendations = build_recommendations(db, runtime_raw, code, manifest)
    resources = resource_snapshot(root, db_path)
    available_ram = resources.get("ram_available_bytes")
    if isinstance(available_ram, int) and available_ram < 512 * 1024 * 1024:
        recommendations.append({"priority": "ALTA", "area": "Recursos del equipo",
            "diagnosis": "La memoria RAM disponible al generar el informe es inferior a 512 MiB.",
            "evidence": {"ram_available_bytes": available_ram, "ram_total_bytes": resources.get("ram_total_bytes")},
            "confidence": "ALTA", "risk": "Workers, SQLite y navegador pueden competir por memoria y provocar lentitud.",
            "recommended_test": "Medir el proceso del servidor durante LIVE y reducir tareas secundarias solo si la carga se reproduce.",
            "change_authorized": False})
    for disk_name, disk in (resources.get("disks") or {}).items():
        if isinstance(disk.get("used_percent"), (int, float)) and disk["used_percent"] >= 90:
            recommendations.append({"priority": "CRITICA", "area": "Almacenamiento",
                "diagnosis": "El disco que contiene el programa o la base tiene 10 por ciento o menos de espacio libre.",
                "evidence": {"disk": disk_name, **disk}, "confidence": "ALTA",
                "risk": "SQLite, logs y Windows pueden fallar al quedarse sin espacio.",
                "recommended_test": "Liberar espacio fuera de la carpeta data y realizar un backup antes de mantenimiento.",
                "change_authorized": False})
    recommendations.sort(key=lambda x: {"CRITICA": 0, "ALTA": 1, "MEDIA": 2, "BAJA": 3}.get(x["priority"], 9))
    pipeline = pipeline_map(code, root)
    config_presence = {"api_football_key_present": bool(read_env_scalar(root, "JE_API_FOOTBALL_KEY")),
        "openai_key_present": bool(read_env_scalar(root, "JE_OPENAI_KEY")),
        "openai_enabled_flag_present": bool(read_env_scalar(root, "JE_OPENAI_ENABLED")),
        "mode_live_flag_present": bool(read_env_scalar(root, "JE_MODE")),
        "secret_values_exported": False}
    report = {"tool_version": TOOL_VERSION, "generated_local": local_now(), "generated_utc": utc_now(),
        "system": {"version_file": "elite_next/version.py",
                   "release_version": version, "python": sys.version.split()[0],
                   "platform": platform.platform(), "root_folder_name": root.name,
                   "safe_operational_config": safe_operational_config(root),
                   "resources": resources,
                   "config_presence_only": config_presence},
        "runtime": runtime, "database": db, "fixture_trace": fixture_trace,
        "code": {"python_files": len(code["files"]), "syntax_errors": code["syntax_errors"],
                 "test_inventory": code["tests"], "manifest": manifest,
                 "static_import_reachability": reach, "pipeline_map": pipeline,
                 "routes": code["routes"], "todo_hits": code["todo_hits"][:250],
                 "duplicate_content_groups": code["duplicate_content_groups"],
                 "exception_observability": code["exception_observability"]},
        "self_diagnosis": {"method": "RULE_BASED_EVIDENCE_HEURISTICS_NOT_CONSCIOUSNESS", "recommendations": recommendations},
        "limitations": [
            "El diagnostico no llama a API-Football ni a OpenAI; solo consulta endpoints locales de lectura.",
            "El grafo de imports y llamadas es estatico; imports dinamicos pueden no aparecer.",
            "Los resultados resueltos describen contratos registrados; reentradas del mismo partido no son independientes.",
            "Las oportunidades rechazadas sin resultado final verificable no se clasifican como acierto o fallo.",
            "No se modifican modelos, umbrales, decisiones, base de datos ni archivos del motor.",
            "La presencia de un símbolo acredita código declarado. La actividad se apoya en trazas y runtime.",
            "SQLite principal, observadores y endpoints tienen momentos de lectura diferenciados. La copia no reconstruye datos ausentes.",
            "Las observaciones, revisiones y expedientes exportados se acotan y sanean; se indica el alcance en la guía.",
            "Las tablas de gasto y errores sin versionado explícito se conservan como hechos del corte y, cuando es posible, como atribución inferida por arranque."]}

    report["findings"] = findings(report, root)
    maps = build_maps(root, source_files, code, report, sha256_file)
    progress("TRAZABILIDAD_Y_CALIBRACION")
    contracts, observed = material["contracts"], material["observed"]
    total, recovered, timing = total_audit(contracts,evidence,observed,scope,report)
    report["total_intelligence"] = total
    evidence.update({
        "expedientes_contratos.jsonl":contracts,
        "indice_expedientes.jsonl":[{"id":c["id"],"fixture_id":c["partido_id"],"brain":c["cerebro"],
            "version":c["version"],"mode":c["modo"],"at":c["entrada_utc"],"status":c["resultado"]["estado"],
            "analysis_id":c["analisis"]["id"],"snapshot_id":c["captura"]["id"],
            "observation_id":(c["observacion"] or {}).get("id"),"openai_call_id":c["openai"]["llamada_id"],
            "grade":c["analisis"]["estado"],"missing":c["faltantes"]} for c in contracts],
        "openai_intentos_del_periodo.jsonl":observed["ai"],
        "master_colaboracion_del_periodo.jsonl":observed["collaboration"],
        "comprobaciones_master.jsonl":observed["checks"],
        "eventos_del_periodo.jsonl":observed["events"],
        "horizontes_etiquetados.jsonl":timing,
        "recovery_oportunidades.jsonl":recovered,
        "calibracion_y_comparaciones.json":{"calibracion":total["calibracion"],"comparacion_ia":total["openai"]["comparacion"]},
    })
    out_root = root / "reports"
    progress("EMPAQUETADO")
    result = publish_report(out_root, report, maps, evidence, case_evidence, code, runtime_raw, sanitize,
                            tid_material=material)
    return {**result, "report": sanitize(report)}


def publish_report(out_root, report, maps, evidence, case_evidence, code, runtime, sanitize, *, tid_material=None):
    from tools.local_runtime import instance_lock

    if out_root.is_symlink() or out_root.resolve().parent != out_root.parent.resolve():
        raise ValueError("Ruta de informes no controlada por la instalación")
    out_root.mkdir(exist_ok=True)
    final_dir = out_root / "DIAGNOSTICO"
    final_zip = out_root / "DIAGNOSTICO_CORE_R5_ACTUAL.zip"
    if final_dir.is_symlink() or final_zip.is_symlink() or (final_dir.exists() and not final_dir.is_dir()):
        raise ValueError("Destino de diagnóstico no válido")
    sanitized_report = sanitize(report)
    with instance_lock(out_root), TemporaryDirectory(prefix=".diag-", dir=out_root) as tmp:
        work = Path(tmp)
        stage = work / "DIAGNOSTICO"
        data = stage / "EVIDENCIA"
        data.mkdir(parents=True)
        export_maps(stage / "MAPAS", maps, sanitize)
        for name, records in evidence.items():
            if name.endswith(".json"):
                (data / name).write_text(json.dumps(sanitize(records), ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                write_jsonl(data / name, records, sanitize)
        def write_json(path, body):
            (stage / path).write_text(json.dumps(sanitize(body), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        write_json("EVIDENCIA/runtime_endpoints.json", runtime)
        if case_evidence:
            write_json("EVIDENCIA/partido_trazado.json", {"trace": report["fixture_trace"], "tables": case_evidence})
        write_json("EVIDENCIA/codigo_inventario.json",
                   {"files": code["files"], "reachability": report["code"]["static_import_reachability"],
                    "pipeline": report["code"]["pipeline_map"], "routes": code["routes"], "syntax_errors": code["syntax_errors"]})
        write_json("DIAGNOSTICO_COMPLETO.json", sanitized_report)
        (stage / "INFORME.html").write_text(overview_html(sanitized_report), encoding="utf-8")
        write_diagrams(stage)
        for name, text in (
            ("INFORME_EJECUTIVO.md", make_executive(sanitized_report)),
            ("INFORME_TECNICO.md", make_technical(sanitized_report)),
            ("GUIA_EVIDENCIA_FORENSE.md", make_forensic_guide(sanitized_report, evidence)),
        ):
            (stage / name).write_text(text, encoding="utf-8")
        if tid_material is not None:
            publish_total(stage, sanitized_report["total_intelligence"], tid_material["contracts"],
                          tid_material["observed"], maps, sanitized_report, sanitize=sanitize)
        files = [{"file": p.relative_to(stage).as_posix(), "bytes": p.stat().st_size, "sha256": sha256_file(p)}
                 for p in sorted(stage.rglob("*")) if p.is_file()]
        write_json("MANIFIESTO_EVIDENCIA.json", {"tool": TOOL_VERSION, "files": files})
        archive = work / final_zip.name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for file in sorted(stage.rglob("*")):
                if file.is_file():
                    z.write(file, file.relative_to(work).as_posix())
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None:
                raise ValueError("El ZIP de diagnóstico no pasó su verificación")
        previous = work / "previous"
        if final_dir.exists():
            final_dir.replace(previous)
        try:
            stage.replace(final_dir)
            archive.replace(final_zip)
        except BaseException:
            if final_dir.exists():
                final_dir.replace(stage)
            if previous.exists():
                previous.replace(final_dir)
            raise
    return {"out_dir": final_dir, "zip_path": final_zip}


def read_release_version(root):
    path = root / "elite_next" / "version.py"
    if not path.is_file(): return "UNKNOWN"
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"VERSION\s*=\s*['\"]([^'\"]+)", text)
    return match.group(1) if match else "UNKNOWN"


def make_executive(r):
    db = r["database"]; m = db.get("metrics") or {}; rt = r["runtime"]
    events = m.get("decision_events_v3") or {}; totals = events.get("totals") or {}
    ai = m.get("openai_master_collaboration") or {}; attempts = m.get("openai_attempts") or {}
    scans = m.get("recent_scan_trace") or {}; recs = r["self_diagnosis"]["recommendations"]
    lines = ["# JHONNY ELITE — TOTAL INTELLIGENCE AUDIT", "",
        "[Abrir informe completo](INFORME.html) · [Matriz de archivos](MAPAS/INVENTARIO_ARCHIVOS.csv)", "",
        "## Diagnostico ejecutivo", "",
        f"- Version: `{r['system']['release_version']}`",
        f"- Generado: `{r['generated_local']}`",
        f"- Runtime local conectado: **{'SI' if rt.get('connected') else 'NO / NO COMPROBADO'}**",
        f"- Base: `{db.get('path_name')}` · {db.get('sizes', {}).get('database_bytes', 0):,} bytes",
        f"- SQLite quick_check: **{db.get('integrity')}**",
        f"- Archivos Python: {r['code']['python_files']} · errores sintacticos: {len(r['code']['syntax_errors'])}",
        f"- Recursos: `{json.dumps(r['system'].get('resources', {}), ensure_ascii=False)[:1000]}`",
        f"- Configuracion operativa segura: `{json.dumps(r['system'].get('safe_operational_config', {}), ensure_ascii=False)}`",
        f"- Manifiesto de programa: **{r['code']['manifest'].get('state')}** ({r['code']['manifest'].get('checked', 0)} comprobados)", "",
        "## Resultados de la versión del motor en el ledger V3", "",
        md_table(["Cerebro", "Aciertos", "Fallos", "Pendientes", "Precision", "Partidos/cerebro"], [
            [b, (events.get("by_brain", {}).get(b, {}).get("WON", 0)),
             events.get("by_brain", {}).get(b, {}).get("LOST", 0),
             events.get("by_brain", {}).get(b, {}).get("PENDING", 0),
             pct(events.get("by_brain", {}).get(b, {}).get("hit_rate")),
             events.get("by_brain", {}).get(b, {}).get("unique_fixtures", 0)] for b in DESKS]), "",
        f"- Total resuelto: {totals.get('resolved', 0)} · hit rate descriptivo: {pct(totals.get('hit_rate'))} · pares partido/cerebro: {totals.get('unique_fixture_brain_pairs', 0)}",
        "- Estas metricas no convierten contratos del mismo partido en observaciones independientes.", "",
        "## Escaneo y cobertura", "",
        f"- Trazas recientes examinadas: {scans.get('recent_traces', 0)}",
        f"- Estados de planificador: `{json.dumps(scans.get('aggregated_status_counts', {}), ensure_ascii=False)}`",
        f"- Motivos observados: `{json.dumps(dict(list((scans.get('reasons_in_sample') or {}).items())[:15]), ensure_ascii=False)}`", "",
        "### Ultimo filtro antes del almacenamiento", "",
        f"`{json.dumps((m.get('competition_filter_summary') or [{}])[0].get('summary', {}), ensure_ascii=False)}`", "",
        "### Errores de analisis localizados", "",
        f"`{json.dumps(m.get('analysis_failures', {}), ensure_ascii=False)[:2500]}`", "",
        "## Laboratorios SHADOW y memoria temporal", "",
        f"`{json.dumps(db.get('sidecars', {}), ensure_ascii=False)[:2200]}`", "",
        "## OpenAI y MasterDecisionAI", "",
        f"- Intentos OpenAI registrados: {attempts.get('total', 0)} · resultados: `{json.dumps(attempts.get('outcomes', {}), ensure_ascii=False)}`",
        f"- Tokens contabilizados: entrada {attempts.get('input_tokens', 0):,} / salida {attempts.get('output_tokens', 0):,}",
        f"- Coste local estimado: USD {attempts.get('estimated_cost_usd', 0):.6f} (no es factura)",
        f"- Eventos de colaboracion: {ai.get('total', 0)} · fases: `{json.dumps(ai.get('phases', {}), ensure_ascii=False)}`",
        f"- Cambios de estado Master registrados: {ai.get('master_decision_changed_records', 0)}",
        "- No se atribuyen aciertos a OpenAI sin comparacion prospectiva pareada.", "",
        "## Propuestas de autodiagnostico", ""]
    for i, rec in enumerate(recs, 1):
        lines += [f"### {i}. [{rec['priority']}] {rec['area']}", rec["diagnosis"],
                  f"- Evidencia: `{json.dumps(rec.get('evidence'), ensure_ascii=False, default=str)[:1000]}`",
                  f"- Confianza del diagnostico: {rec['confidence']}", f"- Riesgo: {rec['risk']}",
                  f"- Prueba recomendada: {rec['recommended_test']}", "- Cambio automatico: **NO**", ""]
    lines += ["## Seguridad y limites", "", "- No se exportaron valores de `.env`, claves API ni contrasenas.",
        "- El analisis SQLite se hizo en modo solo lectura.",
        "- No se realizaron llamadas a API-Football ni OpenAI.",
        "- Las propuestas son reglas de diagnostico basadas en evidencia; no representan conciencia del software.",
        "- Ver el informe tecnico y el ZIP forense para archivos, funciones y expedientes.", ""]
    return "\n".join(lines)


def pct(value):
    return "ND" if value is None else f"{float(value) * 100:.1f}%"


def make_technical(r):
    lines = ["# JHONNY ELITE — Informe tecnico", "", "## 1. Cadena de mando estatica", "",
        "La cadena se reconstruye desde imports, definiciones y referencias del codigo. Las referencias dinamicas se marcan como limitacion.", ""]
    for stage in r["code"]["pipeline_map"]:
        lines.append(f"### {stage['stage']} — `{stage['file']}`")
        if not stage["exists"]:
            lines.append("- ARCHIVO NO ENCONTRADO")
        for sym in stage["symbols"]:
            calls = ", ".join(sym.get("calls", [])[:22])
            lines.append(f"- `{sym['function']}()` linea {sym['line']}-{sym['end_line']}" + (" [async]" if sym["async"] else ""))
            if calls:
                lines.append("  - Llamadas observadas estaticamente: " + calls)
        if stage["missing_symbols"]:
            lines.append("- Simbolos no encontrados: " + ", ".join(stage["missing_symbols"]))
        lines.append("")
    lines += ["## 2. Inventario de codigo", "",
        f"- Archivos Python: {r['code']['python_files']}",
        f"- Errores de sintaxis: {len(r['code']['syntax_errors'])}",
        f"- Archivos de pruebas: {r['code']['test_inventory']['files']}",
        f"- Funciones de prueba detectadas: {r['code']['test_inventory']['test_functions']}",
        f"- Referencias TODO/FIXME/placeholders: {len(r['code']['todo_hits'])}",
        f"- Grupos de archivos Python identicos por SHA-256: {len(r['code'].get('duplicate_content_groups', []))}",
        f"- Manejadores de excepcion: {r['code']['exception_observability']['handlers_total']} · con captura explicita: {r['code']['exception_observability']['handlers_with_traceback']}",
        f"- Manejadores criticos sin captura explicita: {len(r['code']['exception_observability']['critical_handlers_without_traceback'])}",
        f"- Modulos alcanzables por imports estaticos desde la aplicacion: {len(r['code']['static_import_reachability']['static_reachable'])}",
        f"- Modulos sin referencia estatica: {len(r['code']['static_import_reachability']['not_seen_in_static_import_graph'])}",
        "", "### Errores de sintaxis", ""]
    if r["code"]["syntax_errors"]:
        lines.append(md_table(["Archivo", "Error"], [[x["file"], x["error"]] for x in r["code"]["syntax_errors"]]))
    else: lines.append("No se detectaron errores sintacticos por AST.")
    lines += ["", "### Observabilidad de excepciones", "", "El sistema conserva el tipo de algunos errores, pero el informe verifica si cada manejador registra tambien el traceback. Sin esa traza no siempre se puede localizar el archivo y la linea de la causa raiz.", ""]
    lines.append(md_table(["Archivo", "Linea", "Tipo", "Traceback"], [[x.get("file"), x.get("line"), x.get("exception_type"), x.get("traceback_captured")] for x in r["code"]["exception_observability"]["critical_handlers_without_traceback"][:40]]))
    lines += ["", "### Integridad de release", "", f"Estado: **{r['code']['manifest'].get('state')}**",
              f"Archivos declarados: {r['code']['manifest'].get('declared_count', 0)} · comprobados: {r['code']['manifest'].get('checked', 0)}", ""]
    failures = r["code"]["manifest"].get("failures") or []
    if failures: lines.append(md_table(["Archivo", "Motivo"], [[x.get("file"), x.get("reason")] for x in failures[:100]]))
    lines += ["", "## 3. Equipo y configuracion operativa", "", "```json",
              json.dumps({"resources": r["system"].get("resources", {}),
                          "safe_operational_config": r["system"].get("safe_operational_config", {}),
                          "config_presence_only": r["system"].get("config_presence_only", {})}, ensure_ascii=False, indent=2),
              "```", "", "## 4. SQLite y almacenamiento", "",
        f"- Integridad rapida: `{r['database'].get('integrity')}`",
        f"- Tamano DB: {r['database'].get('sizes', {}).get('database_bytes', 0):,} bytes",
        f"- WAL: {r['database'].get('sizes', {}).get('wal_bytes', 0):,} bytes · SHM: {r['database'].get('sizes', {}).get('shm_bytes', 0):,} bytes",
        f"- Paginas libres: {r['database'].get('sizes', {}).get('freelist_pages', 'ND')}", "", "### Tablas", ""]
    lines.append(md_table(["Tabla", "Filas"], [[k, f"{v:,}" if isinstance(v, int) else v] for k, v in (r["database"].get("tables") or {}).items()]))
    lines += ["", "### Tablas de mayor tamano", ""]
    lines.append(md_table(["Objeto", "Bytes"], [[x["name"], f"{x['bytes']:,}"] for x in r["database"].get("sizes", {}).get("largest_tables", [])]))
    lines += ["", "## 5. Sidecars de RecoveryAI y tiempo SHADOW", "", "```json",
              json.dumps(r["database"].get("sidecars", {}), ensure_ascii=False, indent=2)[:14000], "```", "",
              "## 6. Errores de ejecucion y filtro de ligas", ""]
    metrics = r["database"].get("metrics") or {}
    lines.append("### Ultimo filtro registrado")
    lines.append("```json")
    lines.append(json.dumps((metrics.get("competition_filter_summary") or [{}])[0].get("summary", {}), ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("### Errores de analisis localizados")
    af = metrics.get("analysis_failures") or {}
    lines.append(md_table(["Archivo/funcion/linea", "Eventos"], [[k, v] for k, v in (af.get("by_location") or {}).items()]))
    lines.append("Los eventos que no incluyen `file`, `function` y `line` no permiten localizar la causa exacta sin instrumentacion adicional.")
    lines += ["", "## 7. Modelo y resultados de la versión del motor", "", "### Decision ledger V3", ""]
    ev = (r["database"].get("metrics") or {}).get("decision_events_v3") or {}
    lines.append(md_table(["Cerebro", "WON", "LOST", "PENDING", "Hit rate", "Brier", "LogLoss", "N Brier"], [
        [b, ev.get("by_brain", {}).get(b, {}).get("WON", 0), ev.get("by_brain", {}).get(b, {}).get("LOST", 0),
         ev.get("by_brain", {}).get(b, {}).get("PENDING", 0), pct(ev.get("by_brain", {}).get(b, {}).get("hit_rate")),
         ev.get("brier_logloss_by_brain", {}).get(b, {}).get("brier"),
         ev.get("brier_logloss_by_brain", {}).get(b, {}).get("log_loss"),
         ev.get("brier_logloss_by_brain", {}).get(b, {}).get("n", 0)] for b in DESKS]))
    lines += ["", "### Primera entrada frente a reentradas", ""]
    lines.append(md_table(["Cerebro", "Primera entrada", "Reentradas"], [[b,
        json.dumps(ev.get("first_vs_reentry", {}).get(b, {}).get("first", {}), ensure_ascii=False),
        json.dumps(ev.get("first_vs_reentry", {}).get(b, {}).get("reentry", {}), ensure_ascii=False)] for b in DESKS]))
    lines += ["", "### Distribucion por minuto, horizonte, linea y competicion", ""]
    for key in ("minute_buckets", "horizons", "lines_by_brain", "competition"):
        lines.append(f"- **{key}:** `{json.dumps(ev.get(key, {}), ensure_ascii=False)[:1800]}`")
    lines += ["", "### Estado de modelo, precio, OpenAI y calidad al congelar", ""]
    for key in ("model_status", "model_version", "market_status", "openai_status_at_freeze", "quality_status", "competition_tier", "evidence_flags"):
        lines.append(f"- **{key}:** `{json.dumps(ev.get(key, {}), ensure_ascii=False)}`")
    lines += ["", "### OpenAI-Master", ""]
    ai = (r["database"].get("metrics") or {}).get("openai_master_collaboration") or {}
    lines.append(md_table(["Fase", "Registros"], [[k, v] for k, v in (ai.get("phases") or {}).items()]))
    lines += ["", "No se considera que una respuesta exitosa de OpenAI haya mejorado el pronostico si no existe un par de decisiones comparables y su resultado posterior.", "",
        "## 8. Runtime local", "", "```json",
        json.dumps(r["runtime"], ensure_ascii=False, indent=2, default=str)[:18000], "```", "",
        "## 9. Limitaciones", "", *["- " + x for x in r["limitations"]], ""]
    lines += ["## 10. Mapas y reconstrucción", "",
              "[Inventario por archivo](MAPAS/INVENTARIO_ARCHIVOS.csv) · [Arquitectura](ARQUITECTURA.html) · [Cadena de mando](CADENA_DE_MANDO.html)",
              "", "El expediente del partido está en EVIDENCIA/partido_trazado.json cuando existe un caso."]
    return "\n".join(lines)


def make_forensic_guide(r, evidence):
    lines = ["# Guia de evidencia forense", "",
        "El paquete contiene expedientes JSONL reconstruibles. No contiene `.env`, claves API ni la base SQLite completa.", "",
        "## Archivos incluidos", ""]
    for name, rows in sorted(evidence.items()):
        lines.append(f"- `{name}`: {len(rows)} registros.")
    lines += ["", "## Como interpretar", "",
        "- `decision_events_v3.jsonl`: contrato congelado, evidencia de entrada y liquidacion. Es la fuente principal para analizar el pronostico.",
        "- `candidate_results.jsonl`: contratos legacy de evaluacion; no deben mezclarse sin etiquetar con el ledger V3.",
        "- `decision_samples_decoded.jsonl`: ultimas decisiones analiticas, decodificadas y verificadas si usan archivo comprimido.",
        "- `temporal_snapshots_sample.jsonl`: muestras de estadisticas temporales asociadas a partidos con contratos recientes.",
        "- `scan_traces_expanded.jsonl`: partidos seleccionados, en espera, excluidos y razones de los ultimos ciclos conservados.",
        "- `openai_reviews_sanitized.jsonl` y `openai_master_collaboration.jsonl`: respuesta registrada y consecuencia observada en Master.",
        "- `provider_calls_recent.jsonl`: proveedor, endpoint, hora, fixture y estado; no incluye credenciales.",
        "- `event_log.jsonl`: errores, cambios materiales, bloqueos, revisiones y liquidaciones.",
        "- `codigo_inventario.json`: archivos, hashes, funciones, clases, imports, rutas y errores de sintaxis.",
        "- `runtime_endpoints.json`: lecturas locales de estado, health, scanner y diagnosticos si el servidor estaba abierto.", "",
        "## Reglas de auditoria", "",
        "1. No atribuir causalidad a una correlacion sin reproducir el caso.",
        "2. No llamar acierto/fallo a un candidato sin liquidacion verificada.",
        "3. Separar primer pronostico y reentrada por partido/cerebro.",
        "4. No mezclar mercados ni horizontes diferentes.",
        "5. No afirmar que OpenAI ayudo solo porque exista una llamada o una respuesta.",
        "6. Las oportunidades excluidas sin resultado posterior verificable se marcan NO EVALUABLES.",
        "7. Las recomendaciones del autodiagnostico requieren aprobacion humana y pruebas SHADOW.", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Total Intelligence Diagnostic de JHONNY ELITE")
    ap.add_argument("--db", default=None, help="Ruta opcional a SQLite")
    ap.add_argument("--base-url", default=None, help="Base URL local; por defecto 127.0.0.1 y JE_LOCAL_PORT")
    ap.add_argument("--no-runtime", action="store_true", help="No consultar endpoints locales")
    ap.add_argument("--fixture", type=int, help="ID de un partido que se quiera reconstruir")
    ap.add_argument("--period", "--periodo", choices=PERIOD_CHOICES, default="all",
                    help="Ventana de entrada de los contratos")
    ap.add_argument("--analysis-version", "--version-analizada",
                    help="Versión grabada en los contratos o todas para cohortes separadas")
    ap.add_argument("--source-label", help="Descripción del origen para una copia documentada")
    args = ap.parse_args()
    if args.fixture is not None and args.fixture <= 0:
        ap.error("--fixture requiere un ID positivo")
    print("JHONNY ELITE - " + TOOL_VERSION)
    print("Modo: SOLO LECTURA | Sin llamadas API externas | Sin cambios al motor")
    print("Raiz: " + ROOT.name)
    def show_progress(step):
        print("TID_PROGRESS " + step, flush=True)

    try:
        result = build_reports(ROOT, args, progress=show_progress)
    except (ValueError, sqlite3.Error, OSError) as error:
        print("Diagnóstico detenido. " + type(error).__name__ + " " + str(error)[:180], file=sys.stderr)
        return 1
    show_progress("COMPLETO")
    report = result["report"]
    print("Runtime local: " + ("CONECTADO" if report["runtime"].get("connected") else "NO DISPONIBLE / NO COMPROBADO"))
    print("SQLite: " + str(report["database"].get("integrity")))
    print("Python AST: " + str(report["code"]["python_files"]) + " archivos | " + str(len(report["code"]["syntax_errors"])) + " errores sintacticos")
    print("Manifiesto: " + str(report["code"]["manifest"].get("state")))
    print("Propuestas: " + str(len(report["self_diagnosis"]["recommendations"])))
    print("Informe completo: " + str(result["out_dir"] / "INFORME.html"))
    print("Matriz de archivos: " + str(result["out_dir"] / "MAPAS" / "INVENTARIO_ARCHIVOS.csv"))
    print("Informe tecnico: " + str(result["out_dir"] / "INFORME_TECNICO.md"))
    print("Paquete forense: " + str(result["zip_path"]))
    print("No se modifico la base de datos ni los archivos del motor.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
