"use strict";

// All controls and drafts belong to this instance, including the confirmation step.
async function planningLab(root) {
  const request = (path = "", body) => api("planning-lab" + path, body);
  const tabs = {
    loan: "Кредит и долг",
    risk: "Нагрузка",
    cash: "Накопления",
    fx: "Обмен",
    consent: "Условия и сообщения",
    practice: "Практикум",
    tokens: "Жетоны и сборы",
    scenarios: "Калькуляторы",
    pressure:"Давление и пауза", atm:"Банкомат", gifts:"Сертификаты",
  };
  const lab = document.createElement("div");
  lab.className = "planning-lab";
  lab.innerHTML = `
    <div class="pl-nav" role="group" aria-label="Задачи планирования">
      ${Object.entries(tabs).map(([id, name]) =>
        `<button type="button" data-pl-tab="${id}">${name}</button>`
      ).join("")}
    </div>
    <p class="hint">Учебные сценарии. Используйте вымышленные данные. Счета и демо-баланс не меняются.</p>
    <div class="pl-body" aria-live="polite"></div>`;
  root.replaceChildren(lab);
  const find = (selector) => lab.querySelector(selector);
  const body = find(".pl-body");
  const cents = (value) => rub(value, true);
  const time = (ts) => new Date(ts * 1000).toLocaleString("ru-RU");
  const day = (iso) => iso.split("-").reverse().join(".");
  const percent = (bps) => (bps / 100).toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + "%";
  const foreign = (value, code) => (value / 100).toLocaleString("ru-RU", {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }) + " " + esc(code);
  const field = (label, name, value, attrs = 'inputmode="decimal" maxlength="12"') =>
    `<label>${label}<input name="${name}" value="${esc(value)}" ${attrs} required></label>`;
  const months = (label, name, value) =>
    field(label, name, value, 'type="number" min="1" max="120" step="1" inputmode="numeric"');
  const action = (name, text, id = "") =>
    `<button type="button" class="secondary" data-pl-action="${name}" data-value="${esc(id)}">${esc(text)}</button>`;
  const confirm = (text) =>
    `<label class="pl-check"><input name="accepted" type="checkbox" required>${esc(text)}</label>`;
  const submit = (text) => `<button class="primary" type="submit">${esc(text)}</button>`;
  const card = (title, content) => `<section class="work-panel"><h3>${esc(title)}</h3>${content}</section>`;
  const summary = (items) => `<div class="pl-summary">${items.map(([key, value]) =>
    `<div><small>${esc(key)}</small><b>${esc(value)}</b></div>`
  ).join("")}</div>`;
  const output = () => '<div data-pl-output></div>';
  const table = (head, rows, label) =>
    `<div class="pl-table" tabindex="0" role="region" aria-label="${esc(label)}">
    <table><thead><tr>${head.map((v) => `<th scope="col">${esc(v)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((row) =>
      `<tr>${row.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`
    ).join("")}</tbody></table></div>`;
  const planTable = (plan) =>
    `<details class="pl-rows"><summary>График по месяцам · ${plan.length}</summary>
    ${table(["Дата", "Взнос", "Основной долг", "Проценты", "Остаток"], plan.map((r) =>
      [(r.paid ? "Внесено · " : "") + day(r.date), cents(r.due), cents(r.principal), cents(r.interest), cents(r.balance)]
    ), "График без разового страхового взноса")}</details>`;
  function hundredths(text) {
    const normalized = String(text).trim().replace(",", ".");
    if (!/^\d{1,8}(?:\.\d{1,2})?$/.test(normalized)) {
      throw Error("Введите неотрицательное число, до двух знаков после запятой.");
    }
    const [whole, part = ""] = normalized.split(".");
    return Number(whole) * 100 + Number(part.padEnd(2, "0"));
  }
  function amount(value, allowZero = false) {
    const n = hundredths(value);
    if (n > 1000000000 || (!allowZero && !n)) {
      throw Error("Допустимая сумма от " + cents(allowZero ? 0 : 1) + " до " + cents(1000000000));
    }
    return n;
  }
  function rate(value) {
    const n = hundredths(value);
    if (n > 10000) throw Error("Ставка должна быть от 0 до 100% годовых.");
    return n;
  }
  const decimal = (value) => (value / 100).toFixed(2).replace(".", ",");
  let loan, maxRevision, creditQuote, fxQuote, expiry;
  let busy = false;

  function resetOffer() {
    clearTimeout(expiry);
    creditQuote = fxQuote = null;
    const previous = find("[data-pl-output]");
    if (previous) previous.replaceChildren();
  }
  function renderOutput(html) {
    const target = find("[data-pl-output]");
    target.innerHTML = html;
    target.scrollIntoView({ block: "start" });
  }
  function policyText(terms) {
    return `<p class="pl-policy"><b>Редакция №${terms.version}.</b> ${esc(terms.body)}</p>`;
  }
  function history(items) {
    if (!items.length) return '<p class="hint">Графиков по этим условиям пока нет.</p>';
    return `<div class="pl-records">${items.map((item) =>
      `<div><b>${cents(item.amount)} · ${percent(item.rate_bps)} годовых</b>
      <small>${time(item.at)} · Условия №${item.terms.version} · ${item.insured ? "Страховка " + cents(item.premium) : "Без страховки"}</small>
      <details><summary>Принятые условия</summary>${policyText(item.terms)}
        <p>Срок в месяцах — ${item.months}. Первый платёж ${day(item.first_due)}.</p></details>
      ${action("loanOpen", "Открыть график", item.id)}</div>`
    ).join("")}</div>`;
  }
  function loanScreen(items) {
    const today = new Date();
    const next = new Date(Date.UTC(today.getFullYear(), today.getMonth() + 1, 15));
    body.innerHTML = card("Рассчитать кредит", `
      <p>Основной долг делится на равные части с округлением до копейки. Проценты начисляются на остаток.</p>
      <form data-pl-form="loanPreview" data-draft>
        <div class="pl-fields">
          ${field("Сумма, ₽", "amount", "60000")}
          ${field("Ставка в год, %", "rate", "12")}
          ${months("Срок, мес.", "months", 6)}
          ${field("Первый платёж", "first_due", next.toISOString().slice(0, 10), 'type="date" min="2000-01-01" max="2100-12-31"')}
        </div>
        ${submit("Сравнить варианты")}
      </form>${output()}`) + (items.length ? card("Созданные графики", history(items)) : "");
  }
  function renderLoanPreview(q) {
    creditQuote = q;
    renderOutput(`
      ${summary([["Без страховки", cents(q.without_insurance)], ["Со страховкой", cents(q.with_insurance)]])}
      ${planTable(q.schedule)}
      ${policyText(q.terms)}
      <form data-pl-form="loanConfirm">
        <label class="pl-check"><input type="checkbox" name="insured">Добавить страховку за ${cents(q.premium)}</label>
        <strong data-pl-total>Итого ${cents(q.without_insurance)}</strong>
        ${confirm("Согласен с выбранным вариантом и редакцией №" + q.terms.version)}
        ${submit("Создать учебный график")}
      </form>`);
  }
  function showLoan(state, latest = state.revision) {
    loan = state;
    maxRevision = latest;
    const due = state.schedule[state.revision - 1];
    const insurance = state.insured ? state.premium : 0;
    const revisions = Array.from({ length: latest }, (_, i) =>
      `<option value="${i + 1}"${state.revision === i + 1 ? " selected" : ""}>График №${i + 1}${i + 1 === latest ? " · текущий" : ""}</option>`
    ).join("");
    const payment = !due ? "<p>Учебный долг полностью погашен.</p>" :
      `<form data-pl-form="repay">
        <label>В основной долг, ₽
          <input name="principal" required inputmode="decimal" value="${decimal(due.principal)}" maxlength="12">
        </label>
        <p class="hint">На дату ${day(due.date)} ${state.revision === state.months ? "внесите весь остаток." : "можно внести меньше плана или погасить долг досрочно."} Проценты за месяц составят ${cents(due.interest)}.</p>
        ${action("fillRemainder", "Подставить весь остаток")}
        <b data-pl-repay-total>Платёж с процентами ${cents(due.due)}</b>
        ${submit("Учесть учебный платёж")}
      </form>`;
    body.innerHTML = card("График погашения", `
      <p>Кредит ${cents(state.amount)} · ${percent(state.rate_bps)} годовых · ${state.months} мес.</p>
      <label class="pl-revision">Выбрать версию<select data-pl-revision>${revisions}</select></label>
      ${summary([
        ["Остаток долга", cents(state.remaining)],
        ["Следующая дата", state.next_date ? day(state.next_date) : "Погашено"],
        ["Проценты за весь срок", cents(state.total - state.amount - insurance)],
        ["Всего с учётом платежей", cents(state.total)],
      ])}
      <p>${state.insured ? "Включена страховка " + cents(insurance) : "Без страховки"} · Условия №${state.terms.version}</p>
      ${planTable(state.schedule)}
      ${state.revision === latest ? payment : '<p class="hint">Вы просматриваете прошлую версию. Для оплаты выберите текущую.</p>'}
      <div class="work-actions">${action("loanList", "К расчётам и истории")}</div>`);
    body.scrollIntoView({ block: "start" });
  }
  function riskScreen() {
    body.innerHTML = card("Хватает ли дохода на новый платёж", `
      <p>Учебное правило проверяет порог в 50% дохода и остаток после расходов.
        Это пример объяснимого решения, без оценки кредитоспособности.</p>
      <form data-pl-form="risk" data-draft>
        <div class="pl-fields">
          ${field("Доход в месяц, ₽", "income", "90000")}
          ${field("Расходы без кредитов, ₽", "expenses", "35000")}
          ${field("Текущие платежи, ₽", "obligations", "20000")}
          ${field("Новый платёж, ₽", "payment", "12000")}
        </div>
        ${submit("Оценить нагрузку")}
      </form>${output()}`);
  }
  function showRisk(result) {
    const explanations = {
      HIGH_LOAD: "Сумма текущих и нового платежей больше половины дохода.",
      CASH_GAP: "После расходов и всех платежей денег не хватает.",
      WITHIN_LIMITS: "Платежи не превышают половины дохода, остаток неотрицательный.",
    };
    renderOutput(`
      ${summary([["Доля дохода на платежи", percent(result.ratio_bps)], ["Остаток в месяц", cents(result.free)]])}
      <p>Версия правил ${esc(result.version)}. Порог проверяется до округления.</p>
      ${result.codes.map((code) => `<p><b>${esc(code)}</b> · ${esc(explanations[code])}</p>`).join("")}`);
  }
  function cashScreen() {
    body.innerHTML = card("Сравнить накопления при смене ставки", `
      <p>Посмотрите, как меняется рост суммы по месяцам. Это модель, без прогноза доходности.</p>
      <form data-pl-form="cash" data-draft>
        <div class="pl-fields">
          ${field("Начальная сумма, ₽", "amount", "100000")}
          ${months("Срок, мес.", "months", 12)}
          ${field("Ставка в год, %", "rate", "10")}
          ${field("Новая ставка в год, %", "changed", "14")}
          ${months("С какого месяца", "change_month", 5)}
        </div>
        ${submit("Сравнить сценарии")}
      </form>${output()}`);
  }
  function showCash(x) {
    const initial = x.inputs.amount;
    const baseline = [initial, ...x.base], alternative = [initial, ...x.changed];
    const range = Math.max(1, baseline.at(-1) - initial, alternative.at(-1) - initial);
    const points = (series) => series.map((v, i) =>
      `${8 + (i * 384) / (series.length - 1)},${110 - (v - initial) * 100 / range}`
    ).join(" ");
    renderOutput(`
      ${summary([
        ["Исходный итог", cents(x.base.at(-1))],
        ["После смены ставки", cents(x.changed.at(-1))],
        ["Разница", (x.difference > 0 ? "+" : "") + cents(x.difference)],
      ])}
      <p class="hint">От начальной суммы ${cents(initial)} до конца срока в ${x.inputs.months} мес.</p>
      <svg class="pl-chart" viewBox="0 0 400 120" role="img" aria-label="Рост накоплений по месяцам. Значения доступны в таблице ниже.">
        <path d="M8 10H392M8 60H392M8 110H392" stroke="#dbe4f4" />
        <polyline points="${points(baseline)}" fill="none" stroke="#3758dc" stroke-width="3"/>
        <polyline points="${points(alternative)}" fill="none" stroke="#04785d" stroke-width="3" stroke-dasharray="7 4"/>
      </svg>
      <div class="pl-key"><b>Базовая ${percent(x.inputs.rate_bps)}</b>
      <b>Новая ${percent(x.inputs.changed_bps)} с месяца №${x.inputs.change_month}</b></div>
      <p>${esc(x.assumptions)}</p>
      <details class="pl-rows"><summary>По месяцам</summary>
        ${table(["Месяц", "Базовая", "Новая", "Разница"], x.base.map((v, i) =>
          [i + 1, cents(v), cents(x.changed[i]), cents(x.changed[i] - v)]
        ), "Расчёт накоплений")}</details>`);
  }
  function fxScreen() {
    body.innerHTML = card("Обмен по учебному курсу", `
      <p>Курс вымышленный, действует 90 секунд. Комиссия отсутствует.</p>
      <form data-pl-form="fxPreview" data-draft>
        <div class="pl-fields">
          ${field("Отдаю, ₽", "amount", "10000")}
          <label>Получаю<select name="currency"><option>EUR</option><option>USD</option></select></label>
        </div>
        ${submit("Запросить курс")}
      </form>${output()}`);
  }
  function renderFX(q) {
    fxQuote = q;
    renderOutput(`
      ${summary([["Отдаю · российские рубли (RUB)", cents(q.amount)], [q.currency==="USD"?"Получаю · доллары США (USD)":"Получаю · евро (EUR)", foreign(q.foreign, q.currency)]])}
      <p>1 ${esc(q.currency)} = ${cents(q.rate)} · Курс от ${time(q.at)}<br>Действует до ${time(q.expires)}</p>
      <form data-pl-form="fxConfirm">
        ${confirm("Я проверил курс и обе суммы")}
        ${submit("Подтвердить учебный обмен")}
      </form>`);
    expiry = setTimeout(() => {
      if (lab.isConnected && fxQuote === q) {
        fxQuote = null;
        find("[data-pl-output]").textContent = "Курс истёк. Запросите новый и подтвердите суммы повторно.";
      }
    }, (q.expires - q.at) * 1000);
  }
  function consentScreen(state, items) {
    const entries = (collection, fallback) => !collection.length
      ? `<p class="hint">${fallback}</p>`
      : `<div class="pl-records">${collection.map((item) =>
          `<div><small>${time(item.at)}</small><p>${esc(item.body)}</p></div>`
        ).join("")}</div>`;
    const t = state.terms;
    body.innerHTML = card("Редакции учебных условий", `
      ${policyText(t)}
      <form data-pl-form="terms" data-version="${t.version}">
        ${field("Новый взнос за страховку, от 0,01 до 10%", "premium", decimal(t.insurance_bps))}
        <p class="hint">Изменение действует только для ваших будущих расчётов.</p>
        ${submit("Создать новую редакцию")}
      </form>`) +
      card("Принятые согласия", `
        <form data-pl-form="history">
          <label>Номер редакции<input name="version" type="number" min="1" placeholder="Все редакции" inputmode="numeric"></label>
          ${submit("Найти согласия")}
        </form>
        <div data-pl-history>${history(items)}</div>`) +
      card("Рассылка в учебном разделе", `
        <p>Реклама ${state.marketing ? "включена" : "выключена"}. Квитанции сохраняются при любом выборе.
          Отправки за пределы раздела нет.</p>
        <div class="work-actions">
          ${action("toggleAd", state.marketing ? "Отказаться от рекламы" : "Получать рекламу", state.marketing ? "0" : "1")}
          ${action("campaign", "Проверить рассылку")}
        </div>
        <h4>Служебные квитанции</h4>${entries(state.receipts, "Подтвердите учебный обмен или создайте график.")}
        <h4>Полученная реклама</h4>${entries(state.promotions, "Рекламных сообщений пока нет.")}`);
  }
  function practiceScreen(state, reports) {
    const question = (q, i) => `<fieldset><legend>${i + 1}. ${esc(q.text)}</legend>
      ${q.answers.map((answer, k) =>
        `<label class="pl-check"><input type="radio" name="answer${i}" value="${k}" required>${esc(answer)}</label>`
      ).join("")}</fieldset>`;
    const assignments = state.practice.map((task) =>
      card("Задание от " + task.mentor, `
        <p>Все персонажи вымышлены. Только наставник ${esc(task.mentor)} увидит результат.</p>
        <form data-pl-form="answers" data-id="${esc(task.id)}">
          ${state.questions.map(question).join("")}
          ${submit("Отправить ответы наставнику")}
        </form>`)
    ).join("");
    const noTasks = card("Учебные задания", `
      <p>Новых заданий нет. Для старта наставник с ролью HR назначает практикум по вашему логину
        <b>${esc(data.user.name)}</b>. После назначения обновите раздел.</p>
      <div class="work-actions">${action("reloadPractice", "Обновить задания")}</div>`);
    const report = (x) => `<div><b>${esc(x.student)}</b>
      <small>Назначено ${time(x.created)}</small>
      ${x.submitted == null ? "Ждём ответы" :
        `<span>Верно ${x.score} из ${state.questions.length} · ${time(x.submitted)}</span>
        ${x.corrections.map((n) => `<p>Разберите вместе вопрос №${n}. ${esc(state.questions[n - 1].text)}</p>`).join("")}`}
      </div>`;
    const mentor = state.mentor ?
      card("Назначить практикум", `
        <p>Участник разберёт три ситуации про страховку, валютный курс и рассылки. Результат увидите только вы.</p>
        <form data-pl-form="invite">
          ${field("Логин участника", "student", "", 'maxlength="40" autocapitalize="off" autocomplete="off" spellcheck="false"')}
          ${submit("Назначить задание")}
        </form>
        <h4>Мои участники</h4>
        <div class="work-actions">${action("reloadPractice", "Обновить результаты")}</div>
        <div class="pl-records">${reports.map(report).join("") || "<p>Пока никого нет.</p>"}</div>`) : "";
    body.innerHTML = mentor + (assignments || (mentor ? "" : noTasks));
  }

  async function tokenScreen() {
    const rewards = await request("/rewards");
    const funds = rewards.mentor ? await request("/collections") : [];
    const integer = (label,name,value,max=10000,min=0) =>
      field(label,name,value,'type="number" min="'+min+'" max="'+max+'" step="1"');
    const entry = (label,name) => field(label,name,"",'maxlength="64"');
    const activity = (path, fields, text) =>
      '<form data-pl-form="tokens" data-path="' + esc(path) + '"><div class="pl-fields">' +
      fields + '</div>' + submit(text) + '</form>';
    const market=await request("/market");
    const verdict={waiting:"Ожидаются оценки",disputed:"Расхождение · отложено до согласования",check:"Эталон · проверить",clear:"Эталон · пропустить"};
    const studies=rewards.mentor ? card("Независимая оценка учебного случая",
       activity("/peer-review",entry("Второй наставник","peer")+entry("Ситуация без личных данных","title"),"Предложить пример")+
       market.studies.map(x=>"<p>"+esc(x.title)+" · "+verdict[x.result]+"</p>"+
          (x.my_vote?"Вы ответили":activity("/peer-review/"+x.id+"/check","","Требуется проверка")+
          activity("/peer-review/"+x.id+"/clear","","Допустить"))).join("")):"";
    const selectTask=name=>'<label>Поручение<select name="'+name+'">'+rewards.review.map(x=>'<option value="'+x.id+'">'+esc(x.student)+' · '+esc(x.title)+'</option>').join("")+'</select></label>';
    const swap=market.swaps.map(x=>card("Предложение обмена",'<p>'+esc(x.task_a)+' · '+x.amount+' ↔ '+esc(x.task_b)+' · '+x.amount+'</p>'+
      (x.signed?"Ваш ответ получен":activity("/swaps/"+x.id+"/accept","","Согласиться"))+
      activity("/swaps/"+x.id+"/decline","","Отклонить"))).join("");
    const shop=card("Учебная лавка и общие проекты",'<p>С каждого поручения после распределения доступны только жетоны на покупки в группе наставника. Одна покупка или один взнос на позицию. При недоборе к сроку взнос вернётся автоматически.</p>'+
      Object.entries(market.funds).map(([name,balance])=>'<p>'+esc(name)+' · осталось '+balance+'</p>').join("")+
      (rewards.mentor?activity("/market",entry("Позиция","title")+
      '<label>Вид<select name="type"><option value="item">Товар</option><option value="project">Общий проект</option></select></label>'+
      integer("Цена или цель сбора","goal",10,1000000,1)+integer("Количество, только для товаров","stock",1,1000,1)+integer("Срок в днях","days",7,30,1),"Предложить группе"):"")+
      market.offers.map(x=>{
        const isProject=x.kind==="project",path="/market/"+x.id;
        return "<h4>"+esc(x.title)+" · "+esc(x.mentor)+"</h4><p>До "+new Date(x.until*1000).toLocaleDateString("ru-RU")+" · "+
         (isProject?"Получено "+x.total+" из "+x.goal+(x.refund?" · взносы возвращены":" · остаток "+x.remaining):"Цена "+x.goal+" · осталось "+x.left)+
         (x.expired?" · приём закрыт":"")+"</p>"+
         (x.can_buy?activity(path+"/claim",entry("Объясните выбор","reason")+(isProject?integer("Взнос","amount",1,1000000,1):'<input type="hidden" name="amount" value="'+x.goal+'">'),isProject?"Внести жетоны":"Купить за жетоны"):"")+
         (x.can_spend&&x.remaining?activity(path+"/spend",entry("Покупка или задача","reason")+integer("Сумма","amount",1,x.remaining,1),"Учесть расход"):"")+
         x.outcomes.map(r=>"<p>"+esc(r.title)+" · "+r.amount+"</p>").join("")+
         (x.result?"<p>Решение по остатку · "+esc(x.result)+"</p>":"")+
         (x.can_vote?activity(path+"/vote/save","","В резерв")+activity(path+"/vote/gift","","На подарок"):"");
      }).join("")+"<h4>Три недавних решения за неделю</h4>"+market.choices.map(x=>"<p>"+esc(x.title)+" · "+esc(x.reason)+"</p>").join(""));
    const mine = rewards.assigned.map(x => {
      const heading = esc(x.title) + " · " + x.amount + " жетонов";
      if (!x.approved) return "<h4>"+heading+"</h4>Ожидает подтверждения";
      if (x.gift!=null) return "<h4>"+heading+"</h4>" +
        summary([["На покупки",x.amount-x.gift-x.dream],["В подарок",x.gift],["На мечту",x.dream],["Доплата наставника",x.bonus]]);
      return "<h4>"+heading+"</h4><p>На покупки останется разница. Доплата к мечте · " +
        x.bonus_percent + "% с округлением вниз. Распределить можно один раз.</p>" +
        activity("/rewards/"+x.id+"/allocate",integer("В подарок","gift",0,x.amount) +
          integer("На мечту","dream",0,x.amount),"Разложить по конвертам");
    }).join("");
    body.innerHTML = studies + swap + shop + card("Мои жетоны",mine || "<p>Ждём учебного поручения от наставника.</p>") +
      (rewards.mentor ? card("Учебные поручения", (rewards.review.length>1 ? activity("/swaps",selectTask("first")+selectTask("second"),"Предложить обмен"):"")+
        activity("/rewards",entry("Логин ученика","student") + entry("Поручение","title") +
          '<label>Второй наставник · по желанию<input name="reviewer" maxlength="40"></label>' +
          integer("Жетонов","amount",100,10000,1)+integer("Доплата к мечте, %","bonus_percent",50,100),
          "Назначить") + rewards.review.map(x => activity("/rewards/"+x.id+"/approve",
            "<p>"+esc(x.student)+" · "+esc(x.title)+" · "+x.amount+" жетонов</p>", "Подтвердить выполнение")).join("")) +
        card("Сборы учебной группы", activity("/collections",entry("Цель","title")+integer("Жетонов","target",100,1000000,1),"Создать сбор") +
          funds.map(f => "<h4>"+esc(f.title)+"</h4>" + summary([["Цель",f.target],["Взносы",f.total],["Назначено",f.reserve],["Свободно",f.available],["Сверх цели",f.excess]]) +
            (f.excess ? "<p>Организатору нужно согласовать применение излишка. Он исключён из доступной суммы.</p>":"") +
            f.entries.map(x => "<p>"+esc(x.label)+" · "+(x.kind==="reserve"?"резерв":"взнос")+" "+x.amount+"</p>").join("")+
            activity("/collections/"+f.id,entry("Условное имя или покупка","label")+
              '<label>Действие<select name="kind"><option value="contribute">Учесть взнос</option><option value="reserve">Назначить на покупку</option></select></label>'+
              integer("Жетонов","amount",1,1000000,1),"Записать")).join("")) : "");
  }
  async function show(tab) {
    resetOffer();
    for (const button of lab.querySelectorAll("[data-pl-tab]")) {
      button.setAttribute("aria-pressed", String(button.dataset.plTab === tab));
    }
    body.innerHTML = "<p>Загружаем…</p>";
    switch (tab) {
      case "pressure": case "atm": case "gifts":
        await PracticeDesk[tab](body);
        break;
      case "tokens":
        await tokenScreen();
        break;
      case "scenarios":
        MangoCalculators.open(body);
        break;
      case "loan":
        loanScreen(await request("/agreements"));
        break;
      case "risk":
        riskScreen();
        break;
      case "cash":
        cashScreen();
        break;
      case "fx":
        fxScreen();
        break;
      case "consent":
        consentScreen(await request(), await request("/agreements"));
        break;
      case "practice": {
        const overview = await request();
        practiceScreen(overview, overview.mentor ? await request("/practice/results") : []);
        break;
      }
    }
  }
  async function work(operation) {
    if (busy) return;
    busy = true;
    const alert = root.closest(".work")?.querySelector("#work-alert");
    if (alert) alert.textContent = "";
    // Keep the displayed inputs consistent with the in-flight preview.
    const controls = Array.from(lab.querySelectorAll("input:enabled,select:enabled,button:enabled"));
    controls.forEach((control) => { control.disabled = true; });
    body.setAttribute("aria-busy", "true");
    try {
      await operation();
    } catch (error) {
      if (lab.isConnected) {
        if (error.status === 409) resetOffer();
        fail(error);
      }
    } finally {
      body.removeAttribute("aria-busy");
      controls.forEach((control) => { control.disabled = false; });
      busy = false;
    }
  }

  async function processForm(form, d) {
    switch (form.dataset.plForm) {
      case "tokens": {
        for (const key of ["gift","dream","bonus_percent","amount","target","days","goal","stock"]) if (key in d) d[key] = Number(d[key]);
        if ("reviewer" in d && !d.reviewer) delete d.reviewer;
        if ("kind" in d) {
          form.dataset.key ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), v => v.toString(16).padStart(2,"0")).join("");
          d.key = form.dataset.key;
        }
        await request(form.dataset.path,d);
        await show("tokens");
        break;
      }
      case "loanPreview":
        renderLoanPreview(await request("/loans/preview", {
          amount: amount(d.amount), rate_bps: rate(d.rate), months: Number(d.months), first_due: d.first_due,
        }));
        break;
      case "loanConfirm": {
        const accepted = await request("/loans/confirm", {
          offer: creditQuote.offer, insured: Boolean(d.insured), accepted: Boolean(d.accepted),
        });
        resetOffer();
        showLoan(accepted);
        message("График и согласие сохранены.");
        break;
      }
      case "repay":
        showLoan(await request("/loans/" + loan.id + "/repay", {
          principal: amount(d.principal), revision: loan.revision,
        }));
        message("График пересчитан. Предыдущая версия сохранена.");
        break;
      case "risk":
        showRisk(await request("/risk", {
          income: amount(d.income), expenses: amount(d.expenses, true),
          payment: amount(d.payment), obligations: amount(d.obligations, true),
        }));
        break;
      case "cash":
        showCash(await request("/cashflow", {
          amount: amount(d.amount), months: Number(d.months), rate_bps: rate(d.rate),
          changed_bps: rate(d.changed), change_month: Number(d.change_month),
        }));
        break;
      case "fxPreview":
        renderFX(await request("/fx/preview", { amount: amount(d.amount), currency: d.currency }));
        break;
      case "fxConfirm": {
        const receipt = await request("/fx/confirm", {
          offer: fxQuote.offer, accepted: Boolean(d.accepted),
        });
        resetOffer();
        renderOutput(`<p>Учебный обмен подтверждён ${time(receipt.accepted_at)}.</p>
          ${summary([["Сумма обмена", cents(receipt.amount)], ["Результат", foreign(receipt.foreign, receipt.currency)]])}
          <p class="hint">Квитанция сохранена в разделе «Условия и сообщения».</p>`);
        break;
      }
      case "history": {
        const query = d.version ? "?version=" + encodeURIComponent(d.version) : "";
        find("[data-pl-history]").innerHTML = history(await request("/agreements" + query));
        break;
      }
      case "terms": {
        const bps = rate(d.premium);
        if (bps < 1 || bps > 1000) throw Error("Введите процент от 0,01 до 10.");
        const policy = await request("/terms", {
          version: Number(form.dataset.version), insurance_bps: bps,
        });
        await show("consent");
        message("Сохранена редакция №" + policy.version + ".");
        break;
      }
      case "invite":
        await request("/practice/invite", { student: d.student.trim().toLowerCase() });
        await show("practice");
        message("Задание доступно участнику.");
        break;
      case "answers": {
        const answers = Object.values(d).map(Number);
        await request("/practice/submit", { id: form.dataset.id, answers });
        await show("practice");
        message("Наставник получил ответы.");
        break;
      }
    }
  }

  lab.addEventListener("submit", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const form = e.target;
    const d = Object.fromEntries(new FormData(form));
    work(() => processForm(form, d));
  });
  lab.addEventListener("input", (e) => {
    const field = e.target;
    if (field.closest("form[data-draft]")) resetOffer();
    if (field.name === "insured" && creditQuote) {
      field.form.elements.accepted.checked = false;
      const cost = field.checked ? creditQuote.with_insurance : creditQuote.without_insurance;
      find("[data-pl-total]").textContent = "Итого " + cents(cost);
    }
    if (field.name === "principal" && field.form?.querySelector("[data-pl-repay-total]")) {
      const output = find("[data-pl-repay-total]");
      try {
        output.textContent = "Платёж с процентами " + cents(
          amount(field.value) + loan.schedule[loan.revision - 1].interest
        );
      } catch {
        output.textContent = "Проверьте сумму основного долга.";
      }
    }
  });
  lab.addEventListener("change", (e) => {
    if (e.target.matches("[data-pl-revision]")) {
      const n = Number(e.target.value);
      work(async () =>
        showLoan(await request("/loans/" + loan.id + "?revision=" + n), maxRevision)
      );
    }
  });
  lab.addEventListener("click", (e) => {
    const b = e.target.closest("[data-pl-action],[data-pl-tab]");
    if (!b) return;
    work(async () => {
      if (b.dataset.plTab) return show(b.dataset.plTab);
      switch (b.dataset.plAction) {
        case "loanOpen":
          showLoan(await request("/loans/" + b.dataset.value));
          break;
        case "loanList":
          await show("loan");
          break;
        case "fillRemainder": {
          const input = find("input[name=principal]");
          input.value = decimal(loan.remaining);
          input.dispatchEvent(new Event("input", { bubbles: true }));
          break;
        }
        case "toggleAd":
          await request("/notifications", { enabled: b.dataset.value === "1" });
          await show("consent");
          message(b.dataset.value === "1" ? "Учебная рассылка включена." : "Учебная рассылка выключена.");
          break;
        case "campaign": {
          const result = await request("/campaign", {});
          await show("consent");
          message(result.delivered ? "Проверочное сообщение добавлено." : "Подписка выключена. Реклама не доставлена.");
          break;
        }
        case "reloadPractice":
          await show("practice");
          break;
      }
    });
  });
  await work(() => show("loan"));
}
