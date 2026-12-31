"use strict";

const bankAccess = (() => {
  // Palette choices follow the signed-in profile. Never persist payment data here.
  const themes = new Map(),
    left = new Set(),
    daily = new Map(),
    spoken = new Set();
  function contrast(hex) {
    const [r, g, b] = hex
      .slice(1)
      .match(/../g)
      .map((n) => {
        const x = parseInt(n, 16) / 255;
        return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
      });
    const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    return 1.05 / (luminance + 0.05);
  }
  function updateMeter(meter) {
    const user = data.user.name + "-" + data.today,
      prev = daily.get(user),
      end = meter.value;
    daily.set(user, { max: meter.max, end });
    if (
      !prev ||
      prev.max !== meter.max ||
      prev.end === end ||
      matchMedia("(prefers-reduced-motion:reduce)").matches
    )
      return;
    let start;
    function frame(t) {
      if (!meter.isConnected) return;
      start ??= t;
      const n = Math.min((t - start) / 450, 1);
      meter.value = prev.end + (end - prev.end) * (1 - (1 - n) ** 3);
      if (n < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }
  function palette() {
    const name = data.user.name;
    if (themes.get(name)?.source !== data.palettes || !themes.has(name)) {
      const saved = new Map((data.palettes || []).map((x) => [x.label, x]));
      themes.set(name, {
        source: data.palettes,
        saved,
        active: [...saved.values()].find((x) => x.active) || null,
      });
    }
    return themes.get(name);
  }
  const colors = {
    "#0a3452": "Океан",
    "#006957": "Тайга",
    "#562d74": "Слива",
    "#952c4e": "Вишня",
    "#935316": "Янтарь",
    "#ffb656": "Манго",
    "#99e4d9": "Мята",
  };
  function paint(stage, tone = palette().active) {
    if (!stage) return;
    if (!tone) {
      stage.classList.remove("tone", "tone-matte");
      return;
    }
    stage.classList.add("tone");
    stage.classList.toggle("tone-matte", tone.finish === "matte");
    stage.style.setProperty("--tone-a", tone.a);
    stage.style.setProperty("--tone-b", tone.b);
    stage.querySelector(".card-series").textContent = "Ателье · DEMO";
  }
  function resetPalette() {
    for (const x of data.palettes || []) x.active = 0;
    palette().active = null;
    const home = $(".hero .plastic");
    paint(home);
  }
  function designer() {
    const p = palette();
    dialog(
      "Ателье карты",
      "<p>Личные варианты сохраняются в профиле. Для основного оформления откройте «Моя карта».</p>" +
        selectBox("Верх", "a", colors, "#006957") +
        selectBox("Низ", "b", colors, "#562d74") +
        '<section class="fabric"><div>Матовая<b>10 000 ₽</b>DEMO</div><div>Глянец<b>10 000 ₽</b>DEMO</div></section>' +
        '<div class="wide-sample">•••• ' +
        esc(data.user.suffix) +
        " · DEMO</div>" +
        "<small>Пунктир показывает границы крупной надписи. Сумма приведена для примера.</small>" +
        '<small role="status" id="crop"></small>' +
        '<output id="contrast"></output>' +
        selectBox(
          "Фактура",
          "finish",
          { matte: "Матовая", gloss: "Глянец" },
          "matte",
        ) +
        field(
          "Название варианта",
          "preset",
          'required maxlength="24" placeholder="Например, море"',
        ) +
        '<div id="palettes"></div>' +
        btn("resetPalette", "Вернуть стандартный дизайн", null, "link"),
      "Сохранить и применить",
      async (d) => {
        const k = d.preset.trim();
        if (!k || k.length > 24) throw Error("Укажите название");
        if (!p.saved.has(k) && p.saved.size >= 12)
          throw Error(
            "Можно сохранить до 12 вариантов. Используйте существующее название.",
          );
        if (!check()) throw Error("Нужен контраст от 4,5 к 1");
        const result = await api("study/palette", {
          label: k,
          a: d.a,
          b: d.b,
          finish: d.finish,
        });
        data.palettes = result.designs;
        p.source = data.palettes;
        p.active = { a: d.a, b: d.b, finish: d.finish };
        p.saved.set(k, p.active);
        paint($(".hero .plastic"));
        list();
        message("Оформление применено");
      },
    );
    const form = $("#action"),
      f = form.elements;
    function check() {
      const [a, b] = [f.a.value, f.b.value];
      if (!Object.hasOwn(colors, a) || !Object.hasOwn(colors, b)) return false;
      const examples = $(".fabric");
      examples.style.setProperty("--tone-a", a);
      examples.style.setProperty("--tone-b", b);
      // Text is white over the same opaque gradient in both modes; gloss is outside text.
      const ratio = Math.min(contrast(a), contrast(b));
      const ok = ratio >= 4.5;
      $("#contrast").textContent =
        "Тёмная и светлая темы · минимум " +
        ratio.toFixed(2) +
        " к 1. " +
        (ok
          ? "Достаточно для белой надписи."
          : "Выберите два более тёмных оттенка.");
      form.querySelector("[type=submit]").disabled = !ok;
      return ok;
    }
    function list() {
      const box = $("#palettes");
      box.replaceChildren();
      for (const [k, v] of p.saved) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = k;
        b.className = "secondary";
        b.onclick = () => {
          f.a.value = v.a;
          f.b.value = v.b;
          f.finish.value = v.finish;
          f.preset.value = k;
          check();
        };
        box.append(b);
      }
    }
    const sample = form.querySelector(".wide-sample");
    const inspect = () => {
      if (!sample.isConnected) return;
      const cropped =
        sample.scrollWidth > sample.clientWidth + 1 ||
        sample.scrollHeight > sample.clientHeight + 1;
      $("#crop").textContent = cropped
        ? "Надпись обрезается. Уменьшите масштаб или расширьте область просмотра."
        : "Текст помещается в границы.";
    };
    if ("ResizeObserver" in window) {
      const observer = new ResizeObserver(() => {
        if (sample.isConnected) inspect();
        else observer.disconnect();
      });
      observer.observe(sample);
    }
    inspect();
    form.oninput = check;
    list();
    check();
  }
  function options() {
    return (
      '<details id="transfer-access"><summary>Крупный ввод и доступность</summary>' +
      '<label class="guard-pressure"><input type="checkbox" id="stepby">Проверять перевод по шагам</label>' +
      '<output id="pad-read"></output><div class="wide-pad">' +
      [1, 2, 3, 4, 5, 6, 7, 8, 9, ",", 0, "⌫"]
        .map(
          (c) => '<button type="button" class="secondary">' + c + "</button>",
        )
        .join("") +
      '</div><button type="button" class="link" id="say-again">Повторить ошибку</button><small role="status" id="spoken"></small></details>'
    );
  }
  function setup(form) {
    const amt = form.elements.amount,
      who = form.elements.recipient,
      read = $("#pad-read");
    function update() {
      let formatted = "—";
      try {
        formatted = rub(money(amt.value), true);
      } catch {}
      read.textContent = (who.value ? "@" + who.value + " · " : "") + formatted;
    }
    form.addEventListener("input", update);
    form.querySelectorAll(".wide-pad button").forEach(
      (b) =>
        (b.onclick = () => {
          if (amt.disabled) return;
          const k = b.textContent;
          if (k === "⌫") amt.value = amt.value.slice(0, -1);
          else if (
            amt.value.length < amt.maxLength &&
            !(k === "," && /[,.]/.test(amt.value))
          )
            amt.value += k;
          amt.dispatchEvent(new Event("input", { bubbles: true }));
        }),
    );
    let last = "";
    const errors = () =>
      [...form.querySelectorAll(".transfer-error,[role=alert]")]
        .map((e) => e.textContent.trim())
        .filter(Boolean)
        .join(". ");
    const observer = new MutationObserver(() => {
      last = errors() || last;
    });
    for (const e of form.querySelectorAll(".transfer-error,[role=alert]"))
      observer.observe(e, { childList: true, subtree: true });
    $("#say-again").onclick = () => {
      const msg = [...form.querySelectorAll(".transfer-error,[role=alert]")]
        .map((e) => e.textContent)
        .filter(Boolean)
        .join(". ");
      const out = $("#spoken");
      out.textContent = "";
      requestAnimationFrame(
        () => (out.textContent = msg || last || "Нет ошибок"),
      );
    };
    update();
  }
  function step(to, args, finish) {
    dialog(
      "1 из 3 · Получатель",
      item(to.label, "@" + to.recipient) + guardPreview(to),
      "Получатель верный",
      () => {
        dialog(
          "2 из 3 · Сумма",
          item(rub(args.amount, true), transferInWords(args.amount)),
          "Сумма верна",
          finish,
        );
      },
    );
  }
  function handed() {
    return btn(
      "switchHand",
      left.has(data.user.name) ? "Действия справа" : "Действия слева",
      null,
      "link",
    );
  }
  async function act(a) {
    if (a === "atelier") return designer();
    if (a === "resetPalette") {
      await api("study/palette", {
        label: "",
        a: "#006957",
        b: "#006957",
        finish: "matte",
      });
      resetPalette();
      close();
      return render();
    }
    if (a === "largeReceipt") {
      modal.classList.add("large-copy");
      try {
        window.print();
      } finally {
        modal.classList.remove("large-copy");
      }
    }
    if (a === "switchHand") {
      const u = data.user.name;
      if (left.has(u)) left.delete(u);
      else left.add(u);
      const b = modal.querySelector('[data-act="switchHand"]');
      b.textContent = left.has(u) ? "Действия справа" : "Действия слева";
      modal.classList.toggle("lefty", left.has(u));
    }
  }
  function place() {
    modal.classList.toggle("lefty", !!data && left.has(data.user.name));
  }
  function focusResult(h, tx) {
    if (!tx || !spoken.has(tx)) h.focus({ preventScroll: true });
    if (tx) {
      spoken.add(tx);
      if (spoken.size > 256) spoken.delete(spoken.values().next().value);
    }
  }
  return {
    updateMeter,
    paint,
    resetPalette,
    options,
    setup,
    step,
    handed,
    act,
    place,
    focusResult,
  };
})();
