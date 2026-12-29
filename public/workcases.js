"use strict";

// Each visit owns its DOM. A late response cannot draw over another workspace.
async function workcases(root, tx = "", selected = 0, filter = "active") {
  const panel = document.createElement("div");
  panel.className = "wc";
  panel.innerHTML = '<p role="status">Загружаем заявки…</p>';
  root.replaceChildren(panel);
  const current = () => panel.isConnected && root.contains(panel);
  const button = (name, label, value = "", cls = "") =>
    `<button type="button" class="${cls}" data-wc="${name}" data-value="${esc(value)}">${esc(label)}</button>`;
  const back = button("list", "← В очередь");
  let q, item;
  try {
    [q, item] = await Promise.all([
      api("workcases"),
      selected ? api("workcases/" + selected) : null,
    ]);
  } catch (e) {
    if (current()) {
      panel.innerHTML =
        '<p role="alert"></p>' + button("list", "Обновить очередь");
      panel.querySelector("button").onclick = () => workcases(root);
      fail(e);
    }
    return;
  }
  if (!current()) return;
  const when = (t) =>
    new Date(t * 1000).toLocaleString("ru-RU", {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  const local = (t) => {
    const d = new Date(t * 1000);
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 16);
  };
  const select = (label, name, options, value = "", required = true) =>
    `<label>${esc(label)}<select name="${name}" ${required ? "required" : ""}>
    ${Object.entries(options)
      .map(
        ([k, v]) =>
          `<option value="${esc(k)}" ${k === value ? "selected" : ""}>${esc(v)}</option>`,
      )
      .join("")}</select></label>`;
  const timeField = (name, title, value, required = true) =>
    `<label>${esc(title)}<input type="datetime-local" name="${name}" ${required ? "required" : ""}
      value="${value ? local(value) : ""}" ${name === "slot" ? 'step="1800"' : ""}></label>`;
  const checkboxes = (kind, checked = []) =>
    `<fieldset class="wc-checks"><legend>Подтверждения</legend>
      ${Object.entries(q.checklists[kind])
        .map(
          ([key, label]) =>
            `<label><input type="checkbox" name="checks" value="${esc(key)}"
        ${checked.includes(key) ? "checked" : ""}>${esc(label)}</label>`,
        )
        .join("")}</fieldset>`;
  const appointment = () =>
    timeField("slot", "Начало встречи", (Math.floor(q.now / 1800) + 1) * 1800) +
    "<small>Встреча длится 30 минут. Выберите начало часа или половину часа по местному времени.</small>";
  const documents = (k, x) =>
    checkboxes(k, x?.checks) +
    (k === "mortgage"
      ? timeField(
          "valid_until",
          "Подтверждение действует до",
          x?.valid_until,
          !!x,
        )
      : "") +
    "<small>Если комплект неполный, заявка вернётся на доработку с перечнем недостающих полей.</small>";
  const agents = (kind) =>
    Object.fromEntries(
      q.agents
        .filter((a) => a.team === q.kinds[kind].team)
        .map((a) => [a.name, "@" + a.name]),
    );
  const candidates = Object.fromEntries(
    (item?.candidates || []).map((name) => [name, "@" + name]),
  );
  const role = (x) =>
    x.mine ? "Моя заявка" : q.auditor ? "Ревизия" : "Назначено мне";
  const person = (n) => (n ? "@" + n : "Не назначен");
  const status = (x) =>
    `<span class="wc-state ${x.overdue ? "wc-late" : ""}">${esc(q.states[x.state])}${x.overdue ? " · Просрочено" : ""}</span>`;
  const eventNames = {
    contacted: "Повторный контакт состоялся",
    create: "Заявка создана",
    assign: "Сменился исполнитель",
    accept: "Взято в работу",
    channel: "Изменён канал связи",
    amend: "Сведения поданы повторно",
    send_back: "Возвращено на доработку",
    close: "Заявка завершена",
    cancel: "Заявка отменена",
    reschedule: "Встреча перенесена",
    issue: "Учебная карта выдана",
    receive: "Получение подтверждено",
    fix: "Исправление зарегистрировано",
    verify: "Исправление проверено",
    reopen: "Инцидент открыт повторно",
    withdraw: "Согласие отозвано",
  };
  const boardFilters = {
    active: ["Открыты", (x) => !x.closed],
    overdue: ["Просрочены", (x) => x.overdue],
    closed: ["Архив", (x) => !!x.closed],
    followup: ["Напоминания", (x) => !!x.followup && x.consent],
  };
  function board() {
    const choices = Object.entries(boardFilters)
      .map(
        ([key, [label, match]]) =>
          `<button type="button" data-wc="filter" data-value="${key}" aria-pressed="${filter === key}">
        ${label} <b>${q.items.filter(match).length}</b>
      </button>`,
      )
      .join("");
    const list = q.items.filter(boardFilters[filter][1]);
    if (filter === "followup") list.sort((a, b) => a.followup - b.followup);
    const empty = {
      active: "Здесь появятся ваши заявки и поручения.",
      closed: "Пока нет завершённых или отменённых заявок.",
      overdue: "Просроченных заявок нет.",
      followup: "Нет согласованных повторных контактов.",
    };
    panel.innerHTML = `<section class="work-panel">
      <div class="wc-heading"><h2>Очередь заявок</h2><div class="work-actions">
      ${button("list", "Обновить")}${q.auditor ? "" : button("new", "Новая заявка", "", "primary")}</div></div>
      <p class="hint">${
        q.auditor
          ? "Режим ревизора. Доступна только история учебных дел."
          : "Сотрудник видит тему заявки и историю действий. Баланс и реквизиты остаются у вас."
      }</p>
      <div class="wc-filters" role="group" aria-label="Фильтр заявок">${choices}</div>
      <div class="wc-rows">${
        list
          .map(
            (x) => `
        <button type="button" class="wc-row" data-wc="open" data-value="${x.id}">
          <span><small>№ ${x.id} · ${role(x)}</small>
          <b>${esc(q.kinds[x.kind].label)} · ${esc(q.kinds[x.kind].topics[x.topic])}</b>
          <small>${esc(person(x.agent))} · ${
            filter === "followup"
              ? "Связаться " + when(x.followup)
              : x.closed
                ? "Завершено " + when(x.closed)
                : "До " + when(x.due)
          }</small></span>
          ${status(x)}</button>`,
          )
          .join("") || `<p class="wc-empty">${empty[filter]}</p>`
      }</div>
      </section><div role="alert"></div>`;
  }
  function createFields(k) {
    const config = q.kinds[k];
    const available = agents(k);
    const subject =
      k === "equipment" ? "Объект" : k === "document" ? "Документ" : "Тема";
    let fields = select(subject, "topic", config.topics);
    if (k === "support" || k === "diagnostic") {
      const operations = Object.fromEntries(
        q.operations.map((o) => [
          o.tx,
          `${o.day} · ${o.category} · …${o.tx.slice(-8)}`,
        ]),
      );
      if (tx && !Object.hasOwn(operations, tx))
        operations[tx] = "Операция …" + tx.slice(-8);
      fields +=
        select(
          "Операция",
          "tx",
          {
            "": "Выберите запись",
            ...operations,
            manual: "Ввести номер вручную",
          },
          tx,
        ) +
        '<label data-wc-manual hidden>Номер операции<input name="manual" maxlength="128" autocomplete="off" disabled></label>' +
        select("Канал связи", "channel", q.channels);
    }
    if (["mortgage", "profile"].includes(k)) fields += documents(k);
    if (k === "meeting") fields += appointment();
    if (k === "task")
      fields += timeField("due", "Срок исполнения", q.now + 86400);
    if (k === "consult")
      fields +=
        '<label class="wc-consent"><input name="consent" type="checkbox">Согласен на напоминание о продукте после консультации</label>';
    fields += select(
      k === "document" ? "Получатель" : "Исполнитель",
      "agent",
      { "": "Назначить позже", ...available },
      "",
      false,
    );
    const instructions = {
      profile:
        "Проверяется только учебная анкета. Решение не снимает приостановку перевода.",
      meeting:
        "Для выдачи сотруднику нужно принять дело и сверить комплект во время встречи.",
      incident:
        "Время обнаружения фиксируется при регистрации. Исправление и его проверку оформляет другой участник.",
      document:
        "Получатель подтверждает передачу один раз. Вложения не требуются.",
      support:
        "Если по операции уже открыт вопрос, продолжите в той же заявке.",
      diagnostic:
        "Оператор увидит код учебного сценария и инструкцию. Сумма и номер операции останутся у вас.",
      equipment:
        "Простой отсчитывается от регистрации заявки до её завершения.",
    };
    return `<div class="wc-fields">${fields}</div>
      ${
        Object.keys(available).length
          ? ""
          : `<p class="hint">Нет доступного исполнителя. Можно создать дело и назначить сотрудника с ролью agent/${esc(config.team)} позже.</p>`
      }
      ${instructions[k] ? `<p class="hint">${instructions[k]}</p>` : ""}
      ${k !== "meeting" && k !== "task" ? `<small>На исполнение отводится ${config.hours} ч.</small>` : ""}`;
  }
  function create() {
    const kinds = Object.fromEntries(
      Object.entries(q.kinds).map(([k, v]) => [k, v.label]),
    );
    panel.innerHTML = `<section class="work-panel">${back}
      <h2>Новая заявка</h2><p class="hint">Используйте только учебные сведения.</p>
      <form data-wc-form="create">${select("Тип заявки", "kind", kinds)}
        <div data-wc-fields>${createFields("support")}</div>
        <div role="alert"></div><div class="work-actions">
        <button type="submit" class="primary">Создать заявку</button></div>
      </form></section>`;
  }
  function actionFields(a) {
    const k = item.kind;
    if (a === "assign")
      return (
        select("Новый исполнитель", "agent", {
          "": "Выберите сотрудника",
          ...candidates,
        }) +
        '<p class="hint">История и срок сохранятся. Прежний исполнитель потеряет доступ.</p>'
      );
    if (a === "channel")
      return select(
        "Канал связи",
        "channel",
        Object.fromEntries(
          Object.entries(q.channels).filter(([key]) => key !== item.channel),
        ),
      );
    if (a === "amend") return documents(k, item);
    if (a === "issue")
      return (
        checkboxes(k) +
        '<p class="hint">После подтверждения выдачу нельзя повторить или отменить.</p>'
      );
    if (a === "reschedule") return appointment();
    if (q.reasons[a])
      return select("Причина", "reason", {
        "": "Выберите причину",
        ...q.reasons[a],
      });
    if (a === "fix" || a === "close")
      return (
        select("Результат", "reason", {
          "": "Выберите результат",
          ...q.kinds[k].results,
        }) +
        (k === "consult" && item.consent
          ? "<div data-wc-followup hidden>" +
            timeField(
              "followup",
              "Повторный контакт (необязательно)",
              null,
              false,
            ) +
            "</div>"
          : "")
      );
    return "";
  }
  function actionForm(a) {
    const label =
      a === "assign" && !item.agent ? "Назначить сотрудника" : q.labels[a];
    return `<form data-wc-form="${a}">
      ${actionFields(a)}<div role="alert"></div>
      <div class="work-actions"><button type="submit" class="primary">${esc(label)}</button>
      ${button("skip", "Назад")}</div></form>`;
  }
  function timeline(x) {
    return `<ol class="wc-timeline">${x.events
      .slice()
      .reverse()
      .map((e) => {
        const reason =
          q.kinds[x.kind].results[e.reason] ||
          q.reasons[e.action]?.[e.reason] ||
          q.reasons.send_back[e.reason];
        const details = [
          q.states[e.state],
          reason,
          e.agent &&
            e.actor !== e.agent &&
            (x.kind === "incident" ? e.agent : "Исполнитель @" + e.agent),
          e.channel && q.channels[e.channel],
          e.slot && "Встреча " + when(e.slot),
          e.valid_until && "Подтверждение до " + when(e.valid_until),
          e.followup && "Повторный контакт " + when(e.followup),
        ];
        if (x.kind === "consult")
          details.push(e.consent ? "Согласие есть" : "Без согласия");
        if (e.checks.length)
          details.push(e.checks.map((k) => q.checklists[x.kind][k]).join(", "));
        return `<li><small>${when(e.at)} · ${esc(e.actor)}</small><b>${esc(eventNames[e.action])}</b>
        <small>${esc(details.filter(Boolean).join(" · "))}</small></li>`;
      })
      .join("")}</ol>`;
  }
  function detail(x) {
    const kind = q.kinds[x.kind];
    const result =
      kind.results[x.result] ||
      q.reasons.cancel[x.result] ||
      eventNames[x.result];
    const facts = [
      ["Отправитель", x.kind === "document" && person(x.owner)],
      [x.kind === "document" ? "Получатель" : "Исполнитель", person(x.agent)],
      ["Срок", when(x.due)],
      [x.kind === "incident" ? "Обнаружено" : "Создано", when(x.created)],
      ["Канал", q.channels[x.channel]],
      ["Моя операция", x.tx],
      ["Встреча", x.slot && when(x.slot)],
      ["Действует до", x.valid_until && when(x.valid_until)],
      [
        "Простой",
        x.downtime != null
          ? Math.floor(x.downtime / 60) + " мин " + (x.downtime % 60) + " с"
          : "",
      ],
      ["Результат", result],
      ["Повторный контакт", x.followup && when(x.followup)],
      [
        "Согласие на напоминание",
        x.kind === "consult" && (x.consent ? "Есть" : "Нет"),
      ],
    ];
    const available = x.actions.filter(
      (a) => a !== "assign" || Object.keys(candidates).length,
    );
    const buttons = available
      .map((a) =>
        button(
          "action",
          a === "assign" && !x.agent ? "Назначить сотрудника" : q.labels[a],
          a,
          [
            "accept",
            "close",
            "fix",
            "verify",
            "amend",
            "issue",
            "receive",
          ].includes(a)
            ? "primary"
            : "",
        ),
      )
      .join("");
    panel.innerHTML = `<section class="work-panel">
      <div class="wc-heading">${back}${button("open", "Обновить", x.id)}</div>
      <div class="wc-heading"><h2>№ ${x.id} · ${esc(kind.label)}</h2>${status(x)}</div>
      <p>${esc(kind.topics[x.topic])} · ${role(x)}</p>
      <dl class="wc-facts">${facts
        .filter(([, val]) => val)
        .map(
          ([key, val]) => `<div><dt>${esc(key)}</dt><dd>${esc(val)}</dd></div>`,
        )
        .join("")}</dl>
      ${x.tip ? `<p class="hint"><b>${esc(x.tip[0])}</b> · ${esc(x.tip[1])}</p>` : ""}
      ${x.missing.length && !x.closed ? `<p class="wc-warning">${x.kind === "meeting" ? "Для выдачи потребуется" : "Нужно дополнить"} — ${esc(x.missing.join(", "))}.</p>` : ""}
      ${!x.agent && !x.closed ? `<p class="hint">Ожидается назначение сотрудника очереди ${esc(x.team)}.</p>` : ""}
      ${q.auditor ? '<p class="hint">Ревизор может только просматривать заявку.</p>' : ""}
      <div class="work-actions" data-wc-buttons>${buttons}</div><div data-wc-edit></div>
      <h3>История заявки</h3>${timeline(x)}</section>`;
  }
  panel.addEventListener("change", (e) => {
    const t = e.target;
    if (t.name === "kind")
      panel.querySelector("[data-wc-fields]").innerHTML = createFields(t.value);
    if (t.name === "tx") {
      const manual = panel.querySelector("[data-wc-manual]");
      manual.hidden = t.value !== "manual";
      manual.querySelector("input").disabled = manual.hidden;
      manual.querySelector("input").required = !manual.hidden;
    }
    if (t.name === "reason") {
      const f = panel.querySelector("[data-wc-followup]");
      if (f) {
        f.hidden = t.value !== "interested";
        f.querySelector("input").disabled = f.hidden;
      }
    }
  });
  panel.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-wc]");
    if (!b || b.disabled) return;
    const { wc, value } = b.dataset;
    if (wc === "new") create();
    if (wc === "list") workcases(root, "", 0, filter);
    if (wc === "open") workcases(root, "", Number(value), filter);
    if (wc === "filter") {
      filter = value;
      board();
    }
    if (wc === "action" || wc === "skip") {
      const edit = panel.querySelector("[data-wc-edit]");
      panel.querySelector("[data-wc-buttons]").hidden = wc === "action";
      edit.innerHTML = wc === "action" ? actionForm(value) : "";
      edit.querySelector("input, select, button")?.focus();
    }
  });
  panel.addEventListener("submit", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const form = e.target,
      a = form.dataset.wcForm;
    const submit = form.querySelector("button[type=submit]");
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      const fields = new FormData(form);
      const payload = Object.fromEntries(fields);
      if (payload.tx === "manual") payload.tx = payload.manual;
      delete payload.manual;
      if (form.querySelector("[name=checks]"))
        payload.checks = fields.getAll("checks");
      if (form.querySelector("[name=consent]"))
        payload.consent = fields.has("consent");
      for (const key of ["slot", "valid_until", "due", "followup"]) {
        if (!payload[key]) delete payload[key];
        else payload[key] = new Date(payload[key]).getTime() / 1000;
      }
      if (a !== "create")
        Object.assign(payload, { action: a, revision: item.revision });
      const r = await api(
        a === "create" ? "workcases" : "workcases/" + item.id,
        payload,
      );
      if (!current()) return;
      const alert = root.closest(".work")?.querySelector("#work-alert");
      if (alert) alert.textContent = "";
      message(
        r.existing
          ? "По этой операции уже есть открытая заявка"
          : eventNames[a],
      );
      const away = a === "assign" && !item.mine;
      await workcases(root, "", away ? 0 : r.id, filter);
    } catch (err) {
      if (current()) fail(err);
    } finally {
      submit.disabled = false;
    }
  });
  if (item) detail(item);
  else if (tx && !q.auditor) create();
  else board();
}
