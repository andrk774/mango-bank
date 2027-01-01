"use strict";

// Mounted by the workspace. Keep every request and event bound to this shop.
async function shiftbook(root) {
  const owner = data.owner,
    actor = data.user.name;
  if (!owner) {
    root.innerHTML =
      '<p class="hint">Для работы с кассой выберите доступный магазин.</p>';
    return;
  }
  const state = await api("shiftbook");
  if (!root.isConnected || data?.owner !== owner || state.actor !== actor)
    return;
  const modes = { demo: "Демо", test: "Тест", live: "Рабочие счета" };
  const kinds = {
    receipt: "Приход",
    expense: "Расход",
    correct: "Исправление",
    count: "Пересчёт",
  };
  const statuses = {
    pending: "Ожидает оплаты",
    unknown: "Статус не подтверждён",
    paid: "Оплачен",
    cancelled: "Отменён",
    partial_refund: "Частичный возврат",
    refunded: "Полный возврат",
  };
  const groups = {
    issued: "Выставлено",
    paid: "Оплачено",
    awaiting: "Ожидают",
    overdue: "Просрочено",
    cancelled: "Отменено",
    refunds: "С возвратом",
    review: "К сверке",
    incomplete: "Сегодня",
  };
  const tabs = {
    cash: "Смена",
    bills: "Счета",
    ...(state.can_payroll ? { pay: "Реестры" } : {}),
  };
  const when = (t) =>
    new Date(t * 1000).toLocaleString("ru-RU", {
      dateStyle: "short",
      timeStyle: "short",
    });
  const sum = (n) => (n == null ? "Нет данных" : rub(n));
  const options = (values, choice) =>
    Object.entries(values)
      .map(
        ([key, label]) =>
          `<option value="${esc(key)}"${String(choice) === key ? " selected" : ""}>${esc(label)}</option>`,
      )
      .join("");
  const button = (action, text, id = "", primary = false) =>
    `<button type="button" data-sb="${action}" data-ref="${esc(id)}" class="${primary ? "primary" : "sb-button"}">${esc(text)}</button>`;
  const submit = (text) =>
    `<button type="submit" class="primary">${esc(text)}</button>`;
  const amount = (label) =>
    `<label>${label}, ₽<input name="amount" inputmode="decimal" maxlength="14" placeholder="0,00" required></label>`;
  const reason = (required) =>
    `<label>${required ? "Основание" : "Причина расхождения"}<input name="reason" maxlength="160" ${required ? "required" : 'placeholder="Если есть разница"'}></label>`;
  const metric = (label, value) =>
    `<div><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`;
  const line = (header, note, right = "") =>
    `<div class="sb-row"><div><b>${esc(header)}</b><small>${esc(note)}</small></div>${right}</div>`;
  const kopecks = (raw) => {
    const clean = raw.trim().replace(",", ".");
    if (!/^\d{1,9}(?:\.\d{1,2})?$/.test(clean))
      throw Error("Укажите рубли и не более двух знаков после запятой");
    const [whole, fraction = ""] = clean.split(".");
    return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  };

  const section = document.createElement("section");
  section.className = "shiftbook";
  root.replaceChildren(section);
  section.innerHTML = `
    <div class="sb-head">
      <div class="sb-tabs" role="group" aria-label="Касса и отчёты">
        ${Object.entries(tabs)
          .map(([k, v]) => button("tab", v, k))
          .join("")}
      </div>
      ${button("refresh", "Обновить")}
    </div>
    <p class="hint">@${esc(owner)} · Учебные смены и реестры. Деньги по счетам не перемещаются.</p>
    <div class="sb-alert" role="alert"></div>
    <div class="sb-content"></div>`;
  const content = section.querySelector(".sb-content");
  const alert = section.querySelector(".sb-alert");
  let tab = "cash",
    report = null,
    filter = "issued",
    page = 0,
    busy = false;
  let preview = null,
    archive = null;
  const active = () =>
    section.isConnected && data?.owner === owner && data?.user.name === actor;
  const path = (suffix) => "shiftbook" + suffix;
  const request = (suffix, body) => api(path(suffix), body, owner);

  let handoff=null;
  function cashPanel() {
    const c = archive || state.cash;
    const readOnly = !state.can_cash || archive;
    const advice = `<section class="work-panel">
      <h3>Справка по счёту</h3><p class="hint">В разделе «Счета» можно выбрать номер из списка.</p>
      <form data-sb="consult"><label>Номер счёта<input name="id" maxlength="64" required></label>${submit("Узнать статус")}</form>
      <div data-answer aria-live="polite"></div></section>`;
    const archiveList = `<section class="work-panel">
      <h3>Закрытые смены</h3>
      ${
        state.history
          .map((x) =>
            line(
              "Смена № " + x.id,
              when(x.closed) + " · @" + x.closed_by,
              button("archive", "Журнал", x.id),
            ),
          )
          .join("") || '<p class="hint">Пока ни одной закрытой смены.</p>'
      }</section>`;
    let main = "";
    if (!c) {
      main = `<h3>Касса свободна</h3>
        ${
          state.can_cash
            ? `<p class="hint">Пересчитайте наличные до начала работы. Допустим нулевой остаток.</p>
          ${handoff ? '<p>По предыдущей смене '+sum(handoff.expected)+' · первый пересчёт '+sum(handoff.first)+' · расхождение '+sum(handoff.difference)+'</p>':""}
          <form data-sb="open">${amount("На начало смены")}${handoff?reason(false):""}${submit(state.history.length&&!handoff?"Сверить свой пересчёт":"Открыть смену")}</form>`
            : '<p class="hint">Доступны справка и просмотр журнала. Открыть смену может кассир.</p>'
        }`;
    } else {
      const movements = c.events.filter((x) =>
        ["receipt", "expense"].includes(x.kind),
      );
      const choices = Object.fromEntries(
        movements.map((x) => [
          x.id,
          `№ ${x.id} · ${kinds[x.kind]} · ${sum(c.amounts[x.id])} · ${x.reason}`,
        ]),
      );
      main = `<div class="sb-head"><h3>Смена № ${c.id}</h3>${archive ? button("current", "К текущей смене") : ""}</div>
        <p class="hint">Открыта ${when(c.opened)} · @${esc(c.opened_by)} · На начало ${sum(c.opening)}
        ${archive ? `<br>Закрыта ${when(c.closed)} · @${esc(c.closed_by)}` : ""}</p>
        ${(c.handoff||[]).map(x=>"<p>От смены № "+x.previous+" · ожидали "+sum(x.expected)+" · первый пересчёт "+sum(x.counted)+" · "+esc(x.reason)+"</p>").join("")}
        <div class="sb-metrics">
          ${metric("По журналу", sum(c.expected))}
          ${metric("Наличные", c.actual == null ? "Пересчитайте" : sum(c.actual))}
          ${metric("Расхождение", c.difference == null ? "—" : sum(c.difference))}
        </div>
        ${c.unmatched.length ? `<p class="sb-warn">Без сверки · ${c.unmatched.map((n) => "№ " + n).join(", ")}</p>` : ""}
        ${c.difference ? `<p class="sb-warn">Проверьте остаток и записи журнала. Указанная причина — ${esc(c.events.at(-1).reason)}.</p>` : ""}
        ${
          readOnly
            ? ""
            : `
          <form data-sb="move" class="sb-fields">
            <label>Операция<select name="kind">${options({ receipt: "Приход", expense: "Расход", safe: "В сейф" })}</select></label>
            ${amount("Сумма")}${reason(true)}${submit("Внести запись")}
          </form>
          ${
            movements.length
              ? `<details><summary>Исправить запись</summary>
            <form data-sb="correct">
            <label>Операция<select name="entry">${options(choices)}</select></label>
            ${amount("Верная сумма")}${reason(true)}
            <p class="hint">Укажите 0 для отмены. Исходная запись останется в журнале.</p>
            ${submit("Сохранить исправление")}</form></details>`
              : ""
          }
          <h4>Сверка наличных</h4>
          <form data-sb="count" class="sb-fields">${amount("Фактически")}${reason(false)}${submit("Сверить")}</form>
          ${c.difference === 0 ? `<div class="sb-head"><p>Остатки сходятся.</p>${button("close", "Закрыть смену", "", true)}</div>` : ""}
        `
        }
        ${c.safe.length ? "<h4>Сверка передач в сейф</h4>" + c.safe.map(m =>
          "<p>№ "+m.entry+" · "+sum(m.amount)+" · "+(m.accepted?"Принял @"+esc(m.receiver):"Нет отметки приёма")+"</p>"+
          (!m.accepted && state.can_cash && m.actor !== data.user.name ? button("safe","Подтвердить приём",String(m.entry)):"")
        ).join(""):""}
        <h4>Журнал смены</h4>
        ${
          c.events
            .slice()
            .reverse()
            .map((x) =>
              line(
                `№ ${x.id} · ${kinds[x.kind]}${x.entry ? " № " + x.entry : ""} · ${sum(x.amount)}`,
                [
                  when(x.at),
                  "@" + x.actor,
                  x.reason,
                  x.kind === "count"
                    ? "Расхождение " + sum(x.difference)
                    : "Изменение " + sum(x.delta),
                  "Остаток " + sum(x.expected),
                ]
                  .filter(Boolean)
                  .join(" · "),
              ),
            )
            .join("") || '<p class="hint">Операций пока нет.</p>'
        }`;
    }
    return `<div class="sb-columns"><section class="work-panel">${main}</section>
      <div class="sb-stack">${advice}${archiveList}</div></div>`;
  }

  function reportPanel() {
    const r = report;
    const rows = r.rows.filter((x) => filter === "issued" || x[filter]);
    const zones = Object.fromEntries(
      [0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((h) => [h * 60, "UTC+" + h]),
    );
    return `<section class="work-panel">
      <h3>Воронка счетов</h3>
      <p class="hint">По дате выставления и текущему статусу. В оплату входят счета с возвратами. Просрочка наступает через 24 часа ожидания.</p>
      <form data-sb="report" class="sb-period">
        <label>С<input type="date" required name="start" value="${r.start}"></label>
        <label>По<input type="date" required name="end" value="${r.end}"></label>
        <label>Часовой пояс<select name="offset_minutes">${options(zones, r.offset_minutes)}</select></label>
        <label>Счета<select name="mode">${options(modes, r.mode)}</select></label>
        ${submit("Показать")}
      </form>
      <p data-period-note hidden class="sb-warn">Параметры изменились. Нажмите «Показать», чтобы обновить отчёт и выгрузку.</p>
      <div class="sb-head">
        <p class="hint">${r.start} — ${r.end} · ${zones[r.offset_minutes]} · ${modes[r.mode]} · RUB<br>Обновлено ${when(r.updated)} по времени устройства</p>
        ${state.can_export ? button("export", "Скачать весь отчёт CSV") : ""}
      </div>
      ${r.incomplete ? '<p class="sb-warn">Последний день ещё идёт. Его счета показаны отдельно в фильтре «Сегодня».</p>' : ""}
      <div class="sb-metrics">${metric("Оплачено", sum(r.gross))}${metric("Возвращено", sum(r.refund))}${metric("После возвратов", sum(r.net))}</div>
      ${r.unknown_net ? `<p class="sb-warn">Только известные суммы. Без точного возврата · ${r.unknown_net}.</p>` : ""}
      <div class="sb-filters">${Object.entries(groups)
        .filter(([k]) => k !== "incomplete" || r.incomplete)
        .map(
          ([k, v]) =>
            `<button type="button" data-sb="filter" data-ref="${k}" aria-pressed="${k === filter}">${v} <b>${r.counts[k]}</b></button>`,
        )
        .join("")}</div>
      <h4>${groups[filter]} · ${rows.length}</h4>
      ${
        rows
          .slice(page * 25, (page + 1) * 25)
          .map((x) =>
            line(
              `${x.title} · ${x.overdue ? "Просрочен" : statuses[x.status]}`,
              [
                x.created.slice(0, 16).replace("T", " "),
                x.gateway,
                x.id,
                "Сумма " + sum(x.amount),
                x.refunds && "Возврат " + sum(x.refund),
                x.paid && "Итог " + sum(x.net),
                ...x.issues,
              ]
                .filter(Boolean)
                .join(" · "),
              button("consult", "Справка", x.id),
            ),
          )
          .join("") || '<p class="hint">Счетов с такими условиями нет.</p>'
      }
      <div class="work-actions">${page ? button("page", "Назад", page - 1) : ""}
      ${(page + 1) * 25 < rows.length ? button("page", "Далее", page + 1) : ""}</div>
    </section>`;
  }

  const registryRows = (rows) =>
    `<div class="sb-scroll">${Object.entries(rows)
      .map(([code, value]) => line(code, sum(value)))
      .join("")}</div>`;

  function payPanel() {
    const approved = state.registry.filter((r) => r.approved);
    const updated = Math.max(
      0,
      ...state.registry.map((r) => r.approved || r.created),
    );
    return `<div class="sb-columns">
      <section class="work-panel">
        <h3>Проверить реестр выплат</h3>
        <p class="hint">До 500 учебных строк. В CSV используйте коды TEST-001 и суммы в копейках. Не загружайте персональные данные.</p>
        <form data-sb="preview">
          <input name="file" hidden aria-label="Файл CSV" type="file" accept=".csv,text/csv">
          <div class="work-actions">${button("choose", "Выбрать файл CSV")}<small data-file>Или вставьте текст ниже</small></div>
          <label>Содержимое CSV<textarea name="text" required maxlength="30000" rows="5" placeholder="code;kopecks&#10;TEST-001;12000"></textarea></label>
          ${amount("Контрольная сумма")}
          <div class="work-actions">${submit("Проверить строки")}${button("example", "Вставить пример")}</div>
        </form>
        <div data-preview aria-live="polite"></div>
      </section>
      <section class="work-panel">
        <h3>Журнал реестров</h3>
        <p class="hint">Проверяет второй участник с правом на реестры. Согласование учебное, выплаты не отправляются.</p>
        <div class="sb-metrics">${metric("На проверке", state.registry.length - approved.length)}
          ${metric("Согласовано", approved.length)}${metric(
            "Строк принято",
            approved.reduce((n, r) => n + r.count, 0),
          )}</div>
        <p class="hint">${updated ? "Обновлено " + when(updated) : "Пока ничего не импортировано."}</p>
        ${state.registry
          .map(
            (
              r,
            ) => `<details><summary>№ ${r.id} · ${sum(r.total)} · ${r.approved ? "Согласован" : "На проверке"}</summary>
          <p>Строк · ${r.count}<br>Автор @${esc(r.author)} · ${when(r.created)}</p>
          ${registryRows(r.rows)}
          ${
            r.approved
              ? `<p>Согласовал @${esc(r.approved_by)} · ${when(r.approved)}</p>`
              : r.author === actor
                ? '<p class="hint">Автор не может согласовать свой реестр.</p>'
                : button("approve", "Согласовать реестр", r.id, true)
          }</details>`,
          )
          .join("")}
      </section></div>`;
  }

  function render() {
    if (!active()) return;
    for (const b of section.querySelectorAll('[data-sb="tab"]'))
      b.setAttribute("aria-pressed", String(b.dataset.ref === tab));
    preview = null;
    content.innerHTML =
      tab === "cash" ? cashPanel() : tab === "pay" ? payPanel() : reportPanel();
  }

  function invalidate() {
    preview = null;
    content.querySelector("[data-preview]")?.replaceChildren();
  }

  const query = () =>
    new URLSearchParams({
      start: report.start,
      end: report.end,
      offset_minutes: report.offset_minutes,
      mode: report.mode,
    });

  async function consult(id) {
    const b = await request("/consult/" + encodeURIComponent(id));
    content.querySelector("[data-answer]").innerHTML = line(
      b.title + " · " + sum(b.amount),
      [
        modes[b.mode],
        statuses[b.status],
        when(b.created),
        b.refund && "Возврат " + sum(b.refund),
      ]
        .filter(Boolean)
        .join(" · "),
    );
  }

  async function action(name, ref, fields) {
    if (name === "tab" || name === "refresh") {
      const next = ref || tab;
      if (next === "bills") {
        report = await request("/report" + (report ? "?" + query() : ""));
        filter = "issued";
        page = 0;
      } else {
        Object.assign(state, await request(""));
        archive = null;
      }
      tab = next;
    } else if (name === "archive") {
      archive = await request("/shifts/" + ref);
    } else if (name === "current") {
      archive = null;
    } else if (name === "consult") {
      if (ref) {
        tab = "cash";
        archive = null;
        render();
        content.querySelector('[name="id"]').value = ref;
      }
      return consult(ref || fields.id.trim());
    } else if (name === "open") {
      const opening=kopecks(fields.amount);
      if(state.history.length && !handoff){
        handoff=await request("/handoff",{opening});
        render();
        content.querySelector('[data-sb=open] [name=amount]').value=fields.amount;
        return;
      }
      state.cash = await request("/shifts", {opening,previous:handoff?.previous,reason:fields.reason||""});
      handoff=null;
      message("Смена открыта");
    } else if (name==="safe") {
      const updated=await request("/shifts/"+(archive||state.cash).id+"/safe/"+ref,{});
      if(archive)archive=updated;
      else state.cash=updated;
      message("Передача принята");
    } else if (["move", "correct", "count", "close"].includes(name)) {
      const body = { kind: fields.kind || name, revision: state.cash.revision };
      if (body.kind==="safe") {body.kind="expense";body.to_safe=true;}
      if (name !== "close")
        Object.assign(body, {
          amount: kopecks(fields.amount),
          reason: fields.reason.trim(),
        });
      if (name === "correct") body.entry = Number(fields.entry);
      const updated = await request("/shifts/" + state.cash.id, body);
      if (updated.closed) {
        handoff=null;
        state.history.unshift(updated);
        state.cash = null;
        message("Смена закрыта");
      } else {
        state.cash = updated;
        message(
          updated.difference ? "Расхождение записано" : "Запись сохранена",
        );
      }
    } else if (name === "report") {
      report = await request("/report?" + new URLSearchParams(fields));
      filter = "issued";
      page = 0;
    } else if (name === "filter") {
      filter = ref;
      page = 0;
    } else if (name === "page") {
      page = Number(ref);
    } else if (name === "export") {
      const params = query();
      params.set("revision", report.revision);
      const file = await api(
        path("/report.csv?") + params,
        undefined,
        owner,
        undefined,
        async (r) => {
          if (!r.headers.get("content-type")?.startsWith("text/csv"))
            throw Error("Отчёт недоступен");
          return r.blob();
        },
      );
      if (!active()) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = `mango-${report.mode}-${report.start}-${report.end}.csv`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      return message(
        "Весь отчёт передан браузеру. Суммы в CSV указаны в копейках.",
      );
    } else if (name === "choose") {
      return content.querySelector('input[name="file"]').click();
    } else if (name === "example") {
      invalidate();
      const form = content.querySelector("form");
      form.elements.file.value = "";
      content.querySelector("[data-file]").textContent = "Учебный пример";
      form.elements.text.value = "code;kopecks\nTEST-001;12000\nTEST-002;3000";
      form.elements.amount.value = "150,00";
      return;
    } else if (name === "preview") {
      invalidate();
      const body = { text: fields.text, expected: kopecks(fields.amount) };
      const result = await request("/preview", body);
      const form = content.querySelector("form");
      if (
        form.elements.text.value !== fields.text ||
        form.elements.amount.value !== fields.amount
      )
        return;
      preview = result.proof && { ...body, proof: result.proof };
      content.querySelector("[data-preview]").innerHTML = `
        <p class="hint">Проверено ${when(result.checked)}</p>
        <div class="sb-metrics">${metric("Корректно", result.count)}${metric("Пропущено", result.skipped)}
          ${metric("Сумма", sum(result.total))}</div>
        ${result.errors.length ? `<div class="sb-warn sb-scroll">${result.errors.map(esc).join("<br>")}</div>` : ""}
        ${registryRows(result.rows)}
        ${
          !preview
            ? '<p class="hint">Исправьте ошибки и повторите проверку. Данные не сохранены.</p>'
            : result.existing
              ? `<p>Этот состав уже есть в реестре № ${result.existing}. Повторная запись не нужна.</p>`
              : button("send", "Передать на согласование", "", true)
        }`;
      return;
    } else if (name === "send") {
      if (!preview) throw Error("Проверьте реестр заново");
      const registered = await request("/registers", preview);
      if (!state.registry.some((r) => r.id === registered.id))
        state.registry.unshift(registered);
      message("В журнале есть реестр № " + registered.id);
    } else if (name === "approve") {
      const batch = state.registry.find((r) => r.id === Number(ref));
      Object.assign(
        batch,
        await request("/registers/" + batch.id + "/approve", {
          revision: batch.revision,
        }),
      );
      message("Учебный реестр согласован");
    }
    render();
  }

  async function run(target, fields = {}) {
    if (!active() || busy) return;
    busy = true;
    alert.textContent = "";
    const sender = target.matches("button")
      ? target
      : target.querySelector('[type="submit"]');
    sender.disabled = true;
    try {
      await action(target.dataset.sb, target.dataset.ref, fields);
    } catch (error) {
      if (active()) {
        alert.textContent = error.message;
        alert.tabIndex = -1;
        alert.focus();
      }
    } finally {
      busy = false;
      sender.disabled = false;
    }
  }

  section.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-sb]");
    if (b) run(b);
  });
  section.addEventListener("submit", (e) => {
    e.preventDefault();
    e.stopPropagation();
    run(e.target, Object.fromEntries(new FormData(e.target)));
  });
  section.addEventListener("input", (e) => {
    if (tab === "pay") invalidate();
    if (tab === "bills" && e.target.form?.dataset.sb === "report") {
      content.querySelector("[data-period-note]").hidden = false;
      const download = content.querySelector('[data-sb="export"]');
      if (download) download.disabled = true;
    }
  });
  section.addEventListener("change", async (e) => {
    if (e.target.name !== "file") return;
    const file = e.target.files[0];
    if (!file) return;
    const textarea = e.target.form.elements.text;
    invalidate();
    content.querySelector("[data-file]").textContent = file.name;
    textarea.value = "";
    alert.textContent = "";
    if (file.size > 30000) {
      alert.textContent = "Для учебного импорта выберите CSV до 30 000 байт.";
      return;
    }
    try {
      const text = await file.text();
      if (e.target.files[0] === file && !textarea.value) textarea.value = text;
    } catch {
      alert.textContent = "Не удалось прочитать файл.";
    }
  });
  render();
}
