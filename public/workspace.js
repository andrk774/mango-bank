"use strict";

let workSection = "checks";
const workMenu = {
  checks: ["Проверки", "Антифрод и Mango AI", "ShieldCheck"],
  cases: ["Заявки", "Поддержка и задачи", "Ticket"],
  cash: ["Касса и отчёты", "Смены, счета и реестры", "ReceiptText"],
  planning: ["Планирование", "Расчёты и обучение", "TrendingUp"],
  operations: ["Надёжность", "Очередь, наблюдения и качество", "ShieldCheck"],
};

function workShell() {
  return `<section class="work" aria-label="Практикум банка">
    <div class="work-menu">${Object.entries(workMenu)
      .map(
        ([id, [name, sub, symbol]]) =>
          `<button type="button" data-work="${id}" aria-pressed="false">
          ${icon(symbol, 23)}<span>${name}<small>${sub}</small></span></button>`,
      )
      .join("")}</div>
    <div role="alert" id="work-alert"></div>
    <div id="work-content"></div></section>`;
}

async function openWork(id, tx = "") {
  const shell = $(".work");
  if (!shell || !Object.hasOwn(workMenu, id)) return;
  workSection = id;
  shell.querySelectorAll("[data-work]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.work === id));
    button.onclick = () => openWork(button.dataset.work);
  });
  // A late response can only update the detached section that requested it.
  const root = document.createElement("div");
  root.className = "work-root";
  root.innerHTML = '<p role="status">Загружаем раздел…</p>';
  shell.querySelector("#work-alert").textContent = "";
  shell.querySelector("#work-content").replaceChildren(root);
  try {
    if (id === "cases") await workcases(root, tx);
    if (id === "planning") await planningLab(root);
    if (id === "operations") await operationalAssurance(root);
    if (id === "cash") {
      if (!data.user.merchant) {
        root.innerHTML = `<div class="work-panel">${title("Касса и отчёты")}
        <p>Раздел доступен продавцу и сотрудникам с доступом к магазину. Выберите магазин в верхней части «Сервисов» или войдите под учебным продавцом.</p></div>`;
      } else await shiftbook(root);
    }
    if (id === "checks") await checksPanel(root);
  } catch (error) {
    if (root.isConnected) {
      root.replaceChildren();
      fail(error);
    }
  }
}

function percentages(a, b) {
  return b
    ? ((100 * a) / b).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) +
        "%"
    : "—";
}

function labNumbers(score, risk = false) {
  const { tp, fp, fn, tn } = score;
  const count = tp + fp + tn + fn;
  return (
    '<div class="lab-metrics">' +
    [
      [count, "Примеров"],
      [tp + tn, "Верных решений"],
      [
        fp,
        (risk ? "Ложных сигналов · " : "Безопасных остановлено · ") +
          percentages(fp, fp + tn),
      ],
      [fn, "Пропусков · " + percentages(fn, tp + fn)],
    ]
      .map(
        ([n, label], i) =>
          '<div class="' +
          (n && i > 1 ? "lab-warning" : "") +
          '"><strong>' +
          n +
          "</strong>" +
          esc(label) +
          "</div>",
      )
      .join("") +
    "</div>"
  );
}

function aiValues(v) {
  const fields = {
    spent: "Расходы",
    income: "Доход",
    count: "Операций",
    net: "Итог",
    estimate: "Прогноз",
  };
  if (v.kind === "unknown") return "Помощник отказался от ответа";
  if (v.method === "insufficient") return "Недостаточно данных для прогноза";
  return (
    Object.entries(fields)
      .filter(([k]) => v[k] != null)
      .map(
        ([k, label]) => label + " " + (k === "count" ? v[k] : rub(v[k], true)),
      )
      .join(" · ") || "Нет данных"
  );
}

