"use strict";

// CSV is decoded and personal card numbers are masked before the first HTTP request.
function readStatement(raw) {
  const lines = raw.replace(/^\uFEFF/, "").split(/\r\n?|\n/),
    header = lines[0] || "";
  const delim = header.includes(";") ? ";" : header.includes("\t") ? "\t" : ",";
  function parse(line) {
    let value = "",
      quoted = false,
      closed = false;
    const cols = [];
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (quoted) {
        if (ch !== '"') value += ch;
        else if (line[i + 1] === '"') {
          value += '"';
          i++;
        } else {
          quoted = false;
          closed = true;
        }
      } else if (ch === delim) {
        cols.push(value.trim());
        value = "";
        closed = false;
      } else if (ch === '"' && !value && !closed) quoted = true;
      else if (ch === '"' || closed) throw Error("Проверьте кавычки");
      else value += ch;
    }
    if (quoted) throw Error("Переносы внутри полей не поддерживаются");
    cols.push(value.trim());
    return cols;
  }
  const names = parse(header).map((v) => v.toLowerCase()),
    records = [];
  if (names.length < 4 || names.length > 32)
    throw Error("Ожидается от 4 до 32 столбцов");
  for (let i = 1; i < lines.length; i++) {
    if (!lines[i].trim()) continue;
    try {
      const row = parse(lines[i]);
      if (row.length !== names.length)
        throw Error("Число столбцов отличается от заголовка");
      records.push({ line: i + 1, row });
    } catch (e) {
      records.push({ line: i + 1, error: e.message });
    }
  }
  if (!records.length || records.length > 500)
    throw Error("Нужно от 1 до 500 строк");
  return { names, records };
}

