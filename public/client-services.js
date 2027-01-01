"use strict";
// Only these codes leave the page. Never serialize inputs, DOM or exceptions.
let supportStep = "home",
  supportCode = "NONE",
  offerOpened = false;
const hubSteps = {
  home: "Обзор",
  payments: "Платежи",
  send: "Переводы",
  budget: "Финансы",
  bills: "Приём оплат",
  compare: "Сравнение",
  serviceHub: "Клиентские сервисы",
  safety: "Безопасность",
  desk: "Сервисы",
};
function rememberStep(current) {
  if (
    current !== "serviceHub" &&
    Object.hasOwn(hubSteps, current) &&
    current !== supportStep
  ) {
    supportStep = current;
    supportCode = "NONE";
  }
}
function hubLinks(current) {
  return `<div class="hub-nav" aria-label="Инструменты клиента">${["safety", "serviceHub", "internet"].map((k) => btn(k, routes[k][0], routes[k][1], k === current ? "primary" : "secondary")).join("")}</div>`;
}
const hubStamp = (t) =>
  new Date(t * 1000).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const offerUrl = (o, channel) => "/?offer=" + o.id + "&channel=" + channel;
// An editor can approve a replacement after this page has already loaded.
// Recheck visible offers and retire them locally even if the server is offline.
function watchOffer(node, path, item, paint, isBanner = false) {
  let expires = 0;
  const visible = () => node.isConnected && (isBanner || modal.open);
  function update(next) {
    expires = next?.active
      ? Date.now() + (next.effective_until - next.now) * 1000
      : 0;
    paint(next);
    if (!expires && !isBanner) return;
    const delay = expires ? Math.min(5000, expires - Date.now()) : 30000;
    setTimeout(refresh, delay);
  }
  async function refresh() {
    if (!visible()) return;
    if (expires && Date.now() >= expires) {
      paint(null);
      if (!isBanner) return;
      expires = 0;
    }
    if (document.hidden) {
      setTimeout(refresh, 1000);
      return;
    }
    // A slow refresh must not extend the previous conditions.
    const retire =
      expires &&
      setTimeout(
        () => {
          if (visible()) paint(null);
        },
        Math.min(expires - Date.now(), 2147483647),
      );
    try {
      const next = await api(
        path,
        undefined,
        undefined,
        AbortSignal.timeout(4500),
      );
      if (visible()) update(next);
    } catch {
      if (visible())
        setTimeout(
          refresh,
          expires ? Math.min(5000, expires - Date.now()) : 30000,
        );
    } finally {
      clearTimeout(retire);
    }
  }
  update(item);
}
async function showProductBanner(channel) {
  const anchor = $("main .pageTitle");
  const params = new URLSearchParams(location.search);
  if (
    !offerOpened &&
    params.has("offer") &&
    /^\d{1,16}$/.test(params.get("offer")) &&
    ["home", "compare"].includes(params.get("channel"))
  ) {
    offerOpened = true;
    const path =
      "client/offers/" +
      params.get("offer") +
      "?channel=" +
      params.get("channel");
    const item = await api(path).catch((err) => {
      if (anchor.isConnected) message(err.message);
    });
    if (item && anchor.isConnected && !modal.open) {
      const active = item.active && !item.requested;
      dialog(
        item.title,
        `<p>Редакция №${item.id} · <span data-offer-date></span></p><p>${esc(item.terms)}</p><b data-offer-id="${item.id}"></b>`,
        active ? "Оставить заявку" : "",
        async () => {
          await api("client/offers/apply", {
            id: item.id,
            channel: item.channel,
          });
          if (mark.isConnected) close();
          message("Заявка сохранена");
        },
      );
      const mark = $("[data-offer-id]");
      const date = $("[data-offer-date]");
      watchOffer(mark, path, item, (current) => {
        if (current)
          date.textContent = "до " + hubStamp(current.effective_until);
        mark.textContent = !current?.active
          ? "Архивные условия"
          : current.requested
            ? "Заявка уже сохранена"
            : "Учебная заявка";
        if (!current?.active || current.requested) {
          mark.closest("form").querySelector("button[type=submit]")?.remove();
        }
      });
    }
  }
  const path = "client/banner?channel=" + channel;
  const item = await api(path);
  if (!anchor.isConnected) return;
  const link = document.createElement("a");
  link.className = "hub-offer";
  watchOffer(
    anchor,
    path,
    item,
    (current) => {
      if (!current?.active) {
        link.remove();
        return;
      }
      link.href = offerUrl(current, channel);
      link.textContent =
        current.title + " · Условия до " + hubStamp(current.effective_until);
      if (!link.isConnected) anchor.after(link);
    },
    true,
  );
}
(() => {
  const act = (op, title, args = {}, cls = "secondary") =>
    `<button type="button" class="${cls}" data-hub="${op}" data-options="${esc(JSON.stringify(args))}">${esc(title)}</button>`;
  const send = (label) =>
    `<button type="submit" class="primary">${esc(label)}</button>`;
  const opt = (value, label) =>
    `<option value="${esc(value)}">${esc(label)}</option>`;
  const choices = (values) =>
    Object.entries(values)
      .map(([k, v]) => opt(k, v))
      .join("");
  const card = (title, body) =>
    `<section class="hub-card"><h2>${esc(title)}</h2>${body}</section>`;
  const list = (items) => `<div class="hub-grid">${items.join("")}</div>`;
  const purpose = { field: "Выезд к клиенту", conference: "Конференция" };
  const plus = (name) => `<span class="hub-muted">${esc(name)}</span>`;
  const label = (t) => `<p class="hub-muted">${esc(t)}</p>`;
  function banks(x) {
    const summary=x.balance_summary;
    const balances=x.connections.filter(p => p.scope === "balance");
    const total = summary ? `<details class="hub-card">
      <summary>Общий остаток · ${summary.total==null?"неполные данные":rub(summary.total)}${summary.stale?" · данные устарели":""}</summary>
      ${balances.map(p => label(x.banks[p.bank] + " · " + (p.snapshot == null ? "ожидает обновления" : rub(p.snapshot) + " · " + hubStamp(p.refreshed)))).join("")}
    </details>` : "";
    return (
      label(
        "Учебные подключения. Выберите срок для каждого разрешения, затем обновите данные.",
      ) +
      `<div class="hub-line">${act("sync", "Обновить разрешённые данные", {}, "primary")}</div>` +
      total + list(
        Object.entries(x.banks).map(([bank, title]) =>
          card(
            title,
            ["balance", "operations"]
              .map((scope) => {
                const p = x.connections.find(
                  (o) => o.bank === bank && o.scope === scope,
                );
                const value = p?.snapshot;
                return `<div class="hub-row"><h3>${scope === "balance" ? "Остаток" : "Операции"}</h3>${p ? label("Доступ до " + hubStamp(p.expires)) : ""}
   ${value != null ? (scope === "balance" ? `<strong>${rub(value)}</strong>` : value.map(([t, a], i) => `<p>${esc(t)} · ${rub(a)} ${p.ids?.[i] ? plus(p.ids[i]) : ""}</p>`).join("")) + label("Обновлено " + hubStamp(p.refreshed)) : label(p ? "Ожидает обновления" : "Доступ закрыт")}
   ${p ? act("permission", "Отозвать", { bank, scope, expires: 0 }) : `<form data-hub-form="permission"><input type="hidden" name="bank" value="${bank}"><input type="hidden" name="scope" value="${scope}"><label>Открыть на<select name="days">${[1, 7, 30, 90].map((n) => opt(n, n + " дн.")).join("")}</select></label>${send("Разрешить")}</form>`}</div>`;
              })
              .join(""),
          ),
        ),
      )
    );
  }
  function travel(x) {
    const today = new Date(x.now * 1000).toISOString().slice(0, 10);
    return list([
      card(
        "Командировка",
        label(
          "Учебная корпоративная карта. Срок по UTC, покупки не затрагивают личный счёт.",
        ) +
          `<form data-hub-form="trips"><label>Цель<select name="purpose">${choices(purpose)}</select></label>${field("Начало", "start", "type=date required", today)}${field("Окончание", "finish", "type=date required", today)}${send("Выпустить карту поездки")}</form>`,
      ),
      ...x.trips.map((t) =>
        card(
          t.card,
          `
 <p>${esc(purpose[t.purpose])} · ${date(t.start)} — ${date(t.finish)}</p>
 <p><b>Расходы ${rub(t.total)}</b></p>${label("Разрешено · " + t.categories.join(", "))}
 ${!t.closed && t.start <= today && today <= t.finish ? `<form data-hub-form="trips/charge"><input type="hidden" name="trip" value="${t.id}"><input type="hidden" name="event" value="${key()}"><label>Категория<select name="category">${t.categories.map((c) => opt(c, c)).join("")}</select></label>${amount()}${send("Провести учебную покупку")}</form>` : label(t.closed || t.finish < today ? "Поездка завершена" : "Поездка ещё не началась")}
 ${!t.closed ? act("trips/close", "Завершить", { trip: t.id }) : ""}
 ${t.purchases.map((p) => `<div class="hub-row">${esc(p.category)} · ${rub(p.amount)}${p.refunded ? label("Возвращено " + hubStamp(p.refunded)) : act("trips/refund", "Вернуть покупку", { trip: t.id, purchase: p.id })}</div>`).join("")}`,
        ),
      ),
    ]);
  }
  const statusOptions = {
    unknown: [
      "Итог неизвестен",
      "Ответ не получен. Проверьте историю операций перед любыми дальнейшими действиями.",
    ],
    pending: [
      "Ожидаем сверку",
      "Провайдер принял запрос. Дождитесь сверки с банком.",
    ],
    review: [
      "Проверка риска",
      "Оценка риска недоступна. Списание не проводилось.",
    ],
    paid: ["Оплачено", "Платёж подтверждён."],
    cancelled: ["Отменено", "Платёж отменён до списания."],
    refunded: ["Возвращено", "Возврат подтверждён."],
  };
  function preview(status = "unknown") {
    const [title, reason] = statusOptions[status];
    return card(
      "Состояния платежа",
      label("Интерактивный пример. Списания и отправка недоступны.") +
        `<label>Состояние<select id="hub-status">${Object.entries(statusOptions)
          .map(
            ([s, [t]]) =>
              `<option value="${s}" ${s === status ? "selected" : ""}>${t}</option>`,
          )
          .join("")}</select></label>
 <div class="hub-example" role="status"><small>Пример платежа</small><strong>1 250 ₽</strong><h3>${title}</h3><p>${reason}</p></div>`,
    );
  }
  function help(x) {
    return (
      label(
        "Передаются только названия шага и кода ошибки на 5 минут. Доступ к экрану и управлению не предоставляется.",
      ) +
      list([
        card(
          "Мой текущий шаг",
          `<p>${esc(hubSteps[supportStep])} · ${esc(supportCode)}</p>${btn("desk", "Открыть поддержку", "Users", "secondary", "help")}`,
        ),
        ...x.tickets.map((t) =>
          card(
            "№ " + t.id + " · " + (t.mine ? "Моё обращение" : "В работе"),
            `
 ${t.assignee ? label("Оператор @" + t.assignee) : label("Ожидает оператора")}
 <div class="hub-line">${t.mine ? (t.assignee ? act("screen", "Передать шаг", { ticket: t.id, allow: true, step: supportStep, error: supportCode }) : "") + act("screen", "Отозвать", { ticket: t.id, allow: false }) : act("context", "Проверить контекст", { ticket: t.id }) + act("draft", "Подготовить черновик", { ticket: t.id })}</div>
 <p id="hub-reply-${t.id}" role="status"></p>`,
          ),
        ),
      ])
    );
  }
  function meetings(x) {
    function windowOf(v) {
      return hubStamp(v.slot) + " — " + hubStamp(v.until_at);
    }
    return list([
      card(
        "Передача учебной карты",
        label(
          "После переноса запросите доставку заново. Отметка визита и подтверждение получения раздельны.",
        ) +
          btn(
            "desk",
            "Записаться или перенести",
            "CalendarDays",
            "secondary",
            "agenda",
          ) +
          x.meetings
            .map(
              (m) => `<div class="hub-row">${windowOf(m)}
 ${m.id ? label(m.agent ? "Представитель @" + m.agent : "Подбираем представителя") : m.slot > x.now ? act("delivery/request", "Запросить передачу карты", { slot: m.slot }) : ""}
 ${m.handed ? label("Получение подтверждено") : m.visited ? act("delivery", "Карта у меня", { id: m.id, action: "receive" }) : ""}</div>`,
            )
            .join(""),
      ),
      ...x.visits.map((m) =>
        card(
          "Встреча с @" + m.owner,
          `<p>${windowOf(m)}</p>${!m.agent ? act("delivery", "Стать представителем", { id: m.id, action: "assign" }) : m.visited ? label(m.handed ? "Карта получена" : "Визит отмечен") : m.slot <= x.now ? act("delivery", "Отметить визит", { id: m.id, action: "visit" }) : label("Ожидайте начала встречи")}`,
        ),
      ),
    ]);
  }
  function offers(x) {
    return list([
      ...(x.manager
        ? [
            card(
              "Редакция условий",
              `<form data-hub-form="offers">
 ${field("Код акции", "campaign", 'required pattern="[a-z0-9][a-z0-9_\\-]{1,35}" maxlength=36 placeholder="bonus"')}
 ${field("Заголовок", "title", "required minlength=3 maxlength=90")}<label>Условия<textarea name="terms" minlength="10" maxlength="1200" required></textarea></label>
 <label>Канал<select name="channel">${choices({ home: "Обзор", compare: "Сравнение", both: "Оба канала" })}</select></label>
 ${field("Начало", "starts", "type=datetime-local required")}${field("Окончание", "ends", "type=datetime-local required")}${send("Отправить на проверку")}</form>`,
            ),
          ]
        : []),
      ...x.offers.map((o) =>
        card(
          o.title,
          `<p>№ ${o.id} · ${esc(o.campaign)} · @${esc(o.author)}</p><p>${esc(o.terms)}</p>${label(hubStamp(o.starts) + " — " + hubStamp(o.ends))}
 ${
   o.approved
     ? o.starts > x.now
       ? label("Запланировано на " + hubStamp(o.starts))
       : o.channels
           .split(",")
           .map(
             (c) =>
               `<a class="btn secondary" href="${offerUrl(o, c)}">${c === "home" ? "Обзор" : "Сравнение"} · условия</a>`,
           )
           .join("")
     : !o.latest || o.ends <= x.now
       ? label("Старая редакция")
       : x.reviewer && o.author !== data.user.name
         ? act("offers/approve", "Согласовать редакцию", { id: o.id })
         : label("Ожидает согласования")
 }`,
        ),
      ),
      ...(!x.offers.length && !x.manager
        ? [card("Редакции", label("Нет условий для согласования"))]
        : []),
    ]);
  }
  window.renderClientServices = async function (root, defaultTab) {
    const x = await api("client");
    if (!root.isConnected) return;
    const sections = {
      banks: ["Мультибанк", banks],
      trips: ["Командировки", travel],
      preview: ["Статусы платежа", () => preview()],
      help: ["Связь с оператором", help],
      meetings: ["Передача карты", meetings],
    };
    if (x.manager || x.reviewer) sections.offers = ["Акции", offers];
    const tab = Object.hasOwn(sections, defaultTab) ? defaultTab : "banks";
    root.innerHTML = `<div class="hub-nav">${Object.entries(sections)
      .map(([k, [name]]) =>
        act("tab", name, { tab: k }, k === tab ? "primary" : "secondary"),
      )
      .join(
        "",
      )}</div><div role="alert"></div><div id="service-body">${sections[tab][1](x)}</div>`;
    root.onchange = (e) => {
      if (e.target.id === "hub-status") {
        $("#service-body").innerHTML = preview(e.target.value);
        $("#hub-status").focus();
      }
    };
    async function perform(op, body, button) {
      if (button.disabled) return;
      button.disabled = true;
      const alert = root.querySelector("[role=alert]");
      alert.textContent = "";
      try {
        if (op === "tab") {
          await window.renderClientServices(root, body.tab);
          return;
        }
        if (op === "context" || op === "draft") {
          const out = root.querySelector("#hub-reply-" + body.ticket);
          out.textContent = "";
          const response = await api(
            "client/" +
              (op === "context" ? "screen" : "draft") +
              "/" +
              body.ticket + (op === "draft" ? "?with_source=true" : ""),
          );
          if (op === "draft")
            out.innerHTML = (response.draft ? "Черновик · " + esc(response.draft) + "<br>" : "") +
              lineCitation(response.source);
          else if (!response.context) out.textContent = "Нет разрешения";
          else {
            const c = response.context;
            out.textContent =
              hubSteps[c.step] +
              " · " +
              c.error +
              " · до " +
              hubStamp(c.expires);
            const handle = setInterval(async () => {
              if (
                !out.isConnected ||
                !out.textContent.startsWith(hubSteps[c.step])
              ) {
                clearInterval(handle);
                return;
              }
              try {
                const next = await api("client/screen/" + body.ticket);
                if (JSON.stringify(next.context) === JSON.stringify(c)) return;
              } catch {}
              clearInterval(handle);
              if (out.textContent.startsWith(hubSteps[c.step]))
                out.textContent = "Контекст закрыт";
            }, 2500);
          }
          return;
        }
        if (op === "permission" && body.days) {
          body.expires =
            Math.floor(Date.now() / 1000) + Number(body.days) * 86400;
          delete body.days;
        }
        if (op === "trips/charge") body.amount = money(body.amount);
        if (op === "offers") {
          body.channels =
            body.channel === "both" ? ["home", "compare"] : [body.channel];
          delete body.channel;
          for (const k of ["starts", "ends"])
            body[k] = new Date(body[k]).getTime() / 1000;
        }
        const r = await api("client/" + op, body);
        if (root.isConnected) {
          await window.renderClientServices(root, tab);
          message(
            op === "screen"
              ? r.context
                ? "Шаг доступен до " + hubStamp(r.context.expires)
                : "Доступ закрыт"
              : "Готово",
          );
        }
      } catch (e) {
        alert.textContent = e.message;
        alert.scrollIntoView({ block: "nearest" });
      } finally {
        button.disabled = false;
      }
    }
    root.onclick = (e) => {
      const b = e.target.closest("[data-hub]");
      if (b) perform(b.dataset.hub, JSON.parse(b.dataset.options), b);
    };
    root.onsubmit = (e) => {
      e.preventDefault();
      const f = e.target;
      perform(
        f.dataset.hubForm,
        Object.fromEntries(new FormData(f)),
        e.submitter || f.querySelector("button"),
      );
    };
  };
})();