function aiResults({ day, checks }) {
  const passed = checks.filter((x) => x.passed).length;
  return (
    '<p class="lab-result' +
    (passed !== checks.length ? " bad" : "") +
    '">Пройдено ' +
    passed +
    " из " +
    checks.length +
    " · Дата примера " +
    esc(day) +
    "</p>" +
    checks
      .map(
        (x) =>
          '<div class="lab-tile"><b>' +
          (x.passed ? "✓ " : "Ошибка · ") +
          esc(x.question) +
          "</b><p>" +
          esc(aiValues(x.actual)) +
          "</p>" +
          (x.passed
            ? ""
            : "<small>Ожидалось · " + esc(aiValues(x.expected)) + "</small>") +
          "<small>Учебный профиль · " +
          esc(x.user) +
          "</small></div>",
      )
      .join("")
  );
}

function drillPanel(x) {
  if (!data.roles.includes("ops")) return "";
  const d = x.drill;
  return (
    '<section class="work-panel">' +
    title("Проверка восстановления") +
    (d
      ? '<p class="lab-result">Проверены балансы, статусы счетов и вход в изолированную копию.</p>' +
        item("Последняя проверка", stamp(d.at)) +
        item("Весь цикл", d.ms + " мс") +
        item(
          "Возраст копии при проверке",
          d.age == null ? "Нет метки в старой копии" : d.age + " с",
        ) +
        item(
          "Сверено записей",
          d.entries + " проводок · " + d.bills + " счетов",
        )
      : "<p>Завершённых проверок пока нет.</p>") +
    "<p>Проверку запускает администратор локально через <code>manage.py drill</code>. Рабочая база остаётся на месте.</p></section>"
  );
}

function roleCards(list) {
  return list
    .map(
      (x) =>
        '<div class="lab-tile"><b>' +
        esc(x.title) +
        '</b> · <a rel="noopener noreferrer" target="_blank" href="' +
        esc(x.source) +
        '">Источник</a>' +
        (x.task
          ? "<p>" + esc(x.task) + "</p>"
          : '<form data-role="' +
            x.id +
            '">' +
            field(
              "Обязанность из описания",
              "task",
              'required minlength="8" maxlength="240"',
            ) +
            '<button type="submit">Зафиксировать задачу</button></form>') +
        roleEvidence(x) +
        "</div>",
    )
    .join("");
}

function practiceInput(label, name, value = "", attributes = "") {
  return '<label>' + esc(label) + '<input name="' + name + '" value="' +
    esc(value ?? "") + '" ' + attributes + '></label>';
}

function practiceSelect(label, name, options, value = "") {
  return '<label>' + esc(label) + '<select name="' + name + '">' +
    options.map(([key, text]) => '<option value="' + key + '"' +
      (key === value ? ' selected' : '') + '>' + esc(text) + '</option>').join('') + '</select></label>';
}

