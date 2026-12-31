"use strict";
const buyerTools = (() => {
  const places = {
    "": "Без объекта",
    Квартира: "Квартира",
    Дача: "Дача",
    Дом: "Дом",
    Студия: "Студия",
    Гараж: "Гараж",
  };
  function badge() {
    return btn(
      "buyer",
      "Покупки" +
        (data.purchases_due ? " · напоминаний " + data.purchases_due : ""),
      "ShoppingBasket",
      "secondary",
    );
  }
  function edit(e) {
    const entry = e.entry ?? e.id;
    dialog(
      "Условия покупки",
      item(e.title, e.day + " · " + rub(-e.amount)) +
        selectBox("Объект без адреса", "place", places, e.place || "") +
        field(
          "Использований",
          "uses",
          'required type="number" min="0" max="100000" step="1"',
          e.uses || 0,
        ) +
        field(
          "Гарантия включительно",
          "warranty",
          'type="date" min="' + esc(e.day) + '"',
          e.warranty,
        ) +
        field(
          "Напомнить в кабинете",
          "remind",
          'type="date" min="' + esc(e.day) + '"',
          e.remind,
        ) +
        "<small>Очистите дату напоминания, когда оно перестанет быть нужно. Удаление расхода из журнала удалит и эти сведения.</small>" +
        choose("buyer", "Назад"),
      "Сохранить",
      async (d) => {
        await api("purchases/entry/" + entry, {
          version: e.version || 0,
          start: e.day,
          amount: e.amount,
          place: d.place,
          uses: +d.uses,
          warranty: d.warranty || null,
          remind: d.remind || null,
        });
        await refresh();
      },
    );
  }
  async function refresh() {
    const form = $("#action");
    await load();
    if (form.isConnected && modal.open) return act("buyer");
  }
  async function act(a, id, b) {
    if (a === "buyerWish") {
      const next = new Date(Date.parse(data.today) + 86400000)
        .toISOString()
        .slice(0, 10);
      return dialog(
        "Отложить решение",
        field("Название покупки", "title", 'required maxlength="60"') +
          amount() +
          field(
            "Вернуться к вопросу",
            "review",
            'required type="date" min="' + next + '"',
            next,
          ) +
          "<p>Напоминание только в кабинете. Деньги не резервируются и не списываются.</p>" +
          choose("buyer", "Назад"),
        "Отложить",
        async (d) => {
          await api("purchases/wish", {
            title: d.title,
            amount: money(d.amount, 1000000000),
            review: d.review,
          });
          await refresh();
        },
      );
    }
    if (a === "buyerRemove")
      return dialog(
        "Убрать из списка?",
        choose("buyer", "Оставить"),
        "Убрать",
        async () => {
          await api("purchases/wish/" + id + "/remove", {});
          await refresh();
        },
      );
    const x = await api("purchases");
    if (b && (!b.isConnected || (b.closest("dialog") && !modal.open))) return;
    if (a === "buyerEdit") {
      const row =
        x.notes.find((e) => e.entry === +id) ||
        data.entries.find((e) => e.id === +id && e.amount < 0);
      if (!row) throw Error("Покупка уже недоступна");
      return edit(row);
    }
    const sums = new Map();
    for (const r of x.notes)
      if (r.place) sums.set(r.place, (sums.get(r.place) || 0) - r.amount);
    dialog(
      "Покупки и гарантии",
      choose("buyerWish", "Отложить покупку") +
        "<p>Напоминания видны при открытии кабинета по календарю UTC. Точных адресов не требуется.</p>" +
        x.wishes
          .map((w) =>
            item(
              (w.review <= x.today ? "Время решить · " : "") + w.title,
              w.review + " · " + rub(w.amount),
              choose("buyerRemove", "Убрать", w.id),
            ),
          )
          .join("") +
        "<h3>По объектам за все месяцы</h3>" +
        [...sums].map(([place, sum]) => item(place, rub(sum))).join("") +
        (x.limited ? "<p>Учтены первые 500 записей из списка ниже.</p>" : "") +
        group(
          x.notes,
          (r) =>
            item(
              (r.remind && r.remind <= x.today ? "Проверить гарантию · " : "") +
                r.title,
              [
                r.day,
                r.place,
                r.warranty ? "Гарантия до " + r.warranty : "",
                r.remind ? "Напомнить " + r.remind : "",
                r.uses
                  ? "Использований " +
                    r.uses +
                    " · за раз " +
                    rub(Math.round(-r.amount / r.uses))
                  : "",
              ]
                .filter(Boolean)
                .join(" · "),
              choose("buyerEdit", "Изменить", r.entry),
            ),
          "Откройте расход в журнале через кнопку «Условия покупки», чтобы отметить объект или добавить гарантию.",
        ),
    );
  }
  return { badge, act };
})();
