"""Account-bound exercises only. No posting to the ledger."""

import json
import secrets
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

import store as s

router = APIRouter(prefix="/api/study")
SCHEMA = """
CREATE TABLE IF NOT EXISTS palettes(
 owner TEXT REFERENCES profiles ON DELETE CASCADE, label TEXT, top TEXT, bottom TEXT, finish TEXT,
 active INTEGER NOT NULL, PRIMARY KEY(owner,label));
CREATE TABLE IF NOT EXISTS study_rooms(
 id TEXT PRIMARY KEY, mentor TEXT REFERENCES profiles ON DELETE CASCADE,
 kind TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS study_members(
 id TEXT REFERENCES study_rooms ON DELETE CASCADE, person TEXT REFERENCES profiles ON DELETE CASCADE,
 PRIMARY KEY(id,person));
CREATE TABLE IF NOT EXISTS study_backups(
 id TEXT REFERENCES study_rooms ON DELETE CASCADE, name TEXT, body TEXT NOT NULL, PRIMARY KEY(id,name));
"""


def require(condition, msg="Проверьте данные занятия.", code=400):
    if not condition:
        s.error(msg, code)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Tone = Literal["#0a3452", "#006957", "#562d74", "#952c4e", "#935316"]


class Palette(Input):
    label: str = Field(max_length=24)
    a: Tone
    b: Tone
    finish: Literal["matte", "gloss"]


def designs(c, owner):
    return [
        dict(r)
        for r in c.execute(
            "SELECT label,top AS a,bottom AS b,finish,active FROM palettes WHERE owner=? ORDER BY rowid",
            (owner,),
        )
    ]


@router.post("/palette")
def paint(req: Request, d: Palette):
    with s.db(True) as c:
        owner = s.user(c, req)
        c.execute("UPDATE palettes SET active=0 WHERE owner=?", (owner,))
        if d.label:
            label = s.clean(d.label, 24)
            require(
                c.execute(
                    "SELECT count(*) FROM palettes WHERE owner=? AND label<>?",
                    (owner, label),
                ).fetchone()[0]
                < 12,
                "Разрешено до 12 вариантов.",
            )
            c.execute(
                """INSERT INTO palettes VALUES(?,?,?,?,?,1) ON CONFLICT(owner,label) DO UPDATE SET
             top=excluded.top,bottom=excluded.bottom,finish=excluded.finish,active=1""",
                (owner, label, d.a, d.b, d.finish),
            )
        return {"designs": designs(c, owner)}


Amount = Annotated[int, Field(strict=True, ge=0, le=100000000)]
Person = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]{1,39}$")]
Short = Annotated[str, Field(min_length=1, max_length=64)]
Code = Annotated[str, Field(pattern=r"^[a-f0-9]{20}$")]


class Creation(Input):
    kind: Literal["trip", "lesson"]
    names: list[Person] = Field(min_length=1, max_length=12)
    title: Short
    budget: Amount = 0
    daily: Amount = 0
    start: date | None = None
    end: date | None = None
    steps: list[Literal["add", "discount", "split", "interest"]] = Field(
        default_factory=list, max_length=8
    )
    yes: Short = "Ответ верный"
    no: Short = "Сверьте вычисления"


class Event(Input):
    action: Literal[
        "accept",
        "decline",
        "withdraw",
        "expense",
        "extend",
        "approve",
        "deny",
        "submit",
        "mark",
        "publish",
        "practice",
        "snapshot",
        "restore",
        "delete",
        "branch",
    ]
    version: int = Field(gt=0, le=2**31, strict=True)
    amount: Amount = 0
    end: date | None = None
    member: Person | None = None
    step: int = Field(default=1, ge=1, le=8, strict=True)
    note: str = Field(default="", max_length=240)
    answers: list[Amount] = Field(default_factory=list, max_length=8)
    answer: Amount = 0
    label: str = Field(default="", max_length=40)


def question(key, seed):
    n = seed % 80 + 10
    return {
        "add": (f"Билет {n} ₽ и багаж 17 ₽. Сколько всего рублей?", n + 17),
        "discount": (f"Цена {n * 10} ₽, скидка 10%. Сколько заплатить?", n * 9),
        "split": (f"Счёт {n * 3} ₽ поровну на троих. Сколько с каждого?", n),
        "interest": (
            f"Вклад {n * 100} ₽ под 5% за год. Сколько рублей процентов без капитализации?",
            n * 5,
        ),
    }[key]


def challenges(body):
    return [question(k, body["seed"] + i) for i, k in enumerate(body["steps"])]


