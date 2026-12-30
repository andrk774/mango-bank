"use strict";
let deskData,
  deskDay = "",
  deskTab = "help",
  jobFilter = {};
function clearDesk() {
  deskData = null;
  deskDay = "";
  deskTab = "help";
  jobFilter = {};
  workSection = "checks";
}
const stamp = (t) =>
  t
    ? new Date(t * 1000).toLocaleString("ru-RU", {
        dateStyle: "short",
        timeStyle: "short",
      })
    : "—";
const selectBox = (label, name, choices, initial = "") =>
  `<label>${label}<select name="${name}">${Object.entries(choices)
    .map(
      ([v, s]) =>
        `<option value="${esc(v)}" ${v === initial ? "selected" : ""}>${esc(s)}</option>`,
    )
    .join("")}</select></label>`;
const listBox = (label, name, values) =>
  selectBox(label, name, Object.fromEntries(values.map((x) => [x, x])));
const textarea = (name, label, max = 1200) =>
  `<label>${label}<textarea name="${name}" rows="4" required maxlength="${max}"></textarea></label>`;
const choose = (a, t, id = "") => btn(a, t, null, "secondary", id);
const section = (t, body, action = "") =>
  `<section class="panel service">${title(t, action)}${body}</section>`;
const item = (t, info = "", actions = "") =>
  `<div class="deskitem"><div><b>${esc(t)}</b><small>${esc(info)}</small></div><div class="actions">${actions}</div></div>`;
const group = (arr, fn, msg = "Пока нет записей") =>
  arr.length ? arr.map(fn).join("") : empty(msg);