function mapStatement(names) {
  const aliases = {
    date: ["date", "дата"],
    description: ["description", "описание", "назначение"],
    category: ["category", "категория"],
    amount: ["amount", "сумма"],
    income: ["income", "доход", "приход"],
    expense: ["expense", "расход"],
    currency: ["currency", "валюта"],
  };
  return Object.fromEntries(
    Object.entries(aliases).map(([key, arr]) => [
      key,
      names.findIndex((v) => arr.includes(v)),
    ]),
  );
}
function maskCardNumbers(raw) {
  return raw.replace(
    /(?<![0-9])(?:[0-9][ \u00a0\u202f-]?){12,18}[0-9](?![0-9])/g,
    (n) => "•••• " + n.replace(/\D/g, "").slice(-4),
  );
}
function stmtDate(raw, format) {
  let day = raw;
  const m = raw.match(/^(\d\d)[./](\d\d)[./](\d{4})$/);
  if (m) {
    if (!format && +m[1] <= 12 && +m[2] <= 12 && m[1] !== m[2])
      throw Error(
        "Укажите формат даты " +
          raw +
          " · " +
          m[1] +
          "." +
          m[2] +
          " или " +
          m[2] +
          "." +
          m[1],
      );
    const us = format === "mdy" || (!format && +m[2] > 12);
    day = m[3] + "-" + m[us ? 1 : 2] + "-" + m[us ? 2 : 1];
  }
  if (
    !/^\d{4}-\d\d-\d\d$/.test(day) ||
    day.startsWith("0000") ||
    !Number.isFinite(Date.parse(day)) ||
    new Date(day).toISOString().slice(0, 10) !== day
  )
    throw Error("Неправильная дата");
  return day;
}
function prepareStatement(input, map, format) {
  const used = Object.values(map).filter((n) => n >= 0);
  if (
    used.length !== new Set(used).size ||
    map.date < 0 ||
    map.description < 0 ||
    map.category < 0 ||
    (map.amount < 0
      ? map.income < 0 || map.expense < 0
      : map.income >= 0 || map.expense >= 0)
  )
    throw Error("Выберите дату, описание, категорию и один способ учёта сумм");
  const errors = [],
    rows = [],
    repeated = [],
    seen = new Map();
  let masked = 0,
    change = 0;
  const quote = (v) => '"' + String(v).replaceAll('"', '""') + '"';
  for (const entry of input.records) {
    const { line, row, error } = entry;
    try {
      if (error) throw Error(error);
      const day = stmtDate(row[map.date], format);
      if (
        map.currency >= 0 &&
        !["RUB", "РУБ", "РУБ.", "₽"].includes(row[map.currency].toUpperCase())
      )
        throw Error("Отделите нерублёвые строки. Поддерживаются только рубли");
      const desc = maskCardNumbers(row[map.description]),
        cat = maskCardNumbers(row[map.category]);
      if (desc !== row[map.description] || cat !== row[map.category]) masked++;
      if (
        !desc ||
        !cat ||
        desc.length > 80 ||
        cat.length > 32 ||
        /[\x00-\x1f]/.test(desc + cat)
      )
        throw Error("Проверьте описание и категорию");
      const cents = (v) => {
        if (!/^-?\d{1,8}(?:[,.]\d{1,2})?$/.test(v))
          throw Error("Некорректная сумма");
        const [units, rest = ""] = v.replace("-", "").split(/[,.]/);
        return (
          (v.startsWith("-") ? -1 : 1) *
          (Number(units) * 100 + Number(rest.padEnd(2, "0")))
        );
      };
      let amount;
      if (map.amount >= 0) amount = cents(row[map.amount]);
      else {
        const incoming = cents(row[map.income] || "0"),
          outgoing = cents(row[map.expense] || "0");
        if (incoming < 0 || outgoing < 0 || (incoming && outgoing))
          throw Error(
            "Укажите только одно положительное значение в доходах или расходах",
          );
        amount = incoming - outgoing;
      }
      if (!amount || Math.abs(amount) > 1000000000)
        throw Error("Проверьте сумму операции");
      const key = JSON.stringify([
        day,
        desc.toLowerCase(),
        cat.toLowerCase(),
        amount,
      ]);
      if (seen.has(key)) repeated.push([seen.get(key), line]);
      else seen.set(key, line);
      rows.push(
        [day, desc, (amount / 100).toFixed(2), cat].map(quote).join(";"),
      );
      change += amount;
    } catch (e) {
      errors.push("Строка " + line + " · " + e.message);
    }
  }
  return {
    text: ["date;description;amount;category", ...rows].join("\n"),
    errors,
    masked,
    change,
    repeated,
  };
}

function chooseColumns(input, map, format, onReady) {
  const sample = input.records.find((t) => t.row)?.row || [];
  const choices = { "-1": "Пропустить" };
  input.names.forEach(
    (name, i) =>
      (choices[i] =
        i +
        1 +
        ". " +
        maskCardNumbers(name).slice(0, 36) +
        " · " +
        maskCardNumbers(sample[i] || "").slice(0, 35)),
  );
  const labels = {
    date: "Дата",
    description: "Описание",
    category: "Категория",
    amount: "Сумма со знаком",
    income: "Или доход",
    expense: "И расход",
    currency: "Валюта",
  };
  dialog(
    "Столбцы выписки",
    "<p>Выберите одну сумму со знаком или две отдельные колонки доходов и расходов. Без колонки валюты ожидаются рубли.</p>" +
      Object.keys(labels)
        .map((k) => selectBox(labels[k], k, choices, String(map[k])))
        .join("") +
      selectBox(
        "Формат даты",
        "format",
        {
          "": "Автоматически",
          dmy: "03/04 → 3 апреля",
          mdy: "03/04 → 4 марта",
        },
        format,
      ),
    "Проверить",
    (d) =>
      onReady(
        Object.fromEntries(Object.keys(labels).map((k) => [k, Number(d[k])])),
        d.format,
      ),
  );
}

