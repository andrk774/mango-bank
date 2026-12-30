"use strict";

// All mutations use the same signed-in profile and shop scope as the main desk.
window.renderBankSafety = async function renderBankSafety(root) {
  const [x, visits] = await Promise.all([
    api("safety"),
    api("line-support/visits", undefined, data.owner, AbortSignal.timeout(5000))
      .catch(() => null),
  ]);
  if (!root.isConnected) return;
  const actor = data.user.name;
  const fixed = new Map();
  const reasons = {
    login: "Проверка входа",
    transfer: "Проверка перевода",
    support: "Запрос в поддержку",
  };
  const shifts = { day: "Дневная", night: "Ночная" };
  const answers = {
    reconcile: "Сверить статус",
    deduplicate: "Исключить повтор события",
    monitor: "Проверить задержку и оповещение",
    restrict: "Отозвать доступ",
    restore: "Проверить восстановление в отдельной базе",
  };
  const when = (sec) => new Date(sec * 1000).toLocaleString("ru-RU");
  const card = (title, content, id) =>
    `<section class="hub-card" id="safe-${id}"><h2>${title}</h2>${content}</section>`;
  const hint = (text) => `<p class="hub-muted">${esc(text)}</p>`;
  const pick = (label, name, options) =>
    `<label>${label}<select name="${name}">${Object.entries(options)
      .map(
        ([value, title]) =>
          `<option value="${esc(value)}">${esc(title)}</option>`,
      )
      .join("")}</select></label>`;
  function form(path, caption, body, fields = "", style = "secondary") {
    const id = fixed.size;
    fixed.set(String(id), { path, body });
    return `<form data-safe="${id}" data-operation="${path}">${fields}
      <button type="submit" class="${style}">${esc(caption)}</button>
      <div role="alert"></div></form>`;
  }
  function calls() {
    const list = x.calls
      .map(
        (a) => `<div data-expires="${a.expires}">
      <b>№ ${a.ticket} · ${esc(reasons[a.reason])}</b>
      <p>Звонок до ${esc(when(a.expires))}</p>
      ${a.acknowledged ? hint("Клиент отметил звонок") : ""}
      ${a.reason === "support" ? choose("thread", "Обращение № " + a.ticket, a.ticket) : ""}
      ${
        a.mine && a.acknowledged
          ? ""
          : form("calls", a.mine ? "Отметить звонок" : "Завершить звонок", {
              ticket: a.ticket,
              call: a.id,
              action: a.mine ? "acknowledge" : "finish",
            })
      }
      </div>`,
      )
      .join("");
    const open = x.tickets.filter(
      (t) => !x.calls.some((a) => a.ticket === t.id),
    );
    const create = open.length
      ? form(
          "calls",
          "Начать проверку на 10 минут",
          { action: "start" },
          pick(
            "Назначенное обращение",
            "ticket",
            Object.fromEntries(open.map((t) => [t.id, "№ " + t.id])),
          ) + pick("Причина", "reason", reasons),
        )
      : "";
    return card(
      "Проверка звонка",
      hint("Не сообщайте коды из СМС. Отметка о звонке не разрешает перевод.") +
        (list || hint("Активных проверок нет")) +
        create +
        '<button class="link" type="button" data-act="safety">Обновить статус</button>',
      "calls",
    );
  }
  function risk() {
    const list = x.reviews
      .map(
        (a) => `<div><b>${esc(rub(a.amount))} → @${esc(a.recipient)}</b>
      ${hint(when(a.created))}${form("recheck", "Проверить заново", { key: a.key, action: "preview" })}
      ${form("recheck", "Отменить заявку", { key: a.key, action: "cancel" })}</div>`,
      )
      .join("");
    return card(
      "Проверка перевода",
      (list
        ? hint(
            "Во время проверки риска пропала связь. Деньги не списаны. Для перевода потребуется новое подтверждение.",
          ) + list
        : hint("Нет переводов с незавершённой оценкой риска.")) +
        '<button class="link" type="button" data-act="transferStatus">История операций</button>',
      "risk",
    );
  }
  function disputes() {
    const options = Object.fromEntries(
      x.debits.map((t) => [
        t.tx,
        t.day + " · " + rub(-t.amount) + " · " + t.tx.slice(0, 7),
      ]),
    );
    return card(
      "Спор по списанию",
      hint(
        "Создадим обращение и соберём обезличенный чек с хронологией. Повторная выгрузка сохранит номер обращения.",
      ) +
        (x.debits.length
          ? form(
              "dispute",
              "Скачать пакет JSON",
              {},
              pick("Учебное списание", "tx", options),
            )
          : hint("Списаний пока нет")),
      "dispute",
    );
  }
  function shop() {
    const profile = x.shop[0];
    const status = !profile
      ? "Проверка условий ещё не подключена."
      : profile.approved_by
        ? "Приём учебных оплат разрешён."
        : "Домен и компания на проверке. Новые учебные оплаты приостановлены.";
    return card(
      "Допуск магазина",
      hint(status) +
        hint(
          "Первая подача и изменение реквизитов приостановят учебный приём оплат до решения другого сотрудника. Возвраты останутся доступны.",
        ) +
        form(
          "shop",
          "Отправить на проверку",
          { revision: profile?.revision || 0 },
          field(
            "Домен",
            "domain",
            'placeholder="shop.example.org" required maxlength="253"',
            profile?.domain || "",
          ) +
            field(
              "Юридическое лицо",
              "company",
              'placeholder="Учебная компания" required minlength="2" maxlength="80"',
              profile?.company || "",
            ),
        ) +
        (x.paid.length
          ? form(
              "refund",
              "Вернуть учебный платёж",
              {},
              pick(
                "Оплаченный счёт",
                "bill",
                Object.fromEntries(
                  x.paid.map((b) => [
                    b.id,
                    when(b.created) +
                      " · " +
                      rub(b.amount) +
                      " · " +
                      b.id.slice(0, 7),
                  ]),
                ),
              ) +
                '<label><input required type="checkbox"> Подтверждаю полный возврат</label>',
            )
          : ""),
      "shop",
    );
  }
  function limit() {
    const g = x.group;
    return card(
      "Лимит группы",
      hint(
        "Учебный резерв общий для всех филиалов текущего магазина. Резервы не меняют баланс.",
      ) +
        (x.merchant
          ? form(
              "group",
              "Сохранить общий лимит",
              {},
              field(
                "Лимит, ₽",
                "ceiling",
                'inputmode="decimal" required',
                g ? String(g.ceiling / 100) : "",
              ),
            )
          : "") +
        (g
          ? `<p>В резерве ${esc(rub(g.reserved))} · свободно ${esc(rub(g.free))}</p>` +
            form(
              "reserve",
              "Зарезервировать",
              { key: key() },
              field(
                "Филиал",
                "branch",
                'minlength="2" maxlength="64" required',
              ) + amount(),
            ) +
            g.items
              .map((r) =>
                form(
                  "cancel",
                  "Освободить резерв",
                  { key: r.k },
                  hint(
                    r.branch + " · " + rub(r.amount) + " · " + r.k.slice(0, 7),
                  ),
                ),
              )
              .join("")
          : ""),
      "limit",
    );
  }
  function deposits() {
    const close = x.deposits
      .map((d) => {
        if (d.last === "9999-12-31")
          return hint(
            "Достигнута последняя дата календаря. Начислено " + rub(d.interest),
          );
        const next = new Date((d.last || d.opened) + "T00:00:00Z");
        if (d.last) next.setUTCDate(next.getUTCDate() + 1);
        const day = next.toISOString().slice(0, 10);
        return form(
          "deposit/close",
          "Закрыть день " + day,
          { key: d.k, day },
          hint(
            d.opened +
              " · " +
              rub(d.principal) +
              " · " +
              d.bps / 100 +
              "% · дней " +
              d.days +
              " · начислено " +
              rub(d.interest),
          ),
        );
      })
      .join("");
    return card(
      "Учебный вклад",
      hint(
        "Начисляем простые проценты за каждый день, начиная с открытия. Учитываем 365 или 366 дней в году и округляем до копейки. Баланс не меняется.",
      ) +
        form(
          "deposit",
          "Открыть учебный вклад",
          { key: key() },
          amount() +
            field(
              "Годовая ставка, %",
              "rate",
              'inputmode="decimal" required',
              "10",
            ) +
            field(
              "Дата открытия",
              "opened",
              'type="date" required min="0001-01-01" max="9999-12-31"',
              data.today,
            ),
        ) +
        close,
      "deposit",
    );
  }
  function drills() {
    return card(
      "Контрольные упражнения",
      x.drills
        .map((d) => {
          const label = "<h3>Инцидент № " + d.id + "</h3>";
          if (!d.assignee)
            return (
              label +
              form(
                "drill",
                "Назначить другой смене",
                { incident: d.id, action: "assign" },
                hint("Исполнитель — @" + d.backup) +
                  pick("Моя смена", "shift", shifts),
              )
            );
          if (d.closed) return label + hint("Пройдено " + when(d.closed));
          return (
            label +
            hint(
              "Назначено @" +
                d.assignee +
                " · " +
                shifts[d.next_shift] +
                " смена",
            ) +
            (d.reason ? hint(d.reason) : "") +
            (d.assignee === actor
              ? form(
                  "drill",
                  "Проверить решение",
                  { incident: d.id, shift: d.next_shift },
                  pick(esc(d.question), "action", answers),
                )
              : "")
          );
        })
        .join(""),
      "drills",
    );
  }
  root.innerHTML =
    '<div class="hub-grid">' +
    risk() +
    calls() +
    card("Проверка мастера",
      hint("Откройте обращение и сравните номер наряда с документом мастера. Проверка не разрешает оплату.") +
      (visits?.length
        ? visits.map((v) => hint(v.street_mask + " · " + when(v.slot)) +
          choose("thread", "Проверить наряд · № " + v.ticket, v.ticket)).join("")
        : hint(visits ? "Нет назначенных визитов" : "Наряды не проверены. Повторите запрос.")) +
      choose("safety", "Обновить визиты"), "visits") +
    disputes() +
    deposits() +
    (x.merchant ? shop() : "") +
    (x.merchant || x.group ? limit() : "") +
    (x.to_approve.length
      ? card(
          "Проверка магазинов",
          x.to_approve
            .map((t) =>
              form(
                "shop",
                "Разрешить учебные оплаты",
                {
                  approve_for: t.owner,
                  revision: t.revision,
                  domain: t.domain,
                  company: t.company,
                },
                hint(
                  t.company +
                    " · " +
                    t.domain +
                    " · @" +
                    t.owner +
                    " · редакция " +
                    t.revision,
                ),
              ),
            )
            .join(""),
          "approvals",
        )
      : "") +
    (x.drills.length ? drills() : "") +
    "</div>";

  // Refresh the active badge when the assigned operator ends the call.
  let badge = root.querySelector("#safe-calls");
  async function watchCalls() {
    if (!badge.isConnected) return;
    try {
      const updated = await api("safety");
      if (!badge.isConnected) return;
      if (JSON.stringify(updated.calls) !== JSON.stringify(x.calls)) {
        x.calls = updated.calls;
        x.tickets = updated.tickets;
        badge.outerHTML = calls();
        badge = root.querySelector("#safe-calls");
        if (!x.calls.length) return;
      }
    } catch {
      if (badge.isConnected)
        badge.textContent = "Статус звонка недоступен. Обновите страницу.";
      return;
    }
    if (badge.isConnected) window.setTimeout(watchCalls, 5000);
  }
  if (x.calls.length) window.setTimeout(watchCalls, 5000);

  async function submit(e) {
    e.preventDefault();
    e.stopPropagation();
    const f = e.target;
    const btn = f.querySelector("button[type=submit]");
    if (btn.disabled) return;
    btn.disabled = true;
    const err = f.querySelector('[role="alert"]');
    err.textContent = "";
    const { path, body } = fixed.get(f.dataset.safe);
    try {
      const values = Object.fromEntries(new FormData(f));
      if (values.ticket) values.ticket = Number(values.ticket);
      if ("ceiling" in values)
        values.ceiling = money(values.ceiling, 1000000000);
      if ("amount" in values) values.amount = money(values.amount, 1000000000);
      if (path === "deposit") {
        values.principal = values.amount;
        if (
          !/^\d{1,3}(?:[,.]\d{1,2})?$/.test(values.rate) ||
          Number(values.rate.replace(",", ".")) <= 0 ||
          Number(values.rate.replace(",", ".")) > 100
        )
          throw Error("Введите ставку от 0,01 до 100 процентов.");
        values.bps = money(values.rate, 10000);
        delete values.amount;
        delete values.rate;
      }
      if (path === "shop" && values.domain)
        values.domain = values.domain.trim().toLowerCase();
      const r = await api(
        "safety/" + path,
        { ...values, ...body },
        data.owner,
        payTimeout(),
      );
      if (!f.isConnected) return;
      let toast = "Изменения сохранены";
      if (path === "dispute") {
        const url = URL.createObjectURL(
          new Blob([JSON.stringify(r, null, 2)], { type: "application/json" }),
        );
        const a = document.createElement("a");
        a.download = "mango-dispute-" + r.ticket + ".json";
        a.href = url;
        a.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        return message("Обращение № " + r.ticket);
      }
      if (path === "recheck") {
        if (body.action === "preview") {
          f.outerHTML = form(
            "recheck",
            "Подтвердить перевод",
            { key: body.key, action: "confirm", expected: r.expected },
            hint(r.label + " · @" + r.recipient) +
              (r.warning ? hint(r.warning) : "") +
              (r.helper ? hint("Нужно второе подтверждение") : ""),
            "primary",
          );
          return;
        }
        toast = r.review
          ? "Деньги не списаны. Проверка ещё недоступна."
          : r.cancelled
            ? "Заявка отменена"
            : r.hold
              ? "Перевод на паузе"
              : r.pending
                ? "Запрос отправлен помощнику"
                : "Перевод выполнен";
      }
      if (path === "drill" && r.reason) toast = r.reason;
      if (path === "deposit/close") toast = "Начислено " + rub(r.interest);
      const area = f.closest("section").id;
      await renderBankSafety(root);
      const active = root.querySelector("#" + area);
      if (active) {
        active.tabIndex = -1;
        active.focus({ preventScroll: true });
        active.scrollIntoView({ block: "nearest" });
      }
      message(toast);
    } catch (error) {
      if (f.isConnected)
        err.textContent =
          error.status || error.name === "Error"
            ? error.message
            : "Ответ не получен. Сначала обновите статус и проверьте историю.";
    } finally {
      btn.disabled = false;
    }
  }
  root.onsubmit = submit;
};
