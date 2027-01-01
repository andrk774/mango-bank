"use strict";

window.compareInsights = (() => {
  const sum = (n) => rub(n, true);
  const pct = (n, d) =>
    d
      ? ((100 * n) / d).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) +
        "%"
      : "—";
  const stat = (label, value) =>
    `<div class="mci-stat"><small>${label}</small><strong>${value}</strong></div>`;
  const pair = (label, value) =>
    `<div class="mc-detail"><span>${label}</span><b>${value}</b></div>`;
  const scrollTable = (caption, cols, rows) =>
    `<div tabindex="0" role="region" aria-label="${esc(caption)}" class="mci-table"><table><caption>${esc(caption)}</caption><thead><tr>${cols.map((t) => `<th scope="col">${t}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((v, i) => (i ? `<td>${v}</td>` : `<th scope="row">${v}</th>`)).join("")}</tr>`).join("")}</tbody></table></div>`;

  // Notes, the pinned column and blind rankings stay within one mounted comparison.
  function matrix(container, row, quiz) {
    if (!container || !row) return;
    const options = row.offers.slice(),
      preferences = [],
      notes = new Map();
    const reverse = row.request.kind === "deposit";
    const best = (reverse ? Math.max : Math.min)(
      ...options.map((o) => o.without),
    );
    let hidden = false,
      blind = false,
      pinned = options[0].provider;
    function draw() {
      const columns = options
        .slice()
        .sort(
          (a, b) =>
            Number(b.provider === pinned) - Number(a.provider === pinned),
        );
      const name = (o) =>
        blind ? "Вариант " + (options.indexOf(o) + 1) : esc(o.title);
      const lines = [
        ["Ставка", (o) => (o.rate_bps / 100).toLocaleString("ru-RU") + "%"],
        [
          "Итого",
          (o) =>
            sum(o.without) +
            (o.without === best && !quiz ? " · лучший итог" : ""),
        ],
        ["Разница, ₽", (o) => sum(Math.abs(o.without - best))],
        ...(row.request.kind === "loan"
          ? [
              ["Страховка", (o) => sum(o.extra)],
              ["С ней", (o) => sum(o.with_extra)],
            ]
          : []),
        ...(row.request.kind === "business"
          ? [["В месяц", (o) => sum(o.fixed)]]
          : []),
      ];
      const details = lines
        .filter(([, fn]) => !hidden || new Set(columns.map(fn)).size > 1)
        .map(([key, fn]) => [key, ...columns.map(fn)]);
      const visible = columns.map((o) => name(o));
      details.push([
        "Сомнения",
        ...columns.map(
          (o, i) =>
            '<input type="text" maxlength="100" placeholder="Только здесь" aria-label="Заметка · ' +
            visible[i] +
            '" data-note="' +
            i +
            '" value="' +
            esc(notes.get(o.provider) || "") +
            '">',
        ),
      ]);
      details.push([
        "Слева",
        ...columns.map(
          (o, i) =>
            '<button class="link" type="button" data-pin="' +
            i +
            '">' +
            (pinned === o.provider ? "Закреплено" : "Закрепить") +
            "</button>",
        ),
      ]);
      details.push([
        "Порядок выбора",
        ...columns.map(
          (o, i) =>
            '<button type="button" class="secondary" data-rank="' +
            i +
            '">' +
            (preferences.includes(o)
              ? "№ " + (preferences.indexOf(o) + 1)
              : "Выбрать") +
            "</button>",
        ),
      ]);
      container.innerHTML =
        '<button class="link" data-blind type="button">' +
        (blind ? "Раскрыть названия" : "Сравнить без названий") +
        "</button>" +
        '<button class="link" data-distinct type="button">' +
        (hidden ? "Все строки" : "Только различия") +
        "</button>" +
        scrollTable("Сравнение условий", ["Условия", ...visible], details) +
        (preferences.length
          ? "<p>Мой порядок · " + preferences.map(name).join(" → ") + "</p>"
          : "");
      for (const input of container.querySelectorAll("[data-note]"))
        input.oninput = () =>
          notes.set(columns[input.dataset.note].provider, input.value);
      container.onclick = (e) => {
        const el = e.target.closest("button");
        if (!el) return;
        if (el.hasAttribute("data-blind")) {
          blind = !blind;
          for (const node of container.parentElement?.querySelectorAll(
            ".mc-cards,.mc-quiz,#mc-review,#mc-explain",
          ) || [])
            node.hidden = blind;
        }
        if (el.hasAttribute("data-distinct")) hidden = !hidden;
        if (el.dataset.pin) pinned = columns[el.dataset.pin].provider;
        if (el.dataset.rank) {
          const chosen = columns[el.dataset.rank],
            index = preferences.indexOf(chosen);
          if (index < 0) preferences.push(chosen);
          else preferences.splice(index, 1);
        }
        draw();
      };
    }
    draw();
  }
  const pendingViews = new WeakMap();
  function clear(area) {
    pendingViews.delete(area);
    area.replaceChildren();
  }
  function observe(node, row) {
    if (
      !node ||
      !row.current ||
      row.seen ||
      row.declined ||
      row.choices.length ||
      !window.IntersectionObserver
    )
      return;
    const watcher = new IntersectionObserver(
      (entries) => {
        if (!node.isConnected) {
          watcher.disconnect();
          return;
        }
        if (
          !entries.some((i) => i.isIntersecting && i.intersectionRatio >= 0.25)
        )
          return;
        watcher.disconnect();
        if (document.visibilityState !== "visible") {
          document.addEventListener(
            "visibilitychange",
            () => {
              if (node.isConnected) observe(node, row);
            },
            { once: true },
          );
          return;
        }
        api("compare/seen", { id: row.id })
          .then((r) => {
            row.seen = r.seen;
          })
          .catch(() => {
            /* Reporting is optional. Never block a decision. */
          });
      },
      { threshold: [0.25] },
    );
    watcher.observe(node);
  }

  function loan(row, provider, r) {
    const title = row.offers.find((o) => o.provider === provider).title;
    const peak = r.payments
      .map((p) => ({
        ...p,
        total: p.payment + (p.month === 1 ? r.premium : 0),
      }))
      .reduce((a, b) => (a.total >= b.total ? a : b));
    return `<h3>${esc(title)} · график платежей</h3>
      <p class="mc-hint">Условия ${esc(row.version)}. Проценты рассчитаны на остаток долга и округлены до копейки за каждый месяц.</p>
      <div class="mci-stats">${stat("Основной долг", sum(r.principal))}${stat("Проценты", sum(r.interest))}${stat("Страховка разово", sum(r.premium))}</div>
      <p>Пик со страховкой в первом месяце · месяц ${peak.month} · ${sum(peak.total)}</p>
      <label>Месяц для разбора<select data-month>${r.payments.map((p) => '<option value="' + p.month + '">' + p.month + "</option>").join("")}</select></label>
      <div aria-live="polite" data-ratio></div>
      ${scrollTable(
        "Платежи без разовой страховки",
        ["Месяц", "В счёт долга", "Проценты", "Платёж", "Остаток"],
        r.payments.map((p) => [
          "Месяц " + p.month,
          ...[p.principal, p.interest, p.payment, p.balance].map(sum),
        ]),
      )}
      ${pair("Сумма платежей", sum(r.without))}${pair("Всего со страховкой", sum(r.with_extra))}`;
  }

  function business(row, r) {
    const names = Object.fromEntries(
      row.offers.map((o) => [o.provider, esc(o.title)]),
    );
    return `<h3>При каком обороте меняется лучший тариф?</h3>
    <p class="mc-hint">Расходы за один месяц. Граница приблизительная, рядом с ней из-за округления до копейки комиссии могут совпадать.</p>
    ${
      r.changes
        .map((t) =>
          scrollTable(
            `При обороте около ${sum(t.threshold)}`,
            ["Оборот", names[t.old], names[t.new], "Выгоднее"],
            [t.before, t.after].map((p) => [
              sum(p.turnover),
              sum(p.costs[t.old]),
              sum(p.costs[t.new]),
              p.costs[t.old] === p.costs[t.new]
                ? "Равная стоимость"
                : names[p.costs[t.old] < p.costs[t.new] ? t.old : t.new],
            ]),
          ),
        )
        .join("") || "<p>В доступном диапазоне нет смены лидера.</p>"
    }`;
  }

  function deposit(row, o) {
    const max = row.request.months - 1;
    return `<h3>Вклад «${esc(o.title)}» · что изменится?</h3>
   <p class="mc-hint">Моделируем два отдельных варианта. При продлении вся сумма с процентами остаётся ещё на ${row.request.months} мес. При досрочном закрытии ставка меняется за весь прошедший срок. Условия вклада сохраняются.</p>
   <form id="mci-scenario" data-provider="${esc(o.provider)}">
   <div class="mci-stats">
   <label>При продлении, % годовых<input name="renewal" value="${o.rate_bps / 100}" required inputmode="decimal" maxlength="6"></label>
   <label>При закрытии, % годовых<input name="early" value="0,01" required inputmode="decimal" maxlength="6"></label>
   <label>Полных месяцев до закрытия<input name="after" type="number" required min=0 max="${max}" value="${Math.floor((max + 1) / 2)}"></label>
   </div><button class="primary">Рассчитать сценарии</button>
   <div aria-live="polite" class="mci-output"></div></form>`;
  }

  async function explain(area, row, provider) {
    const o = row.offers.find((o) => o.provider === provider);
    const marker = Symbol();
    pendingViews.set(area, marker);
    let content, terms;
    if (row.request.kind === "deposit") content = deposit(row, o);
    else {
      const response = await api("compare/explain/" + row.id);
      if (pendingViews.get(area) !== marker) return;
      terms = response[provider];
      content =
        row.request.kind === "loan"
          ? loan(row, provider, response[provider])
          : business(row, response);
    }
    if (!area.isConnected) return;
    area.innerHTML = `<section class="mc-box mci-panel">${content}<button class="link" type="button" data-mc="hide">Свернуть</button></section>`;
    area
      .querySelector("form")
      ?.addEventListener("input", () =>
        area.querySelector(".mci-output").replaceChildren(),
      );
    const select = area.querySelector("[data-month]");
    if (select) {
      select.onchange = () => {
        const p = terms.payments[Number(select.value) - 1];
        area.querySelector("[data-ratio]").textContent =
          "Месяц " +
          p.month +
          " · долг " +
          sum(p.principal) +
          " (" +
          pct(p.principal, p.payment) +
          ") · проценты " +
          sum(p.interest) +
          " (" +
          pct(p.interest, p.payment) +
          ")";
      };
      select.onchange();
    }
    area.scrollIntoView({ block: "nearest" });
  }
  async function scenario(f, row, d) {
    function bps(val) {
      const parts = /^(\d{1,3})(?:[.,](\d{1,2}))?$/.exec(val.trim());
      if (parts) {
        const rate =
          Number(parts[1]) * 100 + Number((parts[2] || "").padEnd(2, "0"));
        if (rate <= 10000) return rate;
      }
      throw Error("Укажите ставку от 0 до 100% с точностью до двух знаков.");
    }
    const payload = {
      id: row.id,
      provider: f.dataset.provider,
      after: Number(d.get("after")),
      renewal_bps: bps(d.get("renewal")),
      early_bps: bps(d.get("early")),
    };
    const inputs = f.querySelectorAll("input");
    inputs.forEach((i) => (i.readOnly = true));
    try {
      const r = await api("compare/scenario", payload);
      f.querySelector(".mci-output").innerHTML =
        pair("В конце исходного срока", sum(r.maturity)) +
        pair("После продления", sum(r.renewed)) +
        pair("Досрочное закрытие через " + r.after + " мес.", sum(r.early));
    } finally {
      inputs.forEach((i) => (i.readOnly = false));
    }
  }

  function metrics(m, modes) {
    const audience = m.coverage
      .map((c) => `${c.products} из 3 · ${c.people} чел.`)
      .join(" &nbsp; / &nbsp; ");
    return `<section class="mc-box mci-panel"><small>Все периоды · обновлено ${new Date(m.as_of * 1000).toLocaleString("ru-RU")}</small>
  <h2>Как выбирают предложения</h2>
  <div class="mci-stats">${stat("Уникальные клиенты", m.people)}${stat("Создано расчётов", m.created)}${stat(
    "Подтверждены показы",
    m.products.reduce((n, p) => n + p.seen, 0),
  )}</div>
  ${audience ? `<p>Сколько видов продуктов сравнивали клиенты</p><b>${audience}</b>` : "<p>Пока нет сравнений.</p>"}
  <p class="mc-hint">В общем итоге каждый клиент учитывается один раз. Для показа в активной вкладке должно быть видно хотя бы 25% первой карточки. Доставка событий может быть неполной.</p>
  <div class="mc-cards">${m.products
    .map(
      (p) => `<div class="mci-product"><h3>${modes[p.kind]}</h3>
  ${pair("Клиентов", p.people)}${pair("Создано", p.created)}${pair("Показов", p.seen)}
  <hr>${pair("С выбором", p.chosen)}${pair("Явный отказ", p.declined)}${pair("Срок истёк", p.expired)}${pair("Тариф заменён", p.changed)}${pair("Ещё открыто", p.pending)}
  <hr><small>Последний этап открытых расчётов</small>
  ${pair("Нет события показа", p.no_signal)}${pair("Видели предложения", p.viewed_open)}${pair("Открыли условия", p.reviewing)}
  <hr>${pair("Конфликт цены или срока", p.price_rejections)}</div>`,
    )
    .join("")}</div>
  <p class="mc-hint">Конфликты учитываются отдельно. После обновления цены клиент может завершить выбор. Выход из вкладки сам по себе не считается отказом.</p>
  <p>Кредиты со страховкой — ${m.extras.insured} из ${m.extras.decisions} сохранённых решений. Суммарная стоимость страховок — ${sum(m.extras.premiums)}. У одного расчёта может быть несколько решений.</p></section>
  <section class="mc-box mci-panel"><h2>Проверка понимания переплаты</h2>
  <p>A выделяет итог к возврату, B — переплату. Вариант закреплён за клиентом.</p>
  <div class="mci-ab">${
    m.variants
      .map(
        (v) => `<div class="mci-product">
   <h3>Вариант ${esc(v.variant)}</h3>
   <small>Первый ответ каждого клиента</small>
   <strong class="mci-score">${pct(v.first_correct, v.first_answers)}</strong>
   ${pair("Верно", v.first_correct + " из " + v.first_answers)}
   <hr>
   <b>Все попытки · ${pct(v.correct, v.answers)}</b>
   <p>Верных ${v.correct} из ${v.answers}</p>
   ${pair("Клиентов", v.people)}${pair("Расчётов", v.created)}${pair("Показов", v.shown)}
   ${v.unknown_order ? `<p>Порядок прежних ответов неизвестен у ${v.unknown_order} чел. Их ответы вошли только в общее число попыток.</p>` : ""}</div>`,
      )
      .join("") || "Пока нет сравнений кредитов."
  }</div>
   <p class="mc-hint">Проценты рассчитаны среди ответивших. Без ответов отображается прочерк.</p></section>
   <section class="mc-box mci-panel"><h2>Возврат после напоминания</h2>
   <div class="mci-stats">${stat("Напоминания", m.reminded)}${stat("Затем сделали выбор", m.completed)}${stat("Отключали уведомления, чел.", m.opt_out)}</div></section>`;
  }
  return { observe, explain, scenario, metrics, matrix, clear };
})();
