"use strict";

// Local estimates, never an instruction to pay or evidence of receipt.
const bankTravel = (() => {
  const version = "MangoTravel/1";
  const labels = {
    RUB: "Тур",
    fee: "Местные сборы",
    EUR: "Расходы в евро",
    USD: "Расходы в долларах",
  };
  const invalid = () => {
    throw Error(
      "Нужен исходный файл учебной сметы Mango Travel версии 1 без дополнительных полей.",
    );
  };
  const day = 86400000;
  function date(s) {
    if (typeof s !== "string" || !/^20\d\d-\d\d-\d\d$/.test(s)) invalid();
    const d = Date.parse(s + "T00:00:00Z");
    if (!Number.isFinite(d) || new Date(d).toISOString().slice(0, 10) !== s)
      invalid();
    return d;
  }
  function read(raw) {
    let x;
    try {
      x = JSON.parse(raw);
    } catch {
      invalid();
    }
    if (!x || typeof x !== "object" || Array.isArray(x) || x.format !== version)
      invalid();
    const fields =
      x.kind === "budget"
        ? [...Object.keys(labels), "start"]
        : x.kind === "business"
          ? ["company","services"]
          : x.kind === "refund"
            ? ["doc", "refund","parts"]
            : invalid();
    let count = 0;
    for (const [k, v] of Object.entries(x)) {
      if (k === "kind" || k === "format") continue;
      if (!fields.includes(k)) invalid();
      if(k==="parts"){
        if(!Array.isArray(v)||!v.length||v.length>12||v.some(p=>!p||typeof p!=="object"||Object.keys(p).sort().join(",")!=="amount,doc,id"||p.doc!==x.doc||!Number.isSafeInteger(p.id)||p.id<1||!Number.isSafeInteger(p.amount)||p.amount<1)||new Set(v.map(p=>p.id)).size!==v.length||v.reduce((n,p)=>n+p.amount,0)>x.refund)invalid();
        continue
      }
      if(k==="services"){
        if(!v||typeof v!=="object"||Array.isArray(v)||!Object.keys(v).length||Object.entries(v).some(([key,n])=>!["hotel","transport","expo"].includes(key)||!Number.isSafeInteger(n)||n<1)||Object.values(v).reduce((s,n)=>s+n,0)!==x.company)invalid()
        continue
      }
      if (k === "start") {
        date(v);
        continue;
      }
      if (
        !Number.isSafeInteger(v) ||
        v < 1 ||
        v > (k === "doc" ? 2147483647 : 100000000)
      )
        invalid();
      count++;
    }
    if (!count || (x.kind === "refund" && count !== 2)) invalid();
    return Object.freeze(x);
  }
  function schedule(total, start, today) {
    const days = (date(start) - date(today)) / day;
    if (days <= 0) return [];
    const weeks = Math.ceil(days / 7);
    const base = Math.floor(total / weeks),
      extra = total % weeks;
    return Array.from({ length: weeks }, (_, i) => ({
      date: new Date(date(today) + i * 7 * day).toISOString().slice(0, 10),
      cents: base + Number(i < extra),
    }));
  }
  function open() {
    dialog(
      "Импорт из Travel",
      "<p>Выберите учебную смету, корректировку или долю компании из личного кабинета Mango Travel. Файл разбирается в браузере. Результат не попадёт в журнал.</p>" +
        field(
          "JSON до 4 КБ",
          "budget",
          'required type="file" accept=".json,application/json"',
        ),
      "Проверить файл",
      async () => {
        const f = modal.querySelector("[name=budget]"),
          file = f.files[0];
        if (!file || !/\.json$/i.test(file.name) || file.size > 4096) invalid();
        const raw = await file.text();
        if (!modal.open || !f.isConnected || f.files[0] !== file) return;
        const x = read(raw);
        if (x.kind === "budget") budget(x);
        else reconcile(x);
      },
    );
  }
  const note =
    "<small>Учебная оценка по вашему файлу. Сведения не подтверждены банком. Платёж не создаётся.</small>";
  const amountField = (label, k, required = false) =>
    field(
      label,
      k,
      'inputmode="decimal" maxlength="12" ' + (required ? "required" : ""),
    );
  function value(v) {
    return /^0([.,]0{1,2})?$/.test(v.trim()) ? 0 : money(v, 9999999999);
  }
  function form(title, contents, run) {
    dialog(
      title,
      note +
        contents +
        '<section id="travel-result" aria-live="polite"></section>',
      "Рассчитать",
      (d) => {
        $("#travel-result").innerHTML = run(d);
      },
    );
    modal
      .querySelector("form")
      .addEventListener("input", () => $("#travel-result").replaceChildren());
  }
  function budget(x) {
    const keys = Object.keys(labels).filter((k) => Object.hasOwn(x, k));
    form(
      "Смета поездки",
      (x.start
        ? "<h3>Выезд · " + x.start + "</h3>"
        : "<p>Дата не передана. Календарь накоплений отключён.</p>") +
        "<p>Укажите свой курс для валютных расходов. Для сверки после поездки впишите факт только по выбранным категориям.</p>" +
        keys
          .map(
            (k) =>
              "<h3>" +
              labels[k] +
              " · " +
              (["EUR", "USD"].includes(k)
                ? (hidden ? "••••" : x[k]) +
                  " " +
                  k +
                  "</h3>" +
                  amountField("Курс, ₽ за 1 " + k, "rate" + k, true)
                : rub(x[k] * 100) + "</h3>") +
              amountField("Факт, ₽ · необязательно", "actual" + k),
          )
          .join(""),
      (d) => {
        let total = 0,
          planned = 0,
          actual = 0,
          n = 0,
          report = "";
        for (const k of keys) {
          const plan =
            x[k] *
            (["EUR", "USD"].includes(k) ? money(d["rate" + k], 1000000) : 100);
          total += plan;
          if (d["actual" + k].trim() !== "") {
            const paid = value(d["actual" + k]);
            planned += plan;
            actual += paid;
            n++;
            report += item(
              labels[k],
              "План " +
                rub(plan) +
                " · факт " +
                rub(paid) +
                " · разница " +
                rub(paid - plan),
            );
          } else
            report += item(
              labels[k],
              "План " + rub(plan) + " · факт не указан",
            );
        }
        let html = "<h3>План · " + rub(total) + "</h3>" + report;
        if (n)
          html += item(
            "Сверено категорий · " + n,
            "Факт " +
              rub(actual) +
              " · " +
              (actual > planned ? "перерасход " : "экономия ") +
              rub(Math.abs(actual - planned)),
          );
        if (x.start) {
          const weeks = schedule(total, x.start, data.today);
          html += weeks.length
            ? "<details><summary>Еженедельно с сегодня · " +
              rub(weeks[0].cents) +
              " · взносов " +
              weeks.length +
              "</summary><p>Сумма распределена точно до копейки. Автопереводов нет.</p>" +
              weeks
                .slice(0, 104)
                .map((w) => item(w.date, rub(w.cents)))
                .join("") +
              (weeks.length > 104
                ? "<p>Показаны первые 104 недели из " + weeks.length + ".</p>"
                : "") +
              "</details>"
            : "<p>Срок накоплений уже наступил.</p>";
        }
        return html;
      },
    );
  }
  function reconcile(x) {
    const refund = x.kind === "refund",
      target = (refund ? x.refund : x.company) * 100;
    if(refund&&x.parts){
      const total=x.parts.reduce((n,p)=>n+p.amount*100,0),gap=target-total;
      form("Учебный возврат по услуге № "+x.doc,
        x.parts.map(p=>item("Зачисление № "+p.id,rub(p.amount*100))).join("")+
        item("Корректировка",rub(target))+item("Сумма частей",rub(total))+
        item(gap?"Осталось получить":"Сумма совпадает",rub(gap))+
        "<p>Сопоставлены номера документа из файла Travel. Не является выпиской или подтверждением платежа.</p>",
        ()=>item("Остаток по документу № "+x.doc,rub(gap)));
      return;
    }
    form(
      refund ? "Возврат по услуге" : "Авансовый отчёт",
      (refund
        ? "<p>Корректировка № " +
          x.doc +
          " · " +
          rub(target) +
          "</p>" +
          field(
            "Номер корректировки в подтверждении возврата",
            "doc",
            'required inputmode="numeric" maxlength="10"',
          )
        : (x.services?Object.entries(x.services).map(([key,v])=>item(({hotel:"Гостиница",transport:"Проезд",expo:"Деловые мероприятия"})[key],rub(v*100))).join(""):"")+"<p>Доля компании · " +
          rub(target) +
          ". Укажите только расходы по работе. Личные доплаты не учитываются.</p>") +
        amountField(
          refund
            ? "Получено по этому номеру, ₽"
            : "Деловые расходы по чекам, ₽",
          "actual",
          true,
        ) +
        (refund ? "" : amountField("Выданный аванс, ₽", "advance", true)),
      (d) => {
        if (refund && String(x.doc) !== d.doc.trim())
          throw Error(
            "Номер корректировки не совпадает. Не объединяйте разные услуги.",
          );
        const actual = value(d.actual),
          delta = target - actual;
        if (refund)
          return item(
            delta > 0
              ? "Осталось получить"
              : delta < 0
                ? "Возврат больше корректировки"
                : "Сумма совпадает",
            rub(Math.abs(delta)) + " · сверено вручную по № " + x.doc,
          );
        const balance = Math.min(target, actual) - value(d.advance);
        return (
          item("В пределах одобренного", rub(Math.min(target, actual))) +
          item("Сверх согласованного", rub(Math.max(-delta, 0))) +
          item(
            balance > 0
              ? "Компенсация сотруднику"
              : balance < 0
                ? "Остаток аванса к возврату"
                : "Аванс сходится",
            rub(Math.abs(balance)),
          )
        );
      },
    );
  }
  return { open, read, schedule };
})();
if (typeof module !== "undefined") module.exports = bankTravel;
