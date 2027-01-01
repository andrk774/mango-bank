"use strict";

// Only typed Mango drafts. Never follow a link or initiate a payment from a QR.
function readPaymentQr(text) {
  const match =
    /^mango:transfer\?to=([a-z][a-z0-9_.-]{1,39})(?:&amount=(\d{1,8}(?:\.\d{1,2})?))?$/.exec(
      text,
    );
  if (!match) throw Error("Нужен QR-код учебного перевода Mango Bank.");
  const [, to, amount = ""] = match;
  if (amount) money(amount);
  return { to, amount };
}

async function renderPaymentQr(canvas, { to, amount = "" }) {
  const text =
    "mango:transfer?to=" +
    to +
    (amount ? "&amount=" + amount.replace(",", ".") : "");
  const draft = readPaymentQr(text);
  if (draft.to !== to) throw Error("Проверьте логин.");
  const { encode } = await import("./vendor/qr-codec.js");
  const rows = encode(text, "raw", { border: 4, scale: 1 });
  const unit = 8;
  canvas.width = canvas.height = rows.length * unit;
  const pen = canvas.getContext("2d");
  pen.fillStyle = "white";
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.fillStyle = "#141f3a";
  rows.forEach((row, y) =>
    row.forEach((dot, x) => {
      if (dot) pen.fillRect(x * unit, y * unit, unit, unit);
    }),
  );
  canvas.classList.add("pay-qr-code");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "QR учебного перевода для @" + to);
}

// Check the encoded dimensions *before* allocating a decoded image or a canvas.
function qrDimensions(buffer) {
  const b = new DataView(buffer);
  const byte = (i) => b.getUint8(i),
    short = (i) => b.getUint16(i),
    word = (i) => b.getUint32(i);
  let w = 0,
    h = 0;
  if (
    b.byteLength >= 24 &&
    word(0) === 0x89504e47 &&
    word(4) === 0x0d0a1a0a &&
    word(12) === 0x49484452
  ) {
    w = word(16);
    h = word(20);
  } else if (b.byteLength >= 4 && short(0) === 0xffd8) {
    let i = 2;
    while (i + 4 <= b.byteLength && byte(i) === 255) {
      while (i < b.byteLength && byte(i) === 255) i++;
      const marker = byte(i++);
      if (marker === 0xda || marker === 0xd9) break;
      const size = short(i);
      if (size < 2 || i + size > b.byteLength) break;
      if (
        marker >= 0xc0 &&
        marker <= 0xcf &&
        ![0xc4, 0xc8, 0xcc].includes(marker) &&
        size >= 7
      ) {
        h = short(i + 3);
        w = short(i + 5);
        break;
      }
      i += size;
    }
  } else if (
    b.byteLength >= 25 &&
    word(0) === 0x52494646 &&
    word(8) === 0x57454250
  ) {
    const little = (i) => byte(i) + 256 * byte(i + 1) + 65536 * byte(i + 2);
    const type = word(12);
    if (type === 0x56503858) {
      w = 1 + little(24);
      h = 1 + little(27);
    }
    if (type === 0x56503820) {
      w = b.getUint16(26, true) & 16383;
      h = b.getUint16(28, true) & 16383;
    }
    if (type === 0x5650384c && byte(20) === 47) {
      const bits = b.getUint32(21, true);
      w = (bits & 16383) + 1;
      h = ((bits >>> 14) & 16383) + 1;
    }
  }
  if (!w || !h) throw Error("Не удалось прочитать размеры фотографии.");
  if (w * h > 24000000 || w > 16000 || h > 16000)
    throw Error(
      "Фото больше 24 мегапикселей или 16 000 пикселей по стороне. Выберите уменьшенную копию.",
    );
  return { w, h };
}