async function importStatement(d) {
  if (d.source.size > 500000) throw Error("Размер файла превышает 500 КБ");
  const input = readStatement(
    new TextDecoder("utf-8", { fatal: true }).decode(
      await d.source.arrayBuffer(),
    ),
  );
  const mapping = mapStatement(input.names);
  const balance = (v) =>
    v
      ? (v.startsWith("-") ? -1 : 1) *
        v4cash(v.replace(/^-/, ""), 1_000_000_000)
      : null;
  const first = balance(d.first.trim()),
    last = balance(d.last.trim());
  if ((first === null) !== (last === null))
    throw Error("Для сверки укажите оба остатка");
  const process = async (map, format) => {
    const result = prepareStatement(input, map, format);
    if (result.errors.length) {
      dialog(
        "Исправьте выписку",
        "<p>Файл остался в браузере.</p>" +
          result.errors.map((e) => "<p>" + esc(e) + "</p>").join("") +
          '<button type="button" class="secondary" id="columns-again">Настроить столбцы и даты</button>' +
          choose("upload", "Другой файл"),
      );
      $("#columns-again").onclick = () =>
        chooseColumns(input, map, format, process);
      return;
    }
    const text = result.text;
    const r = await api("import", { text });
    const check =
      first === null
        ? ""
        : item(
            "Сверка до исключения повторов",
            last - first === result.change
              ? "Остатки сходятся"
              : "Расхождение · " + rub(last - first - result.change, true),
          );
    const duplicateFields = r.duplicates
      .map((e) =>
        selectBox(
          "Строка " +
            e.line +
            " · " +
            esc(e.title) +
            " · " +
            esc(rub(e.amount, true)),
          "line" + e.line,
          { skip: "Пропустить", keep: "Добавить" },
        ),
      )
      .join("");
    dialog(
      "Проверка выписки",
      check +
        (result.masked
          ? item("Номера карт скрыты до загрузки", "Строк · " + result.masked)
          : "") +
        (result.repeated.length
          ? item(
              "Повторы внутри файла",
              result.repeated.map((pair) => pair.join(" и ")).join(", "),
            )
          : "") +
        "<p>Операций — " +
        r.count +
        ". Показаны первые " +
        r.sample.length +
        ".</p>" +
        transactions(r.sample) +
        (duplicateFields
          ? "<h3>Совпадения с журналом</h3>" + duplicateFields
          : "") +
        '<p id="statement-total" aria-live="polite"></p>',
      "Добавить операции",
      async (choice) => {
        const exclude = r.duplicates
          .filter((e) => choice["line" + e.line] === "skip")
          .map((e) => e.line);
        const res = await api("import", {
          text,
          confirm: r.fingerprint,
          overlap: "keep",
          exclude,
        });
        month = res.month;
        await changed("Выписка загружена");
      },
    );
    const recalc = () => {
      const fields = new FormData($("#action")),
        skip = new Set(
          r.duplicates
            .filter((e) => fields.get("line" + e.line) === "skip")
            .map((e) => e.line),
        );
      const delta =
        r.total -
        r.duplicates
          .filter((e) => skip.has(e.line))
          .reduce((sum, e) => sum + e.amount, 0);
      const over = r.limits.filter(
        (l) =>
          l.spent +
            l.entries
              .filter((e) => !skip.has(e.line))
              .reduce((a, e) => a + e.amount, 0) >
          l.limit,
      );
      $("#statement-total").textContent =
        "Будет добавлено · " +
        (r.count - skip.size) +
        " · " +
        rub(delta, true) +
        (over.length
          ? ". Выход за бюджет · " +
            over.map((l) => l.month + " " + l.category).join(", ")
          : "");
    };
    $("#action").addEventListener("change", recalc);
    recalc();
  };
  if (
    d.mapping === "custom" ||
    mapping.date < 0 ||
    mapping.description < 0 ||
    mapping.category < 0 ||
    mapping.amount < 0 ||
    input.names.length !== 4
  )
    return chooseColumns(input, mapping, d.format, process);
  await process(mapping, d.format);
}
