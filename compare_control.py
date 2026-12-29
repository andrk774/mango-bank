"""Manager reports, offline scenarios and approvals limited to the Compare sandbox."""

import datetime as dt
import json
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import Field, StrictBool

import compare
import compare_checks as checks
import compare_ops as ops
import controls as ctl
import store as s
import validation_lab as lab
from planning_lab import rounded

router = APIRouter(prefix="/api/compare/control")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mc_draft(
 manager TEXT PRIMARY KEY REFERENCES profiles, ref TEXT NOT NULL, at INTEGER NOT NULL,
 base TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mc_simulations(
 id INTEGER PRIMARY KEY, manager TEXT NOT NULL REFERENCES profiles, at INTEGER NOT NULL,
 base TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS mc_base ON mc_simulations(base,id);
CREATE TABLE IF NOT EXISTS mc_plans(
 id INTEGER PRIMARY KEY, manager TEXT NOT NULL REFERENCES profiles, code TEXT NOT NULL REFERENCES mc_campaigns,
 at INTEGER NOT NULL, month TEXT NOT NULL, until INTEGER NOT NULL, target INTEGER NOT NULL, cost INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS mc_plan_month ON mc_plans(code,month,id);
CREATE TABLE IF NOT EXISTS mc_reviews(
 id INTEGER PRIMARY KEY, manager TEXT NOT NULL REFERENCES profiles, at INTEGER NOT NULL,
 due INTEGER NOT NULL, rule TEXT NOT NULL, sample INTEGER NOT NULL,
 label TEXT NOT NULL, decision TEXT NOT NULL, threshold INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS mc_followup ON mc_reviews(rule,sample,id);
CREATE TABLE IF NOT EXISTS mc_benchmarks(
 id INTEGER PRIMARY KEY, at INTEGER NOT NULL, payload TEXT NOT NULL);
"""

Bps = Annotated[int, Field(strict=True, ge=0, le=10000)]
Revision = Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)]
Threshold = Annotated[int, Field(strict=True, ge=100, le=100_000_000)]


def curator(c, req):
    ctl.require(c, s.user(c, req), "manager")


class Tranche(ctl.Input):
    ead: int = Field(strict=True, ge=100, le=1_000_000_000_000)
    pd: Bps
    lgd: Bps


class Portfolio(ctl.Input):
    groups: list[Tranche] = Field(min_length=1, max_length=8)


@router.post("/loss")
def portfolio(req: Request, d: Portfolio):
    with s.db() as c:
        curator(c, req)
    results = [
        {
            "exposure": t.ead,
            "defaulted": rounded(t.ead * t.pd, 10_000),
            "loss": rounded(t.ead * t.pd * t.lgd, 100_000_000),
        }
        for t in d.groups
    ]
    return {"groups": results, "total": sum(t["loss"] for t in results)}


def published(c):
    row = c.execute(
        "SELECT id,payload FROM mc_simulations WHERE base=? ORDER BY id DESC LIMIT 1",
        (compare.TARIFF,),
    ).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, compare.TERMS)


class Scenario(ctl.Input):
    revision: Revision
    provider: compare.Provider
    loan: Bps
    extra: Bps
    deposit: Bps
    fee: Bps
    fixed: int = Field(strict=True, ge=0, le=100_000_000)


def tariff_check(old, new, provider):
    def run(terms, product):
        return compare.calculate(
            product, 10_000_000, 12, terms={provider: terms[provider]}
        )[0]

    examples = []
    for kind, caption, key in [
        ("loan", "Возврат без страховки", "without"),
        ("loan", "Возврат со страховкой", "with_extra"),
        ("deposit", "Вклад с процентами", "without"),
        ("business", "Эквайринг за год", "without"),
    ]:
        before, after = (run(values, kind)[key] for values in (old, new))
        examples.append(
            {"label": caption, "before": before, "after": after, "diff": after - before}
        )
    return examples


@router.post("/preview")
def preview(req: Request, d: Scenario):
    with s.db(True) as c:
        manager = ops.manager(c, req)
        revision, rates = published(c)
        if revision != d.revision:
            s.error("Условия обновились. Запросите новую версию", 409)
        changed = [d.loan, d.extra, d.deposit, d.fee, d.fixed]
        previous = list(rates[d.provider])
        if previous == changed:
            s.error("Измените хотя бы один параметр")
        new = rates | {d.provider: changed}
        ref = secrets.token_hex(16)
        examples = tariff_check(rates, new, d.provider)
        c.execute(
            "INSERT OR REPLACE INTO mc_draft VALUES (?,?,?,?,?,?)",
            (manager, ref, s.now(), compare.TARIFF, revision, json.dumps(new)),
        )
        return {
            "ref": ref,
            "provider": d.provider,
            "previous": previous,
            "rates": changed,
            "examples": examples,
        }


class Publish(ctl.Input):
    ref: str = Field(pattern=r"^[0-9a-f]{32}$")
    approved: StrictBool


@router.post("/publish")
def publish(req: Request, d: Publish):
    with s.db(True) as c:
        manager = ops.manager(c, req)
        draft = c.execute(
            "SELECT * FROM mc_draft WHERE ref=? AND manager=?", (d.ref, manager)
        ).fetchone()
        if (
            not d.approved
            or not draft
            or draft["base"] != compare.TARIFF
            or draft["revision"] != published(c)[0]
            or not 0 <= s.now() - draft["at"] < 600
        ):
            s.error("Подтвердите актуальный предпросмотр", 409)
        revision = c.execute(
            "INSERT INTO mc_simulations(manager,at,base,payload) VALUES (?,?,?,?)",
            (manager, s.now(), compare.TARIFF, draft["payload"]),
        ).lastrowid
        c.execute("DELETE FROM mc_draft WHERE manager=?", (manager,))
        ctl.event(c, manager, "compare.simulate", revision, "demo")
        return {"revision": revision}


class ComparePlan(ops.Stop):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    target: int = Field(strict=True, ge=1, le=10_000_000)
    previous: Revision
    approved: StrictBool


def month_bounds():
    today = ops.today()
    end = (today.replace(day=1) + dt.timedelta(days=31)).replace(day=1)
    return today.isoformat()[:7], int(
        dt.datetime.combine(end, dt.time(), tzinfo=dt.UTC).timestamp()
    )


@router.post("/plan")
def plan(req: Request, d: ComparePlan):
    with s.db(True) as c:
        manager = ops.manager(c, req)
        month, until = month_bounds()
        row = c.execute(
            """SELECT a.cost,coalesce(max(p.id),0) FROM mc_campaigns a
                LEFT JOIN mc_plans p ON p.code=a.code AND p.month=?
                WHERE a.code=? GROUP BY a.code""",
            (month, d.code),
        ).fetchone()
        if (
            not row
            or not d.approved
            or month != d.month
            or row[1] != d.previous
            or d.code not in {r["code"] for r in ops.active(c)}
        ):
            s.error("Кампания или период изменились. Проверьте план", 409)
        ref = c.execute(
            """INSERT INTO mc_plans(manager,code,at,month,until,target,cost)
                    VALUES (?,?,?,?,?,?,?)""",
            (manager, d.code, s.now(), month, until, d.target, row[0]),
        ).lastrowid
        ctl.event(c, manager, "compare.plan", ref, "demo")
        return {"id": ref}


def plans(c):
    # Cost is charged once. Both planned and observed acquisition are cumulative
    # from launch until the end of the approved UTC month, not rolling windows.
    items = ctl.rows(
        c,
        """SELECT p.id,p.month,p.code,p.at,p.target,p.cost,a.title,
           (SELECT count(*) FROM compare_sessions x
             WHERE x.source=p.code AND x.created<p.until AND x.created<=?
             AND x.rowid=(SELECT z.rowid FROM compare_sessions z WHERE z.owner=x.owner
                           ORDER BY z.created,z.rowid LIMIT 1)) AS acquired,
           p.id=(SELECT max(t.id) FROM mc_plans t WHERE t.code=p.code AND t.month=p.month) latest
           FROM mc_plans p JOIN mc_campaigns a ON a.code=p.code ORDER BY p.id DESC LIMIT 100""",
        s.now(),
    )
    for item in items:
        n = item["acquired"]
        item["actual"] = rounded(item["cost"], n) if n else None
        item["planned"] = rounded(item["cost"], item["target"])
    return items


class ScenarioRule(ctl.Input):
    threshold: Threshold


def policy_report(c, threshold):
    reports = checks.policies(threshold)
    for report in reports:
        report["previous"] = dict(
            c.execute(
                "SELECT sample,max(id) FROM mc_reviews WHERE rule=? GROUP BY sample",
                (report["version"],),
            )
        )
    return reports


@router.post("/policy")
def policy(req: Request, d: ScenarioRule):
    with s.db() as c:
        curator(c, req)
        return policy_report(c, d.threshold)


class Review(ScenarioRule):
    rule: str = Field(min_length=1, max_length=80)
    sample: int = Field(strict=True, ge=1, le=len(lab.SAMPLES))
    decision: Literal["pass", "pause", "escalate"]
    days: int = Field(strict=True, ge=1, le=90)
    previous: Revision


@router.post("/review")
def review(req: Request, d: Review):
    with s.db(True) as c:
        manager = ops.manager(c, req)
        last = c.execute(
            "SELECT coalesce(max(id),0) FROM mc_reviews WHERE rule=? AND sample=?",
            (d.rule, d.sample),
        ).fetchone()[0]
        if d.rule != checks.rule_version(d.threshold) or d.previous != last:
            s.error("Правило или решение изменилось. Обновите список", 409)
        now = s.now()
        ref = c.execute(
            """INSERT INTO mc_reviews(manager,at,due,rule,sample,label,decision,threshold)
            VALUES (?,?,?,?,?,?,?,?)""",
            (
                manager,
                now,
                now + d.days * ops.DAY,
                d.rule,
                d.sample,
                lab.SAMPLES[d.sample - 1][0],
                d.decision,
                d.threshold,
            ),
        ).lastrowid
        ctl.event(c, manager, "compare.review_case", ref, "demo")
        return {"id": ref}


@router.post("/benchmark")
def run_benchmark(req: Request):
    with s.db() as c:
        curator(c, req)
    results = checks.benchmark()
    with s.db(True) as c:
        curator(c, req)
        c.execute(
            "INSERT INTO mc_benchmarks(at,payload) VALUES (?,?)",
            (s.now(), json.dumps(results, ensure_ascii=False)),
        )
        c.execute(
            "DELETE FROM mc_benchmarks WHERE id NOT IN (SELECT id FROM mc_benchmarks ORDER BY id DESC LIMIT 20)"
        )
    return results


# Each row reconciles the report with another saved fact, never with a stored
# "success" flag. Empty sources and absent worker heartbeat are distinct states.
REPORTS = [
    (
        "Показы предложений",
        "Продуктовая аналитика",
        "Событие без расчёта или раньше него",
        """SELECT count(*),max(e.seen),count(*) FILTER(WHERE s.id IS NULL OR e.seen<s.created)
          FROM compare_signals e LEFT JOIN compare_sessions s ON e.session_id=s.id
          WHERE e.seen IS NOT NULL""",
    ),
    (
        "Ответы A/B",
        "Продуктовая аналитика",
        "Ответ без метки времени, в том числе из прежней версии",
        """SELECT count(*),max(e.answered),count(*) FILTER(WHERE e.answered IS NULL OR e.answered<s.created OR e.answer_order IS NULL)
            FROM compare_sessions s LEFT JOIN compare_signals e ON s.id=e.session_id
            WHERE s.kind='loan' AND s.quiz IS NOT NULL""",
    ),
    (
        "Выбор клиента",
        "Куратор предложений",
        "Первое согласие расходится с сохранённым выбором",
        """WITH decisions AS (SELECT session_id,min(created) at FROM compare_choices GROUP BY session_id)
        SELECT count(*),max(d.at),count(*) FILTER(WHERE s.accepted IS NOT d.at)
        FROM compare_sessions s LEFT JOIN decisions d ON d.session_id=s.id
        WHERE s.accepted IS NOT NULL OR d.at IS NOT NULL""",
    ),
    (
        "Переходы из рекламы",
        "Куратор кампаний",
        "Нет исходной кампании или переход раньше её запуска",
        """SELECT count(*),max(s.created),count(*) FILTER(WHERE a.code IS NULL OR s.created<a.created)
          FROM compare_sessions s LEFT JOIN mc_campaigns a ON s.source=a.code WHERE s.source<>'direct'""",
    ),
    (
        "Планы привлечения",
        "Куратор кампаний",
        "Бюджет в плане расходится с карточкой кампании",
        """SELECT count(*),max(p.at),count(*) FILTER(WHERE a.cost IS NOT p.cost)
        FROM mc_plans p LEFT JOIN mc_campaigns a ON p.code=a.code""",
    ),
    (
        "Версии стенда",
        "Куратор предложений",
        "Нет записи об утверждении в журнале",
        """SELECT count(*),max(p.at),count(*) FILTER(WHERE NOT EXISTS
        (SELECT 1 FROM audit a WHERE a.event='compare.simulate' AND a.ref=cast(p.id AS TEXT) AND a.actor=p.manager))
        FROM mc_simulations p""",
    ),
    (
        "Решения по кейсам",
        "Контроль рисков",
        "В журнале нет записи ответственного",
        """SELECT count(*),max(p.at),count(*) FILTER(WHERE NOT EXISTS
        (SELECT 1 FROM audit a WHERE a.event='compare.review_case' AND a.ref=cast(p.id AS TEXT) AND a.actor=p.manager))
        FROM mc_reviews p""",
    ),
    (
        "Проверки помощника",
        "Контроль качества",
        "Не совпадает число вопросов по версиям",
        """SELECT count(*),max(at),count(*) FILTER(WHERE
        json_array_length(payload,'$.reports[0].tests') IS NOT json_array_length(payload,'$.reports[1].tests')
        OR json_array_length(payload,'$.reports[0].tests') IS NULL)
        FROM mc_benchmarks""",
    ),
]


def quality(c):
    now = s.now()
    pulse = c.execute("SELECT at FROM mc_signals WHERE lag=-1").fetchone()
    last = pulse[0] if pulse else None
    items = []
    for name, owner, reason, sql in REPORTS:
        count, at, issues = c.execute(sql).fetchone()
        if issues:
            state = reason
        elif at is None:
            state = "Событий ещё нет"
        elif at > now:
            state = "Событие датировано будущим"
        elif now - at > ops.DAY:
            state = "За сутки новых событий нет"
        else:
            state = "Сверено"
        items.append(
            {
                "title": name,
                "owner": owner,
                "count": count,
                "last": at,
                "issues": issues,
                "status": state,
            }
        )
    return {
        "pulse": last,
        "stale": last is None or not 0 <= now - last <= 180,
        "reports": items,
    }


@router.get("")
def index(req: Request):
    with s.db() as c:
        curator(c, req)
        revision, rates = published(c)
        month, _ = month_bounds()
        campaigns = ctl.rows(
            c,
            """SELECT a.title,a.code,a.cost,coalesce(max(p.id),0) previous
            FROM mc_campaigns a LEFT JOIN mc_plans p ON p.code=a.code AND p.month=?
            WHERE a.stopped IS NULL AND a.ends>=? GROUP BY a.code ORDER BY a.created DESC""",
            month,
            ops.today().isoformat(),
        )
        live = {a["code"] for a in ops.active(c)}
        history = ctl.rows(
            c,
            """SELECT id,at,due,rule,sample,label,decision,threshold,
                id=(SELECT max(x.id) FROM mc_reviews x WHERE p.rule=x.rule AND p.sample=x.sample) latest
                FROM mc_reviews p ORDER BY id DESC LIMIT 100""",
        )
        runs = ctl.rows(
            c, "SELECT id,at,payload FROM mc_benchmarks ORDER BY id DESC LIMIT 20"
        )
        for row in runs:
            result = json.loads(row.pop("payload"))
            if row is not runs[0]:
                for report in result["reports"]:
                    report.pop("tests")
            row.update(result)
        return {
            "quality": quality(c),
            "month": month,
            "now": s.now(),
            "plans": plans(c),
            "campaigns": [a for a in campaigns if a["code"] in live],
            "base": compare.TARIFF,
            "providers": compare.PROVIDERS,
            "revision": revision,
            "rates": rates,
            "reviews": history,
            "rules": policy_report(c, 10_000_000),
            "cases": [
                {"id": i, "label": sample[0], "amount": sample[1]}
                for i, sample in enumerate(lab.SAMPLES, 1)
            ],
            "benchmarks": runs,
        }