const topics = {
  general: "Общий вопрос",
  payment: "Оплата",
  identity: "Mango ID",
  import: "Выписка",
};
const verdicts = {
  review: "На проверке",
  dismiss: "Ложный сигнал",
  escalate: "Передать на разбор",
  resolved: "Проверено",
};
const contactModes = { chat: "Чат", phone: "Телефон", email: "Почта" };
const leadStages = {
  new: "Заявка получена",
  contact: "Контакт",
  test: "Тестирование",
  done: "Завершено",
  withdraw: "Согласие отозвано",
};
const jobStatuses = {
  sent: "Отклик отправлен",
  invite: "Приглашение",
  reject: "Отказ",
  withdrawn: "Отклик отозван",
};
const docNames = { request: "Заявление", receipt: "Сведения об оплате" };
function overlapPrompt(a) {
  if (!a.length) return "";
  return (
    `<details><summary>Совпадает с журналом · ${a.length}</summary>${a.map((x) => item("Строка " + x.line + " · " + x.title, x.day + " · " + rub(x.amount))).join("")}</details>` +
    selectBox("Что делать с совпадениями", "overlap", {
      skip: "Пропустить совпадения",
      keep: "Оставить как отдельные покупки",
    })
  );
}
function notices() {
  return data.notices
    .map((x) =>
      item(
        x.kind === "bill"
          ? "Проверьте счёт · " + x.ref
          : x.kind === "compare_device"
            ? "Новый браузер и задержанный перевод · проверьте сеансы и получателя"
            : x.kind === "plan"
              ? "Скоро платёж · проверьте календарь"
              : "Консультация · " + stamp(+x.ref),
        "Напоминание в кабинете",
        x.kind === "plan" ? choose("calendar", "Открыть календарь") : "",
      ),
    )
    .join("");
}
function statusHelp(b) {
  const alternate = data.preferences.variant === "B";
  const text = {
    paid: "Оплата подтверждена. Перед выдачей проверьте актуальный статус.",
    cancelled: "Этот счёт отменён. Оплата не требуется.",
    refunded: "Провайдер подтвердил возврат.",
    partial_refund:
      "Подтверждён частичный возврат. Сверьте сумму у провайдера.",
    pending:
      "Продавец ожидает подтверждение. Если вы уже оплатили, не платите повторно.",
    unknown: alternate
      ? "Не платите повторно. Продавцу нужно сверить заказ у провайдера."
      : "Нет подтверждения провайдера. Запросите сверку у продавца и не повторяйте оплату.",
  };
  return (
    "<p>" +
    (b.mode === "demo"
      ? "Учебный сценарий. "
      : b.mode === "test"
        ? "Тестовый режим. "
        : "") +
    text[b.status] +
    "</p>" +
    (b.status === "unknown" && data.preferences.optin
      ? "<small>Понятен следующий шаг?</small>" +
        choose("experiment", "Да, нужна сверка", "understood") +
        choose("experiment", "Нужно пояснение", "clarify")
      : "")
  );
}
function helpTab(x) {
  const help = section(
    "Мои обращения",
    group(x.mine, (t) =>
      item(
        "№ " + t.id + " · " + topics[t.topic],
        t.closed
          ? "Закрыто"
          : "До " + stamp(t.due) + " · " + (t.assignee || "Ищем специалиста"),
        choose("thread", "Открыть", t.id),
      ),
    ),
    btn("ticket", "Написать", "Plus", "primary"),
  );
  const work =
    x.teams.length || data.roles.includes("lead")
      ? section(
          "Очередь команды",
          `<p>Без исполнителя — ${x.queue.filter((t) => !t.assignee).length} · просрочено — ${x.queue.filter((t) => t.due * 1000 < Date.now()).length}</p>` +
            group(x.queue, (t) =>
              item(
                "№ " + t.id + " · " + topics[t.topic],
                (t.assignee || "Свободно") +
                  (t.standby ? " · резерв @" + t.standby : "") +
                  " · до " +
                  stamp(t.due),
                (t.assignee === data.user.name
                  ? choose("thread", "Ответить", t.id)
                  : "") +
                  (!t.assignee && x.teams.includes(t.topic)
                    ? choose("claim", "Взять", t.id)
                    : "") +
                  (t.assignee === data.user.name || data.roles.includes("lead")
                    ? choose("route", "Назначить", t.id)
                    : ""),
              ),
            ),
        )
      : "";
  return (
    help +
    work +
    section(
      "Как получить помощь",
      "<p>Для вопроса по оплате откройте нужный счёт и нажмите «Вопрос по счёту». Повторное сообщение попадёт в тот же открытый диалог.</p><p>Не отправляйте пароли, коды, номера карт и выписки. Вложения доступны только вам и назначенному оператору.</p>",
    )
  );
}
const discrepancyNames = {
  currency: "Валюта",
  shop: "Магазин",
  amount: "Сумма",
  remote: "Номер платежа",
  status: "Статус",
  refund: "Возврат",
  unknown: "Идентификатор не подтверждён",
  missing: "Нет в реестре",
};
function differences(fields) {
  return Object.entries(fields || {})
    .map(([field, d]) =>
      item(
        discrepancyNames[field],
        "Ожидалось " +
          (d.expected ?? "неизвестно") +
          " · в реестре " +
          (d.actual ?? "неизвестно") +
          (d.delta != null ? " · разница " + d.delta + " коп." : ""),
      ),
    )
    .join("");
}
function riskTab(v) {
  return (
    section(
      "Контроль оплат",
      group(
        v.alerts,
        (r) =>
          item(
            names[r.gateway] +
              " · " +
              modes[r.mode] +
              " · " +
              (r.kind === "api" ? "Ошибка API" : "Ожидание более 15 минут"),
            stamp(r.opened) +
              (r.closed ? " · восстановлено " + stamp(r.closed) : " · активно"),
          ),
        "Нет предупреждений",
      ) +
        v.delays
          .map((r) =>
            item(
              r.reason + " · " + r.age,
              names[r.gateway] +
                " · " +
                modes[r.mode] +
                " · " +
                r.count +
                " шт. · " +
                rub(r.total),
            ),
          )
          .join("") +
        group(
          v.queue,
          (r) =>
            item(
              r.id,
              "Попыток — " +
                r.tries +
                " · возраст " +
                Math.floor(r.age / 60) +
                " мин · " +
                (r.due ? "проверка " + stamp(r.due) : "нужна ручная проверка"),
              choose("inspect", "Счёт", r.id),
            ),
          "Нет ожидающих оплат",
        ) +
        (v.paid.length
          ? "<details><summary>Проверить поздние возвраты</summary><p>Выберите тестовый счёт. Сначала показаны те, которые давно не проверяли.</p>" +
            v.paid
              .map((r) =>
                item(
                  r.title + " · " + r.id,
                  names[r.gateway] + " · сверка " + stamp(r.checked),
                  choose("recheck", "Сверить ещё раз", r.id),
                ),
              )
              .join("") +
            "</details>"
          : ""),
      choose("desk", "Обновить", "store"),
    ) +
    section(
      "Сигналы риска",
      group(v.signals, (f) =>
        item(
          f.evidence + " · v" + f.version,
          f.bill +
            " · " +
            (verdicts[f.decision] || "Новый") +
            (f.reviewer ? " · @" + f.reviewer : "") +
            (f.proposed
              ? " · нужна вторая проверка «" + verdicts[f.proposed] + "»"
              : ""),
          choose("inspect", "Счёт", f.bill) +
            choose("verdict", "Разобрать", f.id),
        ),
      ),
    )
  );
}
function shopTab(x) {
  const v = x.shop;
  const shopRightNames = rights,
    caps = data.rights;
  return (
    section(
      "Подключение магазина",
      item("@" + v.owner, caps.map((k) => shopRightNames[k]).join(" · ")) +
        "<details><summary>Мои права на действия</summary>" +
        Object.entries({
          issue: "Создать счёт и получить ссылку",
          check: "Сверить оплату и разобрать сигнал",
          fulfill: "Отметить выдачу",
          export: "Выгрузить продажи в CSV",
          finance: "Сверить выплату",
          payroll: "Проверить зарплатный реестр",
        })
          .map(([k, action]) =>
            item(
              action,
              caps.includes(k)
                ? "Доступно"
                : "Требуется право «" + rights[k] + "»",
            ),
          )
          .join("") +
        "</details>" +
        ["yookassa", "tbank"]
          .map((k) =>
            item(
              names[k],
              (data.gateways[k]
                ? modes[data.gateways[k]]
                : "Ключи не подключены или нет допуска") +
                " · " +
                (v.tested.includes(k)
                  ? "Тест пройден"
                  : "Нужна тестовая оплата") +
                " · " +
                (v.approval.some((a) => a.gateway === k)
                  ? "Есть допуск"
                  : "Нет допуска"),
            ),
          )
          .join("") +
        "<p>Подтвердите договор и условия выдачи чека. Администратор выдаёт доступ к рабочему магазину после тестовой сверки.</p>" +
        btn("bills", "К счетам", "ReceiptText", "link"),
    ) +
    section(
      "Итоги дня",
      `<p>${x.day} · UTC. Оплаты за вычетом возвратов. Неизвестные суммы показаны отдельно.</p>` +
        group(v.summary, (r) =>
          item(
            names[r.gateway] +
              " · " +
              modes[r.mode] +
              (r.store ? " · " + r.store : ""),
            r.count +
              " шт. · " +
              (r.total === null ? "Итог неизвестен" : rub(r.total)) +
              v4bracket(r),
          ),
        ) +
        (caps.includes("export")
          ? btn("v4shopCsv", "Выгрузить CSV", "Download", "secondary", x.day)
          : "") +
        (caps.includes("check") && v.gateways.length > 1
          ? choose("registry", "Сверить реестр")
          : ""),
      choose("day", "Дата"),
    ) +
    section(
      "Возвраты, подтверждённые за день",
      group(v.refunds, (r) =>
        item(
          names[r.gateway] + " · " + modes[r.mode],
          r.count +
            " сверок · " +
            (r.total == null ? "Сумма неизвестна" : rub(r.total)) +
            v4bracket(r),
        ),
      ),
    ) +
    (caps.includes("check") ? riskTab(v) : "") +
    section(
      "Оплата счетов по неделе создания",
      group(v.cohorts, (r) =>
        item(
          "С " + r.week + " · " + names[r.gateway] + " · " + modes[r.mode],
          r.paid +
            " из " +
            r.count +
            " · " +
            ((100 * r.paid) / r.count).toFixed(1) +
            "%",
        ),
      ),
    ) +
    section(
      "Путь оплаты",
      group(
        v.funnel,
        (f) =>
          item(
            names[f.gateway] + " · " + modes[f.mode] + " · " + f.store,
            {
              created: "Создано",
              opened: "Открыто из кабинета",
              paid: "Подтверждено",
            }[f.event] +
              " · " +
              f.count,
          ),
        "Учебные счета исключены",
      ),
    ) +
    (caps.includes("check")
      ? section(
          "История событий",
          group(v.traces, (t) =>
            item(t.event + " · " + stamp(t.at), t.ref + " · " + t.environment),
          ),
        )
      : "")
  );
}
function scheduleTab(x) {
  const m = x.meetings[0];
  return (
    section(
      "Консультации",
      `<p>Местное время. Слот 30 минут. Напоминание в кабинете за час до встречи.</p>` +
        (m
          ? item(
              stamp(m.slot),
              channels[m.channel || ""],
              choose("channel", "Способ ответа", m.channel || "") +
                choose("cancelSlot", "Отменить"),
            )
          : "") +
        choose("meet", m ? "Перенести" : "Выбрать время"),
    ) +
    (x.consultation.length
      ? section(
          "Предпочтения по встречам",
          group(x.consultation, (m) =>
            item("@" + m.owner + " · " + stamp(m.slot), channels[m.channel]),
          ),
        )
      : "") +
    section(
      "Напоминания",
      notices() +
        group(
          x.reminders,
          (r) =>
            item(
              r.bill,
              stamp(r.at),
              choose("cancelReminder", "Отключить", r.bill),
            ),
          "Добавьте напоминание в карточке ожидающего счёта.",
        ),
    ) +
    section(
      "Стать партнёром",
      group(x.leads, (r) =>
        item(
          r.source,
          leadStages[r.stage] + " · " + stamp(r.contact_at),
          r.consent ? choose("withdrawLead", "Отозвать согласие", r.id) : "",
        ),
      ),
      choose("lead", "Новая заявка"),
    ) +
    (data.roles.includes("manager")
      ? section(
          "Контакты по согласию",
          group(x.prospects, (r) =>
            item(
              "@" + r.owner + " · " + r.source,
              contactModes[r.channel] +
                " · " +
                stamp(r.contact_at) +
                " · " +
                leadStages[r.stage],
              choose("advance", "Следующий этап", r.id),
            ),
          ),
        )
      : "")
  );
}
function jobTab(x) {
  const matches = x.jobs.filter((j) =>
    Object.entries(jobFilter).every(([k, v]) => !v || String(j[k]) === v),
  );
  const by = new Map();
  for (const j of matches) {
    const key = JSON.stringify([j.role, j.team]);
    if (!by.has(key)) by.set(key, []);
    by.get(key).push(j);
  }
  return (
    section(
      "Вакансии Mango",
      '<div class="actions">' +
        choose("filterJobs", "Фильтры") +
        choose("allJobs", "Сбросить") +
        "</div>" +
        group(
          [...by.values()],
          (jobs) =>
            `<h3>${esc(jobs[0].role)} · ${esc(jobs[0].team)}</h3>` +
            jobs
              .map((j) =>
                item(
                  j.city + " · " + j.format + (j.intern ? " · стажировка" : ""),
                  j.experience +
                    " · " +
                    (jobStatuses[j.status] ||
                      (j.active ? "Приём открыт" : "Архив")),
                  (j.status
                    ? j.status === "withdrawn"
                      ? ""
                      : choose("withdraw", "Отозвать", j.id)
                    : j.active
                      ? choose("apply", "Откликнуться", j.id)
                      : "") +
                    (data.roles.includes("hr") &&
                    j.hr === data.user.name &&
                    j.active
                      ? choose("archive", "В архив", j.id)
                      : ""),
                ),
              )
              .join(""),
          "Подходящих вакансий нет",
        ),
      data.roles.includes("hr") ? choose("postJob", "Создать") : "",
    ) +
    (data.roles.includes("hr")
      ? section(
          "Назначенные отклики",
          group(x.applications, (r) =>
            item(
              "@" + r.applicant + " · " + r.role,
              r.city + " · " + jobStatuses[r.status],
              r.status === "sent"
                ? choose("invite", "Пригласить", r.job + "/" + r.applicant) +
                    choose("reject", "Отказать", r.job + "/" + r.applicant)
                : "",
            ),
          ),
        )
      : "")
  );
}
function adminTab(a) {
  return (
    section(
      "Операционные риски",
      group(a.incidents, (i) =>
        item(
          "#" + i.id + " · " + i.area + " · " + i.scenario,
          i.owner +
            " / " +
            i.backup +
            " · " +
            (i.closed ? "Проверено " + stamp(i.closed) : "до " + stamp(i.due)),
          !i.closed && i.owner === data.user.name
            ? choose("handover", "Заместителю", i.id) +
                choose("retested", "Проверка пройдена", i.id)
            : "",
        ),
      ),
      choose("incident", "Назначить"),
    ) +
    section(
      "Провайдеры",
      ["tbank", "yookassa"]
        .map((g) => {
          const v = a.vendors.find((x) => x.gateway === g);
          return item(
            names[g],
            (v?.owner || "Назначьте ответственного") +
              " · тест " +
              stamp(v?.review),
          );
        })
        .join("") +
        "<p>Для остановки новых оплат отключите профиль адаптера и перезапустите сервис. Сверьте незакрытые счета в кабинете партнёра.</p>",
    ) +
    section(
      "Проверки платежей · 24 часа",
      group(a.metrics, (m) =>
        item(
          names[m.gateway] + " · " + m.mode,
          "Проверок " +
            m.calls +
            " · ошибок " +
            m.errors +
            " · в среднем " +
            m.average_ms +
            " мс · максимум " +
            m.peak_ms +
            " мс",
        ),
      ),
    ) +
    section(
      "Аналитика по согласию",
      group(a.stats, (v) => item(v.variant + " · " + v.event, String(v.count))),
    ) +
    section(
      "Журнал действий",
      group(a.logs, (r) =>
        item(
          stamp(r.at) + " · " + r.actor + " · " + r.event,
          r.ref + " · " + r.environment,
        ),
      ),
      choose("trace", "По коду"),
    )
  );
}
function deskView() {
  const x = deskData;
  if (!x) return "";
  const tabs = {
    help: ["Поддержка", helpTab],
    workplace: ["Практикум банка", workShell],
    agenda: ["Встречи и заявки", scheduleTab],
    career: ["Mango Career", jobTab],
    school: [
      "Обучение",
      (x) =>
        section(
          "Практика без списаний",
          "<p>Задания используют вымышленные данные. В журнал записывается только прохождение урока.</p>" +
            x.lessons
              .map((l) =>
                item(
                  l.title,
                  x.done.includes(l.id) ? "Пройдено" : "Учебный пример",
                  choose("lesson", "Начать", l.id),
                ),
              )
              .join(""),
        ),
    ],
    security: [
      "Безопасность",
      (x) =>
        section(
          "Активные сеансы",
          group(x.sessions, (r) =>
            item(
              r.current ? "Это устройство" : "Другой сеанс",
              "До " + stamp(r.expires),
              !r.current ? choose("revoke", "Завершить", r.id) : "",
            ),
          ),
          choose("approvals", "Второе подтверждение") +
            choose("panic", "Срочная помощь") +
            choose("revoke", "Выйти везде в Mango Bank", "all") +
            (x.identity_sessions
              ? `<a class="btn secondary" href="${esc(x.identity_sessions)}" target="_blank" rel="noopener noreferrer">Управлять устройствами Mango ID</a>`
              : ""),
        ) +
        section(
          "Приватность",
          "<p>По желанию сохраняем факт открытия обучения, подсказок и первого импорта. Логин используется для удаления отметок. Суммы, описания и реквизиты в статистику не попадают.</p>" +
            choose(
              "consent",
              data.preferences.optin
                ? "Отключить и удалить отметки"
                : "Разрешить статистику",
            ),
        ),
    ],
  };
  if (x.shop) tabs.store = ["Магазин", shopTab];
  if (x.admin) tabs.ops = ["Контроль", (x) => adminTab(x.admin)];
  if (!Object.hasOwn(tabs, deskTab)) deskTab = "help";
  return (
    '<div class="actions subtabs">' +
    Object.entries(tabs)
      .map(([k, [label]]) =>
        btn("desk", label, null, k === deskTab ? "primary" : "secondary", k),
      )
      .join("") +
    '</div><div class="services">' +
    tabs[deskTab][1](x) +
    "</div>"
  );
}
// A slow reply must not reopen a dismissed thread or replace a different dialog.
let threadSequence = 0;
async function threadRequest(path, body) {
  const seq = ++threadSequence;
  const tick = revision;
  const screen = view;
  const open = modal.open;
  const content = modal.firstElementChild;
  const current = () =>
    seq === threadSequence && tick === revision && screen === view &&
    open === modal.open && content === modal.firstElementChild;
  try {
    const response = await api(path, body);
    return current() ? response : null;
  } catch (error) {
    if (current()) throw error;
    return null;
  }
}
async function showThread(id, refresh = false) {
  const t = await threadRequest("support/" + id);
  if (!t) return;
  const mine = t.client === data.user.name;
  const writing = modal.querySelector("textarea[name=body]");
  const channel = modal.querySelector("select[name=channel]")?.value;
  const timeline = t.messages
    .map((m) =>
      item(
        "№ " +
          m.ticket +
          " · " +
          m.actor +
          " · " +
          stamp(m.at) +
          " · " +
          m.channel,
        m.body,
      ),
    )
    .join("");
  const docs =
    t.required
      .map((k) =>
        item(
          docNames[k],
          t.docs.some((d) => d.kind === k) ? "Есть" : "Нет документа",
          !t.closed && mine ? choose("document", "Добавить", id + "/" + k) : "",
        ),
      )
      .join("") +
    t.docs
      .map(
        (d) =>
          `<a class="btn secondary" href="/api/support/${id}/documents/${d.kind}/${d.revision}">${docNames[d.kind]} · v${d.revision}</a>`,
      )
      .join("");
  dialog(
    "Обращение № " + id,
    t.linked
      .map((x) => {
        const other = x.source == id ? x.target : x.source;
        return mine
          ? choose("thread", "Связанное обращение № " + other, other)
          : item("Связано с № " + other);
      })
      .join("") +
      t.candidates
        .map((x) =>
          choose("v4merge", "Присоединить № " + x.id, id + "/" + x.id),
        )
        .join("") +
      `<p>${topics[t.topic]} · ${t.closed ? "Закрыто" : "Ответ до " + stamp(t.due)}</p>` +
      (t.payment
        ? item(
            names[t.payment.gateway] + " · " + rub(t.payment.amount),
            states[t.payment.status] + " · " + modes[t.payment.mode],
          )
        : "") +
      lineThread(t, mine) +
      dispute(t) +
      timeline +
      "<details><summary>Документы</summary>" +
      docs +
      "</details>" +
      (t.closed
        ? ""
        : (t.draft
            ? "<p>Локальная подсказка — " +
              esc(t.draft) +
              "</p>" +
              lineCitation(t.draft_source) +
              choose("draft", "Вставить черновик", id + "/" + t.draft_source.url.split("/").pop())
            : (t.draft_source ? lineCitation(t.draft_source) : "")) +
          textarea("body", "Сообщение без секретов") +
          selectBox(
            "Канал",
            "channel",
            mine
              ? { chat: "Чат", web: "Форма" }
              : { chat: "Чат", phone: "Итог звонка" },
          ) +
          choose("end", "Закрыть вопрос", id)),
    t.closed ? "" : "Отправить",
    async (d) => {
      const version = modal.querySelector("textarea")?.dataset.guide;
      if (version) d.guide_version = version;
      if (await threadRequest("support/" + id + "/reply", d))
        await showThread(id);
    },
  );
  const field = modal.querySelector("textarea[name=body]");
  if (field) {
    field.dataset.ticket = String(t.id);
    if (refresh && writing?.dataset.ticket === field.dataset.ticket) {
      field.value = writing.value;
      if (writing.dataset.guide) field.dataset.guide = writing.dataset.guide;
      if (channel) modal.querySelector("select[name=channel]").value = channel;
    }
    field.addEventListener("input", () => {
      if (!field.value.trim()) delete field.dataset.guide;
    });
  }
  if (mine && t.line?.visit?.active) watchLineVisit(t);
}
function confirmTime(titleText, path, body) {
  dialog(
    titleText,
    field("Местное время", "time", 'type="datetime-local" required step="60"') +
      "<small>Напоминание появится в кабинете.</small>",
    "Сохранить",
    async (d) => {
      await api(path, { ...body, at: Date.parse(d.time) / 1000 });
      await changed("Сохранено");
    },
  );
}
function journalCsv(label, period, category = "") {
  return btn("v4journalCsv", label, "Download", "secondary", JSON.stringify({month: period, category}));
}