function roleEvidence(role) {
  const p = role.provenance || {};
  const prefix = 'validation/roles/' + role.id;
  const required = 'required minlength="8" maxlength="700"';
  return '<details><summary>Источник, требования и результаты</summary>' +
    '<p>Сведения вводятся вручную. Ссылка не доказывает актуальность вакансии; результат запуска не подтверждает личный опыт.</p>' +
    '<form data-practice="' + prefix + '/provenance">' +
    practiceInput('Работодатель', 'employer', p.employer, 'required minlength="2" maxlength="160"') +
    practiceSelect('Класс работодателя', 'employer_class', [['unknown','Не проверен'],['bank','Банк'],['affiliate','Компания группы'],['vendor','Подрядчик'],['fintech','Финтех'],['other','Другой']], p.employer_class) +
    practiceSelect('Чтение описания', 'read_status', [['unread','Не прочитано'],['partial','Частично'],['full','Прочитано полностью']], p.read_status) +
    practiceInput('Дата чтения', 'read_at', p.read_at, 'type="date"') +
    practiceSelect('Состояние источника', 'posting_status', [['unknown','Не проверено'],['published','Опубликован при проверке'],['archived','Архивный'],['snapshot','Только сохранённая копия']], p.posting_status) +
    practiceInput('Основание классификации', 'classification_note', p.classification_note, 'required minlength="8" maxlength="500"') +
    '<button type="submit">Сохранить сведения</button></form>' +
    (role.requirements || []).map(r => '<article class="lab-tile"><b>' + esc(r.requirement) + '</b>' +
      '<p>' + (r.proven_requirement ? 'Требование по вручную проверенному источнику' : 'Учебная связь; актуальное требование не подтверждено') + '</p>' +
      item('Существующая база', r.existing_base) + item('План', r.plan) + item('Приёмка', r.acceptance) +
      '<p><a target="_blank" rel="noopener noreferrer" href="' + esc(r.code_url) + '">Закреплённая версия кода</a> · ' + esc(r.test_path) + '</p>' +
      r.evidence.map(e => '<p>Запуск №' + e.run_id + ' · ' + esc(e.result) + ' · ' + esc(e.note) +
        '<br><small>Результат указан автором; SHA ' + esc(e.commit_sha) + '</small></p>').join('') +
      '<form data-practice="' + prefix + '/requirements/' + r.id + '/evidence">' +
      practiceInput('SHA кода (40 символов)', 'commit_sha', '', 'required pattern="[a-f0-9]{40}"') +
      practiceInput('Номер своего завершённого запуска', 'run_id', '', 'required type="number" min="1" step="1"') +
      practiceSelect('Результат приёмки', 'result', [['inconclusive','Недостаточно доказательств'],['passed','Пройдено'],['failed','Не пройдено']]) +
      practiceInput('Что именно проверено', 'note', '', required) +
      '<button type="submit">Связать результат</button></form></article>').join('') +
    '<details><summary>Добавить требование</summary><form data-practice="' + prefix + '/requirements">' +
    practiceInput('Своими словами', 'requirement', '', required) +
    practiceSelect('Связь с вакансией', 'relationship', [['engineering_idea','Инженерная идея'],['adapted_practice','Адаптированная практика'],['mandatory','Требование вакансии']]) +
    practiceInput('Что уже реализовано', 'existing_base', '', required) +
    practiceInput('План изменения', 'plan', '', required) +
    practiceInput('Критерий приёмки', 'acceptance', '', required) +
    practiceInput('Ссылка GitHub на код с SHA', 'code_url', '', 'required type="url" maxlength="500"') +
    practiceInput('Путь проверки tests/…', 'test_path', '', 'required maxlength="200"') +
    '<button type="submit">Добавить связь</button></form></details></details>';
}

function qualityResult(run) {
  if (!run.report) return '<p>Запуск №' + run.id + ' · ' + esc(run.status) + '</p>';
  const r = run.report;
  let summary = '';
  if (r.kind === 'antifraud') summary = labNumbers(r.score) +
    '<p>Без сообщения о давлении: пропущено ' + r.unreported.fn + '. Сегменты с малой выборкой отмечены в отчёте.</p>';
  if (r.kind === 'forecast') summary = '<p>Сценариев и дат: ' + r.score.n +
    '. Средняя абсолютная ошибка: ' + (r.score.current_mae == null ? 'нет данных' : rub(Math.round(r.score.current_mae), true)) +
    '. Прогноз рассчитан для ' + percentages(r.score.n-r.score.insufficient, r.score.n) + ' примеров.</p>';
  if (r.kind === 'assistant') summary = '<p>Поиск: recall@2 ' + percentages(r.retrieval.recall_at_2, 1) +
    ', точность источника ' + percentages(r.retrieval.source_precision, 1) +
    '. Корректные отказы: ' + percentages(r.refusals.correct_refusal_rate, 1) +
    '. Числа и допустимые записи: ' + (r.numeric.all_passed ? 'проверены' : 'есть ошибки') + '.</p>';
  return '<h3>Запуск №' + run.id + ' · ' + esc(r.kind) + '</h3>' + summary +
    '<p>Синтетические данные: результат не показывает качество на реальных операциях или пользовательский эффект.</p>' +
    '<p>Время этого запуска: ' + Number(run.latency_ms).toFixed(2) + ' мс. Набор: ' + esc(r.data_version) + '</p>' +
    (run.comparison ? '<p>Регрессии относительно baseline: ' + esc(run.comparison.regressions.join(', ') || 'не обнаружены по сравниваемым метрикам') + '</p>' : '') +
    '<details><summary>Все срезы, ошибки и версии</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">' +
    esc(JSON.stringify(r, null, 2)) + '</pre></details>' +
    (run.review ? '<p>Решение: ' + esc(run.review.decision) + ' · ' + esc(run.review.reason) + '</p>' :
      '<form data-practice="validation/quality/runs/' + run.id + '/review">' +
      practiceSelect('Приёмка учебного запуска', 'decision', [['reject','Не принят'],['accept','Принят с указанными ограничениями']]) +
      practiceInput('Причина решения', 'reason', '', 'required minlength="8" maxlength="700"') +
      '<button type="submit">Сохранить решение</button></form>');
}

