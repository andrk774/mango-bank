"use strict";

// The colour is a profile preference. Previewing a colour has no server side effects.
const bankCard = (() => {
  const designs = { ocean: "Ocean", lagoon: "Lagoon", sunset: "Sunset" };
  const order = Object.keys(designs);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const lowPower = Boolean(
    navigator.deviceMemory && navigator.deviceMemory <= 2,
  );
  const logo = `<svg viewBox="0 0 48 48"><path fill="white" fill-rule="evenodd" d="M27 10C14 10 3 21 3 32c0 8 6 13 15 13 13 0 25-12 25-23C43 13 36 9 27 10ZM17 21a2 2 0 0 0 0 4h15a2 2 0 0 0 0-4ZM14 28a2 2 0 0 0 0 4h15a2 2 0 0 0 0-4ZM22 9C18 1 9 0 5 3c1 7 8 11 17 6Zm3 0c2-8 11-10 18-8-3 6-8 9-18 8Z"/></svg>`;
  const face = `<svg class="card-art" viewBox="0 0 500 315" preserveAspectRatio="none">
    <path fill="var(--tide)" opacity=".34" d="M0 33Q42 2 165 39T380 29T500 36V315H0Z"/>
    <path fill="var(--foam)" opacity=".38" d="M0 72Q56 59 172 81T363 63T500 68V315H0Z"/>
    <path fill="var(--tide)" opacity=".7" d="M0 105C130 80 150 185 286 107C362 57 432 117 500 98V315H0Z"/>
    <path fill="var(--deep)" opacity=".35" d="M0 144Q61 105 151 136T296 143C384 117 388 184 500 138V315H0Z"/>
    <path fill="var(--tide)" opacity=".68" d="M0 160C150 230 148 139 260 171S403 240 500 174V315H0Z"/>
    <path fill="var(--deep)" opacity=".5" d="M0 253C116 170 179 312 307 233S423 231 500 221V315H0Z"/>
    <path fill="var(--deep)" opacity=".56" d="M0 260Q70 223 173 266T350 257T500 279V315H0Z"/>
    <g fill="none" stroke="#fff" stroke-width=".42" opacity=".28">
    ${Array.from({ length: 28 }, (_, i) => `<path d="M0 ${80 + i * 6}C160 ${150 + i * 7} 253 ${215 - i * 5} 500 ${28 + i * 8}"/>`).join("")}
    </g></svg>`;
  const chip = `<svg class="card-chip" viewBox="0 0 110 85">
    <path d="M1 28h32l14-13V0m17 0v15l13 13h32M1 56h32l14 14v15m17 0V70l13-14h32M33 28v28m44-28v28M1 42h32m44 0h32M47 15h17M47 70h17" stroke="#84602c" stroke-width="1.75" fill="none"/></svg>`;
  const seal = `<svg class="card-seal" viewBox="0 0 120 68" fill="none" stroke="white">
    ${Array.from({ length: 16 }, (_, i) => `<ellipse cx="${30 + 4 * i}" cy="34" rx="21" ry="29" transform="rotate(${i * 6 - 45} ${30 + 4 * i} 34)"/>`).join("")}</svg>`;
  const wave = `<svg class="card-wave" aria-hidden="true" viewBox="0 0 640 160" preserveAspectRatio="none" fill="none" stroke="currentColor">
    ${Array.from({ length: 22 }, (_, i) => `<path d="M0 ${56 + i * 3}C138 ${204 - i * 8} 320 ${-80 + i * 12} 490 ${60 + i * 2}S610 ${56 + i} 640 70" opacity="${(22 - i) / 28}"/>`).join("")}</svg>`;
  function render(suffix, kind, design = "ocean") {
    const demo = kind === "demo",
      detail = kind === "detail";
    const digits = /^\d{4}$/.test(suffix) ? suffix : "••••";
    const tag = demo ? "div" : "button";
    const props = demo
      ? 'aria-hidden="true"'
      : `type="button" ${detail ? "" : 'data-act="card"'} aria-label="${detail ? "Перевернуть карту" : "Открыть карту"} •••• ${digits}"`;
    const style = Object.hasOwn(designs, design) ? design : "ocean";
    return `<${tag} class="plastic" data-design="${style}" ${props}>
      <span class="card-body" aria-hidden="true">
        <span class="card-side card-front">${face}
          <span class="card-brand">${logo}Mango Bank</span>
          <svg class="card-signal" viewBox="0 0 36 42" fill="none" stroke="white" stroke-linecap="round" stroke-width="3.4"><path d="M5 15q4 6 0 12M12 11q6 10 0 20M19 7q8 14 0 28M26 3q10 18 0 36"/></svg>
          ${chip}
          <span class="card-number"><span>••••</span><span>••••</span><span>••••</span><span>${digits}</span></span>
          ${detail ? '<span class="card-cap" hidden></span>' : ""}
          ${!demo && data.user.frozen ? '<span class="card-frozen">Заморожена</span>' : ""}
          <span class="card-series">${designs[style]} · DEMO</span>${seal}
        </span>
        ${
          detail
            ? `<span class="card-side card-back"><span class="card-band"></span>
          <span class="card-back-label">${data.user.frozen ? "Карта заморожена" : "Карта активна"}</span>
          <span class="card-limits">Загружаем лимиты…</span></span>`
            : ""
        }
      </span>
    </${tag}>`;
  }

  function attachTilt(el, swipe) {
    let start,
      suppress = false;
    const center = () => {
      for (const name of ["--pitch", "--yaw", "--light"])
        el.style.removeProperty(name);
    };
    el.addEventListener("pointerdown", (e) => {
      if (!e.isPrimary || e.button !== 0) return;
      suppress = false;
      start = { x: e.clientX, y: e.clientY };
      el.setPointerCapture(e.pointerId);
    });
    el.addEventListener("pointermove", (e) => {
      if (
        !e.isPrimary ||
        reduced.matches ||
        lowPower ||
        (!start && e.pointerType !== "mouse")
      )
        return;
      const r = el.getBoundingClientRect();
      const rel = (n) => Math.min(1, Math.max(0, n));
      const x = rel((e.clientX - r.left) / r.width),
        y = rel((e.clientY - r.top) / r.height);
      el.style.setProperty("--pitch", (0.5 - y) * 22 + "deg");
      el.style.setProperty("--yaw", (x - 0.5) * 29 + "deg");
      el.style.setProperty("--light", x * 120 - 10 + "%");
    });
    el.addEventListener("pointerup", (e) => {
      if (!start || !e.isPrimary) return;
      const dx = e.clientX - start.x,
        dy = e.clientY - start.y;
      suppress = Math.hypot(dx, dy) > 9;
      if (swipe && Math.abs(dx) > 42 && Math.abs(dx) > 1.5 * Math.abs(dy))
        swipe(dx < 0 ? 1 : -1);
      start = null;
      center();
    });
    el.addEventListener("pointerleave", center);
    el.addEventListener("pointercancel", () => {
      start = null;
      center();
    });
    el.addEventListener("click", (e) => {
      if (e.detail && suppress) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
      suppress = false;
    });
  }

  function loginArt() {
    return `<div class="card-scene${lowPower ? " still" : ""}">${wave}${render("0248", "demo")}
      ${lowPower ? "" : '<button type="button" class="card-motion" aria-label="Остановить анимацию" title="Остановить анимацию"></button>'}</div>`;
  }
  function visibility() {
    document
      .querySelector(".card-scene")
      ?.classList.toggle("sleeping", document.hidden);
  }
  document.addEventListener("visibilitychange", visibility);
  function loginReady() {
    visibility();
    const control = document.querySelector(".card-motion");
    if (!control) return;
    control.onclick = () => {
      const paused = control.parentElement.classList.toggle("still");
      control.title = paused ? "Включить анимацию" : "Остановить анимацию";
      control.setAttribute("aria-label", control.title);
    };
  }

  async function readLimits(stage) {
    const label = stage.querySelector(".card-limits");
    try {
      const limits = await api(
        "transfer-controls",
        undefined,
        data.owner,
        payTimeout(),
      );
      if (
        ![limits.daily, limits.spent, limits.minute].every(Number.isSafeInteger)
      )
        throw Error();
      if (!stage.isConnected) return;
      if(limits.daily && !hidden) {
        const cap=stage.querySelector(".card-cap");
        cap.hidden=false;
        const meter=document.createElement("progress");
        meter.max=limits.daily;
        meter.value=Math.max(0,limits.daily-limits.spent);
        cap.textContent="Лимит · "+rub(meter.value);
        cap.append(meter);
        bankAccess.updateMeter(meter);
      }
      label.textContent = `За день · ${limits.daily ? rub(limits.daily) : "лимит не задан"}\n${limits.daily ? "Осталось · " + rub(Math.max(0, limits.daily - limits.spent)) : "Отправлено · " + rub(limits.spent)}\nПауза за минуту · ${limits.minute ? rub(limits.minute) : "не задана"}`;
    } catch {
      label.textContent = "Лимиты недоступны. Откройте карту повторно.";
    }
    if(stage.isConnected) {
      const summary=modal.querySelector(".card-readable");
      if(summary)summary.textContent=label.textContent;
    }
    if (stage.isConnected && stage.dataset.back === "true")
      stage.setAttribute("aria-label", backLabel(stage));
  }
  const backLabel = (el) =>
    el.querySelector(".card-back").innerText + " · Показать лицевую сторону";
  function open() {
    const frozen = !!data.user.frozen;
    const active = data.card_design;
    dialog(
      "Моя демо-карта",
      `
      <div class="card-editor${lowPower ? " flat" : ""}">
        <div class="cardbox">${render(data.user.suffix, "detail", active)}</div>
        <div class="card-controls">
          <button type="button" aria-label="Предыдущий дизайн" class="card-prev">${icon("ChevronRight")}</button>
          <button type="button" class="card-flip">${icon("ArrowRightLeft", 17)}<span>Показать оборот</span></button>
          <button type="button" aria-label="Следующий дизайн" class="card-next">${icon("ChevronRight")}</button>
        </div>
        <div class="card-options" role="group" aria-label="Оформление карты">
          ${order.map((id) => `<button type="button" data-design="${id}"><span aria-hidden="true">${icon("Check", 18)}</span>${designs[id]}</button>`).join("")}
        </div>
        <div class="card-selection" role="status"></div>
        <button type="button" class="primary card-apply">Применить дизайн</button>
      </div>
      <div class="card-status">
        <b>${frozen ? "Карта заморожена" : "Карта активна"}</b>
        ${btn("guardSettings", "Лимиты", "Settings", "link")}
      </div>
      <details><summary>Лимиты крупным шрифтом</summary><p class="card-readable">Загружаем лимиты…</p></details>
      ${btn("atelier","Ателье карты","CreditCard","secondary")}
      <p class="card-help">Заморозка блокирует исходящие демо-переводы. Входящие остаются доступны. Можно смотреть историю и выставлять счета магазина. Если подошёл срок автоперевода, расписание встанет на паузу. Разморозка не снимает экстренную остановку.</p>`,
      frozen ? "Разморозить" : "Заморозить",
      async () => {
        await api("card", { frozen: !frozen });
        await changed(frozen ? "Карта активна" : "Карта заморожена");
      },
    );
    const box = modal.querySelector(".card-editor");
    const stage = box.querySelector(".plastic");
    const frontLabel = stage.getAttribute("aria-label");
    const apply = box.querySelector(".card-apply");
    const flip = box.querySelector(".card-flip");
    const status = box.querySelector(".card-selection");
    const choices = box.querySelectorAll(".card-options button");
    let saving = false;
    function turn(back) {
      stage.dataset.back = String(back);
      stage.setAttribute("aria-label", back ? backLabel(stage) : frontLabel);
      flip.querySelector("span").textContent = back
        ? "Лицевая сторона"
        : "Показать оборот";
    }
    function choose(id) {
      if (saving) return;
      bankAccess.paint(stage,null);
      stage.dataset.design = id;
      stage.querySelector(".card-series").textContent = designs[id] + " · DEMO";
      for (const button of choices)
        button.setAttribute(
          "aria-pressed",
          String(button.dataset.design === id),
        );
      const saved = id === data.card_design;
      status.textContent =
        (saved ? "Текущий дизайн · " : "Предпросмотр · ") + designs[id];
      apply.disabled = saved;
      apply.textContent = saved ? "Дизайн применён" : "Применить дизайн";
      turn(false);
    }
    function step(n) {
      choose(
        order[
          (order.indexOf(stage.dataset.design) + n + order.length) %
            order.length
        ],
      );
    }
    for (const choice of choices)
      choice.onclick = () => choose(choice.dataset.design);
    box.querySelector(".card-prev").onclick = () => step(-1);
    box.querySelector(".card-next").onclick = () => step(1);
    box.addEventListener("keydown", (e) => {
      if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
        e.preventDefault();
        step(e.key === "ArrowRight" ? 1 : -1);
      }
    });
    attachTilt(stage, step);
    stage.onclick = flip.onclick = () => turn(stage.dataset.back !== "true");
    apply.onclick = async () => {
      if (saving) return;
      saving = true;
      const id = stage.dataset.design;
      const owner = data.user.name;
      apply.disabled = true;
      status.textContent = "Сохраняем дизайн…";
      try {
        const result = await api(
          "card/design",
          { design: id },
          data.owner,
          payTimeout(),
        );
        if (result.design !== id || data?.user.name !== owner) throw Error();
        data.card_design = id;
        bankAccess.resetPalette();
        const preview = app.querySelector(".hero .plastic");
        if (preview) {
          preview.dataset.design = id;
          preview.querySelector(".card-series").textContent =
            designs[id] + " · DEMO";
        }
        if (box.isConnected) {
          saving = false;
          choose(id);
          box.querySelector('[aria-pressed="true"]').focus();
        }
      } catch {
        status.textContent =
          "Сохранение не подтверждено. Проверьте соединение и повторите.";
      } finally {
        saving = false;
        apply.disabled = data?.card_design === id;
      }
    };
    choose(active);
    bankAccess.paint(stage);
    readLimits(stage);
  }
  return { render, loginArt, loginReady, attachTilt, open };
})();
