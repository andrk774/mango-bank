"use strict";
// A single-browser exercise for preparing an expense report. Never mutates an account.
const missionLab = (() => {
  const sessions = new Map();
  const heads = { hotel: "Проживание", road: "Дорога", event: "Конференция" };
  const modes = {
    covered: "Подтверждено компанией",
    claim: "Личные средства · заявлено",
    reserved: "Разрешено, чек ожидается",
    late: "После закрытия · проверить",
    paid: "Учебное возмещение отмечено",
  };
  const dayMs = 86400000;
  const stampOf = (d) => {
    if (!/^20\d\d-\d\d-\d\d$/.test(d) || !Number.isFinite(Date.parse(d)))
      throw Error("Укажите дату с 2000 по 2099 год");
    return Date.parse(d);
  };
  const label = (d) => new Date(d).toISOString().slice(0, 10);
  const amountOf = (v) =>
    /^0([,.]0{1,2})?$/.test(v) ? 0 : money(v, 1000000000);
  const decimal = (l, k, v) =>
    field(l, k, 'required inputmode="decimal" maxlength="11"', v);
  const note =
    "<small>Индивидуальный практикум. Работайте с условными именами и суммами. Решения и отметки в этой вкладке не меняют счета. После обновления данные исчезнут.</small>";
  function days(s, end = s.end) {
    const first = stampOf(s.start),
      last = stampOf(end);
    if (last < first || last - first > 90 * dayMs)
      throw Error("Поездка от одного до 91 дня");
    return Array.from({ length: 1 + (last - first) / dayMs }, (_, i) =>
      label(first + i * dayMs),
    );
  }
  function limits(s, end = s.end) {
    const calendar = days(s, end);
    return calendar.map((d, i) => ({
      day: d,
      type: s.vacation.has(d)
        ? "Отпуск"
        : !i || i === calendar.length - 1
          ? "В пути"
          : "Полный день",
      value: s.vacation.has(d)
        ? 0
        : !i || i === calendar.length - 1
          ? s.travel
          : s.full,
    }));
  }
  const sum = (xs) => xs.reduce((n, x) => n + x, 0);
  const perDiem = (s, end = s.end) => sum(limits(s, end).map((d) => d.value));
  function mileage(raw, rate) {
    const parts = raw.split("+").map((v) => v.trim());
    if (
      parts.length > 30 ||
      parts.some((k) => !/^\d{1,5}$/.test(k) || +k === 0)
    )
      throw Error("Укажите до 30 участков в целых километрах через +");
    const km = sum(parts.map(Number));
    return { km, total: km * rate };
  }
  function start() {
    dialog(
      "План командировки",
      note +
        field("Отъезд", "start", 'type="date" required', data.today) +
        field(
          "Возвращение",
          "end",
          'type="date" required',
          label(stampOf(data.today) + 4 * dayMs),
        ) +
        field(
          "Условные имена через запятую",
          "people",
          'required maxlength="130"',
          "А, Б",
        ) +
        decimal("Суточные за полный день, ₽", "full", "1000") +
        decimal("Суточные в пути, ₽", "travel", "500") +
        Object.entries(heads)
          .map(([k, t]) => decimal(t + " на группу, ₽", k, "20000"))
          .join(""),
      "Сформировать смету",
      (d) => {
        const people = d.people.split(",").map((x) => x.trim());
        if (
          new Set(people).size !== people.length ||
          people.length > 12 ||
          people.some((n) => !n || n.length > 16)
        )
          throw Error("От 1 до 12 разных имён длиной до 16 символов");
        const s = {
          people,
          start: d.start,
          end: d.end,
          full: amountOf(d.full),
          travel: amountOf(d.travel),
          plan: Object.fromEntries(
            Object.keys(heads).map((k) => [k, amountOf(d[k])]),
          ),
          rows: [],
          vacation: new Set(),
          closed: false,
        };
        days(s);
        sessions.set(data.user.name, s);
        report(s);
      },
    );
  }
  function report(s) {
    const base = perDiem(s),
      expense = sum(s.rows.map((r) => r.total)),
      plan = sum(Object.values(s.plan));
    const missing = s.rows.filter((r) => !r.proof);
    const buttons = s.closed
      ? ""
      : choose("missionAdd", "Добавить расход") +
        choose("missionCalendar", "Дни и суточные") +
        choose("missionExtend", "Продлить поездку") +
        choose("missionClose", "Сдать учебный отчёт");
    dialog(
      "Авансовый отчёт",
      note +
        item(
          s.start + " — " + s.end,
          s.closed ? "Закрыт · новые расходы недоступны" : "Черновик",
        ) +
        buttons +
        item("Суточные на группу", rub(base * s.people.length)) +
        item(
          "Остаток сметы без суточных",
          rub(plan - expense) + " · включая резерв",
        ) +
        s.people
          .map((name, i) =>
            item(
              name,
              "Расходы " +
                rub(
                  sum(s.rows.filter((r) => r.person === i).map((r) => r.total)),
                ) +
                " · суточные " +
                rub(base),
            ),
          )
          .join("") +
        "<h3>Отклонения по статьям</h3>" +
        Object.entries(heads)
          .map(([k, title]) => {
            const spent = sum(
              s.rows.filter((r) => r.head === k).map((r) => r.total),
            );
            return item(
              title,
              "План " +
                rub(s.plan[k]) +
                " · занято " +
                rub(spent) +
                " · отклонение " +
                rub(spent - s.plan[k]),
            );
          })
          .join("") +
        "<h3>Подтверждения</h3>" +
        (missing.length
          ? "<p>Нужно объяснить или приложить чек · " + missing.length + "</p>"
          : "<p>Нет покупок без пояснения или отметки о чеке.</p>") +
        s.rows
          .map((r, i) =>
            item(
              i +
                1 +
                ". " +
                s.people[r.person] +
                " · " +
                heads[r.head] +
                " · " +
                rub(r.total),
              modes[r.type] +
                " · отдел А " +
                rub(r.a) +
                " · Б " +
                rub(r.b) +
                " · " +
                (r.proof || "Нужна причина"),
              (!r.proof ? choose("missionProof", "Пояснить", i) : "") +
                (r.type === "reserved"
                  ? choose("missionReceive", "Получен чек", i)
                  : "") +
                (r.type === "claim" && r.proof
                  ? choose("missionPaid", "Отметить возмещение", i)
                  : ""),
            ),
          )
          .join("") +
        choose("missionReset", "Новая поездка"),
    );
  }
  function add(s) {
    dialog(
      "Расход",
      selectBox("Участник", "person", s.people) +
        selectBox("Статья", "head", heads) +
        selectBox("Источник", "type", {
          covered: modes.covered,
          claim: modes.claim,
          reserved: modes.reserved,
        }) +
        decimal("Сумма покупки, ₽", "total", "1000") +
        decimal("Отдел А, ₽", "a", "1000") +
        decimal("Отдел Б, ₽", "b", "0") +
        selectBox("Подтверждение", "proof", {
          "": "Ещё нет",
          check: "Чек отмечен",
        }) +
        choose("mission", "Вернуться"),
      "Сохранить строку",
      (d) => {
        const total = money(d.total, 1000000000),
          a = amountOf(d.a),
          b = amountOf(d.b);
        if (a + b !== total)
          throw Error("Сумма долей должна совпасть с покупкой");
        if (s.rows.length >= 100) throw Error("До 100 строк");
        if (s.closed) throw Error("Поездка закрыта");
        s.rows.push({
          total,
          a,
          b,
          person: +d.person,
          type: d.type,
          head: d.head,
          proof: d.type !== "reserved" && d.proof ? "Чек отмечен" : "",
        });
        report(s);
      },
    );
  }
  function calendar(s) {
    dialog(
      "Календарь поездки",
      "<p>Отметьте отпускные дни. Единая сетка для всей группы. Дни отъезда и возвращения считаются дорогой.</p>" +
        limits(s)
          .map(
            (d) =>
              '<label class="guard-pressure"><input type="checkbox" name="' +
              d.day +
              '" ' +
              (s.vacation.has(d.day) ? "checked" : "") +
              ">" +
              d.day +
              " · " +
              d.type +
              " · " +
              rub(d.value) +
              "</label>",
          )
          .join("") +
        field(
          "Километры по участкам, например 70+15+43",
          "distance",
          'inputmode="text" maxlength="180"',
        ) +
        decimal("Компенсация за км, ₽", "rate", "7") +
        '<output id="km-value"></output>' +
        "<small>Расчёт проезда справочный. Если требуется, внесите итог отдельным расходом.</small>",
      "Применить календарь",
      (d) => {
        if (d.distance) mileage(d.distance, amountOf(d.rate));
        s.vacation = new Set(days(s).filter((k) => d[k]));
        report(s);
      },
    );
    const f = $("#action");
    f.oninput = () => {
      const out = $("#km-value");
      if (!f.elements.distance.value) {
        out.textContent = "";
        return;
      }
      try {
        const z = mileage(
          f.elements.distance.value,
          amountOf(f.elements.rate.value),
        );
        out.textContent = z.km + " км · " + rub(z.total);
      } catch (e) {
        out.textContent = e.message;
      }
    };
  }
  function act(a, id) {
    const s = sessions.get(data.user.name),
      r = s?.rows[+id];
    if (!s) return start();
    if (a === "mission") return report(s);
    if (a === "missionReset")
      return dialog(
        "Удалить локальный отчёт?",
        "<p>Отчёт текущего учебного профиля в этой вкладке будет удалён.</p>" +
          choose("mission", "Назад"),
        "Удалить",
        () => {
          sessions.delete(data.user.name);
          start();
        },
      );
    if (a === "missionProof" && r && !r.proof)
      return dialog(
        "Пояснить расход",
        field(
          "Причина отсутствия чека",
          "reason",
          'required maxlength="100" minlength="3"',
        ) + choose("mission", "Назад"),
        "Сохранить",
        (d) => {
          if (d.reason.trim().length < 3) throw Error("Добавьте пояснение");
          r.proof = d.reason.trim();
          report(s);
        },
      );
    if (a === "missionReceive" && r?.type === "reserved") {
      r.type = s.closed ? "late" : "covered";
      r.proof = "Чек отмечен";
      return report(s);
    }
    if (a === "missionPaid" && r?.type === "claim" && r.proof) {
      r.type = "paid";
      return report(s);
    }
    if (s.closed) return;
    if (a === "missionAdd") return add(s);
    if (a === "missionCalendar") return calendar(s);
    if (a === "missionExtend")
      return dialog(
        "Новый обратный выезд",
        field("Позже " + s.end, "day", 'type="date" required') +
          choose("mission", "Назад"),
        "Сверить лимиты",
        (d) => {
          if (d.day <= s.end) throw Error("Нужна более поздняя дата");
          const next = perDiem(s, d.day),
            delta = (next - perDiem(s)) * s.people.length;
          dialog(
            "Повторное согласование",
            item(
              "Изменение суточных группы",
              rub(delta) + " · новый итог " + rub(next * s.people.length),
            ) +
              "<small>Учебный сценарий. Согласование проводит участник в роли руководителя.</small>" +
              choose("mission", "Отказаться"),
            "Согласовать продление",
            () => {
              s.end = d.day;
              report(s);
            },
          );
        },
      );
    if (a === "missionClose") {
      if (s.rows.some((x) => !x.proof && x.type !== "reserved"))
        throw Error("Остались покупки без подтверждения");
      return dialog(
        "Закрыть поездку?",
        "<p>Разрешённые ранее расходы дождутся чека. Добавить новые будет нельзя.</p>" +
          choose("mission", "Назад"),
        "Сдать",
        () => {
          s.closed = true;
          report(s);
        },
      );
    }
  }
  return { act, mileage, limits };
})();
