"use strict";
const guardRoles = {
  invited: "Ожидает согласия",
  accepted: "Участие подтверждено",
  left: "Помощник отказался. Выберите другого или отзовите приглашение.",
};
const guardReasons = {
  "": "Без комментария",
  recipient: "Проверьте получателя",
  amount: "Уточните сумму",
  other: "Свяжитесь со мной лично",
};

function guardPreview(to) {
  const lines = [];
  if (to.pause)
    lines.push(
      item(
        to.alerts?.length ? "Проверьте получателя и причину перевода" : "Обязательная пауза",
        to.warning + ". Повторите подтверждение после " + stamp(to.ready),
      ),
    );
  if (to.repeat)
    lines.push(
      item(
        "Такой перевод уже был",
        stamp(to.repeat.at) +
          " · № " +
          to.repeat.tx +
          ". Проверьте, нужен ли повтор.",
      ),
    );
  for (const old of to.similar) {
    const login = to.recipient;
    let start = 0,
      end = 0;
    while (start < old.length && login[start] === old[start]) start++;
    while (
      end < Math.min(old.length, login.length) - start &&
      login.at(-end - 1) === old.at(-end - 1)
    )
      end++;
    const b = login.length - end;
    lines.push(
      '<p class="hint">Похожий логин в истории <b>@' +
        esc(old) +
        "</b>. Сейчас выбран <b>@" +
        esc(login.slice(0, start)) +
        "<mark>" +
        esc(login.slice(start, b) || "∅") +
        "</mark>" +
        esc(login.slice(b)) +
        "</b>" +
        (b === start ? " (∅ означает пропущенный символ)" : "") +
        ". Сверьте получателя.</p>",
    );
  }
  return lines.join("");
}

async function guardSettings() {
  const x = await api("transfer-controls");
  const cap = (label, k) =>
    field(
      label,
      k,
      'inputmode="decimal" placeholder="Не задан" maxlength="14"',
      x[k] ? (x[k] / 100).toFixed(2) : "",
    );
  const list = (label, k) =>
    "<label>" +
    label +
    '<textarea name="' +
    k +
    '" rows="2" maxlength="4300" placeholder="Логины без @ через запятую">' +
    esc(x[k].join(", ")) +
    "</textarea></label>";
  const yn = (label, k) =>
    selectBox(label, k, { no: "Нет", yes: "Да" }, x[k] ? "yes" : "no");
  dialog(
    "Антифрод · демо-переводы",
    "<p>Действует только для учебных переводов Mango Bank. Изменить настройки можно в первые пять минут после входа.</p>" +
      item(
        "Сегодня отправлено · " + rub(x.spent, true),
        x.day + " · сутки по UTC",
      ) +
      item(
        "Ожидают · " + rub(x.pending, true),
        "Если выполнить все заявки, останется " +
          rub(x.available, true) +
          ". Резерва средств нет.",
      ) +
      (x.delay
        ? item("Задержка после отключения помощника", "До " + stamp(x.delay))
        : "") +
      cap("Дневной лимит, ₽", "daily") +
      cap(
        "Пауза при сумме переводов одному получателю за минуту, ₽",
        "minute",
      ) +
      "<small>Суммируем второй и последующие переводы одному получателю за 60 секунд. Если ему ещё не отправляли 80 000 ₽ или больше за раз, пауза сработает уже при 90% порога. Пустое поле отключает проверку серии. Первый перевод от 80 000 ₽ всегда требует паузы.</small>" +
      yn("Отправлять только разрешённым получателям", "only") +
      list("Разрешённые получатели", "allowed") +
      list("Не принимать учебные переводы от", "blocked") +
      cap("Порог за день для назначенного помощника, ₽", "helper_limit") +
      "<small>Если порог не задан, помощник проверяет каждый перевод. До согласия помощника переводы недоступны.</small>" +
      yn(
        "Пауза 15 минут для крупных сумм после отключения помощника",
        "cooldown",
      ) +
      choose("approvals", "Второе подтверждение"),
    "Сохранить защиту",
    async (d) => {
      const form = $("#action");
      const split = (v) => v.split(/[\s,;]+/).filter(Boolean);
      const number = (v) => (v.trim() ? money(v, 1_000_000_000) : 0);
      await api("transfer-controls", {
        version: x.version,
        daily: number(d.daily),
        minute: d.minute.trim() ? money(d.minute) : 0,
        helper_limit: number(d.helper_limit),
        only: d.only === "yes",
        cooldown: d.cooldown === "yes",
        allowed: split(d.allowed),
        blocked: split(d.blocked),
      });
      // Keep the dialog while refreshing, and preserve a draft entered before
      // opening it (or after the user closes it during a slow response).
      await load("", true);
      if (form.isConnected && modal.open) close();
      message("Настройки демо-переводов сохранены");
    },
  );
}