// Keep an open report or search in place, including its filters and pagination.
async function exportCsv(button, path, description, body) {
  const status = document.createElement("div");
  status.className = "csv-status";
  status.setAttribute("role", "status");
  status.setAttribute("aria-atomic", "true");
  if (modal.open) {
    modal.querySelector(".csv-status")?.remove();
    (button.closest(".deskitem") || button).after(status);
  } else {
    dialog("Выгрузка CSV", `<b>${esc(description)}</b>`);
    $("#action").prepend(status);
  }
  status.textContent = "Готовим CSV…";
  status.scrollIntoView({block: "nearest"});
  const visible = () => modal.open && status.isConnected && !status.closest("[hidden]");
  try {
    const {file, name} = await api(path, body, data.owner, payTimeout(), async response => {
      if (response.status !== 200 || !/^text\/csv(?:;|$)/i.test(response.headers.get("Content-Type"))) {
        throw Error("Сервер не вернул CSV.");
      }
      status.textContent = "Получаем CSV с сервера…";
      const file = await response.blob();
      const header = response.headers.get("Content-Disposition");
      const name = header?.match(/filename="?([\w-]+\.csv)"?/i)?.[1] || "mango.csv";
      if (!file.size) throw Error("Сервер вернул пустой файл.");
      return {file, name};
    });
    if (!visible()) return;
    const a = document.createElement("a");
    a.download = name;
    a.href = URL.createObjectURL(file);
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    a.click();
    status.textContent = `Передали ${name} браузеру. Проверьте список загрузок.`;
  } catch (error) {
    if (!data) throw error;
    if (!visible()) return;
    status.classList.add("csv-error");
    status.textContent = "Не удалось выгрузить CSV. " +
      (error.name === "Error" ? error.message : "Проверьте подключение и повторите попытку.");
  }
}