def room(c, who, key):
    r = c.execute("SELECT * FROM study_rooms WHERE id=?", (key,)).fetchone()
    require(
        r
        and (
            r["mentor"] == who
            or c.execute(
                "SELECT 1 FROM study_members WHERE id=? AND person=?", (key, who)
            ).fetchone()
        ),
        "Занятие не найдено.",
        404,
    )
    return r, json.loads(r["body"])


def view(c, who, key):
    r, b = room(c, who, key)
    host = r["mentor"] == who
    out = {
        "id": key,
        "version": r["version"],
        "mentor": r["mentor"],
        "host": host,
        "title": b["title"],
        "kind": r["kind"],
    }
    if not host:
        out["joined"] = who in b["accepted"]
        if not out["joined"]:
            return out
    else:
        out["members"] = b["members"]
        out["accepted"] = b["accepted"]
        out["snapshots"] = [
            x[0]
            for x in c.execute(
                "SELECT name FROM study_backups WHERE id=? ORDER BY rowid", (key,)
            )
        ]
    if r["kind"] == "trip":
        start = date.fromisoformat(b["start"])

        def cap(end):
            return b["budget"] + b["daily"] * len(b["members"]) * (
                (date.fromisoformat(end) - start).days + 1
            )

        out.update(
            start=b["start"],
            end=b["end"],
            limit=cap(b["end"]),
            requests=[x for x in b["requests"] if host or x["author"] == who],
            expenses=[x for x in b["expenses"] if host or x["person"] == who],
        )
        for x in out["requests"]:
            x.update(limit=cap(x["end"]), delta=cap(x["end"]) - cap(b["end"]))
        if host:
            out["remaining"] = out["limit"] - sum(x["amount"] for x in b["expenses"])
    else:
        tasks = challenges(b)
        out.update(questions=[x[0] for x in tasks], published=b["published"])
        if host:
            out.update(
                submissions=b["submissions"],
                solutions=[x[1] for x in tasks],
                marks=b["marks"],
                branches=b["branches"],
            )
        else:
            out["submitted"] = who in b["submissions"]
            if b["published"]:
                answers = b["submissions"][who]
                out.update(
                    submission=answers,
                    solutions=[x[1] for x in tasks],
                    mark=b["marks"].get(who),
                )
                out["events"] = [
                    b["branches"]
                    .get(str(i), {})
                    .get(str(a), b["yes"] if a == value else b["no"])
                    for i, (a, (_, value)) in enumerate(zip(answers, tasks), 1)
                ]
                out["practice"] = []
                for i, (a, (_, value)) in enumerate(zip(answers, tasks), 1):
                    if a != value:
                        outcome = b["practice"].get(who, {}).get(str(i))
                        out["practice"].append(
                            {
                                "step": i,
                                "task": question(b["steps"][i - 1], b["seed"] + i + 20)[
                                    0
                                ],
                                "correct": outcome,
                            }
                        )
    return out


@router.get("")
def rooms(req: Request):
    with s.db() as c:
        who = s.user(c, req)
        return [
            dict(r)
            for r in c.execute(
                """SELECT id,mentor,kind,json_extract(body,'$.title') AS title FROM study_rooms
          WHERE mentor=? OR id IN (SELECT id FROM study_members WHERE person=?) ORDER BY rowid DESC""",
                (who, who),
            )
        ]


@router.get("/{key}")
def read(req: Request, key: Code):
    with s.db() as c:
        return view(c, s.user(c, req), key)


@router.post("")
def create(req: Request, d: Creation):
    with s.db(True) as c:
        who = s.user(c, req)
        require(
            who not in d.names and len(set(d.names)) == len(d.names),
            "Укажите разные профили без ведущего.",
        )
        require(all(s.profile(c, n) for n in d.names), "Проверьте профили участников.")
        require(
            c.execute(
                "SELECT count(*) FROM study_rooms WHERE mentor=?", (who,)
            ).fetchone()[0]
            < 30,
            "До 30 открытых групп.",
        )
        b = {"title": s.clean(d.title, 64), "members": d.names, "accepted": []}
        if d.kind == "lesson":
            require(d.steps, "Добавьте задания.")
            b.update(
                steps=d.steps,
                seed=secrets.randbelow(80),
                submissions={},
                marks={},
                published=False,
                practice={},
                yes=d.yes,
                no=d.no,
                branches={},
            )
        else:
            require(
                d.start and d.end and 0 <= (d.end - d.start).days <= 90 and d.budget,
                "Укажите бюджет и срок до 91 дня.",
            )
            b.update(
                start=d.start.isoformat(),
                end=d.end.isoformat(),
                budget=d.budget,
                daily=d.daily,
                expenses=[],
                requests=[],
            )
        key = secrets.token_hex(10)
        c.execute(
            "INSERT INTO study_rooms VALUES(?,?,?,1,?)",
            (key, who, d.kind, json.dumps(b)),
        )
        c.executemany(
            "INSERT INTO study_members VALUES(?,?)", [(key, n) for n in d.names]
        )
        return view(c, who, key)


