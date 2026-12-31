"use strict";
// Offline arithmetic exercise for a group sharing one device. No profile permissions
// or account records are used. Storage is restricted to synthetic numeric answers.
const classroom = (() => {
  const roles = ["Покупатель", "Кассир", "Проверяющий"];
  const titles = ["Скидка", "Комиссия", "Сумма к оплате"];
  const tariffs = { standard: [10, 5], student: [20, 10] };
  const samples = { check: 2000, second: 4000 };
  const branching = {
    again: "Проверить по образцу",
    tax: "Сверить комиссию",
    review: "Проверить итог",
  };
  const sessions = new Map(),
    comments = new WeakMap();
  let screen, timer;
  const choices = (l, k, d, v) => selectBox(l, k, d, v);
  const title = "Практикум · одна группа за одним устройством";
  const note =
    "<small>Роли учебные, не дают доступа к другим профилям. Ведущий передаёт устройство по очереди. Не используйте реальные данные.</small>";
  function show(s, heading, html, button, callback) {
    clearInterval(timer);
    dialog(heading, note + html, button, callback);
    project(heading);
    if (s && !s.finish && !s.paused) {
      const current = $("#action");
      timer = setInterval(() => {
        if (!current.isConnected || !modal.open) {
          clearInterval(timer);
          return;
        }
        if (!remaining(s)) {
          clearInterval(timer);
          s.finish = true;
          save(s);
          return lobby(s);
        }
        const tick = $("#class-time");
        if (tick) tick.textContent = remaining(s) + " с";
      }, 500);
    }
  }
  function project(heading) {
    if (!screen || screen.closed) return;
    try {
      if (screen.location.href !== "about:blank") {
        screen = null;
        return;
      }
      const doc = screen.document;
      const h = doc.createElement("h1"),
        p = doc.createElement("h2");
      h.textContent = heading;
      p.textContent =
        $("#action .project")?.textContent || "Ведущий готовит следующий этап";
      doc.body.replaceChildren(h, p);
    } catch {
      screen = null;
    }
  }
  const remaining = (s) =>
    s.paused ? s.left : Math.max(0, Math.ceil((s.until - Date.now()) / 1000));
  function exercise(s, index) {
    const base = samples[s.sample] + index * 1000;
    const [a, b] = tariffs[s.tariff];
    const discount = (base * a) / 100;
    const fee = ((base - discount) * b) / 100;
    return {
      text:
        "Покупка " +
        base +
        " ₽. Скидка " +
        a +
        "%. Комиссия " +
        b +
        "% от суммы после скидки.",
      correct: [discount, fee, base - discount + fee],
      hints: [
        "Цена × " + a + " / 100",
        "(Цена − скидка) × " + b + " / 100",
        "Цена − скидка + комиссия",
      ],
    };
  }
  const key = () => "mango.arithmetic.v1." + data.user.name;
  function save(s) {
    // Never persist notes, checkpoints or any free text.
    const {
      sample,
      tariff,
      yes,
      no,
      until,
      paused,
      left,
      finish,
      open,
      players,
    } = s;
    try {
      sessionStorage.setItem(
        key(),
        JSON.stringify({
          sample,
          tariff,
          yes,
          no,
          until,
          paused,
          left,
          finish,
          open,
          players,
        }),
      );
    } catch {
      message("Черновик доступен только до перезагрузки");
    }
  }
  function restore() {
    try {
      const x = JSON.parse(sessionStorage.getItem(key()));
      if (
        !x ||
        !Object.hasOwn(samples, x.sample) ||
        !Object.hasOwn(tariffs, x.tariff) ||
        !Object.hasOwn(branching, x.yes) ||
        !Object.hasOwn(branching, x.no)
      )
        return;
      if (
        !Number.isSafeInteger(x.until) ||
        !Number.isSafeInteger(x.left) ||
        x.left < 0 ||
        x.left > 1800 ||
        !Array.isArray(x.players) ||
        x.players.length !== 3
      )
        return;
      if (![x.finish, x.paused, x.open].every((v) => typeof v === "boolean"))
        return;
      for (const p of x.players) {
        if (
          !Array.isArray(p.steps) ||
          p.steps.length > 3 ||
          p.steps.some((n) => !Number.isInteger(n) || n < 0 || n > 99999) ||
          typeof p.sure !== "boolean" ||
          typeof p.sent !== "boolean"
        )
          return;
        if (p.sent && p.steps.length !== 3) return;
      }
      if (!remaining(x)) x.finish = true;
      x.points = [];
      return x;
    } catch {
      return null;
    }
  }
  function create() {
    show(
      null,
      title,
      "<h3>Ведущий · подготовка</h3><p>3 анонимных учебных места · 3 свободные роли. Для занятия нужны образец покупки и тариф. Время общее для всей группы.</p>" +
        field(
          "Код образца · check или second",
          "sample",
          'required maxlength="12"',
          "check",
        ) +
        field(
          "Тариф · standard или student",
          "tariff",
          'required maxlength="12"',
          "standard",
        ) +
        field(
          "Время, минут",
          "minutes",
          'required type="number" min="1" max="30" step="1"',
          10,
        ) +
        "<p>Настройте продолжение задачи после разбора.</p>" +
        choices("Всё верно", "yes", branching, "review") +
        choices("Есть ошибка", "no", branching, "again"),
      "Проверить и начать",
      (d) => {
        if (!Object.hasOwn(samples, d.sample))
          throw Error("Образец чека не найден");
        if (!Object.hasOwn(tariffs, d.tariff)) throw Error("Тариф не найден");
        const s = {
          sample: d.sample,
          tariff: d.tariff,
          yes: d.yes,
          no: d.no,
          left: 60 * +d.minutes,
          until: Date.now() + 60000 * +d.minutes,
          finish: false,
          open: false,
          paused: false,
          players: roles.map(() => ({ steps: [], sent: false, sure: false })),
          points: [],
        };
        sessions.set(key(), s);
        save(s);
        lobby(s);
      },
    );
  }
  function lobby(s) {
    const all = s.players.every((p) => p.sent);
    if (all || !remaining(s)) s.finish = true;
    const submissions = s.players.filter((p) => p.sent).length;
    const heading = s.open
      ? "Разбор группы"
      : s.finish
        ? "Раунд завершён"
        : s.paused
          ? "Общая пауза"
          : "Раунд идёт";
    show(
      s,
      heading,
      '<p class="project">Роль ведущего · собрано ' +
        submissions +
        " из 3. " +
        (s.finish
          ? "Передайте устройство для разбора."
          : 'Осталось <span id="class-time">' + remaining(s) + "</span>.") +
        "</p>" +
        (s.finish
          ? ""
          : choose(
              "lessonPause",
              s.paused ? "Продолжить для всех" : "Пауза для всех",
            )) +
        choose("lessonScreen", "Окно для проектора") +
        s.players
          .map((p, i) =>
            item(
              "Место " + (i + 1),
              p.sent ? "Сдано" : "Выполнено шагов · " + p.steps.length,
              s.open
                ? p.steps.length
                  ? choose("lessonReview", "Разобрать", i)
                  : ""
                : !s.paused && !s.finish && !p.sent
                  ? choose("lessonSolve", "Решать", i)
                  : "",
            ),
          )
          .join("") +
        (s.finish && !s.open
          ? choose("lessonOpen", "Открыть разбор для группы")
          : "") +
        "<details><summary>Контрольные точки и сброс</summary><p>Восстановление заменяет ответы группы в упражнении. Комментарии очищаются. Точки исчезают после обновления страницы.</p>" +
        (s.points.length < 5
          ? choose("lessonSnapshot", "Сохранить этап")
          : "") +
        s.points
          .map((p, i) => choose("lessonRestore", "Вернуть этап " + (i + 1), i))
          .join("") +
        choose("lessonNew", "Новое занятие") +
        "</details>",
    );
  }
  function solve(s, i) {
    const p = s.players[i],
      j = p.steps.length;
    if (p.sent || s.finish || s.paused || !remaining(s)) return lobby(s);
    const role = roles[(i + j) % 3],
      q = exercise(s, i);
    const last = j === 3;
    const text = last
      ? "Отметьте уверенность перед сдачей"
      : titles[j] + " в целых рублях";
    show(
      s,
      last ? "Самопроверка" : role + " · шаг " + (j + 1),
      '<p class="project">' +
        q.text +
        " " +
        text +
        "</p>" +
        p.steps.map((v, k) => item(titles[k], v + " ₽")).join("") +
        (last
          ? choices(
              "Уверенность",
              "sure",
              { no: "Хочу обсудить", yes: "Уверен в расчёте" },
              "no",
            )
          : field(
              text,
              "answer",
              'type="number" required min="0" max="99999" step="1"',
            )) +
        choose("lesson", "К группе") +
        choose("lessonReset", "Начать свои расчёты заново", i),
      last ? "Сдать ответы" : "Сохранить шаг",
      (d) => {
        if (!remaining(s) || s.paused || p.sent) return lobby(s);
        if (last) {
          p.sent = true;
          p.sure = d.sure === "yes";
          save(s);
          return lobby(s);
        }
        p.steps.push(+d.answer);
        save(s);
        solve(s, i);
      },
    );
  }
  function review(s, i, k = 0) {
    const p = s.players[i],
      q = exercise(s, i);
    if (!s.open || !s.finish || !p.steps.length) return;
    const missed = p.steps.flatMap((n, j) => (n === q.correct[j] ? [] : [j]));
    const memo = comments.get(p) || [];
    const task = missed.length ? s.no : s.yes;
    show(
      s,
      "Разбор · " + titles[k],
      '<p class="project">' +
        esc(q.text) +
        " Решение · " +
        p.steps[k] +
        " ₽. Проверка · " +
        esc(q.hints[k]) +
        " = " +
        q.correct[k] +
        " ₽. " +
        esc(memo[k] || "") +
        "</p>" +
        "<p>" +
        (!p.sent
          ? "Ответ не завершён"
          : p.sure
            ? "Был уверен"
            : "Нужен разбор") +
        "</p>" +
        (missed.length
          ? item("Первая ошибка", titles[missed[0]])
          : "<p>На пройденных шагах ошибок нет.</p>") +
        missed
          .map(
            (j) =>
              "<details><summary>Повторить · " +
              titles[j] +
              "</summary><p>" +
              q.hints[j] +
              " = " +
              q.correct[j] +
              " ₽</p></details>",
          )
          .join("") +
        field(
          "Комментарий наставника для показа",
          "memo",
          'maxlength="160"',
          memo[k] || "",
        ) +
        (k ? choose("lessonFrame", "Назад", i + "-" + (k - 1)) : "") +
        (k + 1 < p.steps.length
          ? choose("lessonFrame", "Следующее решение", i + "-" + (k + 1))
          : choose("lessonFollow", branching[task], i)) +
        choose("lesson", "К группе"),
      "Показать комментарий",
      (d) => {
        memo[k] = d.memo;
        comments.set(p, memo);
        review(s, i, k);
      },
    );
  }
  function act(a, id) {
    const u = key();
    if (!sessions.has(u)) sessions.set(u, restore());
    const s = sessions.get(u);
    if (!s) return create();
    if (a === "lesson") return lobby(s);
    if (a === "lessonScreen") {
      screen = window.open("about:blank", "_blank", "popup");
      if (!screen) throw Error("Разрешите второе окно для проектора");
      screen.opener = null;
      return lobby(s);
    }
    if (a === "lessonPause" && !s.finish) {
      if (s.paused) s.until = Date.now() + s.left * 1000;
      else s.left = remaining(s);
      s.paused = !s.paused;
      save(s);
      return lobby(s);
    }
    if (a === "lessonSolve" && s.players[id]) return solve(s, +id);
    if (
      a === "lessonReset" &&
      s.players[id] &&
      !s.finish &&
      !s.players[id].sent
    ) {
      s.players[id].steps = [];
      save(s);
      return solve(s, +id);
    }
    if (a === "lessonOpen" && s.finish) {
      s.open = true;
      save(s);
      return lobby(s);
    }
    if (a === "lessonReview" && s.players[id]) return review(s, +id);
    if (a === "lessonFrame") {
      const [i, k] = id.split("-").map(Number);
      if (s.players[i]?.steps[k] !== undefined) return review(s, i, k);
    }
    if (a === "lessonFollow" && s.open && s.players[id]) {
      const p = s.players[id],
        q = exercise(s, +id);
      const task = p.steps.some((n, i) => n !== q.correct[i]) ? s.no : s.yes;
      const k = { again: 0, tax: 1, review: 2 }[task];
      const next = exercise(s, +id + 3);
      return show(
        s,
        branching[task],
        '<p class="project">' +
          next.text +
          "</p>" +
          field(
            titles[k] + ", ₽",
            "answer",
            'type="number" step="1" min="0" max="99999" required',
          ) +
          '<output id="lesson-check"></output>' +
          choose("lesson", "К группе"),
        "Проверить",
        (d) => {
          $("#lesson-check").textContent =
            (+d.answer === next.correct[k] ? "Верно. " : "Проверьте. ") +
            next.hints[k] +
            " = " +
            next.correct[k] +
            " ₽";
        },
      );
    }
    if (a === "lessonSnapshot" && s.points.length < 5) {
      s.points.push(structuredClone({ ...s, points: [], left: remaining(s) }));
      return lobby(s);
    }
    if (a === "lessonRestore" && s.points[id])
      return show(
        s,
        "Вернуть этап?",
        "<p>Текущие ответы будут заменены.</p>" +
          choose("lesson", "Оставить текущие"),
        "Восстановить",
        () => {
          const copy = structuredClone(s.points[id]);
          Object.assign(s, copy, {
            points: s.points,
            until: Date.now() + copy.left * 1000,
          });
          save(s);
          lobby(s);
        },
      );
    if (a === "lessonNew")
      return show(
        s,
        "Новое занятие?",
        "<p>Текущие ответы и этапы будут удалены.</p>" +
          choose("lesson", "Отмена"),
        "Удалить и начать",
        () => {
          sessions.delete(u);
          try {
            sessionStorage.removeItem(u);
          } catch {}
          create();
        },
      );
  }
  return { act };
})();
