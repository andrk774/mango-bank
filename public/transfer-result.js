"use strict";

// No transaction data goes into URLs, local storage or the offline cache.
function transferOccurrences(first, period) {
  return Array.from({ length: 5 }, (_, i) => {
    const d = new Date(first);
    if (period === "weekly" || period === "daily")
      d.setUTCDate(d.getUTCDate() + i * (period === "weekly" ? 7 : 1));
    else {
      const day = d.getUTCDate();
      d.setUTCDate(1);
      d.setUTCMonth(d.getUTCMonth() + i * (period === "quarterly" ? 3 : 1));
      d.setUTCDate(
        Math.min(
          day,
          new Date(
            Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0),
          ).getUTCDate(),
        ),
      );
    }
    return d;
  });
}
function transferMoments(local) {
  const first = new Date(local);
  const same = (d) =>
    new Date(+d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16) ===
    local;
  if (!Number.isFinite(+first) || !same(first)) return [];
  const tomorrow = new Date(+first + 86400000);
  const diff = tomorrow.getTimezoneOffset() - first.getTimezoneOffset();
  const second = new Date(+first + diff * 60000);
  return diff > 0 && same(second) ? [first, second] : [first];
}
const transferUI = (() => {
  let haptic = true;
  if (typeof window !== "undefined")
    window.addEventListener("pagehide", () => {
      if (modal.querySelector(".tr-scene")) close();
    });
  const periods = {
    daily: "Ежедневно",
    weekly: "Еженедельно",
    monthly: "Ежемесячно",
    quarterly: "Раз в три месяца",
  };
  const titles = {
    success: "Перевод выполнен",
    pending: "Ждём помощника",
    hold: "Перевод на паузе",
    blocked: "Перевод остановлен",
    rejected: "Перевод отклонён",
    review: "Перевод на проверке",
    unknown: "Статус перевода неизвестен",
    cancelled: "Перевод отменён",
  };
  function mark(kind) {
    const ok = kind === "success";
    const waiting = ["hold", "pending", "review", "unknown"].includes(kind);
    const shape = ok
      ? '<path class="tr-stroke" pathLength="1" d="M22 65 51 93 109 32" stroke="url(#trGradient)"/>'
      : kind === "pending"
        ? '<circle cx="64" cy="41" r="20"/><path d="M25 102c0-42 78-42 78 0"/>'
        : waiting
          ? '<circle cx="64" cy="64" r="41"/><path class="tr-hand" d="M64 38V64L81 75"/>'
          : '<path class="tr-stroke" pathLength="1" d="M35 35 93 93M93 35 35 93"/>';
    return `<div class="tr-illustration" aria-hidden="true">
      <svg class="tr-mark${ok ? " pay-check" : ""}" viewBox="0 0 128 128" fill="none" stroke="currentColor"
        stroke-width="${ok ? 20 : 11}" stroke-linecap="round" stroke-linejoin="round">
        <defs><linearGradient id="trGradient" x1="0" x2="1" y1="1" y2="0">
          <stop stop-color="#9ad900"/><stop offset=".4" stop-color="#10c766"/><stop offset="1" stop-color="#00b7c4"/>
        </linearGradient></defs>${shape}
      </svg>${ok ? "<i></i><i></i><i></i><i></i><i></i><i></i>" : ""}
    </div>`;
  }
  function details(kind, r) {
    if (kind === "success") {
      return `<div class="tr-person">
        <span class="tr-avatar" aria-hidden="true">${initials(r.label || r.recipient)}</span>
        <span><b>${esc(r.label || "@" + r.recipient)}</b>${r.label ? "<small>@" + esc(r.recipient) + "</small>" : ""}</span>
      </div>`;
    }
    const text = {
      review:
        "Деньги не списаны. Оценка риска недоступна. В разделе безопасности запросите новую проверку и подтвердите перевод вручную.",
      pending: "Деньги не списаны. Помощнику нужно подтвердить заявку.",
      hold: "Деньги не списаны. Проверьте время ожидания и подтвердите перевод вручную.",
      blocked:
        "Деньги не списаны. Заявка на перевод не создана. Если пишет знакомый, позвоните сами по сохранённому номеру. Уточните сумму и цель. Не используйте номер из сообщения.",
      rejected: "Проверьте условия перевода перед новой попыткой.",
      unknown:
        "Ответ сервера не получен. Сверьте историю и заявки, прежде чем повторять перевод.",
      cancelled: "Заявка закрыта без списания.",
    };
    const code = {
      unknown: "MB-01",
      blocked: "MB-02",
      hold: "MB-03",
      rejected: "MB-04",
      review: "MB-05",
      pending: "MB-06",
    }[kind];
    const training = {
      blocked:
        "Знакомый просит перевести 500 ₽ по срочному сообщению. Как проверить просьбу?",
      rejected: "Учебная карта заморожена. Что проверить до следующей попытки?",
      review:
        "Оценка риска недоступна. Где проверить итог без повторного перевода?",
    }[kind];
    const exercise = training
      ? "<details><summary>Учебная задача · " +
        code +
        "</summary><p>" +
        training +
        "</p><details><summary>Проверить себя</summary>" +
        text[kind] +
        "</details></details>"
      : "";
    return `<div class="tr-info">${exercise}${r.recipient ? "<b>@" + esc(r.recipient) + "</b>" : ""}
      ${r.warning ? "<p>" + esc(r.warning) + "</p>" : ""}<p>${text[kind]}</p>${code ? "<small>Код для Mango AI · " + code + "</small>" : ""}</div>`;
  }
  function actions(kind, r) {
    if (kind === "success") {
      return (
        btn("guardReceipt", "Чек", "ReceiptText", "tr-tile", r.tx) +
        (r.isReturn
          ? ""
          : btn("trSchedule", "Автоперевод", "CalendarDays", "tr-tile", r.tx) +
            btn("trRepeat", "Повторить", "RefreshCw", "tr-tile", r.tx))
      );
    }
    const history = btn(
      "transferStatus",
      "Проверить историю",
      "History",
      "tr-link",
    );
    const holds = btn(
      "v4holds",
      "Переводы на паузе",
      "CalendarDays",
      "tr-link",
    );
    const approvals = btn(
      "approvals",
      "Второе подтверждение",
      "Users",
      "tr-link",
    );
    if (kind === "blocked")
      return btn(
        "protectChange",
        "Остановить все переводы",
        "ShieldCheck",
        "tr-link",
        "stop",
      );
    if (kind === "review")
      return btn("safety", "Проверить заявку", "History", "tr-link");
    if (kind === "unknown") return history + holds + approvals;
    if (kind === "pending") return approvals;
    if (kind === "hold") return holds;
    if (kind === "rejected" && view === "send")
      return btn("close", "К форме перевода", "Pencil", "tr-link");
    return "";
  }
  function show(kind, r = {}) {
    const ok = kind === "success";
    if (
      ok &&
      r.tx &&
      modal.open &&
      modal.querySelector(".transfer-done")?.dataset.tx === r.tx
    )
      return;
    const controls = actions(kind, r);
    handler = null;
    modal.innerHTML = `<div class="tr-scene" data-result="${kind}">
      <section class="tr-paper${ok ? " transfer-done" : ""}">
        <div class="tr-top">${logo}<span>Демо</span>${mini("close", "Закрыть", "X")}</div>
        ${mark(kind)}
        <h2 id="dialog-title" tabindex="-1" aria-describedby="tr-amount tr-description">${titles[kind]}</h2>
        <div id="tr-amount">${r.amount ? esc(rub(r.amount, true)) : ""}</div>
        <div id="tr-description">
          ${ok ? '<p class="tr-fee">Комиссия 0 ₽</p>' : ""}${details(kind, r)}
        </div>
        ${r.refreshFailed ? '<p class="tr-warning">Баланс не обновился. Не повторяйте перевод.</p>' : ""}
        ${controls ? '<div class="tr-actions">' + controls + "</div>" : ""}
        <div role="alert"></div>
        ${btn("home", "На главную", null, "tr-home")}
        <button type="button" class="link tr-haptic" aria-pressed="${haptic}">Вибрация · ${haptic ? "вкл" : "выкл"}</button>
        <div class="tr-foot">${icon("ShieldCheck", 16)} Учебный перевод · без реальных денег</div>
      </section></div>`;
    const vibration = modal.querySelector(".tr-haptic");
    vibration.onclick = () => {
      haptic = !haptic;
      vibration.setAttribute("aria-pressed", String(haptic));
      vibration.textContent = "Вибрация · " + (haptic ? "вкл" : "выкл");
    };
    if (ok && r.tx) modal.querySelector(".transfer-done").dataset.tx = r.tx;
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
    bankAccess.focusResult(modal.querySelector("h2"), ok ? r.tx : null);
    if (
      haptic &&
      kind !== "cancelled" &&
      document.visibilityState === "visible" &&
      matchMedia("(prefers-reduced-motion: no-preference)").matches
    ) {
      // Vibration is a progressive enhancement, never part of the payment result.
      try {
        navigator.vibrate?.(
          ok ? 32 : ["blocked", "rejected"].includes(kind) ? [22, 48, 22] : 14,
        );
      } catch {
        /* Unsupported device or browser policy. */
      }
    }
  }
  async function finish(result, order, current) {
    if (!current.isConnected || !modal.open) return;
    if (
      order.key &&
      (result?.key ?? result?.review)?.replaceAll?.("-", "") !== order.key
    )
      result = undefined;
    const hasId = (id) => typeof id === "string" && /^[0-9a-f]{32}$/.test(id);
    const states = [
      [
        "review",
        typeof result?.review === "string" &&
          /^[a-f0-9-]{36}$/.test(result.review),
      ],
      ["hold", hasId(result?.hold)],
      ["pending", hasId(result?.pending)],
      ["cancelled", result?.cancelled === true],
      ["success", hasId(result?.tx)],
    ].filter(([, matched]) => matched);
    const kind = states.length === 1 ? states[0][0] : "unknown";
    view = "home";
    month = "";
    let refreshFailed = false;
    const owner = data.owner;
    if (kind === "success") {
      const pending = document.createElement("p");
      pending.setAttribute("role", "status");
      pending.className = "tr-refresh";
      pending.textContent =
        rub(order.amount, true) + " · № " + result.tx + " · обновляем баланс…";
      current.append(pending);
    }
    try {
      // A delayed balance refresh must not keep a confirmed payment in limbo.
      await load("", false, payTimeout(3000));
    } catch {
      refreshFailed = true;
    }
    if (!current.isConnected || !modal.open || !data || data.owner !== owner)
      return;
    if (refreshFailed) {
      // The old draft and balance may no longer be valid, even after a timeout.
      // Keep an explicit retry available if the result is closed or replaced.
      month = data.month;
      app.innerHTML = `<main><section class="panel" id="tr-reload">${logo}
        <h1>Баланс не обновился</h1>
        <p>Перед новым переводом обновите данные и проверьте историю.</p>
        ${btn("home", "Обновить баланс", "RefreshCw", "primary")}
        ${btn("logout", "Выйти", "LogOut", "secondary")}
        <div role="alert"></div></section></main>`;
    }
    show(kind, {
      ...order,
      tx: result?.tx,
      refreshFailed: kind === "success" && refreshFailed,
    });
    if (kind === "success") {
      const status = document.createElement("small");
      status.className = "tr-refresh";
      status.textContent =
        "№ " + result.tx + (refreshFailed ? "" : " · баланс обновлён");
      modal.querySelector(".tr-foot").after(status);
    }
    if (order.key && (kind === "pending" || kind === "unknown")) {
      const scene = modal.querySelector(".tr-scene");
      const check = document.createElement("button");
      check.type = "button";
      check.className = "link";
      check.textContent = "Сверить попытку";
      scene.querySelector(".tr-info").append(check);
      let polling = false,
        attempts = 0;
      const active = () =>
        scene.isConnected && modal.open && data?.owner === owner;
      const refresh = async () => {
        if (!active() || polling) return;
        polling = true;
        check.disabled = true;
        try {
          const next = await api(
            "transfer/lookup",
            { key: order.key },
            owner,
            payTimeout(3500),
          );
          if (!active()) return;
          if (
            next.key?.replaceAll("-", "") === order.key &&
            (next.tx ||
              next.cancelled ||
              next.hold ||
              (next.pending && kind !== "pending"))
          )
            return await finish(next, order, scene);
          check.textContent = "Нового решения нет · сверить";
        } catch {
          check.textContent = "Повторить сверку";
        } finally {
          polling = false;
          check.disabled = false;
          if (kind === "pending" && active() && ++attempts < 60)
            setTimeout(refresh, 3000);
        }
      };
      check.onclick = refresh;
      if (kind === "pending") setTimeout(refresh, 3000);
    }
  }
  function rejected(err) {
    return err.status >= 400 && err.status < 500 && err.status !== 408;
  }
  async function send(path, body, order, button) {
    const current = $("#action");
    if (!order || !current || current.hasAttribute("aria-busy")) return;
    // Closing the dialog cannot cancel a debit. Keep the confirmation in place
    // until the bounded request and balance refresh resolve or time out.
    const controls = modal.querySelectorAll("button:enabled");
    const keepOpen = (event) => {
      if (current.isConnected) event.preventDefault();
    };
    modal.addEventListener("cancel", keepOpen);
    current.setAttribute("aria-busy", "true");
    for (const control of controls) control.disabled = true;
    button.textContent = "Проверяем перевод…";
    button.setAttribute("role", "status");
    try {
      let result;
      try {
        result = await api(path, body, data.owner, payTimeout());
      } catch (err) {
        if (!current.isConnected || !modal.open) return;
        if (rejected(err))
          return show("rejected", { ...order, warning: err.message });
      }
      await finish(result, order, current);
    } finally {
      modal.removeEventListener("cancel", keepOpen);
      current.removeAttribute("aria-busy");
      for (const control of controls) control.disabled = false;
    }
  }
  function submit(args, label) {
    const order = {
      key: args.key,
      amount: args.amount,
      recipient: args.recipient,
      label,
      isReturn: !!args.return_of,
    };
    return send("transfer", args, order, $("#action [type=submit]"));
  }
  function decideHold(button, cancel) {
    return send(
      "holds/" + button.dataset.id,
      { action: cancel ? "cancel" : "confirm" },
      button.transferOrder,
      button,
    );
  }
  const transferDate = (at) =>
    new Date(at * 1000).toLocaleString("ru-RU", {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  function scheduleForm(r, now, old) {
    const start = new Date(now * 1000);
    if (old?.first_at > now + 60) start.setTime(old.first_at * 1000);
    else start.setDate(start.getDate() + 1);
    const local = (d) =>
      new Date(d.getTime() - d.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16);
    const idempotencyKey = key();
    dialog(
      "Автоперевод",
      `<div class="tr-order"><small>С демо-счёта · комиссия 0 ₽</small>
      <b>${esc(rub(-r.amount, true))} → ${esc(r.label || r.counterparty)}</b><small>@${esc(r.counterparty)}</small></div>` +
        selectBox("Повторять", "period", periods, old?.period || "monthly") +
        field(
          "Первый перевод · местное время",
          "first",
          'type="datetime-local" required min="' +
            local(new Date((now + 60) * 1000)) +
            '"',
          local(start),
        ) +
        '<label hidden id="tr-fold">Время повторяется. Выберите момент<select name="fold"></select></label>' +
        field(
          "Лимит всей серии, ₽ · необязательно",
          "ceiling",
          'type="number" min=1 max=10000000000',
          old?.ceiling ? old.ceiling / 100 : "",
        ) +
        '<small class="tr-zone"></small><small class="tr-diff"></small>' +
        '<p class="tr-terms">Далее сумма списывается автоматически без комментария. Если не хватит средств или понадобится подтверждение, расписание остановится. Отключить его можно в разделе «Платежи».</p>' +
        '<label class="tr-consent"><input type="checkbox" required>Разрешаю регулярные списания с демо-счёта</label>',
      "Включить автоперевод",
      async (d) => {
        const choices = transferMoments(d.first);
        if (choices.length > 1 && !d.fold)
          throw Error("Выберите первое или второе вхождение часа.");
        const next = choices[Number(d.fold || 0)];
        if (
          !Number.isFinite(+next) ||
          local(next) !== d.first ||
          next.getTime() <= Date.now()
        )
          throw Error("Выберите существующее время в будущем.");
        if (next.getTime() > (now + 366 * 86400) * 1000)
          throw Error("Выберите дату в пределах 366 дней.");
        try {
          await api(
            "transfer-schedules",
            {
              tx: r.tx,
              key: idempotencyKey,
              period: d.period,
              next_at: next.getTime() / 1000,
              ceiling: d.ceiling ? Number(d.ceiling) * 100 : null,
            },
            data.owner,
            payTimeout(),
          );
        } catch (err) {
          if (err.status === 428)
            return message(
              "Войдите снова, откройте чек и настройте автоперевод.",
            );
          if (!form.isConnected || !modal.open) return;
          if (!rejected(err)) return unknownSchedule();
          throw err;
        }
        if (form.isConnected && modal.open)
          return schedules("Автоперевод включён");
      },
    );
    const form = $("#action");
    function zone(reset = true) {
      const { first, period, fold, ceiling } = form.elements;
      const choices = transferMoments(first.value);
      if (reset) {
        fold.parentNode.hidden = choices.length <= 1;
        fold.required = choices.length > 1;
        fold.replaceChildren(new Option("Выберите момент", ""));
        choices.forEach((d, i) =>
          fold.add(
            new Option(d.toISOString().slice(0, 16) + " UTC", String(i)),
          ),
        );
      }
      const d = choices[Number(fold.value || 0)];
      form.querySelector(".tr-zone").textContent = !d
        ? "Уточните дату и время"
        : choices.length > 1 && !fold.value
          ? "Выберите один из двух моментов UTC"
          : "Расписание по UTC · " +
            d.toISOString().slice(0, 16) +
            " · местное время следующих пяти переводов · " +
            transferOccurrences(d, period.value)
              .map((v) => transferDate(+v / 1000))
              .join(" / ");
      const diff = [];
      if (old) {
        if (+d !== old.first_at * 1000) diff.push("первая дата");
        if (old.period !== period.value) diff.push("периодичность");
        if ((old.ceiling || 0) !== Number(ceiling.value) * 100)
          diff.push("лимит");
        form.querySelector(".tr-diff").textContent = diff.length
          ? "Изменения к отключённому поручению · " + diff.join(", ")
          : "Условия без изменений";
      }
    }
    form.addEventListener("input", (e) => {
      if (["period", "first", "fold", "ceiling"].includes(e.target.name)) {
        form.querySelector("input[type=checkbox]").checked = false;
        zone(e.target.name === "first");
      }
    });
    zone();
  }
  function unknownSchedule() {
    dialog(
      "Проверьте расписание",
      "<p>Статус изменения неизвестен. Откройте список перед новой попыткой.</p>" +
        btn("trList", "Автопереводы", "CalendarDays", "primary"),
    );
  }
  async function schedules(notice = "") {
    const current = modal.open ? $("#action") : null;
    let list;
    try {
      list = await api(
        "transfer-schedules",
        undefined,
        data.owner,
        payTimeout(),
      );
    } catch (err) {
      if (notice && current?.isConnected && modal.open) {
        return dialog(
          notice,
          "<p>Список пока не загрузился.</p>" +
            btn("trList", "Обновить список", "RefreshCw", "primary"),
        );
      }
      throw err;
    }
    if (current && (!current.isConnected || !modal.open)) return;
    const labels = {
      active: "Включён",
      paused: "Приостановлен",
      cancelled: "Отключён",
    };
    dialog(
      "Автопереводы",
      (notice
        ? '<p class="tr-notice" role="status">' + esc(notice) + "</p>"
        : "") +
        "<p>Только учебные средства. Время показано по часовому поясу устройства. Новое расписание можно создать из чека исходящего перевода.</p>" +
        btn("trHistory", "Открыть историю", "History", "link") +
        group(
          list.items,
          (s) => `<section class="tr-plan">
        <small>${esc(labels[s.state])} · ${esc(periods[s.period])}</small>
        <b>${esc(rub(s.amount))} → @${esc(s.recipient)}</b>
        ${s.next_at ? "<span>Следующий · " + esc(transferDate(s.next_at)) + "</span>" : ""}
        ${s.ceiling ? "<small>За серию " + esc(rub(s.paid)) + " из " + esc(rub(s.ceiling)) + "</small>" : ""}
        ${s.last_at ? "<span>" + (s.last_status === "sent" ? "Отправлен" : "Пропущен") + " · " + esc(transferDate(s.last_at)) + "</span>" : ""}
        ${s.reason ? "<p>" + esc(s.reason) + "</p>" : ""}
        <div class="actions">
          ${s.last_tx ? btn("guardReceipt", "Чек", "ReceiptText", "link", s.last_tx) : ""}
          ${s.next_at ? btn("trSkip", "Пропустить дату", null, "secondary", s.id) : ""}
          ${s.state !== "cancelled" ? btn("trCancel", "Отключить", null, "secondary", s.id) : ""}
        </div></section>`,
          "У вас пока нет автопереводов.",
        ) +
        (list.history?.length
          ? "<details><summary>История пропусков</summary>" +
            list.history
              .map(
                (h) =>
                  "<p>" +
                  esc(transferDate(h.due)) +
                  " · " +
                  esc(h.reason) +
                  " · " +
                  (h.reason === "Пропущен срок перевода"
                    ? "Сверьте следующие даты"
                    : "Проверьте условия") +
                  "</p>",
              )
              .join("") +
            "</details>"
          : "") +
        btn("trList", "Обновить", "RefreshCw", "secondary"),
    );
  }
  async function act(a, id, button) {
    if (a === "trList") return schedules();
    if (a === "trHistory") {
      close();
      month = "";
      view = "home";
      await load();
      return historyDialog(true);
    }
    if (a === "trSkip") {
      const list = await api(
        "transfer-schedules",
        undefined,
        data.owner,
        payTimeout(),
      );
      const row = list.items.find((s) => s.id === id);
      if (!button.isConnected || !row?.next_at) return;
      dialog(
        "Пропустить дату?",
        esc(transferDate(row.next_at)) + " · " + esc(rub(row.amount)),
        "Пропустить",
        async () => {
          await api(
            "transfer-schedules/" + encodeURIComponent(id) + "/skip",
            { due: row.next_at },
            data.owner,
            payTimeout(),
          );
          return schedules("Ближайшая дата пропущена");
        },
      );
      return;
    }
    if (a === "trCancel") {
      const description = button
        .closest(".tr-plan")
        .querySelector("b").textContent;
      dialog(
        "Отключить автоперевод?",
        "<b>" +
          esc(description) +
          "</b><p>Новых списаний по этому расписанию не будет. Уже выполненные переводы сохранятся.</p>" +
          btn("trList", "Оставить", null, "secondary"),
        "Отключить",
        async () => {
          const form = $("#action");
          try {
            await api(
              "transfer-schedules/" + encodeURIComponent(id) + "/cancel",
              {},
              data.owner,
              payTimeout(),
            );
          } catch (err) {
            if (!form.isConnected || !modal.open) return;
            if (!rejected(err)) return unknownSchedule();
            throw err;
          }
          if (form.isConnected && modal.open)
            return schedules("Автоперевод отключён");
        },
      );
      return;
    }
    const r = await api(
      "transfer-receipt/" + encodeURIComponent(id),
      undefined,
      data.owner,
      payTimeout(),
    );
    if (!button.isConnected || !modal.open || r.tx !== id) return;
    if (a === "trPdf")
      return downloadTransferPdf(r, () => button.isConnected && modal.open);
    if (r.amount >= 0 || r.is_return)
      throw Error("Выберите исходящий перевод.");
    if (a === "trRepeat") {
      if ($("#tr-reload")) {
        await load("", false, payTimeout(3000));
        if (!button.isConnected || !modal.open) return;
      }
      return payDraft({ to: r.counterparty, amount: paySum(-r.amount) });
    }
    if (a === "trSchedule") {
      const list = await api(
        "transfer-schedules",
        undefined,
        data.owner,
        payTimeout(),
      );
      if (!button.isConnected || !modal.open) return;
      if (
        list.items.some(
          (s) =>
            s.state === "active" &&
            s.recipient === r.counterparty &&
            s.amount === -r.amount,
        )
      )
        return schedules("Такой автоперевод уже включён");
      return scheduleForm(
        r,
        list.now,
        list.items.find((s) => s.tx === r.tx && s.state === "cancelled"),
      );
    }
  }
  return { show, submit, decideHold, act };
})();
