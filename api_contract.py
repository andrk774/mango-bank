"""Offline API contract export. Does not enable public documentation routes."""

import argparse
import copy
import json
from pathlib import Path

PUBLIC = {
    "/",
    "/health",
    "/health/worker",
    "/return",
    "/sw.js",
    "/api/login",
    "/api/logout",
    "/api/identity",
    "/auth/start",
    "/auth/callback",
}
METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
TRAVEL_ERRORS = {
    "/api/compare/travel/quote": {"429": "Достигнут лимит активных расчётов."},
    "/api/compare/travel/check": {"409": "Срок расчёта истёк или условия изменились."},
}
ERRORS = {
    "400": "Некорректный формат или недопустимое значение.",
    "401": "Вход отсутствует или сессия истекла.",
    "403": "Недостаточно прав, чужой контекст или запрос отклонён защитой origin.",
    "404": "Объект не найден, недоступен или токен просмотра истёк.",
    "409": "Конфликт состояния, версии, условий или ключа повторного запроса.",
    "422": "Поля запроса не прошли проверку схемы.",
    "413": "Размер тела запроса превышает допустимый предел.",
    "428": "Требуется повторное подтверждение сеанса.",
    "429": "Превышена допустимая частота запросов.",
    "503": "Интеграция или рабочий процесс недоступны.",
}


def session_scope(path):
    cookie = "deployment-specific session cookie plus server-side role/object scope"
    if path.startswith("/api/internet"):
        if path == "/api/internet/verify":
            return cookie + ", ops and BANK_STAFF_NETWORKS"
        return cookie + ", own bill or scoped family access for reading and payment"
    if path.startswith(("/api/line-support", "/api/support")):
        return (
            cookie
            + ", own case or assigned support agent, staff network for staff actions"
        )
    if path == "/api/protection/opinion":
        return cookie + ", ops and BANK_STAFF_NETWORKS"
    if path.startswith("/api/safety"):
        return (
            cookie
            + ", scoped owner or assigned support agent, ops or delegated finance by operation; staff networks for staff actions"
        )
    if path.startswith("/api/client"):
        if path.startswith(("/api/client/draft/", "/api/client/screen/")):
            return cookie + ", assigned agent for this ticket and BANK_STAFF_NETWORKS"
        if path in {"/api/client/offers", "/api/client/offers/approve"}:
            role = "ops" if path.endswith("/approve") else "manager"
            return f"{cookie}, {role} and BANK_STAFF_NETWORKS"
        if path == "/api/client/delivery":
            return (
                cookie
                + ", meeting owner for receipt, manager on staff network for assignment and visit"
            )
    staff = "/api/compare/"
    if not path.startswith(staff):
        return cookie
    route = path.removeprefix(staff)
    if route == "ops/pulse":
        role = "ops"
    elif route == "ops":
        role = "manager, ops or merchant with role-filtered data"
    elif route in {"metrics", "control"} or route.startswith(("ops/", "control/")):
        role = "manager"
    else:
        return cookie
    return f"{cookie}, {role}, BANK_STAFF_NETWORKS when configured"


