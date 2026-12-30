"""Bounded local SLI evidence and safe operator actions on existing bank jobs.

Identifiers correlate observations only; authorization always uses the session and
the existing capabilities. No request bodies, query values or provider responses
are retained here. External monitoring and target-host evidence remain separate.
"""

import asyncio
import contextvars
import datetime as dt
import json
import logging
import math
import os
import sqlite3
import threading
import time
import uuid
from collections import deque
from contextlib import closing
from functools import lru_cache

from fastapi import APIRouter, Request, Response
from pydantic import Field

import controls as ctl
import payments
import shiftbook
import store as s

router = APIRouter()
logger = logging.getLogger(__name__)
request_id = contextvars.ContextVar("bank_request_id", default=None)
MAX_HTTP_SAMPLES = 10000
WINDOW_SECONDS = 86400
_observer_started = s.now()
MAX_PENDING_HTTP = 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS http_samples(
 id INTEGER PRIMARY KEY AUTOINCREMENT,at INTEGER NOT NULL,route TEXT NOT NULL,
 method TEXT NOT NULL,status INTEGER NOT NULL,elapsed_ms REAL NOT NULL,request_id TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS http_samples_at ON http_samples(at);
CREATE TABLE IF NOT EXISTS observation_state(name TEXT PRIMARY KEY,at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS bill_context(
 bill TEXT PRIMARY KEY REFERENCES bills,correlation_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_context(
 audit_id INTEGER PRIMARY KEY REFERENCES audit ON DELETE CASCADE,
 correlation_id TEXT NOT NULL,request_id TEXT);
CREATE INDEX IF NOT EXISTS audit_correlation ON audit_context(correlation_id,audit_id);
CREATE TABLE IF NOT EXISTS check_incidents(
 bill TEXT PRIMARY KEY REFERENCES bills,incident INTEGER NOT NULL REFERENCES incidents);
"""


def link_event(c, audit_id, ref):
    """Best-effort sidecar: a telemetry failure cannot reject a business event."""
    try:
        correlation = request_id.get()
        bill = c.execute("SELECT id FROM bills WHERE id=?", (str(ref),)).fetchone()
        if bill:
            previous = c.execute(
                "SELECT correlation_id FROM bill_context WHERE bill=?", (bill[0],)
            ).fetchone()
            correlation = previous[0] if previous else correlation or uuid.uuid4().hex
            c.execute(
                "INSERT OR IGNORE INTO bill_context VALUES(?,?)", (bill[0], correlation)
            )
        if correlation:
            c.execute(
                "INSERT OR IGNORE INTO audit_context VALUES(?,?,?)",
                (audit_id, correlation, request_id.get()),
            )
    except sqlite3.Error:
        logger.warning("bank audit correlation unavailable")


def record_http(c, route, method, status, elapsed_ms, at, correlation):
    c.execute(
        "INSERT INTO http_samples(at,route,method,status,elapsed_ms,request_id) VALUES(?,?,?,?,?,?)",
        (at, route, method, status, max(0, elapsed_ms), correlation),
    )
    c.execute("DELETE FROM http_samples WHERE at<?", (at - WINDOW_SECONDS,))
    pruned = c.execute(
        "SELECT max(at) FROM http_samples WHERE id<=(SELECT max(id)-? FROM http_samples)",
        (MAX_HTTP_SAMPLES,),
    ).fetchone()[0]
    if pruned is not None:
        c.execute(
            "INSERT INTO observation_state VALUES('last_capacity_prune',?) ON CONFLICT(name) DO UPDATE SET at=max(at,excluded.at)",
            (pruned,),
        )
    c.execute(
        "DELETE FROM http_samples WHERE id<=(SELECT max(id)-? FROM http_samples)",
        (MAX_HTTP_SAMPLES,),
    )


class _HttpBuffer:
    """Queue only sanitized observations, never bank requests or operations."""

    def __init__(self, home):
        self.path = home / "bank.db"
        self.pending = deque()
        self.lock = threading.Lock()
        self.writer = threading.Lock()
        self.last_drop = None

    def add(self, sample):
        with self.lock:
            if len(self.pending) < MAX_PENDING_HTTP:
                self.pending.append(sample)
            else:
                self.last_drop = s.now()
                logger.warning("bank HTTP observation buffer full")
        self.flush()

    def state(self):
        with self.lock:
            return len(self.pending), self.last_drop

    def flush(self, timeout=0.005):
        # Concurrent requests can append while one writer commits the batch.
        if not self.writer.acquire(blocking=timeout >= 1):
            return
        try:
            with self.lock:
                batch = tuple(self.pending)
            if not batch:
                return
            try:
                with closing(sqlite3.connect(self.path, timeout=timeout)) as c, c:
                    for sample in batch:
                        record_http(c, *sample)
            except sqlite3.Error as exc:
                if (getattr(exc, "sqlite_errorcode", 0) or 0) & 255 in (
                    sqlite3.SQLITE_BUSY,
                    sqlite3.SQLITE_LOCKED,
                ):
                    # SQLite has rolled back the whole batch. Retry on the next request or tick.
                    return
                with self.lock:
                    self.last_drop = s.now()
                logger.warning("bank HTTP observation unavailable")
            with self.lock:
                for _ in batch:
                    self.pending.popleft()
        finally:
            self.writer.release()


@lru_cache(maxsize=4)
def _http_buffer(home):
    return _HttpBuffer(home)


def flush_http(timeout=0.005):
    _http_buffer(s.HOME).flush(timeout)


async def observe(req, call_next):
    correlation = uuid.uuid4().hex
    token = request_id.set(correlation)
    started = time.monotonic()
    status = 500
    try:
        response = await call_next(req)
        status = response.status_code
        response.headers["X-Request-ID"] = correlation
        return response
    finally:
        request_id.reset(token)
        # Only matched route templates are persisted. Unknown URLs may contain PII.
        route = getattr(req.scope.get("route"), "path", None)
        if route and route.startswith(("/api/", "/health")):
            elapsed = (time.monotonic() - started) * 1000
            sample = (route, req.method, status, elapsed, s.now(), correlation)
            await asyncio.to_thread(_http_buffer(s.HOME).add, sample)


def percentile(values, percent):
    return (
        sorted(values)[max(0, math.ceil(len(values) * percent / 100) - 1)]
        if values
        else None
    )


def targets():
    defaults = {
        "http_without_5xx_ratio": 0.99,
        "p95_ms": 500,
        "p99_ms": 1000,
        "worker_age_seconds": 180,
        "oldest_job_age_seconds": 900,
    }
    raw = os.getenv("BANK_SLO_TARGETS_JSON")
    status = "provisional_not_accepted"
    if raw:
        try:
            configured = json.loads(raw)
            if (
                not isinstance(configured, dict)
                or not configured
                or set(configured) - set(defaults)
            ):
                raise ValueError()
            if any(
                type(value) not in (int, float)
                or not math.isfinite(value)
                or value <= 0
                for value in configured.values()
            ):
                raise ValueError()
            if configured.get("http_without_5xx_ratio", 1) > 1:
                raise ValueError()
            defaults.update(configured)
            status = "operator_configured_not_a_claim_of_compliance"
        except (ValueError, TypeError):
            status = "invalid_configuration_using_provisional_defaults"
    return dict(
        defaults, status=status, window_seconds=WINDOW_SECONDS, minimum_samples=1000
    )


def monitor_worker(c):
    """One existing alert per outage, refreshed by operators or the worker."""
    at = c.execute("SELECT max(at) FROM heartbeat").fetchone()[0]
    stale = at is None or not 0 <= s.now() - at <= targets()["worker_age_seconds"]
    if stale:
        c.execute(
            "INSERT OR IGNORE INTO alerts(owner,gateway,mode,kind,opened) VALUES('system','worker','local','worker_stale',?)",
            (s.now(),),
        )
    else:
        c.execute(
            "UPDATE alerts SET closed=? WHERE owner='system' AND gateway='worker' AND mode='local' AND kind='worker_stale' AND closed IS NULL",
            (s.now(),),
        )
    return stale


def slo_report(c):
    at = s.now()
    samples = c.execute(
        "SELECT at,status,elapsed_ms FROM http_samples WHERE at BETWEEN ? AND ? ORDER BY at,id",
        (at - WINDOW_SECONDS, at),
    ).fetchall()
    elapsed = [r[2] for r in samples]
    errors = sum(r[1] >= 500 for r in samples)
    oldest = c.execute(
        "SELECT min(b.created) FROM checks j JOIN bills b ON b.id=j.bill WHERE j.due IS NOT NULL"
    ).fetchone()[0]
    heartbeat = c.execute("SELECT max(at) FROM heartbeat").fetchone()[0]
    first = samples[0][0] if samples else None
    success = 1 - errors / len(samples) if samples else None
    pruned = c.execute(
        "SELECT at FROM observation_state WHERE name='last_capacity_prune'"
    ).fetchone()
    truncated = bool(pruned and pruned[0] >= at - WINDOW_SECONDS)
    pending, last_drop = _http_buffer(s.HOME).state()
    gap = last_drop is not None and last_drop >= at - WINDOW_SECONDS
    return {
        "environment": "local_observation",
        "window_start": at - WINDOW_SECONDS,
        "window_end": at,
        "first_sample": first,
        "retention_limit": MAX_HTTP_SAMPLES,
        "requests": len(samples),
        "server_errors": errors,
        "client_errors": sum(400 <= r[1] < 500 for r in samples),
        "http_without_5xx_ratio": success,
        "p95_ms": percentile(elapsed, 95),
        "p99_ms": percentile(elapsed, 99),
        "ratio_semantics": "observed HTTP responses without 5xx; includes 4xx; not payment or business success",
        "oldest_job_age_seconds": max(0, at - oldest) if oldest is not None else None,
        "pending_jobs": c.execute(
            "SELECT count(*) FROM checks WHERE due IS NOT NULL"
        ).fetchone()[0],
        "worker_age_seconds": at - heartbeat if heartbeat is not None else None,
        "window_truncated": truncated,
        "collection_gap_observed": gap,
        "pending_http_samples": pending,
        "process_observation_seconds": max(0, at - _observer_started),
        "sufficient_observation": not truncated
        and not gap
        and not pending
        and at - _observer_started >= WINDOW_SECONDS
        and len(samples) >= 1000
        and at - first >= WINDOW_SECONDS * 0.95,
        "collection_limits": "best-effort local observations; volatile buffer can overflow or be lost on shutdown; no external uptime evidence",
        "targets": targets(),
        "gateway_metrics": ctl.rows(
            c,
            "SELECT * FROM gateway_metrics WHERE hour>=? ORDER BY hour,gateway,mode",
            (at - WINDOW_SECONDS) // 3600,
        ),
        "worker_alerts": ctl.rows(
            c,
            "SELECT id,opened,closed FROM alerts WHERE kind='worker_stale' ORDER BY id DESC LIMIT 20",
        ),
        "external_scrape_verified": False,
    }


@router.get("/api/operations/slo")
def report_slo(req: Request):
    with s.db(True) as c:
        ctl.require(c, s.user(c, req), "ops")
        monitor_worker(c)
        return slo_report(c)


@router.get("/api/operations/metrics")
def export_metrics(req: Request):
    report = report_slo(req)
    metrics = {
        "requests": "requests",
        "server_errors": "server_errors",
        "latency_p95_ms": "p95_ms",
        "latency_p99_ms": "p99_ms",
        "pending_jobs": "pending_jobs",
        "oldest_job_age_seconds": "oldest_job_age_seconds",
        "worker_age_seconds": "worker_age_seconds",
    }
    text = "# Local rolling 24h observations; gauges are not lifetime counters.\n"
    for name, field in metrics.items():
        value = report[field]
        if value is not None:
            text += f"# TYPE mango_bank_{name} gauge\nmango_bank_{name} {value}\n"
    return Response(text, media_type="text/plain; version=0.0.4")


def exhausted(c, owner):
    import settlement

    return ctl.rows(
        c,
        """SELECT b.id,b.status,b.gateway,b.mode,j.tries,j.checked AS last_attempt,
        j.failures,i.incident,n.owner AS incident_owner,n.backup,n.closed AS incident_closed,
        'retry_budget_exhausted' AS reason,'warning' AS severity,'resume_status_check' AS next_action
        FROM bills b JOIN checks j ON j.bill=b.id LEFT JOIN check_incidents i ON i.bill=b.id
        LEFT JOIN incidents n ON n.id=i.incident
        WHERE b.name=? AND b.gateway!='demo' AND j.due IS NULL AND j.tries>?
        AND (b.status IN ('pending','unknown') OR j.failures>0) ORDER BY j.checked,b.id""",
        owner,
        len(settlement.RETRIES),
    )


@router.get("/api/operations/exhausted-checks")
def exhausted_checks(req: Request):
    with s.db() as c:
        p, _ = ctl.shop(c, s.user(c, req), "check", req=req)
        return {"checks": exhausted(c, p["name"])}


class Resume(ctl.Input):
    incident: int | None = Field(default=None, gt=0, strict=True)


@router.post("/api/bills/{bid}/resume-check")
def resume_check(req: Request, bid: str, d: Resume):
    with s.db(True) as c:
        actor = s.user(c, req)
        p, _ = ctl.shop(c, actor, "check", req=req)
        row = c.execute(
            "SELECT b.*,j.until_at FROM bills b JOIN checks j ON j.bill=b.id WHERE b.id=? AND b.name=?",
            (bid, p["name"]),
        ).fetchone()
        if not row:
            s.error("Счёт не найден", 404)
        if (
            bid not in {r["id"] for r in exhausted(c, p["name"])}
            or row["until_at"] > s.now()
        ):
            s.error("Проверка не остановлена или уже выполняется", 409)
        if not row["remote"] or payments.enabled(c, p).get(row["gateway"], ())[:2] != (
            row["mode"],
            row["store"],
        ):
            s.error("Проверьте режим и настройки магазина", 409)
        if d.incident is not None:
            ctl.require(c, actor, "ops")
            if not c.execute(
                "SELECT 1 FROM incidents WHERE id=? AND area='payment' AND closed IS NULL AND (owner=? OR backup=?)",
                (d.incident, actor, actor),
            ).fetchone():
                s.error("Инцидент не назначен вам", 403)
            c.execute(
                "INSERT INTO check_incidents VALUES(?,?) ON CONFLICT(bill) DO UPDATE SET incident=excluded.incident",
                (bid, d.incident),
            )
            ctl.event(c, actor, "check.incident_linked", bid, row["mode"])
        c.execute(
            "UPDATE checks SET due=?,tries=0,lease=NULL,until_at=0 WHERE bill=?",
            (s.now(), bid),
        )
        ctl.event(c, actor, "check.resumed", bid, row["mode"])
        return {"scheduled": True, "action": "status_read_only"}


def quality_report(c, actor, owner=None, caps=(), filters=None):
    filters = filters or shiftbook.period(offset_minutes=0)
    start, end, offset, mode, at, _tz, _today = filters
    day_range = (start.isoformat(), end.isoformat())
    ledger = ctl.rows(
        c,
        "SELECT id,tx,amount,day,counterparty IS NOT NULL AS transfer FROM ledger WHERE name=? AND day BETWEEN ? AND ? ORDER BY id",
        actor,
        *day_range,
    )
    entries = ctl.rows(
        c,
        "SELECT id,amount,day,batch FROM entries WHERE name=? AND day BETWEEN ? AND ? ORDER BY id",
        actor,
        *day_range,
    )
    ledger_issues = []
    for row in ledger:
        transfer = c.execute(
            "SELECT counterparty FROM ledger WHERE id=?", (row["id"],)
        ).fetchone()[0]
        if transfer is not None:
            pair = c.execute(
                "SELECT count(*),sum(amount),count(DISTINCT name) FROM ledger WHERE tx=?",
                (row["tx"],),
            ).fetchone()
            bad_link = c.execute(
                """SELECT 1 FROM ledger a LEFT JOIN ledger b
                   ON b.tx=a.tx AND b.name=a.counterparty
                   WHERE a.tx=? AND (b.id IS NULL OR b.counterparty IS NOT a.name
                                    OR a.amount!=-b.amount)""",
                (row["tx"],),
            ).fetchone()
            bad_source = c.execute(
                """SELECT 1 FROM sent t LEFT JOIN ledger a ON a.tx=t.tx AND a.name=t.name
                   WHERE t.tx=? AND (a.id IS NULL OR a.amount>=0)""",
                (row["tx"],),
            ).fetchone()
            if tuple(pair) != (2, 0, 2) or bad_link or bad_source:
                ledger_issues.append(
                    {
                        "source_id": row["id"],
                        "reason": "unpaired_transfer",
                        "severity": "error",
                    }
                )
            if not c.execute("SELECT 1 FROM sent WHERE tx=?", (row["tx"],)).fetchone():
                ledger_issues.append(
                    {
                        "source_id": row["id"],
                        "reason": "missing_transfer_request",
                        "severity": "error",
                    }
                )
    journal_issues = []
    for row in entries:
        if (
            row["batch"]
            and not c.execute(
                "SELECT 1 FROM batches WHERE name=? AND fingerprint=?",
                (actor, row["batch"]),
            ).fetchone()
        ):
            journal_issues.append(
                {
                    "source_id": row["id"],
                    "reason": "missing_import_batch",
                    "severity": "error",
                }
            )
    duplicates = ctl.rows(
        c,
        """SELECT min(id) source_id,count(*) copies FROM entries
        WHERE name=? AND batch IS NOT NULL AND day BETWEEN ? AND ?
        GROUP BY batch,day,amount,title,category HAVING count(*)>1""",
        actor,
        *day_range,
    )
    journal_issues += [
        dict(row, reason="possible_duplicate_import", severity="warning")
        for row in duplicates
    ]
    report = {
        "filters": {
            "start": day_range[0],
            "end": day_range[1],
            "offset_minutes": offset,
            "mode": mode,
        },
        "snapshot_semantics": "current state; revision detects edits, historical state is not reconstructed",
        "ledger": {
            "currency": "demo_RUB",
            "rows": ledger,
            "total": sum(r["amount"] for r in ledger),
            "issues": ledger_issues,
        },
        "journal": {
            "currency": "RUB",
            "rows": entries,
            "total": sum(r["amount"] for r in entries),
            "issues": journal_issues,
        },
        "merchant": shiftbook.sales_report(c, owner, caps, filters) if owner else None,
    }
    # sales_report supplies its own per-shop revision; exclude observation time
    # from this revision so unchanged data can be reproduced later.
    stable = json.loads(json.dumps(report))
    if stable["merchant"]:
        stable["merchant"].pop("updated", None)
    report["revision"] = s.digest(json.dumps(stable, sort_keys=True))
    report["observed_at"] = at
    return report


@router.get("/api/data-quality")
def report_quality(
    req: Request,
    start: dt.date | None = None,
    end: dt.date | None = None,
    mode: str = "demo",
    revision: str | None = None,
):
    if mode not in {"demo", "test", "live"}:
        s.error("Неизвестный режим")
    with s.db() as c:
        actor = s.user(c, req)
        owner, caps = None, ()
        if ctl.shops(c, actor):
            p, caps = ctl.shop(c, actor, "read", req=req)
            owner = p["name"]
        filters = shiftbook.period(start=start, end=end, offset_minutes=0, mode=mode)
        result = quality_report(c, actor, owner, caps, filters)
        if revision is not None and revision != result["revision"]:
            s.error("Данные изменились. Постройте новый отчёт", 409)
        return result
