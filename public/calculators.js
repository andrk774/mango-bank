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
        unit = (x.grams * x.cost) / 1000;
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
          x.price <= unit
            ? "Нерентабельно"
            : Math.max(1, ceil(x.setup / (x.price - unit))) + " изделий",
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