def build():
    import controls
    import main
    import settlement

    # Clear FastAPI's cache so a developer can export after router registration.
    main.app.openapi_schema = None
    schema = copy.deepcopy(main.app.openapi())
    schema["info"].update(title="Mango Bank API", version="1")
    schema["x-database-schema"] = controls.VERSION
    schema["x-money-units"] = (
        "Денежные amount/fee — целые копейки RUB, если поле не указывает иное. "
        "Знак записи личного журнала отличается от положительной суммы перевода. "
        "Диапазоны и допустимость нуля определяются схемой поля и бизнес-правилом."
    )
    schema["x-payment-states"] = {
        key: sorted(value) for key, value in settlement.ALLOWED.items()
    }
    schema["x-authentication-notes"] = (
        "Сессия определяет пользователя. X-Mango-User может только отклонить "
        "чужой контекст; он не авторизует пользователя. Сервер проверяет "
        "объект/магазин и capability отдельно. Cookie выбирается режимом развёртывания: "
        "__Host-mgb при BANK_HTTPS=1, иначе mgb_local; сервер не принимает обе сразу. "
        "Партнёрский Bearer и токен квитанции не являются пользовательскими сессиями."
    )
    schema.setdefault("components", {})["securitySchemes"] = {
        "BrowserSession": {"type": "apiKey", "in": "cookie", "name": "__Host-mgb"},
        "LocalBrowserSession": {"type": "apiKey", "in": "cookie", "name": "mgb_local"},
        "PartnerBearer": {"type": "http", "scheme": "bearer"},
        "TravelBearer": {"type": "http", "scheme": "bearer"},
    }
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if method not in METHODS:
                continue
            webhook = path.startswith("/hooks/")
            partner = path.startswith("/api/partner/")
            travel = path in TRAVEL_ERRORS
            receipt = path == "/api/receipt"
            anonymous = path in PUBLIC or webhook or receipt
            if travel:
                operation["security"] = [{"TravelBearer": []}]
                operation["x-authentication"] = (
                    "server-to-server Bearer using MANGO_COMPARE_TOKEN and X-Mango: 1, no browser session"
                )
                operation["x-money-units"] = (
                    "price, coverage, deductible — целые рубли RUB."
                )
            elif partner:
                operation["security"] = [{"PartnerBearer": []}]
                operation["x-authentication"] = (
                    "configured partner Bearer, HTTPS and server-side owner/partner scope; no browser session"
                )
            elif anonymous:
                operation["security"] = []
                operation["x-authentication"] = (
                    "provider secret-path token plus remote reconciliation"
                    if webhook
                    else "expiring body token scoped to one receipt; no browser session"
                    if receipt
                    else "public or dedicated OIDC flow"
                )
            else:
                operation["security"] = [
                    {"BrowserSession": []},
                    {"LocalBrowserSession": []},
                ]
                operation["x-authentication"] = session_scope(path)
            operation.setdefault("responses", {})
            error_codes = (
                ["400", "422"] if anonymous else ["400", "403", "404", "409", "422"]
            )
            if not anonymous and not partner and not travel:
                error_codes += ["401", "428"]
            if partner:
                error_codes += ["503"]
            if receipt or webhook:
                error_codes += ["404"]
            if path == "/api/login":
                error_codes += ["401", "429"]
            if path in ("/api/assistant", "/api/client/draft/{tid}"):
                error_codes += ["429", "503"]
            if path == "/api/transfer/preview":
                error_codes += ["503"]
            if path == "/api/compare/start":
                error_codes += ["429"]
            if path.startswith("/auth/"):
                error_codes += ["429", "503"]
            if path == "/health/worker":
                error_codes += ["503"]
            if method not in {"get", "head"}:
                error_codes += ["403", "409", "413", "422"]
                if not webhook:
                    operation.setdefault("parameters", []).append(
                        {
                            "in": "header",
                            "name": "X-Mango",
                            "required": True,
                            "schema": {"type": "string", "enum": ["1"]},
                            "description": "Защита запросов браузерного клиента; не замена сессии.",
                        }
                    )
            errors = {status: ERRORS[status] for status in error_codes}
            if travel:
                errors = {
                    "401": "Требуется корректный серверный токен Mango Travel.",
                    "403": ERRORS["403"],
                    "413": ERRORS["413"],
                    "422": ERRORS["422"],
                    "503": "Серверный токен Mango Travel не настроен.",
                    **TRAVEL_ERRORS[path],
                }
            for status, description in errors.items():
                operation["responses"][status] = {
                    "description": description + " Применимость зависит от операции.",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": {"detail": {"type": "string"}},
                                "required": ["detail"],
                            }
                        }
                    },
                }
    rules = {
        "/api/client/trips/charge": {
            "field": "event",
            "scope": "authenticated owner and one trip",
            "rule": "An identical charge replays the purchase id. A changed category or amount conflicts.",
            "retention": "stored with the purchase, including after refund",
        },
        "/api/compare/start": {
            "field": "event",
            "scope": "authenticated owner + comparison event",
            "rule": "Same event and normalized inputs return the existing comparison. Changed inputs conflict.",
            "retention": "for the lifetime of the comparison row, including after the offers expire",
        },
        "/api/entries": {
            "scope": "authenticated personal owner + entry create",
            "rule": "Same key and normalized day/title/category/amount returns the original id. Changed payload conflicts. A deleted entry replays its original id with deleted=true and is never recreated; edits do not rewrite the create receipt.",
            "retention": "indefinite for the database lifetime, including after entry deletion",
            "legacy": "Omitted/null key is accepted without replay protection for existing clients.",
        },
        "/api/transfer": {
            "scope": "authenticated sender + transfer key",
            "rule": "Same key and validated transfer fingerprint reuses the transaction or current hold/approval/review state. A risk timeout leaves the request waiting for explicit review and a fresh decision. Note whitespace remains fingerprint-significant. A completed transfer returns the same tx; expired or changed pending state may conflict. Pressure always rejects; expected is a new-transfer condition, not part of the fingerprint.",
            "retention": "completed transfer keys are durable for the database lifetime; pending hold/approval validity is limited by its state and expiry",
        },
        "/api/bills": {
            "scope": "resolved merchant owner + bill key; shared by authorized delegates of that merchant",
            "rule": "Same key reuses the bill id and returns the current bill representation after role, provider and mode checks. Trimmed title, amount, gateway, mode, store, order and cart must match; changed terms conflict. A non-empty external order also deduplicates within the merchant owner.",
            "retention": "durable bill key and merchant external-order association for the database lifetime",
        },
    }
    for path, rule in rules.items():
        schema["paths"][path]["post"]["x-idempotency"] = {
            "field": "key",
            "conflict_status": 409,
            **rule,
        }
    return schema


