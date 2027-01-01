"use strict";

window.compareControl = async function compareControl(root) {
  const apiCall = (path = "", body) => api("compare/control" + path, body);
  const box = document.createElement("section");
  box.className = "mco mcc";
  root.replaceChildren(box);

  const stamp = (time) =>
    time
      ? new Date(time * 1000).toLocaleString("ru-RU", {
          timeZone: "UTC",
          dateStyle: "short",
          timeStyle: "short",
        })
      : "нет событий";
  const fmt = (n) =>
    Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 2 });
  const percent = (n) => fmt(n * 100) + "%";
  const amount = (n) => (n === null ? "нет данных" : rub(n));
  const stat = (l, v) => `<div><small>${esc(l)}</small><b>${esc(v)}</b></div>`;
  const stats = (arr) =>
    `<div class="mco-metrics">${arr.map(([k, v]) => stat(k, v)).join("")}</div>`;
  const tag = (text, ok) =>
    `<span class="mco-tag ${ok ? "mco-ok" : "mcc-warn"}">${esc(text)}</span>`;
  const input = (title, k, v, min, max, step = "0.01") =>
    `<label>${esc(title)}<input type="number" step="${step}" required min="${min}" max="${max}" name="${k}" value="${esc(v)}"></label>`;
  const option = (value, text) =>
    `<option value="${esc(value)}">${esc(text)}</option>`;
  const submit = (name, text, body) =>
    `<form data-control="${name}">${body}<div class="actions"><button type="submit" class="primary">${esc(text)}</button></div><div role="alert"></div></form>`;
  const check = (text) =>
    `<label class="mco-check"><input type="checkbox" required name="approved">${esc(text)}</label>`;
  const decision = {
    pass: "Разрешить",
    pause: "Приостановить",
    escalate: "Передать на проверку",
  };
  const tabs = {
    reports: "Источники",
    loss: "Портфель",
    tariff: "Тарифы",
    plans: "Привлечение",
    risk: "Антифрод",
    assistant: "Mango AI",
  };
  let state,
    tab = "reports",
    pending = false;
  const panel = (title, desc, body) =>
    `<article class="mco-card"><h3>${title}</h3><p>${desc}</p>${body}</article>`;

  function reportPanel() {
    const q = state.quality;
    const pulse = q.stale
      ? q.pulse
        ? "Нет сигнала от фоновой службы более 3 минут или часы расходятся"
        : "Нет контрольного сигнала от фоновой службы"
      : "Фоновая служба отвечает";
    return `<div class="mcc-hero"><div><small>Качество данных · UTC</small><h2>Источники отчётов</h2><span>${esc(pulse)} · ${stamp(q.pulse)}</span></div>
      <button type="button" class="secondary" data-mcc-refresh>Сверить заново</button></div>
      <div class="mcc-grid">${q.reports
        .map(
          (row) => `<article class="mco-card">
        <small>${esc(row.owner)}</small><h3>${esc(row.title)}</h3>
        ${stats([
          ["Записей", row.count],
          ["Расхождений", row.issues],
        ])}
        <div class="mco-row">${tag(row.status, row.status === "Сверено")}</div>
        ${row.last ? "<small>Последнее событие · " + stamp(row.last) + "</small>" : ""}
      </article>`,
        )
        .join(
          "",
        )}</div><details class="mco-card"><summary>Эксперимент A/B · качество сравнения</summary>
      ${submit("experiment","Сверить группы",input("Период для ответа, дней","horizon",7,1,90,"1")+
          input("Доля A, %","share_a",50,0,100)+input("Полезный рост, п. п.","goal",2,0,100)+input("Предел отказов, %","max_refusal",20,0,100))}
      <div data-experiment aria-live="polite"></div></details><p>Отчёты строятся из локальной базы. Контрольный сигнал проверяет работу службы отдельно от числа бизнес-событий.</p>`;
  }
  function lossPanel() {
    const groups = [
      [1000000, 4, 35],
      [500000, 7, 60],
    ];
    return panel(
      "Ожидаемые потери",
      "Измените предположения для двух вымышленных групп на год. EAD — сумма под риском, PD — вероятность дефолта, LGD — невозврат при дефолте.",
      submit(
        "loss",
        "Рассчитать потери",
        groups
          .map(
            ([exposure, pd, lgd], i) =>
              `<div><b>Группа ${i + 1}</b><div class="mcc-inputs">${input("Под риском, ₽", "ead" + i, exposure, 1, 10000000000)}
         ${input("PD, %", "pd" + i, pd, 0, 100)}${input("LGD, %", "lgd" + i, lgd, 0, 100)}</div></div>`,
          )
          .join(""),
      ) + '<div data-loss-result aria-live="polite"></div>',
    );
  }
  const terms = [
    ["loan", "Кредит, % в год"],
    ["extra", "Страховка, %"],
    ["deposit", "Вклад, % в год"],
    ["fee", "Эквайринг, %"],
    ["fixed", "Абонплата, ₽ в месяц"],
  ];
  function tariffPanel() {
    const options = Object.entries(state.providers)
      .map(([k, v]) => option(k, v))
      .join("");
    return panel(
      "Редактор учебных тарифов",
      `Стенд № ${state.revision} · База ${esc(state.base)}. Сравниваем на сроке 12 месяцев с суммой или месячным оборотом 100 000 ₽. Такая публикация меняет только стенд кураторов. Условия в клиентских расчётах сохраняются.`,
      submit(
        "preview",
        "Показать разницу",
        `<label>Поставщик<select name="provider">${options}</select></label><div class="mcc-inputs" data-terms></div>`,
      ) + '<div data-preview aria-live="polite"></div>',
    );
  }
  function setTerms() {
    const key = box.querySelector("[name=provider]").value;
    box.querySelector("[data-terms]").innerHTML = terms
      .map(([k, title], i) =>
        input(title, k, state.rates[key][i] / 100, 0, i === 4 ? 1000000 : 100),
      )
      .join("");
  }
  function preview(d) {
    const diff = terms
      .map(([, caption], i) => {
        if (d.previous[i] === d.rates[i]) return "";
        const format = (value) =>
          i === 4 ? amount(value) : fmt(value / 100) + "%";
        return `<p>${caption} · ${format(d.previous[i])} → ${format(d.rates[i])}</p>`;
      })
      .join("");
    return `<div class="mcc-result"><h3>${esc(state.providers[d.provider])} · Изменения</h3>${diff}
      ${d.examples
        .map(
          (item) => `<div class="mcc-line"><b>${esc(item.label)}</b>
       <span>${amount(item.before)} → ${amount(item.after)} (${item.diff > 0 ? "+" : ""}${amount(item.diff)})</span></div>`,
        )
        .join("")}
      ${submit("publish", "Опубликовать на стенде", `<input type="hidden" name="ref" value="${esc(d.ref)}">` + check("Проверил изменения и подтверждаю тестовую версию. Предпросмотр действует 10 минут."))}</div>`;
  }
  function plansPanel() {
    const m = state.month;
    const choices = state.campaigns
      .map((c) =>
        option(c.code, c.title + " · " + c.code + " · " + amount(c.cost)),
      )
      .join("");
    return (
      panel(
        "План привлечения",
        `Период до конца ${esc(m)} по UTC. В расчёт входят весь бюджет кампании и новые пользователи от запуска до конца указанного месяца. Для текущего месяца факт показан на сегодня.`,
        choices
          ? submit(
              "plan",
              "Утвердить план",
              `<label>Действующая кампания<select name="code">${choices}</select></label>
        ${input("Цель нарастающим итогом, человек", "target", 25, 1, 10000000, 1)}
        ${check("Подтверждаю цель. Ранее утверждённые версии останутся в истории.")}`,
            )
          : "<p>Добавьте первую действующую кампанию в разделе «Партнёры и контроль».</p>",
      ) +
      (state.plans.length
        ? panel(
            "История планов",
            "Последние 100 решений. Стоимость привлечения равна бюджету, делённому на число новых пользователей.",
            state.plans
              .map(
                (row) => `<div class="mcc-result">
      <div class="mco-row"><h3>${esc(row.title)} · ${row.month}</h3>${tag(row.latest ? "Последняя версия" : "Заменена", row.latest)}</div>
      <small>${esc(row.code)} · Утверждено ${stamp(row.at)} UTC · № ${row.id}</small>
      ${stats([
        ["Бюджет", amount(row.cost)],
        ["Клиенты, план / факт", row.target + " / " + row.acquired],
        ["Стоимость по плану", amount(row.planned)],
        [
          "Фактическая",
          row.actual === null ? "Нет привлечённых" : amount(row.actual),
        ],
      ])}
      </div>`,
              )
              .join(""),
          )
        : "")
    );
  }
  function riskPanel() {
    const compareRules = state.rules
      .map((r, i) =>
        panel(
          i ? "Кандидат" : "Действующая логика",
          esc(r.version) + " · " + r.count + " учебных случаев",
          stats([
            ["Порог серии", amount(r.threshold)],
            ["Лишние задержки", r.fp],
            ["Пропущено случаев", r.fn],
            ["Сумма пропусков", amount(r.missed)],
          ]),
        ),
      )
      .join("");
    return (
      panel(
        "Проверка правила",
        "На одинаковых размеченных случаях сравниваем изменение минутного порога. Настройки защиты и операции клиентов сохраняются без изменений.",
        submit(
          "policy",
          "Сопоставить правила",
          input(
            "Порог кандидата, ₽",
            "threshold",
            state.rules[1].threshold / 100,
            1,
            1000000,
          ),
        ),
      ) +
      `<div class="mcc-grid">${compareRules}</div>` +
      panel(
        "Решение по учебному случаю",
        "Каждая проверка добавляет отдельную запись с версией правила и сроком возврата к делу.",
        submit(
          "review",
          "Сохранить решение",
          `<label>Случай<select name="sample">${state.cases.map((c) => option(c.id, c.label + " · " + amount(c.amount))).join("")}</select></label>
         <div class="mcc-inputs"><label>Правило<select name="policy">${state.rules.map((r, i) => option(i, (i ? "Кандидат" : "Действующее") + " · " + amount(r.threshold))).join("")}</select></label>
         <label>Решение<select name="decision">${Object.entries(decision)
           .map(([k, v]) => option(k, v))
           .join("")}</select></label>
         ${input("Повторить через, дней", "days", 7, 1, 90, 1)}</div>`,
        ),
      ) +
      (state.reviews.length
        ? panel(
            "Проверки",
            "Последние 100 решений. Все даты указаны по UTC.",
            state.reviews
              .map(
                (
                  d,
                ) => `<div class="mcc-line"><div><b>№ ${d.id} · ${esc(d.label)}</b><p>${decision[d.decision]} · ${stamp(d.at)}</p>
        <small>${esc(d.rule)} · ${amount(d.threshold)}</small></div>
        ${tag(d.latest ? (d.due <= state.now ? "Срок наступил · " : "Повторить · ") + stamp(d.due) : "Заменено · план " + stamp(d.due), d.latest && d.due > state.now)}</div>`,
              )
              .join(""),
          )
        : "")
    );
  }
  function aiPanel() {
    const intro = panel(
      "Проверка локального помощника",
      "Восемь одинаковых контрольных вопросов на вымышленных суммах. Сравниваем предыдущий разбор вопросов с новой функцией расчёта тарифов. Личный журнал и внешние сервисы не используются.",
      submit("benchmark", "Запустить проверку", ""),
    );
    const [run, ...history] = state.benchmarks;
    if (!run) return intro;
    const reports = run.reports
      .map((r) =>
        panel(
          esc(r.version),
          stamp(run.at) +
            " UTC · " +
            esc(run.fixtures) +
            " · " +
            esc(run.tariff),
          stats([
            ["Верных ответов", r.correct + " из " + r.tests.length],
            ["Точность", percent(r.accuracy)],
            ["Доля ошибок", percent(r.errors)],
            ["Медиана", fmt(r.median_us) + " мкс"],
            ["95-й процентиль", fmt(r.p95_us) + " мкс"],
          ]) +
            `<details><summary>Все вопросы и расхождения</summary>${r.tests
              .map(
                (t) => `<div class="mcc-result">
      <div class="mco-row"><b>${esc(t.q)}</b>${tag(t.passed ? "Верно" : "Ошибка", t.passed)}</div>
      <p>Эталон · ${esc(t.expected.title)} · ${fmt(t.expected.rate / 100)}% · ${t.expected.months} мес. · ${amount(t.expected.total)}</p>
      <small>${t.delta === null ? "Помощник не выдал расчёт" : `Ответ · ${esc(t.actual.title)} · ${fmt(t.actual.rate / 100)}% · ${esc(t.actual.months)} мес. · ${amount(t.actual.total)} · Отклонение ${amount(t.delta)}`}</small></div>`,
              )
              .join("")}</details>`,
        ),
      )
      .join("");
    return (
      intro +
      `<div class="mcc-grid">${reports}</div><p>Время разбора измеряется на сервере. При восьми вопросах 95-й процентиль совпадает с максимумом. Небольшой набор проверяет только учебные тарифы.</p>` +
      (history.length
        ? panel(
            "Предыдущие проверки",
            "Хранятся последние 20 прогонов с текущим.",
            history
              .map(
                (
                  r,
                ) => `<div class="mcc-result"><b>№ ${r.id} · ${stamp(r.at)} UTC</b>
      ${r.reports.map((v) => `<p>${esc(v.version)} · Точность ${percent(v.accuracy)} · медиана ${fmt(v.median_us)} мкс · p95 ${fmt(v.p95_us)} мкс</p>`).join("")}</div>`,
              )
              .join(""),
          )
        : "")
    );
  }

  function render() {
    const current = {
      reports: reportPanel,
      loss: lossPanel,
      tariff: tariffPanel,
      plans: plansPanel,
      risk: riskPanel,
      assistant: aiPanel,
    };
    box.innerHTML = `<div class="mcc-tabs actions" aria-label="Разбор и прогнозы">
       ${Object.entries(tabs)
         .map(
           ([k, label]) =>
             `<button type="button" data-section="${k}" aria-pressed="${k === tab}">${label}</button>`,
         )
         .join("")}
       </div><div role="status" class="mcc-status"></div>${current[tab]()}`;
    if (tab === "tariff") setTerms();
  }
  async function load(keepRule = false) {
    const rules = keepRule ? state.rules : null;
    const next = await apiCall();
    if (rules && rules[1].threshold !== next.rules[1].threshold)
      next.rules = await apiCall("/policy", { threshold: rules[1].threshold });
    if (!box.isConnected) return;
    state = next;
    render();
  }
  function fail(err, f) {
    if (!box.isConnected) return;
    if ([401, 403, 428].includes(err.status)) box.textContent = err.message;
    else
      (
        f?.querySelector("[role=alert]") || box.querySelector(".mcc-status")
      ).textContent = err.message;
  }
  box.addEventListener("click", async (e) => {
    if (pending) return;
    const b = e.target.closest("button");
    if (b?.dataset.section) {
      tab = b.dataset.section;
      render();
    } else if (b?.hasAttribute("data-mcc-refresh")) {
      pending = true;
      try {
        await load();
      } catch (err) {
        fail(err);
      } finally {
        pending = false;
      }
    }
  });
  box.addEventListener("input", (e) => {
    const f = e.target.closest("form");
    if (!f) return;
    if (f.dataset.control === "policy") {
      const changed =
        Math.round(Number(f.elements.threshold.value) * 100) !==
        state.rules[1].threshold;
      box.querySelector("[data-control=review] button").disabled = changed;
      box.querySelector(".mcc-status").textContent = changed
        ? "Порог изменился. Сопоставьте правила перед сохранением решения."
        : "";
    }
    if (f.dataset.control === "preview")
      box.querySelector("[data-preview]").replaceChildren();
    if (f.dataset.control === "loss")
      box.querySelector("[data-loss-result]").replaceChildren();
    if (f.dataset.control === "plan" && e.target.name !== "approved")
      f.elements.approved.checked = false;
  });
  box.addEventListener("change", (e) => {
    if (e.target.name === "provider") setTerms();
  });
  box.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    if (pending) return;
    const action = f.dataset.control;
    const v = Object.fromEntries(new FormData(f));
    const cents = (key) => Math.round(Number(v[key]) * 100);
    const fields = Array.from(f.elements);
    f.querySelector("[role=alert]").textContent = "";
    box.querySelector(".mcc-status").textContent = "";
    fields.forEach((field) => (field.disabled = true));
    pending = true;
    try {
      let payload = {};
      if(action==="experiment"){
        const r=await apiCall("/experiment",{horizon:+v.horizon,share_a:cents("share_a"),goal:cents("goal"),max_refusal:cents("max_refusal")});
        if(!f.isConnected)return;
        const summary=r.groups.map(g=>g.n?`<p>Группа ${esc(g.variant)} · n=${g.n} · выбор ${percent(g.conversion.rate)} · 95% ДИ ${percent(g.conversion.low)}–${percent(g.conversion.high)} · отказы ${percent(g.refusal.rate)} · при равных долях продуктов ${g.adjusted===null?"нет пересечения":percent(g.adjusted)}</p>`:"<p>Нет завершённых наблюдений для "+esc(g.variant)+"</p>");
        box.querySelector("[data-experiment]").innerHTML=summary.join("")+
          "<p>"+(r.imbalance?"Проверьте доли групп. ":"")+"Смешанных профилей "+r.mixed+" · нарушен порядок "+(r.excluded.order||0)+" · срок не истёк "+(r.excluded.waiting||0)+"</p>"+
          "<p>"+(r.gain===null?"Недостаточно данных":r.meets_goal?"Цель роста достигнута":"Рост ниже цели")+(r.review?" · пересмотрите вывод из-за отказов":"")+"</p>"+
          r.segments.map(g=>"<p>"+esc(g.variant)+" · "+esc(g.visit)+" визит · "+esc(g.version)+" · выбор "+g.chosen+" из "+g.n+"</p>").join("");
        return;
      }
      if (action === "loss") {
        const result = await apiCall("/loss", {
          groups: [0, 1].map((i) => ({
            ead: cents("ead" + i),
            pd: cents("pd" + i),
            lgd: cents("lgd" + i),
          })),
        });
        if (box.isConnected)
          box.querySelector("[data-loss-result]").innerHTML =
            `<div class="mcc-result"><h3>Ожидаемый убыток · ${amount(result.total)}</h3>
          ${result.groups
            .map(
              (
                item,
                i,
              ) => `<p>Группа ${i + 1} · ${amount(item.exposure)} × ${fmt(v["pd" + i])}% × ${fmt(v["lgd" + i])}%</p>
          ${stats([
            ["Ожидаемый дефолт", amount(item.defaulted)],
            ["Убыток", amount(item.loss)],
          ])}`,
            )
            .join("")}
          <small>Для каждой группы округляем итог до копейки. Это учебный сценарий без проводок и списаний.</small></div>`;
        return;
      }
      if (action === "preview") {
        const termsBody = Object.fromEntries(
          terms.map(([key]) => [key, cents(key)]),
        );
        const result = await apiCall("/preview", {
          provider: v.provider,
          revision: state.revision,
          ...termsBody,
        });
        if (box.isConnected)
          box.querySelector("[data-preview]").innerHTML = preview(result);
        return;
      }
      if (action === "publish")
        payload = { ref: v.ref, approved: !!v.approved };
      if (action === "plan") {
        const current = state.campaigns.find((r) => r.code === v.code);
        payload = {
          code: v.code,
          month: state.month,
          previous: current.previous,
          target: Number(v.target),
          approved: !!v.approved,
        };
      }
      if (action === "policy") {
        state.rules = await apiCall("/policy", {
          threshold: cents("threshold"),
        });
        if (box.isConnected) render();
        return;
      }
      if (action === "review") {
        const rule = state.rules[Number(v.policy)];
        payload = {
          rule: rule.version,
          threshold: rule.threshold,
          sample: Number(v.sample),
          days: Number(v.days),
          decision: v.decision,
          previous: rule.previous[v.sample] || 0,
        };
      }
      await apiCall("/" + action, payload);
      if (!box.isConnected) return;
      await load(action === "review");
      if (box.isConnected)
        box.querySelector(".mcc-status").textContent =
          action === "benchmark" ? "Проверка завершена" : "Сохранено";
    } catch (err) {
      fail(err, f);
    } finally {
      pending = false;
      fields.forEach((field) => (field.disabled = false));
    }
  });
  await load();
};
