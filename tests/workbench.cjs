"use strict";
const assert = require("node:assert/strict");
const db = require("../public/workbench.js");
const run = (name, ...input) => db.evaluate(name, input);
const values = (k, ...args) => run(k, ...args).map((r) => r[1]);
const defaults = (k) => db.items.get(k).inputs.map((f) => f.start);
for (const [k, m] of db.items) {
  const sample = db.evaluate(k, defaults(k));
  assert(sample.length > 0, k);
  for (const line of sample) {
    assert(typeof line[0] === "string" && String(line[1]).length > 0, k);
    if (line[2] !== undefined)
      assert(Number.isFinite(line[2]) && line[2] >= 0, k);
  }
  for (const bad of [
    "-1",
    "1e400",
    "",
    NaN,
    Infinity,
    Infinity + "",
    "",
    "<script>",
    "1,2.3",
  ]) {
    assert.throws(
      () => db.evaluate(k, [bad, ...defaults(k).slice(1)]),
      undefined,
      k,
    );
  }
}
const check = (id, i, result, ...args) => {
  const data = values(id, ...(args.length ? args : defaults(id)));
  assert.equal(String(data.at(i)).replace(/\s/g, " "), String(result), id);
};
check("extra", 3, "1 мес.", 1000, 0, 2, 500);
check("first", 1, "15 ₽", 1000, 12, 1, 45);
check(
  "floating",
  -1,
  "505 ₽ · проценты 5 ₽ · долг после платежа 0 ₽",
  1000,
  0,
  2,
  2,
  12,
);
check("break", 0, "20 ₽", 1000, 12, 2, 2);
check("compare", 2, "1 коп. из-за округления вниз", 1000, 0, 3);
check("option", 1, "1 ₽", 1000, 12, 1, 100);
check("refinance", 0, "Месяц 1", 1000, 12, 1, 0, 5);
check("length", 1, "0 ₽", 1200, 0);
check("debts", 0, "2 мес. · проценты 0 ₽", 100, 0, 100, 0, 100);
check("ladder", 2, "1 000 ₽", 1000, 0, 3);
check("savings", 0, "1 020 ₽", 1000, 12, 1, 10);
check("savings", 1, "1 020,1 ₽", 1000, 12, 1, 10);
check("minimum", 2, "50 ₽", 1000, 12, 12, 600, 500, 2);
check("real", 0, "500 ₽", 1000, 100, 1);
check("tiered", 2, "150 ₽", 1000, 500, 10, 20);
check("welcome", 1, "5 ₽", 1000, 2, 12, 1, 6);
check("horizon", 1, "120 ₽", 1000, 12, 12, 10, 18);
check("sale", 2, "2 880 ₽", 36000, 8, 3000, 12);
check("hours", 1, 43);
check("repair", 2, "11 600 ₽");
check("rent", 0, "25 использований");
check("bundle", 2, "-720 ₽");
check("trade", 1, "29 100 ₽");
check("bonus", 0, "500 баллов · сверх лимита 99");
check("points", 1, 894);
check("rounding", 1, 11);
check("bonusLedger", 1, "0 баллов · сверх лимита 0");
check("bonusLedger", 2, "30 баллов · сверх лимита 10");
check("bonusLedger", 3, "340 баллов");
check("bonusLedger", 4, "0 ₽");
check("points", 1, 115, 10000, 0, 0, 1.15);
assert.throws(() => run("bonusLedger", 100, 20, 30, 20, 30, 5));
check("cashback", 0, "289,6 ₽");
check("gifts", 0, "54,17 коп. за балл");
check("fx", 2, "1 200 ₽");
check("fxmin", 0, "500 ₽");
check("nominal", 0, "0,65 ₽");
check("atm", 2, "41 300 ₽");
check("dcc", 2, "2 000 ₽");
check("timeline", 2, "1 600 ₽");
check("timeline", 4, "-1 200 ₽");
check("route", 3, "6 700 ₽");
check("hourly", 0, "128");
check("rounds", 0, "1 125 ₽");
check("holiday", 1, "7 906,67 ₽");
check("risk", 2, "2 000 ₽");
check("idle", 2, "145 000 ₽");
check("fixed", 0, "53 ч");
check("equipment", 0, "38 520 ₽");
check("energy", 2, "982,5 ₽");
check("meter", 0, "145 кВт·ч");
check("router", 0, 19);
check("bill", 2, "182,5 ₽");
check("insulation", 1, "14 400 ₽");
check("shared", 0, "1 480,77 ₽");
check("shared", 1, "2 019,23 ₽");
check("keys", 0, "450 ₽");
check("standard", 2, "450 ₽");
check("season", 1, "3 500 ₽");
check("rates", 1, "50%");
check("advert", 1, "10 750 ₽");
check("compound", 1, "22 500 ₽ на капитал и 3 375 ₽ на прошлый доход");
check("insurance", 1, "35 000 ₽");
check("minimumPay", 0, "19 мес.");
check("pyramid", 1, "23 новых участников · 57 500 ₽");
check("unit", 0, "26,67 ₽");
check("median", 3, "35 000 ₽");
check("axis", 0, "10 200 ₽");
assert.equal(run("axis", 10200, 10500, 10000)[2][2], 200);
check("daily", 0, "130 000 ₽");
check("weeks", 0, "А · 3-е, Б · 6-е");
check("expiry", 0, "280 баллов");
check("seasonPoints", 0, "Летние условия · 5%");
check("stages", 1, "Ожидается · просрочено 5 дн.");
check("seasonal", 0, "73,28% / 74,45%");
check("grace", 0, "Льгота действует");
assert.throws(() => run("shared", 150, 0, 0));
assert.throws(() => run("axis", 1000, 1050, 1000));
assert.throws(() => run("minimumPay", 12000, 12, 120));
assert.throws(() => run("meter", 15, 7, 0, 0, 3));
assert.throws(() => run("points", 500, 300, 201, 5));
assert.throws(() => run("floating", 12000, 10, 12, 13, 11));
assert.throws(() => run("hourly", 50000, 5000, 25, 24, 8, 8));
console.log(
  "PASS validated examples, invalid inputs and boundary checks for",
  db.items.size,
  "models",
);
