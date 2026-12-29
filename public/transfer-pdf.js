"use strict";

// One A4 page. The canvas preserves the local fonts, including Cyrillic.
// ActualText carries the same lines for PDF readers which support text selection.
function transferReceiptPdf(canvas, jpeg, lines) {
  const content = ["q 595 0 0 842 0 0 cm /PageImage Do Q", "BT /F 1 Tf 3 Tr"];
  for (const { text, x, y, size, width } of lines) {
    // PDF Unicode strings use UTF-16BE. Hex keeps user text out of PDF syntax.
    let hex = "FEFF";
    for (let i = 0; i < text.length; i++)
      hex += text.charCodeAt(i).toString(16).padStart(4, "0");
    // Scale an invisible Helvetica space (0.278 em) to the width of the line.
    content.push(
      `/Span << /ActualText <${hex}> >> BDC`,
      `${width / 0.278} 0 0 ${size} ${x} ${842 - y} Tm ( ) Tj EMC`,
    );
  }
  const stream = [...content, "ET\n"].join("\n");
  const parts = [new Blob(["%PDF-1.7\n%Демо\n"])];
  let offsets = "0000000000 65535 f \n", length = parts[0].size;
  function object(...body) {
    const obj = new Blob([`${parts.length} 0 obj\n`, ...body, "\nendobj\n"]);
    offsets += String(length).padStart(10, "0") + " 00000 n \n";
    length += obj.size;
    parts.push(obj);
  }
  object("<< /Type /Catalog /Pages 2 0 R /Lang (ru-RU) >>");
  object("<< /Type /Pages /Count 1 /Kids [3 0 R] >>");
  object(
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R " +
      "/Resources << /XObject << /PageImage 5 0 R >> /Font << /F 6 0 R >> >> >>",
  );
  object(`<< /Length ${stream.length} >>\nstream\n`, stream, "endstream");
  object(
    `<< /Type /XObject /Subtype /Image /Width ${canvas.width} /Height ${canvas.height} ` +
      `/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpeg.size} >>\nstream\n`,
    jpeg,
    "\nendstream",
  );
  object("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  parts.push(
    `xref\n0 ${parts.length}\n${offsets}trailer\n<< /Size ${parts.length} /Root 1 0 R >>\nstartxref\n${length}\n%%EOF\n`,
  );
  return new Blob(parts, { type: "application/pdf" });
}

async function downloadTransferPdf(r, active = () => true) {
  const fail = "Не удалось подготовить PDF. Откройте квитанцию заново.";
  if (
    !r?.tx || !r.counterparty || !Number.isSafeInteger(r.amount) ||
    !r.amount || !Number.isSafeInteger(r.fee)
  ) throw Error(fail);
  await document.fonts.ready;
  if (!active()) return false;
  const canvas = document.createElement("canvas");
  canvas.width = 595 * 3;
  canvas.height = 842 * 3;
  const ctx = canvas.getContext("2d", { alpha: false });
  if (!ctx) throw Error(fail);
  ctx.scale(3, 3);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, 595, 842);
  const ink = "#15213a", muted = "#53637b", green = "#067458", blue = "#3559db";
  const lines = [];
  function font(size, weight) {
    ctx.font = `${weight} ${size}px Manrope, Arial, sans-serif`;
  }
  function write(text, x, y, size, weight = 600, color = ink, right = false) {
    font(size, weight);
    const width = ctx.measureText(text).width;
    if (right) x -= width;
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
    lines.push({ text, x, y, size, width });
  }
  function box(x, y, width, height, radius, color) {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.roundRect(x, y, width, height, radius);
    ctx.fill();
  }
  function rule(y) {
    ctx.fillStyle = "#dfe6ee";
    ctx.fillRect(40, y, 515, 1);
  }
  const logo = document.querySelector('.brand img[src="/static/mango.svg"]');
  if (logo?.naturalWidth) ctx.drawImage(logo, 40, 33, 36, 36);
  write("Mango Bank", logo?.naturalWidth ? 84 : 40, 59, 20, 800);
  box(481, 35, 74, 31, 16, "#edf1ff");
  write("Демо", 500, 56, 13, 800, blue);
  rule(94);
  write(r.is_return ? "Квитанция о возврате" : "Квитанция о переводе", 40, 144, 26, 800);
  const date = r.at == null
    ? new Date(r.day + "T12:00:00").toLocaleDateString("ru-RU", { dateStyle: "long" })
    : new Date(r.at * 1000).toLocaleString("ru-RU", { dateStyle: "long", timeStyle: "long" });
  write(date, 40, 172, 13, 500, muted);
  const money = (value) => (value / 100).toLocaleString("ru-RU", {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }) + " ₽";
  const outgoing = r.amount < 0;
  box(40, 206, 515, 138, 18, "#e3faf2");
  write(outgoing ? "Списано" : "Зачислено", 66, 249, 14, 700, green);
  write(money(Math.abs(r.amount)), 65, 304, 39, 800, "#063e38");
  box(476, 249, 52, 52, 26, "#069771");
  ctx.strokeStyle = "#fff";
  ctx.lineWidth = 3.5;
  ctx.lineJoin = ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(491, 275);
  ctx.lineTo(499, 283);
  ctx.lineTo(514, 267);
  ctx.stroke();

  let y = 394;
  write(outgoing ? "Получатель" : "Отправитель", 40, y, 13, 500, muted);
  // The profile name and login may each be a single long word.
  function peer(value, size, color) {
    font(size, 700);
    let line = "";
    for (const char of value) {
      if (ctx.measureText(line + char).width > 340) {
        const space = line.lastIndexOf(" ");
        const split = space > 0 ? space : line.length;
        write(line.slice(0, split), 555, y, size, 700, color, true);
        line = line.slice(split).trimStart();
        y += 21;
      }
      line += char;
    }
    write(line, 555, y, size, 700, color, true);
    y += 21;
  }
  const name = r.label?.replace(/[\u202a-\u202e\u2066-\u2069]/g, "").replace(/\s+/g, " ").trim();
  if (name) peer(name, 15, ink);
  peer("@" + r.counterparty, 13, blue);
  function row(label, value, color = ink) {
    rule(y + 2);
    y += 40;
    write(label, 40, y, 13, 500, muted);
    write(value, 555, y, 13, 700, color, true);
    y += 20;
  }
  row("Статус", "Выполнен в деморежиме", green);
  row("Комиссия", money(r.fee));
  row("Номер операции", r.tx);
  box(40, 709, 515, 91, 14, "#f1f5fb");
  write("Без движения реальных денег", 62, 746, 15, 800);
  write("Учебная квитанция Mango Bank не подтверждает оплату.", 62, 772, 12, 500, muted);

  const jpeg = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.97));
  if (!active()) return false;
  if (!jpeg?.size || jpeg.type !== "image/jpeg") throw Error(fail);
  const link = document.createElement("a");
  link.download = `mango-demo-${r.tx}.pdf`;
  link.href = URL.createObjectURL(transferReceiptPdf(canvas, jpeg, lines));
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  link.click();
  return true;
}
