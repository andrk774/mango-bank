"""Учебная корзина Mango Super Bot. Только моделирование в целых копейках."""

import argparse
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

MODE = "MANGO-TRAINING-V1"


def simulate(basket, recipient, weights, *, confirm=False, refund=None, now=None):
    if basket.get("mode") != MODE or not 1 <= len(basket["lines"]) <= 100:
        raise ValueError("Нужна учебная корзина Super Bot")
    if not 1 <= len(weights) <= 100 or any(
        type(w) != int or not 0 < w <= 100000 for w in weights
    ):
        raise ValueError("Нужны положительные целые веса")
    prices = {}
    for line in basket["lines"]:
        qty, unit, off = (line[k] for k in ("quantity", "unit", "discount"))
        if (
            any(type(v) != int or not 0 <= v <= 10**9 for v in (qty, unit, off))
            or not qty
            or off > qty * unit
        ):
            raise ValueError("Некорректная строка")
        if not line["id"] or line["id"] in prices:
            raise ValueError("Идентификаторы строк должны различаться")
        prices[line["id"]] = unit * qty - off
    total = sum(prices.values())
    parts = [divmod(total * w, sum(weights)) for w in weights]
    shares = [v for v, _ in parts]
    for i in sorted(range(len(weights)), key=lambda i: -parts[i][1])[
        : total - sum(shares)
    ]:
        shares[i] += 1
    report = {
        k: basket[k] for k in ("mode", "ticket", "until", "revision", "performer")
    }
    report.update(
        recipient=recipient,
        total=total,
        shares=shares,
        items=[
            {"id": x["id"], "title": x["title"], "amount": prices[x["id"]]}
            for x in basket["lines"]
        ],
    )
    if refund is not None:
        if refund not in prices:
            raise ValueError("Неизвестная строка заказа")
        report["refund"] = {"line": refund, "amount": prices[refund]}
    dt = datetime.fromisoformat(basket["until"])
    report["can_confirm"] = (
        dt.tzinfo is not None
        and dt > (now or datetime.now(UTC))
        and recipient == basket["performer"]
        and total > 0
        and refund is None
    )
    if confirm:
        if not report["can_confirm"]:
            raise ValueError("Сверьте срок, сумму и исполнителя")
        report.update(id=uuid.uuid4().hex, event="training-settled")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--recipient", required=True)
    cli.add_argument("--weights", type=int, nargs="+", default=[1])
    cli.add_argument("--refund")
    cli.add_argument("--confirm", action="store_true")
    args = cli.parse_args()
    print(
        json.dumps(
            simulate(
                json.loads(args.file.read_text()),
                args.recipient,
                args.weights,
                refund=args.refund,
                confirm=args.confirm,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