function guardTeam(x) {
  const grouped = new Map();
  for (const entry of x.incoming) {
    const key = entry.owner + " → @" + entry.recipient;
    const list = grouped.get(key) || [];
    list.push(entry);
    grouped.set(key, list);
  }
  return (
    (x.roles.length
      ? "<h3>Вы помощник</h3>" +
        group(x.roles, (r) =>
          item(
            "@" + r.owner,
            guardRoles[r.status],
            (r.status === "invited"
              ? choose("guardAccept", "Принять", r.owner)
              : "") +
              choose(
                "guardLeave",
                r.status === "invited" ? "Отказаться" : "Прекратить участие",
                r.owner,
              ),
          ),
        )
      : "") +
    "<h3>Вам на проверку</h3>" +
    group(
      [...grouped],
      ([pair, requests]) =>
        item(
          "@" +
            pair +
            " · " +
            rub(
              requests.reduce((v, r) => v + r.amount, 0),
              true,
            ),
          "Заявок · " + requests.length,
        ) +
        group(requests, (r) =>
          item(
            rub(r.amount, true),
            "До " + stamp(r.expires),
            choose("decision", "Одобрить", r.id + "/allow") +
              choose("decision", "Уточнить", r.id + "/review") +
              choose("decision", "Отклонить", r.id + "/deny"),
          ),
        ),
    ) +
    (x.history.length
      ? "<h3>Ваши решения за неделю</h3>" +
        group(x.history, (r) =>
          item(
            "@" + r.owner + " → @" + r.recipient + " · " + rub(r.amount, true),
            stamp(r.decided) +
              " · " +
              {
                allow: "Одобрено",
                review: "Запрошено уточнение",
                deny: "Отклонено",
              }[r.state],
          ),
        )
      : "")
  );
}

async function guardAction(a, id, button) {
  if (a === "guardSettings") return guardSettings();
  if (a === "guardReceipt") {
    const r = await api("transfer-receipt/" + encodeURIComponent(id), undefined, data.owner, payTimeout());
    if (r.tx !== id || (button && (!button.isConnected || (button.closest("dialog") && !modal.open)))) return;
    return dialog(
      "Квитанция · учебный перевод",
      item(
        (r.amount < 0 ? "Списание" : "Зачисление") +
          " · " +
          rub(Math.abs(r.amount), true),
        (r.amount < 0 ? "Кому" : "От кого") + " · @" + r.counterparty,
      ) +
        item(r.at ? stamp(r.at) : r.day, "Номер перевода · " + r.tx) +
        item("Комиссия", rub(r.fee, true)) +
        (r.pair ? item("Исходный перевод · "+rub(r.pair.amount,true), r.pair.tx)
          + item("Осталось после всех возвратов",rub(r.pair.outstanding,true)) : "") +
        bankAccess.handed() + btn("largeReceipt","Печать крупно",null,"secondary",r.tx) +
        btn("receiptRoll","Лента 80 мм",null,"secondary",r.tx) +
        btn("receiptPractice","Лист для сверки",null,"secondary",r.tx) +
        btn("trPdf", "Скачать PDF", "Download", "primary", r.tx) +
        (r.amount < 0 && !r.is_return
          ? btn("trRepeat", "Повторить", "RefreshCw", "secondary", r.tx) +
            btn("trSchedule", "Автоперевод", "CalendarDays", "secondary", r.tx)
          : "") +
        (r.amount > 0
          ? item("Доступно к возврату", rub(r.remaining, true)) +
            (r.remaining
              ? choose("guardReturn", "Вернуть часть или всё", r.tx)
              : "") +
            choose("guardErase", "Скрыть комментарий у меня", r.tx)
          : "") +
        (r.amount < 0 ? choose("protectFeedback", "Сообщить о давлении", r.tx) : "") +
        choose("workCase", "Обратиться по переводу", r.tx) +
        "<p>Без движения реальных денег. Код справки Mango AI · MB-07</p>",
    );
  }
  if (a === "guardErase") {
    return dialog(
      "Убрать комментарий?",
      "<p>В вашей истории останутся имя отправителя и реквизиты операции. Восстановить текст нельзя. У отправителя сохранится своя копия.</p>",
      "Убрать",
      async () => {
        await api(
          "transfer-receipt/" + encodeURIComponent(id) + "/hide-note",
          {},
        );
        await changed("Комментарий убран");
      },
    );
  }
  if (a === "guardReturn") {
    const r = await api("transfer-receipt/" + encodeURIComponent(id));
    if (!r.remaining) throw Error("Возврат уже выполнен");
    close();
    view = "send";
    await load(r.counterparty);
    const form = $("#transfer");
    form.elements.recipient.readOnly = true;
    form.elements.amount.value = (r.remaining / 100).toFixed(2);
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = "return_of";
    input.value = r.tx;
    const info = document.createElement("p");
    info.textContent =
      "Возврат по № " +
      r.tx +
      " · максимум " +
      rub(r.remaining, true) +
      ". Нужны проверка и подтверждение.";
    form.prepend(info, input);
    form.elements.amount.focus();
    return;
  }
  if (a === "guardReview") {
    const g = await api("guardian"),
      old = g.outgoing.find((r) => r.id === id && r.state === "review");
    if (!old) throw Error("Заявка больше недоступна");
    if (old.return_of) {
      await guardAction("guardReturn", old.return_of);
      const amount = $("#transfer").elements.amount;
      amount.value = Math.min(Number(amount.value), old.amount / 100).toFixed(
        2,
      );
      return message("Проверьте сумму возврата и подтвердите новую заявку.");
    }
    close();
    view = "send";
    await load(old.recipient);
    $("#transfer").elements.amount.value = (old.amount / 100).toFixed(2);
    return message("Прежняя заявка закрыта. Проверьте сумму и получателя.");
  }
  if (a === "guardAccept" || a === "guardLeave") {
    const accept = a === "guardAccept";
    return dialog(
      accept ? "Принять приглашение?" : "Прекратить участие?",
      "<p>@" +
        esc(id) +
        (accept
          ? " просит проверять демо-переводы. Вам будут видны сумма, логины и ваши решения за семь дней. Подтвердить перевод себе нельзя."
          : " увидит отказ в настройках. Его ожидающие согласования будут отозваны, переводы приостановлены до решения владельца.") +
        "</p>",
      "Подтвердить",
      async () => {
        await api("helper/" + encodeURIComponent(id), {
          action: accept ? "accept" : "leave",
        });
        await load();
        return approvals();
      },
    );
  }
}
