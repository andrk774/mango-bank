const assert = require("node:assert/strict");
const vm = require("node:vm"),
  fs = require("node:fs");
process.env.TZ = "Europe/Berlin";
const app = {};
vm.runInNewContext(fs.readFileSync("public/transfer-result.js", "utf8"), app);
const choices = app.transferMoments("2028-10-29T02:30");
assert.equal(choices.length, 2);
assert.equal(choices[1] - choices[0], 3600000);
assert.equal(app.transferMoments("2028-03-26T02:30").length, 0);
const week = app.transferOccurrences(
  new Date("2028-03-19T12:00:00Z"),
  "weekly",
);
assert.equal(week[1].getHours() - week[0].getHours(), 1);
const month = app.transferOccurrences(
  new Date("2028-01-31T12:00:00Z"),
  "monthly",
);
assert.equal(month.length, 5);
assert.equal(month[1].getUTCDate(), 29);
assert.equal(month[2].getUTCDate(), 31);
