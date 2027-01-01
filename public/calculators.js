"use strict";

// Local scenarios. Amounts are integer roubles on input, fractional outputs
// are rounded for display. No wallet data or payment API is involved.
const MangoCalculators = (() => {
  const cases = {};
  const add = (id, title, fields, compute) => {
    cases[id] = { title, fields, compute };
  };
  const n = (label, value, min = 0, max = 1000000) => ({
    label,
    value,
    min,
    max,
    type: "number",
  });
  const pct = (label, value) => n(label, value, 0, 100);
  const flag = (label, value = false) => ({ label, value, type: "checkbox" });
  const date = (label, value) => ({ label, value, type: "date" });
  const text = (label, value) => ({ label, value, type: "text" });
  const show = (v) =>
    new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(v);
  const money = (v) => show(v) + " ₽";
  const need = (check, message) => {
    if (!check) throw Error(message);
  };
  const ceil = Math.ceil,
    floor = Math.floor;
  const list = (s, max = 1000000) =>
    s.split(",").map((x) => {
      need(
        /^\d+$/.test(x.trim()) && Number(x) <= max,
        "Укажите целые числа до " + max + " через запятую.",
      );
      return Number(x);
    });
  const sum = (values) => values.reduce((a, b) => a + b, 0);

  add(
    "income",
    "Зарплата и покупательная способность",
    {
      amount: n("Оклад, ₽", 80000),
      share: pct("Доля ставки, %", 100),
      scaled: flag("Введён оклад уже с учётом ставки"),
      bonus: n("Премия, ₽", 5000),
      include: flag("Учитывать премию"),
      tax: pct("Удержания, %", 10),
      advance: n("Уже получено авансом, ₽", 20000),
      raise: pct("Повышение оклада, %", 10),
      inflation: pct("Рост цен, %", 10),
    },
    (x) => {
      const base = x.amount * (x.scaled ? 100 : x.share);
      const gross = base + (x.include ? x.bonus * 100 : 0);
      const held = Math.round((gross * x.tax) / 100);
      return {
        Оклад: money(base / 100),
        Начислено: money(gross / 100),
        Удержания: money(held / 100),
        "После удержаний": money((gross - held) / 100),
        "Осталось получить": money((gross - held) / 100 - x.advance),
        "Изменение покупательной способности":
          show(((x.raise - x.inflation) * 100) / (100 + x.inflation)) + "%",
      };
    },
  );

  add(
    "hours",
    "Ночная смена и сверка табеля",
    {
      date: date("Начало смены", "2028-01-31"),
      start: n("С часа", 22, 0, 23),
      end: n("До часа", 6, 0, 23),
      first: n("Часов в табеле в этот день", 2, 0, 24),
      second: n("В табеле на следующий день", 4, 0, 24),
    },
    (x) => {
      need(x.start !== x.end, "Укажите разные часы начала и конца.");
      const a = (x.start > x.end ? 24 : x.end) - x.start,
        b = x.end < x.start ? x.end : 0;
      const next = new Date(Date.parse(x.date) + 86400000)
        .toISOString()
        .slice(0, 10);
      const detail = (actual, plan) =>
        actual + " ч · отклонение " + (actual - plan) + " ч";
      return {
        [x.date]: detail(a, x.first),
        [next]: detail(b, x.second),
        "Вся смена": a + b + " ч",
      };
    },
  );

  add(
    "work",
    "Рабочие графики и дорога",
    {
      hours: n("Часов за смену · А", 8, 1, 24),
      shifts: n("Смен в месяц · А", 20, 1, 31),
      rate: n("Ставка за час · А", 500),
      fare: n("Проезд за день · А", 120),
      remote: flag("Удалённая работа · А"),
      hours2: n("Часов за смену · Б", 12, 1, 24),
      shifts2: n("Смен в месяц · Б", 15, 1, 31),
      rate2: n("Ставка за час · Б", 480),
      fare2: n("Проезд за день · Б", 160),
      remote2: flag("Удалённая работа · Б", true),
    },
    (x) => {
      const scenario = (s, h, r, f, remote) =>
        s +
        " смен · " +
        s * h +
        " ч · проезд " +
        money(remote ? 0 : s * f) +
        " · остаток " +
        money(s * (h * r - (remote ? 0 : f)));
      return {
        "График А": scenario(x.shifts, x.hours, x.rate, x.fare, x.remote),
        "График Б": scenario(x.shifts2, x.hours2, x.rate2, x.fare2, x.remote2),
      };
    },
  );

  add(
    "first",
    "Первый месяц · пятидневка без праздников",
    {
      start: date("Первый рабочий день", "2028-02-29"),
      salary: n("Оклад за месяц, ₽", 80000),
    },
    (x) => {
      const [yr, mo, d] = x.start.split("-").map(Number);
      let total = 0,
        actual = 0;
      for (let i = 1; i <= new Date(Date.UTC(yr, mo, 0)).getUTCDate(); i++) {
        if ([0, 6].includes(new Date(Date.UTC(yr, mo - 1, i)).getUTCDay()))
          continue;
        total++;
        if (i >= d) actual++;
      }
      return {
        "Рабочих дней": total,
        Отработано: actual,
        Начисление: money((x.salary * actual) / total),
      };
    },
  );

  add(
    "rent",
    "Аренда на год и возврат залога",
    {
      rent: n("В месяц, ₽", 32000),
      deposit: n("Залог, ₽", 20000),
      hold: n("Удержано из залога, ₽", 3000),
      move: n("Переезд, ₽", 5000),
      fee: n("Посредник, ₽", 2000),
      available: n("Есть к заселению, ₽", 50000),
      when: n("Новая цена с месяца договора", 6, 2, 12),
      next: n("Новая цена, ₽", 35000),
      limit: n("Лимит, ₽", 34000),
    },
    (x) => {
      need(x.hold <= x.deposit, "Удержание превышает залог.");
      const first = x.rent + x.move + x.fee + x.deposit;
      return {
        "При получении ключей": money(first),
        "Не хватает": money(Math.max(0, first - x.available)),
        "Возврат залога": money(x.deposit - x.hold),
        "Расход за год после возврата": money(
          x.rent * (x.when - 1) +
            x.next * (13 - x.when) +
            x.move +
            x.fee +
            x.hold,
        ),
        "Первый месяц выше лимита":
          x.rent > x.limit ? 1 : x.next > x.limit ? x.when : "Нет",
      };
    },
  );
  add(
    "overlap",
    "Два договора в одном месяце",
    {
      day: date("Начало нового договора", "2028-02-25"),
      end: n("Последний оплаченный день старого", 29, 1, 31),
      old: n("Прошлая ставка в месяц, ₽", 29000),
      current: n("Новая ставка, ₽", 34800),
      fare: n("Билет в одну сторону, ₽", 50),
      days: n("Дней в офисе за неделю", 4, 0, 7),
    },
    (x) => {
      const [year, month, day] = x.day.split("-").map(Number),
        days = new Date(Date.UTC(year, month, 0)).getUTCDate();
      need(x.end <= days, "Проверьте день окончания договора.");
      const count = Math.max(0, x.end - day + 1);
      return {
        "Дней в месяце": days,
        "Дней пересечения": count,
        "Цена пересечения": money((count * (x.old + x.current)) / days),
        "Новая аренда до конца месяца": money(
          (x.current * (days - day + 1)) / days,
        ),
        "Дорога за неделю": money(x.fare * 2 * x.days),
      };
    },
  );

  add(
    "exit",
    "Мебель и досрочный выезд",
    {
      buy: n("Мебель, ₽", 30000),
      save: n("Экономия за месяц, ₽", 3000),
      offer: n("Предложение выкупа, ₽", 10000),
      confirmed: flag("Выкуп подтверждён"),
      fine: n("Неустойка сегодня, ₽", 25000),
      rest: n("Осталось месяцев", 3, 1, 120),
      rent: n("Аренда, ₽", 30000),
    },
    (x) => ({
      Окупаемость: x.save ? ceil(x.buy / x.save) + " мес." : "Нет экономии",
      "Платёж сегодня": money(x.fine),
      Выкуп:
        money(x.offer) + (x.confirmed ? " · согласован" : " · вне расчёта"),
      "Выезд с учётом выкупа": money(x.fine - (x.confirmed ? x.offer : 0)),
      "Остаться до конца": money(x.rest * x.rent),
    }),
  );

  add(
    "car",
    "Цена километра и заправки",
    {
      start: n("Начальный пробег, км", 90000),
      end: n("Последнее показание, км", 90500),
      replaced: flag("Заменили одометр"),
      old: n("Старый прибор при замене, км", 90000),
      zero: n("Новый при установке, км", 0),
      litres: text(
        "Литры с полного бака до полного, через запятую",
        "10,15,15",
      ),
      fuel: n("Цена литра, ₽", 60),
      power: n("Заряд, кВт·ч", 0),
      rate: n("Цена кВт·ч, ₽", 10),
      service: n("Обслуживание, ₽", 1000),
      loss: n("Снижение стоимости, ₽", 2000),
      toService: n("До ТО, км", 3000, 1),
      month: n("За месяц, км", 500, 1),
      cost: n("Цена ТО, ₽", 12000),
    },
    (x) => {
      need(
        x.replaced ? x.old >= x.start && x.end >= x.zero : x.end >= x.start,
        "Проверьте показания одометра.",
      );
      const km = x.replaced
        ? x.old - x.start + x.end - x.zero
        : x.end - x.start;
      const volume = sum(list(x.litres, 10000)),
        energy = volume * x.fuel + x.power * x.rate;
      const months = ceil(x.toService / x.month);
      return {
        Пробег: km + " км",
        Топливо: volume + " л",
        Электроэнергия: x.power + " кВт·ч",
        Энергоресурсы: money(energy),
        "Средний расход": km
          ? show((volume * 100) / km) + " л/100 км"
          : "Нет пробега",
        "Цена километра": km
          ? money((energy + x.service + x.loss) / km)
          : "Нет пробега",
        "До ТО": months + " мес.",
        "Резерв за месяц": money(x.cost / months),
      };
    },
  );
  add(
    "drive",
    "Маршрут и содержание машины",
    {
      toll: n("Платный участок, ₽", 350),
      fuel: n("Топливо на платном, ₽", 200),
      free: n("Топливо на объезде, ₽", 400),
      faster: n("Платный путь, мин", 30),
      slower: n("Объезд, мин", 65),
      tyres: n("Покупка комплекта, ₽", 30000),
      storage: n("Хранение за сезон, ₽", 1500),
      seasons: n("Сезонов", 4, 1, 20),
      fixed: n("В месяц на содержание, ₽", 5000),
      sale: n("Месяц продажи в году", 5, 1, 12),
      car: n("Поездка на машине, ₽", 300),
      taxi: n("Поездка на такси, ₽", 600),
    },
    (x) => ({
      "Доплата за платную дорогу": money(x.toll + x.fuel - x.free),
      "Экономия времени": x.slower - x.faster + " мин",
      "Шины и хранение за весь срок": money(x.tyres + x.storage * x.seasons),
      "Платежи до продажи включительно": Array.from({ length: 12 }, (_, i) =>
        money(i < x.sale ? x.fixed : 0),
      ).join(" · "),
      "Машина дешевле такси с поездки":
        x.car >= x.taxi
          ? "Поездка на машине не дешевле"
          : floor(x.fixed / (x.taxi - x.car)) + 1,
    }),
  );
  add(
    "charge",
    "Зарядка дома и в городе",
    {
      energy: n("В батарею, кВт·ч", 48),
      loss: n("Потери, %", 10, 0, 99),
      home: n("Дома, ₽/кВт·ч", 6),
      city: n("В городе, ₽/кВт·ч", 18),
      parking: n("За стоянку, ₽", 120),
    },
    (x) => ({
      Дома: money((x.energy * 100 * x.home) / (100 - x.loss)),
      "В городе": money((x.energy * 100 * x.city) / (100 - x.loss) + x.parking),
    }),
  );
  add(
    "tokens",
    "Карманные деньги",
    {
      weekly: n("В неделю, жетонов", 100, 1),
      spend: n("Потратить сегодня", 200),
      have: n("Доступно", 95),
      unit: n("Цена билета", 30, 1),
    },
    (x) => ({
      "Дополнительных недель": ceil(x.spend / x.weekly),
      Билетов: floor(x.have / x.unit),
      Остаток: x.have % x.unit,
    }),
  );
  add(
    "project",
    "Учебная смета группы",
    {
      count: n("Нужно деталей", 20),
      gift: n("Уже передано деталей", 2),
      rate: n("Жетонов за деталь", 5),
      service: n("Обязательные услуги", 10),
      extra: n("Дополнительные пожелания", 50),
      actual: n("Куплено деталей", 20),
      paid: n("Фактическая цена за деталь", 7),
      tokens: n("Собрано жетонов", 120),
      yes: n("Голосов за возврат", 2),
      no: n("За сохранение", 2),
    },
    (x) => {
      const remaining = Math.max(0, x.count - x.gift),
        minimum = remaining * x.rate + x.service;
      return {
        "Нужно купить": remaining,
        "Обязательная сумма": minimum,
        Цель: minimum + x.extra,
        "Собрано жетонов": x.tokens,
        "Не хватает до запуска": Math.max(0, minimum - x.tokens),
        "Разница из-за количества": (x.actual - remaining) * x.rate,
        "Разница из-за цены": (x.paid - x.rate) * x.actual,
        "Решение по остатку":
          x.yes === x.no ? "Открыто" : x.yes > x.no ? "Вернуть" : "Сохранить",
      };
    },
  );
  add(
    "split",
    "Возврат жетонов пропорционально взносам",
    {
      contributions: text("Взносы через запятую", "10,10,10"),
      balance: n("Вернуть", 10),
    },
    (x) => {
      const shares = list(x.contributions),
        total = sum(shares);
      need(total && x.balance <= total, "Проверьте взносы и остаток.");
      const allocation = shares.map((s) => floor((x.balance * s) / total));
      const order = shares
        .map((s, i) => [i, (x.balance * s) % total])
        .sort((a, b) => b[1] - a[1]);
      const rest = x.balance - sum(allocation);
      for (let i = 0; i < rest; i++) allocation[order[i][0]]++;
      return {
        "Возвраты по порядку взносов": allocation.join(", "),
        Итого: sum(allocation),
      };
    },
  );

  add(
    "batch",
    "Себестоимость партии",
    {
      count: n("Заготовки", 20, 1, 10000),
      waste: n("Брак", 0, 0, 10000),
      grams: n("Граммов на изделие", 150, 1, 100000),
      cost: n("Цена за килограмм, ₽", 400),
      setup: n("Наладка станка, ₽", 3000),
      price: n("Продажа единицы, ₽", 300),
      share: pct("Расходы на первый продукт, %", 60),
    },
    (x) => {
      need(x.count > x.waste, "Нужно хотя бы одно годное изделие.");
      const materials = (x.grams * x.cost * x.count) / 1000,
        all = materials + x.setup,
        good = x.count - x.waste;
      const part = Math.round(all * x.share) / 100,
        raw = x.grams * x.cost,
        unit = raw / 1000,
        margin = x.price * 1000 - raw;
      return {
        Сырьё: money(materials),
        "Подготовка партии": money(x.setup),
        "Годных изделий": good,
        "На одно годное": money(all / good),
        "Первый продукт": money(part),
        "Остальные продукты": money(Math.round(all * 100) / 100 - part),
        "Доля сырья в цене без брака": x.price
          ? show((unit * 100) / x.price) + "%"
          : "Нет цены",
        "До окупаемости наладки без брака":
          margin <= 0
            ? "Нерентабельно"
            : Math.max(1, ceil((x.setup * 1000) / margin)) + " изделий",
      };
    },
  );
  add(
    "tax",
    "Учебная шкала налога · условные правила",
    {
      wages: text("Доходы за год через запятую, ₽", "50000,50001"),
      cost: n("Затраты, ₽", 0),
      deduct: n("Вычет, ₽", 0),
      low: pct("Базовая ставка, %", 8),
      high: pct("Повышенная, %", 15),
      boundary: n("Порог, ₽", 100000),
      prepaid: text("Авансы через запятую, ₽", "200,400"),
    },
    (x) => {
      need(x.high >= x.low, "Повышенная ставка ниже основной.");
      const wages = list(x.wages),
        amount = sum(wages);
      const base = Math.max(0, amount - x.deduct),
        excess = Math.max(0, base - x.boundary);
      const tax = (v) =>
        Math.min(x.boundary, v) * x.low + Math.max(0, v - x.boundary) * x.high;
      let due = tax(base);
      return {
        "Совокупный доход": money(amount),
        "База с вычетом": money(base),
        Превышение: money(excess),
        "По высокой ставке": money((excess * x.high) / 100),
        "Налог с дохода": money(due / 100),
        "Налог с прибыли": money(tax(Math.max(0, base - x.cost)) / 100),
        "Эффективная ставка": amount ? show(due / amount) + "%" : "Нет дохода",
        "Остаток после каждого аванса": list(x.prepaid)
          .map((v) => money((due -= v * 100) / 100))
          .join(" → "),
      };
    },
  );
  add(
    "vat",
    "Косвенный налог уже в цене",
    {
      gross: n("Цена с налогом, ₽", 120),
      qty: n("Количество", 1, 1, 10000),
      rate: pct("Ставка, %", 20),
    },
    (x) => {
      const gross = x.gross * x.qty,
        vat = Math.round((gross * 100 * x.rate) / (100 + x.rate)) / 100;
      return {
        "С налогом": money(gross),
        "Включено налога": money(vat),
        "Без налога": money(gross - vat),
      };
    },
  );

  // Bounded change in kopecks. Try fewer low denominations first and use
  // the remainder capacity to cut off impossible subtrees.
  function change(counts, target) {
    const coins = [10, 100, 1000, 5000, 10000, 50000, 100000, 500000];
    const failed = new Set();
    function solve(i, rem) {
      if (i === coins.length) return rem === 0 ? [] : null;
      const key = i + "/" + rem;
      if (failed.has(key)) return null;
      const later = sum(
        coins.slice(i + 1).map((value, j) => value * counts[i + j + 1]),
      );
      const step = i + 1 === coins.length ? 1 : coins[i + 1] / coins[i];
      const max = Math.min(counts[i], floor(rem / coins[i]));
      for (let q = Math.max(0, ceil((rem - later) / coins[i])); q <= max; q++) {
        if ((rem / coins[i] - q) % step) continue;
        const result = solve(i + 1, rem - q * coins[i]);
        if (result) return [q, ...result];
      }
      failed.add(key);
      return null;
    }
    return solve(0, target);
  }
  add(
    "cash",
    "Касса · сдача и сверка",
    {
      counts: text(
        "Штук по 10 коп., 1, 10, 50, 100, 500, 1000, 5000 ₽",
        "10,0,0,0,0,4,0,0",
      ),
      due: n("Сдать, ₽", 50, 0, 100000),
      limit: n("Порог изъятия, ₽", 5000),
      expected: n("Ожидаемый остаток, ₽", 2001),
      transfer: n("Передано в сейф, ₽", 0),
      accepted: flag("Приём подтверждён"),
    },
    (x) => {
      const counts = list(x.counts, 200);
      need(
        counts.length === 8,
        "Введите восемь количеств, по одному на номинал. Для отсутствующих укажите 0.",
      );
      const coins = [10, 100, 1000, 5000, 10000, 50000, 100000, 500000];
      const total = sum(counts.map((v, i) => v * coins[i])) / 100,
        selection = change(counts, x.due * 100);
      return {
        "Фактический остаток": money(total),
        Монеты: money(counts[0] / 10 + counts[1] + counts[2] * 10),
        "Сдать, сохраняя мелочь": selection
          ? selection
              .map((v, i) => (v ? v + " × " + money(coins[i] / 100) : ""))
              .filter(Boolean)
              .join(", ") || "Не требуется"
          : "Невозможно",
        Расхождение: money(total - x.expected),
        "Рекомендовано изъять": money(Math.max(0, total - x.limit)),
        "В отдельную сверку":
          x.transfer && !x.accepted
            ? "Передача в сейф · " + money(x.transfer)
            : "Нет передач без отметки",
      };
    },
  );
  add(
    "internet",
    "Связь · сезон и переезд",
    {
      fee: n("Ежемесячный платёж, ₽", 600),
      pause: n("В паузе, ₽/мес.", 50),
      resume: n("Восстановление, ₽", 800),
      overlap: n("Месяцев двух подключений", 1, 0, 36),
      next: n("Новая линия, ₽/мес.", 550),
      install: n("Монтаж, ₽", 1200),
      device: n("Цена роутера, ₽", 3000),
      paid: n("В счёт выкупа внесено, ₽", 900),
    },
    (x) => ({
      "Первый месяц экономии на паузе":
        x.fee > x.pause
          ? floor(x.resume / (x.fee - x.pause)) + 1
          : "Пауза не дешевле",
      "Две линии за период": money(x.overlap * (x.next + x.fee)),
      "Разовый монтаж": money(x.install),
      "Остаток выкупа": money(Math.max(0, x.device - x.paid)),
    }),
  );

  add(
    "plan",
    "Связь · история тарифов",
    {
      months: text("По месяцам · 1 свой, 2 другой", "1,1,1,2,1,1"),
      promo: n("Льготных месяцев", 3, 0, 24),
      discounted: n("По акции, ₽", 250),
      normal: n("Без акции, ₽", 650),
      other: n("Другой план, ₽", 700),
      rent: n("Аренда устройства, ₽", 100),
      returned: n("Месяц приёма устройства, 0 — ещё в аренде", 0, 0, 120),
    },
    (x) => {
      let used = 0,
        peak = 0,
        month = "Нет роста";
      const bills = list(x.months, 2).map((plan, i) => {
        need(plan !== 0, "Используйте только коды 1 и 2.");
        const fee =
          plan === 2 ? x.other : used++ < x.promo ? x.discounted : x.normal;
        return fee + (!x.returned || i < x.returned ? x.rent : 0);
      });
      bills.forEach((v, i) => {
        if (i && v - bills[i - 1] > peak) {
          peak = v - bills[i - 1];
          month = i + 1;
        }
      });
      return {
        "Платежи по месяцам": bills.map(money).join(" · "),
        "Месяц максимального роста": month,
        Рост: money(peak),
      };
    },
  );
  add(
    "downtime",
    "Перерывы связи за сутки",
    {
      intervals: text(
        "Начало и конец в минутах от полуночи, через запятую",
        "0,60,30,90",
      ),
      rate: n("Компенсация за час, ₽", 40),
    },
    (x) => {
      const times = list(x.intervals, 1440),
        periods = [];
      need(times.length % 2 === 0, "Для каждого начала нужен конец.");
      for (let i = 0; i < times.length; i += 2) {
        need(times[i + 1] > times[i], "Конец должен быть позже начала.");
        periods.push([times[i], times[i + 1]]);
      }
      let end = 0,
        minutes = 0;
      for (const [a, b] of periods.sort((a, b) => a[0] - b[0])) {
        minutes += Math.max(0, b - Math.max(a, end));
        end = Math.max(end, b);
      }
      return {
        "Простой без повторов": minutes + " мин",
        "Условная компенсация": money((x.rate * minutes) / 60),
      };
    },
  );
  add(
    "decisions",
    "Нагрузка на проверяющих и точность",
    {
      total: n("Разобрано примеров", 200, 1),
      manual: pct("На ручную проверку, %", 5),
      correct: n("Совпадений с эталоном", 180),
    },
    (x) => {
      need(x.correct <= x.total, "Совпадений больше числа примеров.");
      const p = x.correct / x.total,
        z = 1.96,
        scale = 1 + (z * z) / x.total;
      const center = (p + (z * z) / (2 * x.total)) / scale;
      const width =
        (z *
          Math.sqrt(
            (p * (1 - p)) / x.total + (z * z) / (4 * x.total * x.total),
          )) /
        scale;
      return {
        "Ожидается обращений": show((x.total * x.manual) / 100),
        Совпадения: show(100 * p) + "%",
        "Интервал Уилсона 95%":
          show(100 * Math.max(0, center - width)) +
          "–" +
          show(100 * Math.min(1, center + width)) +
          "%",
      };
    },
  );
  add(
    "reconcile",
    "Сверка двух учебных выписок",
    {
      monthsA: text("Банк А · месяцы выгрузки одного года", "1,3,4"),
      monthsB: text("Банк Б · месяцы того же года", "1,2,3,4"),
      first: text(
        "А · статусы операций, через запятую",
        "hold,posted,reverted",
      ),
      second: text(
        "Б · статусы операций, через запятую",
        "reserved,done,cancel",
      ),
      booked: n("Проведённый остаток А, ₽", 10000),
      holds: text("Неподтверждённые блокировки А, ₽", "300,500"),
      sent: n("Перевод между своими счетами · списано в А, ₽", 1015),
      received: n("Поступило в Б, ₽", 1000),
    },
    (x) => {
      const result = {};
      for (const [name, raw, states] of [
        ["А", x.monthsA, x.first],
        ["Б", x.monthsB, x.second],
      ]) {
        const seen = new Set(list(raw, 12));
        need(!seen.has(0), "Месяцы с 1 до 12.");
        const series = [];
        for (let i = Math.min(...seen); i <= Math.max(...seen); i++)
          series.push(i + (seen.has(i) ? " ✓" : " · пропуск"));
        result["Покрытие банка " + name] = series.join(" / ");
        const dictionary = new Map([
          ["hold", "резерв"],
          ["posted", "проведено"],
          ["reverted", "отмена"],
          ["reserved", "резерв"],
          ["done", "проведено"],
          ["cancel", "отмена"],
        ]);
        result["Статусы банка " + name] = states
          .split(",")
          .map(
            (s) =>
              s.trim() +
              " → " +
              (dictionary.get(s.trim().toLowerCase()) || "сверьте обозначение"),
          )
          .join(" · ");
      }
      const holds = list(x.holds);
      result["Блокировки"] =
        holds.map(money).join(" + ") + " = " + money(sum(holds));
      result["Доступно"] = money(x.booked - sum(holds));
      result["Разница перевода"] =
        x.sent === x.received
          ? "Нет"
          : money(x.sent - x.received) +
            " · проверьте комиссию и связь операций";
      return result;
    },
  );

  add(
    "reconnect",
    "Переподключение · предварительная сверка",
    {
      old: text("Старое обозначение счёта", "А-17"),
      next: text("Новый код того же счёта", "A-29"),
      same: flag("Подтверждаю, что счёт тот же", true),
      notes: text(
        "Старые номера операций и заметки · через ;",
        "451 Подарок;552 Билеты",
      ),
      current: text("Номера операций в новом источнике", "451,800,802"),
    },
    (x) => {
      const fresh = x.current.split(",").map((v) => v.trim());
      need(
        x.old.trim() && x.next.trim() && fresh.every(Boolean),
        "Заполните оба кода и номера операций.",
      );
      const found = [],
        missing = [],
        history = [],
        seen = new Set();
      for (const item of x.notes.split(";")) {
        const m = item.trim().match(/^(\S+)\s+(.+)$/);
        need(
          m && !seen.has(m[1]),
          "Укажите по одной заметке на номер операции.",
        );
        seen.add(m[1]);
        const matched = x.same && fresh.filter((k) => k === m[1]).length === 1;
        (matched ? found : missing).push(item.trim());
        history.push(
          x.old + "/" + m[1] + (matched ? " ↔ " + x.next + "/" + m[1] : ""),
        );
      }
      if (x.same)
        for (const id of fresh)
          if (!seen.has(id)) history.push(x.next + "/" + id);
      return {
        "Сохранятся по уникальному номеру": found.join(" · ") || "Нет",
        "Без однозначной пары": missing.join(" · ") || "Нет",
        "Сводная история · только просмотр": history.join(" · "),
      };
    },
  );

  add(
    "scraps",
    "Обрезки и загрузка оборудования",
    {
      purchased: n("Купили для первой партии, м", 10),
      returned: n("Вернули в запас, м", 2),
      consumed: n("Нужно второй партии, м", 5),
      price: n("Цена метра, ₽", 50),
      margins: text("Прибыль по изделиям в ₽ через запятую", "300,600"),
      time: text("Минут на том же станке по изделиям", "10,30"),
    },
    (x) => {
      need(
        x.purchased >= x.returned,
        "Возвращается не больше первоначального запаса.",
      );
      const reuse = Math.min(x.returned, x.consumed);
      const p = list(x.margins),
        t = list(x.time);
      need(
        t.length === p.length && !t.includes(0),
        "Укажите положительное время для каждого изделия.",
      );
      const priority = p
        .map((v, i) => ({ id: i + 1, rate: (v * 60) / t[i] }))
        .sort((a, b) => b.rate - a.rate);
      return {
        "Первая партия": money((x.purchased - x.returned) * x.price),
        "Во вторую из запаса": reuse + " м",
        "Вторая партия": money(x.consumed * x.price),
        "Нужно докупить": money((x.consumed - reuse) * x.price),
        "В запасе": x.returned - reuse + " м",
        "Прибыль за час · по убыванию": priority
          .map((y) => "№ " + y.id + " · " + money(y.rate))
          .join(" / "),
      };
    },
  );
  add(
    "notes",
    "Размен и стартовая касса",
    {
      inventory: text("Количество 10, 50, 100, 500, 1000 ₽", "1,1,1,1,1"),
      out: text("Отдать купюр в том же порядке", "0,0,0,1,0"),
      incoming: text("Взамен", "0,0,5,0,0"),
      sales: n("Продажи, ₽", 5000),
      from: date("Начало выборки", "2027-06-01"),
      to: date("Конец выборки", "2027-06-07"),
      changes: text(
        "Сдача при прошлых покупках за эти даты, ₽",
        "50,200,300,200,15",
      ),
    },
    (x) => {
      const counts = [x.inventory, x.out, x.incoming].map((s) => list(s, 1000));
      const [have, give, get] = counts;
      const denominations = [10, 50, 100, 500, 1000];
      const total = (q) => sum(q.map((n, i) => n * denominations[i]));
      need(
        counts.every((q) => q.length === 5) &&
          give.every((n, i) => n <= have[i]) &&
          total(give) === total(get),
        "Проверьте остатки и равенство сумм размена.",
      );
      need(x.from <= x.to, "Проверьте даты выборки.");
      const after = have.map((n, i) => n + get[i] - give[i]);
      const left = [0, 0, ...after, 0],
        missing = [],
        recommended = after.slice();
      for (const [i, v] of list(x.changes, 10000).entries()) {
        const q = change(left, v * 100);
        if (q) q.forEach((k, j) => (left[j] -= k));
        else {
          missing.push("№ " + (i + 1) + " · " + money(v));
          if (v % 10 === 0) recommended[0] += v / 10;
        }
      }
      return {
        "В кассе до и после": money(total(have)) + " → " + money(total(after)),
        Продажи: money(x.sales),
        "После размена": after.join(", "),
        Выборка: x.from + " — " + x.to,
        "Нехватка сдачи": missing.join(" / ") || "Нет",
        "Старт с запасом десяток · для сумм кратных 10 ₽":
          recommended.join(", "),
      };
    },
  );

  add(
    "familyplan",
    "Семейный пакет и пробные опции",
    {
      lines: n("Номеров останется", 2, 0, 6),
      cost: n("Одна линия отдельно, ₽", 350),
      internet: n("Интернет отдельно, ₽", 650),
      rates: text(
        "Цены комплекта с 1, 2, 3, 4, 5 и 6 номерами, ₽",
        "780,980,1100,1300,1500,1600",
      ),
      date: date("Дата проверки", "2028-07-01"),
      bill: date("Следующий счёт", "2028-08-01"),
      trials: text(
        "Опции через ; · название, дата перехода, цена в ₽",
        "Голос 2028-07-10 120;Кино 2028-08-10 80",
      ),
    },
    (x) => {
      const rate = list(x.rates);
      need(x.date < x.bill && rate.length === 6, "Проверьте даты и шесть цен.");
      const upcoming = [];
      for (const line of x.trials.split(";")) {
        const m = line.trim().match(/^(.+)\s+(\d{4}-\d\d-\d\d)\s+(\d{1,6})$/);
        need(
          m &&
            Number.isFinite(Date.parse(m[2])) &&
            new Date(m[2]).toISOString().slice(0, 10) === m[2],
          "Пример записи — Кино 2028-08-10 80",
        );
        if (x.date <= m[2] && m[2] < x.bill)
          upcoming.push(m[1] + " · " + m[2] + " · " + money(+m[3]));
      }
      return {
        Отдельно: money(x.cost * x.lines + x.internet),
        Комплект: money(x.lines ? rate[x.lines - 1] : x.internet),
        "Станут платными до следующего счёта": upcoming.join(" / ") || "Нет",
      };
    },
  );

  add(
    "requests",
    "Проверка смены получателя · упражнение",
    {
      amount: n("Сумма, ₽", 1000, 1),
      limit: n("Свой лимит, ₽", 1500),
      uid: text("Старый ID получателя", "A21"),
      renamed: text("Новое отображаемое имя", "Новый магазин"),
      target: text("ID из сообщения", "В11"),
      oldWarning: flag("С прошлым ID связано предупреждение", true),
      channel: text("Канал проверки, известный заранее", "Телефон из договора"),
      checked: flag("Смену проверили через этот канал"),
      first: flag("Решение первого наставника · пересмотреть", true),
      second: flag("Решение второго наставника · пересмотреть"),
    },
    (x) => {
      need(
        [x.uid, x.renamed, x.target, x.channel].every((s) => s.trim()),
        "Заполните все обозначения.",
      );
      const moved = x.uid.trim() !== x.target.trim();
      return {
        "Сравнение · исходная сумма и имя одинаковы": moved
          ? "Изменился только ID · " + x.uid + " → " + x.target
          : "Нет смены получателя",
        "Личное правило":
          x.amount > x.limit
            ? "Выше своего лимита. Настраивается владельцем"
            : "В пределах своего лимита",
        "Предупреждение по постоянному ID": x.oldWarning
          ? x.uid +
            " · " +
            (moved
              ? "на новый ID не переносится"
              : x.renamed + " · сохраняется")
          : "Нет",
        "Отдельная проверка риска": moved
          ? x.checked
            ? "Получен ответ через " +
              x.channel +
              " · передайте на независимую проверку"
            : "Остановитесь и уточните через " + x.channel
          : x.oldWarning
            ? "Обязательна независимо от личного лимита"
            : "Нет в этом примере",
        "Совпадение двух введённых оценок":
          x.first === x.second ? "Согласовано" : "Отложить до согласования",
      };
    },
  );

  // Dates are calendar days in these worksheets, never instants at the student's timezone.
  const plusDays = (iso, n) =>
    new Date(Date.parse(iso) + 86400000 * n).toISOString().slice(0, 10);
  const csv = (s) =>
    s
      .split(",")
      .map((v) => v.trim())
      .filter(Boolean);
  const pairs = (s, count) =>
    s.split(";").map((row) => {
      const cells = row.split(",").map((v) => v.trim());
      need(
        cells.length === count && cells.every(Boolean),
        "Уточните строку. Поля разделяйте запятой, строки — точкой с запятой.",
      );
      return cells;
    });
  const amountOf = (v) => list(v)[0];
  const validDay = (s) => {
    need(
      /^20\d\d-\d\d-\d\d$/.test(s) &&
        Number.isFinite(Date.parse(s)) &&
        plusDays(s, 0) === s,
      "Уточните дату в формате ГГГГ-ММ-ДД.",
    );
    return s;
  };

  add(
    "seasonal",
    "Долг при сезонной выручке",
    {
      start: date("Первый месяц", "2028-01-01"),
      debt: n("Долг, ₽", 400, 1),
      weights: text("Месячные веса через запятую", "1,3"),
      revenue: text("Плановая выручка по месяцам, ₽", "100,300"),
      actual: text("Факт по месяцам, ₽ или — для расчёта с задержкой", "—"),
      delay: n("Сдвиг поступлений, мес.", 0, 0, 120),
      annual: pct("Ставка годовых, %", 0),
      balloon: pct("Финальный взнос, %", 0),
      minimum: n("Минимум основного долга в месяц, ₽", 0),
    },
    (x) => {
      const weights = list(x.weights),
        total = sum(weights),
        actual = list(x.revenue);
      need(total > 0, "Уточните поступления. Все веса равны нулю.");
      const end = x.debt * x.balloon;
      const rest = x.debt * 100 - end - weights.length * x.minimum * 100;
      need(rest >= 0, "Минимумы и финальный взнос превышают долг.");
      const observations = x.actual.trim() === "—" ? null : list(x.actual);
      need(
        !observations || observations.length === weights.length,
        "Для факта нужна одна сумма на каждый месяц.",
      );
      const rows = [],
        periods = new Map(),
        seasons = new Map();
      let balance = x.debt * 100,
        cash = 0,
        reserve = 0,
        acc = 0;
      const [year, month] = x.start.split("-").map(Number);
      weights.forEach((w, i) => {
        // Rounded cumulative shares keep both the final sum and zero-weight months exact.
        const main =
          Math.round(((acc + w) * rest) / total) -
          Math.round((acc * rest) / total) +
          x.minimum * 100 +
          (i === weights.length - 1 ? end : 0);
        const interest = Math.round((balance * x.annual) / 1200);
        const now = new Date(Date.UTC(year, month - 1 + i, 1)),
          mo = now.getUTCMonth();
        const quarter =
          now.getUTCFullYear() + " · " + (floor(mo / 3) + 1) + " кв.";
        periods.set(quarter, (periods.get(quarter) || 0) + main + interest);
        const label = ["Зима", "Весна", "Лето", "Осень"][
          floor(((mo + 1) % 12) / 3)
        ];
        const paid =
          (observations ? observations[i] : actual[i - x.delay] || 0) * 100;
        const season = seasons.get(label) || [0, 0];
        seasons.set(label, [
          season[0] + (actual[i] || 0) * 100,
          season[1] + paid,
        ]);
        balance -= main;
        cash += paid - main - interest;
        reserve = Math.max(reserve, -cash);
        acc += w;
        rows.push({
          date: now.toISOString().slice(0, 7),
          main,
          interest,
          deficit: main + interest - paid,
          cash,
        });
      });
      const top = rows
        .filter((r) => r.deficit > 0)
        .sort((a, b) => b.deficit - a.deficit)
        .slice(0, 3);
      const share = (i, v) => {
        const total = sum([...seasons.values()].map((s) => s[i]));
        return total ? show((v * 100) / total) + "%" : "нет базы";
      };
      return {
        "Основной долг по месяцам": rows
          .map((r) => money(r.main / 100))
          .join(" · "),
        "Проценты по месяцам": rows
          .map((r) => money(r.interest / 100))
          .join(" · "),
        "В том числе финальный взнос": money(end / 100),
        "Первый непокрытый месяц": rows.find((r) => r.cash < 0)?.date || "Нет",
        "Стартовый резерв": money(reserve / 100),
        "Наибольший дефицит":
          top.map((r) => r.date + " · " + money(r.deficit / 100)).join(" / ") ||
          "Нет",
        ...Object.fromEntries(
          [...periods].map(([k, v]) => [k, money(v / 100)]),
        ),
        ...Object.fromEntries(
          [...seasons].map(([k, [a, b]]) => [
            k,
            "План " +
              money(a / 100) +
              " · факт " +
              money(b / 100) +
              " · разница " +
              money((b - a) / 100) +
              " · доли " +
              share(0, a) +
              " → " +
              share(1, b),
          ]),
        ),
      };
    },
  );

  add(
    "homeCover",
    "Имущество и учебное страхование",
    {
      inventory: text(
        "Вещь, помещение, цена ₽, проверено · строки через ;",
        "Телевизор,зал,7000,2026-02-01;Стол,кухня,3000,2027-08-01",
      ),
      today: date("Сверка на", "2028-01-01"),
      age: n("Порог давности, дней", 365),
      wear: pct("Износ, %", 30),
      shares: text("Доли владельцев, %", "60,40"),
      perItem: n("На вещь, ₽", 5000),
      limit: n("Общая защита, ₽", 10000),
      cause: text("Случай", "пожар"),
      rules: text("Покрываемые случаи", "пожар,затопление"),
      events: text("Убытки по порядку, ₽", "300,500"),
      threshold: n("Условная франшиза, ₽", 0),
      premium: n("Годовая премия, ₽", 900),
    },
    (x) => {
      const items = new Map(),
        rooms = new Map();
      for (const [id, room, price, stamp] of pairs(x.inventory, 4))
        items.set(id, {
          id,
          room,
          price: amountOf(price),
          stamp: validDay(stamp),
        });
      const entries = [...items.values()],
        total = sum(entries.map((e) => e.price)),
        shares = list(x.shares, 100);
      need(sum(shares) <= 100, "Сумма долей превышает 100%.");
      for (const e of entries)
        rooms.set(e.room, (rooms.get(e.room) || 0) + e.price);
      const covered = csv(x.rules.toLowerCase()).includes(
        x.cause.trim().toLowerCase(),
      );
      let balance = x.limit,
        cost = x.premium;
      const payments = list(x.events).map((loss) => {
        const pay =
          covered && loss > x.threshold
            ? Math.min(balance, x.perItem, loss)
            : 0;
        balance -= pay;
        cost += loss - pay;
        return money(pay) + " · за свой счёт " + money(loss - pay);
      });
      return {
        Стоимость: money(total),
        Комнаты: [...rooms].map(([k, v]) => k + " · " + money(v)).join(" / "),
        Доли: shares.map((p) => money((p * total) / 100)).join(" · "),
        "Замена до и после износа": entries
          .map(
            (e) =>
              e.id +
              " · " +
              money(e.price) +
              " → " +
              money((e.price * (100 - x.wear)) / 100),
          )
          .join(" / "),
        Обновить:
          entries
            .filter(
              (e) =>
                (Date.parse(x.today) - Date.parse(e.stamp)) / 86400000 > x.age,
            )
            .map((e) => e.id)
            .join(", ") || "Нет",
        Случай: covered ? "Покрыт" : "Исключение",
        Выплаты: payments.join(" / "),
        "Остаток лимита": money(balance),
        "Без происшествий": money(x.premium),
        "С происшествиями": money(cost),
      };
    },
  );

  add(
    "invoice",
    "Отсрочка по накладным",
    {
      bills: text(
        "Поставщик, договор, №, сумма ₽, отгрузка, приёмка · строки через ;",
        "А,1,17,1000,2028-01-01,2028-01-05;Б,2,17,500,2028-01-03,2028-01-06",
      ),
      selected: n("Номер строки для сверки", 1, 1, 50),
      asOf: date("Дата акта", "2028-01-31"),
      limit: n("Лимит по договору, ₽", 1200),
      days: n("Отсрочка, дней", 10),
      accept: flag("Считать от приёмки"),
      paid: n("Оплачено, ₽", 350),
      when: date("Дата оплаты", "2028-01-20"),
      dispute: n("Оспаривается, ₽", 200),
      dates: text("Обещания клиента", "2028-01-12,2028-01-17"),
      advance: n("Финансирование, ₽", 900),
      fee: n("Комиссия, ₽", 20),
      reduction: n("Скидка на том же сроке, ₽", 150),
      stop: flag("Прекратить отсрочку на будущие поставки"),
    },
    (x) => {
      const entries = pairs(x.bills, 6),
        seen = new Set(),
        result = {};
      need(x.selected <= entries.length, "Укажите строку накладной.");
      let selected;
      entries.forEach(([supplier, contract, id, price, sent, accepted], i) => {
        const key = [supplier, contract, id].join(" · ");
        need(!seen.has(key), "Повтор поставщика, договора и номера.");
        seen.add(key);
        need(
          validDay(sent) <= validDay(accepted),
          "Дата приёмки раньше отгрузки.",
        );
        const due = plusDays(x.accept ? accepted : sent, x.days);
        const net =
          (sent <= x.asOf ? amountOf(price) : 0) -
          (i === x.selected - 1 && x.when <= x.asOf ? x.paid : 0);
        const debt = Math.max(0, net);
        result[key] =
          "До " +
          due +
          " · долг " +
          money(debt) +
          " · аванс " +
          money(Math.max(0, -net));
        if (i === x.selected - 1) selected = debt;
      });
      need(x.dispute <= selected, "Спор превышает непогашенную сумму.");
      return {
        ...result,
        "Доступно по лимиту": money(Math.max(0, x.limit - selected)),
        Бесспорно: money(selected - x.dispute),
        "Обещано и оплачено":
          csv(x.dates).map(validDay).join(" → ") +
          " · " +
          (x.when <= x.asOf && x.paid ? x.when : "Нет оплаты"),
        "Новые отгрузки": x.stop ? "Без отсрочки" : x.days + " дн.",
        "Получить сразу": money(x.advance - x.fee),
        "Скидка минус комиссия": money(x.reduction - x.fee),
      };
    },
  );

  add(
    "liquidity",
    "Календарь поступлений магазина",
    {
      date: date("Продажа", "2028-01-28"),
      time: n("Час продажи", 14, 0, 23),
      cutoffs: text("Провайдер, час отсечки · строки через ;", "А,15;Б,13"),
      lag: n("Рабочих дней до выплаты", 1, 0, 365),
      work: text("Рабочие выходные или —", "2028-01-29"),
      closed: text("Исключения или —", "2028-01-31"),
      until: date("Календарь известен по", "2028-03-01"),
      promised: date("Обещано", "2028-01-28"),
      received: date("Получено", "2028-01-31"),
      hour: n("Время получения, час", 15, 0, 23),
      gross: n("К получению, ₽", 1000),
      part: n("Уже поступило, ₽", 700),
      held: n("Удержано из остатка, ₽", 0),
      release: date("Освобождение", "2028-02-06"),
      asOf: date("Срез на", "2028-01-31"),
      fast: n("Выигрыш, дней", 2),
      extra: n("Доплата, ₽", 40),
      cash: n("Утром было, ₽", 200),
      bills: n("Обязательно до полудня, ₽", 150),
      week: text("Поступления по дням недели, ₽", "800,0,0,0,0,0,0"),
      costs: text("Платежи недели, ₽", "0,0,700,0,0,0,0"),
    },
    (x) => {
      need(
        x.held + x.part <= x.gross,
        "Освобождение и полученная часть превышают всю выплату.",
      );
      const isWork = (d) =>
        !csv(x.closed).includes(d) &&
        (csv(x.work).includes(d) || ![0, 6].includes(new Date(d).getUTCDay()));
      const output = {};
      for (const [name, hour] of pairs(x.cutoffs, 2)) {
        const cut = amountOf(hour);
        need(cut <= 23, "Уточните час отсечки.");
        let d = x.date,
          wait = x.lag + (x.time >= cut ? 1 : 0);
        for (let i = 0; i < 730 && d <= x.until && (wait || !isWork(d)); i++) {
          d = plusDays(d, 1);
          if (isWork(d) && wait) wait--;
        }
        output["Уточнено · " + name] =
          d > x.until || wait || !isWork(d) ? "Срок неизвестен" : d;
      }
      let delay = 0;
      const days = (Date.parse(x.received) - Date.parse(x.promised)) / 86400000;
      need(days <= 3660, "Для сравнения укажите период менее десяти лет.");
      for (let n = 1; n <= days; n++)
        delay += Number(isWork(plusDays(x.promised, n)));
      const payments = list(x.week),
        costs = list(x.costs);
      need(
        payments.length === 7 && costs.length === 7,
        "Нужны ровно семь дней недели.",
      );
      const minimum = (skip) => {
        let amount = x.cash;
        return Math.min(
          ...payments.map(
            (p, i) => (amount += (i === skip ? 0 : p) - costs[i]),
          ),
        );
      };
      const credited = x.received <= x.asOf ? x.part : 0,
        free = x.release <= x.asOf ? x.held : 0;
      return {
        Обещано: x.promised,
        ...output,
        Опоздание:
          x.received > x.until ? "Срок неизвестен" : delay + " раб. дн.",
        Ускорение: x.fast + " дн. · " + money(x.extra),
        Освобождение: x.release + " · " + money(x.held),
        "Получено на дату": money(credited + free),
        "Остаток на следующий день": money(x.gross - credited - free),
        "До полудня": money(
          x.cash +
            (x.received === x.asOf && x.hour < 12 ? credited : 0) -
            x.bills,
        ),
        "Минимум недели": money(minimum(-1)),
        "Без крупнейшей выплаты": money(
          minimum(payments.indexOf(Math.max(...payments))),
        ),
      };
    },
  );
  add(
    "tuition",
    "Учёба и потери заработка",
    {
      year: n("Курс", 2, 1, 20),
      fees: text("Плата за два семестра, ₽", "2500,2500"),
      books: text("Книги за два семестра, ₽", "500,200"),
      grant: n("Грант на книги за год, ₽", 1000),
      living: n("Проживание за семестр, ₽", 12000),
      intern: n("Практика за год, ₽", 1000),
      raise: pct("Повышение, %", 10),
      from: n("С курса", 3, 1, 20),
      extra: n("Дополнительных семестров проживания", 0, 0, 12),
      units: n("Зачтено единиц", 10, 1),
      retakes: n("Пересдачи, ₽", 0),
      license: n("Лицензии, ₽", 0),
      rent: n("Аренда, ₽", 0),
      food: n("Питание в месяц, ₽", 5000),
      wait: n("Месяцев до стипендии", 1, 0, 24),
      equipment: text(
        "Покупка, цена ₽ по всем программам · строки через ;",
        "Ноутбук,30000;Ноутбук,30000",
      ),
      shift: n("Начало смены, ч", 10, 0, 23),
      end: n("Конец смены, ч", 18, 1, 24),
      start: n("Начало занятий, ч", 8, 0, 23),
      finish: n("Конец занятий, ч", 12, 1, 24),
      rate: n("Доход за час, ₽", 300),
    },
    (x) => {
      const fees = list(x.fees),
        books = list(x.books);
      need(fees.length === 2 && books.length === 2, "Введите по две суммы.");
      need(
        x.shift < x.end && x.start < x.finish,
        "Уточните начало и конец в пределах дня.",
      );
      let grant = x.grant;
      const terms = fees.map((f, i) => {
        const covered = Math.min(books[i], grant);
        grant -= covered;
        return (
          (f * (100 + (x.year >= x.from ? x.raise : 0))) / 100 +
          books[i] -
          covered +
          x.living +
          (i ? x.intern + x.retakes : x.license + x.rent)
        );
      });
      const assets = new Map();
      for (const [id, value] of pairs(x.equipment, 2)) {
        need(
          !assets.has(id) || assets.get(id) === +value,
          "Уточните цену общей покупки.",
        );
        assets.set(id, amountOf(value));
      }
      const gear = sum([...assets.values()]);
      return {
        "Первый семестр": money(terms[0]),
        "Второй семестр": money(terms[1]),
        Год: money(sum(terms)),
        "Неиспользованный грант": money(grant),
        "Перенос окончания": money(x.extra * x.living),
        Зачтено: x.units,
        "За признанную единицу": money(sum(terms) / x.units),
        "Общие покупки": money(gear),
        "До стипендии с оплатой первого семестра": money(
          terms[0] + gear + x.food * x.wait,
        ),
        "Упущенный доход": money(
          Math.max(0, Math.min(x.end, x.finish) - Math.max(x.shift, x.start)) *
            x.rate,
        ),
      };
    },
  );
  add(
    "renovate",
    "Смета ремонта",
    {
      lots: text(
        "Материал, площадь, проёмы в м² · строки через ;",
        "Краска,4,0;Краска,4,0",
      ),
      pack: n("В упаковке, м²", 10, 1),
      unit: n("В тарифе, м²", 100, 1),
      charge: n("Стоимость по тарифу, ₽", 15000),
      included: text("Материалы в комплексной цене или —", "—"),
      plan: n("План работ, м²", 10),
      accepted: n("Принято, м²", 3),
      actual: n("Фактически, м²", 12),
      old: n("Старая ставка, ₽", 400),
      next: n("После пересмотра, ₽", 500),
      extra: n("Новые работы, ₽", 200),
      reserve: pct("Запас по неопределённым работам, %", 15),
      uncertain: n("База запаса, ₽", 4000),
      nights: n("Ночей переезда", 5),
      night: n("Ночь, ₽", 2000),
      phases: n("Доплата за этапность, ₽", 1500),
      refund: n("Возврат излишков, ₽", 500),
      delivery: n("Доставка, ₽", 150),
    },
    (x) => {
      const area = new Map(),
        result = {};
      for (const [name, gross, opening] of pairs(x.lots, 3)) {
        need(
          !csv(x.included.toLowerCase()).includes(name.toLowerCase()),
          name + " входит в договор. Уточните повторную строку.",
        );
        const net = amountOf(gross) - amountOf(opening);
        need(net >= 0, "Проёмы больше стен.");
        area.set(name, (area.get(name) || 0) + net);
      }
      for (const [name, v] of area)
        result["Материал · " + name] = v + " м² · упаковок " + ceil(v / x.pack);
      need(x.accepted <= x.actual, "Принято больше выполненного.");
      const fixed = x.accepted * x.old,
        remaining = x.actual - x.accepted,
        final = fixed + remaining * x.next + x.extra;
      return {
        ...result,
        "Цена за 1 м²": money(x.charge / x.unit),
        Запас: money((x.uncertain * x.reserve) / 100),
        Переезд: money(x.nights * x.night),
        Этапность: money(x.phases),
        "Принято по прежней цене": money(fixed),
        "Возврат с доставкой": money(x.refund - x.delivery),
        "Итого работ": money(final),
        "Изменение объёма": money((x.actual - x.plan) * x.old),
        "Изменение ставки": money(remaining * (x.next - x.old)),
        "Новые работы": money(x.extra),
        "Общее изменение": money(final - x.plan * x.old),
      };
    },
  );
  add(
    "drawdown",
    "Жизнь на накопления · учебная модель",
    {
      principal: n("Накоплено, ₽", 120000, 0, 100000000),
      keep: n("Неприкосновенный резерв, ₽", 0, 0, 100000000),
      withdraw: n("Нужная сумма ежемесячно, ₽", 1000),
      months: n("Срок, мес.", 120, 1, 600),
      annual: n("Годовые для расчёта равной выплаты, %", 0, 0, 50),
      rates: text("Доходность по годам, % · далее цикл заново", "0"),
      income: n("Доход в начале, ₽", 0),
      drop: n("Снижение дохода, ₽", 0),
      when: n("С месяца", 3, 1, 600),
      future: n("Будущая сумма, ₽", 110),
      inflation: pct("Рост цен за год, %", 10),
      home: n("Жильё сегодня, ₽", 1000),
      housing: pct("Рост цены жилья, %", 10),
      food: n("Продукты сегодня, ₽", 1000),
      groceries: pct("Рост цены продуктов, %", 5),
    },
    (x) => {
      need(x.keep <= x.principal, "Резерв превышает накопления.");
      const rates = x.rates.split(",").map((v) => {
        need(
          /^-?\d+$/.test(v.trim()) && +v >= -100 && +v <= 50,
          "Укажите годовые ставки от −100 до 50.",
        );
        return +v;
      });
      const available = x.principal - x.keep,
        r = x.annual / 1200;
      const payment = r
        ? (available * r) / (1 - (1 + r) ** -x.months)
        : available / x.months;
      const run = (months, sequence) => {
        let capital = available * 100,
          empty = 0,
          missing = 0,
          short = 0;
        const payments = [];
        for (let i = 0; i < months; i++) {
          const rate = sequence[floor(i / 12) % sequence.length];
          const desired =
            Math.max(
              0,
              x.withdraw -
                Math.max(0, x.income - (i + 1 >= x.when ? x.drop : 0)),
            ) * 100;
          capital = Math.max(0, capital + Math.round((capital * rate) / 1200));
          need(Number.isSafeInteger(capital), "Сократите срок или доходность.");
          const amount = Math.min(capital, desired);
          capital -= amount;
          if (amount) payments.push(money(amount / 100));
          if (!capital && !empty) empty = i + 1;
          if (amount < desired) {
            short++;
            missing += desired - amount;
          }
        }
        return {
          capital: money(capital / 100 + x.keep),
          empty,
          short,
          missing: money(missing / 100),
          payments,
        };
      };
      const base = run(x.months, rates),
        reverse = run(x.months, [...rates].reverse());
      const result = {
        Доступно: money(available),
        "Равная выплата": money(payment),
        "Месяцев с выплатами": base.payments.length,
        "Первые 12 выплат": base.payments.slice(0, 12).join(" · ") || "Нет",
        "Последняя выплата": base.payments.at(-1) || "Нет",
        "Остаток с резервом": base.capital,
        "Ставки в обратном порядке": reverse.capital,
        "Непокрытых месяцев": base.short,
        Недостача: base.missing,
        "Будущая сумма": money(x.future),
        "В ценах текущего года": money((x.future * 100) / (100 + x.inflation)),
        "Жильё через год": money((x.home * (100 + x.housing)) / 100),
        "Продукты через год": money((x.food * (100 + x.groceries)) / 100),
      };
      for (const years of [15, 20, 25]) {
        const v = run(years * 12, rates);
        result[years + " лет"] = v.empty
          ? "Исчерпание · месяц " + v.empty
          : v.capital;
      }
      return result;
    },
  );

  function evaluate(id, raw = {}) {
    const { fields, compute } = cases[id],
      values = {};
    for (const [key, f] of Object.entries(fields)) {
      let v = raw[key] ?? f.value;
      if (f.type === "number") {
        need(
          v !== "" &&
            Number.isSafeInteger(Number(v)) &&
            Number(v) >= f.min &&
            Number(v) <= f.max,
          f.label + " · целое число от " + f.min + " до " + f.max,
        );
        v = Number(v);
      } else if (f.type === "date") {
        need(
          /^(19|20|21)\d\d-\d\d-\d\d$/.test(v) &&
            Number.isFinite(Date.parse(v)) &&
            new Date(v).toISOString().slice(0, 10) === v,
          "Укажите дату с 1900 по 2199 год.",
        );
      } else if (f.type === "text")
        need(v.length <= 240, "Сократите список до 240 символов.");
      values[key] = v;
    }
    return compute(values);
  }

  function open(root) {
    root.innerHTML =
      '<section class="work-panel"><h3>Расчёты на примерах</h3><label>Выберите задачу<select></select></label>' +
      '<form><div class="pl-fields"></div><button class="primary">Рассчитать</button></form>' +
      '<div role="alert"></div><div class="pl-summary" role="status"></div><div data-archive></div></section>';
    const select = root.querySelector("select"),
      form = root.querySelector("form");
    const output = root.querySelector('[role="status"]'),
      alert = root.querySelector('[role="alert"]');
    const archive = root.querySelector("[data-archive]");
    for (const [key, c] of Object.entries(cases))
      select.add(new Option(c.title, key));
    let revision = 0;
    async function history(body) {
      const req = ++revision;
      try {
        const items = await api("planning-lab/batches", body);
        if (req !== revision) return;
        archive.replaceChildren();
        for (const { id, recipe, total_mills, good } of items) {
          const p = document.createElement("p");
          p.textContent =
            "Партия № " +
            id +
            " · " +
            recipe.count +
            " заготовок · " +
            recipe.grams +
            " г · " +
            money(recipe.cost) +
            "/кг · наладка " +
            money(recipe.setup) +
            " · брак " +
            recipe.waste +
            " · за годное изделие " +
            money(total_mills / 1000 / good);
          archive.append(p);
        }
        return true;
      } catch (e) {
        if (req === revision && select.value === "batch")
          alert.textContent = e.message;
        return false;
      }
    }
    function run() {
      output.replaceChildren();
      alert.textContent = "";
      try {
        const raw = Object.fromEntries(
          [...form.querySelectorAll("input")].map((n) => [
            n.name,
            n.type === "checkbox" ? n.checked : n.value,
          ]),
        );
        const result = evaluate(select.value, raw);
        for (const [key, v] of Object.entries(result)) {
          const box = document.createElement("div"),
            label = document.createElement("small"),
            value = document.createElement("b");
          label.textContent = key;
          value.textContent = String(v);
          box.append(label, value);
          output.append(box);
        }
        if (select.value === "reconnect" && raw.same) {
          const save = document.createElement("button");
          save.type = "button";
          save.className = "secondary";
          save.textContent =
            "Сохранить связанную историю учебного счёта в JSON";
          save.onclick = () => {
            const anchor = document.createElement("a");
            anchor.download = "practice-account.json";
            const file = {
              codes: [raw.old, raw.next],
              source: raw,
              history: result,
            };
            anchor.href = URL.createObjectURL(
              new Blob([JSON.stringify(file, null, 2)], {
                type: "application/json",
              }),
            );
            anchor.click();
            setTimeout(() => URL.revokeObjectURL(anchor.href), 1000);
          };
          output.append(save);
        }
        if (select.value === "batch") {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "secondary";
          button.textContent = "Закрыть партию · в истории видны последние 50";
          const token = key();
          button.onclick = async () => {
            button.disabled = true;
            const values = Object.fromEntries(
              Object.entries(raw).map(([k, v]) => [k, Number(v)]),
            );
            button.disabled = !(await history({ ...values, token }));
          };
          output.append(button);
        }
      } catch (error) {
        alert.textContent = error.message;
      }
    }
    select.onchange = () => {
      const panel = form.querySelector(".pl-fields");
      panel.replaceChildren();
      archive.hidden = select.value !== "batch";
      if (!archive.hidden) history();
      for (const [key, f] of Object.entries(cases[select.value].fields)) {
        const label = document.createElement("label"),
          input = document.createElement("input");
        input.type = f.type;
        input.name = key;
        label.textContent = f.label;
        if (f.type === "checkbox") {
          label.className = "pl-check";
          input.checked = f.value;
          label.prepend(input);
        } else {
          input.required = true;
          input.value = f.value;
          if (f.type === "number") {
            input.min = f.min;
            input.max = f.max;
          }
          if (f.type === "text") input.maxLength = 240;
          label.append(input);
        }
        panel.append(label);
      }
      run();
    };
    form.oninput = () => {
      output.replaceChildren();
      alert.textContent = "";
    };
    form.onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      run();
    };
    select.onchange();
  }
  return { cases, evaluate, open };
})();
if (typeof module !== "undefined") module.exports = MangoCalculators;
