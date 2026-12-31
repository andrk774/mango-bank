"use strict";
// Standalone teaching models. Only the selected scenario's form exists in memory.
// No saved browser state, network requests or ledger writes.
const bankWorkshop = (() => {
  const items = new Map();
  let category;
  function add(id, title, help, inputs, calculate) {
    items.set(id, { category, title, help, inputs, calculate });
  }
  const n = (label, start, min = 0, max = 1e7, decimals = 2) => ({
    label,
    start,
    min,
    max,
    decimals,
  });
  const count = (label, start, max, min = 1) => n(label, start, min, max, 0);
  const rate = (label, start) => n(label + ", %", start, 0, 100);
  const amount = (label, start, min = 0.01) => n(label + ", ₽", start, min);
  const term = count("Срок, месяцев", 12, 120);
  const principal = amount("Сумма", 150000, 1000);
  const yearly = rate("Годовая ставка", 15);
  const price = amount("Цена покупки", 36000);
  const units = (v) => v.toLocaleString("ru-RU", { maximumFractionDigits: 2 });
  const cash = (value) => units(value) + " ₽";
  const kopecks = (v) => Math.round((v + Number.EPSILON) * 100);
  const moneyText = (v) => cash(v / 100);
  // Convert percent to basis points before truncating. 1.15% of 10,000 is exactly 115.
  const awards = (sum, rate) =>
    Math.floor((kopecks(sum) * Math.round(rate * 100)) / 1000000);
  const row = (a, b) => [a, b];
  const rubRow = (a, b) => row(a, cash(b));
  const centsRow = (a, b) => row(a, moneyText(b));
  const bar = (label, v) => [label, cash(v), v];
  const guard = (valid, msg) => {
    if (!valid) throw Error(msg);
  };
  function evaluate(id, input) {
    const model = items.get(id);
    guard(
      model && input.length === model.inputs.length,
      "Проверьте параметры расчёта",
    );
    const args = model.inputs.map(({ label, min, max, decimals }, i) => {
      const raw = String(input[i]).trim().replace(",", ".");
      const v = Number(raw);
      guard(
        /^\d+(\.\d+)?$/.test(raw) &&
          v >= min &&
          v <= max &&
          (raw.split(".")[1]?.length || 0) <= decimals,
        label +
          " · от " +
          units(min) +
          " до " +
          units(max) +
          (decimals ? "" : " целыми числами"),
      );
      return v;
    });
    const output = model.calculate(...args);
    guard(
      !/NaN|Infinity|∞|undefined/.test(JSON.stringify(output)),
      "Значение вне диапазона учебной модели",
    );
    return output;
  }

  category = "Кредиты";
  // Outstanding principal and every transfer are integer kopecks. Last payment closes the balance.
  function loan(sum, annual, months, opts = {}) {
    let left = kopecks(sum),
      target = months,
      instalment,
      interest = 0,
      paid = 0;
    const records = [];
    const original = left;
    for (let i = 1; left > 0 && i <= target; i++) {
      const rate = (i >= opts.change ? opts.next : annual) / 1200;
      const regular = Math.round(left * rate);
      const charge = Math.round(
        left * rate * (i === 1 ? (opts.days ?? 30) / 30 : 1),
      );
      const remaining = target - i + 1;
      if (i === 1 || i === opts.change || (i === 2 && opts.reduce))
        instalment = rate
          ? Math.round(
              (left * rate) / -Math.expm1(-remaining * Math.log1p(rate)),
            )
          : Math.round(left / remaining);
      const part = opts.straight
        ? Math.floor(original / months)
        : Math.max(0, instalment - regular);
      const principal =
        i === target
          ? left
          : Math.min(left, part + (i === 1 ? kopecks(opts.extra || 0) : 0));
      left -= principal;
      interest += charge;
      paid += principal + charge;
      records.push({
        i,
        charge,
        principal,
        total: principal + charge,
        left,
        paid,
      });
    }
    return { paid, interest, records };
  }
  const loanInputs = [principal, yearly, term];
  const showLoan = (l) => [
    centsRow("Всего выплат", l.paid),
    centsRow("Проценты", l.interest),
    ...l.records.map((z) =>
      row(
        "Месяц " + z.i,
        moneyText(z.total) +
          " · проценты " +
          moneyText(z.charge) +
          " · долг после платежа " +
          moneyText(z.left),
      ),
    ),
  ];
  add(
    "extra",
    "Досрочное погашение",
    "Сверх первого аннуитетного взноса. Вариант А сохраняет срок, вариант Б сохраняет обычный платёж.",
    [...loanInputs, amount("Дополнительно", 20000, 0)],
    (sum, r, m, extra) => {
      const before = loan(sum, r, m),
        a = loan(sum, r, m, { extra, reduce: true }),
        b = loan(sum, r, m, { extra });
      guard(
        m > 1 && kopecks(extra) <= before.records[0].left,
        "Проверьте срок и доступную сумму досрочного погашения",
      );
      return [
        centsRow("А · экономия", before.interest - a.interest),
        centsRow("А · следующий платёж", a.records[1]?.total || 0),
        centsRow("Б · экономия", before.interest - b.interest),
        row("Б · срок", b.records.length + " мес."),
      ];
    },
  );
  add(
    "first",
    "Дата первого платежа",
    "Учебный год 360 дней. Первый период задан в днях, остальные по 30 дней.",
    [...loanInputs, count("Первый период, дней", 45, 90)],
    (sum, r, m, days) => showLoan(loan(sum, r, m, { days })),
  );
  add(
    "floating",
    "Смена ставки",
    "Аннуитет пересчитывается с начала указанного месяца.",
    [
      ...loanInputs,
      count("Месяц перехода", 5, 120, 2),
      rate("Новая годовая ставка", 20),
    ],
    (sum, r, m, change, next) => {
      guard(change <= m, "Месяц перехода должен попадать в срок кредита");
      return showLoan(loan(sum, r, m, { change, next }));
    },
  );
  add(
    "break",
    "Каникулы по основному долгу",
    "Первые месяцы выплачиваются только проценты. После паузы исходный график сдвигается, срок увеличивается.",
    [...loanInputs, count("Пауза, мес.", 2, 6)],
    (sum, r, m, pause) => {
      const l = loan(sum, r, m);
      const cost = Math.round((kopecks(sum) * r) / 1200);
      return [
        centsRow("Дополнительные проценты", pause * cost),
        centsRow("Всего", pause * cost + l.paid),
        ...Array.from({ length: pause }, (_, i) =>
          centsRow("Месяц " + (i + 1) + " · проценты", cost),
        ),
        ...l.records.map((z) =>
          centsRow("Месяц " + (pause + z.i) + " · основной график", z.total),
        ),
      ];
    },
  );
  add(
    "compare",
    "Два графика кредита",
    "Аннуитет и равные доли долга. Остаток от деления долга на срок переносится в конец.",
    loanInputs,
    (s, r, m) => {
      const a = loan(s, r, m),
        b = loan(s, r, m, { straight: true });
      return [
        centsRow("Проценты · аннуитет", a.interest),
        centsRow("Проценты · равные доли", b.interest),
        row(
          "Доплата в последней доле",
          (kopecks(s) % m) + " коп. из-за округления вниз",
        ),
        ...a.records.map((q, i) =>
          row(
            "Месяц " + q.i,
            moneyText(q.total) + " / " + moneyText(b.records[i].total),
          ),
        ),
      ];
    },
  );
  add(
    "option",
    "Услуга в кредит",
    "Плата за услугу добавляется к долгу с первого дня.",
    [...loanInputs, amount("Услуга", 4000)],
    (s, r, m, fee) => {
      const diff = loan(s + fee, r, m).paid - loan(s, r, m).paid;
      return [
        centsRow("Доплата за весь срок", diff),
        centsRow("В том числе проценты", diff - kopecks(fee)),
      ];
    },
  );
  add(
    "refinance",
    "Смена кредита",
    "Оставшийся срок одинаков. Расходы на переоформление оплачиваются сразу.",
    [
      ...loanInputs,
      rate("Новая годовая ставка", 10),
      amount("Расходы", 2500, 0),
    ],
    (s, r, m, next, cost) => {
      const a = loan(s, r, m),
        b = loan(s, next, m),
        net = (i) => a.records[i].paid - b.records[i].paid - kopecks(cost);
      const first = a.records.findIndex((_, i) => net(i) > 0);
      return [
        row(
          "Экономия превысит расходы",
          first < 0 ? "Не окупится" : "Месяц " + (first + 1),
        ),
        centsRow("Итоговая экономия", net(m - 1)),
      ];
    },
  );
  add(
    "length",
    "Влияние срока",
    "Сравните первый платёж и полную переплату по каждому сроку.",
    [principal, yearly],
    (s, r) =>
      [6, 12, 18, 24, 36, 48, 60].flatMap((m) => {
        const l = loan(s, r, m);
        return [
          bar(m + " мес. · взнос", l.records[0].total / 100),
          bar(m + " мес. · переплата", l.interest / 100),
        ];
      }),
  );
  add(
    "debts",
    "Два учебных долга",
    "Проценты за месяц платятся по обоим долгам. Весь остаток бюджета направляется сначала на один долг.",
    [
      amount("Долг А", 40000),
      rate("Ставка А в год", 10),
      amount("Долг Б", 65000),
      rate("Ставка Б в год", 23),
      amount("Месячный бюджет", 13500),
    ],
    (a, r, b, t, budget) => {
      function payoff(high) {
        const debts = [
          { v: kopecks(a), r },
          { v: kopecks(b), r: t },
        ].sort((x, y) => (high ? y.r - x.r : x.v - y.v));
        let cost = 0;
        for (let month = 1; month <= 600; month++) {
          const due = debts.reduce(
            (s, x) => s + Math.round((x.v * x.r) / 1200),
            0,
          );
          let spend = kopecks(budget) - due;
          if (spend <= 0) return "Не хватает для погашения";
          cost += due;
          for (const d of debts) {
            const pay = Math.min(d.v, spend);
            d.v -= pay;
            spend -= pay;
          }
          if (debts.every((x) => !x.v))
            return month + " мес. · проценты " + moneyText(cost);
        }
        return "Более 600 месяцев";
      }
      return [
        row("Меньший долг первым", payoff(false)),
        row("Высокая ставка первой", payoff(true)),
      ];
    },
  );

  category = "Сбережения";
  add(
    "ladder",
    "Лестница вкладов",
    "Сумма делится поровну на три вклада. По окончании каждого срока начисляются простые проценты.",
    [principal, yearly, count("Шаг, месяцев", 3, 36)],
    (s, r, gap) => {
      let free = 0;
      return [1, 2, 3].map((i) => {
        const part =
          Math.floor(kopecks(s) / 3) + (i === 3 ? kopecks(s) % 3 : 0);
        free += part + Math.round((part * r * i * gap) / 1200);
        return centsRow("Доступно через " + i * gap + " мес.", free);
      });
    },
  );
  const saverInputs = [
    principal,
    yearly,
    term,
    amount("Ежемесячное пополнение", 3000, 0),
  ];
  add(
    "savings",
    "Проценты и взносы",
    "Сравните капитализацию с ежемесячной выплатой и выберите время пополнения. График по кварталам для взносов в конце месяца.",
    saverInputs,
    (s, r, m, top) => {
      let start = kopecks(s),
        end = start,
        paid = 0;
      const quarters = [];
      for (let i = 1; i <= m; i++) {
        paid += Math.round(((kopecks(s) + (i - 1) * kopecks(top)) * r) / 1200);
        end += Math.round((end * r) / 1200) + kopecks(top);
        start += kopecks(top);
        start += Math.round((start * r) / 1200);
        if (i % 3 === 0 || i === m) {
          const previous = i % 3 || 3;
          const before = quarters.at(-1)?.[3] || 0;
          const interest = end - kopecks(s) - i * kopecks(top);
          quarters.push([
            Math.ceil(i / 3),
            previous * top,
            (interest - before) / 100,
            interest,
          ]);
        }
      }
      return [
        centsRow("С капитализацией · конец месяца", end),
        centsRow("С капитализацией · начало месяца", start),
        centsRow(
          "Без капитализации · конец месяца, включая выплаты",
          kopecks(s) + m * kopecks(top) + paid,
        ),
        ...quarters.flatMap(([i, deposits, interest]) => [
          bar("Квартал " + i + " · взносы", deposits),
          bar("Проценты", interest),
        ]),
      ];
    },
  );
  add(
    "minimum",
    "Неснижаемый остаток",
    "При нарушении минимума для остатка применяется сниженная ставка. Снятие предполагается до расчётного периода.",
    [
      ...loanInputs,
      amount("Минимум", 100000),
      amount("Снятие", 60000),
      rate("Сниженная ставка", 1),
    ],
    (s, r, m, min, out, low) => {
      guard(
        out <= s && low <= r,
        "Снятие не может превышать вклад, а сниженная ставка — обычную",
      );
      const left = s - out,
        current = left < min ? low : r;
      return [
        rubRow("Остаток", left),
        row("Ставка", current + "%"),
        rubRow("Потеря на снижении ставки", (left * (r - current) * m) / 1200),
      ];
    },
  );
  add(
    "real",
    "Покупательная способность",
    "Сумма в будущем делится на накопленный коэффициент роста цен.",
    [principal, rate("Инфляция в год", 7), count("Лет до цели", 4, 40)],
    (s, r, k) => [rubRow("В сегодняшних рублях", s / (1 + r / 100) ** k)],
  );
  add(
    "tiered",
    "Ставки по диапазонам",
    "За год до порога действует первая ставка, на превышение — вторая.",
    [
      principal,
      amount("Порог", 100000),
      yearly,
      rate("Годовая ставка сверх порога", 8),
    ],
    (s, cap, r, r2) => {
      const a = Math.round((Math.min(kopecks(s), kopecks(cap)) * r) / 100),
        b = Math.round((Math.max(0, kopecks(s) - kopecks(cap)) * r2) / 100);
      return [
        centsRow("До порога", a),
        centsRow("Сверх порога", b),
        centsRow("Всего", a + b),
      ];
    },
  );
  add(
    "welcome",
    "Приветственная ставка",
    "Без пополнений и капитализации. Длина месяца условно равна 1/12 года.",
    [
      principal,
      term,
      yearly,
      count("Льготных месяцев", 3, 120),
      rate("Обычная ставка", 7),
    ],
    (s, m, r, k, b) => {
      guard(k < m, "Покажите хотя бы один месяц после льготного периода");
      return Array.from({ length: m }, (_, i) =>
        bar(
          "Месяц " + (i + 1) + (i < k ? " · льготный" : " · обычный"),
          (s * (i < k ? r : b)) / 1200,
        ),
      );
    },
  );
  add(
    "horizon",
    "Разные сроки вклада",
    "Здесь используется простой процент без реинвестирования.",
    [
      principal,
      yearly,
      term,
      rate("Вторая ставка", 10),
      count("Второй срок, месяцев", 24, 120),
    ],
    (s, r, m, t, u) => [
      row(
        "Сопоставимость",
        m === u
          ? "Сроки одинаковы"
          : "Сроки разные. Сравнивайте и годовую ставку.",
      ),
      rubRow("За " + m + " мес. при " + r + "%", (s * r * m) / 1200),
      rubRow("За " + u + " мес. при " + t + "%", (s * t * u) / 1200),
    ],
  );

  category = "Покупки";
  add(
    "sale",
    "Разовая оплата или рассрочка",
    "Предполагаются одинаковые взносы без дополнительной комиссии.",
    [price, rate("Скидка сразу", 8), amount("Взнос", 3400), term],
    (s, r, part, m) => {
      const discounted = Math.round((kopecks(s) * (100 - r)) / 100),
        total = kopecks(part) * m;
      return [
        centsRow("Сразу", discounted),
        centsRow("В рассрочку", total),
        centsRow(
          "Разница в пользу " +
            (discounted <= total ? "разовой оплаты" : "рассрочки"),
          Math.abs(total - discounted),
        ),
      ];
    },
  );
  add(
    "hours",
    "Цена в часах труда",
    "Используйте ставку после налогов.",
    [price, amount("За час", 850)],
    (p, h) => [
      row("Понадобится часов", units(p / h)),
      row("Полных оплачиваемых часов", Math.ceil(kopecks(p) / kopecks(h))),
    ],
  );
  add(
    "repair",
    "Ремонт или замена",
    "На весь срок используются заданные ежемесячные расходы.",
    [
      price,
      amount("Ремонт", 13000),
      term,
      amount("Старая техника в месяц", 1400, 0),
      amount("Новая техника в месяц", 450, 0),
    ],
    (p, f, m, a, b) => [
      bar("Оставить и починить", f + a * m),
      bar("Заменить", p + b * m),
      rubRow("Разница", Math.abs(p + b * m - f - a * m)),
    ],
  );
  add(
    "rent",
    "Покупка или аренда",
    "Без технического обслуживания, доставки и залога.",
    [
      price,
      amount("Аренда за раз", 1450),
      count("Число использований", 28, 10000),
    ],
    (p, r, k) => [
      row(
        "Покупка окупится от",
        Math.ceil(kopecks(p) / kopecks(r)) + " использований",
      ),
      rubRow("За раз при покупке", p / k),
      rubRow("Сумма аренды", r * k),
    ],
  );
  add(
    "bundle",
    "Скидка за подписку",
    "Сравните скидку на одну покупку с полной платой за обязательный срок.",
    [price, rate("Скидка", 8), amount("Подписка в месяц", 300), term],
    (p, r, fee, m) => [
      rubRow("Без подписки", p),
      rubRow("С подпиской", p * (1 - r / 100) + fee * m),
      rubRow("Экономия с подпиской", (p * r) / 100 - fee * m),
    ],
  );
  add(
    "trade",
    "Обмен техники или продажа",
    "Считаем доплату за новую технику.",
    [
      price,
      amount("Скидка за обмен", 6500),
      amount("Самостоятельная продажа", 7800),
      amount("Доставка", 900, 0),
    ],
    (p, a, b, d) => {
      guard(a <= p, "Скидка не может превышать цену");
      return [
        rubRow("Обмен", p - a),
        rubRow("Самостоятельная продажа", p - b + d),
      ];
    },
  );

  category = "Бонусы";
  const sales = [
    amount("Продукты", 11000, 0),
    amount("Транспорт", 4200, 0),
    amount("Подписки", 790, 0),
  ];
  add(
    "bonus",
    "Выбор бонусной категории",
    "За месяц. Повышенная ставка действует на одну категорию, за остальные начисляется 1%. Никаких зачислений на счёт.",
    [
      ...sales,
      rate("Повышенная ставка", 5),
      count("Лимит баллов", 500, 100000),
    ],
    (a, b, c, r, cap) =>
      [a, b, c].map((v, i) => {
        const total = Math.floor(
          (kopecks(v) * Math.round(100 * r) + 100 * kopecks(a + b + c - v)) /
            1000000,
        );
        return row(
          sales[i].label.split(",")[0],
          Math.min(total, cap) +
            " баллов · сверх лимита " +
            Math.max(0, total - cap),
        );
      }),
  );
  add(
    "points",
    "Баллы после возврата",
    "Прямое округление вниз до целого балла. Подарочные сертификаты по правилам примера исключены.",
    [
      price,
      amount("Подарочные сертификаты", 1500, 0),
      amount("Возвращённые обычные товары", 4700, 0),
      rate("Начисление", 3),
    ],
    (p, g, r, rate) => {
      guard(g + r <= p + 1e-7, "Сумма сертификатов и возврата превышает чек");
      return [
        row("Баллы до возврата", awards(p - g, rate)),
        row("Учебный остаток баллов после возврата", awards(p - g - r, rate)),
        row("Исключение", cash(g) + " за сертификаты без начислений"),
      ];
    },
  );
  add(
    "rounding",
    "Округление баллов",
    "Три покупки в рублях. Сравните два способа округления вниз.",
    [
      amount("Первая", 199),
      amount("Вторая", 99),
      amount("Третья", 259),
      rate("Начисление", 2),
    ],
    (a, b, c, r) => {
      const points = (x) => awards(x, r);
      return [
        row(
          "По каждой покупке",
          [a, b, c].map(points).join(" + ") +
            " = " +
            (points(a) + points(b) + points(c)),
        ),
        row("По обороту", points(a + b + c)),
      ];
    },
  );
  add(
    "cashback",
    "Две программы вознаграждения",
    "Одинаковая корзина, ставки и плата за обслуживание указаны за период.",
    [
      ...sales,
      rate("Карта А", 4),
      amount("Плата А", 350, 0),
      rate("Карта Б", 2),
      amount("Плата Б", 50, 0),
    ],
    (a, b, c, r, p, t, f) => [
      rubRow("Выгода А", ((a + b + c) * r) / 100 - p),
      rubRow("Выгода Б", ((a + b + c) * t) / 100 - f),
    ],
  );
  add(
    "gifts",
    "Обмен баллов на подарки",
    "Сравнение по рыночной цене каждого приза.",
    [
      amount("Первый подарок", 650),
      count("Баллов за него", 1200, 100000),
      amount("Второй подарок", 950),
      count("Баллов за второй", 1750, 100000),
    ],
    (a, p, b, q) => [
      row("Первый подарок", units((a * 100) / p) + " коп. за балл"),
      row("Второй подарок", units((b * 100) / q) + " коп. за балл"),
    ],
  );

  add(
    "bonusLedger",
    "Учебный бонусный счёт",
    "Три вымышленные покупки. Правило 1 даёт 3% за обычный товар. По правилу 2 за сертификат баллов нет. По правилу 3 начисляется 1% после возврата. Баллы нельзя переводить.",
    [
      count("Баллы до покупок", 250, 100000, 0),
      amount("Товар", 2000),
      amount("Сертификат", 1000),
      amount("Билет", 5000),
      amount("Возврат по билету", 1000, 0),
      count("Общий лимит начислений", 90, 100000, 0),
    ],
    (start, goods, cert, trip, refund, cap) => {
      guard(refund <= trip, "Возврат превышает стоимость билета");
      let used = 0;
      const rows = [
        [goods, awards(goods, 3), "Товар · правило 1"],
        [cert, 0, "Сертификат · правило 2 исключает покупку"],
        [
          trip - refund,
          awards(trip - refund, 1),
          "Билет после возврата · правило 3",
        ],
      ].map(([sum, points, label]) => {
        const add = Math.min(cap - used, points);
        used += add;
        const reason =
          points === 0 && sum > 0 && label.indexOf("правило 2") === -1
            ? " · меньше балла после округления"
            : "";
        return row(
          label + " · " + cash(sum),
          add + " баллов · сверх лимита " + (points - add) + reason,
        );
      });
      return [
        ...rows,
        row("Бонусный баланс", start + used + " баллов"),
        row("Доступно для перевода из бонусов", "0 ₽"),
      ];
    },
  );
  category = "Валюта";
  const foreign = n("Сумма, EUR", 400, 0.01, 1e6);
  const fx = (label, start) => n(label + ", ₽ за EUR", start, 0.001, 10000, 4);
  const buy = fx("Покупка валюты", 100);
  const sell = fx("Обратный обмен", 97);
  add(
    "fx",
    "Обмен в обе стороны",
    "Вымышленные курсы. Сначала рубли меняются на евро, затем евро обратно на рубли.",
    [foreign, buy, sell],
    (a, b, c) => [
      rubRow("Списать за " + units(a) + " EUR", a * b),
      rubRow("Получить за " + units(a) + " EUR", a * c),
      rubRow("Потеря на разнице курсов", a * (b - c)),
    ],
  );
  add(
    "fxmin",
    "Минимальная комиссия",
    "Комиссия начисляется от суммы покупки в рублях.",
    [foreign, buy, rate("Комиссия", 1), amount("Минимум", 500, 0)],
    (a, b, r, min) => {
      const fee = (a * b * r) / 100;
      return [
        rubRow(fee < min ? "Минимум" : "По проценту", Math.max(min, fee)),
        rubRow("Списать всего", a * b + Math.max(min, fee)),
        row("Получить", units(a) + " EUR"),
      ];
    },
  );
  add(
    "nominal",
    "Курс с номиналом",
    "Цена котировки задаётся за указанное количество единиц валюты.",
    [n("Цена котировки, ₽", 65, 0.0001, 1e6, 4), count("Номинал", 100, 10000)],
    (v, k) => [
      row(
        "За единицу",
        (v / k).toLocaleString("ru-RU", { maximumFractionDigits: 8 }) + " ₽",
      ),
    ],
  );
  add(
    "atm",
    "Банкомат за рубежом",
    "Процент банка применяется к выданным наличным. Сбор банкомата фиксирован в евро.",
    [foreign, buy, n("Сбор банкомата, EUR", 5), rate("Комиссия банка", 2)],
    (a, b, f, r) => [
      rubRow("Банкомат", b * f),
      rubRow("Банк", (a * b * r) / 100),
      rubRow("Списать всего", b * (a + f + (a * r) / 100)),
    ],
  );
  add(
    "dcc",
    "Конвертация у продавца",
    "Сравниваются предложенная рублёвая сумма и пересчёт по курсу карты.",
    [foreign, buy, amount("Предложение продавца", 42000)],
    (a, b, p) => [
      rubRow("Конвертация банком", a * b),
      rubRow("Цена продавца", p),
      rubRow("Разница", Math.abs(a * b - p)),
    ],
  );
  add(
    "timeline",
    "Блокировка, списание и возврат",
    "Одна покупка по трём курсам. Блокировка снимается в момент расчёта, возврат полный.",
    [foreign, fx("Блокировка", 97), fx("Списание", 101), fx("Возврат", 98)],
    (a, b, c, d) => [
      rubRow("День 1 · заблокировано", a * b),
      rubRow("День 3 · списано", a * c),
      rubRow("Доплата к блокировке", a * (c - b)),
      rubRow("День 7 · возвращено", a * d),
      rubRow("Курсовая разница при возврате", a * (d - c)),
    ],
  );
  add(
    "route",
    "Две страны в поездке",
    "План по двум странам на примере Франции и США. Введите отдельные лимиты в евро и долларах и сценарий роста курсов.",
    [
      foreign,
      buy,
      n("Сумма, USD", 300),
      n("Курс, ₽ за USD", 90, 0.001, 1e4, 4),
      rate("Рост курсов", 10),
    ],
    (a, b, c, d, r) => {
      const sum = a * b + c * d;
      return [
        rubRow("Франция · лимит в евро, пересчёт", a * b),
        rubRow("США · лимит в долларах, пересчёт", c * d),
        rubRow("Итого", sum),
        rubRow("Запас на рост", (sum * r) / 100),
      ];
    },
  );

  category = "Фриланс";
  const project = amount("Сумма заказа", 45000);
  const hours = n("Рабочие часы", 40, 0.25, 10000);
  add(
    "hourly",
    "Ставка с запасом на отдых",
    "Месячный доход после расходов делится на доступное оплачиваемое время.",
    [
      amount("Цель за месяц", 110000),
      amount("Рабочие расходы", 12000, 0),
      count("Будни в месяце", 22, 31),
      count("Дни отдыха из будней", 3, 31, 0),
      n("Часов в день", 8, 1, 24),
      n("Неоплачиваемые часы в месяц", 24),
    ],
    (m, c, d, o, h, u) => {
      const paid = (d - o) * h - u;
      guard(paid > 0, "Оплачиваемого времени не осталось");
      return [
        row("Оплачиваемые часы", units(paid)),
        rubRow("Минимум за час", Math.ceil(((m + c) * 100) / paid) / 100),
      ];
    },
  );
  add(
    "rounds",
    "Доработки и ставка",
    "Ставка при фиксированной оплате. Каждый раунд занимает одинаковое число часов.",
    [
      project,
      hours,
      n("Часов на раунд", 5, 0.25, 200),
      count("Раундов", 4, 20),
    ],
    (p, h, add, k) =>
      Array.from({ length: k + 1 }, (_, i) =>
        bar(i ? i + " раундов" : "Сразу", p / (h + add * i)),
      ),
  );
  add(
    "holiday",
    "Резерв на отпуск",
    "Сколько откладывать каждую неделю до отпуска.",
    [
      count("Дней отдыха", 14, 365),
      amount("Расходы на день", 2400),
      amount("Билеты и проживание", 85000, 0),
      count("Недель до отпуска", 15, 150),
    ],
    (d, p, t, w) => {
      const sum = d * kopecks(p) + kopecks(t);
      return [
        centsRow("Всего", sum),
        centsRow("Минимум за неделю", Math.ceil(sum / w)),
      ];
    },
  );
  add(
    "risk",
    "Потеря клиента",
    "Оцените устойчивость месячного бюджета при потере крупнейшего из трёх заказчиков.",
    [
      amount("Заказчик А", 50000),
      amount("Заказчик Б", 25000, 0),
      amount("Заказчик В", 10000, 0),
      amount("Постоянные расходы", 33000, 0),
    ],
    (a, b, c, f) => {
      const lost = Math.max(a, b, c);
      return [
        row("Доля крупнейшего", units((lost * 100) / (a + b + c)) + "%"),
        rubRow("Свободно с ним", a + b + c - f),
        rubRow("Без него", a + b + c - lost - f),
      ];
    },
  );
  add(
    "idle",
    "Между проектами",
    "Год из 52 недель, постоянные расходы продолжаются в период простоя.",
    [
      amount("Выручка за неделю", 29000),
      amount("Годовые расходы", 250000, 0),
      count("Недель без заказов", 5, 52, 0),
    ],
    (p, c, n) => [
      rubRow("Без простоя", p * 52 - c),
      rubRow("С простоем", p * (52 - n) - c),
      rubRow("Потеря", n * p),
    ],
  );
  add(
    "fixed",
    "Фиксированная или почасовая оплата",
    "Сравнение при одинаковом числе отработанных часов.",
    [project, amount("За час", 850), count("Верхняя граница часов", 80, 1000)],
    (p, r, max) => [
      row(
        "Фиксированная цена менее выгодна с",
        Math.floor(kopecks(p) / kopecks(r)) + 1 + " ч",
      ),
      ...Array.from({ length: 5 }, (_, i) => {
        const h = Math.ceil((max * (i + 1)) / 5);
        return bar(
          h + " ч · разница в пользу почасовой оплаты",
          Math.max(0, h * r - p),
        );
      }),
    ],
  );
  add(
    "equipment",
    "Замена рабочей техники",
    "Учебная стоимость к концу каждого года с учётом изменения цен.",
    [price, count("Срок службы, лет", 4, 15), rate("Годовой рост цены", 7)],
    (p, m, r) => [
      ...Array.from({ length: m }, (_, i) =>
        bar("Год " + (i + 1), p * (1 + r / 100) ** (i + 1)),
      ),
      rubRow(
        "Резерв за месяц",
        Math.ceil((p * (1 + r / 100) ** m * 100) / (m * 12)) / 100,
      ),
    ],
  );

  category = "Расходы на жильё";
  const tariff = (name, value) => n(name + ", ₽/кВт·ч", value, 0, 500, 4);
  const power = (label, v) => n(label + ", кВт·ч", v, 0, 1e6);
  add(
    "energy",
    "День и ночь",
    "Раздельно по двум зонам без постоянной платы.",
    [
      power("День", 130),
      tariff("Дневной тариф", 6.5),
      power("Ночь", 55),
      tariff("Ночной тариф", 2.5),
    ],
    (a, b, c, d) => [
      rubRow("День", a * b),
      rubRow("Ночь", c * d),
      rubRow("Всего", a * b + c * d),
    ],
  );
  add(
    "meter",
    "Замена счётчика",
    "Если прибор не менялся, оставьте оба промежуточных показания нулевыми.",
    [
      power("Начало", 1500),
      power("Конец", 75),
      power("Старый при снятии", 1570),
      power("Новый при установке", 0),
      tariff("Тариф", 6),
    ],
    (a, b, c, d, r) => {
      guard(
        c || d ? c >= a && b >= d : b >= a,
        "Показания уменьшились. Исправьте их или укажите данные при замене.",
      );
      const used = c || d ? c - a + b - d : b - a;
      return [
        row("Потребление", units(used) + " кВт·ч"),
        rubRow("Начислено", used * r),
      ];
    },
  );
  add(
    "router",
    "Аренда роутера",
    "Первая полная аренда, превысившая покупную цену оборудования.",
    [amount("Покупка", 5400), amount("Аренда в месяц", 300)],
    (p, r) => [
      row("Месяц превышения", Math.floor(kopecks(p) / kopecks(r)) + 1),
    ],
  );
  add(
    "bill",
    "Причина изменения счета",
    "Сначала меняем объём по старому тарифу, потом применяем новую цену.",
    [
      power("Прошлый месяц", 125),
      power("Текущий месяц", 145),
      tariff("Прежняя цена", 5.5),
      tariff("Новая цена", 6),
    ],
    (a, b, c, d) => [
      rubRow("За счёт потребления", (b - a) * c),
      rubRow("За счёт тарифа", b * (d - c)),
      rubRow("Изменение", b * d - a * c),
    ],
  );
  add(
    "insulation",
    "Окупаемость утепления",
    "Одинаковая годовая экономия, без инфляции.",
    [
      amount("Материалы", 42000),
      amount("Монтаж", 26000, 0),
      power("Экономия за год", 2400),
      tariff("Цена электроэнергии", 6),
    ],
    (a, b, k, r) => [
      rubRow("Смета", a + b),
      rubRow("Экономия за год", k * r),
      row(
        "Окупаемость",
        k * r ? units((a + b) / (k * r)) + " лет" : "Не окупится",
      ),
    ],
  );
  add(
    "shared",
    "Расходы соседей",
    "Сумма делится по дням проживания, остаток от округления относится ко второй доле.",
    [
      amount("Общие расходы", 3500),
      count("Дней у первого", 22, 31, 0),
      count("Дней у второго", 30, 31, 0),
    ],
    (p, a, b) => {
      guard(a + b > 0, "Укажите хотя бы один день проживания");
      const first = Math.round((kopecks(p) * a) / (a + b));
      return [
        centsRow("Первый жилец", first),
        centsRow("Второй жилец", kopecks(p) - first),
      ];
    },
  );
  add(
    "keys",
    "Смена жильцов",
    "Переменная часть платы разделена по счётчику в момент передачи ключей.",
    [
      power("Начало", 1500),
      power("При передаче ключей", 1575),
      power("Конец", 1610),
      tariff("Тариф", 6),
    ],
    (a, b, c, r) => {
      guard(a <= b && b <= c, "Показания должны идти по возрастанию");
      return [
        rubRow("До передачи", (b - a) * r),
        rubRow("После передачи", (c - b) * r),
      ];
    },
  );
  add(
    "standard",
    "Норматив и счётчик",
    "Для одного месяца и общего тарифа на электроэнергию.",
    [
      power("Норматив на человека", 105),
      count("Жильцов", 3, 30),
      power("По счётчику", 240),
      tariff("Тариф", 6),
    ],
    (a, k, b, r) => [
      rubRow("По нормативу", a * k * r),
      rubRow("По счётчику", b * r),
      rubRow("Разница", (a * k - b) * r),
    ],
  );
  const months = [
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
  ];
  add(
    "season",
    "Отопительный сезон",
    "Начало и конец входят в сезон, можно указать переход через Новый год.",
    [
      count("Первый месяц сезона", 10, 12),
      count("Последний месяц", 4, 12),
      ...months.map((name, i) =>
        amount(name, i >= 4 && i < 9 ? 3500 : 6400, 0),
      ),
    ],
    (a, b, ...values) => {
      const heating = (i) =>
        a <= b ? a <= i + 1 && i + 1 <= b : a <= i + 1 || i + 1 <= b;
      const avg = (items) =>
        items.length
          ? cash(items.reduce((sum, v) => sum + v, 0) / items.length)
          : "Нет месяцев";
      return [
        row("Среднее с отоплением", avg(values.filter((_, i) => heating(i)))),
        row("Среднее без отопления", avg(values.filter((_, i) => !heating(i)))),
        ...values.map((v, i) =>
          bar(months[i] + (heating(i) ? " · отопление" : ""), v),
        ),
      ];
    },
  );

  category = "Финансовая грамотность";
  add(
    "rates",
    "Проценты и процентные пункты",
    "Относительный рост зависит от начальной величины ставки.",
    [rate("Было", 10), rate("Стало", 15)],
    (a, b) => [
      row("Процентные пункты", units(b - a)),
      row(
        "Относительный рост",
        a ? units(((b - a) * 100) / a) + "%" : "При нулевой базе не определён",
      ),
    ],
  );
  add(
    "advert",
    "Проверка рекламной ставки",
    "Ставка на баннере действует только на сумму до лимита в первые месяцы. На всё остальное начисляется обычная ставка.",
    [
      principal,
      rate("На баннере", 20),
      amount("Лимит", 50000),
      count("Льготных месяцев", 3, 12),
      rate("Обычно", 6),
    ],
    (s, r, cap, m, b) => {
      const actual = (s * b) / 100 + (Math.min(s, cap) * (r - b) * m) / 1200;
      return [
        rubRow("По ставке баннера за год", (s * r) / 100),
        rubRow("С учётом ограничений", actual),
        row("Годовой доход к сумме", units((actual * 100) / s) + "%"),
      ];
    },
  );
  add(
    "compound",
    "Проценты на проценты",
    "Начисление раз в год с ежегодной капитализацией.",
    [principal, yearly, count("Годы", 5, 15)],
    (s, r, y) => {
      let balance = s;
      return Array.from({ length: y }, (_, i) => {
        const gain = (balance * r) / 100,
          base = (s * r) / 100;
        balance += gain;
        return row(
          "Год " + (i + 1),
          cash(base) +
            " на капитал и " +
            cash(gain - base) +
            " на прошлый доход",
        );
      });
    },
  );
  add(
    "insurance",
    "Выплата и франшиза",
    "В этом примере безусловная франшиза вычитается до применения лимита.",
    [
      amount("Ущерб", 55000),
      amount("Франшиза", 15000, 0),
      amount("Лимит выплаты", 35000),
    ],
    (a, b, c) => [
      rubRow("После вычета франшизы", Math.max(a - b, 0)),
      rubRow("После применения лимита", Math.min(c, Math.max(a - b, 0))),
    ],
  );
  add(
    "minimumPay",
    "Минимальный платёж",
    "Фиксированный минимум. Без новых покупок. Если платёж не покрывает проценты, погашение невозможно.",
    [principal, yearly, amount("Платёж", 9000)],
    (s, r, p) => {
      let left = kopecks(s);
      const out = [];
      for (let i = 1; i <= 360 && left > 0; i++) {
        const fee = Math.round((left * r) / 1200),
          principal = Math.min(left, kopecks(p) - fee);
        guard(
          principal > 0,
          "Взнос не покрывает проценты. Погашение невозможно.",
        );
        left -= principal;
        out.push([i, principal, fee]);
      }
      return [
        row("Срок", left ? "Свыше 360 месяцев" : out.length + " мес."),
        ...out.map(([i, a, b]) => [
          "Месяц " + i,
          moneyText(a) + " в долг · " + moneyText(b) + " проценты",
          a / 100,
        ]),
      ];
    },
  );
  add(
    "pyramid",
    "Проверка источника выплат",
    "Сценарий без собственной выручки. Все выплаты финансируются взносами следующей группы участников.",
    [
      count("Первая группа", 10, 100000),
      amount("Взнос", 2500),
      rate("Обещанная прибыль", 50),
      count("Раундов", 6, 12),
    ],
    (k, p, r, n) => {
      let current = k;
      return Array.from({ length: n }, (_, i) => {
        current = Math.ceil((current * (10000 + Math.round(r * 100))) / 10000);
        return row(
          "Раунд " + (i + 1),
          current + " новых участников · " + cash(current * p),
        );
      });
    },
  );
  add(
    "unit",
    "Сравнение упаковок",
    "Расходы делятся только на полезный объём продукта.",
    [
      amount("Упаковка А", 120),
      n("Использовано из А, г", 450, 1),
      amount("Упаковка Б", 150),
      n("Использовано из Б, г", 550, 1),
    ],
    (a, b, c, d) => [
      rubRow("А за 100 г", (a * 100) / b),
      rubRow("Б за 100 г", (c * 100) / d),
    ],
  );
  add(
    "median",
    "Медиана и среднее",
    "Сравните ряд до и после необычной выплаты.",
    [
      ...Array.from({ length: 5 }, (_, i) =>
        amount("Выплата " + (i + 1), (i + 1) * 10000, 0),
      ),
      amount("Шестая выплата", 500000, 0),
    ],
    (...v) => {
      const sorted = (n) => v.slice(0, n).sort((a, b) => a - b);
      return [5, 6].flatMap((n) => {
        const list = sorted(n);
        return [
          bar("Среднее из " + n, list.reduce((s, x) => s + x, 0) / n),
          bar(
            "Медиана из " + n,
            (list[Math.floor((n - 1) / 2)] + list[Math.floor(n / 2)]) / 2,
          ),
        ];
      });
    },
  );
  add(
    "axis",
    "Цена обрезанной оси",
    "Две пары полос показывают исходные суммы при разных началах отсчёта. Данные не меняются.",
    [
      amount("Первый месяц", 10200),
      amount("Второй месяц", 10500),
      amount("Начало второй оси", 10000, 0),
    ],
    (a, b, min) => {
      guard(
        min < Math.min(a, b),
        "Начало второй оси должно быть ниже обеих сумм",
      );
      return [0, min].flatMap((x) =>
        [a, b].map((v, i) => [
          "От " + cash(x) + " · месяц " + (i + 1),
          cash(v),
          v - x,
          Math.max(a, b) - x,
        ]),
      );
    },
  );

  category = "Календарь";
  add(
    "daily",
    "Минимальный остаток",
    "Месяц из 30 дней. В дни двух изменений остаток действует уже с начала суток. Знаменатель года 365.",
    [
      principal,
      count("День первого изменения", 7, 30, 2),
      amount("Остаток после него", 130000, 0),
      count("День второго изменения", 23, 30, 3),
      amount("Остаток к концу", 180000, 0),
      yearly,
    ],
    (s, a, x, b, y, r) => {
      guard(a < b, "Второе изменение должно быть позже первого");
      const daily = Array.from({ length: 30 }, (_, i) =>
        i + 1 < a ? s : i + 1 < b ? x : y,
      );
      const low = Math.min(...daily);
      return [
        rubRow("Минимум", low),
        rubRow("Начисление за месяц", (low * r * 30) / 36500),
        ...daily.map((v, i) => bar("День " + (i + 1), v)),
      ];
    },
  );
  add(
    "weeks",
    "Совпадение рассрочек",
    "Выберите дни трёх взносов в одном условном месяце и день недели первого числа. Понедельник равен 1.",
    [
      count("День недели первого числа", 1, 7),
      count("Покупка А, день", 3, 31),
      count("Покупка Б, день", 6, 31),
      count("Покупка В, день", 28, 31),
    ],
    (first, ...dates) => {
      const weeks = dates.map((v) => Math.floor((v + first - 2) / 7));
      return [...new Set(weeks)]
        .sort((a, b) => a - b)
        .map((i) => {
          const names = dates.flatMap((day, j) =>
            weeks[j] === i ? ["АБВ"[j] + " · " + day + "-е"] : [],
          );
          return row(
            "Неделя " + (i + 1) + (names.length > 1 ? " · совпадение" : ""),
            names.join(", "),
          );
        });
    },
  );
  add(
    "expiry",
    "Календарь баллов",
    "Сведите три начисления по датам сгорания в пределах текущего месяца.",
    [
      count("Баллы А", 130, 1e6),
      count("День А", 12, 31),
      count("Баллы Б", 150, 1e6),
      count("День Б", 12, 31),
      count("Баллы В", 85, 1e6),
      count("День В", 24, 31),
    ],
    (...values) => {
      const out = new Map();
      for (let i = 0; i < 6; i += 2)
        out.set(values[i + 1], (out.get(values[i + 1]) || 0) + values[i]);
      return [...out.entries()]
        .sort(([a], [b]) => a - b)
        .map(([day, v]) => row(day + "-е число", v + " баллов"));
    },
  );
  add(
    "seasonPoints",
    "Сезонная бонусная категория",
    "Покупка билетов летом даёт повышенный процент. С июня по август включительно.",
    [
      price,
      count("Месяц покупки", 6, 12),
      rate("Летняя ставка", 5),
      rate("Обычная ставка", 1),
    ],
    (p, m, r, t) => {
      const hot = m >= 6 && m <= 8,
        rate = hot ? r : t;
      return [
        row(
          months[m - 1],
          (hot ? "Летние" : "Обычные") + " условия · " + rate + "%",
        ),
        row("Баллы", awards(p, rate)),
      ];
    },
  );
  add(
    "stages",
    "Календарь оплаты заказа",
    "Дни считаются от старта проекта. Фактический день 0 означает отсутствие оплаты.",
    [
      count("Сколько дней прошло", 20, 3650),
      ...["Аванс", "Промежуточная оплата", "Расчёт"].flatMap((name, i) => [
        count(name + " · срок", i * 10 + 5, 3650),
        count(name + " · день оплаты", i === 0 ? 4 : 0, 3650, 0),
      ]),
    ],
    (day, ...v) => {
      guard(
        v[0] < v[2] && v[2] < v[4],
        "Срок каждого этапа должен быть позже предыдущего",
      );
      return ["Аванс", "Второй этап", "Расчёт"].map((label, i) => {
        const due = v[i * 2],
          paid = v[i * 2 + 1];
        guard(paid <= day, "Дата оплаты не может быть в будущем");
        const late = Math.max(0, (paid || day) - due);
        return row(
          label + " · день " + due,
          (paid ? "Оплачено в день " + paid : "Ожидается") +
            (late ? " · просрочено " + late + " дн." : ""),
        );
      });
    },
  );
  add(
    "seasonal",
    "Сезонность поступлений",
    "Сравните каждый месяц со среднемесячным доходом соответствующего года. Повторяющийся спад отмечается, если оба индекса ниже 100%.",
    [0, 1].flatMap((i) =>
      months.map((name, j) =>
        amount(
          "Год " + (i + 1) + " · " + name,
          (j === 0 || j === 5 ? 80000 : 115000) + i * 5000,
          0,
        ),
      ),
    ),
    (...v) => {
      const av = [0, 12].map(
        (i) => v.slice(i, i + 12).reduce((s, x) => s + x, 0) / 12,
      );
      guard(av.every(Boolean), "В каждом году нужны поступления");
      return months.map((name, i) => {
        const a = (v[i] * 100) / av[0],
          b = (v[i + 12] * 100) / av[1];
        return row(
          name + (a < 100 && b < 100 ? " · спад" : ""),
          units(a) + "% / " + units(b) + "%",
        );
      });
    },
  );
  add(
    "grace",
    "Льготный период карты",
    "Условный календарь. В льготный период входят только покупки до дня выписки включительно, погашенные к сроку. Снятие наличных исключено.",
    [
      count("День покупки", 7, 30),
      count("День выписки", 20, 30),
      count("Оплатить до дня", 40, 60),
      count("День полного погашения", 35, 90),
    ],
    (date, statement, due, paid) => {
      guard(due > statement && paid >= date, "Проверьте дату выписки и оплаты");
      return [
        row(
          "Покупка",
          date > statement
            ? "Относится к следующей выписке"
            : paid <= due
              ? "Льгота действует"
              : "Срок погашения пропущен",
        ),
        row("Наличные", "Льгота не действует"),
      ];
    },
  );

  const categories = [...new Set([...items.values()].map((v) => v.category))];
  function open(id) {
    if (!id) {
      dialog(
        "Финансовая мастерская",
        "<p>Выберите учебный расчёт. Поля заполнены примерами. Значения доступны только до закрытия окна.</p>" +
          categories.map((c, i) => choose("calcGroup", c, i)).join(""),
      );
      return;
    }
    const m = items.get(id);
    guard(m, "Выберите расчёт из списка");
    const controls = m.inputs.map((input, i) =>
      field(
        esc(input.label),
        "v" + i,
        'required maxlength="16" inputmode="' +
          (input.decimals ? "decimal" : "numeric") +
          '"',
        input.start,
      ),
    );
    dialog(
      m.title,
      `<div class="model-inputs">${choose("calcGroup", "Раздел «" + m.category + "»", categories.indexOf(m.category))}
      <small>Учебный пример. Суммы округлены при показе. Расчёт не изменяет счета.</small>
      <p>${esc(m.help)}</p>${controls.join("")}
      ${id === "pyramid" ? '<fieldset><legend>Признаки зависимости выплат</legend><label class="guard-pressure"><input type="checkbox" name="fresh">Деньги приносят новые участники</label><label class="guard-pressure"><input type="checkbox" name="sales">Есть независимая выручка</label><label class="guard-pressure"><input type="checkbox" name="growth">Нужны всё большие группы</label></fieldset>' : ""}
      ${id === "floating" || id === "ladder" ? field("Первое число месяца начала", "origin", 'type="month" required', data.today.slice(0, 7)) : ""}
      <button type="submit" class="primary">Рассчитать</button>
      <div class="model-results" tabindex="-1" aria-live="polite"></div></div>`,
      "",
      (d) => {
        const out = modal.querySelector(".model-results");
        out.replaceChildren();
        modal.querySelector("[role=alert]").textContent = "";
        const rows = evaluate(
          id,
          m.inputs.map((_, i) => d["v" + i]),
        );
        if (id === "pyramid") {
          const marked =
            Boolean(d.fresh) &&
            !d.sales &&
            Boolean(d.growth) === Number(d.v2.replace(",", ".")) > 0;
          rows.unshift(
            row(
              marked ? "Признаки отмечены верно" : "Сверьте признаки",
              "Выручки нет. Без следующих взносов выплаты невозможны. " +
                (Number(d.v2.replace(",", ".")) > 0
                  ? "При положительной прибыли группа должна расти."
                  : "Для нулевой прибыли достаточно прежнего числа участников."),
            ),
          );
        }
        if (id === "floating" || id === "ladder") {
          const [year, month] = d.origin.split("-").map(Number);
          const future = (offset) =>
            new Date(Date.UTC(year, month - 1 + offset, 1))
              .toISOString()
              .slice(0, 10);
          guard(year >= 2000 && year <= 2099, "Год начала от 2000 до 2099");
          if (id === "floating")
            rows.unshift(
              row("Первый месяц новой ставки", future(Number(d.v3) - 1)),
            );
          else
            rows.forEach((r, i) => {
              r[0] = future((i + 1) * Number(d.v2)) + " · " + r[0];
            });
        }
        const max = Math.max(1, ...rows.map((r) => r[2] || 0));
        out.innerHTML =
          "<h3>Результат</h3>" +
          rows
            .map(
              ([k, v, val, limit]) =>
                `<div class="model-row"><span>${esc(k)}</span><strong>${esc(v)}</strong>${
                  val !== undefined
                    ? `<progress aria-hidden="true" max="${limit || max}" value="${val}"></progress>`
                    : ""
                }</div>`,
            )
            .join("");
        out.focus({ preventScroll: true });
        out.scrollIntoView({ block: "start" });
      },
    );
    modal.querySelector(".model-inputs").oninput = () =>
      modal.querySelector(".model-results").replaceChildren();
  }
  function groupView(i) {
    const c = categories[i];
    guard(c, "Выберите раздел");
    dialog(
      c,
      choose("calcOpen", "Все разделы") +
        [...items.entries()]
          .filter(([, m]) => m.category === c)
          .map(([k, m]) => choose("calcOpen", m.title, k))
          .join(""),
    );
  }
  return { open, groupView, evaluate, items };
})();
if (typeof module !== "undefined") module.exports = bankWorkshop;
