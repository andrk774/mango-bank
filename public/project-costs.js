"use strict";
// Browser-only estimates. No account writes, remote rates or implicit persistence.
const projectCosts = (() => {
  function ensure(ok) {
    if (!ok) throw Error("Проверьте формат файла, единицы и значения.");
  }
  const num = (x, max = 1e9) => {
    ensure(Number.isFinite(x) && x >= 0 && x <= max);
    return x;
  };
  const count = (x, max = 1e6) => {
    ensure(Number.isSafeInteger(x) && x > 0);
    return num(x, max);
  };
  const cents = (x) => Math.round(num(x) * 100);
  const key = (r) => JSON.stringify([r.name, r.unit]);
  function bom(input, previous = []) {
    ensure(
      input?.format === "MangoStudio/BOM1" &&
        Array.isArray(input.items) &&
        input.items.length &&
        input.items.length <= 256,
    );
    const seen = new Set(),
      old = new Map(previous.map((r) => [key(r), r]));
    return input.items.map((r) => {
      ensure(
        [r.name, r.unit].every(
          (v) => typeof v === "string" && /^[\p{L}\d _.-]{1,60}$/u.test(v),
        ) && !seen.has(key(r)),
      );
      seen.add(key(r));
      const prior = old.get(key(r));
      return {
        name: r.name,
        unit: r.unit,
        qty: count(r.qty, 10000),
        price: prior?.price ?? null,
        stock: prior?.stock ?? 0,
        shared: prior?.shared ?? false,
        expectedLoss: 0,
        returned: 0,
      };
    });
  }
  function estimate(rows, copies, classes, limit) {
    count(copies, 10000);
    count(classes, 10000);
    let total = 0,
      planned = 0,
      loss = 0,
      complete = true;
    const lines = rows.map((r) => {
      const need = count(r.qty, 10000) * (r.shared ? 1 : copies);
      ensure(Number.isInteger(r.stock) && Number.isInteger(r.returned));
      const buy = Math.max(0, need - num(r.stock));
      const missing = need - num(r.returned, need);
      if (r.price === null && need) complete = false;
      const amount = r.price === null ? null : cents(r.price) * buy;
      total += amount || 0;
      ensure(Number.isInteger(r.expectedLoss ?? 0));
      planned += num(r.expectedLoss ?? 0, need) * cents(r.price ?? 0);
      loss += missing * cents(r.price ?? 0);
      ensure(Number.isSafeInteger(total) && Number.isSafeInteger(loss));
      return { ...r, need, buy, cost: amount === null ? null : amount / 100 };
    });
    return {
      lines,
      complete,
      known: total / 100,
      total: complete ? total / 100 : null,
      lesson: complete ? Math.round(total / classes) / 100 : null,
      over: complete ? Math.max(0, total - cents(limit)) / 100 : null,
      loss: complete ? loss / 100 : null,
      plan: complete ? planned / 100 : null,
      variance: complete ? (loss - planned) / 100 : null,
    };
  }
  function compare(a, b) {
    const other = new Map(b.lines.map((r) => [key(r), r]));
    return {
      common: a.lines.filter((r) => other.has(key(r))).map((r) => r.name),
      difference:
        a.complete && b.complete
          ? Math.round((b.total - a.total) * 100) / 100
          : null,
    };
  }
  function threshold(fixed, unit, ready) {
    const margin = cents(ready) - cents(unit);
    return margin <= 0 ? null : Math.floor(cents(fixed) / margin) + 1;
  }
  function readWan(input) {
    ensure(
      input?.format === "MangoRouter/WAN1" &&
        /^(20\d\d)-(0[1-9]|1[0-2])$/.test(input.month) &&
        Array.isArray(input.hours) &&
        input.hours.length <= 744 &&
        typeof input.gaps === "boolean",
    );
    const [year, month] = input.month.split("-").map(Number),
      hours = new Date(Date.UTC(year, month, 0)).getUTCDate() * 24;
    const rate = new Map([
      ["B", 1e-9],
      ["GiB", 2 ** 30 / 1e9],
      ["GB", 1],
    ]).get(input.unit);
    ensure(rate);
    const seen = new Map();
    for (const row of input.hours) {
      ensure(Array.isArray(row) && row.length === 2);
      const [h, v] = row;
      ensure(Number.isInteger(h) && h >= 0 && h < hours && !seen.has(h));
      seen.set(h, num(v, Number.MAX_SAFE_INTEGER) * rate);
    }
    return {
      month: input.month,
      records: seen,
      hours,
      complete: seen.size === hours && !input.gaps,
    };
  }
  function cost(w, t) {
    const begin = num(t.begin, 23),
      end = num(t.end, 23);
    ensure(Number.isInteger(begin) && Number.isInteger(end) && begin !== end);
    let day = 0,
      night = 0;
    for (const [h, v] of w.records) {
      const hour = h % 24;
      if (
        begin < end ? hour >= begin && hour < end : hour >= begin || hour < end
      )
        night += v;
      else day += v;
    }
    const usage = day * num(t.day) + night * num(t.night);
    const power = (num(t.watts) * num(t.hours, w.hours) * num(t.power)) / 1000;
    const outage = num(t.down, w.hours) * num(t.loss);
    const deficit = Math.max(0, day + night - num(t.included));
    ensure(num(t.size) > 0);
    const packages = Math.ceil(Math.max(0, deficit / t.size - 1e-10));
    const subscription = num(t.base) + usage + power,
      backup = packages * num(t.pack) + power;
    for (const n of [subscription, backup, outage])
      ensure(Number.isSafeInteger(Math.round(n * 100)));
    return {
      month: w.month,
      complete: w.complete,
      day,
      night,
      usage,
      power,
      outage,
      packages,
      subscription,
      backup,
      difference: w.complete ? subscription - backup : null,
    };
  }
  function payback(rows, price) {
    num(price);
    const avg = rows.reduce((n, r) => n + (r.difference ?? 0), 0) / rows.length;
    return rows.every((r) => r.complete) && avg > 0
      ? Math.ceil(price / avg)
      : null;
  }
  function open() {
    dialog(
      "Сметы Studio и Router",
      '<p>Учебные расчёты на этом устройстве. При закрытии окна данные очищаются. Счета и переводы не создаются.</p><label>JSON из Studio или Router до 100 КБ<input type="file" id="pcFile" accept=".json"></label><div id="pcControls"></div><p id="pcError" role="alert"></p><section id="pcOut" aria-live="polite"></section>',
    );
    const q = (k) => modal.querySelector("#pc" + k),
      file = q("File"),
      controls = q("Controls"),
      out = q("Out"),
      error = q("Error");
    const el = (tag, parent, label) => {
      const e = document.createElement(tag);
      e.textContent = label;
      parent.append(e);
      return e;
    };
    const labels = {
      copies: ["Макетов", 1],
      classes: ["Занятий", 1],
      limit: ["Бюджет, ₽", 6000],
      fixed: ["Подготовка, ₽", 0],
      unit: ["Одна сборка, ₽", 0],
      ready: ["Готовый модуль, ₽", 0],
      day: ["День, ₽/ГБ", 10],
      night: ["Ночь, ₽/ГБ", 4],
      begin: ["Начало ночи, час", 23],
      end: ["Конец ночи, час", 7],
      base: ["Абонплата, ₽", 300],
      included: ["Включено в резерв, ГБ", 0],
      size: ["Пакет, ГБ", 5],
      pack: ["Цена пакета, ₽", 100],
      watts: ["Мощность, Вт", 10],
      power: ["Тариф, ₽/кВт·ч", 5],
      hours: ["Часы работы", 24],
      down: ["Часы простоя", 0],
      loss: ["Потери в час, ₽", 0],
      price: ["Замена оборудования, ₽", 0],
    };
    const rub = (n) =>
      n === null
        ? "нет итога"
        : n.toLocaleString("ru", { maximumFractionDigits: 2 }) + " ₽";
    const add = (parent, label, value, flag = false) => {
      const input = el("input", el("label", parent, label), "");
      input.type = flag ? "checkbox" : "number";
      if (flag) input.checked = value;
      else {
        input.step = "any";
        input.min = 0;
        input.value = value ?? "";
      }
      return input;
    };
    let rows = [],
      a = null,
      wan = null;
    const months = new Map();
    function render(w) {
      controls.replaceChildren();
      out.replaceChildren();
      const config = {},
        keys = w
          ? Object.keys(labels).slice(6)
          : Object.keys(labels).slice(0, 6);
      for (const k of keys)
        config[k] = add(
          controls,
          labels[k][0],
          k === "hours" ? w.hours : labels[k][1],
        );
      const inputs = w
        ? []
        : rows.map((r) => {
            const group = el("fieldset", controls, "");
            el("legend", group, r.name + " · " + r.qty + " " + r.unit);
            return {
              price: add(group, "Цена в ₽, пусто — неизвестна", r.price),
              stock: add(group, "В наличии", r.stock),
              shared: add(group, "Общая оснастка", r.shared, true),
              expectedLoss: add(
                group,
                "Плановый износ, единиц",
                r.expectedLoss,
              ),
              returned: add(group, "Вернули исправными", r.returned),
            };
          });
      const button = el(
        "button",
        controls,
        w
          ? months.has(w.month)
            ? "Заменить этот месяц"
            : "Учесть месяц"
          : "Запомнить вариант А",
      );
      button.type = "button";
      function update(save = false) {
        out.replaceChildren();
        error.textContent = "";
        try {
          const t = Object.fromEntries(
            keys.map((k) => [k, config[k].valueAsNumber]),
          );
          const note = (s) => el("p", out, s);
          if (w) {
            const r = cost(w, t);
            if (save) {
              months.set(r.month, r);
              button.textContent = "Заменить этот месяц";
            }
            note(
              r.month +
                " · замеров " +
                w.records.size +
                " из " +
                w.hours +
                " часов. " +
                (r.complete
                  ? ""
                  : "Неполные данные. Указан минимум по замерам, верхняя граница неизвестна."),
            );
            note(
              "День " +
                r.day.toFixed(4) +
                " ГБ · ночь " +
                r.night.toFixed(4) +
                " ГБ · по счётчику " +
                rub(r.usage),
            );
            note("Питание " + rub(r.power) + " · простой " + rub(r.outage));
            note(
              "Абонплата и трафик с питанием " +
                rub(r.subscription) +
                " · пакеты с питанием " +
                rub(r.backup) +
                " (" +
                r.packages +
                " шт.)",
            );
            for (const m of months.values())
              note(m.month + " · экономия на пакетах " + rub(m.difference));
            const n = payback([...months.values()], t.price);
            note(
              "Окупаемость по учтённым месяцам · " +
                (n === null
                  ? "недостаточно данных или экономии нет"
                  : n + " мес."),
            );
          } else {
            inputs.forEach((g, i) => {
              for (const [k, e] of Object.entries(g))
                rows[i][k] =
                  k === "shared"
                    ? e.checked
                    : k === "price" && !e.value
                      ? null
                      : e.valueAsNumber;
            });
            const b = estimate(rows, t.copies, t.classes, t.limit);
            if (save) a = b;
            note(
              "К закупке · " +
                b.lines
                  .map((r) => r.name + " × " + r.buy + " " + r.unit)
                  .join(", "),
            );
            note(
              b.complete
                ? "Итого " +
                    rub(b.total) +
                    " · на занятие " +
                    rub(b.lesson) +
                    " · сверх бюджета " +
                    rub(b.over)
                : "Неполная смета. По известным ценам " + rub(b.known),
            );
            note(
              "Плановый износ " +
                rub(b.plan) +
                " · стоимость невозвращённых компонентов " +
                rub(b.loss) +
                " · отклонение " +
                rub(b.variance),
            );
            note(
              "Своя сборка дешевле · " +
                (threshold(t.fixed, t.unit, t.ready) ?? "нет порога"),
            );
            if (a) {
              const diff = compare(a, b);
              note(
                "Общее с А · " +
                  diff.common.join(", ") +
                  " · разница " +
                  rub(diff.difference),
              );
            }
          }
        } catch (e) {
          error.textContent = e.message;
        }
      }
      button.onclick = () => update(true);
      controls.oninput = () => update();
      update();
    }
    file.onchange = async () => {
      const f = file.files[0];
      if (!f) return;
      try {
        ensure(f.size <= 100000);
        const data = JSON.parse(await f.text());
        if (!file.isConnected || f !== file.files[0]) return;
        if (data.format === "MangoStudio/BOM1") {
          rows = bom(data, rows);
          wan = null;
        } else wan = readWan(data);
        render(wan);
      } catch {
        controls.replaceChildren();
        out.replaceChildren();
        error.textContent = "Не удалось прочитать файл Studio или Router.";
      }
    };
  }
  return { open, bom, estimate, compare, threshold, readWan, cost, payback };
})();
if (typeof module !== "undefined") module.exports = projectCosts;
