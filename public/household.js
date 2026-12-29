"use strict";
function familyScope(x) {
  return (
    (x.read_only ? "Только чтение" : "Участник") +
    (x.since ? " · операции с " + x.since : " · вся история") +
    (x.until_day ? " · доступ по " + x.until_day + " включительно" : "")
  );
}
async function familyList() {
  const { journals, invites, blocked } = await api("families");
  const own = journals.some((j) => j.owner === data.user.name);
  dialog(
    "Семейные журналы",
    '<p class="hint">Здесь видны только записи, добавленные в общий журнал. Личные операции, счета и баланс закрыты для других участников.</p>' +
      (invites.length
        ? "<h3>Вас пригласили</h3>" +
          group(invites, (x) =>
            item(
              x.title,
              "@" +
                x.owner +
                " · приглашение до " +
                stamp(x.expires) +
                " · " +
                familyScope(x),
              choose("familyAccept", "Принять", x.id) +
                choose("familyDecline", "Отклонить", x.id) +
                choose(
                  "familyBlock",
                  "Отклонить и запретить новые приглашения",
                  x.id,
                ),
            ),
          )
        : "") +
      (blocked.length
        ? "<h3>Приглашения отключены</h3>" +
          group(blocked, (n) =>
            item("@" + n, "", choose("familyUnblock", "Разрешить", n)),
          )
        : "") +
      "<h3>Доступные журналы</h3>" +
      group(
        journals,
        (j) =>
          item(
            j.title,
            "Владелец @" + j.owner,
            choose("familyOpen", "Открыть", j.id),
          ),
        "Создайте свой общий журнал или примите приглашение.",
      ) +
      (!own ? choose("familyNew", "Создать журнал") : ""),
  );
}
async function openFamily(fid, page = 0, author = "", category = "") {
  const x = await api(
    "families/" +
      fid +
      "?page=" +
      page +
      "&author=" +
      encodeURIComponent(author) +
      "&category=" +
      encodeURIComponent(category),
  );
  const owner = x.owner === data.user.name;
  dialog(
    x.title,
    '<div class="family-total"><small>' +
      (author || category
        ? "Автор · " +
          esc(author || "все") +
          " · категория " +
          esc(category || "любая")
        : "Общий остаток " + (x.since ? "с " + esc(x.since) : "за всё время")) +
      "</small><h2>" +
      rub(x.balance) +
      "</h2><span>Владелец @" +
      esc(x.owner) +
      "</span></div>" +
      (x.read_only
        ? "<p>" +
          (x.archived ? "Журнал в архиве" : "Доступ только для чтения") +
          "</p>"
        : btn("familyEntry", "Общая операция", "Plus", "primary", fid)) +
      (x.until_day
        ? "<p>Доступ по " + esc(x.until_day) + " включительно</p>"
        : "") +
      (owner
        ? (x.archived
            ? ""
            : choose("familyInvite", "Пригласить по логину", fid) +
              choose("familyArchive", "В архив", fid)) +
          (x.members.length
            ? "<h3>Доступ</h3>" +
              group(x.members, (m) =>
                item(
                  "@" + m.member,
                  m.accepted
                    ? familyScope(m)
                    : "Приглашение до " + stamp(m.expires),
                  (m.accepted &&
                  !x.archived &&
                  !m.read_only &&
                  !m.since &&
                  !m.until_day
                    ? x.offer === m.id
                      ? choose(
                          "familyHandover",
                          "Отменить передачу",
                          fid + "/" + m.id + "/cancel",
                        )
                      : choose(
                          "familyHandover",
                          "Передать управление",
                          fid + "/" + m.id + "/offer",
                        )
                    : "") +
                    choose(
                      "familyRevoke",
                      m.accepted ? "Отозвать доступ" : "Отменить приглашение",
                      fid + "/" + m.id,
                    ),
                ),
              )
            : "")
        : (x.offer
            ? item(
                "Вам предлагают управлять журналом",
                "Решите в течение суток",
                choose(
                  "familyHandover",
                  "Принять управление",
                  fid + "/" + x.offer + "/accept",
                ) +
                  choose(
                    "familyHandover",
                    "Отказаться",
                    fid + "/" + x.offer + "/decline",
                  ),
              )
            : "") +
          (x.read_only ? "" : choose("familyAlias", "Мой псевдоним", fid)) +
          choose("familyLeave", "Выйти из журнала", fid)) +
      (author || category
        ? choose("familyOpen", "Все авторы", fid)
        : choose("familyFilter", "Поиск по автору", fid)) +
      "<h3>Общие операции</h3>" +
      group(
        x.entries,
        (e) =>
          item(
            e.title + " · " + rub(e.amount),
            e.day + " · " + e.category + " · @" + e.author,
            e.mine && !x.read_only
              ? choose("familyDelete", "Удалить", fid + "/" + e.id)
              : "",
          ),
        "Пока никто не добавил общих операций",
      ) +
      (page
        ? choose(
            "familyPage",
            "Назад",
            fid +
              "/" +
              (page - 1) +
              "/" +
              encodeURIComponent(author) +
              "/" +
              encodeURIComponent(category),
          )
        : "") +
      (x.more
        ? choose(
            "familyPage",
            "Далее",
            fid +
              "/" +
              (page + 1) +
              "/" +
              encodeURIComponent(author) +
              "/" +
              encodeURIComponent(category),
          )
        : "") +
      choose("family", "К списку журналов"),
  );
}
async function familyAction(a, id) {
  const [fid, ref, search, categoryFilter] = id.split("/");
  switch (a) {
    case "family":
      return familyList();
    case "familyNew":
      return dialog(
        "Новый семейный журнал",
        field(
          "Название",
          "title",
          'required maxlength="48" placeholder="Например, Наш дом"',
        ),
        "Создать",
        async (d) => openFamily((await api("families", d)).id),
      );
    case "familyOpen":
      return openFamily(fid);
    case "familyPage":
      return openFamily(
        fid,
        Number(ref),
        decodeURIComponent(search || ""),
        decodeURIComponent(categoryFilter || ""),
      );
    case "familyFilter":
      return dialog(
        "Операции участника",
        field("Точный логин или псевдоним", "author", 'maxlength="40"') +
          field("Категория", "category", 'maxlength="32"'),
        "Найти",
        (d) => openFamily(fid, 0, d.author.trim(), d.category.trim()),
      );
    case "familyAlias":
      return dialog(
        "Псевдоним автора",
        "<p>Владелец видит логин в списке доступа. Другие участники видят псевдоним. Очистите поле, чтобы показывать логин.</p>" +
          field("Псевдоним", "alias", 'maxlength="30"'),
        "Сохранить",
        async (d) => {
          await api("families/" + fid + "/alias", d);
          return openFamily(fid);
        },
      );
    case "familyHandover":
      return dialog(
        "Передача управления",
        "<p>Участник должен иметь полный доступ, не иметь псевдонима и своего журнала. Предложение действует сутки и заменяет предыдущее. После принятия прежний владелец станет обычным участником, а открытые приглашения будут отозваны.</p>",
        {
          offer: "Предложить",
          accept: "Принять управление",
          cancel: "Отменить передачу",
          decline: "Отказаться",
        }[search],
        async () => {
          await api("families/" + fid + "/handover", {
            action: search,
            invitation: ref,
          });
          return openFamily(fid);
        },
      );
    case "familyArchive":
      return dialog(
        "Завершить общий учёт?",
        "<p>Приглашения будут отозваны. Участникам останется чтение истории, новые операции будут недоступны. Вернуть журнал в работу нельзя.</p>",
        "Завершить",
        async () => {
          await api("families/" + fid + "/archive", {});
          return openFamily(fid);
        },
      );
    case "familyUnblock":
      await api("families/unblock/" + fid, {});
      return familyList();
    case "familyInvite":
      return dialog(
        "Приглашение в журнал",
        field(
          "Логин участника",
          "login",
          'required maxlength="40" autocapitalize="none" autocomplete="off"',
        ) +
          field("Показывать записи с даты", "since", 'type="date"') +
          field(
            "Доступ по дату включительно · UTC",
            "until",
            'type="date" min="' + data.today + '"',
          ) +
          selectBox("Права", "role", {
            member: "Чтение и добавление своих записей",
            viewer: "Только чтение",
          }) +
          "<p>Без дат доступна вся история без ограничения срока. Приглашение действует до семи дней.</p>",
        "Проверить доступ",
        async (d) => {
          const payload = {
            login: d.login,
            since: d.since || null,
            until: d.until || null,
            read_only: d.role === "viewer",
          };
          const result = await api("families/" + fid + "/visibility", payload);
          return dialog(
            "Проверьте видимость",
            item(
              "@" + d.login,
              familyScope({ ...payload, until_day: d.until }),
            ) + item("Доступно записей сейчас", String(result.count)),
            "Пригласить",
            async () => {
              await api("families/" + fid + "/invite", payload);
              return openFamily(fid);
            },
          );
        },
      );
    case "familyAccept":
    case "familyBlock":
    case "familyDecline": {
      const accepted = a === "familyAccept";
      const x = await api("families/invitations/" + id, {
        action: accepted ? "accept" : a === "familyBlock" ? "block" : "decline",
      });
      await load();
      return accepted ? openFamily(x.id) : familyList();
    }
    case "familyLeave":
    case "familyRevoke": {
      const leave = a === "familyLeave";
      return dialog(
        leave ? "Выйти из журнала?" : "Закрыть доступ?",
        "<p>Доступ прекратится сразу. Уже добавленные записи сохранятся в журнале.</p>" +
          (leave
            ? selectBox("Описания моих записей", "redact", {
                no: "Сохранить",
                yes: "Заменить все на нейтральные",
              })
            : ""),
        leave ? "Выйти" : "Закрыть доступ",
        async (d) => {
          await api(
            "families/" + fid + (leave ? "/leave" : "/remove/" + ref),
            leave ? { redact: d.redact === "yes" } : {},
          );
          return leave ? familyList() : openFamily(fid);
        },
      );
    }
    case "familyEntry": {
      const request = key();
      const current = await api("families/" + fid);
      dialog(
        "Общая операция",
        '<p class="hint">Текущие читатели показаны для выбранной даты. Владелец может пригласить новых участников.</p><p id="family-readers" aria-live="polite"></p>' +
          selectBox(
            "Вид операции",
            "sign",
            { "-1": "Расход", 1: "Доход" },
            "-1",
          ) +
          field("Описание", "title", 'required maxlength="80"') +
          amount() +
          category() +
          field("Дата", "day", 'type="date" required', data.today),
        "Добавить в общий журнал",
        async (d) => {
          const { sign, ...row } = d;
          await api("families/" + fid + "/entries", {
            ...row,
            key: request,
            audience: current.audience,
            amount: money(row.amount, 1000000000) * Number(sign),
          });
          return openFamily(fid);
        },
      );
      const day = modal.querySelector('[name="day"]');
      if (current.since) day.min = current.since;
      day.oninput = () => {
        modal.querySelector("#family-readers").textContent =
          "Увидят запись · " +
          [
            current.owner,
            ...current.readers
              .filter((r) => day.value >= r.since)
              .map((r) => r.name),
          ].join(", ");
      };
      day.oninput();
      return;
    }
    case "familyDelete":
      return dialog(
        "Удалить общую операцию?",
        "<p>Запись исчезнет у всех участников журнала.</p>",
        "Удалить",
        async () => {
          await api("families/" + fid + "/entries/" + ref + "/delete", {});
          return openFamily(fid);
        },
      );
  }
}
function suggestionCard(x) {
  return (
    '<section class="recurring">' +
    item(
      x.title + " · " + rub(x.amount),
      "Возможная подписка · " + x.category,
    ) +
    "<p>Три ежемесячных расхода</p><ul>" +
    x.evidence
      .map((e) => "<li>" + esc(e.day) + " · " + rub(e.amount) + "</li>")
      .join("") +
    "</ul><p>Следующая дата — " +
    esc(x.day) +
    '. Только напоминание, без списания.</p><div class="actions">' +
    btn(
      "subscribeYes",
      "Добавить в календарь",
      "CalendarDays",
      "primary",
      x.id,
    ) +
    choose("subscribeNo", "Пропустить", x.id) +
    "</div></section>"
  );
}
function metricDefinition(label, formula, period, exclude) {
  return (
    '<details class="metric-note"><summary>Как считается' +
    (label ? " · " + esc(label) : "") +
    "</summary><dl>" +
    [
      ["Формула", formula],
      ["Период", period],
      ["Исключения", exclude],
      ["Единица", "Рубли и копейки (₽)"],
    ]
      .map(([key, val]) => "<dt>" + key + "</dt><dd>" + esc(val) + "</dd>")
      .join("") +
    "</dl></details>"
  );
}
const excluded =
  "Демо-счёт, общие журналы, переводы между кошельками и счета магазина не входят.";
