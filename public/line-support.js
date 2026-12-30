"use strict";

// Re-open the specific assignment on every action. A visit carries no payment authority.
function lineThread(t, mine) {
  const l = t.line;
  if (!l) return "";
  const v = l.visit,
    i = l.incident,
    buttons = [];
  const action = (name, label, ...args) =>
    buttons.push(choose("line-" + name, label, [t.id, ...args].join("/")));
  let html = l.reference
    ? "<p>Оплата зачислена · " + esc(l.reference) + "</p>"
    : "";
  if (l.line_restored)
    html +=
      "<p>Доступ подтверждён при проверке · " + stamp(l.line_restored) + "</p>";
  else if (l.next_check)
    html += "<p>Следующая проверка линии · " + stamp(l.next_check) + "</p>";
  if (i) {
    html += `<p><strong>Авария № ${i.id} · ${esc(i.node)}</strong><br>
      Начало — ${stamp(i.opened)}<br>Прогноз — ${stamp(i.expected)}<br>
      ${i.restored ? "Работы завершены — " + stamp(i.restored) : "Восстановление пока не подтверждено"}</p>`;
    if (i.restored && !t.closed)
      html += "<p>Обращение осталось открытым. Проверьте линию отдельно.</p>";
    if (l.editable && !i.restored) action("restore", "Работы завершены", i.id);
  }
  if (l.editable && !t.closed && (!i || i.restored)) {
    action("outage", "Новая авария", i?.id || "");
    if (l.active?.length) action("link", "Связать с аварией");
  }
  if (v) {
    html += `<p><strong>Наряд ${esc(v.code)}</strong><br>${esc(v.street_mask)}
      <br>Визит — ${stamp(v.slot)} – ${stamp(v.end)}</p>`;
    if (v.active) {
      html +=
        "<p>Сверьте номер с нарядом мастера. Отметка не разрешает списание. Не называйте коды из СМС.</p>";
      if (v.confirmed)
        html += "<p>Клиент сверил наряд · " + stamp(v.confirmed) + "</p>";
      else if (mine) action("check", "Наряд совпадает", v.code, "confirm");
      if (mine || l.editable)
        action("check", "Отозвать наряд", v.code, "revoke");
    } else
      html += v.revoked ? "<p>Наряд отозван</p>" : "<p>Срок наряда истёк</p>";
  }
  if (l.editable) {
    if (l.call)
      action(
        "visit",
        v?.active ? "Перенести визит" : "Назначить визит",
        l.call,
        v?.code || "",
      );
    else
      html +=
        "<p>Для визита начните звонок с причиной «Запрос в поддержку» и дождитесь отметки клиента.</p>" +
        choose("safety", "Проверка звонка");
  }
  if (!t.closed) buttons.push(choose("thread", "Обновить данные", t.id));
  return (
    '<section class="line-report"><strong>Домашний интернет · демо</strong>' +
    html +
    '<div class="actions">' +
    buttons.join("") +
    "</div></section>"
  );
}

async function lineAction(name, id) {
  const [tid, key, extra] = id.split("/");
  const apply = async (body) => {
    if (await threadRequest("line-support/" + tid + "/" + name, body))
      await showThread(tid);
  };
  const back = choose("thread", "Назад к обращению", tid);
  const timeInput = (label) =>
    field(label, "time", 'type="datetime-local" required');
  const seconds = (v) => Math.floor(new Date(v).getTime() / 1000);
  if (name === "visit")
    return dialog(
      "Визит мастера",
      "<p>Укажите только первые буквы улицы. Номер дома и квартиры не нужны. Интервал визита — 2 часа. Старый наряд утратит силу.</p>" +
        field(
          "Улица · 1–3 буквы",
          "street",
          'required maxlength="3" pattern="[а-яА-ЯёЁa-zA-Z]{1,3}"',
        ) +
        timeInput("Начало визита по местному времени") +
        back,
      "Оформить учебный наряд",
      (d) =>
        apply({
          slot: seconds(d.time),
          street: d.street,
          call: +key,
          previous: extra || null,
        }),
    );
  if (name === "check") {
    if (extra === "confirm") return apply({ code: key, action: extra });
    return dialog("Отозвать наряд " + key + "?", back, "Отозвать", () =>
      apply({ code: key, action: extra }),
    );
  }
  if (name === "outage")
    return dialog(
      "Авария на узле",
      field(
        "Код узла, например NW-12",
        "node",
        'required pattern="[a-zA-Z]{1,5}\\x2d[0-9]{1,5}" maxlength="11"',
      ) +
        timeInput("Ожидаемое восстановление по местному времени") +
        back,
      "Создать и привязать",
      (d) =>
        apply({
          node: d.node,
          expected: seconds(d.time),
          previous: key ? +key : null,
        }),
    );
  if (name === "link") {
    const t = await threadRequest("support/" + tid);
    if (!t) return;
    if (!t.line?.active?.length) return showThread(tid);
    const choices = Object.fromEntries(
      t.line.active.map((i) => [
        i.id,
        "№ " + i.id + " · " + i.node + " · прогноз " + stamp(i.expected),
      ]),
    );
    return dialog(
      "Привязать к аварии",
      selectBox("Узел", "incident", choices) + back,
      "Привязать",
      (d) =>
        apply({ incident: +d.incident, previous: t.line.incident?.id ?? null }),
    );
  }
  if (name === "restore")
    return dialog(
      "Завершить работы по аварии № " + key + "?",
      "<p>Отметка будет видна всем затронутым клиентам. Индивидуальные обращения останутся открытыми.</p>" +
        back,
      "Подтвердить восстановление узла",
      () => apply({ incident: +key }),
    );
}

function lineCitation(source) {
  if (!source?.available)
    return "<p>Актуальной инструкции нет. Обращение остаётся у оператора для ручного разбора.</p>";
  const scope = source.status
    ? " · статус «" + esc(states[source.status] || source.status) + "»"
    : "";
  return `<a class="line-guide" href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${esc(source.source_name)} · редакция ${esc(source.revision)}</a>${scope}`;
}

// Never leave a stale confirmation badge in a customer's open dialog.
// Keep any text the customer is composing outside this card intact.
function watchLineVisit(t) {
  const card = modal.querySelector(".line-report");
  const visible = () => modal.open && card?.isConnected;
  function invalidate(reason) {
    if (visible())
      card.innerHTML =
        "<p>" +
        esc(reason) +
        "</p>" +
        choose("thread", "Проверить заново", t.id);
  }
  async function poll() {
    if (!visible()) return;
    try {
      const visits = await api(
        "line-support/visits",
        undefined,
        data.owner,
        AbortSignal.timeout(5000),
      );
      if (
        !visits.some((v) => v.ticket === t.id && v.code === t.line.visit.code)
      )
        return invalidate(
          "Этот наряд больше не действует. Сверьте данные перед визитом.",
        );
      if (visible()) setTimeout(poll, 5000);
    } catch {
      invalidate("Статус наряда недоступен. Дождитесь проверки.");
    }
  }
  setTimeout(poll, 5000);
}
