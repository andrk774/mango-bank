"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const assert = require("node:assert/strict");
const ctx = {};
vm.runInNewContext(
  fs.readFileSync(path.join(__dirname, "../public/import-check.js"), "utf8"),
  ctx,
);
function convert(csv, format = "") {
  const input = ctx.readStatement(csv);
  return ctx.prepareStatement(input, ctx.mapStatement(input.names), format);
}
const dated = "Дата;Категория;Приход;Расход;Валюта;Описание\n";
const sample = '03/04/2026;Кафе;;90,14;RUB;"Кофе; 4111 1111 1111 1234"';
const result = convert(dated + sample + "\n" + sample, "dmy");
assert.equal(result.errors.length, 0);
assert.equal(result.masked, 2);
assert.equal(result.change, -18028);
assert(!result.text.includes("4111"));
assert(result.text.includes("•••• 1234"));
assert(result.text.includes("2026-04-03"));
assert.equal(result.repeated[0].join(","), "2,3");
assert(convert(dated + sample, "mdy").text.includes("2026-03-04"));
assert.match(convert(dated + sample).errors[0], /формат даты/);
assert.match(
  convert(dated + sample.replace(";;", ";120;"), "dmy").errors[0],
  /одно положительное/,
);
const mixed = convert(
  dated + sample + "\n" + sample.replace("RUB", "EUR"),
  "mdy",
);
assert.equal(mixed.errors.length, 1);
assert.match(mixed.errors[0], /рублёвые/);
const broken = Array.from({ length: 11 }, (_, i) =>
  [2, 10].includes(i) ? sample.replace("03/04", "31/02") : sample,
);
assert.deepEqual(
  Array.from(
    convert(dated + broken.join("\n"), "dmy").errors,
    (e) => e.split(" ")[1],
  ),
  ["4", "12"],
);
assert.equal(
  convert('AMOUNT,CATEGORY,DATE,DESCRIPTION\n1.05,x,2024-02-29,"a,""b"""')
    .change,
  105,
);
assert.equal(
  convert("date\tamount\tcategory\tdescription\n2024-02-29\t1.05\tx\ta").change,
  105,
);
console.log(
  "PASS CSV dates, delimiters, masking, two amounts, currency, quotes, errors, duplicates",
);
