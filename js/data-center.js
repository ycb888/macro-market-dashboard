(() => {
  "use strict";
  const { load, dateTime, zoneName, indicatorHealth, validDashboard } = window.marketData;
  const { id, el, num, price, units, delta, change, latest, prepare, groups, riskSeries, riskLevels,
    link, percentile, nextMonth } = window.marketAnalytics;
  let series = {};
  let signals = [];
  const picker = id("series");

  function switches(container, handler) {
    id(container).addEventListener("click", (e) => {
      if (!e.target.matches("button")) return;
      for (const button of id(container).querySelectorAll("button")) {
        button.setAttribute("aria-pressed", String(button === e.target));
      }
      handler();
    });
  }

  function backtest() {
    const days = Number(id("horizon").querySelector('[aria-pressed="true"]').dataset.days);
    const prices = series.sp500?.history || [];
    const samples = signals.filter((s) => s.index + days + 1 < prices.length);
    const last = signals.at(-1);
    id("reading").textContent = last ? last.day + " · " + last.scores.join(" + ") + " = " + last.score + " 分 · " + riskLevels[last.level] : "共同观测不足";
    id("sample").textContent = samples.length ? "信号日 " + samples[0].day + " 至 " + samples.at(-1).day + " · 之后 " + days + " 个交易日" : "历史样本不足";
    const results = id("returns");
    results.replaceChildren();
    riskLevels.forEach((label, level) => {
      const outcomes = samples.filter((s) => s.level === level)
        .map(({ index }) => change(prices[index + days + 1][1], prices[index + 1][1], "index"))
        .sort((a, b) => a - b);
      const n = outcomes.length;
      const row = el("tr");
      row.append(el("td", "", label), el("td", "", n));
      const mean = outcomes.reduce((sum, v) => sum + v, 0) / n;
      const median = (outcomes[Math.floor(n / 2)] + outcomes[Math.floor((n - 1) / 2)]) / 2;
      for (const value of [mean, median]) {
        const td = el("td");
        td.append(delta(value, "index"));
        row.append(td);
      }
      const positive = outcomes.filter((v) => v > 0).length;
      row.append(el("td", "", n ? num(100 * positive / n, 1) + "%" : "—"));
      results.append(row);
    });
  }

  function historyTable() {
    const item = series[picker.value];
    if (!item) return;
    const rows = id("history-rows");
    rows.replaceChildren();
    id("history-note").replaceChildren(link(item.source + " ↗", item.url), "  ·  " + item.history.length + " 个观测值");
    for (let i = item.history.length - 1; i >= 0; i--) {
      const [day, value] = item.history[i];
      const prior = item.history[i - 1];
      const diff = el("td");
      if (prior && item.frequency === "monthly" && nextMonth(prior[0]) !== day) diff.textContent = "上月缺值";
      else diff.append(delta(change(value, prior?.[1], item.kind), item.kind));
      const row = el("tr");
      row.append(el("td", "", day), el("td", "", price(value, item.kind)), diff);
      rows.append(row);
    }
    rows.closest(".table-wrap").scrollTop = 0;
  }

  function healthTable() {
    const warningOnly = id("filter").querySelector('[aria-pressed="true"]').dataset.filter === "warning";
    const rows = id("health-rows");
    rows.replaceChildren();
    let warningCount = 0;
    for (const [key, item] of Object.entries(series)) {
      const [day, value] = latest(item);
      const state = indicatorHealth(item, day);
      if (state.warning) warningCount++;
      if (warningOnly && !state.warning) continue;
      const label = el("td");
      const button = el("button", "action", item.label);
      button.addEventListener("click", () => {
        picker.value = key;
        historyTable();
        id("history").scrollIntoView();
      });
      label.append(button);
      const source = el("td");
      source.append(link(item.source + " ↗", item.url));
      const rank = percentile(item);
      const collected = item.last_success_at ? dateTime.format(new Date(item.last_success_at)) : "—";
      const row = el("tr");
      row.append(label, el("td", "", price(value, item.kind)), el("td", "", rank == null ? "—" : rank + "%"),
        el("td", "", day), el("td", "", collected), el("td", state.warning ? "warn" : "", state.label || "正常"), source);
      rows.append(row);
    }
    id("health-note").textContent = Object.keys(series).length + " 项（含派生指标） · " + warningCount + " 项需留意 · 采集时间为" + zoneName;
  }

  id("export").addEventListener("click", () => {
    const item = series[picker.value];
    if (!item) return;
    const unit = units[item.kind]?.trim() || "数值";
    const csv = ["观测日期," + unit, ...item.history.map(([day, value]) => day + "," + value)].join("\r\n");
    const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
    const anchor = el("a");
    anchor.href = url;
    anchor.download = picker.value + "-" + latest(item)[0] + ".csv";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  picker.addEventListener("change", historyTable);
  switches("filter", healthTable);
  switches("horizon", backtest);
  let collected = 0, checked = 0;
  const update = window.marketData.autoRefresh(async () => {
    const stamp = id("stamp");
    try {
      const { data, bundled } = await load("market_dashboard.json", 13 * 3600000, validDashboard);
      const time = Date.parse(data.collected_at);
      const check = Date.parse(data.checked_at || data.collected_at);
      const first = !collected;
      if (time < collected || (time === collected && check < checked)) {
        stamp.textContent = "保留上次快照 " + dateTime.format(new Date(collected)) + " " + zoneName;
      } else {
        if (time > collected || check > checked) {
          const selected = picker.value;
          const table = id("history-rows").closest(".table-wrap");
          const scroll = table.scrollTop;
          series = prepare(data);
          signals = riskSeries(series);
          groups(picker, series);
          if (series[selected]) picker.value = selected;
          backtest();
          historyTable();
          if (picker.value === selected) table.scrollTop = scroll;
          collected = time;
          checked = check;
        }
        stamp.textContent = (bundled ? "随站快照 " : "最近采集 ") + dateTime.format(new Date(time)) + " " + zoneName;
      }
      healthTable();
      if (first && ["#health", "#signals", "#history"].includes(location.hash)) id(location.hash.slice(1)).scrollIntoView();
    } catch (error) {
      console.error(error);
      stamp.textContent = collected ? "保留上次快照 " + dateTime.format(new Date(collected)) + " " + zoneName
        : "数据读取失败，稍后将自动重试。";
      if (collected) healthTable();
    }
  });
  update();
})();
