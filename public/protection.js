"use strict";
const bankProtection = (() => {
  const actions = {
    stop: "Остановить все переводы",
    request: "Запросить снятие защиты",
    release: "Снять экстренную остановку",
    allow_calls: "Разрешить переводы при звонке",
    protect_calls: "Запретить переводы при звонке",
  };
  const rules = {
    velocity: "Ранняя пауза",
    series: "Порог серии",
    cooldown: "Задержка после смены помощника",
    large: "Первый крупный перевод",
    change: "Крупный перевод при смене помощника",
    pressure: "Сообщение о давлении",
  };
  const control = (action, caption, extra = "") =>
    btn(
      "protectChange",
      caption || actions[action],
      null,
      extra || "secondary",
      action,
    );
  function section() {
    const state = data.protection;
    return `<section class="panel protection">
      <h2>${state.stopped ? "Переводы остановлены" : "Защита переводов"}</h2>
      <p>${
        state.stopped
          ? "Экстренная остановка действует на всех устройствах. Расписания остаются на паузе."
          : state.blocked
            ? "До конца проверочного звонка переводить нельзя."
            : "Можно сразу остановить все исходящие переводы и поставить расписания на паузу."
      }</p>
      ${state.stopped ? "" : control("stop", "", "protect-stop")}
      ${btn("protectOptions", "Управление защитой", "ShieldCheck", "secondary")}
      ${btn("protectTrial", "Сравнить правила антифрода", null, "link")}
    </section>`;
  }
  async function options() {
    const current = await api("protection");
    const ready = current.release_at && current.now >= current.release_at;
    dialog(
      "Защита переводов",
      `<div class="protection">
      <b>${current.stopped ? "Экстренная остановка включена" : "Экстренная остановка выключена"}</b>
      <p>Остановка действует на все сеансы учебного профиля. Входящие, история и счета магазина остаются доступны. Для запуска приостановленных расписаний создайте их заново.</p>
      ${
        current.stopped
          ? `<p>Снять защиту может только владелец после нового входа и задержки в ${current.wait / 60} минут. Автоматического снятия нет.</p>
        ${
          current.release_at
            ? item(
                ready ? "Ожидание завершено" : "Подтверждение станет доступно",
                stamp(current.release_at),
              ) +
              control("stop", "Отозвать запрос на снятие") +
              (ready && !current.in_call
                ? control("release")
                : choose("protectOptions", "Обновить"))
            : current.in_call
              ? ""
              : control("request")
        }`
          : control("stop", "", "protect-stop")
      }
      <b>Проверочные звонки</b>
      <p>Только звонки, отмеченные оператором в приложении. ${current.in_call ? "Идёт проверочный звонок. Снять защиту можно после его окончания." : "Активных звонков нет."}</p>
      ${current.during_call && current.in_call ? "Запрет действует." : control(current.during_call ? "allow_calls" : "protect_calls")}
      ${choose("protectMemo", "Если потеряли телефон")}
      ${choose("protectRehearsal", "Пробная тревога")}
      ${data.roles.includes("ops") ? choose("protectOpinion", "Независимая оценка") : ""}
      </div>`,
    );
    modal.querySelector(".protection").dataset.version = String(
      current.version,
    );
  }
  function exercise(staged = "start") {
    const stage = {
      start: [
        "Собеседник требует немедленного перевода.",
        "Остановить учебный перевод",
        "halt",
      ],
      halt: [
        "Все исходящие остановлены. Запросите снятие только после независимой проверки.",
        "Просьба проверена, запросить снятие",
        "wait",
      ],
      wait: [
        "Действует 15-минутная задержка. Защита останется включённой до подтверждения.",
        "Пропустить ожидание в тренажёре",
        "ready",
      ],
      ready: [
        "Период ожидания завершён. Снова убедитесь, что на вас не давят.",
        "Подтвердить снятие в тренажёре",
        "done",
      ],
      done: [
        "Упражнение завершено. В обычном режиме проверьте приостановленные расписания отдельно.",
        "Начать заново",
        "start",
      ],
    }[staged];
    dialog(
      "Пробная тревога",
      `<p>Тренажёр без изменений настроек.</p>
      <strong>${stage[0]}</strong>${choose("protectRehearsal", stage[1], stage[2])}
      ${["wait", "ready"].includes(staged) ? choose("protectRehearsal", "Отменить снятие", "halt") : ""}`,
    );
  }
  function trial() {
    dialog(
      "Сравнение правил",
      "<p>Учебные переводы. Порог серии 70 000 ₽. Сравните действующее правило ранней паузы с другим порогом без изменения защиты.</p>" +
        field(
          "Новый порог ранней паузы, % от порога серии",
          "percent",
          'required type="number" min="60" max="100"',
          80,
        ) +
        field(
          "Условные потери за пропуск, ₽",
          "miss_cost",
          'required type="number" min="0" max="1000000"',
          1000,
        ) +
        field(
          "Минута лишнего ожидания, ₽",
          "minute_cost",
          'required type="number" min="0" max="100000"',
          20,
        ) +
        selectBox("Первое правило", "first", rules, "velocity") +
        selectBox("Второе правило", "second", rules, "series"),
      "Проверить оба периода",
      async (d) => {
        const form = modal.querySelector("form");
        const result = await api("protection/trial", {
          ...d,
          percent: Number(d.percent),
          miss_cost: Number(d.miss_cost),
          minute_cost: Number(d.minute_cost),
        });
        if (!form.isConnected || !modal.open) return;
        const rate = (n, all) =>
          all
            ? `${n} из ${all} (${((100 * n) / all).toFixed(1).replace(".", ",")}%)`
            : "Нет примеров";
        const column = (x, base) => `<div class="prot-score">
          <b>${base ? "Текущее" : "Пробное"} · ${x.percent}%</b>
          <p>Пропуски · ${rate(x.missed, x.risky)}<br>Ложные паузы · ${rate(x.false_alarm, x.known - x.risky)}<br>Лишнее ожидание · ${x.seconds} с<br>Оба правила · ${x.overlap}</p>
          <small>Точность без истории · ${rate(...x.accuracy.new)}<br>С историей · ${rate(...x.accuracy.returning)}</small>
          <b>Потери · ${rub(x.cost * 100, true)}</b>
          </div>`;
        dialog(
          "Два учебных периода",
          `<p>${esc(result.version)} · ${rules[d.first]} и ${rules[d.second]}. По ${d.miss_cost} ₽ за пропуск и ${d.minute_cost} ₽ за минуту ложной паузы.</p>
          ${result.reports
            .map(
              (
                r,
                i,
              ) => `<section><h3>${i ? "Поздний период" : "Начальный период"}</h3>
          <p>Размечено · ${r.base.known}. Без оценки · ${r.base.unresolved}. Неразобранные примеры входят только в подсчёт пересечений и смены решения.</p>
          <div class="prot-grid">${column(r.base, true) + column(r.candidate, false)}</div>
          <p>Смена решения по примерам · ${r.changed.join(", ") || "нет"}</p></section>`,
            )
            .join("")}
          <small>Малая синтетическая выборка. Проверка не меняет правила переводов.</small>${choose("protectTrial", "Другой сценарий")}`,
        );
      },
    );
  }
  async function act(action, id, button) {
    if (action === "protectOptions") return options();
    if (action === "protectTrial") return trial();
    if (action === "protectRehearsal") return exercise(id || undefined);
    if (action === "protectMemo")
      return dialog(
        "Если потеряли телефон",
        `<section id="prot-memo"><h3>Потерян телефон</h3>
      <ol><li>С другого доверенного устройства остановите переводы и заморозьте демо-карту.</li>
      <li>В разделе безопасности завершите чужие сеансы. Отдельно отзовите доступ в Mango ID, если им пользовались.</li>
      <li>Свяжитесь со своим оператором для блокировки SIM-карты. Заблокируйте потерянное устройство штатным сервисом.</li>
      <li>Для защиты настоящих счетов обратитесь в свой банк по официальному номеру. Не сообщайте коды или пароли.</li></ol>
      <small>Mango Bank · Учебная памятка</small></section>${choose("protectPrint", "Напечатать памятку")}`,
      );
    if (action === "protectPrint") return window.print();
    if (action === "protectOpinion")
      return dialog(
        "Независимая оценка",
        "<p>Учебный случай. Знакомый получатель просит вторую выплату за минуту. Ранее таких серий не было. Выберите решение до просмотра ответов коллег. Его нельзя исправить.</p>" +
          selectBox(
            "Что делать?",
            "decision",
            { pause: "Приостановить", pass: "Пропустить" },
            "pause",
          ),
        "Зафиксировать оценку",
        async (d) => {
          const x = await api("protection/opinion", d);
          dialog(
            "Оценка записана",
            item(
              "За паузу",
              x.paused + " из " + (x.others + 1) + " с учётом вашего ответа. " + (x.first?"Первое решение — "+(x.first==="pause"?"приостановить":"пропустить"):"Первое заключение записано."),
            ),
          );
        },
      );
    if (action === "protectFeedback" || action === "protectAppeal") {
      const pressure = action === "protectFeedback";
      return dialog(
        "Сообщение о переводе",
        `<p>${pressure ? "Заявить о давлении при уже выполненном переводе" : "Оспорить ошибочную паузу"}? В поддержку уйдут вид обращения и сумма. Это не отменяет операцию и не снимает защиту.</p>`,
        "Отправить в учебную поддержку",
        async () => {
          const x = await api("protection/feedback", {
            reference: id,
            kind: pressure ? "pressure" : "false_hold",
          });
          dialog(
            "Обращение № " + x.ticket,
            choose("thread", "Посмотреть обращение", x.ticket),
          );
        },
      );
    }
    if (action === "protectChange") {
      const version = Number(
        button.closest(".protection")?.dataset.version ??
          data.protection.version,
      );
      const x = await api("protection", { action: id, version });
      data.protection = x;
      if (id === "stop")
        return changed("Переводы остановлены на всех устройствах");
      await load("", true);
      return options();
    }
  }
  return { act, section };
})();