function qrHint(image) {
  const { width: w, height: h, data } = image;
  // Finder marks have a distinct 1:1:3:1:1 cross section. Ignore
  // isolated dark furniture, lettering and the border around the photo.
  let x0 = w,
    x1 = -1,
    y0 = h,
    y1 = -1;
  const dark = (i) => data[4 * i] + data[4 * i + 1] + data[4 * i + 2] < 330;
  const matches = (lengths) => {
    const unit = lengths.reduce((a, b) => a + b, 0) / 7;
    return (
      unit >= 1 &&
      lengths.every(
        (n, i) =>
          Math.abs(n - unit * (i === 2 ? 3 : 1)) <=
          Math.max(1, unit * (i === 2 ? 1.2 : 0.65)),
      )
    );
  };
  for (let y = 0; y < h; y += 2) {
    const runs = [];
    let start = 0,
      black = dark(y * w);
    for (let x = 1; x <= w; x++) {
      if (x < w && dark(y * w + x) === black) continue;
      runs.push(x - start);
      if (runs.length > 5) runs.shift();
      if (black && runs.length === 5 && matches(runs)) {
        const cx = x - runs[4] - runs[3] - Math.ceil(runs[2] / 2);
        const vertical = [0, 0, 1, 0, 0];
        for (const sign of [-1, 1]) {
          let py = y + sign;
          for (let i = 0; i < 3; i++) {
            while (py >= 0 && py < h && dark(py * w + cx) === (i % 2 === 0)) {
              vertical[2 + sign * i]++;
              py += sign;
            }
          }
        }
        if (matches(vertical)) {
          const width = runs.reduce((a, b) => a + b, 0);
          x0 = Math.min(cx - width / 2, x0);
          x1 = Math.max(cx + width / 2, x1);
          y0 = Math.min(y - width / 2, y0);
          y1 = Math.max(y + width / 2, y1);
        }
      }
      start = x;
      black = !black;
    }
  }
  if (x1 <= x0 || y1 <= y0) return "Сделайте снимок чётче.";
  const dx = (x0 + x1) / w - 1,
    dy = (y0 + y1) / h - 1;
  if (Math.abs(dx) > 0.45)
    return dx < 0
      ? "Код слева. Переместите его к центру."
      : "Код справа. Переместите его к центру.";
  if (Math.abs(dy) > 0.45)
    return dy < 0
      ? "Код сверху. Переместите его к центру."
      : "Код снизу. Переместите его к центру.";
  return Math.max(x1 - x0, y1 - y0) < Math.min(w, h) * 0.23
    ? "Код слишком маленький. Приблизьте камеру."
    : "Проверьте резкость и освещение.";
}

// Map unit-square coordinates through the projective transform defined by four corners.
function qrRectify(image, points, size = 600) {
  const [[ax, ay], [bx, by], [cx, cy], [dx, dy]] = points;
  const ex = bx - cx,
    ey = by - cy,
    fx = dx - cx,
    fy = dy - cy;
  const sx = ax - bx + cx - dx,
    sy = ay - by + cy - dy,
    det = ex * fy - fx * ey;
  if (Math.abs(det) < 16)
    throw Error("Выберите четыре угла по часовой стрелке.");
  const g = (sx * fy - fx * sy) / det,
    h = (ex * sy - sx * ey) / det;
  const out = new Uint8ClampedArray(size * size * 4);
  out.fill(255);
  const pad = Math.floor(size / 12);
  for (let v = pad; v < size - pad; v++)
    for (let u = pad; u < size - pad; u++) {
      const x = (u - pad) / (size - 2 * pad),
        y = (v - pad) / (size - 2 * pad),
        q = 1 + g * x + h * y;
      const i = Math.round(
        (ax + (bx - ax + g * bx) * x + (dx - ax + h * dx) * y) / q,
      );
      const j = Math.round(
        (ay + (by - ay + g * by) * x + (dy - ay + h * dy) * y) / q,
      );
      if (i >= 0 && j >= 0 && i < image.width && j < image.height) {
        const from = (j * image.width + i) * 4;
        out.set(image.data.subarray(from, from + 4), (v * size + u) * 4);
      }
    }
  return { data: out, width: size, height: size };
}