@router.post("/{key}")
def event(req: Request, key: Code, d: Event):
    with s.db(True) as c:
        who = s.user(c, req)
        r, b = room(c, who, key)
        require(d.version == r["version"], "Группа изменилась. Обновите список.", 409)
        host = r["mentor"] == who
        a = d.action
        if a in {
            "snapshot",
            "restore",
            "delete",
            "publish",
            "mark",
            "approve",
            "deny",
            "branch",
        }:
            require(host, "Только ведущий.", 403)
        else:
            require(
                not host and (a == "accept" or who in b["accepted"]),
                "Сначала подтвердите участие.",
                403,
            )
        if a == "delete":
            c.execute("DELETE FROM study_rooms WHERE id=?", (key,))
            return {"deleted": True}
        if a == "accept":
            require(who not in b["accepted"])
            b["accepted"].append(who)
        elif a in ("snapshot", "restore"):
            label = s.clean(d.label, 40)
            if a == "snapshot":
                require(
                    c.execute(
                        "SELECT count(*) FROM study_backups WHERE id=?", (key,)
                    ).fetchone()[0]
                    < 5
                    and not c.execute(
                        "SELECT 1 FROM study_backups WHERE id=? AND name=?",
                        (key, label),
                    ).fetchone(),
                    "До пяти точек с разными названиями.",
                )
                c.execute(
                    "INSERT INTO study_backups VALUES(?,?,?)", (key, label, r["body"])
                )
            else:
                saved = c.execute(
                    "SELECT body FROM study_backups WHERE id=? AND name=?", (key, label)
                ).fetchone()
                require(saved, "Точка не найдена.", 404)
                b = json.loads(saved[0])
        elif r["kind"] == "trip":
            if a == "expense":
                require(len(b["expenses"]) < 200 and d.amount > 0)
                b["expenses"].append(
                    {"person": who, "amount": d.amount, "note": s.clean(d.note, 100)}
                )
            elif a == "extend":
                require(
                    d.end
                    and d.end.isoformat() > b["end"]
                    and (d.end - date.fromisoformat(b["start"])).days <= 90
                    and not b["requests"],
                    "Уже есть запрос либо неверный новый срок.",
                )
                b["requests"] = [{"end": d.end.isoformat(), "author": who}]
            elif a in ("approve", "deny"):
                require(b["requests"])
                if a == "approve":
                    b["end"] = b["requests"][0]["end"]
                b["requests"] = []
            else:
                s.error("Действие недоступно в поездке.")
        else:
            tasks = challenges(b)
            if a == "submit":
                require(
                    not b["published"]
                    and who not in b["submissions"]
                    and len(d.answers) == len(tasks)
                )
                b["submissions"][who] = d.answers
            elif a == "branch":
                require(
                    not b["submissions"] and d.step <= len(tasks),
                    "Ветки задаются до первого ответа.",
                )
                rules = b["branches"].setdefault(str(d.step), {})
                require(len(rules) < 20 or str(d.answer) in rules)
                rules[str(d.answer)] = s.clean(d.note, 240)
            elif a == "mark":
                require(d.member in b["submissions"] and not b["published"])
                wrong = [
                    i
                    for i, (answer, (_, value)) in enumerate(
                        zip(b["submissions"][d.member], tasks), 1
                    )
                    if answer != value
                ]
                require(wrong and d.step == wrong[0], "Отметьте первый неверный шаг.")
                b["marks"][d.member] = {"step": d.step, "note": s.clean(d.note, 240)}
            elif a == "publish":
                require(
                    not b["published"] and len(b["submissions"]) == len(b["members"]),
                    "Дождитесь сдачи всех участников.",
                )
                b["published"] = True
            elif a == "practice":
                require(b["published"] and d.step <= len(tasks))
                i = d.step - 1
                require(b["submissions"][who][i] != tasks[i][1])
                ok = question(b["steps"][i], b["seed"] + d.step + 20)[1] == d.answer
                b["practice"].setdefault(who, {})[str(d.step)] = ok
            else:
                s.error("Действие недоступно на уроке.")
        c.execute(
            "UPDATE study_rooms SET body=?,version=version+1 WHERE id=?",
            (json.dumps(b), key),
        )
        return view(c, who, key)
