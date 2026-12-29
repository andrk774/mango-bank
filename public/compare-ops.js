"use strict";

// Only render capabilities returned by the server for the current session.
window.compareOps = async function compareOps(root) {
  const box = document.createElement("section");
  box.className = "mco";
  box.setAttribute("aria-label", "Партнёры и контроль");
  root.replaceChildren(box);
  const request = (path = "", payload) => api("compare/ops" + path, payload);
  const time = (at) =>
    new Date(at * 1000).toLocaleString("ru-RU", {
      dateStyle: "short",
      timeStyle: "short",
    });
  const day = (s) => esc(s.split("-").reverse().join("."));
  const stat = (name, value) =>
    `<div><small>${esc(name)}</small><b>${esc(value)}</b></div>`;
  const tag = (text, ok) =>
    `<span class="mco-tag ${ok ? "mco-ok" : ""}">${esc(text)}</span>`;
  const check = (text) =>
    `<label class="mco-check"><input type="checkbox" name="approved" required>${esc(text)}</label>`;
  const submit = (text, style = "primary") =>
    `<button type="submit" class="${style}">${esc(text)}</button><div role="alert"></div>`;
  const form = (
    action,
    item,
    body,
  ) => `<form data-mco="${action}" data-provider="${esc(item.provider)}"
    data-revision="${esc(item.revision)}" data-code="${esc(item.code)}">${body}</form>`;
  const details = (
    title,
    content,
    expanded = false,
  ) => `<details ${expanded ? "open" : ""}>
    <summary>${esc(title)}</summary>${content}</details>`;
  let panel;
  let pending = false;
  let watch;

  function provider(p) {
    const row = p.onboarding;
    const live = row?.tariff === panel.tariff && row.tested;
    const preview = p.sample;
    const state = !row
      ? "1 · Условия"
      : row.tariff !== panel.tariff
        ? "Тариф изменился"
        : live
          ? "Активен"
          : "2 · Проверка";
    const start = !row
      ? form(
          "review",
          p,
          `<label>Владелец магазина<input name="merchant" placeholder="Логин" required maxlength="40"
        autocomplete="off" pattern="[a-z][a-z0-9_.\\-]{1,39}"></label>` +
            check(
              "Условия проверены, разрешаю этому партнёру доступ к сводным отчётам",
            ) +
            submit("Подтвердить условия", "secondary"),
        )
      : `<p>Владелец @${esc(row.merchant)} · ${esc(row.tariff)}</p>
       <small>Согласовано ${time(row.reviewed)}</small>` +
        (row.tariff !== panel.tariff
          ? "<p>Отключите и повторно проверьте условия.</p>"
          : row.tested
            ? `<p>Проверка ${time(row.tested)}<br>Итог проверки ${esc(rub(row.test_total))}</p>
          <small>Учебная квитанция · ${esc(row.receipt)}</small>`
            : form("probe", row, submit("Проверить тестовую заявку"))) +
        details(
          "Отключить партнёра",
          form(
            "disconnect",
            row,
            check("Закрыть отчёты и остановить все кампании партнёра") +
              submit("Подтвердить отключение", "secondary"),
          ),
        );
    return `<article class="mco-card">
      <div class="mco-row"><h3>${esc(p.title)}</h3>${tag(state, live)}</div>
      ${
        preview
          ? `<p>${(preview.rate_bps / 100).toLocaleString("ru-RU")} % годовых ·
        к возврату ${esc(rub(preview.without))}</p>`
          : "<p>Тариф недоступен</p>"
      }
      <small>Выборов за 30 дней · ${p.activity?.recent || 0}</small>
      <p>${p.activity ? "Последний выбор · " + time(p.activity.last_choice) : "Выборов пока нет"}</p>
      ${start}</article>`;
  }

  function publisher() {
    const options = panel.providers.filter(
      (p) => p.onboarding?.tested && p.onboarding.tariff === panel.tariff,
    );
    if (!options.length)
      return "<p>Для публикации нужна успешная тестовая заявка.</p>";
    return details(
      "Создать рекламную кампанию",
      form(
        "campaign",
        {},
        `
      <div class="mco-grid">
        <label>Партнёр<select name="partner">${options
          .map(
            (p) =>
              `<option value="${esc(p.provider)}">${esc(p.title)} · @${esc(p.onboarding.merchant)}</option>`,
          )
          .join("")}</select></label>
        <label>Окончание включительно, UTC<input type="date" required min="${esc(panel.today)}"
          name="ends" value="${esc(panel.today)}"></label>
        <label>Расходы на кампанию, ₽<input name="cost" maxlength="11" inputmode="decimal"
          placeholder="0,00" required></label>
      </div>
      <label>Заголовок<input name="title" maxlength="60" required></label>
      <label>Согласованный текст<input name="material" maxlength="180" required></label>
      <small>Ответственный @${esc(data.user.name)}. Материалы увидят пользователи Mango Compare.
        Не добавляйте персональные данные.</small>
      ${check("Материалы согласованы. Опубликовать в блоке рекламы")}
      ${submit("Опубликовать")}
    `,
      ),
    );
  }

  function report(a) {
    const m = a.metrics;
    const ads = a.live
      ? tag("В эфире", true)
      : tag(a.stopped ? "Остановлена" : "Снята");
    const partner = a.provider_title;
    const stats = !m
      ? "<p>Сводка откроется после трёх разных посетителей.</p>"
      : `<div class="mco-metrics">
        ${stat("Сравнения", m.sessions)}${stat("Посетители", m.visitors)}${stat("Выборы партнёра", m.choices)}
        ${
          panel.providers
            ? stat("Новые", m.acquired) +
              stat("За привлечение", m.cac == null ? "—" : rub(m.cac)) +
              stat(
                "Вернулись через месяц",
                m.mature
                  ? m.returned +
                      " из " +
                      m.mature +
                      " · " +
                      (m.returned / m.mature).toLocaleString("ru-RU", {
                        style: "percent",
                        maximumFractionDigits: 1,
                      })
                  : m.acquired
                    ? "Идёт наблюдение"
                    : "—",
              )
            : ""
        }
      </div>`;
    const control = panel.providers
      ? `
      <p>@${esc(a.manager)} · ${time(a.created)} · расходы ${esc(rub(a.cost))}</p>
      <small>${esc(a.code)} · магазин @${esc(a.merchant)}</small>
      ${
        a.live
          ? details(
              "Снять с публикации",
              form(
                "stop",
                a,
                check("Убрать объявление из Mango Compare") +
                  submit("Остановить", "secondary"),
              ),
            )
          : ""
      }`
      : "";
    return `<article class="mco-card"><div class="mco-row"><h3>${esc(a.title)}</h3>${ads}</div>
      <small>${esc(partner)} · до ${day(a.ends)} включительно</small>
      <p>${esc(a.material)}</p>${stats}${control}</article>`;
  }

  function monitor(info) {
    return `<div class="mco-row"><h3>Контроль событий</h3>${tag(
      info.stale ? "Нет сигнала" : "На связи",
      !info.stale,
    )}</div>
      <p>Контрольная запись в журнале · ${info.last ? time(info.last) : "ожидается"}</p>
      ${info.stale ? '<p class="mco-error" role="alert">За последние три минуты нет актуального сигнала. Проверьте фоновую службу и часы сервера.</p>' : ""}
      <p>Здесь видны переводы, которые попали на проверку в первые 30 минут после входа с другой меткой браузера.
        Смена метки возможна при очистке cookie. Показываем до 20 событий за 30 дней.</p>
      ${
        info.signals.length
          ? info.signals
              .map(
                (s) =>
                  `<div class="mco-row mco-signal"><b>${time(s.at)}</b><span>Через ${s.lag} с после входа</span></div>`,
              )
              .join("")
          : "<small>Совпадений нет</small>"
      }`;
  }

  function refreshMonitor() {
    const target = box.querySelector("[data-mco-monitor]");
    if (!target) return;
    const update = async () => {
      if (!target.isConnected) return;
      try {
        const next = await request("/pulse");
        if (!target.isConnected) return;
        target.innerHTML = monitor(next);
      } catch (err) {
        if (!target.isConnected) return;
        if ([401, 403, 409].includes(err.status)) {
          box.textContent = err.message;
          return;
        }
        target.innerHTML =
          '<p class="mco-error" role="alert">Связь с мониторингом потеряна. Повтор через 30 секунд.</p>';
      }
      watch = setTimeout(update, 30000);
    };
    watch = setTimeout(update, 30000);
  }

  async function load() {
    clearTimeout(watch);
    panel = await request();
    if (!box.isConnected) return;
    box.innerHTML = `
      <div class="mco-row"><h2>Партнёры и контроль</h2>
        <button class="secondary" type="button" data-mco-refresh>Обновить</button></div>
      ${panel.monitor ? `<section data-mco-monitor class="mco-card">${monitor(panel.monitor)}</section>` : ""}
      ${
        panel.providers
          ? `
        <div><h3>Подключение партнёров</h3>
        <p>Тарифы от ${day(panel.updated)} · ${esc(panel.tariff)}.
        Пробная заявка на 100 000 ₽ на год без страховки рассчитывается здесь.
        Платежей и внешних запросов нет.</p>
        <small>Изменения доступны первые пять минут после входа.</small></div>
        <div class="mco-grid">${panel.providers.map(provider).join("")}</div>
        ${publisher()}`
          : ""
      }
      ${
        panel.campaigns
          ? `<h3>Кампании · до 100 последних</h3>
        ${
          panel.providers
            ? `<p>Стоимость привлечения — расходы на одного нового пользователя.
          Источник берём при первом сравнении. Возврат считаем с 30-го до 37-го дня
          после него, только за полностью прошедшее окно.</p>`
            : ""
        }
        ${panel.campaigns.map(report).join("") || "<p>Кампаний пока нет.</p>"}`
          : ""
      }`;
    refreshMonitor();
  }

  box.addEventListener("click", async (e) => {
    if (pending || !e.target.closest("[data-mco-refresh]")) return;
    pending = true;
    try {
      await load();
    } catch (err) {
      box.textContent = err.message;
    } finally {
      pending = false;
    }
  });

  // Changing the linked merchant or the creative invalidates the prior review.
  box.addEventListener("input", (e) => {
    const f = e.target.closest("form[data-mco]");
    if (f && e.target.name !== "approved") {
      f.elements.approved.checked = false;
    }
  });

  box.addEventListener("submit", async (e) => {
    const f = e.target;
    if (!f.matches("form[data-mco]")) return;
    e.preventDefault();
    e.stopPropagation();
    if (pending || !box.isConnected) return;
    const { mco, provider, revision, code } = f.dataset;
    const fields = Object.fromEntries(new FormData(f));
    const button = f.querySelector("button");
    pending = button.disabled = true;
    let completed = false;
    try {
      let payload = { provider, revision };
      if (mco === "review")
        payload = {
          provider,
          merchant: fields.merchant,
          tariff: panel.tariff,
          approved: !!fields.approved,
        };
      if (mco === "campaign") {
        const p = panel.providers.find((p) => p.provider === fields.partner);
        const cost = /^0([,.]0{1,2})?$/.test(fields.cost)
          ? 0
          : money(fields.cost, 1000000000);
        f.dataset.request ||= key();
        payload = {
          provider: p.provider,
          revision: p.onboarding.revision,
          request_id: f.dataset.request,
          title: fields.title,
          material: fields.material,
          cost,
          ends: fields.ends,
          approved: !!fields.approved,
        };
      }
      if (mco === "stop") payload = { code };
      await request("/" + mco, payload);
      completed = true;
      if (box.isConnected) await load();
      if (box.isConnected) message("Изменения сохранены");
    } catch (err) {
      if (completed || [401, 403].includes(err.status)) {
        box.textContent = completed
          ? "Сохранено. Откройте отчёты заново для обновления."
          : err.message;
      } else {
        f.querySelector("[role=alert]").textContent = err.message;
      }
    } finally {
      pending = button.disabled = false;
    }
  });
  await load();
};