async function monthly(category = "", page = 0) {
  const period = month;
  const query = new URLSearchParams({month: period, category});
  const r = await api("report?" + query + "&page=" + page);
  const sum = r.groups
    .filter((g) => !category || g.category === category)
    .reduce((n, e) => n + e.count, 0);
  dialog(
    "Отчёт за " + period,
    "<p>Личный журнал · " +
      r.period.start +
      " — " +
      r.period.end +
      "</p>" +
      group(
        r.groups,
        (g) => reportCard(g, r.period),
        "В этом месяце нет записей и лимитов",
      ) +
      (category ? choose("report", "Все категории") : "") +
      journalCsv("CSV · " + (category || "весь месяц"), period, category) +
      transactions(r.items) +
      (page
        ? choose("pg", "Назад", JSON.stringify([category, page - 1]))
        : "") +
      ((page + 1) * 50 < sum
        ? choose("pg", "Далее", JSON.stringify([category, page + 1]))
        : ""),
  );
}
async function deskAction(a, id) {
  const x = deskData,
    post = async (path, d, msg = "Сохранено") => {
      await api(path, d);
      await changed(msg);
    };
  if (a === "desk") {
    close();
    view = "desk";
    deskTab = id || "help";
    await load();
    window.scrollTo(0, 0);
    if (deskTab === "school" && data.preferences.optin)
      await api("experiment/guide", {});
    return;
  }
  if (a === "suggest") {
    const f = modal.querySelector("form");
    if (!f.elements.title.value.trim()) throw Error("Введите описание");
    const r = await api("hint", { title: f.elements.title.value });
    if (r.category) f.elements.category.value = r.category;
    $("#suggestion").textContent =
      r.basis + " · проверьте категорию перед сохранением";
    return;
  }
  if (a === "checkout") {
    const r = await api("bills/" + id + "/open", {});
    sessionStorage.setItem("mango.return", id);
    location.assign(r.url);
    return;
  }
  if (a === "report" || a === "category") return monthly(id);
  if (a === "pg") return monthly(...JSON.parse(id));
  if (a === "day")
    return dialog(
      "День сверки",
      field("Дата UTC", "day", 'required type="date"', x.day),
      "Показать",
      async (d) => {
        deskDay = d.day;
        await changed("День выбран");
      },
    );
  if (a === "inspect") return detail(await api("bills/" + id));
  if (a === "experiment") {
    await api("experiment/" + id, {});
    modal.querySelector("[role=alert]").textContent =
      "Не оплачивайте повторно. Дождитесь сверки у продавца.";
    return;
  }
  if (a === "recheck") {
    await api("bills/" + id + "/check", {});
    await load();
    return detail(await api("bills/" + id));
  }
  if (a === "registry")
    return dialog(
      "Сверка с реестром",
      '<p>JSON до 500 строк. Сумма и возврат в копейках. Сверка не меняет статус платежа. Критические расхождения приостанавливают выдачу.</p><pre>{"provider":"tbank","mode":"test","lines":[{"order":"…","shop":"…","remote":"…","amount":100,"refund":0,"currency":"RUB","status":"paid"}]}</pre>' +
        textarea("payload", "Содержимое реестра", 210000) +
        "<details><summary>Период и контрольные итоги</summary><p>Для сравнения редакций укажите день. Смещение в минутах от UTC, например 180 для Москвы. Полный реестр проверяется на пропущенные оплаты.</p>" +
        field("Дата", "day", 'type="date"') +
        field(
          "Смещение в минутах",
          "offset",
          'type="number" min="-720" max="840"',
          "0",
        ) +
        field("Заявлено строк", "count", 'type="number" min="0"') +
        field("Заявлено копеек", "total", 'type="number" min="0"') +
        selectBox("Тип отчёта", "complete", {
          no: "Выборка",
          yes: "Полный день",
        }) +
        "</details>",
      "Сверить",
      async (d) => {
        let body;
        try {
          body = JSON.parse(d.payload);
          if (d.day)
            Object.assign(body, {
              day: d.day,
              offset_minutes: Number(d.offset),
            });
          if (d.complete === "yes") body.complete = true;
          if (d.count !== "") body.declared_count = Number(d.count);
          if (d.total !== "") body.declared_total = Number(d.total);
        } catch {
          throw Error("Проверьте JSON");
        }
        const result = await api("registry", body);
        await load();
        dialog(
          "Итог сверки",
          (result.rows
            ? item(
                result.incomplete
                  ? "Неполный отчёт · проверьте контрольные итоги"
                  : "Загружено",
                result.count + " строк · " + rub(result.total),
              )
            : "") +
            (result.revisions
              ? ["added", "removed", "changed"]
                  .map((k, i) =>
                    item(
                      ["Добавлены", "Исключены", "Исправлены"][i],
                      result.revisions[k].join(", ") || "—",
                    ),
                  )
                  .join("")
              : "") +
            group(
              result.rows || result,
              (r) =>
                item(
                  r.order,
                  r.issues.length
                    ? r.issues.map((k) => discrepancyNames[k]).join(", ")
                    : "Совпадает",
                ) + differences(r.differences),
            ),
        );
      },
    );
  if (a === "verdict") {
    const replay = await api("risk/" + id + "/replay");
    const signal = x.shop.signals.find((f) => String(f.id) === id);
    const canDecide =
      !["resolved", "dismiss"].includes(signal.decision) &&
      !(signal.proposed && signal.reviewer === data.user.name);
    return dialog(
      "Решение по сигналу",
      item(
        signal.evidence,
        "Повтор проверки по сохранённым признакам · v" +
          replay.version +
          " · " +
          (replay.match ? "совпадение" : "не подтверждено"),
      ) +
        differences(replay.differences) +
        (replay.critical
          ? "<p>Для закрытия нужны совпадающие решения двух разных проверяющих. До этого выдача приостановлена.</p>"
          : "") +
        replay.history
          .map(
            (entry) =>
              "<details><summary>Ранее · " +
              stamp(entry.closed) +
              "</summary>" +
              item(
                entry.evidence,
                verdicts[entry.decision] +
                  " · " +
                  [entry.first_reviewer, entry.reviewer]
                    .filter(Boolean)
                    .join(" и "),
              ) +
              differences(entry.differences) +
              "</details>",
          )
          .join("") +
        (canDecide
          ? selectBox(
              "Решение",
              "reason",
              signal.proposed
                ? { [signal.proposed]: verdicts[signal.proposed] }
                : verdicts,
            )
          : ""),
      canDecide ? "Записать" : "",
      async (d) => {
        const reply = await api("risk/" + id, {
          ...d,
          revision: replay.revision,
        });
        await changed(
          reply.pending
            ? "Ожидается решение второго проверяющего"
            : "Решение записано",
        );
      },
    );
  }
  if (a === "ticket")
    return dialog(
      "Новое обращение",
      (id
        ? item(
            "Заказ " + id,
            "Сотрудник увидит сумму, способ оплаты, режим и статус счёта. Ссылка на оплату не передаётся.",
          )
        : selectBox("Тема", "topic", topics)) +
        textarea("body", "Вопрос без реквизитов и кодов"),
      "Отправить",
      async (d) => {
        const form = modal.querySelector("form");
        const t = await threadRequest("support", {
          ...d,
          ...(id ? { topic: "payment", bill: id } : {}),
        });
        if (!t) return;
        await load();
        if (modal.open && form?.isConnected) await showThread(t.id);
      },
    );
  if (a.startsWith("line-")) return lineAction(a.slice(5), id);
  if (a === "thread") return showThread(id, true);
  if (a === "draft") {
    const [tid, version] = id.split("/");
    const field = modal.querySelector("textarea[name=body]");
    if (field?.value.trim())
      throw Error("Чтобы вставить черновик, сначала очистите поле ответа.");
    const t = await threadRequest("support/" + tid);
    if (!t || !field?.isConnected) return;
    if (field.value.trim())
      throw Error("Ваш текст сохранён в поле ответа. Черновик не вставлен.");
    if (!t.draft || t.draft_source?.url.split("/").pop() !== version)
      throw Error("Инструкция изменилась. Обновите обращение.");
    field.value = t.draft;
    field.dataset.guide = version;
    return;
  }
  if (a === "document") {
    const [tid, kind] = id.split("/");
    const path = "support/" + tid + "/documents";
    return dialog(
      docNames[kind],
      textarea("text", "Текст без платёжных реквизитов", 12000),
      "Предпросмотр",
      async (d) => {
        const r = await threadRequest(path, { ...d, kind, preview: true });
        if (!r) return;
        dialog(
          "Проверьте документ",
          "<pre>" + esc(r.text) + "</pre>",
          "Сохранить",
          async () => {
            if (await threadRequest(path, { ...d, kind, preview: false }))
              await showThread(tid);
          },
        );
      },
    );
  }
  if (a === "end") return post("support/" + id + "/close", {});
  if (a === "claim" || a === "route") {
    const t = x.queue.find((r) => r.id === Number(id));
    const path = "support/" + id + "/route";
    if (a === "claim")
      return post(path, {
        agent: data.user.name,
        topic: t.topic,
        revision: t.revision,
      });
    const options = Object.fromEntries([
      ...Object.entries(topics).map(([k, v]) => [
        k + "/",
        v + " · без исполнителя",
      ]),
      ...x.agents.map((g) => [
        g.scope + "/" + g.name,
        topics[g.scope] + " · @" + g.name,
      ]),
    ]);
    return dialog(
      "Назначение",
      selectBox(
        "Очередь и сотрудник",
        "dest",
        options,
        t.topic + "/" + (t.assignee || ""),
      ) +
        selectBox(
          "Резервный исполнитель той же очереди",
          "standby",
          {
            "": "Без резерва",
            ...Object.fromEntries(x.agents.map((g) => [g.name, "@" + g.name])),
          },
          t.standby || "",
        ),
      "Передать",
      (d) => {
        const [topic, agent] = d.dest.split("/");
        return post(path, {
          agent,
          topic,
          standby: d.standby,
          revision: t.revision,
        });
      },
    );
  }
  if (a === "revoke")
    return dialog(
      "Завершить сеанс?",
      id === "all"
        ? "Будут закрыты все сеансы Mango Bank. Выход из Mango ID подтверждается отдельно."
        : "",
      "Завершить",
      async () => {
        await api("security/revoke", { id });
        if (id === "all") {
          login();
          return;
        }
        await changed("Сеанс завершён");
      },
    );
  if (a === "consent")
    return post("privacy", { allow: !data.preferences.optin });
  if (a === "meet") {
    const start = Math.floor(Date.now() / 1800000) + 1;
    const slots = Array.from(
      { length: 336 },
      (_, i) => (start + i) * 1800,
    ).filter(
      (v) =>
        !x.reserved.includes(v) &&
        new Date(v * 1000).getHours() >= 9 &&
        new Date(v * 1000).getHours() < 18,
    );
    if (!slots.length) throw Error("На неделю нет свободных слотов");
    return dialog(
      "Запись на неделю",
      selectBox(
        "Свободное время",
        "time",
        Object.fromEntries(slots.map((v) => [v, stamp(v)])),
      ) +
        selectBox(
          "Способ ответа для менеджера",
          "channel",
          channels,
          x.meetings[0]?.channel,
        ),
      "Забронировать",
      (d) => post("schedule", { at: Number(d.time), channel: d.channel }),
    );
  }
  if (a === "remind")
    return confirmTime("Срок оплаты", "schedule", { bill: id });
  if (a === "cancelReminder" || a === "cancelSlot")
    return post("schedule", { at: 0, bill: id });
  if (a === "lead")
    return dialog(
      "Подключить магазин",
      field(
        "Источник заявки или код партнёра",
        "source",
        'required minlength="2" maxlength="40"',
      ) +
        selectBox("Удобный канал", "channel", contactModes) +
        field("Время связи", "time", 'type="datetime-local" required') +
        '<label><input type="checkbox" required name="allow"> Разрешаю связаться со мной по этой заявке</label><p>Сотрудник увидит логин и пожелания. Контактные данные согласуйте с ним отдельно.</p>',
      "Отправить",
      (d) =>
        post(
          "leads",
          {
            source: d.source,
            channel: d.channel,
            consent: !!d.allow,
            at: Date.parse(d.time) / 1000,
          },
          "Заявки обновлены",
        ),
    );
  if (a === "withdrawLead") return post("leads/" + id, { stage: "withdraw" });
  if (a === "advance")
    return post("leads/" + id, {
      stage: { new: "contact", contact: "test", test: "done" }[
        x.prospects.find((r) => r.id === +id).stage
      ],
    });
  if (a === "lesson") {
    const l = x.lessons.find((l) => l.id === id);
    return dialog(
      l.title,
      "<p>" +
        esc(l.question) +
        "</p>" +
        selectBox("Ваш ответ", "answer", l.answers),
      "Проверить",
      async (d) => {
        const r = await api("lesson", { id, answer: +d.answer });
        if (!r.ok) throw Error("Попробуйте ещё раз");
        await changed("Верно! Урок пройден");
      },
    );
  }
  if (a === "filterJobs")
    return dialog(
      "Отбор вакансий",
      Object.entries({
        role: "Должность",
        team: "Команда",
        city: "Город",
        experience: "Опыт",
        format: "Формат",
        intern: "Стажировка",
      })
        .map(([k, v]) =>
          selectBox(
            v,
            k,
            {
              "": "Все",
              ...Object.fromEntries(
                x.jobs.map((j) => [
                  j[k],
                  k === "intern" ? (j[k] ? "Да" : "Нет") : j[k],
                ]),
              ),
            },
            jobFilter[k],
          ),
        )
        .join(""),
      "Показать",
      async (d) => {
        jobFilter = d;
        await changed("Фильтр применён");
      },
    );
  if (a === "allJobs") {
    jobFilter = {};
    render();
    return;
  }
  if (a === "postJob")
    return dialog(
      "Вакансия",
      field("Должность", "role", "required") +
        field("Команда", "team", "required") +
        field("Город", "city", "required") +
        listBox("Опыт", "experience", [
          "Без опыта",
          "1–3 года",
          "3–6 лет",
          "Более 6 лет",
        ]) +
        listBox("Формат", "format", ["Офис", "Гибрид", "Удалённо"]) +
        '<label><input type="checkbox" name="intern"> Стажировка</label>',
      "Опубликовать в кабинете",
      (d) => post("jobs", { ...d, intern: !!d.intern }),
    );
  if (["archive", "invite", "reject", "withdraw", "apply"].includes(a)) {
    const [jid, applicant] = id.split("/");
    return dialog(
      "Подтвердите действие",
      a === "apply"
        ? "Назначенный рекрутер увидит ваш логин и вакансию."
        : "Статус будет обновлён в Mango Career.",
      "Подтвердить",
      () => post("jobs/" + jid, { action: a, applicant }),
    );
  }
  if (a === "trace")
    return dialog(
      "История операции",
      field("Номер заказа", "code", "required"),
      "Найти",
      async (d) =>
        dialog(
          "События",
          group(await api("trace/" + encodeURIComponent(d.code)), (r) =>
            item(r.event, stamp(r.at) + " · " + r.actor),
          ),
        ),
    );
  if (a === "incident") {
    const ops = x.admin.ops.map((v) => v.name);
    return dialog(
      "Контроль риска",
      selectBox("Область", "area", {
        payment: "Оплата",
        access: "Доступ",
        import: "Импорт",
        restore: "Восстановление",
      }) +
        selectBox("Проверка", "scenario", {
          timeout: "Таймаут",
          duplicate: "Дубль",
          delay: "Задержка",
          denied: "Чужой доступ",
          restore: "Восстановление",
        }) +
        listBox("Ответственный", "owner", ops) +
        listBox("Заместитель", "backup", ops) +
        field("Срок", "due", 'type="datetime-local" required'),
      "Создать",
      (d) => post("incident", { ...d, due: Date.parse(d.due) / 1000 }),
    );
  }
  if (a === "handover" || a === "retested")
    return post("incident/" + id, { action: a });
}
