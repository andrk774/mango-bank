"""Aggregate Compare events and illustrate saved tariffs. Amounts are kopecks."""

from fractions import Fraction
from itertools import combinations, pairwise

from planning_lab import monthly_interest, rounded


def schedule(amount, months, rate):
    """Equal principal with the indivisible remainder spread over later payments."""
    balance = amount
    for remaining in range(months, 0, -1):
        interest = monthly_interest(balance, rate)
        principal = balance // remaining
        balance -= principal
        yield {
            "month": months - remaining + 1,
            "principal": principal,
            "interest": interest,
            "payment": principal + interest,
            "balance": balance,
        }


def loan_details(params, offer):
    payments = list(schedule(params["amount"], params["months"], offer["rate_bps"]))
    base = sum(p["payment"] for p in payments)
    if base != offer["without"] or base + offer["extra"] != offer["with_extra"]:
        raise ValueError("Inconsistent loan snapshot")
    return {
        "payments": payments,
        "principal": params["amount"],
        "interest": base - params["amount"],
        "premium": offer["extra"],
        "without": base,
        "with_extra": base + offer["extra"],
    }


def deposit_example(params, offer, renewal_bps, early_bps, after):
    # A new fixed term of the same length, starting with the entire matured sum.
    amount = params["amount"]
    maturity = offer["without"]
    return {
        "maturity": maturity,
        "renewed": maturity
        + rounded(maturity * renewal_bps * params["months"], 120000),
        "early": amount + rounded(amount * early_bps * after, 120000),
        "after": after,
        "renewal_bps": renewal_bps,
        "early_bps": early_bps,
    }


def changes_of_leader(offers):
    """Lower envelope of monthly charges, with independently rounded samples.

    Thresholds before rounding are rational. Rounding monotone charges may
    create short ties near a crossing, so do not claim penny-exact switches.
    """
    low, high = 100_000, 1_000_000_000
    cuts = {Fraction(low), Fraction(high)}
    for a, b in combinations(offers, 2):
        diff = a["rate_bps"] - b["rate_bps"]
        if diff:
            cut = Fraction((b["fixed"] - a["fixed"]) * 10000, diff)
            if low < cut < high:
                cuts.add(cut)
    segments = []
    for a, b in pairwise(sorted(cuts)):
        mid = (a + b) / 2
        leader = min(offers, key=lambda t: t["rate_bps"] * mid + t["fixed"] * 10000)
        if segments and segments[-1][2] == leader:
            segments[-1] = (segments[-1][0], b, leader)
        else:
            segments.append((a, b, leader))

    def sample(turnover):
        return {
            "turnover": turnover,
            "costs": {
                t["provider"]: rounded(turnover * t["rate_bps"], 10000) + t["fixed"]
                for t in offers
            },
        }

    changes = []
    for (left, cut, old), (_, right, new) in pairwise(segments):
        # Probe up to 1,000 rubles away on either side, never outside a segment.
        before = sample(round(cut - min(100000, (cut - left) / 2)))
        after = sample(round(cut + min(100000, (right - cut) / 2)))
        if (
            before["costs"][old["provider"]] >= before["costs"][new["provider"]]
            or after["costs"][new["provider"]] >= after["costs"][old["provider"]]
        ):
            continue
        changes.append(
            {
                "threshold": round(cut),
                "old": old["provider"],
                "new": new["provider"],
                "before": before,
                "after": after,
            }
        )
    return changes


def report(c, now, version):
    # A transaction-ordered response sequence avoids ties, even when different
    # calculations are answered out of creation order within the same second.
    # Legacy sessions have no answer sequence. Never invent their order.
    variants = [
        dict(row)
        for row in c.execute("""
        WITH loan AS (
            SELECT s.owner, s.variant, s.quiz, g.seen, g.answer_order,
                count(*) FILTER (WHERE s.quiz IS NOT NULL AND g.answer_order IS NULL)
                    OVER (PARTITION BY s.owner) AS legacy,
                min(g.answer_order) OVER (PARTITION BY s.owner) AS earliest
            FROM compare_sessions s LEFT JOIN compare_signals g ON g.session_id=s.id
            WHERE s.kind='loan'
        ), ranked AS (
            SELECT *, CASE
                WHEN legacy=0 AND answer_order=earliest THEN 1
                WHEN legacy=1 AND quiz IS NOT NULL AND answer_order IS NULL THEN 1
                ELSE 0 END AS first_answer FROM loan
        )
        SELECT variant, count(*) AS created, count(seen) AS shown,
               count(DISTINCT owner) AS people, count(quiz) AS answers,
               coalesce(sum(quiz),0) AS correct, sum(first_answer) AS first_answers,
               sum(CASE WHEN first_answer=1 THEN quiz ELSE 0 END) AS first_correct,
               count(DISTINCT CASE WHEN legacy>1 THEN owner END) AS unknown_order
        FROM ranked GROUP BY variant ORDER BY variant""")
    ]
    # Classify each calculation once. A server rejection can be retried and is
    # a separate diagnostic, not an explicit customer refusal.
    products = [
        dict(row)
        for row in c.execute(
            """
        WITH outcomes AS (
            SELECT s.kind,g.seen,g.stale,s.owner,t.opened,CASE
                WHEN s.accepted IS NOT NULL THEN 'chosen'
                WHEN g.declined IS NOT NULL THEN 'declined'
                WHEN s.expires<=? THEN 'expired'
                WHEN s.version<>? THEN 'changed'
                ELSE 'open' END AS stage
            FROM compare_sessions s LEFT JOIN compare_signals g ON g.session_id=s.id
            LEFT JOIN compare_opened_terms t ON t.session_id=s.id
        )
        SELECT kind, count(*) AS created, count(DISTINCT owner) AS people,
            count(seen) AS seen, sum(stage='chosen') AS chosen,
            sum(stage='declined') AS declined, sum(stage='expired') AS expired,
            sum(stage='changed') AS changed, sum(stage='open') AS pending,
            count(stale) AS price_rejections,
            sum(stage='open' AND seen IS NULL AND opened IS NULL) AS no_signal,
            sum(stage='open' AND seen IS NOT NULL AND opened IS NULL) AS viewed_open,
            sum(stage='open' AND opened IS NOT NULL) AS reviewing
        FROM outcomes GROUP BY kind ORDER BY kind""",
            (now, version),
        )
    ]
    summary = dict(
        c.execute("""
        SELECT count(DISTINCT owner) AS people, count(*) AS created,
        count(reminded) AS reminded, count(CASE WHEN accepted>=reminded THEN 1 END) AS completed,
        (SELECT count(*) FROM compare_prefs WHERE opted_out IS NOT NULL) AS opt_out
        FROM compare_sessions""").fetchone()
    )
    coverage = [
        dict(row)
        for row in c.execute("""
        SELECT n AS products,count(*) AS people FROM (
            SELECT count(DISTINCT kind) AS n FROM compare_sessions GROUP BY owner
        ) GROUP BY n ORDER BY n""")
    ]
    extras = dict(
        c.execute("""
        SELECT count(*) AS decisions,
            coalesce(sum(json_extract(d.snapshot,'$.selection.extra')),0) AS insured,
            coalesce(sum(CASE WHEN json_extract(d.snapshot,'$.selection.extra')
                THEN json_extract(d.snapshot,'$.offer.extra') ELSE 0 END),0) AS premiums
        FROM compare_choices d JOIN compare_sessions s ON d.session_id=s.id
        WHERE s.kind='loan'""").fetchone()
    )
    return dict(
        variants=variants,
        products=products,
        coverage=coverage,
        extras=extras,
        as_of=now,
        **summary,
    )
