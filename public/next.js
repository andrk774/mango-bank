"use strict";
if ("serviceWorker" in navigator && window.isSecureContext)
  navigator.serviceWorker
    .register("/sw.js")
    .catch(() => message("Не удалось установить автономную страницу"));
const v4cash = (v, max = 100000000) =>
  /^0([,.]0{1,2})?$/.test(v.trim()) ? 0 : money(v, max);
const v4input = (label, name, val = "0") =>
  field(label, name, 'required inputmode="decimal" maxlength="14"', val);
function v4bracket(rows) {
  return rows.unknown ? " · требуют сверки " + rows.unknown : "";
}
function v4subtotal(x) {
  const raw = x.quantity * x.price;
  return (x.grams ? Math.floor((raw + 500) / 1000) : raw) - (x.discount || 0);
}
function v4cart(cart) {
  if (!cart) return "";
  return (
    '<div class="cart">' +
    cart.lines
      .map((x) =>
        item(
          (x.sku ? x.sku + " · " : "") + x.title,
          x.quantity +
            (x.grams ? " г × " : " × ") +
            rub(x.price) +
            (x.grams ? "/кг" : "") +
            (x.discount ? " − " + rub(x.discount) : "") +
            " = " +
            rub(v4subtotal(x)),
        ),
      )
      .join("") +
    item(
      "Скидка и доставка",
      "−" + rub(cart.discount) + " · +" + rub(cart.delivery),
    ) +
    "</div>"
  );
}
function v4bill(b) {
  const canIssue = data.rights.includes("fulfill");
  return (
    (b.order ? item("Заказ магазина", b.order) : "") +
    v4cart(b.cart) +
    (b.cart
      ? "<details><summary>Оценка возврата по позициям</summary><p>С учётом скидки, без доставки. Только расчёт по полной строке.</p>" +
        b.cart.lines
          .map((x, i) => item(x.title, rub(b.estimates[i])))
          .join("") +
        "</details>"
      : "") +
    (b.refund === null
      ? "<p>Сумма возврата неизвестна. Нужна сверка.</p>"
      : b.refund
        ? item("Возврат " + rub(b.refund), "Осталось " + rub(b.net))
        : "") +
    (b.refunds?.length
      ? "<details><summary>Сверки возврата</summary>" +
        b.refunds
          .map((x) =>
            item(
              stamp(x.at),
              x.amount === null
                ? "Сумма уточняется"
                : rub(x.amount) + " · накоплено " + rub(x.cumulative),
            ),
          )
          .join("") +
        "</details>"
      : "") +
    (b.ready
      ? item(
          "Готов к выдаче · " + stamp(b.ready),
          "Сборка " +
            b.assembly +
            " с" +
            (b.waiting == null ? "" : " · ожидание " + b.waiting + " с"),
        )
      : "") +
    (b.number
      ? item(
          "Выдача № " + b.number,
          "Заказ уже отмечен выданным · " + stamp(b.issued),
        )
      : b.status === "paid" && canIssue
        ? (!b.ready ? choose("v4ready", "Проверить сборку", b.id) : "") +
          (b.hold
            ? "<p>Выдача приостановлена. Нужна сверка у проверяющего магазина.</p>"
            : choose("v4issue", "Отметить выдачу", b.id))
        : "") +
    (b.payout
      ? item(
          "Выплата " + rub(b.payout.amount),
          "Комиссия " +
            rub(b.payout.fee) +
            (b.difference === null
              ? " · нужна сверка"
              : " · расхождение " + rub(b.difference)),
        )
      : "") +
    (data.rights.includes("finance")
      ? item(
          "Прямые расходы " + rub(b.direct),
          b.margin == null ? "Маржа пока неизвестна" : "Маржа " + rub(b.margin),
        ) +
        (b.payout
          ? item(
              "Удержано " + rub(b.payout.held),
              (b.expected != null
                ? "Ожидалось " + rub(b.expected)
                : "Сумма уточняется") +
                (b.tariff != null
                  ? " · комиссия по тарифу " +
                    rub(b.tariff) +
                    " · отклонение " +
                    rub(b.payout.fee - b.tariff)
                  : ""),
            )
          : "") +
        (b.parts?.length
          ? "<details><summary>Части выплаты</summary>" +
            b.parts
              .map((x) =>
                item(
                  "№ " + x.reference,
                  rub(x.amount) + " · комиссия " + rub(x.fee),
                ),
              )
              .join("") +
            "</details>"
          : "") +
        (b.versions?.length
          ? "<details><summary>История сверок</summary>" +
            b.versions
              .map((x) =>
                item(
                  stamp(x.at) + " · @" + x.actor + " · " + x.reason,
                  rub(x.amount) +
                    " · комиссия " +
                    rub(x.fee) +
                    " · удержано " +
                    rub(x.held) +
                    (x.amount_delta != null
                      ? " · изменение " +
                        rub(x.amount_delta) +
                        " · комиссии " +
                        rub(x.fee_delta)
                      : ""),
                ),
              )
              .join("") +
            "</details>"
          : "") +
        (b.net !== null && !b.parts?.length
          ? choose("v4payout", "Сверить выплату", b.id)
          : "")
      : "") +
    (b.dispute
      ? item(
          "Запрошен возврат " + rub(b.dispute.amount),
          b.dispute.closed
            ? "Закрыто " + stamp(b.dispute.closed)
            : "Срок магазина " +
                b.dispute.internal +
                " · срок партнёра " +
                (b.dispute.partner || "не указан") +
                " · сначала " +
                (b.dispute.partner && b.dispute.partner < b.dispute.internal
                  ? "ответить партнёру"
                  : "разобрать заявку"),
          b.dispute.closed
            ? ""
            : choose("v4closeDispute", "Завершить разбор", b.id),
        )
      : data.rights.includes("check") &&
          b.mode !== "live" &&
          ["paid", "partial_refund"].includes(b.status)
        ? choose("v4dispute", "Заявка на возврат", b.id)
        : "") +
    (data.rights.includes("check")
      ? choose("v4evidence", "Материалы заказа", b.id)
      : "")
  );
}
function v4line(row = {}) {
  return (
    '<fieldset class="cartline"><legend>Товар</legend>' +
    choose("v4product", "Выбрать товар") +
    (data.owner === data.user.name
      ? choose("v4catalog", "Записать в каталог")
      : "") +
    field("Артикул", "sku", 'maxlength="40"', row.sku) +
    field("Название", "product", 'required maxlength="80"', row.title) +
    selectBox(
      "Единица",
      "unit",
      { items: "Штуки", grams: "Граммы · цена за кг" },
      row.grams ? "grams" : "items",
    ) +
    field(
      "Количество",
      "quantity",
      'type="number" required min="1" max="10000"',
      row.quantity || 1,
    ) +
    v4input(
      "Цена за единицу или кг, ₽",
      "price",
      row.price ? row.price / 100 : "",
    ) +
    v4input(
      "Скидка на всю позицию, ₽",
      "lineDiscount",
      (row.discount || 0) / 100,
    ) +
    choose("v4remove", "Убрать товар") +
    "</fieldset>"
  );
}
function v4editor(cart) {
  return (
    field("Номер заказа магазина · необязательно", "order", 'maxlength="64"') +
    '<div id="products">' +
    (cart ? cart.lines.map(v4line).join("") : "") +
    "</div>" +
    choose("v4add", "Добавить товар") +
    (cart ? choose("v4clear", "Не переносить товары") : "") +
    '<div id="extras" ' +
    (cart ? "" : "hidden") +
    "><small>Весовую позицию округляем до копейки. Полкопейки округляем вверх.</small>" +
    v4input("Скидка на заказ, ₽", "discount", (cart?.discount || 0) / 100) +
    v4input("Доставка, ₽", "delivery", (cart?.delivery || 0) / 100) +
    "</div>"
  );
}
function v4read(d) {
  const lines = [...modal.querySelectorAll(".cartline")].map((row) => ({
    sku: row.querySelector("[name=sku]").value,
    grams: row.querySelector("[name=unit]").value === "grams",
    discount: v4cash(row.querySelector("[name=lineDiscount]").value),
    title: row.querySelector("[name=product]").value,
    quantity: Number(row.querySelector("[name=quantity]").value),
    price: money(row.querySelector("[name=price]").value),
  }));
  if (lines.length) {
    const discount = v4cash(d.discount),
      delivery = v4cash(d.delivery),
      subtotal = lines.reduce((sum, row) => sum + v4subtotal(row), 0);
    if (lines.some((x) => v4subtotal(x) < 0) || discount > subtotal)
      throw Error("Скидка больше суммы товаров");
    d.amount = String((subtotal - discount + delivery) / 100);
    d.cart = { lines, discount, delivery };
  }
  for (const k of [
    "sku",
    "unit",
    "lineDiscount",
    "discount",
    "delivery",
    "product",
    "quantity",
    "price",
  ])
    delete d[k];
}
function v4sync() {
  if (!modal.querySelector("[data-act=v4draft]"))
    modal
      .querySelector("form")
      .insertAdjacentHTML(
        "beforeend",
        choose("v4draft", "Сохранить состав") +
          choose("v4restore", "Загрузить мой черновик") +
          "<small>Личный черновик магазина. При загрузке форма заменяется, способ оплаты выбирается заново.</small>",
      );
  const has = !!modal.querySelector(".cartline");
  $("#extras").hidden = !has;
  for (const input of modal.querySelectorAll("#extras input"))
    input.disabled = !has;
  const field = modal.querySelector("[name=amount]");
  field.disabled = has;
  field.closest("label").hidden = has;
}
async function v4wallets() {
  const items = await api("wallets");
  const choices = Object.fromEntries(
    items.map((x) => [x.id, x.title + " · " + rub(x.balance)]),
  );
  const request = key();
  dialog(
    "Свои кошельки",
    "<p>Личный учёт. Перенос денег между кошельками не меняет доходы и расходы журнала.</p>" +
      group(items, (x) => item(x.title, rub(x.balance))) +
      (items.length ? '<details id="wallet-movements"></details>' : "") +
      choose("v4wallet", "Добавить кошелёк") +
      (items.length ? choose("v4daily", "Бюджет на день") : "") +
      (items.length > 1
        ? "<h3>Перенести между кошельками</h3>" +
          selectBox("Откуда", "src", choices) +
          selectBox("Куда", "dst", choices, String(items[1].id)) +
          amount()
        : ""),
    items.length > 1 ? "Перенести" : "",
    async (d) => {
      await api("wallets/move", {
        src: Number(d.src),
        dst: Number(d.dst),
        amount: money(d.amount, 1000000000),
        key: request,
      });
      return v4wallets();
    },
  );
  if(items.length)walletLine($("#wallet-movements"),items);
}
async function v4holds() {
  const x = await api("holds");
  dialog(
    "Переводы на паузе",
    "<p>Деньги не списаны. Перед повторным подтверждением сверьте получателя и время каждой заявки.</p>" +
      group(x.items, (h) =>
        item(
          "@" + h.recipient + " · " + rub(h.amount, true),
          h.note +
            " · подтвердить с " +
            new Date(h.ready * 1000).toLocaleTimeString("ru-RU") +
            " до " +
            new Date(h.expires * 1000).toLocaleTimeString("ru-RU"),
          choose("v4stop", "Отменить перевод", h.id) +
            choose("protectAppeal", "Оспорить паузу", h.id) +
            (h.ready <= x.now
              ? choose("v4send", "Подтвердить перевод", h.id)
              : ""),
        ),
      ) +
      choose("v4holds", "Обновить"),
  );
  for (const button of modal.querySelectorAll("[data-act=v4send],[data-act=v4stop]")) {
    const h = x.items.find(item => item.id === button.dataset.id);
    if (h) button.transferOrder = {amount: h.amount, recipient: h.recipient, isReturn: h.is_return};
  }
}
async function v4action(a, id, button) {
  switch (a) {
    case "v4draft": {
      const d = modal.querySelector("form").elements;
      const lines = [...modal.querySelectorAll(".cartline")].map((row) => {
        const get = (name) => row.querySelector("[name=" + name + "]").value;
        return {
          sku: get("sku"),
          title: get("product"),
          quantity: get("quantity"),
          grams: get("unit") === "grams",
          price: get("price"),
          discount: get("lineDiscount"),
        };
      });
      await api("shop/draft", {
        order: d.order.value,
        title: d.title.value,
        discount: d.discount.value,
        delivery: d.delivery.value,
        lines,
      });
      return message("Состав сохранён без создания счёта");
    }
    case "v4restore": {
      const x = await api("shop/draft");
      if (!modal.contains(button)) return;
      const d = modal.querySelector("form").elements;
      for (const k of ["title", "order", "delivery", "discount"])
        d[k].value = x[k];
      d.amount.value = "";
      d.gateway.value = "demo";
      $("#products").replaceChildren();
      for (const row of x.lines) {
        $("#products").insertAdjacentHTML("beforeend", v4line());
        const el = $("#products").lastElementChild;
        for (const [k, v] of Object.entries({
          sku: row.sku,
          product: row.title,
          quantity: row.quantity,
          price: row.price,
          lineDiscount: row.discount,
          unit: row.grams ? "grams" : "items",
        }))
          el.querySelector("[name=" + k + "]").value = v;
      }
      return v4sync();
    }
    case "v4catalog":
    case "v4product": {
      const row = button.closest(".cartline"),
        get = (k) => row.querySelector("[name=" + k + "]");
      const sku = get("sku").value.trim();
      if (a === "v4catalog") {
        await api("shop/products", {
          sku,
          title: get("product").value,
          price: money(get("price").value),
        });
        return message("Товар сохранён в каталоге");
      }
      const list = await api("shop/products");
      const match = list.find((x) => x.sku === sku);
      if (match) {
        get("product").value = match.title;
        get("price").value = match.price / 100;
      } else {
        row.querySelector("details")?.remove();
        row.insertAdjacentHTML(
          "beforeend",
          "<details open><summary>Каталог</summary>" +
            group(list, (x) =>
              item(
                x.sku + " · " + x.title,
                rub(x.price),
                choose("v4choose", "Подставить", JSON.stringify(x)),
              ),
            ) +
            "</details>",
        );
      }
      return;
    }
    case "v4choose": {
      const row = button.closest(".cartline"),
        x = JSON.parse(id);
      row.querySelector("[name=sku]").value = x.sku;
      row.querySelector("[name=product]").value = x.title;
      row.querySelector("[name=price]").value = x.price / 100;
      row.querySelector("details").remove();
      return;
    }
    case "v4dispute":
      return dialog(
        "Заявка на разбор возврата",
        "<p>Укажите запрошенную покупателем сумму. Заявка не изменяет оплату и выручку. Сроки по UTC.</p>" +
          amount() +
          field("Срок магазина", "internal", 'required type="date"') +
          field("Ответ партнёру до", "partner", 'type="date"'),
        "Открыть разбор",
        async (d) => {
          await api("bills/" + id + "/dispute", {
            amount: money(d.amount),
            internal: d.internal,
            partner: d.partner || null,
          });
          return act("detail", id);
        },
      );
    case "v4closeDispute":
      return dialog(
        "Закрыть заявку",
        "<p>Статус оплаты сохранится. Закрытие не подтверждает возврат денег.</p>",
        "Завершить",
        async () => {
          await api("bills/" + id + "/dispute/close", {});
          return act("detail", id);
        },
      );
    case "v4add":
      if (modal.querySelectorAll(".cartline").length >= 50)
        throw Error("До 50 товаров");
      $("#products").insertAdjacentHTML("beforeend", v4line());
      v4sync();
      $("#products").lastElementChild.querySelector("[name=sku]").focus();
      return;
    case "v4remove":
      button.closest(".cartline").remove();
      return v4sync();
    case "v4clear":
      $("#products").replaceChildren();
      button.remove();
      return v4sync();
    case "v4queue": {
      const list = await api("fulfillment");
      return dialog(
        "Оплачены и ждут выдачи",
        choose("v4queue", "Обновить очередь") +
          group(list, (x) =>
            item(
              (x.external || x.id) + " · " + x.title,
              modes[x.mode] +
                " · " +
                rub(x.amount) +
                " · оплачено " +
                stamp(x.paid) +
                (x.ready ? " · готово " + stamp(x.ready) : ""),
              choose("detail", "Открыть", x.id),
            ),
          ),
      );
    }
    case "v4evidence": {
      const b = await api("bills/" + id);
      return dialog(
        "Материалы заказа",
        "<p>Для внутреннего разбора. Без ссылок и реквизитов оплаты.</p>" +
          item(
            b.order || b.id,
            modes[b.mode] + " · " + states[b.status] + " · " + rub(b.amount),
          ) +
          v4cart(b.cart) +
          item("Создан", stamp(b.created)) +
          item("Оплачен", stamp(b.paid)) +
          item("Готов к выдаче", stamp(b.ready)) +
          item(
            b.number ? "Выдача № " + b.number : "Нет отметки выдачи",
            stamp(b.issued),
          ) +
          (b.refunds || [])
            .map((x) =>
              item(
                "Возврат · " + stamp(x.at),
                x.amount == null ? "Сумма уточняется" : rub(x.amount),
              ),
            )
            .join(""),
      );
    }
    case "v4ready": {
      const b = await api("bills/" + id),
        lines = b.cart?.lines || [];
      return dialog(
        "Сверьте комплектацию",
        item(b.title, b.order || b.id) +
          lines
            .map((x, i) =>
              field(
                esc(
                  (x.sku || "№ " + (i + 1)) +
                    " · " +
                    x.title +
                    " · нужно " +
                    x.quantity +
                    (x.grams ? " г" : " шт."),
                ),
                "packed" + i,
                'required type="number" min="0" max="10000"',
              ),
            )
            .join(""),
        "Заказ собран",
        async (d) => {
          const result = await api("bills/" + id + "/ready", {
            quantities: lines.map((_, i) => Number(d["packed" + i])),
          });
          if (!result.ready)
            throw Error(
              result.missing
                .map((q, i) =>
                  !q
                    ? ""
                    : lines[i].title +
                      (q > 0 ? " · не хватает " : " · лишних ") +
                      Math.abs(q) +
                      (lines[i].grams ? " г" : " шт."),
                )
                .filter(Boolean)
                .join(" / "),
            );
          return act("detail", id);
        },
      );
    }
    case "v4issue": {
      const b = await api("bills/" + id);
      const required = b.mode !== "demo" || data.owner !== data.user.name;
      return dialog(
        "Подтвердите выдачу",
        item(b.title, "Номер заказа · " + id) +
          "<p>Сохранится внутренняя отметка. Это действие не отправляет товар покупателю.</p>" +
          field(
            "Последние четыре символа номера" +
              (required ? "" : " · необязательно для владельца в демо"),
            "suffix",
            'maxlength="4" autocomplete="off" ' + (required ? "required" : ""),
          ),
        "Заказ выдан",
        async (d) => {
          await api("bills/" + id + "/fulfill", d);
          return act("detail", id);
        },
      );
    }
    case "v4payout": {
      const b = await api("bills/" + id);
      return dialog(
        "Сверка с выпиской",
        item(b.title, "После возвратов " + rub(b.net)) +
          v4input("Временно удержано, ₽", "held", (b.payout?.held || 0) / 100) +
          field(
            "Тариф на исходную сумму, %",
            "rate",
            'inputmode="decimal"',
            b.payout?.rate == null ? "" : b.payout.rate / 100,
          ) +
          (b.payout
            ? field("Причина исправления", "reason", 'required maxlength="160"')
            : "") +
          v4input("Комиссия, ₽", "fee", (b.payout?.fee || 0) / 100) +
          v4input(
            "Выплачено по заказу, ₽",
            "amount",
            b.payout ? b.payout.amount / 100 : "",
          ),
        "Сохранить и сверить",
        async (d) => {
          await api("bills/" + id + "/payout", {
            amount: v4cash(d.amount),
            fee: v4cash(d.fee),
            held: v4cash(d.held),
            rate: d.rate ? v4cash(d.rate, 10000) : null,
            reason: d.reason || "",
          });
          return act("detail", id);
        },
      );
    }
    case "v4batch":
      return dialog(
        "Распределить выплату",
        "<p>Только учебные и тестовые заказы одного подключения. По строке на заказ. Комиссия указывается по текущей части.</p>" +
          field("Номер выплаты", "reference", 'required maxlength="64"') +
          amount() +
          textarea(
            "lines",
            "Номер заказа, выплата в копейках, комиссия · разделитель ;",
            32000,
          ),
        "Проверить и записать",
        async (d) => {
          const lines = d.lines
            .trim()
            .split(/\r?\n/)
            .map((x) => {
              const [bill, amt, fee, ...rest] = x
                .split(";")
                .map((v) => v.trim());
              if (rest.length || !/^\d+$/.test(amt) || !/^\d+$/.test(fee))
                throw Error("Укажите три поля в строке через ;");
              return { bill, amount: Number(amt), fee: Number(fee) };
            });
          const result = await api("shop/payouts", {
            reference: d.reference,
            amount: money(d.amount, 50000000000),
            lines,
          });
          return dialog(
            "Выплата учтена",
            item(
              "№ " + d.reference,
              "Не распределено " + rub(result.unallocated),
            ),
          );
        },
      );
    case "v4forecast":
      return dialog(
        "Ожидание выплат",
        "<p>Расчёт по тестовым и учебным счетам. День оплаты по UTC, выходные в субботу и воскресенье.</p>" +
          field(
            "Рабочих дней после оплаты",
            "days",
            'required type="number" min="1" max="30"',
            "1",
          ) +
          field(
            "Исключённые даты через запятую",
            "excluded",
            'placeholder="2026-01-01, 2026-01-02"',
          ),
        "Рассчитать",
        async (d) => {
          const f = await api("shop/forecast", {
            days: +d.days,
            excluded: d.excluded
              .split(",")
              .map((x) => x.trim())
              .filter(Boolean),
          });
          return dialog(
            "План выплат",
            "<h3>Ставка по сверенным продажам</h3>" +
              group(f.rates, (x) =>
                item(
                  names[x.gateway] + " · " + modes[x.mode],
                  "Комиссия " +
                    rub(x.fees) +
                    " с " +
                    rub(x.gross) +
                    " · " +
                    (x.rate / 100).toFixed(2) +
                    "%",
                ),
              ) +
              "<h3>Просрочено</h3>" +
              group(f.overdue, (x) =>
                item(
                  names[x.gateway] + " · " + modes[x.mode] + " · " + x.age,
                  rub(x.total),
                ),
              ) +
              "<h3>Остаток по заказам</h3>" +
              group(f.upcoming, (x) =>
                item(
                  x.id,
                  x.due +
                    " · " +
                    rub(x.balance) +
                    (x.days_late ? " · задержка " + x.days_late + " дн." : ""),
                  choose("detail", "Счёт", x.id),
                ),
              ),
          );
        },
      );
    case "v4budget":
      return dialog(
        "Лимит расходов магазина",
        selectBox("Режим", "mode", modes) +
          selectBox("Статья", "category", costTypes) +
          field(
            "Месяц в формате ГГГГ-ММ",
            "month",
            "required",
            data.today.slice(0, 7),
          ) +
          amount(),
        "Установить",
        async (d) => {
          await api("shop/budget", {
            ...d,
            amount: money(d.amount, 1000000000),
          });
          return businessView();
        },
      );
    case "v4break":
      return dialog(
        "Точка безубыточности",
        v4input("Постоянные расходы, ₽", "fixed") +
          v4input("Средняя маржа заказа, ₽", "margin", ""),
        "Рассчитать",
        async (d) => {
          const x = await api("shop/break-even", {
            fixed: v4cash(d.fixed, 1000000000),
            margin: money(d.margin, 1000000000),
          });
          return dialog(
            "Точка безубыточности",
            item("Нужно продаж", x.count + " · с округлением вверх"),
          );
        },
      );
    case "v4attention": {
      const x = await api("attention");
      return dialog(
        "Что требует внимания",
        "<h3>Сверки и доставка</h3>" +
          group(x.issues, (t) =>
            item(
              t.reason,
              "@" +
                t.responsible +
                " · " +
                t.id +
                " · с " +
                stamp(t.created) +
                (t.due
                  ? " · следующая попытка " + stamp(t.due)
                  : " · проверить вручную сейчас"),
              choose("detail", "К счёту", t.id),
            ),
          ) +
          "<h3>Вопросы об оплате</h3>" +
          group(x.tickets, (t) =>
            item(
              "№ " + t.id,
              "@" + t.responsible + " · ответ до " + stamp(t.due),
              choose("thread", "Открыть", t.id),
            ),
          ),
      );
    }
    case "v4access": {
      const members = await api("shop/access");
      return dialog(
        "Права магазина",
        item(shopLabel(), "Текущие сотрудники") +
          group(
            Object.entries(members),
            ([name, m]) =>
              item(
                "@" + name,
                m.rights.map((k) => rights[k]).join(", ") +
                  (m.expires ? " · до " + stamp(m.expires) : "") +
                  (m.ceiling ? " · лимит " + rub(m.ceiling) : "") +
                  (m.tasks.length
                    ? " · проверки № " + m.tasks.join(", ")
                    : "") +
                  " · последняя сверка " +
                  (m.usage.check ? stamp(m.usage.check) : "не было") +
                  " · экспорт " +
                  (m.usage.export ? stamp(m.usage.export) : "не было"),
                choose("v4limits", "Смена и лимит", name),
              ),
            "Нет активных сотрудников",
          ) +
          choose("v4profile", "Назначить профиль") +
          choose("v4limits", "Настроить смену по логину") +
          "<p>Сначала предоставьте просмотр. Его отзыв снимает все права в этом магазине. Сотруднику потребуется заново войти.</p>" +
          field("Логин сотрудника", "name", "required") +
          selectBox(
            "Право",
            "role",
            Object.fromEntries(data.rights.map((k) => [k, rights[k]])),
          ) +
          selectBox("Действие", "mode", {
            grant: "Предоставить",
            revoke: "Отозвать",
          }),
        "Продолжить",
        async (d) => {
          const tasks = (await api("shop/access"))[d.name]?.tasks || [];
          return dialog(
            "Проверьте изменение прав",
            item(
              "@" + d.name,
              (d.mode === "grant" ? "Предоставить" : "Отозвать") +
                " · " +
                rights[d.role],
            ) +
              (tasks.length &&
              d.mode === "revoke" &&
              ["read", "check"].includes(d.role)
                ? item("Останутся без проверяющего", "№ " + tasks.join(", "))
                : ""),
            "Подтвердить",
            async () => {
              await api("shop/grants", {
                name: d.name,
                role: d.role,
                grant: d.mode === "grant",
              });
              await changed("Права обновлены");
            },
          );
        },
      );
    }
    case "v4profile":
      return dialog(
        "Профиль сотрудника",
        field("Логин сотрудника", "name", "required") +
          selectBox("Должность", "profile", {
            cashier: "Кассир",
            accountant: "Бухгалтер",
          }),
        "Сравнить права",
        async (d) => {
          const preview = await api("shop/profile", d);
          return dialog(
            "Права @" + d.name,
            item(
              "Добавятся",
              preview.add.map((k) => rights[k]).join(", ") || "—",
            ) +
              item(
                "Снимутся",
                preview.remove.map((k) => rights[k]).join(", ") || "—",
              ) +
              (preview.tasks.length
                ? item(
                    "Останутся без проверяющего",
                    "№ " + preview.tasks.join(", "),
                  )
                : ""),
            "Применить",
            async () => {
              await api("shop/profile", { ...d, confirm: preview.confirm });
              await changed("Профиль применён");
            },
          );
        },
      );
    case "v4limits": {
      const member = id ? (await api("shop/access"))[id] : null;
      let end = "";
      if (member?.expires) {
        const t = new Date(member.expires * 1000);
        end = new Date(t.getTime() - 60000 * t.getTimezoneOffset())
          .toISOString()
          .slice(0, 16);
      }
      return dialog(
        "Смена и лимит",
        "<p>Срок действует на все права сотрудника в этом магазине. Пустое поле снимает соответствующее ограничение. Сотруднику потребуется заново войти.</p>" +
          field(
            "Логин сотрудника",
            "name",
            id ? "required readonly" : "required",
            id,
          ) +
          field(
            "Конец смены по местному времени",
            "expires",
            'type="datetime-local"',
            end,
          ) +
          field(
            "Предельная сумма счёта, ₽",
            "ceiling",
            'inputmode="decimal"',
            member?.ceiling ? member.ceiling / 100 : "",
          ),
        "Проверить",
        (d) => {
          const expires = d.expires
              ? Math.floor(new Date(d.expires).getTime() / 1000)
              : null,
            ceiling = d.ceiling ? money(d.ceiling) : null;
          return dialog(
            "Проверьте ограничения",
            item(
              "@" + d.name,
              (expires ? "До " + stamp(expires) : "Без срока") +
                " · " +
                (ceiling ? rub(ceiling) : "без лимита"),
            ),
            "Сохранить",
            async () => {
              await api("shop/limits", { name: d.name, expires, ceiling });
              await changed("Ограничения обновлены");
            },
          );
        },
      );
    }
    case "v4wallets":
      return v4wallets();
    case "v4wallet":
      return dialog(
        "Новый кошелёк",
        field("Название", "title", 'required maxlength="40"') +
          v4input("Остаток, ₽", "opening"),
        "Создать",
        async (d) => {
          await api("wallets", {
            title: d.title,
            opening: v4cash(d.opening, 1000000000),
          });
          return v4wallets();
        },
      );
    case "v4daily":
      return dialog(
        "Бюджет на день",
        field("Дата следующего дохода", "payday", 'required type="date"') +
          v4input("Неприкосновенный запас, ₽", "reserve") +
          "<small>До дня дохода включаем платежи календаря и просроченные обязательства. Удалите уже оплаченные обязательства из календаря.</small>",
        "Рассчитать",
        async (d) => {
          const x = await api("daily", {
            payday: d.payday,
            reserve: v4cash(d.reserve, 1000000000),
          });
          dialog(
            "Бюджет на день",
            "<h2>" +
              rub(x.daily) +
              " в день</h2>" +
              item("В кошельках " + rub(x.balance), "Запас " + rub(x.reserve)) +
              group(
                x.items,
                (r) => item(r.title, r.day + " · −" + rub(r.amount)),
                "Нет обязательных платежей",
              ) +
              item(
                x.free < 0
                  ? "Дефицит " + rub(-x.free)
                  : "Остаётся " + rub(x.free),
                "Дней до дохода " + x.days + " · округлено вниз до копейки",
              ) +
              choose("v4daily", "Пересчитать"),
          );
        },
      );
    case "v4holds":
      return v4holds();
    case "v4stop":
    case "v4send":
      return transferUI.decideHold(button, a === "v4stop");
    case "v4undo": {
      const path = "imports/" + id + "/undo",
        x = await api(path, {});
      return dialog(
        "Отмена импорта",
        item(
          "Записей в загрузке " + x.count,
          "Обычные строки будут удалены. Другие загрузки останутся.",
        ) +
          (x.edited.length
            ? "<h3>Изменённые или архивные записи</h3>" +
              group(x.edited, (e) =>
                item(e.title, e.day + " · " + rub(e.amount)),
              ) +
              selectBox("Что с ними сделать", "edits", {
                keep: "Сохранить в журнале",
                delete: "Удалить вместе с загрузкой",
              })
            : ""),
        "Подтвердить отмену",
        async (d) => {
          const r = await api(path, { confirm: x.confirm, ...d });
          await changed("Удалено записей " + r.deleted);
        },
      );
    }
    case "v4edit": {
      const e = data.entries.find((i) => String(i.id) === id);
      return dialog(
        "Изменить запись",
        field("Дата", "day", 'required type="date"', e.day) +
          field("Название", "title", 'required maxlength="80"', e.title) +
          field(
            "Категория",
            "category",
            'required maxlength="32"',
            e.category,
          ) +
          selectBox(
            "Тип",
            "type",
            { out: "Расход", in: "Доход" },
            e.amount > 0 ? "in" : "out",
          ) +
          v4input("Сумма, ₽", "amount", Math.abs(e.amount) / 100),
        "Сохранить",
        async (d) => {
          const { type, ...row } = d;
          const before=data.entries.slice(), period=month, user=data.user.name;
          await api("entries/" + id + "/edit", {
            ...row,
            amount: money(d.amount, 1000000000) * (type === "in" ? 1 : -1),
          });
          await changed("Запись обновлена");
          showJournalRecalculation(before,period,user);
        },
      );
    }
    case "v4merge": {
      const [target, source] = id.split("/");
      return dialog(
        "Объединить обращения",
        item(
          "№ " + source + " → № " + target,
          "История останется доступна. Ответы продолжатся в № " + target,
        ),
        "Объединить",
        async () => {
          await api("support/" + target + "/merge", { source: Number(source) });
          await load();
          return showThread(target);
        },
      );
    }
    case "v4journalCsv": {
      const filters = JSON.parse(id);
      return exportCsv(button, "export?" + new URLSearchParams(filters), "Личный журнал · " + filters.month);
    }
    case "v4shopCsv":
      return exportCsv(button, "shop.csv?" + new URLSearchParams({day: id, shop: data.owner}), "Продажи · " + id);
    case "v4csv":
      return exportCsv(button, "find", "Поиск операций", {...JSON.parse(id), download: true});
  }
}
