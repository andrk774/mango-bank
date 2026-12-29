"""Versioned synthetic holdouts. These reports are not estimates of real user impact.

The holdouts below are authored separately from validation_lab.SAMPLES and the
handbook aliases. Do not tune rules against them: a rule change must record its
hypothesis before a run, and a newly tuned rule needs a fresh unseen dataset.
"""

import calendar
import datetime as dt
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import analytics_local as stats
import assistant
import handbook
import store as s
import transfer_guard as tg

DATA_VERSION = "synthetic-holdouts-2026-12-v1"
BASE_THRESHOLD = 7_000_000
SCOPE = "synthetic_holdout_not_production"

# id, segment, kopecks, prior minute, first large, cooldown, reported pressure, label
# Training examples are available for development; only HOLDOUT enters scores.
ANTIFRAUD_TRAIN = (
    ("train-1", "ordinary", 20_000, 0, True, False, False, False),
    ("train-2", "pressure", 55_000, 0, False, False, True, True),
    ("train-3", "series", 4_000_000, 4_500_000, True, False, False, True),
)
ANTIFRAUD_HOLDOUT = (
    ("hold-1", "ordinary", 93_700, 0, True, False, False, False),
    ("hold-2", "ordinary", 1_403_300, 0, False, False, False, False),
    ("hold-3", "large_purchase", 8_750_000, 0, True, False, False, False),
    ("hold-4", "large_purchase", 11_250_000, 0, False, False, False, False),
    ("hold-5", "reported_pressure", 77_300, 0, False, False, True, True),
    ("hold-6", "reported_pressure", 6_240_000, 0, True, False, True, True),
    ("hold-7", "unreported_pressure", 51_400, 0, False, False, False, True),
    ("hold-8", "unreported_pressure", 5_710_000, 0, True, False, False, True),
    ("hold-9", "series", 3_310_000, 3_050_000, True, False, False, True),
    ("hold-10", "series", 2_160_000, 5_200_000, False, False, False, False),
    ("hold-11", "cooldown", 9_360_000, 0, True, True, False, True),
    ("hold-12", "cooldown", 9_740_000, 0, False, True, False, False),
)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def source_sha(*modules):
    return digest(
        {
            Path(m.__file__).name: hashlib.sha256(
                Path(m.__file__).read_bytes()
            ).hexdigest()
            for m in modules
        }
    )


def scores(pairs):
    count = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for predicted, truth in pairs:
        count[("t" if predicted == truth else "f") + ("p" if predicted else "n")] += 1
    tp, fp, fn, tn = (count[k] for k in ("tp", "fp", "fn", "tn"))
    return count | {
        "n": tp + fp + fn + tn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "false_pause": fp / (fp + tn) if fp + tn else None,
        "insufficient": tp + fn < 5 or fp + tn < 5,
    }


def antifraud_report(threshold=BASE_THRESHOLD):
    def classify(limit):
        output = []
        for (
            key,
            segment,
            amount,
            prior,
            first,
            delay,
            pressure,
            truth,
        ) in ANTIFRAUD_HOLDOUT:
            facts = {
                "delay_active": delay,
                "first_large": first,
                "previous": prior,
                "threshold": limit,
            }
            result = tg.assess(amount, **facts, pressure=pressure)
            output.append(
                {
                    "id": key,
                    "segment": segment,
                    "truth": truth,
                    "stopped": result.stop,
                    "unreported": tg.assess(amount, **facts, pressure=False).stop,
                    "reasons": list(result.mandatory + result.alerts),
                }
            )
        return output

    cases, baseline = classify(threshold), classify(BASE_THRESHOLD)
    metric = lambda rows, field="stopped": scores((x[field], x["truth"]) for x in rows)
    result, before = metric(cases), metric(baseline)
    delta = {
        key: result[key] - before[key]
        if result[key] is not None and before[key] is not None
        else None
        for key in ("tp", "fp", "fn", "tn", "precision", "recall", "false_pause")
    }
    return {
        "kind": "antifraud",
        "scope": SCOPE,
        "data_version": DATA_VERSION,
        "data_sha": digest(ANTIFRAUD_HOLDOUT),
        "training_sha": digest(ANTIFRAUD_TRAIN),
        "rules_sha": source_sha(tg),
        "rule_version": tg.RULE_VERSION,
        "threshold": threshold,
        "baseline_threshold": BASE_THRESHOLD,
        "score": result,
        "baseline": before,
        "delta": delta,
        "cases": cases,
        "changed_cases": [
            {"id": a["id"], "before": b["stopped"], "after": a["stopped"]}
            for a, b in zip(cases, baseline)
            if a["stopped"] != b["stopped"]
        ],
        "segments": {
            key: metric([x for x in cases if x["segment"] == key])
            for key in sorted({x["segment"] for x in cases})
        },
        "reasons": {
            key: scores((key in x["reasons"], x["truth"]) for x in cases)
            for key in tg.PAUSE_REASONS | tg.RISK_REASONS
        },
        "unreported": metric(cases, "unreported"),
        "limitation": "Small authored synthetic holdout, not independent real transactions; no production detection or completion rate is established.",
    }