async function checksPanel(root) {
  let info = await api("validation");
  let qualityInfo = await api("validation/quality");
  const block = (titleText, body) =>
    '<section class="work-panel"><h2>' +
    titleText +
    "</h2>" +
    body +
    "</section>";
  const button = (id, titleText) =>
    '<button type="button" class="primary" data-check="' +
    id +
    '">' +
    titleText +
    "</button>";
  const drawRoles = () => {
    root.querySelector("[data-roles]").innerHTML = roleCards(info.roles);
  };
  const drawVotes = () => {
    const holder = root.querySelector("[data-samples]");
    const opened = new Set(
      [...holder.querySelectorAll("details[open]")].map((el) => el.dataset.num),
    );
    holder.innerHTML =
      "<h3>Мои решения</h3>" +
      labNumbers(info.reviewer) +
      info.examples
        .map((x) => {
          const result = [...x.hits, ...x.alerts]
            .map(
              (h) =>
                [...info.rules, ...info.risk_rules].find((r) => r.id === h)
                  .label,
            )
            .join(" · ");
          return (
            '<details class="lab-tile" data-num="' +
            x.id +
            '"' +
            (opened.has(String(x.id)) ? " open" : "") +
            "><summary>" +
            (x.decision ? "✓ " : "") +
            x.id +
            ". " +
            esc(x.label) +
            " · " +
            rub(x.amount, true) +
            "</summary><p>За предыдущую минуту · " +
            rub(x.previous, true) +
            ". " +
            (x.first
              ? "Крупных переводов этому получателю ещё не было. "
              : "Крупные переводы уже были. ") +
            (x.delay ? "Действует задержка после отключения помощника. " : "") +
            (x.pressure
              ? "Отправитель сообщил о давлении или просьбе незнакомца."
              : "") +
            "</p>" +
            (x.decision
              ? item(
                  "Ваше решение · " +
                    (x.decision === "pause" ? "Остановить" : "Пропустить"),
                  "Разметка · " +
                    (x.risk ? "риск" : "безопасно") +
                    ". Правила · " +
                    (result || "нет сигнала"),
                )
              : '<div class="work-actions">' +
                button("pause", "Остановить") +
                '<button type="button" data-check="pass">Пропустить</button></div>') +
            "</details>"
          );
        })
        .join("");
  };
  root.innerHTML =
    block(
      "Версионированные проверки качества",
      '<p>Отдельные синтетические наборы для антифрода, прогноза и локального помощника. Контрольный набор нельзя использовать для подбора правил. Измерения не доказывают эффект в работе банка.</p>' +
      '<div class="work-actions">' + [['antifraud','Антифрод'],['forecast','Прогноз'],['assistant','Помощник']].map(([id,label]) =>
        '<button type="button" data-quality="' + id + '">' + label + '</button>').join('') + '</div>' +
      '<details><summary>Сравнить порог или релиз</summary><form data-quality-run>' +
      practiceSelect('Проверка', 'kind', [['antifraud','Антифрод'],['forecast','Прогноз'],['assistant','Помощник']]) +
      practiceInput('Порог серии (копейки, только для антифрода)', 'threshold', '7000000', 'required type="number" min="0" max="100000000" step="1"') +
      practiceInput('Номер baseline (необязательно)', 'baseline_id', '', 'type="number" min="1" step="1"') +
      practiceInput('Ожидаемый эффект до запуска', 'expected_effect', '', 'maxlength="700"') +
      practiceInput('Влияние на обычные переводы', 'legitimate_impact', '', 'maxlength="700"') +
      '<button type="submit">Запустить сравнение</button></form></details>' +
      '<p>Продуктовый эксперимент учитывается отдельно: согласие, уникальные участники, минимум 100 на группу. Данных нет; эффект не установлен.</p>' +
      '<div data-quality-runs></div><div data-quality-result aria-live="polite"></div>',
    ) +
    block(
      "Антифрод · контрольные переводы",
      "<p>Учебная выборка. Порог серии за минуту — " +
        rub(info.minute, true) +
        ". Без истории крупных переводов срабатывает ранняя пауза от " +
        info.early_percent +
        "% порога.</p>" +
        "<h3>Какие переводы остановлены</h3>" +
        labNumbers(info.score) +
        "<p>Обязательная пауза защищает и при обычной покупке. Она сама по себе не означает мошенничество.</p>" +
        "<details><summary>Сравнить с прежними правилами и проверить влияние ответов</summary>" +
        "<h3>Только обязательные паузы</h3>" +
        labNumbers(info.baseline) +
        "<h3>Новые правила без сообщения о давлении</h3>" +
        labNumbers(info.unreported_score) +
        "<h3>Только сигналы риска</h3>" +
        labNumbers(info.risk_score, true) +
        "<p>В трёх историях смоделирован ответ отправителя о давлении или просьбе незнакомца. Сумма сама по себе этого не показывает. Доли ошибок рассчитаны отдельно среди безопасных и рискованных примеров. Это не оценка качества на реальных переводах.</p></details>" +
        "<details><summary>По правилам · " +
        esc(info.policy) +
        " / " +
        esc(info.version.slice(0, 8)) +
        "</summary>" +
        "<p>Первый перевод от " +
        rub(info.large, true) +
        " требует паузы. Каждое правило проверено отдельно на всём наборе. Совпадения могут пересекаться.</p>" +
        info.rules
          .map((x) => "<h3>" + esc(x.label) + "</h3>" + labNumbers(x.score))
          .join("") +
        "<h3>Дополнительные сигналы риска</h3>" +
        info.risk_rules
          .map(
            (x) => "<h4>" + esc(x.label) + "</h4>" + labNumbers(x.score, true),
          )
          .join("") +
        "</details>",
    ) +
    '<div class="work-grid"><div class="work-list">' +
    block(
      "Оценить примеры",
      '<p>Откройте перевод и примите решение. После сохранения увидите разметку. Ответ для этой версии нельзя изменить.</p><div class="work-list" data-samples></div>',
    ) +
    block(
      "Переходы заявок",
      "<p>Карта допустимых переходов. Роль, тип дела и документы дополнительно ограничивают действия. Из завершённых дел повторно открыть можно только инцидент с причиной.</p>" +
        Object.entries(info.transitions)
          .map(([from, to]) =>
            item(
              info.states[from],
              to.map((k) => info.states[k]).join(" · ") || "Конечное состояние",
            ),
          )
          .join(""),
    ) +
    '</div><div class="work-list">' +
    block(
      "Контроль ответов Mango AI",
      "<p>Проверьте расчёты до копейки, работу с неполной историей и разделение профилей. Журнал для проверки создаётся в памяти отдельно от вашего.</p>" +
        button("ai", "Проверить Mango AI") +
        '<div class="work-list" data-ai-checks aria-live="polite"></div>',
    ) +
    drillPanel(info) +
    block(
      "Разбор новых ролей",
      "<p>Если должность слишком общая, сохраните источник и уточните задачу вручную. Поддерживаются hh.ru, Хабр Карьера, Getmatch и «Работа России». Содержимое ссылки не загружается.</p>" +
        '<form data-role="">' +
        field(
          "Название вакансии",
          "title",
          'minlength="2" maxlength="110" required',
        ) +
        field(
          "Ссылка на карточку",
          "source",
          'type="url" required maxlength="255" placeholder="https://hh.ru/vacancy/…"',
        ) +
        '<button class="secondary" type="submit">Добавить для уточнения</button></form><div data-roles></div><small>Показываем до 50 записей, сначала открытые.</small>',
    ) +
    "</div></div>";
  drawVotes();
  drawRoles();
  const drawRuns = () => {
    root.querySelector('[data-quality-runs]').innerHTML = qualityInfo.runs.map(r =>
      '<button type="button" data-quality-open="' + r.id + '">№' + r.id + ' · ' + esc(r.kind) + ' · ' + esc(r.status) + '</button>').join(' ');
  };
  drawRuns();
  async function startQuality(body) {
    const result = await api('validation/quality/runs', body);
    root.querySelector('[data-quality-result]').innerHTML = qualityResult(result);
    qualityInfo = await api('validation/quality');
    drawRuns();
  }
  async function run(control, action) {
    if (!control || control.disabled || !root.isConnected) return;
    control.disabled = true;
    root.closest(".work").querySelector("#work-alert").textContent = "";
    try {
      await action();
    } catch (err) {
      if (root.isConnected) fail(err);
    } finally {
      control.disabled = false;
    }
  }
  root.onclick = (ev) => {
    const qualityControl = ev.target.closest('[data-quality], [data-quality-open]');
    if (qualityControl) {
      run(qualityControl, async () => {
        if (qualityControl.dataset.quality) await startQuality({kind: qualityControl.dataset.quality});
        else root.querySelector('[data-quality-result]').innerHTML = qualityResult(await api('validation/quality/runs/' + qualityControl.dataset.qualityOpen));
      });
      return;
    }
    const control = ev.target.closest("[data-check]");
    run(control, async () => {
      if (control.dataset.check === "ai") {
        const result = await api("validation/ai", {});
        root.querySelector("[data-ai-checks]").innerHTML = aiResults(result);
      } else {
        await api("validation/review", {
          version: info.version,
          sample: Number(control.closest("[data-num]").dataset.num),
          decision: control.dataset.check,
        });
        info = await api("validation");
        drawVotes();
      }
    });
  };
  root.onsubmit = (ev) => {
    ev.preventDefault();
    const form = ev.target;
    run(form.querySelector("button"), async () => {
      if (form.hasAttribute('data-quality-run')) {
        const body = Object.fromEntries(new FormData(form));
        body.threshold = Number(body.threshold);
        if (body.baseline_id) body.baseline_id = Number(body.baseline_id);
        else delete body.baseline_id;
        await startQuality(body);
        return;
      }
      if (form.dataset.practice) {
        const body = Object.fromEntries(new FormData(form));
        if ('read_at' in body && !body.read_at) body.read_at = null;
        if ('run_id' in body) body.run_id = Number(body.run_id);
        await api(form.dataset.practice, body);
        if (form.dataset.practice.endsWith('/review')) {
          root.querySelector('[data-quality-result]').innerHTML = qualityResult(await api(form.dataset.practice.replace('/review', '')));
        } else {
          info = await api('validation');
          drawRoles();
        }
        return;
      }
      const id = form.dataset.role;
      await api(
        "validation/roles" + (id ? "/" + id : ""),
        Object.fromEntries(new FormData(form)),
      );
      info = await api("validation");
      form.reset();
      drawRoles();
    });
  };
}