function openPaymentQr(onDraft) {
  dialog(
    "Перевод по QR-коду",
    '<section class="pay-qr">' +
      "<p>Код считывается на устройстве. Вы сможете проверить получателя и сумму в черновике.</p>" +
      '<video hidden muted playsinline aria-label="Предпросмотр камеры"></video>' +
      '<button type="button" class="primary">Включить камеру</button>' +
      '<button type="button" class="secondary">Выбрать фото</button>' +
      '<button type="button" hidden class="qr-light">Включить свет</button>' +
      '<label><input type="checkbox" name="corners"> Выбрать четыре угла вручную</label>' +
      '<div class="qr-select"></div>' +
      '<input hidden type="file" accept="image/png,image/jpeg,image/webp" aria-label="Фотография QR-кода">' +
      '<small role="status">PNG, JPEG или WebP до 12 МБ.</small>' +
      "<details><summary>Ввести код вручную</summary>" +
      '<label>Код Mango Bank<input name="code" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="mango:transfer?to=anna"></label>' +
      '<button class="primary" type="submit">Заполнить черновик</button></details>' +
      "</section>",
    "",
    ({ code }) => finish(code),
  );
  const root = modal.querySelector(".pay-qr"),
    camera = root.querySelector("button"),
    file = root.querySelector("input[type=file]"),
    video = root.querySelector("video"),
    status = root.querySelector("[role=status]"),
    error = modal.querySelector("[role=alert]"),
    lifetime = new AbortController(),
    light = root.querySelector(".qr-light"),
    crop = root.querySelector(".qr-select");
  let canvas, pen;
  let generation = 0,
    timer;
  const current = (id) => id === generation && modal.open && root.isConnected;
  const stopTracks = (stream) => stream?.getTracks().forEach((t) => t.stop());
  function stop() {
    generation++;
    clearTimeout(timer);
    stopTracks(video.srcObject);
    video.srcObject = null;
    video.hidden = true;
    camera.textContent = "Включить камеру";
    light.hidden = true;
    light.onclick = null;
    crop.replaceChildren();
    if (canvas) {
      canvas.width = canvas.height = 0;
      canvas.onclick = null;
      canvas = pen = null;
    }
    error.textContent = status.textContent = "";
  }
  async function finish(text, origin = "Ручной ввод") {
    stop();
    // Accept only an exact invoice fragment at our own origin. Never follow a scanned URL.
    const invoice = netHub.fromQr(text);
    if (invoice) {
      close();
      return act("internet", invoice).catch(fail);
    }
    let draft;
    try {
      draft = readPaymentQr(text);
    } catch (e) {
      error.textContent = e.message;
      return;
    }
    close();
    try {
      await onDraft({ ...draft, origin });
    } catch (e) {
      fail(e);
    }
  }
  // A login timeout or another action can replace the dialog without closing it.
  const observer = new MutationObserver(() => {
    if (root.isConnected && modal.open) return;
    observer.disconnect();
    lifetime.abort();
    stop();
  });
  observer.observe(modal, {
    childList: true,
    attributes: true,
    attributeFilter: ["open"],
  });
  window.addEventListener("pagehide", stop, { signal: lifetime.signal });
  document.addEventListener(
    "visibilitychange",
    () => {
      if (document.hidden) stop();
    },
    { signal: lifetime.signal },
  );

  function scan(source, decode, limit) {
    const w = source.videoWidth || source.width,
      h = source.videoHeight || source.height;
    if (!w || !h) return;
    if (!canvas) {
      canvas = document.createElement("canvas");
      pen = canvas.getContext("2d", { willReadFrequently: true });
    }
    const scale = Math.min(1, limit / Math.max(w, h));
    canvas.width = Math.max(1, Math.round(w * scale));
    canvas.height = Math.max(1, Math.round(h * scale));
    try {
      pen.drawImage(source, 0, 0, canvas.width, canvas.height);
      const frame = pen.getImageData(0, 0, canvas.width, canvas.height);
      const value = decode(frame);
      if (value === undefined) {
        const hint = qrHint(frame);
        if (status.textContent !== hint) status.textContent = hint;
      }
      return value;
    } catch {
      // A camera frame may become unavailable during a device switch.
      return undefined;
    }
  }
  root.querySelector(".secondary").onclick = () => {
    stop();
    file.click();
  };
  file.onchange = async () => {
    stop();
    const image = file.files[0],
      id = generation;
    file.value = "";
    if (!image) return;
    if (
      image.size > 12 * 1024 * 1024 ||
      !/^image\/(png|jpeg|webp)$/.test(image.type)
    ) {
      error.textContent = "Выберите PNG, JPEG или WebP до 12 МБ.";
      return;
    }
    status.textContent = "Читаем код…";
    let bitmap;
    try {
      const { decode } = await import("./vendor/qr-codec.js");
      if (!current(id)) return;
      qrDimensions(await image.arrayBuffer());
      if (!current(id)) return;
      bitmap = await createImageBitmap(image);
      if (!current(id)) return;
      const text = scan(bitmap, decode, 1600);
      if (text !== undefined && !root.querySelector("[name=corners]").checked)
        return await finish(text, "Фотография");
      if (!canvas?.width) throw Error();
      const original = pen.getImageData(0, 0, canvas.width, canvas.height),
        points = [];
      crop.append(canvas);
      const hint = text === undefined ? status.textContent + " " : "";
      status.textContent =
        hint +
        "Выберите четыре угла кода по часовой стрелке с верхнего левого.";
      canvas.onclick = (e) => {
        if (!current(id)) return;
        const rect = canvas.getBoundingClientRect();
        const x = ((e.clientX - rect.left) * canvas.width) / rect.width,
          y = ((e.clientY - rect.top) * canvas.height) / rect.height;
        points.push([x, y]);
        pen.fillStyle = "#ff5522";
        const r = canvas.width / 60;
        pen.fillRect(x - r, y - r, 2 * r, 2 * r);
        if (points.length < 4) {
          status.textContent = "Выбрано углов " + points.length + " из 4";
          return;
        }
        try {
          const result = decode(qrRectify(original, points));
          if (result !== undefined)
            return finish(result, "Фотография · по углам");
        } catch {
          /* Allow another selection on the same photo. */
        }
        pen.putImageData(original, 0, 0);
        points.length = 0;
        status.textContent =
          "Код не читается. Выберите углы заново или введите код вручную.";
      };
    } catch (err) {
      if (!current(id)) return;
      stop();
      error.textContent = err.message?.startsWith("Фото больше")
        ? err.message
        : "Не удалось прочитать QR-код. Выберите чёткое фото или введите код вручную.";
    } finally {
      bitmap?.close();
    }
  };

  camera.onclick = async () => {
    const wasRunning = !video.hidden;
    stop();
    if (wasRunning) return;
    const id = generation;
    if (!navigator.mediaDevices?.getUserMedia) {
      error.textContent =
        "Камера недоступна. Откройте кабинет по HTTPS, выберите фото или введите код вручную.";
      return;
    }
    video.hidden = false;
    camera.textContent = "Остановить камеру";
    video.scrollIntoView({ block: "nearest" });
    status.textContent = "Разрешите доступ к камере.";
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: "environment" } },
      });
      if (!current(id)) return stopTracks(stream);
      video.srcObject = stream;
      const track = stream.getVideoTracks()[0];
      track.addEventListener(
        "ended",
        () => {
          if (!current(id)) return;
          stop();
          error.textContent =
            "Доступ к камере прекращён. Можно ввести код вручную.";
        },
        { once: true },
      );
      if (track.getCapabilities?.().torch) {
        let torch = false;
        light.textContent = "Включить свет";
        light.hidden = false;
        light.onclick = async () => {
          try {
            await track.applyConstraints({ advanced: [{ torch: !torch }] });
            if (!current(id)) return;
            torch = !torch;
            light.textContent = torch ? "Выключить свет" : "Включить свет";
          } catch {
            if (current(id)) light.hidden = true;
          }
        };
      }
      await video.play();
      const { decode } = await import("./vendor/qr-codec.js");
      if (!current(id)) return;
      status.textContent = "Поместите один QR-код целиком в кадр.";
      const tick = () => {
        if (!current(id)) return;
        if (!stream.active) {
          stop();
          error.textContent =
            "Камера отключена. Попробуйте снова или выберите фото.";
          return;
        }
        const text = scan(video, decode, 960);
        if (text !== undefined) return finish(text, "Камера");
        timer = setTimeout(tick, 180);
      };
      tick();
    } catch {
      if (!current(id)) return;
      stop();
      error.textContent =
        "Не удалось включить камеру. Проверьте разрешение браузера или выберите фото.";
    }
  };
}