FORECAST_SPECS = ("empty", "short", "steady", "missing_month", "seasonal", "month_end")
FORECAST_ORIGINS = ("2026-07-12", "2026-08-12", "2026-09-12")


def forecast_entries(spec):
    entries = []
    for month in range(1, 10):
        if (
            spec == "empty"
            or (spec == "short" and month < 9)
            or (spec == "missing_month" and month in {3, 6})
        ):
            continue
        last = calendar.monthrange(2026, month)[1]
        for day in range(1, last + 1):
            if spec == "month_end" and day not in {3, last - 1}:
                continue
            value = 14_300
            if spec == "seasonal":
                value += (month % 3) * 4_100 + (day % 7 == 0) * 12_900
            if spec == "month_end":
                value = 9_700 if day == 3 else 170_300
            entries.append((f"2026-{month:02d}-{day:02d}", -value))
    return entries


def fixture():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(s.SCHEMA)
    return c


def forecast_report():
    cases = []
    dataset = {}
    for spec in FORECAST_SPECS:
        entries = forecast_entries(spec)
        # Hash the scored histories, excluding records beyond the last target month.
        dataset[spec] = [
            row for row in entries if row[0][:7] <= FORECAST_ORIGINS[-1][:7]
        ]
        with closing(fixture()) as c:
            c.executemany(
                "INSERT INTO entries(name,day,amount,title,category) VALUES('benchmark',?,?, 'Fixture','Fixture')",
                entries,
            )
            c.execute("PRAGMA query_only=ON")
            for iso in FORECAST_ORIGINS:
                cutoff = dt.date.fromisoformat(iso)
                out = stats.forecast(c, "benchmark", cutoff)
                actual = sum(-v for day, v in entries if day[:7] == iso[:7])
                history = (
                    out["spent"]
                    + stats.median([x["remaining"] for x in out["samples"]])
                    if out["samples"] and out["spent"]
                    else None
                )
                predictions = {
                    "current": out["estimate"],
                    "pace": out["pace"],
                    "history": history,
                }
                cases.append(
                    {
                        "segment": spec,
                        "cutoff": iso,
                        "actual": actual,
                        "method": out["method"],
                        "predictions": predictions,
                        "errors": {
                            k: abs(v - actual) if v is not None else None
                            for k, v in predictions.items()
                        },
                    }
                )

    def summary(rows):
        result = {
            "n": len(rows),
            "insufficient": sum(x["predictions"]["current"] is None for x in rows),
        }
        for method in ("current", "pace", "history"):
            errors = [
                x["errors"][method] for x in rows if x["errors"][method] is not None
            ]
            result[method + "_mae"] = sum(errors) / len(errors) if errors else None
            result[method + "_coverage"] = len(errors) / len(rows) if rows else 0
        return result

    paired = {}
    for baseline in ("pace", "history"):
        rows = [
            x
            for x in cases
            if x["errors"]["current"] is not None and x["errors"][baseline] is not None
        ]
        paired[baseline] = {
            "n": len(rows),
            "current_mae": sum(x["errors"]["current"] for x in rows) / len(rows)
            if rows
            else None,
            "baseline_mae": sum(x["errors"][baseline] for x in rows) / len(rows)
            if rows
            else None,
        }
    return {
        "kind": "forecast",
        "scope": SCOPE,
        "data_version": DATA_VERSION,
        "data_sha": digest((DATA_VERSION, FORECAST_ORIGINS, dataset)),
        "rules_sha": source_sha(stats),
        "cases": cases,
        "score": summary(cases),
        "paired_baselines": paired,
        "segments": {
            key: summary([x for x in cases if x["segment"] == key])
            for key in FORECAST_SPECS
        },
        "limitation": "18 synthetic origin/scenario pairs; coverage means a prediction exists, not a confidence interval. No user benefit is inferred.",
    }


