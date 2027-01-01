const assert = require("node:assert/strict");
const { cases, evaluate } = require("../public/calculators.js");
const output = (id, x = {}) =>
  Object.values(evaluate(id, x)).map((v) =>
    String(v).replaceAll("\u00a0", " "),
  );
for (const id in cases) {
  const row = output(id);
  assert(!row.join().match(/NaN|Infinity|undefined/), id);
  assert.deepEqual(output(id), row);
}
assert.deepEqual(output("income"), [
  "80 000 ₽",
  "80 000 ₽",
  "8 000 ₽",
  "72 000 ₽",
  "52 000 ₽",
  "0%",
]);
assert.equal(output("income", { share: 50, scaled: true })[0], "80 000 ₽");
assert.equal(output("income", { include: true })[0], output("income")[0]);
assert.deepEqual(output("hours"), [
  "2 ч · отклонение 0 ч",
  "6 ч · отклонение 2 ч",
  "8 ч",
]);
assert.match(output("work")[1], /15 смен · 180 ч · проезд 0 ₽/);
assert.equal(output("first")[1], "1");
assert.deepEqual(output("rent"), [
  "59 000 ₽",
  "9 000 ₽",
  "17 000 ₽",
  "415 000 ₽",
  "6",
]);
assert.equal(
  output("rent", { hold: 0, deposit: 25000 })[3],
  output("rent", { hold: 0, deposit: 0 })[3],
);
assert.throws(() => evaluate("rent", { hold: 30000 }));
assert.deepEqual(output("overlap"), [
  "29",
  "5",
  "11 000 ₽",
  "6 000 ₽",
  "400 ₽",
]);
assert.deepEqual(output("exit"), [
  "10 мес.",
  "25 000 ₽",
  "10 000 ₽ · вне расчёта",
  "25 000 ₽",
  "90 000 ₽",
]);
assert.equal(output("exit", { confirmed: true })[3], "15 000 ₽");
assert.equal(output("car", { replaced: true, end: 0 })[0], "0 км");
assert.throws(() => evaluate("car", { end: 0 }));
assert.equal(output("car", { end: 90600, service: 7600 })[5], "20 ₽");
assert.equal(output("car")[4], "8 л/100 км");
assert.equal(output("car", { month: 1000 })[6], "3 мес.");
assert.deepEqual(output("car", { power: 10 }).slice(1, 4), [
  "40 л",
  "10 кВт·ч",
  "2 500 ₽",
]);
assert.deepEqual(output("drive").slice(0, 3), ["150 ₽", "35 мин", "36 000 ₽"]);
assert.deepEqual(output("drive")[3].split(" · ").slice(3, 6), [
  "5 000 ₽",
  "5 000 ₽",
  "0 ₽",
]);
assert.match(output("drive", { car: 600 })[4], /не дешевле/);
assert.equal(output("charge", { parking: 0 })[1], "960 ₽");
assert.deepEqual(output("tokens"), ["2", "3", "5"]);
assert.deepEqual(output("project"), [
  "18",
  "100",
  "150",
  "120",
  "0",
  "10",
  "40",
  "Открыто",
]);
assert.equal(output("project", { gift: 3 })[2], "145");
assert.deepEqual(output("split"), ["4, 3, 3", "10"]);
assert.deepEqual(output("batch"), [
  "1 200 ₽",
  "3 000 ₽",
  "20",
  "210 ₽",
  "2 520 ₽",
  "1 680 ₽",
  "20%",
  "13 изделий",
]);
assert.equal(output("batch", { grams: 200, cost: 500, count: 1 })[0], "100 ₽");
assert.equal(output("batch", { waste: 2, count: 10, setup: 0 })[3], "75 ₽");
assert.equal(output("batch", { price: 60 })[7], "Нерентабельно");
assert.equal(output("batch", { count: 40 })[1], "3 000 ₽");
assert.deepEqual(output("tax").slice(2, 5), ["1 ₽", "0,15 ₽", "8 000,15 ₽"]);
assert.deepEqual(output("tax", { cost: 5000 }).slice(4, 6), [
  "8 000,15 ₽",
  "7 600,08 ₽",
]);
assert.equal(output("tax", { wages: "1000" })[6], "8%");
assert.equal(output("tax", { wages: "1000", deduct: 2000 })[4], "0 ₽");
assert.match(output("tax", { wages: "11250" })[7], /300 ₽$/);
assert.deepEqual(output("tax", { wages: "100001" }), output("tax"));
assert.equal(output("vat")[1], "20 ₽");
assert.equal(output("vat", { qty: 2 })[1], "40 ₽");
assert.deepEqual(output("cash").slice(0, 3), ["2 001 ₽", "1 ₽", "Невозможно"]);
assert.equal(
  output("cash", { counts: "0,0,10,2,1,0,0,0", due: 100 })[2],
  "1 × 100 ₽",
);
assert.equal(output("cash", { counts: "0,0,0,0,80,0,0,0" })[4], "3 000 ₽");
assert.match(output("cash", { transfer: 500 })[5], /500 ₽/);
assert.deepEqual(output("internet"), ["2", "1 150 ₽", "1 200 ₽", "2 100 ₽"]);
assert.deepEqual(output("plan"), [
  "350 ₽ · 350 ₽ · 350 ₽ · 800 ₽ · 750 ₽ · 750 ₽",
  "4",
  "450 ₽",
]);
assert.match(output("plan", { returned: 1 })[0], /^350 ₽ · 250 ₽/);
assert.deepEqual(output("downtime"), ["90 мин", "60 ₽"]);
assert.deepEqual(
  output("downtime", { intervals: "30,90,0,60,5,59" }),
  output("downtime"),
);
assert.equal(output("decisions")[0], "10");
assert.match(output("decisions", { total: 10, correct: 9 })[2], /59,58–98,21/);
console.log(Object.keys(cases).length, "bank calculators checked");
const recon = output("reconcile");
assert.match(recon[0], /2 · пропуск/);
assert.match(recon[1], /hold → резерв/);
assert.match(recon[3], /reserved → резерв/);
assert.deepEqual(recon.slice(4), [
  "300 ₽ + 500 ₽ = 800 ₽",
  "9 200 ₽",
  "15 ₽ · проверьте комиссию и связь операций",
]);
assert.deepEqual(output("reconnect").slice(0, 2), [
  "451 Подарок",
  "552 Билеты",
]);
assert.match(output("reconnect")[2], /А-17\/451 ↔ A-29\/451/);
assert.equal(output("reconnect", { current: "451,451" })[0], "Нет");
assert.deepEqual(output("scraps").slice(0, 5), [
  "400 ₽",
  "2 м",
  "250 ₽",
  "150 ₽",
  "0 м",
]);
assert.match(output("scraps")[5], /^№ 1/);
assert.match(output("scraps", { time: "60,30" })[5], /^№ 2/);
assert.deepEqual(output("notes").slice(0, 3), [
  "1 660 ₽ → 1 660 ₽",
  "5 000 ₽",
  "1, 1, 6, 0, 1",
]);
assert.match(output("notes")[3], /2027-06-01/);
assert.match(output("notes")[4], /№ 5/);
assert.throws(() => output("notes", { out: "0,0,0,2,0" }));
assert.deepEqual(output("familyplan"), [
  "1 350 ₽",
  "980 ₽",
  "Голос · 2028-07-10 · 120 ₽",
]);
assert.equal(output("familyplan", { lines: 1 })[1], "780 ₽");
assert.match(output("requests")[0], /только ID/);
assert.match(output("requests")[3], /Телефон из договора/);
assert.match(output("requests")[4], /Отложить/);
assert.match(output("requests", { target: "A21" })[2], /сохраняется/);
// A 200 thousandth margin covers one rouble in exactly five units.
const margin = { count: 5, grams: 100, cost: 198, price: 20, setup: 1 };
assert.equal(output("batch", margin)[7], "5 изделий");
assert.equal(output("batch", { ...margin, cost: 199 })[7], "10 изделий");
assert.equal(output("batch", { ...margin, cost: 197 })[7], "4 изделий");
