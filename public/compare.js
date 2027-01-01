"use strict";
async function compareHome(anchor) {
  if (!anchor) return;
  try {
    const items = await api("compare/visit", { channel: "home" });
    if (!anchor.isConnected || !items.length) return;
    anchor.insertAdjacentHTML(
      "afterend",
      `<div class="mc-reminder actions">${icon("Bell")}${items.map((a) => btn("compare", a.text, "ChevronRight", "link", a.id || "prefs")).join("")}</div>`,
    );
  } catch (e) {
    if (anchor.isConnected) message(e.message);
  }
}

async function comparePage(root, target) {
  const modes = {
    loan: "Кредиты",
    deposit: "Вклады",
    business: "Малый бизнес",
  };
  const who = { lima: "Лима", wave: "Волна", north: "Север" };
  const stamp = (t) => new Date(t * 1000).toLocaleDateString("ru-RU");
  const sum = (value) => rub(value, true);
  const rate = (n) => (n / 100).toLocaleString("ru-RU") + "%";
  const action = (a, label, id = "", cls = "secondary") =>
    `<button type="button" class="${cls}" data-mc="${a}" data-ref="${esc(id)}">${esc(label)}</button>`;
  let info = await api("compare");
  if (!root.isConnected) return;
  let row = info.sessions.find((r) => r.id === target) || info.sessions[0],
    kind = row?.request.kind || "loan";
  const inbox =
    info.channel === "inbox"
      ? await api("compare/visit", { channel: "inbox" })
      : [];
  const campaign = new URLSearchParams(location.search).get("campaign") || "";
  let from = info.campaigns.find((o) => o.code === campaign)?.code || "";
  const staff =
    info.staff_network &&
    (data.roles.includes("manager") ||
      data.roles.includes("ops") ||
      (data.user.merchant && data.user.name === data.owner));
  root.innerHTML = `<div class="mc-bar actions">${action("tab", "Сравнение", "catalog")}${btn("internet", "Домашний интернет", "House", "secondary", "catalog")}${action("tab", "История", "history")}${action("tab", "Напоминания", "prefs")}${staff ? action("tab", "Партнёры и контроль", "ops") : ""}${info.staff_network && data.roles.includes("manager") ? action("tab", "Аналитика", "metrics") + action("tab", "Разбор и прогнозы", "control") : ""}</div>
 ${inbox.length ? `<div class="mc-reminder actions">${icon("Bell")}${inbox.map((a) => action(a.id ? "open" : "tab", a.text, a.id || "prefs", "link")).join("")}</div>` : ""}
 <div role="alert" class="mc-error"></div><div id="mc-content"></div>`;
  const body = root.querySelector("#mc-content"),
    err = root.querySelector(".mc-error");
  const showError = (e) => {
    err.textContent = e.message;
    err.scrollIntoView({ block: "nearest" });
  };
  function toolbar(tab) {
    for (const b of root.querySelectorAll(".mc-bar button"))
      b.setAttribute("aria-pressed", String(b.dataset.ref === tab));
  }
  function form() {
    const same = row?.request.kind === kind,
      p = same
        ? row.request
        : { amount: kind === "business" ? 50000000 : 30000000, months: 12 };
    return `<div class="mc-lead">
   <div class="mc-copy"><span>${icon("ArrowRightLeft", 17)} 3 предложения · Учебные тарифы</span>
   <h2>${{ loan: "Сколько вернёте за весь срок?", deposit: "Сколько принесёт вклад?", business: "Сколько стоит приём карт?" }[kind]}</h2>
   <p>${{ loan: "Сравните переплату с разовой страховкой и без неё.", deposit: "Простые проценты без капитализации и налогов.", business: "Эквайринг для малого бизнеса. Комиссия с оборота и плата за месяц." }[kind]}</p>
   <svg aria-hidden="true" viewBox="0 0 140 132"><g transform="rotate(-14 71 65)" fill="none" stroke="#abceff" stroke-width="1.5"><rect x="9" y="38" width="106" height="76" rx="15"/><rect x="17" y="29" width="106" height="76" rx="15" fill="#3753ad"/><rect x="26" y="18" width="106" height="76" rx="15" fill="#6487ff"/><path d="M42 79h72" /><path stroke="#e0ebff" stroke-width="9" stroke-linecap="round" d="M51 66V56 M69 66V45 M87 66V51 M105 66V33"/><circle cx="112" cy="84" r="20" stroke="none" fill="#62ecc9"/><path d="M103 84l6 6 11-12" stroke="#103b59" stroke-width="4" stroke-linecap="round"/></g></svg></div>
   <form id="mc-form">
   <div class="mc-modes">${Object.entries(modes)
     .map(
       ([k, v]) =>
         `<button type="button" data-mc="mode" data-ref="${k}" aria-pressed="${k === kind}">${v}</button>`,
     )
     .join("")}</div>
   <div class="mc-inputs"><label>${kind === "business" ? "Оборот за месяц" : "Сумма"}, ₽<input name="amount" required inputmode="decimal" maxlength="12" value="${p.amount / 100}"></label>
   <label>Срок, мес.<input name="months" type="number" inputmode="numeric" min="1" max="60" required value="${p.months}"></label></div>
   <button class="primary">Сравнить ${icon("ArrowRight", 18)}</button></form></div>`;
  }
  function offers() {
    if (!row || row.request.kind !== kind) return "";
    const available = row.current && !row.declined,
      loan = kind === "loan",
      dep = kind === "deposit",
      best = row.offers[0].without;
    const quiz = loan && row.quiz === null && !row.choices.length && available;
    const options = quiz
      ? [...row.offers].sort((a, b) => a.title.localeCompare(b.title, "ru"))
      : row.offers;
    return `<section id="mc-results"><div class="line"><h2>${sum(row.request.amount)} · ${row.request.months} мес.</h2>
   <small>${esc(row.version)} · ${row.current ? "до " + stamp(row.expires) : "Расчёт устарел"}</small></div>
   ${!row.current ? "<p>Для нового выбора повторите расчёт.</p>" : ""}
   <details class="mc-box"><summary>Таблица условий и скрытые названия</summary><div class="mc-matrix"></div></details>
   <div class="mc-cards">${options
     .map((o) => {
       const selected = row.choices.find(
         (c) => c.selection.provider === o.provider,
       );
       const interest = o.without - row.request.amount;
       const emphasis = loan && row.variant === "B";
       return `<article class="mc-offer">
    <div class="line"><div class="actions"><span class="mc-mark ${o.provider}">${o.title[0]}</span><h3>${esc(o.title)}</h3></div>${o.without === best && !quiz ? `<small class="mc-best">${dep ? "Выше доход" : "Ниже расходы"}</small>` : ""}</div>
    <small>${rate(o.rate_bps)} ${kind === "business" ? "с оборота + " + sum(o.fixed) + "/мес." : "годовых"}</small>
    <div class="mc-price"><small>${dep ? "Доход за срок" : loan ? (emphasis ? "Переплата без страховки" : "Вернёте без страховки") : "За весь срок"}</small>
    <strong>${sum(dep || emphasis ? interest : o.without)}</strong></div>
    ${
      loan
        ? `<div class="mc-detail">${emphasis ? "Вернёте" : "Переплата"} <b>${sum(emphasis ? o.without : interest)}</b></div>
    <div class="mc-detail">Со страховкой <b>${sum(o.with_extra)}</b></div>`
        : dep
          ? `<p>В конце срока <b>${sum(o.without)}</b></p>`
          : `<p>В месяц <b>${sum(o.without / row.request.months)}</b></p>`
    }
    ${kind !== "business" ? action("explain", loan ? "График платежей" : "Продление и закрытие", o.provider, "link") : ""}
    ${selected ? `<p class="mc-done">${icon("CircleCheck", 17)} Выбрано · ${sum(selected.selection.total)}${selected.selection.extra ? " со страховкой" : ""}</p>` : available ? action("select", "Проверить условия", o.provider) : ""}
    </article>`;
     })
     .join("")}</div>
   ${quiz ? `<div class="mc-quiz"><b>Где меньше переплата без страховки?</b><div class="actions">${options.map((o) => action("answer", o.title, o.provider)).join("")}</div></div>` : loan && row.quiz !== null ? `<p role="status">${row.quiz ? "Верно." : "Можно было заплатить меньше."} Самая низкая переплата без страховки у «${esc(row.offers[0].title)}».</p>` : ""}
   <div class="mci-tools actions">
    ${kind === "business" ? action("explain", "Когда сменить тариф?") : ""}
    ${row.declined ? "<b>Вы отказались от этих условий. Для нового выбора повторите расчёт.</b>" : available && !row.choices.length ? action("ask-decline", "Отказаться от предложений", "", "link") : ""}</div>
   <div id="mc-explain"></div>
   <div id="mc-review"></div>
   <p class="mc-hint">${loan ? "Основной долг гасится равными частями. Проценты начисляются на остаток. Сравнение по сумме без страховки. " : ""}Учебный расчёт. Деньги и данные во внешние организации не передаются.</p></section>`;
  }
  function catalog() {
    toolbar("catalog");
    const ad = info.campaigns.find((a) => a.code === from);
    body.innerHTML =
      form() +
      (ad
        ? `<p>Переход из рекламы «${esc(ad.title)}». ${action("clear", "Убрать привязку", "", "link")}</p>`
        : "") +
      offers() +
      (info.campaigns.length
        ? `<section class="mc-box"><small>Реклама · Отдельно от результатов</small>${info.campaigns.map((a) => `<h3>${esc(a.title)} · ${esc(who[a.provider])}</h3><p>${esc(a.material)} · до ${esc(a.ends)}</p>${action("ad", "Сравнить на общих условиях", a.code)}`).join("")}</section>`
        : "") +
      `<p class="mc-hint">Ставки на ${date(info.as_of, { year: "numeric", month: "long", day: "numeric" })} · От 1 000 до 10 000 000 ₽. Расчёты сохраняются в вашей истории.</p>`;
    compareInsights.matrix(body.querySelector(".mc-matrix"),row,!!body.querySelector(".mc-quiz"));
    compareInsights.observe(body.querySelector(".mc-offer"), row);
  }
  function review(id) {
    const o = row.offers.find((a) => a.provider === id),
      loan = kind === "loan";
    const area = root.querySelector("#mc-review");
    area.innerHTML = `<form id="mc-agree" class="mc-box" data-provider="${o.provider}"><h2>${esc(o.title)} · ${modes[kind]}</h2>
   <small>${sum(row.request.amount)} · ${row.request.months} мес. · ${rate(o.rate_bps)} · ${esc(row.version)}</small>
   ${loan ? `<label class="mc-check"><input type="checkbox" name="extra"> Добавить страховку за ${sum(o.extra)} разово</label>` : ""}
   <b>${kind === "loan" ? "Итого к возврату" : kind === "deposit" ? "Сумма с процентами" : "Стоимость за срок"} <output>${sum(o.without)}</output></b>
   <label class="mc-check"><input type="checkbox" name="consent" required> Согласен с условиями и передачей суммы и срока только учебному поставщику «${esc(o.title)}» внутри Mango Bank.</label>
   <div class="actions"><button class="primary">Сохранить выбор</button>${action("cancel", "Отмена")}</div></form>`;
    area.querySelector("[name=extra]")?.addEventListener("change", (e) => {
      area.querySelector("output").textContent = sum(
        e.target.checked ? o.with_extra : o.without,
      );
      area.querySelector("[name=consent]").checked = false;
    });
    area.scrollIntoView({ block: "nearest" });
    api("compare/opened", { id: row.id }).catch(() => {
      /* Viewing terms must work offline from the loaded snapshot. */
    });
  }
  async function tab(id) {
    toolbar(id);
    body.innerHTML = "";
    if (id === "catalog") return catalog();
    if (id === "ops" || id === "control") {
      const node = document.createElement("div");
      body.append(node);
      return id === "control"
        ? window.compareControl(node)
        : window.compareOps(node);
    }
    if (id === "metrics") {
      const m = await api("compare/metrics");
      body.innerHTML = compareInsights.metrics(m, modes);
      return;
    }
    if (id === "history") {
      body.innerHTML = `<div class="mc-box"><h2>Последние 20 сравнений</h2>${
        info.sessions
          .map(
            (
              r,
            ) => `<div class="mc-history"><div><b>${modes[r.request.kind]} · ${sum(r.request.amount)} · ${r.request.months} мес.</b>
     <small>${stamp(r.created)} · ${esc(r.version)} ${r.declined ? "· Отказ" : r.current ? "" : "· Срок истёк"}</small>
     ${r.choices.map((c) => `<p>${esc(c.offer.title)} · ${sum(c.selection.total)}${c.selection.extra ? " со страховкой" : ""} · Согласие ${stamp(c.created)}</p>`).join("")}</div>${action("open", "Открыть", r.id)}</div>`,
          )
          .join("") || "<p>Начните со сравнения предложений.</p>"
      }</div>`;
      return;
    }
    body.innerHTML = `<form id="mc-prefs" class="mc-box"><h2>Напоминания</h2><p>Появляются при открытии выбранного экрана. Один раз за неделю до окончания полиса и не чаще раза в день для незавершённых сравнений.</p>
   <label>Где показывать<select name="channel"><option value="off">Отключить всё</option><option value="home">На главной</option><option value="inbox">В Mango Compare</option></select></label>
   <label>Полис действует до (необязательно)<input type="date" name="policy" min="${info.today}" value="${info.policy >= info.today ? info.policy : ""}"></label>
   <label class="mc-check"><input type="checkbox" name="follow" ${info.follow_up ? "checked" : ""}> Напомнить о новом сравнении через сутки, если я не выбрал предложение</label>
   <button class="primary">Сохранить настройки</button></form>`;
    const prefs = body.querySelector("form").elements;
    prefs.channel.value = info.channel;
    const update = () => {
      prefs.policy.disabled = prefs.follow.disabled =
        prefs.channel.value === "off";
    };
    prefs.channel.onchange = update;
    update();
  }
  function open(id) {
    row = info.sessions.find((r) => r.id === id);
    if (!row) throw Error("Откройте новый расчёт");
    kind = row.request.kind;
    from = "";
    catalog();
  }
  // Editing the principal or term immediately invalidates the visible offer.
  root.addEventListener("input", (e) => {
    if (e.target.closest("#mc-form")) {
      root.querySelector("#mc-results")?.remove();
    }
  });
  let pending = false;
  async function run(task) {
    if (pending) return;
    pending = true;
    err.textContent = "";
    try {
      await task();
    } catch (e) {
      if (root.isConnected) showError(e);
    } finally {
      pending = false;
    }
  }
  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-mc]");
    if (!b) return;
    const { mc, ref } = b.dataset;
    if (mc === "explain") return compareInsights.explain(body.querySelector("#mc-explain"),row,ref).catch(showError);
    if (mc === "hide") return compareInsights.clear(body.querySelector("#mc-explain"));
    run(async () => {
      if (mc === "tab") {
        if (ref === "catalog" || ref === "history") {
          info = await api("compare");
          row = info.sessions.find((r) => r.id === row?.id);
          if (!info.campaigns.some((a) => a.code === from)) from = "";
        }
        return tab(ref);
      }
      if (mc === "mode") {
        kind = ref;
        catalog();
      }
      if (mc === "open") open(ref);
      if (mc === "ask-decline") {
        const outlet = body.querySelector("#mc-review");
        outlet.innerHTML = `<section class="mc-box"><h3>Закрыть сравнение?</h3><p>Расчёт останется в истории. Чтобы выбрать предложение, понадобится новый расчёт.</p><div class="actions">${action("decline", "Подтвердить отказ")}${action("cancel", "Продолжить выбор", "", "primary")}</div></section>`;
        outlet.scrollIntoView({ block: "nearest" });
      }
      if (mc === "decline") {
        await api("compare/decline", { id: row.id });
        row.declined = true;
        root.querySelectorAll(".mc-reminder button").forEach((b) => {
          if (b.dataset.ref === row.id) b.remove();
        });
        catalog();
      }
      if (mc === "select") review(ref);
      if (mc === "cancel") root.querySelector("#mc-review").replaceChildren();
      if (mc === "ad" || mc === "clear") {
        from = ref;
        catalog();
        root.scrollIntoView();
      }
      if (mc === "answer") {
        const result = await api("compare/quiz", { id: row.id, provider: ref });
        row.quiz = Number(result.correct);
        catalog();
      }
    });
  });
  root.addEventListener("submit", (e) => {
    const f = e.target;
    if (!["mc-form", "mc-agree", "mc-prefs", "mci-scenario"].includes(f.id))
      return;
    e.preventDefault();
    const d = new FormData(f);
    run(async () => {
      if (f.id === "mci-scenario") return compareInsights.scenario(f, row, d);
      if (f.id === "mc-form") {
        const q = {
          kind,
          amount: money(d.get("amount"), 1000000000),
          months: Number(d.get("months")),
          campaign: from,
        };
        if (q.amount < 100000) throw Error("Минимальная сумма 1 000 ₽");
        if (f.dataset.payload !== JSON.stringify(q)) {
          f.dataset.payload = JSON.stringify(q);
          f.dataset.event = key();
        }
        const inputs = f.querySelectorAll("input");
        inputs.forEach((el) => (el.readOnly = true));
        try {
          row = await api("compare/start", { ...q, event: f.dataset.event });
        } finally {
          inputs.forEach((el) => (el.readOnly = false));
        }
        info.sessions = [
          row,
          ...info.sessions.filter((r) => r.id !== row.id),
        ].slice(0, 20);
        from = "";
        catalog();
        root.querySelector("#mc-results").scrollIntoView({ block: "nearest" });
      } else if (f.id === "mc-agree") {
        const o = row.offers.find((a) => a.provider === f.dataset.provider),
          extra = d.has("extra");
        const checkboxes = f.querySelectorAll("input");
        checkboxes.forEach((el) => (el.disabled = true));
        let result;
        try {
          result = await api("compare/choose", {
            id: row.id,
            provider: o.provider,
            version: row.version,
            extra,
            consent: d.has("consent"),
            total: extra ? o.with_extra : o.without,
          });
        } finally {
          checkboxes.forEach((el) => (el.disabled = false));
        }
        row.choices.push(result);
        catalog();
        message("Выбор сохранён в истории");
      } else {
        const prefs = {
          channel: d.get("channel"),
          policy: d.get("policy") || null,
          follow_up: d.has("follow"),
        };
        await api("compare/preferences", prefs);
        Object.assign(info, prefs);
        root.querySelector(".mc-reminder")?.remove();
        await tab("prefs");
        message("Настройки сохранены");
      }
    });
  });
  await tab(target === "prefs" ? "prefs" : "catalog");
}