// The demo ledger accepts 0.01–1 000 000 RUB, in integer kopecks.
function transferInWords(amount) {
  const one = [
    "",
    "один",
    "два",
    "три",
    "четыре",
    "пять",
    "шесть",
    "семь",
    "восемь",
    "девять",
  ];
  const teens = [
    "десять",
    "одиннадцать",
    "двенадцать",
    "тринадцать",
    "четырнадцать",
    "пятнадцать",
    "шестнадцать",
    "семнадцать",
    "восемнадцать",
    "девятнадцать",
  ];
  const tens = [
    "",
    "",
    "двадцать",
    "тридцать",
    "сорок",
    "пятьдесят",
    "шестьдесят",
    "семьдесят",
    "восемьдесят",
    "девяносто",
  ];
  const hundreds = [
    "",
    "сто",
    "двести",
    "триста",
    "четыреста",
    "пятьсот",
    "шестьсот",
    "семьсот",
    "восемьсот",
    "девятьсот",
  ];
  const inflect = (n, a, b, c) =>
    n % 100 >= 11 && n % 100 <= 14
      ? c
      : n % 10 === 1
        ? a
        : n % 10 >= 2 && n % 10 <= 4
          ? b
          : c;
  const triad = (n, fem = false) => {
    const single = n % 10,
      rest = n % 100;
    return [
      hundreds[Math.floor(n / 100)],
      tens[Math.floor(rest / 10)],
      rest >= 10 && rest < 20
        ? teens[single]
        : fem && single === 1
          ? "одна"
          : fem && single === 2
            ? "две"
            : one[single],
    ]
      .filter(Boolean)
      .join(" ");
  };
  if (!Number.isSafeInteger(amount) || amount < 1 || amount > 100000000)
    throw Error("Недопустимая сумма");
  const rubles = Math.floor(amount / 100),
    thousands = Math.floor(rubles / 1000),
    kopecks = amount % 100;
  return [
    rubles === 1000000
      ? "один миллион"
      : thousands
        ? triad(thousands, true) +
          " " +
          inflect(thousands, "тысяча", "тысячи", "тысяч")
        : "",
    rubles ? triad(rubles % 1000) : "ноль",
    inflect(rubles, "рубль", "рубля", "рублей"),
    kopecks ? triad(kopecks, true) : "ноль",
    inflect(kopecks, "копейка", "копейки", "копеек"),
  ]
    .filter(Boolean)
    .join(" ");
}
