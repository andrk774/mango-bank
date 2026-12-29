"use strict";

// A mounted panel belongs to one session and selected shop.
async function operationalAssurance(root, filters = {}) {
  const actor = data.user.name,
    owner = data.owner,
    canCheck = !!owner && data.rights.includes("check"),
    canOperate = data.roles.includes("ops"),
    current = () => root.isConnected && data?.user.name === actor && data.owner === owner,
    call = (path, body) => api(path, body, owner),
    show = (value, suffix = "") => value == null ? "—" : esc(Number(value).toLocaleString("ru-RU", { maximumFractionDigits: 2 })) + suffix,
    metric = (label, value) => `<div><strong>${value}</strong>${esc(label)}</div>`,
    card = (heading, body) => `<section class="work-panel"><h3>${esc(heading)}</h3>${body}</section>`;
  root.innerHTML = '<p role="status">Загружаем наблюдения и качество данных…</p>';
  const [quality, queue, metrics] = await Promise.all([
    call("data-quality?" + new URLSearchParams(filters)),
    canCheck ? call("operations/exhausted-checks") : null,
    canOperate ? call("operations/slo") : null,
  ]);
  if (!current()) return;
  const issues = {
    unpaired_transfer: "Нарушена парность перевода",
    missing_transfer_request: "Нет исходного запроса перевода",
    missing_import_batch: "Нет исходного пакета импорта",
    possible_duplicate_import: "Возможный повтор строки импорта",
  };
  const sources = (part, journal = false) => {
    const warning = part.issues.map((entry) =>
      `<p class="hint">Строка #${esc(entry.source_id)} · ${esc(issues[entry.reason] || entry.reason)}${entry.severity === "warning" ? " · требуется проверка" : ""}</p>`,
    ).join("");
    return `<p>Строк: ${part.rows.length}. Сумма за период: <b>${rub(part.total, true)}</b>.</p>${warning || '<p>Проверяемых расхождений не найдено.</p>'}
      <details><summary>Первичные строки · до 25</summary>${part.rows.slice(0, 25).map((row) =>
        `<p>#${esc(row.id)} · ${esc(row.day)} · ${rub(row.amount, true)} ${row.transfer ? btn("guardReceipt", "Квитанция", null, "link", row.tx) : ""}${journal ? `<button type="button" class="link" data-oa-journal="${esc(row.id)}">Открыть запись</button>` : ""}</p>`,
      ).join("") || '<p>Нет строк за период.</p>'}</details>`;
  };
  const slo = metrics ? card("HTTP и очередь", `
    <p>Локальные наблюдения: ${esc(stamp(metrics.window_start))} — ${esc(stamp(metrics.window_end))}.</p>
    <div class="lab-metrics">${metric("Запросов", show(metrics.requests))}${metric("Ответов 5xx", show(metrics.server_errors))}${metric("p95", show(metrics.p95_ms, " мс"))}${metric("p99", show(metrics.p99_ms, " мс"))}</div>
    <p>Без 5xx: ${show(metrics.http_without_5xx_ratio == null ? null : metrics.http_without_5xx_ratio * 100, "%")}. Эта доля включает 4xx и описывает HTTP, а не успешность оплат.</p>
    <p>В очереди: ${show(metrics.pending_jobs)}. Возраст старейшего задания: ${show(metrics.oldest_job_age_seconds, " с")}. Последний heartbeat: ${show(metrics.worker_age_seconds, " с назад")}.</p>
    <p>${metrics.sufficient_observation ? "Набрано локальное окно наблюдений." : "Данных для полного окна наблюдений недостаточно."}${metrics.window_truncated ? " Достигнут лимит хранения, часть окна усечена." : ""}${metrics.collection_gap_observed ? " При сборе были пропуски." : ""}</p>
    <p class="hint">${metrics.targets.status.startsWith("operator_configured") ? "Настроенные ориентиры для стенда:" : "Ориентиры — гипотеза для учебного стенда, ещё не принятая цель:"} p95 ≤ ${show(metrics.targets.p95_ms, " мс")}, p99 ≤ ${show(metrics.targets.p99_ms, " мс")}. Внешняя доступность здесь не подтверждается.</p>
    ${metrics.worker_alerts.filter((item) => !item.closed).map(() => '<p role="status">Worker давно не отправлял heartbeat. Проверьте процесс и повторите наблюдение после восстановления.</p>').join("")}`) : "";
  const incidents = (deskData?.admin?.incidents || []).filter((entry) => !entry.closed && [entry.owner, entry.backup].includes(actor) && entry.area === "payment");
  const jobs = canCheck ? card("Остановленные проверки", queue.checks.length ? queue.checks.map((job) => `
    <div class="deskitem" data-oa-job="${esc(job.id)}"><div><b>Счёт ${esc(job.id)}</b>
    <small>Исчерпан лимит повторов · попыток ${show(job.tries)} · последняя ${esc(stamp(job.last_attempt))}</small>
    ${job.incident ? `<small>Инцидент #${esc(job.incident)} · ${esc(job.incident_owner)}${job.incident_closed ? " · закрыт" : ""}</small>` : ""}
    <p>Будет запланировано чтение статуса уже созданного платежа. Новый счёт или перевод не создаётся.</p>
    ${canOperate && incidents.length ? `<label>Связать с инцидентом<select data-oa-incident><option value="">Без новой связи</option>${incidents.map((entry) => `<option value="${entry.id}">#${entry.id} · ${esc(entry.owner)}</option>`).join("")}</select></label>` : ""}</div>
    <button type="button" class="secondary" data-oa="resume" data-ref="${esc(job.id)}">Возобновить проверку</button></div>`).join("") : '<p>Проверок с исчерпанным лимитом повторов нет.</p>') : "";
  const merchant = quality.merchant ? card("Счета магазина", `
    <p>Режим: ${esc(quality.merchant.mode)}. Счетов: ${show(quality.merchant.counts.issued)}. К проверке: ${show(quality.merchant.counts.review)}.</p>
    <p>Подтверждённый итог: <b>${rub(quality.merchant.net, true)}</b>. Счета с неизвестным итогом: ${show(quality.merchant.unknown_net)}.</p>
    <details><summary>Источники · до 25</summary>${quality.merchant.rows.slice(0, 25).map((row) => `<p>Счёт ${esc(row.id)} · ${rub(row.amount, true)}${row.issues.length ? " · " + esc(row.issues.join("; ")) : ""} ${btn("detail", "Открыть счёт", null, "link", row.id)}</p>`).join("") || '<p>Счетов за период нет.</p>'}</details>`) : "";
  root.innerHTML = `<div class="actions"><button type="button" class="secondary" data-oa="refresh">Обновить наблюдения</button></div>
    <p role="status" data-oa-status></p>${slo}${jobs}
    ${card("Качество и источники", `<form data-oa-filters><div class="actions"><label>С<input type="date" name="start" value="${esc(quality.filters.start)}" required></label><label>По<input type="date" name="end" value="${esc(quality.filters.end)}" required></label><label>Режим счетов<select name="mode">${Object.entries({ demo: "Демо", test: "Тест", live: "Рабочие счета" }).map(([value, label]) => `<option value="${value}" ${quality.filters.mode === value ? "selected" : ""}>${label}</option>`).join("")}</select></label></div><button class="secondary" type="submit">Построить отчёт</button></form><p>Период: ${esc(quality.filters.start)} — ${esc(quality.filters.end)}. Срез: ${esc(stamp(quality.observed_at))}.</p><p>Демо-счёт, личный журнал и счета магазина проверяются отдельно. Их суммы не складываются. Отчёт отражает текущее состояние строк.</p><p><small>Версия среза: ${esc(quality.revision.slice(0, 16))}</small></p>`)}
    ${card("Демо-счёт", sources(quality.ledger))}${card("Личный журнал", sources(quality.journal, true))}${merchant}`;
  root.querySelector('[data-oa="refresh"]').onclick = () => operationalAssurance(root, filters).catch(fail);
  root.querySelector("[data-oa-filters]").onsubmit = (event) => {
    event.preventDefault();
    if (current()) operationalAssurance(root, Object.fromEntries(new FormData(event.currentTarget))).catch(fail);
  };
  root.querySelectorAll("[data-oa-journal]").forEach((button) => {
    button.onclick = async () => {
      if (!current() || button.disabled) return;
      button.disabled = true;
      try {
        const id = button.dataset.oaJournal;
        const result = await call("find", { source: "entries", exact: id, literal: true });
        if (!current() || !button.isConnected) return;
        const entry = result.items.find((row) => row.ref === id);
        if (!entry) throw Error("Запись больше недоступна. Обновите отчёт.");
        dialog("Запись № " + id, item(entry.title, entry.detail) + item("Дата", entry.day) + item("Сумма", rub(entry.amount, true)));
      } catch (error) {
        if (current()) fail(error);
      } finally {
        button.disabled = false;
      }
    };
  });
  root.querySelectorAll('[data-oa="resume"]').forEach((button) => {
    button.onclick = async () => {
      if (!current() || button.disabled) return;
      button.disabled = true;
      try {
        const value = button.closest("[data-oa-job]").querySelector("[data-oa-incident]")?.value;
        await call("bills/" + encodeURIComponent(button.dataset.ref) + "/resume-check", value ? { incident: Number(value) } : {});
        if (!current()) return;
        await operationalAssurance(root, filters);
        if (current()) root.querySelector("[data-oa-status]").textContent = "Проверка статуса запланирована. Итог появится после ответа провайдера.";
      } catch (error) {
        if (current()) fail(error);
      } finally {
        button.disabled = false;
      }
    };
  });
}