def schema_changes(before, after, where):
    """Compare request constraints, including inline objects and array members."""
    changes = []
    if not isinstance(before, dict) or not isinstance(after, dict):
        if before != after and after is not True:
            changes.append(where + ": changed schema")
        return changes
    for key in [
        "type",
        "$ref",
        "anyOf",
        "oneOf",
        "allOf",
        "pattern",
        "format",
        "const",
        "multipleOf",
    ]:
        if key in after and before.get(key) != after[key]:
            changes.append(where + ": changed " + key)
    if "enum" in after and (
        "enum" not in before
        or any(value not in after["enum"] for value in before["enum"])
    ):
        changes.append(where + ": narrower enum")
    for key in [
        "minimum",
        "exclusiveMinimum",
        "minLength",
        "minItems",
        "minProperties",
    ]:
        if key in after and (key not in before or after[key] > before[key]):
            changes.append(where + ": narrower " + key)
    for key in [
        "maximum",
        "exclusiveMaximum",
        "maxLength",
        "maxItems",
        "maxProperties",
    ]:
        if key in after and (key not in before or after[key] < before[key]):
            changes.append(where + ": narrower " + key)
    added = set(after.get("required", [])) - set(before.get("required", []))
    if added:
        changes.append(where + ": new required fields " + ", ".join(sorted(added)))
    if (
        after.get("additionalProperties") is False
        and before.get("additionalProperties") is not False
    ):
        changes.append(where + ": narrower additionalProperties")
    if "items" in after:
        changes.extend(
            schema_changes(before.get("items", {}), after["items"], where + "[]")
        )
    for field, previous in before.get("properties", {}).items():
        if field not in after.get("properties", {}):
            changes.append(where + "." + field + ": removed field")
        else:
            changes.extend(
                schema_changes(
                    previous, after["properties"][field], where + "." + field
                )
            )
    return changes


def stricter_security(before, after):
    # OpenAPI security entries are alternatives; schemes inside one are ANDed.
    # An additional alternative must not be reported as a required credential.
    return any(
        not any(
            all(
                name in prior and set(scopes) <= set(prior[name])
                for name, scopes in current.items()
            )
            for current in after or [{}]
        )
        for prior in before or [{}]
    )


def breaking_changes(old, new):
    """Conservative request compatibility check; not a complete semantic proof."""
    changes = []
    for path, operations in old.get("paths", {}).items():
        for method, operation in operations.items():
            if method not in METHODS:
                continue
            current = new.get("paths", {}).get(path, {}).get(method)
            where = method.upper() + " " + path
            if current is None:
                changes.append(where + ": removed operation")
                continue
            if stricter_security(
                operation.get("security", old.get("security", [])),
                current.get("security", new.get("security", [])),
            ):
                changes.append(where + ": stricter authentication")
            previous_params = {
                (p.get("in"), p.get("name", p.get("$ref"))): p
                for p in operations.get("parameters", [])
                + operation.get("parameters", [])
            }
            params = {
                (p.get("in"), p.get("name", p.get("$ref"))): p
                for p in new["paths"][path].get("parameters", [])
                + current.get("parameters", [])
            }
            for key, p in params.items():
                previous = previous_params.get(key, {})
                name = p.get("name", p.get("$ref", "parameter"))
                if p.get("required") and not previous.get("required"):
                    changes.append(where + ": new required parameter " + name)
                if previous:
                    changes.extend(
                        schema_changes(
                            previous.get("schema", {}),
                            p.get("schema", {}),
                            where + " parameter " + name,
                        )
                    )
                elif "$ref" in p:
                    changes.append(where + ": new parameter $ref " + name)
            if current.get("requestBody", {}).get("required") and not operation.get(
                "requestBody", {}
            ).get("required"):
                changes.append(where + ": new required requestBody")
            previous_body = operation.get("requestBody", {})
            current_body = current.get("requestBody", {})
            if (
                "$ref" in current_body
                and previous_body.get("$ref") != current_body["$ref"]
            ):
                changes.append(where + ": changed requestBody $ref")
            for media, content in previous_body.get("content", {}).items():
                if media not in current_body.get("content", {}):
                    changes.append(where + ": removed request media " + media)
                else:
                    changes.extend(
                        schema_changes(
                            content.get("schema", {}),
                            current_body["content"][media].get("schema", {}),
                            where + " request " + media,
                        )
                    )
    old_schemas = old.get("components", {}).get("schemas", {})
    new_schemas = new.get("components", {}).get("schemas", {})
    for name, before in old_schemas.items():
        after = new_schemas.get(name)
        if after is None:
            changes.append(name + ": removed schema")
            continue
        changes.extend(schema_changes(before, after, name))
    return changes


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path)
    parser.add_argument("--check", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    current = build()
    serialized = (
        json.dumps(current, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    )
    if args.compare:
        differences = breaking_changes(
            json.loads(args.compare.read_text(encoding="utf-8")), current
        )
        if differences:
            raise SystemExit("\n".join(differences))
    if args.check and args.check.read_text(encoding="utf-8") != serialized:
        raise SystemExit(
            "API contract differs; review the change and regenerate the artifact."
        )
    if args.write:
        args.write.parent.mkdir(parents=True, exist_ok=True)
        args.write.write_text(serialized, encoding="utf-8")
    print(
        f"API contract: {len(current['paths'])} paths; no public documentation route enabled."
    )


if __name__ == "__main__":
    run()
