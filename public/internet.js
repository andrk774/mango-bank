"use strict";
// A reference selects an invoice, never a recipient or an amount. Every read is authenticated.
const netHub = (() => {
  const fragment = /^#internet=([a-f0-9]{32})&via=(site|bot|qr)$/;
  let selection, owner, current, refreshInvoice;
  const link = (ref, via) =>
    location.origin + "/#internet=" + ref + "&via=" + via;
  const fromQr = (text) => {
    const ref = fragment.exec(
      String(text).slice(location.origin.length + 1),
    )?.[1];
    return ref && text === link(ref, "qr") ? { ref, via: "qr" } : null;
  };
  function consumeLink() {
    const match = fragment.exec(location.hash);
    if (!match) return null;
    history.replaceState(
      history.state,
      "",
      location.pathname + location.search,
    );
    return { ref: match[1], via: match[2] };
  }
  function clear() {
    current?.abort();
    current = selection = owner = refreshInvoice = null;
  }
  const amount = (v) => (v == null ? "Нужно уточнить" : rub(v, true));
  const when = (t) => (t ? hubStamp(t) : "—");
  const control = (op, title, value = "", primary = false) =>
    `<button type="button" data-net="${op}" data-value="${esc(value)}" class="${primary ? "primary" : "secondary"}">${esc(title)}</button>`;
  const submit = (text) =>
    `<button type="submit" class="primary">${esc(text)}</button>`;
  const cash = (label, cents) =>
    `<label>${label}, ₽<input name="amount" required inputmode="decimal" maxlength="10" value="${cents / 100}"></label>`;
  const line = (name, value) =>
    `<div class="net-row"><span>${esc(name)}</span><b>${esc(value)}</b></div>`;
  const plans = {
    active: "По расписанию",
    paid: "Выполнен",
    skipped: "Уже оплачено",
    cancelled: "Отменён",
    limit: "Превышен лимит",
    blocked: "Списание отклонено",
  };
  const channels = {
    auto: "Автоплатёж",
    site: "Сайт",
    bot: "Бот",
    qr: "QR-код",
  };
  const localTime = (t) =>
    new Date((t - new Date(t * 1000).getTimezoneOffset() * 60) * 1000)
      .toISOString()
      .slice(0, 16);
  function catalog(x) {
    return `<article class="hub-card"><h2>Какие тарифы доступны дома?</h2>
   <p class="hub-muted">Учебная карта Миасса. Выберите вымышленный дом из списка или проверьте, что произойдёт при вводе только региона.</p>
   <form data-net-form="coverage"><label>Адрес дома<input required maxlength="90" list="net-houses" autocomplete="off" name="address" value="${esc(x.houses[0])}"></label>
   <datalist id="net-houses">${x.houses.map((a) => `<option value="${esc(a)}"></option>`).join("")}</datalist>
   ${submit("Проверить адрес")}</form></article>
   <div class="hub-grid net-offers"></div>`;
  }
  function offer(t) {
    const status = !t.covered
      ? "Адрес не подтверждён"
      : t.first === null
        ? "Стоимость уточняется"
        : "Можно подключить";
    return `<article class="hub-card"><span class="net-badge">${status}</span><h3>${esc(t.title)}</h3>
    ${line("Загрузка", t.speed + " Мбит/с")}${line("Отправка", t.upload + " Мбит/с")}
    ${t.months ? line("Первые " + t.months + " мес." + (t.autopay_only ? " при автоплатеже" : ""), amount(t.promo) + "/мес.") : ""}
    ${line("Обычная цена", amount(t.monthly) + "/мес.")}${line("Монтаж", amount(t.setup))}${line("Оборудование", amount(t.equipment) + "/мес.")}
    ${line("Итого за год", amount(t.year))}${t.autopay_only ? line("С автоплатежом в каждый льготный месяц", amount(t.year_auto)) : ""}
    ${t.covered && t.first !== null ? `<div class="hub-line">${control("connect", "Создать счёт · " + amount(t.first), t.plan, true)}</div><small>За первый месяц с монтажом. Автоплатёж настраивается отдельно.</small>` : ""}</article>`;
  }
  function index(x) {
    const checks = x.checks.length
      ? `<details class="hub-card"><summary>Сверка оператора · учебный режим</summary>${x.checks
          .map(
            (
              t,
            ) => `<div class="hub-row"><b>${esc(t.title)}</b> · ${t.verified ? "проверен" : "подключения приостановлены"}<br>
    ${t.archived ? "Есть архивная отметка и устаревшая цена. Для возобновления нужна сверка с провайдером.<br>" : ""}
    ${control("verify", t.verified ? "Приостановить" : "Подтвердить реквизиты", t.plan)}</div>`,
          )
          .join("")}</details>`
      : "";
    return `<div class="net-head"><div><small>Счета за связь · демо</small><h2>Мои подключения</h2><p>Сайт, QR и бот ведут к одному счёту. Ссылки открываются после входа.</p></div>${control("catalog", "Сравнить тарифы")}</div>
   ${
     x.invoices.length
       ? `<div class="hub-grid">${x.invoices
           .map(
             (
               r,
             ) => `<article class="hub-card"><div class="net-row"><b>${esc(r.title)}</b><span>${r.month}</span></div>
    <p class="hub-muted">${r.own ? esc(r.address) : "Семейная оплата"}</p>
    <h2>${r.due ? amount(r.due) : "Оплачено"}</h2>
    ${!r.verified ? "<p>Реквизиты на проверке</p>" : ""}
    ${control("open", r.receipt ? "Статус и чек" : "Открыть счёт", r.id, true)}</article>`,
           )
           .join("")}</div>`
       : catalog(x)
   }${checks}`;
  }
  function progress(r) {
    return `<article class="hub-card"><h3>Статус услуги</h3>
    ${line("Начислено", amount(r.amount))}
    ${r.external ? line("Внесено у оператора", amount(r.external)) : ""}
    ${r.discount ? line("Скидка", amount(r.discount)) : ""}
    <ol class="net-steps">${[
      [
        r.receipt ? "Принято банком" : "Оплачено у оператора",
        r.receipt?.at || r.credited,
      ],
      ["Зачислено провайдером", r.credited],
      ["Доступ восстановлен", r.restored],
    ]
      .map(
        ([label, t]) =>
          `<li class="${t ? "net-done" : ""}"><b>${label}</b><small>${t ? when(t) : "Ожидаем подтверждения"}</small></li>`,
      )
      .join("")}</ol>
    ${r.next_check ? `<p>Повторная оплата не нужна. Следующая проверка · ${when(r.next_check)}.</p>` : ""}
    ${r.ticket ? control("support", "Обращение № " + r.ticket) : ""}</article>`;
  }
  function settings(r, now) {
    const cap = Math.max(r.auto_due, 1);
    const auto = r.auto;
    const lastMinute = new Date(r.month + "-01T00:00:00Z");
    lastMinute.setUTCMonth(lastMinute.getUTCMonth() + 1);
    const due = Math.min(now + 600, lastMinute.getTime() / 1000 - 60);
    return `<article class="hub-card"><h3>Разовый автоплатёж</h3>
     <p class="hub-muted">Только этот договор и месяц (${r.month}, UTC). Сначала проверим остаток у провайдера. Лимит нельзя превысить.</p>
     ${auto ? line(plans[auto.state], when(auto.due) + " · до " + amount(auto.cap)) : ""}
     ${
       auto?.state === "active"
         ? control("cancel", "Отменить автоплатёж")
         : due <= now
           ? "<p>В этом месяце доступна только ручная оплата.</p>"
           : `<form data-net-form="schedule">${line("По условиям автоплатежа сейчас", amount(r.auto_due))}
      ${cash("Лимит", cap)}<label>Время по вашему часовому поясу<input type="datetime-local" name="due" value="${localTime(due)}" required></label>
      <label><input name="accept" type="checkbox" required> Разрешаю одно учебное списание</label>${submit("Запланировать")}</form>`
     }
    </article>
    <article class="hub-card"><h3>Семейная оплата</h3>
      <p class="hub-muted">Близкий человек видит только этот счёт и платит со своего демо-баланса. Срок до 31 дня.</p>
      ${
        r.grant
          ? line("@" + r.grant.payer, "до " + amount(r.grant.cap)) +
            `<p>До ${when(r.grant.expires)}</p>` +
            control("revoke", "Отозвать разрешение")
          : `<form data-net-form="delegate"><label>Логин плательщика<input required maxlength="40" name="payer" autocomplete="off" placeholder="anna"></label>
      ${cash("Разрешить до", r.due)}<label>До какого времени<input required name="expires" type="datetime-local" value="${localTime(now + 86400)}"></label>${submit("Разрешить оплату")}</form>`
      }
    </article>`;
  }
  function invoice(r, now) {
    const receipt = r.receipt;
    const renew =
      r.own && !r.due && r.verified && r.month < r.current_month && r.latest;
    const receiptBody = receipt
      ? `<article class="hub-card net-receipt"><span class="net-badge">Учебный чек</span><h2>${amount(receipt.amount)}</h2>
    ${line("Операция", receipt.tx)}${line("Счёт", r.id)}${line("Принято", when(receipt.at))}${line("Канал", channels[receipt.channel])}</article>`
      : "";
    return `<div class="net-head"><div><small>${r.own ? esc(r.address) : "Семейная оплата"} · ${r.month}</small>
      <h2>${esc(r.title)} · ${r.due ? amount(r.due) : "Оплачено"}</h2>
      <p>Счёт ${r.id}</p>${r.own ? "<p>Договор " + r.contract + "</p>" : ""}</div>
      ${control("refresh", "Проверить статус")}</div>
      ${!r.verified ? "<p>Провайдер на проверке. Новые оплаты и подключения приостановлены.</p>" : ""}
      <div class="hub-grid">
      ${
        r.due
          ? `<article class="hub-card"><h3>К оплате · ${amount(r.due)}</h3>
       ${r.own ? line("По счёту", amount(r.amount)) + line("Уже у оператора", amount(r.external)) : line("Ваш лимит до " + when(r.expires), amount(r.cap))}
       ${r.can_pay ? control("pay", "Оплатить с демо-карты", r.id, true) : r.payment_blocked ? "Действует блокировка платежей." : r.verified ? "Сумма превышает лимит." : ""}</article>`
          : ""
      }
      ${r.own && !r.due ? progress(r) : ""}${receiptBody}
      ${
        renew
          ? `<article class="hub-card"><h3>Продлить договор · ${r.current_month}</h3>
      <p>Смена учебного тарифа не запускает акцию заново. Возврат подтверждайте только после приёма оборудования оператором. При переходе на другой план действует его аренда. Списание отдельно после получения счёта.</p>
      ${(r.options || []).map((t, i) => control("renew-plan", t.title + (t.returned ? " · оборудование принято" : "") + " · " + amount(t.amount), String(i))).join("")}
      </article>`
          : ""
      }
      ${r.own && r.due && r.verified && !r.frozen ? (r.current_month === r.month ? settings(r, now) : `<article class="hub-card"><p>Для прошлого периода доступна ручная оплата.</p>${r.grant ? control("revoke", "Отозвать разрешение") : ""}</article>`) : ""}
      </div>
      <details class="hub-card" id="net-share"><summary>Ссылка, QR и команда для бота</summary>
      <p>Открыть может только владелец или допущенный плательщик. Номер будет виден в чате.</p>
      <label>Ссылка<input readonly value="${esc(link(r.id, "site"))}"></label>
      <label>Для Mango Super Bot<input readonly value="/internet ${r.id}"></label>
      <canvas aria-label="QR-код учебного счёта" role="img"></canvas></details>
      ${
        r.own && !r.restored
          ? `<details class="hub-card"><summary>Симулятор провайдера</summary><p>Меняется только состояние учебного договора.</p>
        ${control("line", r.line_up ? "Имитировать обрыв линии" : "Восстановить линию")}
        ${r.due ? `<form data-net-form="demo-credit">${cash("Оплачено вне банка", r.due)}${submit("Учесть оплату у оператора")}</form>` : ""}</details>`
          : ""
      }`;
  }
  async function drawQr(canvas, id) {
    const { encode } = await import("./vendor/qr-codec.js");
    const rows = encode(link(id, "qr"), "raw", { border: 4, scale: 1 });
    canvas.width = canvas.height = rows.length * 8;
    const ctx = canvas.getContext("2d");
    rows.forEach((row, y) =>
      row.forEach((dark, x) => {
        ctx.fillStyle = dark ? "#15263c" : "white";
        ctx.fillRect(x * 8, y * 8, 8, 8);
      }),
    );
  }
  async function render(root, to) {
    if (data.user.name !== owner) {
      clear();
      owner = data.user.name;
    }
    current?.abort();
    const controller = (current = new AbortController());
    const valid = () =>
      root.isConnected &&
      !controller.signal.aborted &&
      data?.user.name === owner;
    const use = (event, target, handler) =>
      target?.addEventListener(event, handler, { signal: controller.signal });
    if (to) selection = to;
    if (!selection) selection = "home";
    let x,
      serverNow,
      r,
      offers,
      addr,
      loading = false,
      unknown = false,
      timer,
      recheck = false;
    const card = root;
    card.classList.add("net-root");
    function show(text) {
      if (!valid()) return;
      const box = card.querySelector("[role=alert]");
      if (box) box.textContent = text;
      else message(text);
    }
    function paint() {
      const contents = r
        ? invoice(r, serverNow)
        : selection === "catalog"
          ? catalog(x)
          : index(x);
      card.innerHTML = `<div class="hub-line">${control("home", "Мои счета")}${control("catalog", "Тарифы")}${btn("compare", "Mango Compare", "ArrowRightLeft", "secondary")}</div>
       <div role="alert"></div>${contents}`;
      const share = card.querySelector("#net-share");
      if (share)
        share.ontoggle = () => {
          if (share.open)
            drawQr(share.querySelector("canvas"), r.id).catch(() =>
              show("Не удалось создать код. Используйте ссылку."),
            );
        };
    }
    function later(ms) {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!valid() || !selection?.ref) return;
        if (modal.open || loading) later(1500);
        else perform(() => read(selection, true));
      }, ms);
    }
    use("abort", controller.signal, () => clearTimeout(timer));
    async function read(next, background = false) {
      const ref = next?.ref;
      clearTimeout(timer);
      if (!ref)
        x = await api(
          "internet",
          undefined,
          undefined,
          AbortSignal.timeout(8000),
        );
      const response = ref
        ? await api(
            "internet/invoice/" + ref,
            undefined,
            undefined,
            AbortSignal.timeout(8000),
          )
        : null;
      if (!valid()) return;
      const { server_now: now, ...snapshot } = response || {};
      const result = response ? snapshot : null;
      serverNow = now;
      // Never reset a form on a network change when the invoice did not change.
      const unchanged =
        background &&
        !unknown &&
        card.querySelector(".net-head") &&
        JSON.stringify(result) === JSON.stringify(r);
      if (!unchanged) {
        r = result;
        selection = next;
        unknown = false;
        paint();
      }
      if (r?.next_check) later(15000);
      else if (r?.auto?.state === "active")
        later(
          Math.max(
            5000,
            Math.min(3600000, (r.auto.due - serverNow + 1) * 1000),
          ),
        );
    }
    async function perform(fn) {
      if (!valid()) return;
      if (loading) return;
      loading = true;
      show("");
      card.setAttribute("aria-busy", "true");
      try {
        await fn();
      } catch (err) {
        if (!valid()) return;
        if ([403, 404].includes(err.status)) unknown = false;
        if (unknown) {
          card.innerHTML = `<article class="hub-card"><h3>Уточняем результат оплаты</h3><p>Счёт ${esc(selection.ref)}. После восстановления связи запросим статус. Повторной отправки нет.</p>${control("refresh", "Проверить статус")}</article>`;
          later(6000);
        } else if (
          [403, 404].includes(err.status) ||
          !card.querySelector("[role=alert]")
        ) {
          card.innerHTML = `<div role="alert"></div>${control("home", "Мои счета")}`;
          show(err.message);
        } else show(err.message);
      } finally {
        loading = false;
        if (valid()) {
          card.removeAttribute("aria-busy");
          if (recheck && selection?.ref) {
            recheck = false;
            later(50);
          }
        }
      }
    }
    const changed = () => {
      if (!valid() || !selection?.ref) return false;
      if (loading) recheck = true;
      else if (modal.open) later(1500);
      else perform(() => read(selection, true));
      return true;
    };
    refreshInvoice = changed;
    use("online", window, changed);
    use("change", navigator.connection, changed);
    const consent = () => ({
      bill: r.id,
      revision: r.revision,
      version: r.version,
    });
    async function mutate(path, body) {
      const response = await api("internet/" + path, body);
      if (!valid()) return;
      if (["connect", "renew-plan"].includes(path))
        return read({ ref: response.id, via: "site" });
      await read(selection);
    }
    async function payConfirm(row) {
      if (!valid() || r !== row)
        throw Error("Счёт изменился. Откройте его заново.");
      close();
      await perform(async () => {
        const via = selection.via;
        unknown = true;
        try {
          await api(
            "internet/pay",
            {
              bill: r.id,
              expected: r.due,
              revision: r.revision,
              version: r.version,
              permission: r.permission,
              channel: via,
            },
            undefined,
            AbortSignal.timeout(9000),
          );
        } catch (e) {
          if (e.status && e.status < 500) unknown = false;
          throw e;
        }
        if (valid()) await read(selection);
      });
    }
    card.onclick = (e) => {
      const b = e.target.closest("[data-net]");
      if (!b) return;
      const { net: op, value } = b.dataset;
      perform(async () => {
        if (op === "open") return read({ ref: value, via: "site" });
        if (op === "catalog" || op === "home") return read(op);
        if (op === "refresh") return read(selection);
        if (op === "support") return showThread(r.ticket);
        if (op === "connect") {
          const t = offers.find((t) => t.plan === value);
          return mutate("connect", {
            plan: value,
            address: addr,
            revision: t.revision,
          });
        }
        if (op === "verify") {
          const t = x.checks.find((t) => t.plan === value);
          return dialog(
            "Сверка с провайдером",
            `<p>${esc(t.title)} · ${t.verified ? "Приостановить подключения и отозвать действующие согласия?" : "Условия сверены с учебным оператором?"}</p>`,
            "Подтвердить",
            async () => {
              close();
              await perform(() =>
                mutate("verify", {
                  plan: value,
                  revision: t.revision,
                  verified: !t.verified,
                }),
              );
            },
          );
        }
        if (op === "pay") {
          const row = r;
          return dialog(
            "Подтвердите оплату",
            `<p>${esc(row.title)} · ${row.month}</p><b>${amount(row.due)} с вашей демо-карты</b><p class="net-ref">Счёт ${row.id}</p>`,
            "Оплатить " + amount(row.due),
            () => payConfirm(row),
          );
        }
        if (op === "line")
          return mutate("demo-line", { bill: r.id, online: !r.line_up });
        if (op === "renew-plan") {
          const { plan, revision, period, returned } = r.options[Number(value)];
          return mutate(op, { bill: r.id, plan, revision, period, returned });
        }
        if (op === "cancel" || op === "revoke") return mutate(op, consent());
      });
    };
    card.onsubmit = (e) => {
      e.preventDefault();
      const f = e.target;
      const op = f.dataset.netForm;
      const d = Object.fromEntries(new FormData(f));
      perform(async () => {
        if (op === "coverage") {
          const container = card.querySelector(".net-offers");
          container.replaceChildren();
          f.oninput = () => container.replaceChildren();
          const result = await api("internet/coverage", d);
          if (
            !valid() ||
            !f.isConnected ||
            f.elements.address.value !== d.address
          )
            return;
          addr = result.address;
          offers = result.offers;
          container.innerHTML =
            offers.map(offer).join("") || "<p>Нет проверенных тарифов.</p>";
          if (!offers.some((t) => t.covered))
            show(
              "Подключение не подтверждено. Для сравнения приведены справочные цены.",
            );
        } else if (op === "demo-credit") {
          await mutate(op, {
            bill: r.id,
            expected: r.due,
            amount: money(d.amount),
          });
        } else if (op === "delegate" || op === "schedule") {
          const time = Date.parse(d.expires || d.due) / 1000;
          if (!Number.isInteger(time)) throw Error("Проверьте дату");
          await mutate(op, {
            ...consent(),
            cap: money(d.amount),
            ...(op === "delegate"
              ? { payer: d.payer, expires: time }
              : { due: time }),
          });
        }
      });
    };
    await perform(() => read(selection));
  }
  window.addEventListener("hashchange", () => {
    if (data) {
      const target = consumeLink();
      if (target) act("internet", target).catch(fail);
    }
  });
  return {
    render,
    fromQr,
    clear,
    consumeLink,
    refresh: () => refreshInvoice?.(),
  };
})();
