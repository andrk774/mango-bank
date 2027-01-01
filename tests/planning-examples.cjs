const assert = require("node:assert/strict");
const { evaluate } = require("../public/calculators.js");
const example =
  (name) =>
  (changes = {}) =>
    Object.fromEntries(
      Object.entries(evaluate(name, changes)).map(([k, v]) => [
        k,
        String(v).replaceAll("\u00a0", " "),
      ]),
    );
const debt = example("seasonal");
assert.equal(debt()["Основной долг по месяцам"], "100 ₽ · 300 ₽");
assert.throws(() => debt({ weights: "0,0" }), /Уточните/);
assert.equal(debt({ balloon: 20 })["В том числе финальный взнос"], "80 ₽");
assert.equal(debt({ delay: 1 })["Первый непокрытый месяц"], "2028-01");
assert.equal(debt({ start: "2028-03-01" })["2028 · 2 кв."], "300 ₽");
const slow = debt({ debt: 2100, weights: "1,1,1", revenue: "0,0,0" });
assert.equal(slow["Стартовый резерв"], "2 100 ₽");
assert.match(slow["Наибольший дефицит"], /01.*02.*03/);
assert.throws(
  () => debt({ debt: 900, weights: "1,1,1", minimum: 400 }),
  /Минимумы/,
);
assert.match(
  debt({ debt: 1200, weights: "0,1", annual: 12 })["Проценты по месяцам"],
  /^12 ₽/,
);
assert.match(debt({ delay: 1 })["Зима"], /разница -300/);
const home = example("homeCover");
assert.equal(home()["Стоимость"], "10 000 ₽");
assert.equal(
  home({ inventory: "ТВ,зал,7000,2025-01-01;ТВ,кухня,7000,2025-02-01" })[
    "Стоимость"
  ],
  "7 000 ₽",
);
assert.match(home({ events: "8000" })["Выплаты"], /3 000/);
assert.equal(home({ cause: "Град" })["Случай"], "Исключение");
assert.match(
  home({ inventory: "ТВ,зал,1000,2025-01-01" })["Замена до и после износа"],
  /700 ₽/,
);
assert.equal(home({ limit: 1000 })["Остаток лимита"], "200 ₽");
assert.throws(() => home({ shares: "60,60" }), /долей/);
assert.equal(home()["Обновить"], "Телевизор");
assert.equal(home({ events: "0" })["С происшествиями"], "900 ₽");
assert.match(
  home({ threshold: 500, events: "500,501" })["Выплаты"],
  /^0 ₽.*501 ₽/,
);
const invoice = example("invoice");
assert.equal(invoice({ limit: 900 })["Доступно по лимиту"], "250 ₽");
assert.match(invoice({ accept: true })["А · 1 · 17"], /01-15/);
assert.equal(invoice({ paid: 0 })["Бесспорно"], "800 ₽");
assert.equal(invoice()["Получить сразу"], "880 ₽");
assert.match(invoice()["Обещано и оплачено"], /12.*17.*20/);
assert.match(invoice({ paid: 1000, dispute: 0 })["Б · 2 · 17"], /долг 500/);
assert.equal(invoice({ stop: true })["А · 1 · 17"], invoice()["А · 1 · 17"]);
assert.equal(invoice({ fee: 100 })["Скидка минус комиссия"], "50 ₽");
assert.match(invoice({ paid: 1050, dispute: 0 })["А · 1 · 17"], /аванс 50/);
assert.equal(invoice({ when: "2028-02-01" })["Бесспорно"], "800 ₽");
const shop = example("liquidity");
assert.equal(shop()["Уточнено · А"], "2028-01-29");
assert.equal(shop()["Уточнено · Б"], "2028-02-01");
assert.equal(shop({ closed: "2028-01-29" })["Обещано"], "2028-01-28");
assert.match(shop()["Ускорение"], /2 дн.*40 ₽/);
assert.equal(shop({ part: 500, held: 500 })["Получено на дату"], "500 ₽");
assert.equal(
  shop({ part: 500, held: 500, asOf: "2028-02-06" })["Получено на дату"],
  "1 000 ₽",
);
assert.equal(shop()["Остаток на следующий день"], "300 ₽");
assert.equal(shop({ work: "—", closed: "—" })["Опоздание"], "1 раб. дн.");
assert.equal(shop()["Минимум недели"], "300 ₽");
assert.equal(shop()["Без крупнейшей выплаты"], "-500 ₽");
assert.equal(shop({ until: "2028-01-28" })["Уточнено · А"], "Срок неизвестен");
assert.equal(shop()["До полудня"], "50 ₽");
const edu = example("tuition"),
  terms = { living: 0, intern: 0 };
assert.equal(edu()["Год"], "30 000 ₽");
assert.equal(edu()["Неиспользованный грант"], "300 ₽");
assert.equal(edu({ ...terms, year: 3 })["Год"], "5 500 ₽");
assert.equal(edu({ extra: 1 })["Перенос окончания"], "12 000 ₽");
assert.equal(edu(terms)["За признанную единицу"], "500 ₽");
assert.equal(edu({ retakes: 200 })["Зачтено"], "10");
assert.equal(edu({ ...terms, fees: "0,0", license: 500 })["Год"], "500 ₽");
assert.equal(edu()["До стипендии с оплатой первого семестра"], "49 500 ₽");
assert.equal(edu()["Общие покупки"], "30 000 ₽");
assert.equal(edu()["Упущенный доход"], "600 ₽");
const repair = example("renovate");
assert.match(repair({ lots: "Краска,30,5" })["Материал · Краска"], /^25/);
assert.match(repair()["Материал · Краска"], /упаковок 1/);
assert.equal(repair()["Цена за 1 м²"], "150 ₽");
assert.equal(repair()["Запас"], "600 ₽");
assert.throws(() => repair({ included: "Краска" }), /договор/);
assert.equal(repair()["Переезд"], "10 000 ₽");
assert.equal(repair({ next: 999 })["Принято по прежней цене"], "1 200 ₽");
assert.equal(repair()["Возврат с доставкой"], "350 ₽");
assert.equal(repair()["Общее изменение"], "1 900 ₽");
const savings = example("drawdown");
assert.equal(savings({ principal: 12000 })["Месяцев с выплатами"], "12");
assert.equal(
  savings({ principal: 2500 })["Первые 12 выплат"],
  "1 000 ₽ · 1 000 ₽ · 500 ₽",
);
assert.equal(savings()["В ценах текущего года"], "100 ₽");
const order = savings({ rates: "10,-10", months: 24 });
assert.notEqual(
  order["Остаток с резервом"],
  order["Ставки в обратном порядке"],
);
for (const years of [15, 20, 25])
  assert.match(savings()[years + " лет"], /120/);
assert.equal(savings()["Равная выплата"], "1 000 ₽");
assert.match(
  savings({ withdraw: 4000, income: 3000, when: 2, drop: 2000 })[
    "Первые 12 выплат"
  ],
  /^1 000 ₽ · 3 000/,
);
assert.equal(savings({ housing: 25 })["Продукты через год"], "1 050 ₽");
assert.equal(savings({ principal: 2500 })["Непокрытых месяцев"], "118");
assert.equal(savings({ principal: 10000, keep: 2000 })["Доступно"], "8 000 ₽");
console.log("7 planning scenarios checked");
assert.match(
  debt({ weights: "1,2,1", revenue: "100,200,100", actual: "200,200,100" })[
    "Зима"
  ],
  /разница 100 ₽ · доли 75% → 80%/,
);
