#!/usr/bin/env python3
"""R5.5 read-only learning, calibration and causal-evidence audit.

This tool does not train or promote production models. It reads the live
SQLite ledger and optional temporal shadow database in query-only mode,
calculates fixture-weighted metrics, and writes reports outside SQLite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sqlite3
import statistics
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.2.7-R5-LEARNING-VALIDATION-SHADOW"
REPORT_SCHEMA = "JHONNY_ELITE_R55_LEARNING_VALIDATION_V1"
VALID_BRAINS = {"GOLES", "FT", "CORNERS"}
VALID_EVENTS = {"GOALS_OVER", "NO_MORE_GOALS", "CORNERS_OVER"}
EPS = 1e-12


def _json(value, default=None):
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return default if default is not None else {}
    try:
        result = json.loads(value)
        return result if isinstance(result, dict) else (default if default is not None else {})
    except (ValueError, TypeError):
        return default if default is not None else {}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _ts(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _open_readonly(path: Path):
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=8.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def _tables(conn):
    return {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def _columns(conn, table):
    safe = table.replace('"', '""')
    return {row[1] for row in conn.execute('PRAGMA table_info("' + safe + '")')}


def _table_count(conn, table):
    safe = table.replace('"', '""')
    return int(conn.execute('SELECT COUNT(*) FROM "' + safe + '"').fetchone()[0])


def _metric_values(rows):
    if not rows:
        return None
    by_fixture = defaultdict(list)
    for row in rows:
        by_fixture[str(row["fixture_id"])].append(row)
    weights = [(row, 1.0 / len(by_fixture[str(row["fixture_id"])])) for row in rows]
    total_w = sum(weight for _, weight in weights)
    brier = sum(weight * (row["p"] - row["y"]) ** 2 for row, weight in weights) / total_w
    logloss = sum(weight * -(row["y"] * math.log(max(EPS, min(1-EPS, row["p"])))
                         + (1-row["y"]) * math.log(max(EPS, min(1-EPS, 1-row["p"]))))
                  for row, weight in weights) / total_w
    observed = sum(weight * row["y"] for row, weight in weights) / total_w
    predicted = sum(weight * row["p"] for row, weight in weights) / total_w
    bins = []
    ece = 0.0
    for idx in range(10):
        low, high = idx / 10.0, (idx + 1) / 10.0
        part = [(r, w) for r, w in weights if low <= r["p"] < high or (idx == 9 and r["p"] == 1.0)]
        if not part:
            continue
        sw = sum(w for _, w in part)
        mp = sum(w * r["p"] for r, w in part) / sw
        oy = sum(w * r["y"] for r, w in part) / sw
        ece += (sw / total_w) * abs(mp - oy)
        bins.append({"range": [round(low, 1), round(high, 1)], "rows": len(part),
                     "fixtures": len({str(r["fixture_id"]) for r, _ in part}),
                     "mean_probability": round(mp, 6), "observed_rate": round(oy, 6)})
    return {"rows": len(rows), "unique_fixtures": len(by_fixture),
            "hit_rate": round(sum(weight * row["y"] for row, weight in weights) / total_w, 6),
            "mean_probability": round(predicted, 6), "observed_rate": round(observed, 6),
            "brier": round(brier, 6), "log_loss": round(logloss, 6),
            "expected_calibration_error_10_bins": round(ece, 6), "calibration_bins": bins}


def _cluster_bootstrap(rows, reps=500, seed=5501):
    fixtures = defaultdict(list)
    for row in rows:
        fixtures[str(row["fixture_id"])].append(row)
    keys = sorted(fixtures)
    if len(keys) < 5:
        return {"status": "INSUFFICIENT_FIXTURES", "clusters": len(keys), "replicates": 0}
    rng = random.Random(seed)
    briers, losses = [], []
    for _ in range(reps):
        sample = [rng.choice(keys) for _ in keys]
        picked = []
        for key in sample:
            picked.extend(fixtures[key])
        result = _metric_values(picked)
        if result:
            briers.append(result["brier"])
            losses.append(result["log_loss"])
    def interval(values):
        values = sorted(values)
        if not values:
            return None
        return [round(values[int(.025 * (len(values)-1))], 6),
                round(values[int(.975 * (len(values)-1))], 6)]
    return {"status": "ESTIMATED_CLUSTER_BOOTSTRAP", "clusters": len(keys),
            "replicates": len(briers), "brier_95": interval(briers),
            "log_loss_95": interval(losses),
            "note": "Descriptive uncertainty interval; not a promotion gate by itself."}


def _extract_events(conn):
    tables = _tables(conn)
    if "decision_event_v3" not in tables:
        return [], {"reason": "DECISION_EVENT_LEDGER_MISSING", "excluded": {}}
    required = {"fixture_id", "brain", "event_type", "entry_at", "entry_json", "status", "outcome_json", "settled_at"}
    if not required.issubset(_columns(conn, "decision_event_v3")):
        return [], {"reason": "DECISION_EVENT_SCHEMA_INCOMPLETE", "excluded": {}}
    selected = ",".join('"' + x + '"' for x in sorted(required | ({"id", "event_key", "horizon"} & _columns(conn, "decision_event_v3"))))
    raw_rows = conn.execute('SELECT ' + selected + ' FROM decision_event_v3 ORDER BY entry_at').fetchall()
    accepted, excluded = [], Counter()
    for raw in raw_rows:
        row = dict(raw)
        entry = _json(row.get("entry_json"))
        outcome = _json(row.get("outcome_json"))
        brain = str(row.get("brain") or "").upper()
        event_type = str(row.get("event_type") or "")
        status = str(row.get("status") or "").upper()
        entry_at = _ts(row.get("entry_at"))
        settled_at = _ts(row.get("settled_at"))
        verified_at = _ts(outcome.get("verified_at"))
        p = entry.get("probability")
        reasons = []
        if brain not in VALID_BRAINS or event_type not in VALID_EVENTS:
            reasons.append("UNSUPPORTED_BRAIN_OR_EVENT")
        expected = {"GOLES": "GOALS_OVER", "FT": "NO_MORE_GOALS", "CORNERS": "CORNERS_OVER"}.get(brain)
        if expected and event_type != expected:
            reasons.append("BRAIN_EVENT_MISMATCH")
        if status not in ("WON", "LOST") or str(outcome.get("status", "")).upper() != status:
            reasons.append("UNRESOLVED_OR_INCONSISTENT_SETTLEMENT")
        if not entry_at or not settled_at or not verified_at or settled_at <= entry_at or verified_at <= entry_at:
            reasons.append("SETTLEMENT_NOT_PROVEN_AFTER_ENTRY")
        if not _number(p) or not 0.0 <= float(p) <= 1.0:
            reasons.append("PROBABILITY_MISSING_OR_INVALID")
        fixture = entry.get("fixture") if isinstance(entry.get("fixture"), dict) else {}
        if fixture.get("demo") is True or str(entry.get("mode", "")).upper() == "DEMO":
            reasons.append("DEMO_RECORD")
        data_at = _ts(entry.get("data_observed_at"))
        if data_at and entry_at and data_at > entry_at:
            reasons.append("FEATURES_AFTER_DECISION")
        if not outcome.get("source"):
            reasons.append("SETTLEMENT_SOURCE_MISSING")
        if reasons:
            excluded.update(reasons)
            continue
        accepted.append({
            "id": row.get("id"), "event_key": row.get("event_key"),
            "fixture_id": str(row["fixture_id"]), "brain": brain, "event_type": event_type,
            "horizon": row.get("horizon") or (entry.get("event_contract") or {}).get("horizon"),
            "entry_at": row["entry_at"], "settled_at": row["settled_at"],
            "minute": entry.get("entry_minute"), "selection": entry.get("selection"),
            "line": entry.get("line"), "p": float(p), "y": 1 if status == "WON" else 0,
            "status": status, "model_version": entry.get("model_version") or (entry.get("forecast") or {}).get("model_version") or entry.get("engine_version"),
            "engine_version": entry.get("engine_version"), "model_status": entry.get("model_status"),
            "openai_status": entry.get("openai_status_at_freeze"), "quality": entry.get("quality") or {},
            "clock": entry.get("clock") or {}, "evidence": entry.get("evidence") or {},
            "threat": entry.get("threat") or {}, "forecast": entry.get("forecast") or {},
            "outcome_source": outcome.get("source"),
        })
    return accepted, {"raw_rows": len(raw_rows), "accepted_rows": len(accepted), "excluded": dict(excluded)}


def _chronological_validation(rows, minimum_test_fixtures=20, minimum_calibration_fixtures=10):
    fixtures = defaultdict(list)
    for row in rows:
        fixtures[row["fixture_id"]].append(row)
    ordered = sorted(fixtures, key=lambda key: (min(_ts(r["entry_at"]) for r in fixtures[key]), key))
    if len(ordered) < 10:
        return {"status": "INSUFFICIENT_FIXTURES", "unique_fixtures": len(ordered),
                "minimum_test_fixtures": minimum_test_fixtures,
                "minimum_calibration_fixtures": minimum_calibration_fixtures}
    n = len(ordered)
    train_n = max(1, int(n * .60))
    cal_n = max(1, int(n * .20))
    if train_n + cal_n >= n:
        train_n, cal_n = n - 2, 1
    groups = {"train": ordered[:train_n], "calibration": ordered[train_n:train_n+cal_n],
              "test": ordered[train_n+cal_n:]}
    parts = {k: [r for fid in ids for r in fixtures[fid]] for k, ids in groups.items()}
    purged = {}
    for earlier, later in (("train", "calibration"), ("calibration", "test")):
        boundary = min(_ts(r["entry_at"]) for r in parts[later])
        kept = [r for r in parts[earlier] if _ts(r["settled_at"]) < boundary]
        purged[earlier] = len(parts[earlier]) - len(kept)
        parts[earlier] = kept
    train_fixtures = len({r["fixture_id"] for r in parts["train"]})
    cal_fixtures = len({r["fixture_id"] for r in parts["calibration"]})
    test_fixtures = len({r["fixture_id"] for r in parts["test"]})
    if not parts["train"] or not parts["test"]:
        return {"status": "LABEL_PURGE_LEFT_EMPTY_PARTITION", "purged_rows": purged,
                "train_fixtures": train_fixtures, "calibration_fixtures": cal_fixtures,
                "test_fixtures": test_fixtures}
    prevalence = sum(r["y"] for r in parts["train"]) / len(parts["train"])
    test = parts["test"]
    constant = [{**r, "p": prevalence} for r in test]
    model_metrics = _metric_values(test)
    baseline_metrics = _metric_values(constant)
    enough = test_fixtures >= minimum_test_fixtures and cal_fixtures >= minimum_calibration_fixtures
    beats = bool(enough and model_metrics and baseline_metrics
                 and model_metrics["brier"] < baseline_metrics["brier"]
                 and model_metrics["log_loss"] < baseline_metrics["log_loss"])
    return {"status": "EVALUATED" if enough else "INSUFFICIENT_FIXTURE_SUPPORT",
            "strategy": "CHRONOLOGICAL_FIXTURE_DISJOINT_WITH_LABEL_PURGE",
            "train_fixtures": train_fixtures, "calibration_fixtures": cal_fixtures,
            "test_fixtures": test_fixtures, "purged_rows": purged,
            "train_prevalence_baseline": round(prevalence, 6),
            "model_test": model_metrics, "constant_baseline_test": baseline_metrics,
            "beats_baseline_on_both": beats,
            "promotion_allowed": False,
            "note": "A descriptive validation gate only. R5.5 never promotes or replaces a production model."}


def _failure_associations(rows):
    counters = {brain: Counter() for brain in VALID_BRAINS}
    totals = Counter()
    for row in rows:
        if row["y"] != 0:
            continue
        brain = row["brain"]
        totals[brain] += 1
        q, clock, ev = row["quality"], row["clock"], row["evidence"]
        if clock.get("usable") is False or clock.get("valid") is False or clock.get("problems"):
            counters[brain]["CLOCK_OR_PHASE_WARNING_PRESENT"] += 1
        if ev.get("temporal_window_verified") is False or ev.get("two_windows_verified") is False or ev.get("distinct_windows") is False:
            counters[brain]["TEMPORAL_EVIDENCE_WARNING_PRESENT"] += 1
        if str(q.get("state", "")).upper() in ("LOW", "INSUFFICIENT", "STALE", "CONFLICTED"):
            counters[brain]["LOW_OR_CONFLICTED_QUALITY_LABEL"] += 1
        if row.get("model_status") and "VALIDATED" not in str(row["model_status"]).upper():
            counters[brain]["MODEL_NOT_VALIDATED_AT_ENTRY"] += 1
        if row["p"] >= .75:
            counters[brain]["HIGH_PROBABILITY_LOSS_P_GE_0_75"] += 1
        if row.get("openai_status") in (None, "", "NOT_CALLED", "STALE", "ERROR"):
            counters[brain]["NO_CURRENT_OPENAI_REVIEW_OR_STATUS"] += 1
    return {brain: {"resolved_losses": totals[brain], "associated_flags": dict(counters[brain]),
                    "interpretation": "Associations for investigation, not proven causes."}
            for brain in sorted(VALID_BRAINS)}


def _openai_summary(conn, tables):
    result = {"attempts": 0, "attempt_outcomes": {}, "collaboration_events": 0,
              "phases": {}, "stale_reviews": 0, "changed_decision_events": 0,
              "changed_candidate_events": 0, "causal_accuracy_claim": False}
    if "ai_attempt" in tables:
        cols = _columns(conn, "ai_attempt")
        if {"outcome"}.issubset(cols):
            rows = conn.execute("SELECT outcome, COUNT(*) FROM ai_attempt GROUP BY outcome").fetchall()
            result["attempt_outcomes"] = {str(r[0]): int(r[1]) for r in rows}
            result["attempts"] = sum(result["attempt_outcomes"].values())
    if "ai_collaboration" in tables:
        cols = _columns(conn, "ai_collaboration")
        wanted = [x for x in ("phase", "details_json") if x in cols]
        if wanted:
            rows = conn.execute("SELECT " + ",".join(wanted) + " FROM ai_collaboration").fetchall()
            phases, stale, changed_decision, changed_candidate = Counter(), 0, 0, 0
            for row in rows:
                item = dict(row)
                phase = str(item.get("phase") or "UNKNOWN")
                phases[phase] += 1
                detail = _json(item.get("details_json"))
                stale += int(phase == "STALE_REVIEW" or detail.get("stale") is True or detail.get("snapshot_current") is False)
                changed_decision += int(detail.get("changed_decision") is True or detail.get("changed_official_status") is True)
                changed_candidate += int(detail.get("changed_candidate_stage") is True or detail.get("changed_candidate_review_state") is True)
            result.update(collaboration_events=len(rows), phases=dict(phases), stale_reviews=stale,
                          changed_decision_events=changed_decision, changed_candidate_events=changed_candidate)
    result["interpretation"] = "Process telemetry only. No causal uplift is inferred from these counts."
    return result


def _find_temporal_db():
    db = (ROOT / "data" / "next_live.sqlite").resolve()
    token = hashlib.sha256(str(db).encode("utf-8")).hexdigest()[:20]
    from elite_next.recovery_runtime_v31 import folder_for
    side = folder_for(db) / "temporal_v32.sqlite"
    legacy_side = Path.home() / "JHONNY_ELITE_NEXT31_SHADOW" / token / "temporal_v32.sqlite"
    for candidate in (side, legacy_side):
        if candidate.is_file():
            return candidate
    candidates = list((ROOT / "data").rglob("temporal_v32.sqlite")) if (ROOT / "data").exists() else []
    candidates = [p for p in candidates if p.is_file()]
    return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None


def _model_artifact_status():
    result = {}
    paths = {
        "production": ROOT / "models" / "probabilistic_model.json",
        "shadow_r53": ROOT / "models" / "shadow_r53" / "probabilistic_model.json",
        "calibration_r53_report": ROOT / "reports" / "calibration_r53" / "INFORME_CALIBRACION_R53.json",
    }
    for name, path in paths.items():
        if not path.is_file():
            result[name] = {"exists": False}
            continue
        try:
            raw = path.read_bytes()
            doc = _json(raw.decode("utf-8"))
            result[name] = {"exists": True, "bytes": len(raw),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                            "artifact_id": doc.get("artifact_id"),
                            "status": doc.get("status"),
                            "version": doc.get("version") or doc.get("schema"),
                            "heads": sorted((doc.get("heads") or {}).keys()),
                            "production_effect": "NONE" if name != "production" else "READ_ONLY_INSPECTION"}
        except (OSError, UnicodeDecodeError, ValueError, TypeError):
            result[name] = {"exists": True, "status": "UNREADABLE"}
    return result


def _paired_temporal(conn):
    tables = _tables(conn)
    result = {"status": "TEMPORAL_DATABASE_NOT_FOUND", "horizons": {},
              "corners_captures": 0, "ft_captures": 0}
    if not {"captures", "labels", "seals"}.issubset(tables):
        result["status"] = "TEMPORAL_SCHEMA_INCOMPLETE"
        return result
    cols = _columns(conn, "captures")
    if not {"entry_id", "fixture_id", "brain", "hypothesis_json", "eligible"}.issubset(cols):
        result["status"] = "TEMPORAL_CAPTURE_SCHEMA_INCOMPLETE"
        return result
    rows = conn.execute("""SELECT c.entry_id,c.fixture_id,c.brain,c.hypothesis_json,l.payload
        FROM captures c JOIN seals s ON s.entry_id=c.entry_id
        JOIN labels l ON l.id=(SELECT MAX(l2.id) FROM labels l2 WHERE l2.entry_id=c.entry_id)
        WHERE c.eligible=1 ORDER BY c.entry_id""").fetchall()
    caps = conn.execute("SELECT brain,COUNT(*) FROM captures WHERE eligible=1 GROUP BY brain").fetchall()
    cap_counts = {str(r[0]): int(r[1]) for r in caps}
    result["ft_captures"] = cap_counts.get("FT", 0)
    result["corners_captures"] = cap_counts.get("CORNERS", 0)
    for horizon in ("5", "10", "15"):
        per_fixture = defaultdict(list)
        rows_used = 0
        for raw in rows:
            if raw["brain"] != "GOLES":
                continue
            hypothesis = _json(raw["hypothesis_json"])
            label = _json(raw["payload"])
            timing = label.get("timing") or {}
            y = (timing.get("horizons") or {}).get(horizon)
            pred = (hypothesis.get("horizons") or {}).get(horizon) or {}
            p_ref, p_ch = pred.get("p_reference"), pred.get("p_xg_challenger")
            if type(y) is not bool or not _number(p_ref) or not _number(p_ch):
                continue
            if not (0 <= p_ref <= 1 and 0 <= p_ch <= 1):
                continue
            yv = int(y)
            per_fixture[str(raw["fixture_id"])].append({
                "reference": (float(p_ref) - yv) ** 2,
                "challenger": (float(p_ch) - yv) ** 2})
            rows_used += 1
        fixture_diffs, ref_scores, ch_scores = [], [], []
        for fid, values in per_fixture.items():
            ref = statistics.mean(v["reference"] for v in values)
            ch = statistics.mean(v["challenger"] for v in values)
            ref_scores.append(ref); ch_scores.append(ch); fixture_diffs.append(ch - ref)
        n = len(fixture_diffs)
        ci = None
        if n >= 5:
            rng = random.Random(5500 + int(horizon))
            boots = []
            for _ in range(1000):
                sample = [rng.choice(fixture_diffs) for _ in fixture_diffs]
                boots.append(statistics.mean(sample))
            boots.sort()
            ci = [round(boots[int(.025*(len(boots)-1))], 6),
                  round(boots[int(.975*(len(boots)-1))], 6)]
        enough = n >= 30
        lower_better = bool(enough and ci and ci[1] < 0)
        result["horizons"][horizon] = {
            "paired_rows": rows_used, "unique_fixtures": n,
            "reference_brier_fixture_weighted": round(statistics.mean(ref_scores), 6) if n else None,
            "challenger_brier_fixture_weighted": round(statistics.mean(ch_scores), 6) if n else None,
            "challenger_minus_reference_brier": round(statistics.mean(fixture_diffs), 6) if n else None,
            "difference_cluster_bootstrap_95": ci,
            "support_sufficient": enough,
            "evidence_of_improvement": lower_better,
            "promotion_allowed": False}
    result["status"] = "EVALUATED" if rows else "NO_PAIRED_TEMPORAL_LABELS"
    result["note"] = "Paired same-fixture Brier comparison. Small cohorts remain exploratory; no production promotion."
    return result


def _error_summary(conn, tables):
    if "event_log" not in tables:
        return {"status": "EVENT_LOG_MISSING"}
    cols = _columns(conn, "event_log")
    if not {"code", "created_at"}.issubset(cols):
        return {"status": "EVENT_LOG_SCHEMA_INCOMPLETE"}
    rows = conn.execute("SELECT code,COUNT(*) AS n FROM event_log GROUP BY code ORDER BY n DESC LIMIT 20").fetchall()
    return {"status": "READ", "top_codes": {str(r[0]): int(r[1]) for r in rows}}


def _write_atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _recommendations(report):
    items = []
    for brain, metric in report.get("by_brain", {}).items():
        if metric.get("unique_fixtures", 0) < 20:
            items.append({"priority": "HIGH", "component": brain,
                          "recommendation": "CONTINUE_PROSPECTIVE_SHADOW_COLLECTION",
                          "evidence": "Fewer than 20 unique settled fixtures; do not recalibrate from this sample."})
        if metric.get("high_probability_losses", 0) > 0:
            items.append({"priority": "HIGH", "component": brain,
                          "recommendation": "REVIEW_OVERCONFIDENT_LOSSES",
                          "evidence": str(metric["high_probability_losses"]) + " losses with entry probability >= 0.75."})
    temporal = report.get("temporal_shadow") or {}
    if temporal.get("corners_captures", 0) == 0:
        items.append({"priority": "HIGH", "component": "CORNERS_TEMPORAL",
                      "recommendation": "ADD_OR_VERIFY_CORNER_TEMPORAL_OBSERVER",
                      "evidence": "No eligible CORNERS captures in the temporal observer database."})
    if temporal.get("ft_captures", 0) == 0:
        items.append({"priority": "MEDIUM", "component": "FT_TEMPORAL",
                      "recommendation": "VERIFY_FT_TEMPORAL_CAPTURE_COVERAGE",
                      "evidence": "No eligible FT captures in the temporal observer database."})
    openai = report.get("openai_master") or {}
    if openai.get("stale_reviews", 0) > 0:
        items.append({"priority": "HIGH", "component": "OPENAI_MASTER",
                      "recommendation": "REVIEW_STALE_REVIEW_CAUSES",
                      "evidence": str(openai["stale_reviews"]) + " stale review indicators."})
    if not items:
        items.append({"priority": "LOW", "component": "SYSTEM",
                      "recommendation": "CONTINUE_PROSPECTIVE_VALIDATION",
                      "evidence": "No high-priority recommendation was triggered by the available records."})
    return items


def _markdown(report):
    lines = [
        "# JHONNY ELITE R5.5 - Aprendizaje y validacion", "",
        "- Version: `" + VERSION + "`",
        "- Generado UTC: `" + report["generated_at"] + "`",
        "- Estado: **" + report["status"] + "**",
        "- Base modificada: **NO**",
        "- Modelos de produccion modificados: **NO**",
        "- Llamadas API-Football/OpenAI: **0**", "",
        "## Integridad y cobertura", "",
        "- SQLite: `" + str(report.get("database", {}).get("quick_check", "NOT_RUN")) + "`",
        "- Eventos validos: " + str(report.get("ledger", {}).get("accepted_rows", 0)),
        "- Eventos excluidos: " + str(report.get("ledger", {}).get("raw_rows", 0) - report.get("ledger", {}).get("accepted_rows", 0)), "",
        "## Rendimiento por cerebro", "",
        "| Cerebro | Filas | Partidos | Hit rate | Brier | LogLoss | ECE |",
        "|---|---:|---:|---:|---:|---:|---:|"
    ]
    for brain, metric in sorted(report.get("by_brain", {}).items()):
        lines.append("| {b} | {r} | {f} | {h} | {br} | {ll} | {ece} |".format(
            b=brain, r=metric.get("rows"), f=metric.get("unique_fixtures"),
            h=metric.get("hit_rate"), br=metric.get("brier"),
            ll=metric.get("log_loss"), ece=metric.get("expected_calibration_error_10_bins")))
    lines += ["", "## Validacion cronologica fuera de muestra", ""]
    for brain, result in sorted(report.get("chronological", {}).items()):
        lines.append("### " + brain)
        lines.append("- Estado: `" + str(result.get("status")) + "`")
        lines.append("- Partidos train/calibration/test: {}/{}/{}".format(
            result.get("train_fixtures"), result.get("calibration_fixtures"), result.get("test_fixtures")))
        lines.append("- Supera baseline en Brier y LogLoss: **{}**".format(result.get("beats_baseline_on_both")))
        lines.append("- Promocion permitida: **NO**")
        lines.append("")
    lines += ["## Comparacion temporal pareada", ""]
    temporal = report.get("temporal_shadow") or {}
    lines.append("- Estado: `" + str(temporal.get("status")) + "`")
    for horizon, metric in sorted((temporal.get("horizons") or {}).items()):
        lines.append("- {h} min: {n} partidos; Brier referencia={r}; challenger={c}; mejora demostrada={m}".format(
            h=horizon, n=metric.get("unique_fixtures"), r=metric.get("reference_brier_fixture_weighted"),
            c=metric.get("challenger_brier_fixture_weighted"), m=metric.get("evidence_of_improvement")))
    lines += ["", "## OpenAI-Master", "",
              "```json", json.dumps(report.get("openai_master", {}), ensure_ascii=False, indent=2), "```", "",
              "La actividad de OpenAI se informa como telemetria. No se atribuye mejora predictiva sin comparacion pareada valida.", "",
              "## Asociaciones observadas en fallos", "", "```json",
              json.dumps(report.get("failure_associations", {}), ensure_ascii=False, indent=2), "```", "",
              "## Recomendaciones", ""]
    for item in report.get("recommendations", []):
        lines.append("- **[{p}] {c}: {r}** - {e}".format(p=item["priority"], c=item["component"],
                                                          r=item["recommendation"], e=item["evidence"]))
    lines += ["", "## Limites", "",
              "- Los resultados historicos no prueban causalidad.",
              "- Los registros repetidos de un mismo partido se ponderan por fixture.",
              "- Una particion cronologica pequeña no basta para certificar un modelo.",
              "- R5.5 no modifica probabilidades, umbrales, modelos productivos ni autoridad de MasterDecisionAI.",
              "- El sistema no se entrena ni se auto-promueve con este informe.", ""]
    return "\n".join(lines)


def run(db_path=None, reports_dir=None):
    db_path = Path(db_path or (ROOT / "data" / "next_live.sqlite")).resolve()
    reports_dir = Path(reports_dir or (ROOT / "reports" / "learning_r55")).resolve()
    report = {"schema": REPORT_SCHEMA, "version": VERSION,
              "generated_at": datetime.now(timezone.utc).isoformat(), "status": "NOT_RUN",
              "database": {"name": db_path.name, "exists": db_path.is_file(), "quick_check": "NOT_RUN"},
              "ledger": {}, "by_brain": {}, "chronological": {}, "temporal_shadow": {},
              "openai_master": {}, "failure_associations": {}, "recommendations": [],
              "database_modified": False, "production_models_modified": False,
              "official_signals_modified": False, "api_calls": 0, "openai_calls": 0}
    if not db_path.is_file():
        report["status"] = "DATABASE_NOT_FOUND"
    else:
        with _open_readonly(db_path) as conn:
            tables = _tables(conn)
            quick = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
            report["database"].update(quick_check=quick, tables=len(tables),
                                      row_counts={t: _table_count(conn, t) for t in sorted(tables)})
            rows, ledger = _extract_events(conn)
            report["ledger"] = ledger
            for brain in sorted(VALID_BRAINS):
                subset = [r for r in rows if r["brain"] == brain]
                metric = _metric_values(subset) or {"rows": 0, "unique_fixtures": 0}
                metric["high_probability_losses"] = sum(1 for r in subset if r["y"] == 0 and r["p"] >= .75)
                metric["model_versions"] = dict(Counter(str(r.get("model_version") or "UNKNOWN") for r in subset))
                metric["model_statuses"] = dict(Counter(str(r.get("model_status") or "UNKNOWN") for r in subset))
                report["by_brain"][brain] = metric
                report["chronological"][brain] = _chronological_validation(subset)
            report["failure_associations"] = _failure_associations(rows)
            report["openai_master"] = _openai_summary(conn, tables)
            report["error_summary"] = _error_summary(conn, tables)
            report["prospective_r55_rows"] = sum(1 for r in rows if r.get("engine_version") == VERSION)
        report["model_artifacts"] = _model_artifact_status()
        temporal_path = _find_temporal_db()
        if temporal_path:
            with _open_readonly(temporal_path) as temporal_conn:
                report["temporal_shadow"] = _paired_temporal(temporal_conn)
                report["temporal_shadow"]["database"] = str(temporal_path.relative_to(ROOT))
        else:
            report["temporal_shadow"] = {"status": "TEMPORAL_DATABASE_NOT_FOUND", "horizons": {},
                                          "ft_captures": 0, "corners_captures": 0}
        report["status"] = "READ_ONLY_DIAGNOSTIC_COMPLETE" if report["database"].get("quick_check") == "ok" else "DATABASE_CHECK_WARNING"
    report["recommendations"] = _recommendations(report)
    reports_dir.mkdir(parents=True, exist_ok=True)
    json_path = reports_dir / "INFORME_APRENDIZAJE_R55.json"
    md_path = reports_dir / "INFORME_APRENDIZAJE_R55.md"
    _write_atomic(json_path, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    _write_atomic(md_path, _markdown(report))
    zip_path = reports_dir / "INFORME_APRENDIZAJE_R55.zip"
    temp_zip = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.write(json_path, json_path.name)
        archive.write(md_path, md_path.name)
    os.replace(temp_zip, zip_path)
    return report


def self_test():
    sample = [
        {"fixture_id": "a", "p": .8, "y": 1, "brain": "GOLES", "entry_at": "2026-01-01T00:00:00+00:00", "settled_at": "2026-01-01T01:00:00+00:00"},
        {"fixture_id": "a", "p": .7, "y": 0, "brain": "GOLES", "entry_at": "2026-01-01T00:10:00+00:00", "settled_at": "2026-01-01T01:00:00+00:00"},
        {"fixture_id": "b", "p": .4, "y": 0, "brain": "GOLES", "entry_at": "2026-01-02T00:00:00+00:00", "settled_at": "2026-01-02T01:00:00+00:00"},
        {"fixture_id": "c", "p": .6, "y": 1, "brain": "GOLES", "entry_at": "2026-01-03T00:00:00+00:00", "settled_at": "2026-01-03T01:00:00+00:00"},
    ]
    metric = _metric_values(sample)
    assert metric and metric["unique_fixtures"] == 3
    assert 0 <= metric["brier"] <= 1 and metric["log_loss"] >= 0
    assert _cluster_bootstrap(sample, reps=30)["clusters"] == 3
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "next_live.sqlite")
    parser.add_argument("--reports-dir", type=Path, default=ROOT / "reports" / "learning_r55")
    args = parser.parse_args()
    if not self_test():
        print("R55_SELF_TEST_FAILED")
        return 2
    report = run(args.db, args.reports_dir)
    print(json.dumps({"status": report.get("status"), "database": report.get("database"),
                      "ledger": report.get("ledger"), "prospective_r55_rows": report.get("prospective_r55_rows"),
                      "zip": str((args.reports_dir / "INFORME_APRENDIZAJE_R55.zip"))}, ensure_ascii=False))
    return 0 if report.get("status") in ("READ_ONLY_DIAGNOSTIC_COMPLETE", "DATABASE_CHECK_WARNING") else 2


if __name__ == "__main__":
    raise SystemExit(main())
