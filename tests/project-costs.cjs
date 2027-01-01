const test = require("node:test"),
  assert = require("node:assert/strict");
const {
  bom,
  estimate,
  compare,
  threshold,
  readWan,
  cost,
  payback,
} = require("../public/project-costs.js");
test("Inventory and price identity are unit-sensitive. Shared tools are bought once", () => {
  const input = {
    format: "MangoStudio/BOM1",
    items: [{ name: "Лента", qty: 4, unit: "м" }],
  };
  const rows = bom(input);
  assert.equal(estimate(rows, 1, 1, 0).total, null);
  rows[0].price = 350;
  const a = estimate(rows, 1, 1, 1000);
  assert.equal(a.total, 1400);
  assert.equal(a.over, 400);
  rows[0].stock = 2;
  rows[0].returned = 3;
  const b = estimate(rows, 1, 2, 0);
  assert.equal(b.loss, 350);
  assert.equal(compare(a, b).difference, -700);
  assert.deepEqual(compare(a, b).common, ["Лента"]);
  input.items[0].unit = "шт";
  assert.equal(bom(input, rows)[0].price, null);
  rows[0].shared = true;
  rows[0].stock = 0;
  rows[0].price = 900;
  assert.equal(estimate(rows, 8, 12, 0).lesson, 300);
  assert.equal(threshold(100, 20, 30), 11);
  assert.equal(threshold(100, 30, 30), null);
  assert.throws(() => estimate(rows, 0, 1, 1));
});
test("WAN accounting, decimal tariff, incomplete observations, packages and payback", () => {
  const p = {
    format: "MangoRouter/WAN1",
    month: "2024-02",
    unit: "GiB",
    hours: [[0, 1]],
    gaps: false,
  };
  const t = {
    day: 10,
    night: 4,
    begin: 23,
    end: 7,
    included: 0,
    pack: 5,
    size: 5,
    hours: 24,
    watts: 10,
    power: 5,
    down: 1.5,
    loss: 400,
    base: 1,
  };
  const a = cost(readWan(p), t);
  assert.equal(a.night, 1.073741824);
  assert.equal(a.power, 1.2);
  assert.equal(a.outage, 600);
  assert.equal(a.difference, null);
  assert.equal(payback([a], 5), null);
  p.unit = "GB";
  p.hours = Array.from({ length: 696 }, (_, h) => [
    h,
    h === 0 ? 1 : h === 12 ? 2 : 0,
  ]);
  const b = cost(readWan(p), t);
  assert.equal(b.usage, 24);
  assert(b.complete);
  assert.equal(payback([b], 80), 4);
  assert.equal(payback([{ ...b, difference: 0 }], 10), null);
  p.hours[0][1] = 9;
  assert.equal(cost(readWan(p), t).packages, 3);
  p.hours[0] = p.hours[1];
  assert.throws(() => readWan(p));
  assert.throws(() => readWan({ ...p, unit: "KB" }));
});

test("Потери за занятие сравниваются с плановым износом", () => {
  const r = estimate(
    [{ name: "A", qty: 6, stock: 0, price: 350, returned: 5, expectedLoss: 2 }],
    1,
    1,
    0,
  );
  assert.equal(r.loss, 350);
  assert.equal(r.plan, 700);
  assert.equal(r.variance, -350);
});
