"use strict";
const bankStudy = (function () {
  let room;
  const link = (k, l, id = "") => btn("study" + k, l, null, "secondary", id);
  const amount = (s, k, min = 0) =>
    field(s, k, `type="number" required min="${min}" max="100000000"`);
  const formula = {
    add: "Сложение",
    interest: "Проценты",
    discount: "Скидка",
    split: "Распределение",
  };
  const back = () => link("Show", "К группе", room.id);
  const sum = (n) => new Intl.NumberFormat("ru-RU").format(n) + " ₽";
  async function index() {
    const list = await api("study");
    dialog(
      "Группы с отдельным входом",
      `<p>Учебные группы по логинам. Движения средств нет. Участие подтверждается каждым профилем. Задания и суммы вводятся в целых рублях.</p>${link("New", "Новый урок", "lesson")}${link("New", "Новая командировка", "trip")}<h3>Мои группы</h3>${list.map((r) => link("Show", r.title + " · @" + r.mentor, r.id)).join("") || "<p>Нет приглашений</p>"}`,
    );
  }
  async function create(kind) {
    const lesson = kind === "lesson";
    dialog(
      lesson ? "Организовать занятие" : "Новая командировка",
      field("Название", "title", 'required maxlength="64"') +
        field(
          "От 1 до 12 логинов через запятую, кроме своего",
          "names",
          'required maxlength="500"',
        ) +
        (lesson
          ? `<p>Ведущий — @${esc(data.user.name)}. Укажите хотя бы одну задачу. Профили и повторы будут проверены при создании.</p>` +
            Array.from({ length: 5 }, (_, i) =>
              selectBox(
                "Шаг " + (i + 1),
                "q" + i,
                { "": "Пропустить", ...formula },
                Object.keys(formula)[i] || "",
              ),
            ).join("")
          : field("Отъезд", "start", 'type="date" required', data.today) +
            field("Возвращение", "end", 'type="date" required', data.today) +
            amount("Общий бюджет без суточных", "budget", 1) +
            amount("Суточные на человека", "daily")) +
        link("Index", "Назад"),
      "Проверить и пригласить",
      async (d) => {
        const basic = {
          kind,
          title: d.title,
          names: d.names.split(",").map((v) => v.trim()),
        };
        draw(
          await api("study", {
            ...basic,
            ...(lesson
              ? {
                  steps: Array.from({ length: 5 }, (_, i) => d["q" + i]).filter(
                    Boolean,
                  ),
                }
              : {
                  start: d.start,
                  end: d.end,
                  budget: +d.budget,
                  daily: +d.daily,
                }),
          }),
        );
      },
    );
  }
  function draw(r) {
    room = r;
    let parts = `<p>Ведущий @${esc(r.mentor)} · версия ${r.version}</p>${link("Show", "Обновить", r.id)}${link("Index", "Все группы")}`;
    if (!r.host && !r.joined)
      return dialog(
        r.title,
        parts +
          "<p>Ответы или расходы вашего профиля будут видны ведущему и могут сохраняться в контрольных точках группы.</p>",
        "Подтвердить участие",
        () => post("accept"),
      );
    if (r.host)
      parts +=
        item(
          "Принято приглашений",
          r.accepted.length + " из " + r.members.length,
        ) +
        r.members
          .map(
            (n) =>
              `<small>@${esc(n)} · ${r.accepted.includes(n) ? "участвует" : "ожидает"}</small>`,
          )
          .join("");
    if (r.kind === "trip") {
      parts +=
        item("Срок", r.start + " — " + r.end) +
        item("Общий лимит с суточными", sum(r.limit));
      if (r.host)
        parts +=
          item("Свободно", sum(r.remaining)) +
          r.members
            .map((n) =>
              item(
                "@" + n,
                sum(
                  r.expenses
                    .filter((x) => x.person === n)
                    .reduce((total, x) => total + x.amount, 0),
                ),
              ),
            )
            .join("");
      else
        parts +=
          link("Expense", "Добавить расход") +
          link("Extend", "Запросить продление");
      parts +=
        r.requests
          .map(
            (x) =>
              `<p>@${esc(x.author)} · до ${esc(x.end)} · изменение +${sum(x.delta)} · новый лимит ${sum(x.limit)}</p>` +
              (r.host
                ? link("Approve", "Согласовать") + link("Deny", "Отклонить")
                : "Ждём согласования"),
          )
          .join("") +
        r.expenses
          .map((x) => item("@" + x.person + " · " + x.note, sum(x.amount)))
          .join("");
    } else if (r.host) {
      parts +=
        `<h3>Подготовка · ${r.questions.length} заданий</h3><p>Сдали ${Object.keys(r.submissions).length} из ${r.members.length}</p>` +
        r.questions
          .map(
            (q, i) =>
              item(i + 1 + ". " + q, "Ответ " + r.solutions[i]) +
              Object.entries(r.branches[i + 1] || {})
                .map(([a, n]) => item("При ответе " + a, n))
                .join(""),
          )
          .join("");
      if (!Object.keys(r.submissions).length)
        parts += link("Branch", "Привязать событие к ответу");
      for (const [n, answers] of Object.entries(r.submissions)) {
        parts += item("@" + n, answers.join(" · "));
        if (r.marks[n])
          parts += item("Шаг " + r.marks[n].step, r.marks[n].note);
        if (!r.published && answers.some((v, i) => v !== r.solutions[i]))
          parts += link("Mark", "Разметить первую ошибку @" + n, n);
      }
      if (
        !r.published &&
        Object.keys(r.submissions).length === r.members.length
      )
        parts += link("Publish", "Открыть разбор группе");
      if (r.published) parts += "<p>Разбор опубликован</p>";
    } else if (!r.submitted) {
      return dialog(
        r.title,
        parts + r.questions.map((q, i) => amount(q, "answer" + i)).join(""),
        "Сдать",
        (d) =>
          post("submit", {
            answers: r.questions.map((q, i) => +d["answer" + i]),
          }),
      );
    } else if (!r.published)
      parts += "<p>Ответы приняты. Ждём общего разбора.</p>";
    else {
      parts += r.questions
        .map(
          (q, i) =>
            item(q, `Ваш ответ ${r.submission[i]}, верный ${r.solutions[i]}`) +
            item("Дальше", r.events[i]),
        )
        .join("");
      if (r.mark)
        parts += item("Комментарий к шагу " + r.mark.step, r.mark.note);
      parts += r.practice
        .map((x) =>
          x.correct
            ? item("Шаг " + x.step, "Повторение пройдено")
            : link(
                "Practice",
                (x.correct === false ? "Ещё раз" : "Повторить формулу") +
                  " · шаг " +
                  x.step,
                x.step,
              ),
        )
        .join("");
    }
    if (r.host)
      parts +=
        "<h3>Контрольные точки группы</h3>" +
        link("Snapshot", "Сохранить этап") +
        r.snapshots
          .map((n, i) => link("Restore", "Вернуться · " + n, i))
          .join("") +
        link("Delete", "Удалить группу");
    dialog(r.title, parts);
  }
  async function post(action, args = {}) {
    const old = room;
    const next = await api("study/" + room.id, {
      version: room.version,
      action,
      ...args,
    });
    if (old !== room) return;
    if (next.deleted) return index();
    draw(next);
  }
  async function act(a, id) {
    if (a === "studyIndex") return index();
    if (a === "studyNew") return create(id);
    if (a === "studyShow") return draw(await api("study/" + id));
    const step = field(
      "Номер шага",
      "step",
      `type="number" min="1" max="${room.questions?.length || 1}" required`,
    );
    const text = field(
      "Пояснение или событие",
      "note",
      'maxlength="240" required',
    );
    switch (a) {
      case "studyExpense":
        return dialog(
          "Расход",
          amount("Сумма", "amount", 1) +
            field(
              "Назначение без личных данных",
              "note",
              'maxlength="100" required',
            ) +
            back(),
          "Добавить",
          (d) => post("expense", { amount: +d.amount, note: d.note }),
        );
      case "studyExtend":
        return dialog(
          "Новая дата",
          field("Позже " + room.end, "end", 'type="date" required') + back(),
          "Запросить",
          (d) => post("extend", { end: d.end }),
        );
      case "studyMark":
        return dialog("Ошибка @" + id, step + text + back(), "Сохранить", (d) =>
          post("mark", { member: id, step: +d.step, note: d.note }),
        );
      case "studyPractice":
        return dialog(
          "Повторение",
          amount(room.practice.find((x) => x.step === +id).task, "answer") +
            back(),
          "Проверить",
          (d) => post("practice", { step: +id, answer: +d.answer }),
        );
      case "studyBranch":
        return dialog(
          "Если участник выбрал ответ",
          step + amount("При ответе", "answer") + text + back(),
          "Сохранить переход",
          (d) =>
            post("branch", { step: +d.step, answer: +d.answer, note: d.note }),
        );
      case "studySnapshot":
        return dialog(
          "Точка восстановления",
          field("Название", "label", 'required maxlength="40"') + back(),
          "Сохранить",
          (d) => post("snapshot", { label: d.label }),
        );
      case "studyRestore":
        return dialog(
          "Восстановить этап?",
          `<p>Данные группы вернутся к этапу «${esc(room.snapshots[+id])}». Более новые ответы, решения и отметки будут заменены.</p>` +
            back(),
          "Восстановить",
          () => post("restore", { label: room.snapshots[+id] }),
        );
      case "studyDelete":
        return dialog(
          "Удалить группу вместе с её контрольными точками?",
          back(),
          "Удалить",
          () => post("delete"),
        );
      case "studyApprove":
      case "studyDeny":
      case "studyPublish":
        return post(a.slice(5).toLowerCase());
    }
  }
  return { act };
})();
