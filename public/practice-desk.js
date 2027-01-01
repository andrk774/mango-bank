"use strict";
// These exercises operate on synthetic examples. They never initiate transfers.
const PracticeDesk = (() => {
  function append(parent, tag, label = "", cls = "") {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = label;
    parent.append(node);
    return node;
  }
  function button(parent, title, run) {
    const el = append(parent, "button", title, "secondary");
    el.type = "button";
    el.onclick = run;
    return el;
  }
  function number(parent, label, key, initial, max = 1000000) {
    const el = append(append(parent, "label", label), "input");
    Object.assign(el, {
      name: key,
      type: "number",
      value: initial,
      min: 0,
      max,
      required: true,
    });
    return el;
  }
  function panel(body, title) {
    const root = document.createElement("section");
    root.className = "work-panel";
    body.replaceChildren(root);
    append(root, "h3", title);
    return root;
  }
  const examples = [
    [
      "Телефон",
      "Поздравляем с призом! Оплатите доставку сейчас, иначе отдадим подарок следующему.",
      "Просят аванс за обещанную выгоду",
      "Обычная покупка в магазине",
      "Вы ничего не заказывали. Обещание приза используют, чтобы получить предоплату.",
    ],
    [
      "Мессенджер",
      "Мне сказали, что перевод пришёл вам по ошибке. Верните 700 ₽. В вашем журнале новых зачислений нет.",
      "Остановиться, зачисления нет",
      "Отправить по скриншоту",
      "Проверьте зачисление в своём журнале. В этом примере возвращать нечего.",
    ],
    [
      "Сообщение",
      "Подтвердите личность по номеру в письме. Как проверить отправителя?",
      "Позвонить по номеру из договора",
      "Набрать номер из сообщения",
      "Используйте независимый источник контакта.",
    ],
    [
      "Звонок",
      "Для помощи включите показ экрана.",
      "Отказать и закончить звонок",
      "Показать экран",
      "Отказ прерывает опасную ветвь. Устанавливать программы не нужно.",
    ],
    [
      "Первый звонок",
      "Осталась минута, решайте немедленно!",
      "Давление сроком",
      "Обещание выгоды",
      "Первая реплика торопит вас.",
    ],
    [
      "Продолжение звонка",
      "При оплате сегодня получите двойные бонусы.",
      "Обещание выгоды",
      "Давление авторитетом",
      "Во второй реплике предлагают выгоду.",
    ],
    [
      "Запланированный счёт",
      "Сегодня последний день оплаты. Договор, номер счёта и сумма совпадают с записью в кабинете.",
      "Проверить срок и реквизиты по договору",
      "Объявить сообщение мошенничеством из-за срока",
      "Одна срочность сама по себе не доказывает обман.",
    ],
    [
      "Магазин",
      "Директор в чате требует срочно оплатить новую поставку в обход согласования.",
      "Передать заявку уполномоченному сотруднику",
      "Заплатить по устной просьбе",
      "Порядок сверки магазина обязателен и для срочной заявки.",
    ],
    [
      "Электронное письмо",
      "Вы выиграли поездку. Бронь действительна после немедленного сбора за оформление.",
      "Отказаться от аванса, проверить организатора",
      "Отправить сбор до проверки",
      "Теперь обещание выгоды и предоплата встретились в письме.",
    ],
  ];
  function pressure(body) {
    const root = panel(body, "Пауза перед решением");
    let index = 0,
      score = 0;
    function next() {
      root.replaceChildren();
      const i = index++;
      if (i === examples.length) {
        append(root, "h3", "Безопасные решения · " + score + " из " + i);
        button(root, "Пройти ещё раз", () => pressure(body));
        return;
      }
      const [channel, prompt, yes, no, explain] = examples[i];
      append(root, "h3", i + 1 + " / " + examples.length + " · " + channel);
      append(root, "p", prompt);
      const clock = append(root, "small", "30 с · время не влияет на оценку");
      let remaining = 30,
        paused = false,
        answered = false;
      const timer = setInterval(() => {
        if (!clock.isConnected || answered) {
          clearInterval(timer);
          return;
        }
        if (!paused && remaining > 0)
          clock.textContent = --remaining + " с · время не влияет на оценку";
        if (!remaining) clearInterval(timer);
      }, 1000);
      const pause = button(root, "Взять паузу", () => {
        paused = !paused;
        pause.textContent = paused ? "Продолжить" : "Взять паузу";
      });
      const choices = append(root, "div", "", "actions");
      const result = append(root, "p");
      result.setAttribute("role", "status");
      for (const answer of Math.random() < 0.5 ? [yes, no] : [no, yes]) {
        button(choices, answer, () => {
          if (answered) return;
          answered = true;
          clearInterval(timer);
          const ok = answer === yes;
          score += Number(ok);
          choices.remove();
          pause.remove();
          clock.remove();
          result.textContent = (ok ? "Верно. " : "Разбор. ") + explain;
          button(root, i === examples.length - 1 ? "Итог" : "Далее", next);
        });
      }
    }
    next();
  }
  function atm(body) {
    const root = panel(body, "Учебный банкомат");
    append(
      root,
      "p",
      "Банкноты по 100 ₽. Лимит лотка 40 шт. Упражнения не меняют счёт.",
    );
    const settings = append(root, "div", "", "pl-fields");
    const count = number(settings, "Купюр", "count", 5, 100);
    const bad = number(settings, "Возвращено", "bad", 1, 100);
    const debit = number(settings, "Списано, ₽", "debit", 1000);
    const cash = number(settings, "Выдано, ₽", "cash", 600);
    const wait = number(settings, "Таймер возврата, с", "wait", 10, 60);
    const hour = number(settings, "Время визита, ч", "hour", 20, 23);
    const available = append(root, "p");
    const controls = append(root, "div", "", "actions"),
      status = append(root, "p");
    status.setAttribute("role", "status");
    const side = append(root, "div", "", "actions");
    const report = append(root, "details");
    append(report, "summary", "Экран инструктора · попытки");
    const log = append(report, "div");
    let phase = "idle",
      value = 0,
      timer;
    let attempt,
      serial = 0;
    function record(text) {
      append(attempt, "p", text);
      status.textContent = text;
    }
    function begin(kind) {
      reset();
      attempt = append(log, "section", "", "atm-attempt");
      append(attempt, "h4", "Попытка № " + ++serial + " · " + kind);
      if (log.children.length > 100) log.firstChild.remove();
    }
    function reset() {
      if (phase === "confirm" || phase === "cash")
        record("Прервано до подтверждения");
      clearTimeout(timer);
      phase = "idle";
      status.textContent = "";
      available.textContent =
        "Доступны · " +
        [
          "Улица · круглосуточно",
          ...(+hour.value >= 9 && +hour.value < 18 ? ["Зал · 09–18"] : []),
        ].join(", ");
    }
    settings.oninput = reset;
    reset();
    function check() {
      if (
        ![count, bad, debit, cash, wait, hour].every((i) => i.reportValidity())
      )
        return;
      return true;
    }
    function confirm() {
      if (phase === "confirm") {
        phase = "done";
        record("Зачислено условно " + value + " ₽");
      } else if (phase === "cash") {
        clearTimeout(timer);
        phase = "done";
        record(
          "Получено " +
            value +
            " ₽ · оспорить " +
            (+debit.value - value) +
            " ₽",
        );
      }
    }
    button(controls, "Пересчитать", () => {
      begin("Внесение");
      if (!check()) return record("Проверьте значения полей.");
      if (
        +count.value > 40 ||
        +bad.value > +count.value ||
        +bad.value === +count.value
      )
        return record(
          "Уточните число купюр. Лимит 40, нужны принятые банкноты.",
        );
      value = (+count.value - +bad.value) * 100;
      phase = "confirm";
      record(
        "Предварительно · принято " +
          value / 100 +
          " шт. · " +
          value +
          " ₽ · возвращено " +
          bad.value +
          " шт.",
      );
    });
    button(controls, "Выдать", () => {
      begin("Выдача");
      if (!check()) return record("Проверьте значения полей.");
      value = +cash.value;
      if (!value || value > +debit.value || value > 4000 || value % 100)
        return record("Проверьте сумму и лимит лотка.");
      phase = "cash";
      record("Заберите " + value + " ₽ до возврата в устройство");
      timer = setTimeout(() => {
        if (!root.isConnected || phase !== "cash") return;
        phase = "done";
        record(
          "Деньги возвращены в устройство · получено 0 ₽ · оспорить " +
            debit.value +
            " ₽",
        );
      }, +wait.value * 1000);
    });
    button(side, "Боковая кнопка · подтвердить", confirm);
    const pad = append(root, "fieldset");
    append(pad, "legend", "Экранная клавиатура");
    const pick = append(append(pad, "label", "Изменить поле"), "select");
    const inputs = [count, bad, debit, cash, wait, hour];
    for (const field of inputs) {
      pick.add(new Option(field.parentElement.textContent, field.name));
      field.onfocus = () => {
        pick.value = field.name;
        showValue();
      };
    }
    const current = () => inputs[pick.selectedIndex];
    const display = append(pad, "output");
    function showValue() {
      display.textContent = current().value || "Пусто";
    }
    pick.onchange = showValue;
    settings.addEventListener("input", showValue);
    showValue();
    const keys = append(pad, "div", "", "atm-keys");
    for (const key of [
      "1",
      "2",
      "3",
      "4",
      "5",
      "6",
      "7",
      "8",
      "9",
      "Сброс",
      "0",
      "Стереть",
    ]) {
      button(keys, key, () => {
        const field = current();
        const next =
          key === "Сброс"
            ? ""
            : key === "Стереть"
              ? field.value.slice(0, -1)
              : field.value + key;
        if (next.length > 7) return;
        field.value = next;
        field.dispatchEvent(new Event("input", { bubbles: true }));
      });
    }
    button(pad, "Экранная клавиша · Ввод", confirm);
    append(root, "h4", "Сверка по чеку");
    append(
      root,
      "p",
      "Терминал А2 · 14:10 · обращение 731. Найдите свою операцию.",
    );
    for (const choice of [
      "А2 · 14:12 · 731",
      "А2 · 14:10 · 731",
      "А1 · 14:10 · 731",
    ]) {
      button(root, choice, () => {
        begin("Сверка");
        record(
          choice === "А2 · 14:10 · 731"
            ? "Все поля чека совпали"
            : "Сверьте терминал, время и номер обращения",
        );
      });
    }
  }
  async function gifts(body) {
    const root = panel(body, "Учебные сертификаты");
    const endpoint = "planning-lab/gifts";
    const notice = append(root, "p");
    notice.setAttribute("role", "alert");
    const content = append(root, "div");
    let busy = false;
    async function perform(path, payload) {
      if (busy) return;
      busy = true;
      try {
        const info = await api(endpoint + path, payload);
        if (!root.isConnected) return;
        await draw();
        notice.textContent = info.sale
          ? "Остаток " + info.remaining + " ₽ · доплата " + info.demo + " ₽"
          : info.gift
            ? "Восстановлено · сертификат " +
              info.gift +
              " ₽ · демо " +
              info.demo +
              " ₽"
            : "Записано";
      } catch (e) {
        notice.textContent = e.message;
      } finally {
        busy = false;
      }
    }
    function form(title, fields, path, extra = {}) {
      const f = append(content, "form");
      append(f, "h4", title);
      const inputs = append(f, "div", "", "pl-fields");
      fields.forEach(([key, name, n]) => number(inputs, name, key, n));
      append(f, "button", title, "secondary").type = "submit";
      f.onsubmit = (e) => {
        e.stopPropagation();
        e.preventDefault();
        perform(path, {
          ...extra,
          ...Object.fromEntries(
            Array.from(new FormData(f), ([k, v]) => [k, +v]),
          ),
        });
      };
    }
    async function draw() {
      const report = await api(endpoint);
      if (!root.isConnected) return;
      content.replaceChildren();
      append(
        content,
        "p",
        "Обязательства " +
          report.liability +
          " ₽ · товары " +
          report.revenue +
          " ₽ · оплачено демо-средствами " +
          report.demo +
          " ₽",
      );
      form(
        "Выпустить",
        [
          ["cost", "Цена продажи, ₽", 900],
          ["face", "Номинал, ₽", 1000],
        ],
        "",
      );
      for (const c of report.cards) {
        append(
          content,
          "h4",
          "№ " +
            c.id.slice(-8) +
            (c.replacement ? " · заменён" : " · доступно " + c.balance + " ₽"),
        );
        append(
          content,
          "p",
          "Номинал " + c.face + " ₽ · цена продажи " + c.cost + " ₽",
        );
        if (!c.replacement)
          button(content, "Открытка получателя", () => {
            const card = append(content, "section", "", "gift-print");
            append(card, "h3", "Учебный сертификат · " + c.balance + " ₽");
            append(card, "p", "Только для занятий. Денежной стоимости нет.");
            button(card, "Печать", () => {
              const copy = card.cloneNode(true);
              copy.querySelectorAll("button").forEach((b) => b.remove());
              document.body.append(copy);
              try {
                window.print();
              } finally {
                copy.remove();
              }
            });
            button(card, "Скрыть", () => card.remove());
            card.scrollIntoView({ block: "nearest" });
          });
        if (c.balance) {
          form(
            "Применить к товарам",
            [
              ["goods", "Товары, ₽", 400],
              ["delivery", "Доставка вне сертификата, ₽", 50],
              ["use", "Списать, ₽", Math.min(300, c.balance)],
            ],
            "/pay",
            { card: c.id },
          );
          button(content, "Заменить экземпляр", () =>
            perform("/" + c.id + "/replace", {}),
          );
        }
        for (const sale of report.sales.filter((p) => p.card === c.id)) {
          append(
            content,
            "p",
            "Покупка · товары " +
              sale.goods +
              " ₽ · доставка " +
              sale.delivery +
              " ₽ · списано " +
              sale.used +
              " ₽ · остаток после покупки " +
              sale.remaining +
              " ₽" +
              (sale.cancelled ? " · отменена" : ""),
          );
          if (!sale.cancelled)
            button(content, "Отменить покупку", () =>
              perform("/" + sale.id + "/cancel", {}),
            );
        }
      }
    }
    await draw();
  }
  return { pressure, atm, gifts };
})();
