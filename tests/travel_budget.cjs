const assert = require("node:assert/strict");
const { read, schedule } = require("../public/travel-budget.js");
const check = (x) =>
  read(JSON.stringify({ format: "MangoTravel/1", kind: "budget", ...x }));
for (const x of [
  {},
  { kind: "unknown" },
  { kind: "refund", refund: 15 },
  { kind: "business", RUB: 10 },
  { kind: "business", company: 1, phone: "123" },
  { fee: 0 },
  { fee: -1 },
  { USD: 1.2 },
  { RUB: "1000" },
  { RUB: 5, EUR: 1, start: "2027-02-29" },
  { fee: 1, link: "url" },
  { USD: 1, contact: "name" },
  { start: "2028-01-01" },
  { start: "2028-01-01", RUB: 1, doc: 5 },
]) {
  assert.throws(() => check(x));
}
assert.throws(() =>
  read('{"format":"MangoTravel/1","kind":"budget","RUB":1000,"__proto__":{}}'),
);
assert.throws(() => read("not json"));
assert.equal(check({ RUB: 1, EUR: 22, USD: 1, fee: 100 }).EUR, 22);
assert.equal(check({ kind: "refund", doc: 100, refund: 5 }).doc, 100);
assert.equal(check({ kind: "business", company: 500 }).company, 500);
const result = schedule(100, "2028-03-01", "2028-02-15");
assert.deepEqual(
  result.map((r) => r.cents),
  [34, 33, 33],
);
assert.equal(result.at(-1).date, "2028-02-29");
assert.deepEqual(schedule(100, "2028-03-01", "2028-03-01"), []);
console.log("PASS privacy allowlist and weekly distribution");