function financeHint(index) {
  const formulas = [
    "Сумма положительных записей личного журнала.",
    "Сумма отрицательных записей личного журнала по модулю.",
    "Доходы минус расходы личного журнала.",
  ];
  return metricDefinition(
    "",
    formulas[index],
    "Весь выбранный месяц " + month + " по датам операций, включая будущие.",
    excluded,
  );
}
function reportCard(g, p) {
  const range = p.start + " — " + p.end;
  return (
    '<section class="report-card">' +
    item(
      g.category,
      "Доход " +
        rub(g.income) +
        " · расход " +
        rub(g.spent) +
        (g.budget ? " · план " + rub(g.budget) : "") +
        (g.estimate !== null ? " · прогноз " + rub(g.estimate) : ""),
      choose("category", "Строки", g.category),
    ) +
    metricDefinition(
      g.category,
      "Доход — сумма положительных записей категории. Расход — сумма отрицательных по модулю. План — заданный лимит, если указан.",
      range + " включительно по датам операций.",
      excluded,
    ) +
    (g.estimate === null
      ? ""
      : metricDefinition(
          "Прогноз",
          "Расход с начала месяца ÷ " +
            Number(p.through.slice(-2)) +
            " прошедших календарных дней × " +
            p.days +
            " дней месяца. Округление до копейки.",
          p.start + " — " + p.through + " включительно (UTC).",
          "Будущие операции, доходы и лимит не учитываются. " + excluded,
        )) +
    "</section>"
  );
}
