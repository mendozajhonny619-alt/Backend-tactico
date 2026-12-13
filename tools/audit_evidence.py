"""Read-only SQLite cuts and versioned evidence for the integrated diagnostic."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from elite_next.recovery_runtime_v31 import folder_for
from elite_next.storage import observation_payload_text


GROUP_LIMIT = 1200
CASE_LIMIT = 120
UNKNOWN = "SIN_VERSION_REGISTRADA"


def utc():
    return datetime.now(timezone.utc).isoformat()


def as_dict(value):
    return data if isinstance(data := decoded(value), dict) else {}


def decoded(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, TypeError):
        return None


def digest(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def stat_identity(path):
    try:
        info = path.stat()
        return info.st_size, info.st_mtime_ns, info.st_ino
    except FileNotFoundError:
        return None


@contextmanager
def sqlite_cut(path):
    """Pin one transaction. Missing WAL sidecars are handled in a private copy."""
    path = Path(path).resolve()
    with path.open("rb") as file:
        header = file.read(20)
    wal = Path(str(path) + "-wal")
    shm = Path(str(path) + "-shm")
    with TemporaryDirectory(prefix="jhonny-audit-sqlite-") as scratch:
        source = path
        mode = "LECTURA_SQLITE"
        if header[18:20] == b"\x02\x02" and not (wal.is_file() and shm.is_file()):
            mode = "COPIA_ESTABLE_SIN_ESCRIBIR_WAL_ORIGINAL"
            watched = (path, wal)
            before = tuple(stat_identity(x) for x in watched)
            source = Path(scratch) / path.name
            shutil.copyfile(path, source)
            if before[1] is not None:
                shutil.copyfile(wal, Path(str(source) + "-wal"))
            if before != tuple(stat_identity(x) for x in watched):
                raise sqlite3.OperationalError("SQLITE_SOURCE_CHANGED_DURING_COPY")
        conn = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=4)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            conn.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
            yield conn, {"acquired_utc": utc(), "method": mode, "scope": "UNA_TRANSACCION_DE_LECTURA"}
        finally:
            conn.close()


def rows(conn, sql, args=()):
    return [dict(row) for row in conn.execute(sql, args)]


def table_names(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def engine_version(entry):
    version = entry.get("engine_version")
    return version if isinstance(version, str) and version.strip() else UNKNOWN


def group_contracts(ledger, release, summarize):
    grouped = defaultdict(list)
    for row in ledger:
        entry = as_dict(row.get("entry_json"))
        version = engine_version(entry)
        group = grouped[version]
        row["engine_version"] = version
        row["audit_cohort"] = ("VERSIÓN DEL MOTOR" if version == release else
                               "INDETERMINADA" if version == UNKNOWN else "OTRA VERSIÓN")
        group.append(row)
    counts = {}
    for version, records in grouped.items():
        counts[version] = {
            "rows": len(records),
            "fixtures": len({r["fixture_id"] for r in records}),
            "closed_fixtures": len({r["fixture_id"] for r in records if r["status"] in {"WON", "LOST"}}),
            "outcomes": dict(Counter(r["status"] for r in records)),
        }
    selected = grouped.get(release, []) if release != "UNKNOWN" else []
    return {
        "version_field": "entry_json.engine_version",
        "release": release,
        "selected_rows": len(selected),
        "other_rows": len(ledger) - len(selected) - len(grouped.get(UNKNOWN, [])),
        "unknown_rows": len(grouped.get(UNKNOWN, [])),
        "by_version": counts,
    }, summarize(selected), selected


def analytical_summary(samples, release):
    selected = [as_dict(r.get("payload")) for r in samples]
    selected = [p for p in selected if as_dict(p.get("versions")).get("engine") == release]
    windows = defaultdict(set)
    ft = Counter()
    ft_probability_effect = Counter()
    corner = Counter()
    openai = Counter()
    goals = 0
    for p in selected:
        for length in ("5", "10", "15"):
            value = as_dict(as_dict(p.get("momentum")).get(length))
            if value.get("temporal_verified") is True and value.get("interval_id"):
                windows[length].add((p.get("fixture_id"), value["interval_id"]))
        brains = as_dict(p.get("brains"))
        context = as_dict(as_dict(as_dict(brains.get("FT")).get("observed_evidence")).get("context_shadow"))
        ft[context.get("state") or "SIN CONTEXTO REGISTRADO"] += 1
        ft_probability_effect[context.get("probability_effect") or "SIN EFECTO REGISTRADO"] += 1
        c = as_dict(as_dict(brains.get("CORNERS")).get("forecast"))
        corner[str(c.get("recent_corners_window_minutes") or "SIN VENTANA REGISTRADA")] += 1
        ai = as_dict(p.get("openai"))
        openai[(ai.get("status") or "SIN ESTADO") + "/" + (as_dict(ai.get("detail")).get("status") or "SIN RESPUESTA")] += 1
        goals += as_dict(p.get("temporal_prediction")).get("status") == "EXPERIMENTAL"
    return {"sampled": len(samples), "current_version_entries": len(selected),
            "distinct_verified_windows": {str(n): len(windows[str(n)]) for n in (5, 10, 15)},
            "goal_timing_experimental": goals, "ft_context_states": dict(ft), "ft_probability_effect": dict(ft_probability_effect),
            "corners_recent_window": dict(corner), "openai_display_and_review_state": dict(openai)}


def versioned_activity(evidence):
    """Use startup intervals only for tables without an explicit version field."""
    starts = []
    for row in evidence.get("event_log.jsonl", []):
        if row.get("code") == "NEXT21_WORKER_START":
            at = timestamp(row.get("created_at"))
            version = as_dict(row.get("info_json")).get("version")
            if at and isinstance(version, str):
                starts.append((at, version))
    starts.sort()
    out = {}
    for source, key, status in (
        ("openai_attempts.jsonl", "created_at", "outcome"),
        ("openai_master_collaboration.jsonl", "created_at", "phase"),
        ("provider_calls_recent.jsonl", "called_at", "status"),
    ):
        groups = defaultdict(Counter)
        for r in evidence.get(source, []):
            at = timestamp(r.get(key))
            version = next((v for start, v in reversed(starts) if at and at >= start), UNKNOWN)
            groups[version][str(r.get(status) or "SIN ESTADO")] += 1
        out[source] = {v: dict(g) for v, g in groups.items()}
    return {"method": "INFERENCIA POR ÚLTIMO ARRANQUE REGISTRADO; MUESTRA EXPORTADA",
            "starts": [{"at": at.isoformat(), "version": v} for at, v in starts],
            "counts": out}


def reproduced_result(row):
    entry = as_dict(row.get("entry_json"))
    final = as_dict(row.get("outcome_json"))
    status = row.get("status")
    if status not in {"WON", "LOST"}:
        return "SIN CIERRE BINARIO"
    score = as_dict(final.get("final_score"))
    before = as_dict(entry.get("entry_score"))
    if not final.get("source") or any(type(s.get(t)) is not int or s[t] < 0
                                     for s in (score, before) for t in ("home", "away")):
        return "FUENTE O MARCADOR INCOMPLETO"
    event = row.get("event_type") or entry.get("event_type")
    line = entry.get("line")
    if event == "NO_MORE_GOALS":
        if any(score[t] < before[t] for t in ("home", "away")):
            return "CONFLICTO DE MARCADOR"
        expected = all(score[team] == before[team] for team in ("home", "away"))
    elif event in {"GOALS_OVER", "UNDER_LINE", "CORNERS_OVER"}:
        if type(line) not in (int, float) or not math.isfinite(line):
            return "LÍNEA SIN CERTIFICAR"
        if event == "CORNERS_OVER":
            actual = final.get("final_corners")
            at_entry = entry.get("entry_corners_total")
            if type(actual) is not int or actual < 0:
                return "SIN CÓRNERS FINALES"
            if type(at_entry) is int and actual < at_entry:
                return "CONFLICTO DE CÓRNERS"
        else:
            if any(score[t] < before[t] for t in ("home", "away")):
                return "CONFLICTO DE MARCADOR"
            actual = score["home"] + score["away"]
        expected = actual < line if event == "UNDER_LINE" else actual > line
    else:
        return "CONTRATO SIN REGLA RECONSTRUIBLE"
    return "COINCIDE" if expected == (status == "WON") else "DISCREPA"


def paired_horizons(captures, ledger, release):
    labels = defaultdict(list)
    for row in captures:
        source = ledger.get(row["event_key"])
        label = as_dict(row.get("label"))
        seal = timestamp(row.get("sealed_at"))
        closed = timestamp(label.get("source_settled_at"))
        if not (source and source["id"] == row["entry_id"] and source["engine_version"] == release
                and source.get("settled_at") == label.get("source_settled_at")
                and source.get("status") == label.get("status") and seal and closed and seal < closed
                and row.get("eligible") and row.get("brain") == "GOLES"):
            continue
        pred = as_dict(as_dict(row.get("hypothesis_json")).get("horizons"))
        observed = as_dict(as_dict(label.get("timing")).get("horizons"))
        for period in ("5", "10", "15"):
            forecasts = as_dict(pred.get(period))
            pr, alt = forecasts.get("p_reference"), forecasts.get("p_xg_challenger")
            if observed.get(period) in (0, 1):
                if all(type(v) in (int, float) and 0 <= v <= 1 for v in (pr, alt)):
                    labels[period].append((pr, alt, observed[period], row["fixture_id"]))
    return {
        period: {"paired_n": len(vals), "unique_fixtures": len({v[3] for v in vals}),
                 "positives": sum(v[2] for v in vals),
                 "reference_brier": round(sum((v[0] - v[2]) ** 2 for v in vals) / len(vals), 6) if vals else None,
                 "challenger_brier": round(sum((v[1] - v[2]) ** 2 for v in vals) / len(vals), 6) if vals else None}
        for period, vals in ((str(n), labels[str(n)]) for n in (5, 10, 15))
    }


def pending_queue(conn, selected):
    queue = {}
    if "final_verification" in table_names(conn):
        queue = {r["fixture_id"]: r for r in rows(conn, "SELECT * FROM final_verification")}
    tracked = {}
    for row in selected:
        if row["status"] != "PENDING":
            continue
        ident = row["fixture_id"]
        item = tracked.setdefault(ident, {"fixture_id": ident, "contract_ids": [], "tracking_states": [],
                                         "verification": queue.get(ident)})
        item["contract_ids"].append(row["id"])
        item["tracking_states"].append(row.get("tracking_state"))
    return {"pending_contracts": sum(len(x["contract_ids"]) for x in tracked.values()),
            "fixtures": len(tracked), "fixtures_with_verification_row": sum(bool(x["verification"]) for x in tracked.values()),
            "verification_reasons": dict(Counter((x["verification"] or {}).get("last_reason") or "SIN FILA DE VERIFICACIÓN"
                                                 for x in tracked.values())),
            "records": list(tracked.values())}


def inspect_labs(primary, db, release, ledger, research_dir=None):
    folder = folder_for(db)
    if research_dir:
        folder = Path(research_dir).expanduser().resolve() / folder.name
    temporal_path = folder / "temporal_v32.sqlite"
    recovery_version = (release if release not in {"", ".", "..", "UNKNOWN"} and
                        Path(release).name == release and ":" not in release and "\\" not in release else None)
    requested = {"temporal_v32.sqlite": temporal_path}
    if recovery_version:
        requested.update({name: folder / release / name for name in ("sample_1b.sqlite", "policy_1c.sqlite")})
    legacy_base = Path.home() / "JHONNY_ELITE_NEXT31_SHADOW" / folder.name
    source_events = {r["event_key"]: r for r in ledger}
    result = {"folder_name": folder.name, "exists": folder.is_dir(), "databases": {}, "historical": {}}
    evidence = {}
    for name, path in requested.items():
        item = {"exists": path.is_file(), "integrity": "NOT_RUN", "tables": {}, "metrics": {},
                "role": "UBICACIÓN ESPERADA DEL WORKER", "scope": "TEMPORAL" if name.startswith("temporal") else release}
        result["databases"][name] = item
        if not item["exists"]:
            continue
        try:
            with sqlite_cut(path) as (conn, cut):
                item["snapshot"] = cut
                item["integrity"] = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
                tables = table_names(conn)
                known = {"captures", "labels", "seals", "groups_v31", "label_v31", "seals_v31", "batches_v31", "meta", "counters"}
                item["tables"] = {n: conn.execute("SELECT COUNT(*) FROM " + n).fetchone()[0]
                                  for n in sorted(tables & known)}
                meta = {k: decoded(v) if decoded(v) is not None else v for k, v in
                        conn.execute("SELECT k,v FROM meta")} if "meta" in tables else {}
                item["metrics"]["meta"] = {k: meta[k] for k in ("schema", "started_at", "initial_cursor", "cursor") if k in meta}
                item["sample_limit"] = GROUP_LIMIT
                stem = path.stem
                if {"captures", "labels", "seals"} <= tables:
                    captures = rows(conn, """SELECT c.*,s.sealed_at,
                           (SELECT payload FROM labels WHERE entry_id=c.entry_id ORDER BY id DESC LIMIT 1) label
                           FROM captures c LEFT JOIN seals s ON s.entry_id=c.entry_id ORDER BY c.entry_id DESC LIMIT ?""",
                                    (GROUP_LIMIT,))
                    matched = Counter()
                    for row in captures:
                        event = source_events.get(row["event_key"])
                        row["label"] = as_dict(row["label"])
                        row["engine_version"] = event["engine_version"] if event and event["id"] == row["entry_id"] else UNKNOWN
                        matched[row["engine_version"]] += 1
                    evidence[stem + "_captures.jsonl"] = captures
                    evidence[stem + "_labels.jsonl"] = rows(conn, "SELECT * FROM labels ORDER BY id DESC LIMIT ?", (GROUP_LIMIT,))
                    evidence[stem + "_seals.jsonl"] = rows(conn, "SELECT * FROM seals ORDER BY entry_id DESC LIMIT ?", (GROUP_LIMIT,))
                    item["metrics"].update(matched_entry_versions=dict(matched), horizons=paired_horizons(captures, source_events, release),
                                           sampled_captures=len(captures),
                                           by_brain=dict(Counter(r["brain"] for r in captures)))
                    item["metrics"]["sealed_eligible_by_brain"] = dict(conn.execute(
                        "SELECT c.brain,COUNT(*) FROM captures c JOIN seals s ON s.entry_id=c.entry_id "
                        "WHERE c.eligible=1 GROUP BY c.brain"))
                if {"groups_v31", "label_v31", "seals_v31"} <= tables:
                    binding = meta.get("source_path")
                    item["metrics"]["source_binding"] = ("MATCH" if binding == str(db.resolve()) else
                                                         "MISMATCH" if binding else "NOT_RECORDED")
                    groups = rows(conn, """SELECT g.*,s.sealed_at,
                             (SELECT state FROM label_v31 WHERE group_id=g.id ORDER BY id DESC LIMIT 1) label_state
                             FROM groups_v31 g LEFT JOIN seals_v31 s ON s.batch_id=g.batch_id ORDER BY g.id DESC LIMIT ?""",
                                  (GROUP_LIMIT,))
                    hashes = {}
                    if groups and "decision" in table_names(primary):
                        ids = [r["decision_id"] for r in groups]
                        for start in range(0, len(ids), 250):
                            batch = ids[start:start + 250]
                            sql = "SELECT id,analysis_hash FROM decision WHERE id IN (" + ",".join("?" for _ in batch) + ")"
                            hashes.update(primary.execute(sql, batch))
                    for row in groups:
                        primary_hash = hashes.get(row["decision_id"])
                        row["primary_link"] = ("HASH_MATCH" if primary_hash == row["analysis_hash"] and primary_hash else
                                               "HASH_MISMATCH" if primary_hash else "NO_ROW_IN_PRIMARY_CUT")
                    states = Counter((r["label_state"] or "NOT_CHECKED") if r["sealed_at"] else "UNSEALED"
                                     for r in groups if r["included"])
                    item["metrics"].update(sampled_groups=len(groups), sampled_included=sum(r["included"] for r in groups),
                                           sampled_label_states=dict(states),
                                           sampled_primary_links=dict(Counter(r["primary_link"] for r in groups)))
                    evidence[stem + "_groups.jsonl"] = groups
                    evidence[stem + "_labels.jsonl"] = rows(conn, "SELECT * FROM label_v31 ORDER BY id DESC LIMIT ?", (GROUP_LIMIT,))
                    evidence[stem + "_seals.jsonl"] = rows(conn, "SELECT * FROM seals_v31 ORDER BY batch_id DESC LIMIT ?", (GROUP_LIMIT,))
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            item["error"] = type(exc).__name__
    for name in requested:
        historical = legacy_base / name
        if historical.is_file() and historical != requested[name]:
            result["historical"][name] = {"exists": True, "role": "HISTÓRICO EXCLUIDO DE MÉTRICAS VIGENTES"}
    return result, evidence


def observer_comparison(runtime, sidecars):
    if runtime.get("attribution") != "MODE_VERSION_MATCH":
        return {"status": "SIN RUNTIME COMPATIBLE PARA CONTRASTAR"}
    view = as_dict(runtime.get("next32_overview"))
    recovery = as_dict(view.get("recovery_observer"))
    temporal = as_dict(view.get("temporal_observer"))
    stores = sidecars.get("databases", {})
    checks = {}
    for name, observed in as_dict(recovery.get("cohorts")).items():
        if name not in {"sample_1b", "policy_1c"}:
            continue
        observed = as_dict(observed)
        persisted = stores.get(name + ".sqlite", {})
        counts = as_dict(observed.get("counts"))
        checks[name] = {"worker_status": observed.get("status"), "reported_cursor": observed.get("cursor"),
                        "sqlite_cursor": as_dict(as_dict(persisted.get("metrics")).get("meta")).get("cursor"),
                        "reported_groups": (counts.get("groups_seen", 0) if name == "sample_1b" else sum(counts.values()))
                        if observed.get("status") == "RUNNING" and all(type(v) is int for v in counts.values()) else None,
                        "sqlite_groups": as_dict(persisted.get("tables")).get("groups_v31")}
    saved_temporal = as_dict(stores.get("temporal_v32.sqlite", {}).get("metrics"))
    checks["temporal"] = {"reported_cursor": temporal.get("cursor"), "sqlite_cursor": as_dict(saved_temporal.get("meta")).get("cursor"),
                          "reported_sealed_eligible_by_brain": temporal.get("captured_eligible"),
                          "sqlite_sealed_eligible_by_brain": saved_temporal.get("sealed_eligible_by_brain")}
    return {"recovery_status": recovery.get("status"), "temporal_status": temporal.get("status"), "counts": checks,
            "scope": "INSTANTES DISTINTOS; COMPARAR CURSORES Y ESTADOS ANTES DE ATRIBUIR UNA DISCREPANCIA"}


CASE_TABLES = {
    "snapshot": "id",
    "observation_v3": "id",
    "call_log": "id",
    "event_log": "id",
    "ai_attempt": "call_id",
    "ai_dossier_v3": "call_id",
    "ai_review": "id",
    "ai_collaboration": "id",
    "ai_recheck": "created_at",
    "next22_ai_dispatch": "id",
    "market_observation": "observed_at",
    "final_verification": "updated_at",
    "decision": "id",
}


def trace_fixture(conn, ledger, selected, fixture_id, decode_analysis, *, extra_analysis_ids=()):
    """Link a complete known case. Time/fixture matches alone do not certify AI use."""
    closed = defaultdict(list)
    for record in selected:
        if record.get("status") in {"WON", "LOST", "VOID"} and record.get("settled_at"):
            closed[record["fixture_id"]].append(record)
    if fixture_id is None and closed:
        fixture_id = max(closed, key=lambda ident: (
            any(r["status"] == "LOST" for r in closed[ident]),
            len({r["brain"] for r in closed[ident]}),
            max(r["settled_at"] for r in closed[ident]),
        ))
    if fixture_id is None:
        return {"status": "SIN PARTIDO LIQUIDADO DE ESTA VERSIÓN", "fixture_id": None, "timeline": []}, {}
    entries = [r for r in ledger if r["fixture_id"] == fixture_id]
    tables = table_names(conn)
    observations = {}
    timeline = []
    missing = []
    case_data = {"contracts": entries}

    def add(at, phase, source, key, detail):
        timeline.append({"at": at, "phase": phase, "source": source, "id": key, "detail": detail})

    for table, order in CASE_TABLES.items():
        relation=table
        if table=="ai_review" and conn.execute("SELECT 1 FROM sqlite_master WHERE name='ai_review_history_v34'").fetchone():
            relation="ai_review_history_v34"
        if table not in tables:
            missing.append(table)
            continue
        limit = 30 if table in {"ai_attempt", "ai_dossier_v3", "ai_review", "decision"} else CASE_LIMIT
        try:
            case_data[table] = rows(conn, f"SELECT * FROM {relation} WHERE fixture_id=? ORDER BY {order} DESC LIMIT ?",
                                    (fixture_id, limit))
        except sqlite3.Error:
            missing.append(table)

    match = {}
    if "fixture" in tables:
        r = conn.execute("SELECT raw_json,updated_at FROM fixture WHERE id=?", (fixture_id,)).fetchone()
        if r:
            match = as_dict(r["raw_json"])
            case_data["fixture_state"] = {"updated_at": r["updated_at"], "fixture": match, "scope": "ÚLTIMO ESTADO GUARDADO"}
    snapshots = {r["id"]: r for r in case_data.get("snapshot", [])}
    entries_frozen=[as_dict(r.get("entry_json")) for r in entries]
    links=[as_dict(e.get("decision_trace")) for e in entries_frozen]

    def attach(table, id_column, ids):
        if table not in tables:
            return
        known={x[id_column] for x in case_data.get(table,[])}
        for ident in sorted({v for v in ids if type(v) is int}-known):
            case_data.setdefault(table,[]).extend(rows(
                conn,f"SELECT * FROM {table} WHERE fixture_id=? AND {id_column}=?",(fixture_id,ident)))

    attach("decision","id",[*extra_analysis_ids,*(link.get("analysis_id") for link in links)])
    calls=[link.get("review_dossier_call_id") for link in links]
    attach("ai_dossier_v3","call_id",calls)
    attach("ai_attempt","call_id",calls)
    attach("ai_review_attempt_v34","call_id",calls)
    if case_data.get("ai_review_attempt_v34"):
        known={as_dict(r.get("payload_json")).get("dossier_call_id") for r in case_data.get("ai_review",[])}
        for record in case_data["ai_review_attempt_v34"]:
            if record["call_id"] not in known:
                case_data.setdefault("ai_review",[]).append({**record,"id":record["call_id"]})
    if "snapshot" in tables:
        for entry,trace in zip(entries_frozen,links):
            link = trace.get("snapshot_id") or as_dict(entry.get("provenance")).get("snapshot_id")
            if type(link) is int and link not in snapshots:
                found = conn.execute("SELECT * FROM snapshot WHERE fixture_id=? AND id=?", (fixture_id, link)).fetchone()
                if found:
                    snapshots[link] = dict(found)
    case_data["snapshot"] = list(snapshots.values())
    for row in case_data.get("observation_v3", []):
        observations[row["id"]] = row
    if "observation_v3" in tables:
        market_ids={entry.get("price_observation_id") for entry in entries_frozen}
        for entry in entries_frozen:
            for offer in as_dict(entry.get("market_shadow")).get("offers",[]):
                market_ids.add(as_dict(offer.get("quote")).get("observation_id"))
        for ident in sorted(v for v in market_ids if type(v) is int and v not in observations):
            found=conn.execute("SELECT * FROM observation_v3 WHERE id=? AND endpoint='odds/live'",(ident,)).fetchone()
            if found:
                observations[ident]=dict(found)
        clock_stamps = set()
        for row in snapshots.values():
            prov = as_dict(row.get("provenance_json"))
            obs = prov.get("observation_id")
            if type(obs) is int and obs not in observations:
                found = conn.execute("SELECT * FROM observation_v3 WHERE id=? AND fixture_id=?", (obs, fixture_id)).fetchone()
                if found:
                    observations[obs] = dict(found)
            if isinstance(prov.get("clock_received_at"), str):
                clock_stamps.add(prov["clock_received_at"])
        # Only load discovery requests whose receipts are recorded by a snapshot clock.
        for stamp in sorted(clock_stamps)[:12]:
            for row in rows(conn, "SELECT * FROM observation_v3 WHERE endpoint='fixtures' AND received_at=? LIMIT 2", (stamp,)):
                payload = decoded(row.get("payload_json"))
                if isinstance(payload, list):
                    relevant = [f for f in payload if as_dict(as_dict(f).get("fixture")).get("id") == fixture_id]
                    if relevant:
                        row["source_hash_verified_before_filter"] = digest(row["payload_json"]) == row.get("content_hash")
                        row["payload_json"] = relevant
                        row["payload_scope"] = "SOLO EL FIXTURE SOLICITADO DE LA RESPUESTA GLOBAL"
                        observations[row["id"]] = row
    case_data["observation_v3"] = list(observations.values())
    for row in observations.values():
        payload = row.get("payload_json")
        if isinstance(payload, str):
            try:
                payload=observation_payload_text(conn,row)
                row["source_hash_verified_before_filter"] = digest(payload) == row.get("content_hash")
                material=decoded(payload)
                if row["endpoint"]=="odds/live" and isinstance(material,list) and row["fixture_id"] is None:
                    material=[item for item in material if
                              as_dict(as_dict(item).get("fixture")).get("id")==fixture_id]
                    row["payload_scope"]="SOLO EL FIXTURE SOLICITADO DE LA RESPUESTA GLOBAL"
                row["payload_json"]=material
            except (ValueError,UnicodeError,sqlite3.Error) as exc:
                row["source_hash_verified_before_filter"]=False
                row["payload_json"]={"decode_error":str(exc)}
        prov = as_dict(row.get("provenance_json"))
        add(row.get("received_at"), "Recepción API-Football", "observation_v3", row["id"],
            {"endpoint": row["endpoint"], "call_id": prov.get("call_id"),
             "source_timestamp_verified": prov.get("upstream_timestamp_verified"),
             "hash_verified": row.get("source_hash_verified_before_filter")})
    for r in snapshots.values():
        prov = as_dict(r.get("provenance_json"))
        add(r.get("received_at"), "Captura normalizada", "snapshot", r["id"],
            {"minuto": r.get("minute"), "marcador": [r.get("score_home"), r.get("score_away")],
             "observation_id": prov.get("observation_id"), "call_id": prov.get("call_id")})
    decisions = []
    for r in case_data.pop("decision", []):
        payload, decode_status = decode_analysis(conn, r)
        p = as_dict(payload)
        ai = as_dict(p.get("openai"))
        snapshot = as_dict(p.get("data_provenance")).get("snapshot_id")
        detail = as_dict(ai.get("detail"))
        d = {"decision_id": r["id"], "decided_at": r["decided_at"], "engine_version": as_dict(p.get("versions")).get("engine"),
             "decode_status": decode_status, "snapshot_id": snapshot, "snapshot_fingerprint": p.get("snapshot_fingerprint"),
             "review_digest": detail.get("snapshot_hash"), "review_call_id": detail.get("dossier_call_id"),
             "review_current": ai.get("valid_for_current_snapshot"),
             "fixture": as_dict(p.get("fixture")), "brains": as_dict(p.get("brains")),
             "master": as_dict(p.get("master")), "research": as_dict(p.get("candidate_lifecycle")),
             "temporal_prediction": as_dict(p.get("temporal_prediction")),
             "momentum": as_dict(p.get("momentum")), "data_provenance": as_dict(p.get("data_provenance"))}
        decisions.append(d)
        add(r.get("decided_at"), "Análisis y Master", "decision", r["id"],
            {"snapshot_id": snapshot, "master": d["master"].get("official_status"), "openai": ai.get("status"),
             "review_digest": d["review_digest"]})
    case_data["decision_trace"] = decisions
    for row in case_data.get("ai_dossier_v3", []):
        raw = row.get("payload_json")
        row["source_hash_verified"] = isinstance(raw, str) and digest(raw) == row.get("content_hash")
        row["payload_json"] = as_dict(raw)
        add(row.get("captured_at"), "Expediente preparado para OpenAI", "ai_dossier_v3", row["call_id"],
            {"hash": row.get("decision_digest"), "campos": sorted(row["payload_json"]),
             "checksum_verificado": row["source_hash_verified"]})
    for row in case_data.get("ai_review", []):
        recorded = as_dict(row.get("payload_json"))
        answer = as_dict(recorded.get("answer"))
        add(row.get("created_at"), "Respuesta de OpenAI", "ai_review", row["id"],
            {"status": row["status"], "verdict": answer.get("status"), "requested_check": answer.get("check"),
             "dossier_hash": row.get("dossier_hash"), "call_id": recorded.get("dossier_call_id")})
    for row in case_data.get("ai_attempt", []):
        add(row.get("created_at"), "Intento de OpenAI registrado", "ai_attempt", row["call_id"],
            {"model": row.get("model"), "dossier_hash": row.get("dossier_hash")})
        if row.get("finished_at"):
            add(row["finished_at"], "Resultado del intento de OpenAI", "ai_attempt", row["call_id"],
                {"outcome": row.get("outcome"), "error_code": row.get("error_code")})
    for row in case_data.get("ai_collaboration", []):
        info = as_dict(row.get("details_json"))
        add(row.get("created_at"), "Colaboración de Master", "ai_collaboration", row["id"],
            {"phase": row["phase"], "reviewer_verdict": row.get("reviewer_verdict"),
             "master_before": row.get("master_before"), "master_after": row.get("master_after"),
             "stage_changed": info.get("changed_candidate_stage"), "reason": info.get("reason")})
    for row in case_data.get("event_log", []):
        add(row.get("created_at"), "Evento del motor", "event_log", row["id"], {"code": row["code"]})
    for row in case_data.get("ai_recheck", []):
        add(row.get("finished_at") or row.get("created_at"), "Comprobación solicitada a Master", "ai_recheck",
            row.get("dossier_hash"), {"check": row.get("check_type"), "status": row.get("status")})
    summaries = []
    for r,frozen,trace in zip(entries,entries_frozen,links):
        shot = trace.get("snapshot_id") or as_dict(frozen.get("provenance")).get("snapshot_id")
        comparable = [d for d in decisions if shot is not None and d["snapshot_id"] == shot
                      and d["engine_version"] == r["engine_version"]
                      and d["fixture"].get("minute") == frozen.get("entry_minute")
                      and d["fixture"].get("score") == frozen.get("entry_score")]
        verdict = reproduced_result(r)
        linked_analysis=next((d for d in decisions if d["decision_id"]==trace.get("analysis_id")),None)
        dossier=next((d for d in case_data.get("ai_dossier_v3",[]) if d["call_id"]==trace.get("review_dossier_call_id")),None)
        ai_linked=bool(linked_analysis and dossier and dossier["source_hash_verified"] and trace.get("review_applied")
                       and trace.get("expected_review_digest")==dossier["decision_digest"]==trace.get("review_evidence_digest")
                       and trace.get("review_dossier_sha256")==dossier["content_hash"]
                       and linked_analysis["review_call_id"]==dossier["call_id"] and linked_analysis["review_current"])
        summary = {"id": r["id"], "brain": r["brain"], "engine_version": r["engine_version"],
                   "event": r["event_type"], "line": frozen.get("line"), "probability": frozen.get("probability"),
                   "minute": frozen.get("entry_minute"), "score": frozen.get("entry_score"),
                   "snapshot_id": shot, "snapshot_found": shot in snapshots,
                   "openai_at_freeze": frozen.get("openai_status_at_freeze"), "master": frozen.get("master_status"),
                   "research": as_dict(frozen.get("research_lifecycle")).get("state"),
                   "known_related_decisions": [d["decision_id"] for d in comparable],
                   "analysis_id":trace.get("analysis_id"),"analysis_exact_match":bool(linked_analysis),
                   "observation_id":trace.get("observation_id"),"master_admission":trace.get("master_admission"),
                   "openai_review_state":frozen.get("openai_review_state_at_freeze"),
                   "openai_call_id":trace.get("review_dossier_call_id"),"openai_application_proven":ai_linked,
                   "tracking": r.get("tracking_state"), "status": r["status"],
                   "settlement_check": verdict, "outcome": as_dict(r.get("outcome_json"))}
        summaries.append(summary)
        add(r.get("entry_at"), "Contrato SHADOW congelado", "decision_event_v3", r["id"],
            {k: summary[k] for k in ("brain", "line", "probability", "minute", "snapshot_id", "research", "openai_at_freeze")})
        if r.get("settled_at"):
            add(r["settled_at"], "Liquidación registrada", "decision_event_v3", r["id"],
                {"status": r["status"], "reproducción": verdict, **summary["outcome"]})
    for row in case_data.get("final_verification", []):
        add(row.get("updated_at"), "Comprobación final", "final_verification", fixture_id,
            {"reason": row.get("last_reason"), "attempts": row.get("attempts"), "score_source": row.get("score_source")})
    team_names = {side: as_dict(as_dict(match.get("teams")).get(side)).get("name") for side in ("home", "away")}
    if not all(team_names.values()) and entries:
        prior_fixture = as_dict(as_dict(entries[0].get("entry_json")).get("fixture"))
        team_names = {side: team_names[side] or prior_fixture.get(side) for side in team_names}
    timeline.sort(key=lambda x: timestamp(x["at"]) or datetime.min.replace(tzinfo=timezone.utc))
    has_evidence = bool(match) or any(case_data.values())
    status = ("CON CIERRE" if any(x.get("settled_at") for x in entries) else
              "SIN CIERRE EN EL CORTE" if has_evidence else "SIN EVIDENCIA DEL FIXTURE")
    return {"status": status,
            "fixture_id": fixture_id, "teams": team_names, "contracts": summaries,
            "missing_tables": missing, "sample_limit_per_table": CASE_LIMIT,
            "evidence_counts": {table: len(v) for table, v in case_data.items() if isinstance(v, list)},
            "timeline": timeline, "links_scope": "Aplicación verificable mediante análisis, llamada, digest de decisión y SHA del expediente."}, case_data


def findings(report, source):
    result = []
    db = report["database"]
    m = db["metrics"]
    def add(key, title, grade, files, proof):
        result.append({"id": key, "title": title, "grade": grade, "files": files, "evidence": proof})
    def read(relative):
        path = source / relative
        try:
            return path.read_text(encoding="utf-8", errors="replace") if not path.is_symlink() else ""
        except OSError:
            return ""
    cohorts = m.get("cohorts", {})
    if cohorts.get("other_rows") or cohorts.get("unknown_rows"):
        add("VERSIONES", "El ledger contiene más de una procedencia de versión", "CONTEO DEL CORTE",
            ["elite_next/evaluation_v32.py"], cohorts)
    labs = db.get("sidecars", {})
    observer_status = m.get("observer_comparison", {})
    demo_disabled = observer_status.get("recovery_status") == "DISABLED_DEMO_OR_NOT_CONFIGURED"
    if labs.get("historical") or any(x.get("error") or not (x.get("exists") or demo_disabled)
                                    for x in labs.get("databases", {}).values()):
        add("OBSERVADORES", "Comprueba el origen de los datos de investigación", "ARCHIVOS Y CUENTAS",
            ["elite_next/recovery_runtime_v31.py", "elite_next/temporal_runtime_v32.py"],
            {n: {"exists": d.get("exists"), "scope": d.get("scope"), "error": d.get("error"),
                 "source_binding": as_dict(d.get("metrics")).get("source_binding")}
             for n, d in labs.get("databases", {}).items()} | {"históricos excluidos": list(labs.get("historical", {}))})
    if report["runtime"].get("attribution") not in {"MODE_VERSION_MATCH", "LECTURA LOCAL DESACTIVADA"}:
        add("PROCESO", "Runtime local sin identidad de versión y modo confirmada", "ALCANCE DE LA MEDICIÓN",
            ["elite_next/app.py"], report["runtime"].get("attribution"))
    analyses = m.get("analytical_evidence", {})
    mixed = analyses.get("openai_display_and_review_state", {}).get("STALE_REVIEW/REJECTED_EVIDENCE")
    if mixed:
        add("IA_ESTADO", "El corte incluye rechazos de evidencia bajo el alias histórico de revisión obsoleta", "DECISIONES DECODIFICADAS",
            ["elite_next/openai_review.py", "elite_next/engine.py"], {"rows_in_current_sample": mixed})
    engine = read("elite_next/engine.py")
    brain_position = engine.find("desks=brains_evaluate(")
    market_position = engine.find("market_assessment=assess_candidates(")
    if 0 <= brain_position < market_position:
        add("SELECCION_LINEA", "La referencia se coteja con la cuota y las líneas de CÓRNERS se evalúan en paralelo", "ORDEN ESTÁTICO Y CONTRATOS DEL CORTE",
            ["elite_next/engine.py", "elite_next/market_assessment.py"],
            {"entrypoint": "EliteEngine.analyze_fixture", "comparison": "assess_candidates recibe los contratos ya calculados",
             "lookup_at_freeze": as_dict(m.get("decision_events_v3")).get("market_lookup_at_freeze")})
    if "'probability_effect':'NONE'" in read("elite_next/temporal_v32.py") and "=ft_match_context(" in engine:
        add("FT_CONTEXTO", "El comparador bilateral FT aporta evidencia a Master", "RUTA ESTÁTICA Y DECISIONES DECODIFICADAS",
            ["elite_next/engine.py", "elite_next/temporal_v32.py", "elite_next/brains.py"],
            {"function": "ft_match_context", "scope": "La reevaluación selectiva condiciona admisión. La proyección táctica permanece en SHADOW.",
             "effects_in_current_sample": analyses.get("ft_probability_effect")})
    if "if brain in ('GOLES','FT'):" in read("elite_next/temporal_runtime_v32.py"):
        add("CORNERS_OBSERVADOR", "El observador temporal filtra los contratos CÓRNERS", "FILTRO EN EL CÓDIGO",
            ["elite_next/temporal_runtime_v32.py", "elite_next/models.py"],
            {"function": "cycle", "capture_brains": ["GOLES", "FT"],
             "recent_windows_in_current_analyses": analyses.get("corners_recent_window")})
    if "verified_review_dossier" in engine and "current_review_for_digest" in engine:
        add("IA_VIGENCIA", "Master vincula cada revisión vigente con el expediente recibido", "REGLA ESTÁTICA Y ESTADOS DEL CORTE",
            ["elite_next/engine.py", "elite_next/openai_review.py"],
            {"function": "current_review_for_digest", "maximum_age_seconds": 180,
             "states_at_freeze": as_dict(m.get("decision_events_v3")).get("openai_status_at_freeze"),
             "note": "La causa se consulta en review_state y el expediente exacto en decision_trace."})
    if m.get("settlement_reproduction", {}).get("DISCREPA"):
        add("LIQUIDACION", "Hay cierres que discrepan al aplicar el contrato congelado", "RECONSTRUCCIÓN ARITMÉTICA",
            ["elite_next/event_ledger.py", "elite_next/final_queue.py"], m["settlement_reproduction"])
    if m.get("raw_observation_sizes", {}).get("odds/live", {}).get("bytes"):
        add("ARCHIVO_CUOTAS", "Carga cruda de cuotas en SQLite", "BYTES DE PAYLOAD EN EL CORTE",
            ["elite_next/provider.py", "elite_next/storage.py"], m["raw_observation_sizes"]["odds/live"])
    training_files = ["tools/train_probabilistic.py", "elite_next/models.py"]
    if "'laboratorio'" in read(training_files[0]) and "context.get('model_artifact_path') is not None" in read(training_files[1]):
        add("ARTEFACTOS", "El entrenamiento manual escribe en el laboratorio y requiere carga explícita",
            "RUTAS Y LLAMADAS ESTÁTICAS", training_files,
            {"reference_exists":(source / "models/probabilistic_model.json").is_file()})
    return result


def chronological_audit(conn, release):
    from tools.learning_validation_r55 import _chronological_validation, _extract_events

    scored, ledger = _extract_events(conn)
    cohorts = defaultdict(list)
    for row in scored:
        if row.get("engine_version") == release:
            key = (row["brain"], row["event_type"], row["horizon"], row["model_version"])
            cohorts[key].append(row)
    return {
        "release": release, "eligible_rows": sum(map(len, cohorts.values())),
        "input_ledger_all_versions": ledger, "promotes_model": False,
        "by_contract_and_model": [
            {"brain": k[0], "event": k[1], "horizon": k[2], "model_version": k[3],
             "rows": len(values), **_chronological_validation(values)}
            for k, values in sorted(cohorts.items(), key=lambda item: tuple(str(x) for x in item[0]))
        ],
    }
