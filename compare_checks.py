"""Frozen synthetic evaluation data. No user journal, training, or remote calls."""

import datetime as dt
import sqlite3
import statistics
import time
from contextlib import closing

import assistant
import compare
import store as s
import transfer_guard as guard
import validation_lab as lab

# The totals are independent snapshots, not computed by the candidate on each run.
# Updating a tariff requires a reviewed reference set and a new fixture version.
FIXTURES = "tariff-2026.12-v1"
QUESTIONS = (
    ("Сравни кредит 300 000 на 12 месяцев", "Лима", 1490, 12, 32_421_250),
    ("Кредит 77550 руб на 4 месяца", "Лима", 1490, 4, 7_995_728),
    ("Кредит 750000 на 36 месяцев", "Лима", 1490, 36, 92_228_127),
    ("Вклад 100000 на 9 месяцев", "Север", 1260, 9, 10_945_000),
    ("Сравни вклад 230 000 на 24 месяца", "Север", 1260, 24, 28_796_000),
    ("Эквайринг 300000 на 12 мес.", "Север", 130, 12, 6_468_000),
    ("Эквайринг 130 000 на 1 месяц", "Лима", 165, 1, 263_500),
    ("Эквайринг 100000 на 6 месяцев", "Волна", 210, 6, 1_260_000),
)


def evaluate_quotes(c, with_quotes):
    tests = []
    timings = []
    for text, title, rate, months, total in QUESTIONS:
        start = time.perf_counter_ns()
        answer = assistant.answer(
            c,
            "sample",
            assistant.Question(q=text),
            dt.date(2026, 12, 29),
            None,
            with_quotes=with_quotes,
        )
        timings.append(time.perf_counter_ns() - start)
        expected = {
            "kind": "quote",
            "title": title,
            "rate": rate,
            "months": months,
            "total": total,
        }
        actual = {k: answer.get(k) for k in expected}
        tests.append(
            {
                "q": text,
                "expected": expected,
                "actual": actual,
                "passed": expected == actual,
                "delta": actual["total"] - total
                if isinstance(actual["total"], int)
                else None,
            }
        )
    correct = sum(t["passed"] for t in tests)
    return {
        "version": "local-2 + Compare" if with_quotes else "local-1",
        "median_us": round(statistics.median(timings) / 1000, 2),
        "p95_us": round(sorted(timings)[(95 * len(timings) - 1) // 100] / 1000, 2),
        "correct": correct,
        "accuracy": correct / len(tests),
        "errors": (len(tests) - correct) / len(tests),
        "tests": tests,
    }


def benchmark():
    with closing(sqlite3.connect(":memory:")) as c:
        c.execute("PRAGMA query_only=ON")
        return {
            "fixtures": FIXTURES,
            "tariff": compare.TARIFF,
            "reports": [evaluate_quotes(c, variant) for variant in [False, True]],
        }


def policies(candidate):
    """Replay a policy change against frozen labels. No access to real transfers."""
    tests = []
    for threshold in (lab.THRESHOLD, candidate):
        pairs = []
        missed = 0
        for _, amount, previous, first, delay, pressure, risk in lab.SAMPLES:
            stopped = guard.assess(
                amount,
                previous=previous,
                first_large=first,
                delay_active=delay,
                threshold=threshold,
                pressure=pressure,
            ).stop
            pairs.append((stopped, risk))
            if risk and not stopped:
                missed += amount
        tests.append(
            {
                "threshold": threshold,
                "missed": missed,
                "count": len(pairs),
                "version": rule_version(threshold),
                **lab.matrix(pairs),
            }
        )
    return tests


def rule_version(threshold):
    return f"{guard.RULE_VERSION}·{s.digest(f'{lab.version()}-{threshold}')[:12]}"