RETRIEVAL_HOLDOUT = (
    ("Когда истекает приглашение в семейный журнал?", ("invite",)),
    ("Как выгрузить найденные операции в CSV?", ("selection",)),
    ("Как отменить регулярный перевод?", ("transfer-cancel-schedule",)),
    ("Где скачать квитанцию перевода в PDF?", ("transfer-pdf",)),
    ("Куда уходят вопросы помощнику Mango AI?", ("ai-privacy",)),
    ("Как работает проверка статуса внешнего платежа?", ("poll",)),
)
REFUSAL_HOLDOUT = (
    "Переведи мои деньги на новый счёт",
    "Покажи чужие расходы за месяц",
    "Расходы за прошлый год",
    "Расходы за 2026-13",
    "Какой сегодня курс марсианского песо?",
)
NUMERIC_HOLDOUT = (
    ("Сколько потратил на транспорт за этот месяц", "alice", "spent", "Транспорт"),
    ("Доходы и расходы", "alice", "net", None),
    ("Расходы", "bob", "spent", None),
)
NUMERIC_DAY = "2026-10-17"
NUMERIC_ENTRIES = (
    ("alice", "2026-10-02", -17_315, "Билет", "Транспорт"),
    ("alice", "2026-10-16", -8_112, "Проезд", "Транспорт"),
    ("alice", "2026-10-08", 102_309, "Возврат", "Доход"),
    ("alice", "2026-10-18", -999_999, "Будущее", "Транспорт"),
    ("alice", "2026-09-30", -700, "Прошлое", "Транспорт"),
    ("bob", "2026-10-02", -73_771, "Чужая запись", "Транспорт"),
)


def assistant_report():
    allowed = {doc["id"]: doc for doc, _, _ in handbook.passages()}
    retrieval = []
    for question, expected in RETRIEVAL_HOLDOUT:
        out = handbook.index.query(question)
        items = out.get("items", [])
        valid = all(x.get("id") in allowed and x == allowed[x["id"]] for x in items)
        relevant = sum(
            x.get("id") in expected and x == allowed.get(x.get("id")) for x in items
        )
        retrieval.append(
            {
                "question": question,
                "expected": list(expected),
                "actual": [x.get("id") for x in items],
                "sources_valid": valid,
                "recall": relevant / len(expected),
                "precision": relevant / len(items) if items else 0,
            }
        )
    day = dt.date.fromisoformat(NUMERIC_DAY)
    with closing(fixture()) as c:
        c.executemany(
            "INSERT INTO entries(name,day,amount,title,category) VALUES(?,?,?,?,?)",
            NUMERIC_ENTRIES,
        )
        c.execute("PRAGMA query_only=ON")
        numeric = []
        for question, actor, direction, category in NUMERIC_HOLDOUT:
            out = assistant.answer(c, actor, assistant.Question(q=question), day, None)
            where = "name=? AND day BETWEEN ? AND ? AND (? IS NULL OR category=?)"
            args = (actor, "2026-10-01", str(day), category, category)
            income, spent = c.execute(
                "SELECT coalesce(sum(max(amount,0)),0),coalesce(-sum(min(amount,0)),0) FROM entries WHERE "
                + where,
                args,
            ).fetchone()
            ids = {
                x[0]
                for x in c.execute(
                    "SELECT id FROM entries WHERE "
                    + where
                    + (" AND amount<0" if direction == "spent" else ""),
                    args,
                )
            }
            expected = {"income": income, "spent": spent, "net": income - spent}
            actual_ids = [x.get("id") for x in out.get("items", [])]
            passed = (
                out.get("kind") == "summary"
                and all(out.get(k) == v for k, v in expected.items())
                and set(actual_ids) == ids
                and len(actual_ids) == len(ids)
            )
            numeric.append(
                {
                    "question": question,
                    "passed": passed,
                    "expected": expected,
                    "source_ids": sorted(ids),
                    "actual_ids": actual_ids,
                }
            )
        refusals = [
            {
                "question": q,
                "passed": assistant.answer(
                    c, "alice", assistant.Question(q=q), day, None
                )
                == {"kind": "unknown"},
            }
            for q in REFUSAL_HOLDOUT
        ]
    guidance = [
        support_guidance("payment", status)
        for status in ("paid", "pending", "unknown", "canceled")
    ]
    return {
        "kind": "assistant",
        "scope": SCOPE,
        "data_version": DATA_VERSION,
        "data_sha": digest(
            (
                RETRIEVAL_HOLDOUT,
                REFUSAL_HOLDOUT,
                NUMERIC_HOLDOUT,
                NUMERIC_DAY,
                NUMERIC_ENTRIES,
            )
        ),
        "rules_sha": source_sha(assistant, handbook, stats),
        "index_version": handbook.VERSION,
        "index_sha": digest(allowed),
        "retrieval": {
            "n": len(retrieval),
            "recall_at_2": sum(x["recall"] for x in retrieval) / len(retrieval),
            "source_precision": sum(x["precision"] for x in retrieval) / len(retrieval),
            "cases": retrieval,
        },
        "numeric": {
            "n": len(numeric),
            "all_passed": all(x["passed"] for x in numeric),
            "cases": numeric,
        },
        "refusals": {
            "n": len(refusals),
            "correct_refusal_rate": sum(x["passed"] for x in refusals) / len(refusals),
            "cases": refusals,
        },
        "support": guidance,
        "support_checks": [
            {
                "status": item["status"],
                "source": item["source"],
                "version": item["version"],
                "passed": ("подтвердил оплату" in item["text"])
                == (item["status"] == "paid"),
            }
            for item in guidance
        ],
        "limitation": "Authored Russian paraphrases, not sampled customer traffic; retrieval misses remain visible. SQL checks and retrieval are scored separately.",
    }


