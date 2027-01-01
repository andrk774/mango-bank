"use strict";

function walletLine(root, wallets) {
  root.innerHTML =
    "<summary>Выписка по кошельку</summary>" +
    '<label>Кошелёк<select></select></label><div class="wallet-view"></div>';
  const select = root.querySelector("select"),
    panel = root.querySelector(".wallet-view");
  for (const w of wallets) select.add(new Option(w.title, String(w.id)));
  let version = 0;
  async function refresh() {
    const current = ++version;
    panel.textContent = "Загрузка выписки…";
    try {
      const s = await api("wallets/" + select.value + "/timeline");
      if (!root.isConnected || current !== version) return;
      panel.innerHTML =
        "<p>" +
        esc(s.title) +
        " · начальный остаток " +
        rub(s.initial, true) +
        "</p>" +
        (s.limited
          ? "<small>Последние 500 операций. Остаток указан на начало показанного периода.</small>"
          : "");
      if (!s.items.length) {
        panel.append("Зафиксированных переносов нет.");
        return;
      }
      const values = s.items.map((v) => v.balance),
        hi = Math.max(...values, s.initial),
        lo = Math.min(...values, s.initial);
      const x = (i) => 5 + ((i + 1) * 290) / s.items.length,
        y = (v) => (hi === lo ? 50 : 95 - (90 * (v - lo)) / (hi - lo));
      panel.insertAdjacentHTML(
        "beforeend",
        '<svg viewBox="0 0 300 100" aria-hidden="true">' +
          '<polyline fill="none" stroke="currentColor" stroke-width="2" points="5,' +
          y(s.initial) +
          " " +
          values.map((v, i) => x(i) + "," + y(v)).join(" ") +
          '"/><circle r="4" fill="currentColor"/></svg>' +
          '<label>Операция · для перехода используйте стрелки<input type="range" aria-label="Номер операции" min="0" max="' +
          (values.length - 1) +
          '" value="' +
          (values.length - 1) +
          '"></label>' +
          '<output aria-live="polite"></output><button type="button" class="secondary">Выгрузить показанные операции в CSV</button>',
      );
      const slider = panel.querySelector("input"),
        dot = panel.querySelector("circle"),
        graph = panel.querySelector("svg");
      function pick(i) {
        const m = s.items[i],
          when = new Date(m.at * 1000);
        const line =
          "№ " +
          (i + 1) +
          " · " +
          when.toLocaleString("ru-RU") +
          " · " +
          m.peer +
          " · " +
          rub(m.delta, true) +
          " · остаток " +
          rub(m.balance, true);
        panel.querySelector("output").textContent = line;
        slider.value = i;
        slider.setAttribute("aria-valuetext", line);
        dot.setAttribute("cx", x(i));
        dot.setAttribute("cy", y(m.balance));
      }
      graph.onclick = (e) => {
        const box = graph.getBoundingClientRect();
        const index =
          Math.round(
            ((((e.clientX - box.left) * 300) / box.width - 5) * values.length) /
              290,
          ) - 1;
        pick(Math.max(0, Math.min(values.length - 1, index)));
      };
      slider.oninput = () => pick(Number(slider.value));
      panel.querySelector("button").onclick = () => {
        const csv = [
          "Номер;Момент UTC;Сумма в копейках;Остаток в копейках;Код",
          ...s.items.map((m, i) =>
            [
              i + 1,
              new Date(m.at * 1000).toISOString(),
              m.delta,
              m.balance,
              m.id,
            ].join(";"),
          ),
        ];
        const a = document.createElement("a");
        const url = URL.createObjectURL(
          new Blob(["\uFEFF", csv.join("\r\n")], {
            type: "text/csv;charset=utf-8",
          }),
        );
        a.href = url;
        a.download = "wallet-" + select.value + ".csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      };
      pick(values.length - 1);
    } catch (err) {
      if (current === version) panel.textContent = err.message;
    }
  }
  root.ontoggle = () => {
    if (root.open) refresh();
  };
  select.onchange = refresh;
}
// The account history stores exact time only for timestamped operations.
// Calendar buckets use ledger dates. Hour buckets explicitly use the selected zone.
function hourlyDebits(rows,category,timeZone) {
  const format=new Intl.DateTimeFormat("en-GB",{hour:"2-digit",hourCycle:"h23",timeZone});
  const hours=Array(24).fill(0);
  let unknown=0;
  for(const r of rows){
    if(r.category!==category||r.amount>=0)continue;
    if(!Number.isSafeInteger(r.transfer_at)){unknown++;continue;}
    hours[+format.format(new Date(r.transfer_at*1000))]-=r.amount;
  }
  return {hours,unknown};
}
function periodView(root, rows, category) {
  const previous=root.querySelector("select")?.value;
  const selected=root.querySelector('[aria-pressed="true"]')?.dataset.week;
  root.replaceChildren();
  if(!rows.length){root.textContent="Нет операций за выбранный период.";return;}
  const weeks=new Map();
  for(const row of rows){
    const t=new Date(row.day+"T00:00:00Z");
    t.setUTCDate(t.getUTCDate()-(t.getUTCDay()+6)%7);
    const id=t.toISOString().slice(0,10);
    if(!weeks.has(id))weeks.set(id,Array(7).fill(0));
    weeks.get(id)[(new Date(row.day+"T00:00:00Z").getUTCDay()+6)%7]+=row.amount;
  }
  const strip=document.createElement("div"), days=document.createElement("p");
  days.setAttribute("aria-live","polite");
  const selectWeek=(id)=>{
    for(const b of strip.querySelectorAll("button")) b.setAttribute("aria-pressed",String(b.dataset.week===id));
    days.textContent="Неделя с "+id+" · "+weeks.get(id).map((x,i)=>["Пн","Вт","Ср","Чт","Пт","Сб","Вс"][i]+" "+rub(x)).join(" · ");
    if(!matchMedia("(prefers-reduced-motion: reduce)").matches)
      days.animate([{opacity:0.5},{opacity:1}],{duration:180});
  };
  strip.className="receipt-weeks";
  const sums=[...weeks].sort(([a],[b])=>a.localeCompare(b)).map(([key,values])=>[key,values.reduce((x,y)=>x+y,0)]);
  for(const [key,value] of sums){
    const b=document.createElement("button"),bar=document.createElement("meter");
    b.type="button";
    b.dataset.week=key;
    b.textContent=key.slice(5)+" · "+rub(value);
    bar.max=Math.max(1,...sums.map(([,val])=>Math.abs(val)));
    bar.value=hidden?0:Math.abs(value);
    bar.setAttribute("aria-hidden","true");
    b.prepend(bar);
    b.onclick=()=>selectWeek(key);
    strip.append(b);
  }
  root.append("Изменение по неделям в границах фильтра",strip,days);
  selectWeek(weeks.has(selected)?selected:sums.at(-1)[0]);
  if (!category){root.append("Выберите категорию, чтобы посмотреть расход по часам.");return;}
  const label=document.createElement("label"),zones=document.createElement("select"),out=document.createElement("p");
  label.textContent="Часовой пояс расходов";
  const home=Intl.DateTimeFormat().resolvedOptions().timeZone;
  for(const zone of new Set([home,"UTC","Europe/Moscow","Asia/Yekaterinburg","Asia/Novosibirsk","Asia/Vladivostok","Asia/Tokyo","America/New_York"]))
    zones.add(new Option(zone,zone,false,zone===previous));
  zones.onchange=()=>{
    const {hours,unknown}=hourlyDebits(rows,category,zones.value);
    out.textContent=hours.map((n,i)=>n?i+" ч · "+rub(n):"").filter(Boolean).join(", ")+
      " · Без точного времени "+unknown+". Даты фильтра взяты из выписки.";
  };
  label.append(zones);
  root.append(label,out);
  zones.onchange();
}
function journalRecalculation(before,after) {
  const ordered=(list)=>list.slice().sort((x,y)=>x.day.localeCompare(y.day)||x.id-y.id);
  const states=(list)=>{
    let sum=0;
    const spent=new Map(),balance=new Map();
    for(const row of ordered(list)){
      sum+=row.amount;
      balance.set(row.id,sum);
      if(row.amount<0)spent.set(row.category,(spent.get(row.category)||0)-row.amount);
    }
    return {spent,balance};
  };
  const a=states(before),b=states(after);
  return {
    categories:[...new Set([...a.spent.keys(),...b.spent.keys()])].map(k=>[k,a.spent.get(k)||0,b.spent.get(k)||0]).filter(([,x,y])=>x!==y),
    changed:[...b.balance].filter(([id,sum])=>a.balance.has(id)&&a.balance.get(id)!==sum)
  };
}
function showJournalRecalculation(before,period,user){
  if(!data||data.user.name!==user||month!==period||hidden)return;
  const changes=journalRecalculation(before,data.entries);
  const note=document.createElement("aside");
  note.setAttribute("role","status");
  note.className="journal-delta";
  note.textContent="По показанным записям. Пересчитано промежуточных итогов · "+changes.changed.length+". ";
  for(const [name,x,y] of changes.categories)
    note.append(name+" · "+rub(x)+" → "+rub(y)+". ");
  const first=document.querySelector(".recent .entry");
  if (first) first.before(note);
  for(const [id,sum] of changes.changed){
    const row=document.querySelector('[data-act="v4edit"][data-id="'+id+'"]')?.closest(".entry");
    if(!row)continue;
    row.classList.add("journal-changed");
    const info=document.createElement("small");
    info.textContent="Промежуточный итог · "+rub(sum);
    row.querySelector(".grow").append(info);
  }
}