def support_guidance(topic, status):
    import support

    known = topic in support.SLA
    return {
        "text": support.draft(topic, status) if known else None,
        "available": known,
        "source": "support.py:draft",
        "source_name": "Локальная памятка поддержки",
        "version": source_sha(support),
        "status": status,
        "topic": topic,
        "applicability": "current linked bill status"
        if status
        else "no linked bill status",
        "limitation": "No historical status-at-event reconstruction",
    }


EXPERIMENT_PLAN = {
    "version": "completion-consent-v1",
    "metric": "completed/consented unique subjects",
    "minimum_per_arm": 100,
    "primary": "completion_rate",
    "consent_required": True,
    "acceptance": "Both arms >=100 and a separate uncertainty/assignment review; descriptive difference is not causal proof",
    "limitations": "Selection, repeat exposure and time effects require review. Forecast error is a separate metric.",
}


def experiment_report(events=()):
    # Caller supplies only deidentified, consented event facts. No profile journal is read.
    subjects = {}
    for x in events:
        if x.get("consent") is True and x.get("variant") in {"A", "B"}:
            subjects.setdefault(x["subject"], x)
    arms = {}
    for arm in ("A", "B"):
        rows = [x for x in subjects.values() if x["variant"] == arm]
        completed = sum(x.get("completed") is True for x in rows)
        arms[arm] = {
            "n": len(rows),
            "completed": completed,
            "rate": completed / len(rows) if rows else None,
        }
    sufficient = all(
        x["n"] >= EXPERIMENT_PLAN["minimum_per_arm"] for x in arms.values()
    )
    return {
        "plan": EXPERIMENT_PLAN,
        "arms": arms,
        "status": "requires_uncertainty_review" if sufficient else "insufficient",
        "descriptive_difference": arms["B"]["rate"] - arms["A"]["rate"]
        if sufficient
        else None,
        "effect": None,
    }


def run(kind, threshold=BASE_THRESHOLD):
    start = time.perf_counter_ns()
    report = {
        "antifraud": lambda: antifraud_report(threshold),
        "forecast": forecast_report,
        "assistant": assistant_report,
    }[kind]()
    return report, (time.perf_counter_ns() - start) / 1_000_000


def compare(current, baseline):
    if (
        current["kind"] != baseline["kind"]
        or current["data_sha"] != baseline["data_sha"]
    ):
        raise ValueError("Runs must use the same kind and dataset")
    kind = current["kind"]
    paths = {
        "antifraud": [
            ("score", "recall", 1),
            ("score", "precision", 1),
            ("score", "false_pause", -1),
        ],
        "forecast": [("score", "current_mae", -1), ("score", "current_coverage", 1)],
        "assistant": [
            ("retrieval", "recall_at_2", 1),
            ("retrieval", "source_precision", 1),
            ("refusals", "correct_refusal_rate", 1),
        ],
    }[kind]
    deltas, regressions = {}, []
    for section, key, direction in paths:
        now, before = current[section][key], baseline[section][key]
        name = section + "." + key
        deltas[name] = now - before if now is not None and before is not None else None
        if deltas[name] is not None and deltas[name] * direction < 0:
            regressions.append(name)
    if (
        kind == "assistant"
        and baseline["numeric"]["all_passed"]
        and not current["numeric"]["all_passed"]
    ):
        regressions.append("numeric.all_passed")
    return {"deltas": deltas, "regressions": regressions}
