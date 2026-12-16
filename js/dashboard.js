(() => {
  "use strict";
  const { id, el, link, num, stamp, price, change, delta, latest, previous, lastChange, observation,
    prepare, percentile, riskLevels, riskSeries, groups, dayMs } = window.marketAnalytics;
  const { dateTime, zone, zoneName, indicatorHealth, NEWS_MAX_AGE, load, validDashboard, validNews } = window.marketData;
  const { dial, riskColors, spark, windowRows, plot } = window.marketCharts;
  const primary = id("trend-indicator");
  const compare = id("compare");
  const canvas = id("trend-chart");
  const tip = id("tip");
  const quotes = {
    stocks: ["sp500", "nasdaq", "shanghai", "hang_seng", "nikkei", "eurostoxx"],
    assets: ["gold", "wti_future", "brent_future", "copper", "jpy", "cny"],
    rates: ["ust2y", "ust10y", "real10y", "breakeven", "hy_oas", "ig_oas"],
  };
  let series = {};
  let events = [];
  let chartRows = [];
  let chartItems = [];
  let cursor = -1;
  let nearest;
  let latestRisk;
  const easternDate = new Intl.DateTimeFormat("sv-SE", { timeZone: "America/New_York" });
  let snapshotTime = 0;
  let newsTime = 0;
  const active = (key) => id(key).querySelector('[aria-pressed="true"]');
  const has = (key) => Boolean(series[key]);

  function tabs(key, render) {
    id(key).addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button) return;
      for (const choice of id(key).querySelectorAll("button")) {
        choice.setAttribute("aria-pressed", String(choice === button));
      }
      render();
    });
  }

  function renderRisk() {
    latestRisk = riskSeries(series).at(-1);
    const section = id("summary");
    const status = id("level");
    id("risk-parts").replaceChildren();
    id("score").replaceChildren();
    id("dial").hidden = !latestRisk;
    if (!latestRisk) {
      status.textContent = "样本不足";
      id("risk-note").textContent = "缺少标普、VIX 或信用利差的同日历史数据。";
      return;
    }
    const { score, level, drawdown, vix, widening, day, stockReturn, scores } = latestRisk;
    const delayed = Date.now() - Date.parse(day) > 5 * dayMs;
    status.textContent = (delayed ? "历史 · " : "") + riskLevels[level];
    section.style.setProperty("--risk", riskColors[level]);
    id("score").append(String(score), el("small", "", " / 6"));
    dial(id("dial"), score);
    const spread = widening ? (widening > 0 ? "走阔 " : "收窄 ") + Math.abs(widening) + " bp" : "持平";
    id("risk-note").textContent = "近 20 个交易日，标普 500 " + num(stockReturn, 2, true) + "%，高收益债利差" + spread + "。";
    id("risk-asof").textContent = "共同观测日 " + day + "  ·  评分与回测 ↗";
    const factors = [
      ["63 日高点回撤", num(drawdown) + "%", "sp500"],
      ["VIX 波动率", num(vix), "vix"],
      ["20 日利差变化", num(widening, 0, true) + " bp", "hy_oas"],
    ];
    factors.forEach(([label, value, key], i) => {
      const factor = el("button", "risk-factor");
      const track = el("span", "meter");
      track.style.setProperty("--fill", riskColors[[0, 2, 3][scores[i]]]);
      track.style.setProperty("--width", [30, 65, 100][scores[i]] + "%");
      factor.append(el("span", "", label), el("strong", "", value), track);
      factor.title = "风险分项 " + scores[i] + " / 2 · 查看走势";
      factor.addEventListener("click", () => showChart(key));
      id("risk-parts").append(factor);
    });
  }

  function showChart(key, peer = "") {
    primary.value = key;
    compare.value = peer;
    renderTrend();
    primary.closest(".trend-panel").scrollIntoView({ block: "nearest" });
  }

  function renderQuotes() {
    const cards = id("stocks");
    cards.replaceChildren();
    for (const key of quotes[active("quotes").dataset.tab]) {
      const item = series[key];
      if (!item) continue;
      const button = el("button", "stock-card");
      button.dataset.key = key;
      button.setAttribute("aria-pressed", String(key === primary.value));
      const label = el("span", "stock-label", item.label.replace("美国 ", "").replace("国债收益率", "美债"));
      const heading = el("span", "stock-head");
      heading.append(label, observation(item, true));
      const quote = el("span", "stock-quote");
      const figure = el("strong", "stock-value", num(latest(item)[1], item.kind === "fx" || item.kind === "copper" ? 4 : 2)
        + (item.kind === "rate" ? "%" : ""));
      quote.append(figure, lastChange(item));
      const mini = el("canvas", "spark");
      mini.setAttribute("aria-hidden", "true");
      button.title = item.label + " · " + price(latest(item)[1], item.kind) + " · 近 30 个观测值";
      button.append(heading, quote, mini);
      button.addEventListener("click", () => showChart(key));
      cards.append(button);
      spark(mini, item);
    }
    if (!cards.children.length) cards.append(el("p", "empty", "该快照暂缺这组行情。"));
  }

  function trace() {
    if (cursor < 0) tip.hidden = true;
    nearest = plot(canvas, chartRows, chartItems, cursor, tip);
  }

  function renderTrend() {
    const item = series[primary.value];
    if (!item) return;
    if (compare.value === primary.value) compare.value = "";
    for (const option of compare.options) option.disabled = option.value === primary.value;
    const peer = series[compare.value];
    primary.title = item.label;
    compare.title = peer?.label || "选择对比指标";
    const days = Number(active("trend-window").dataset.days);
    chartItems = peer ? [item, peer] : [item];
    chartRows = windowRows(item, peer, days);
    cursor = -1;
    tip.hidden = true;
    const overview = id("trend-overview");
    const caption = id("trend-caption");
    const empty = id("trend-empty");
    const enough = chartRows.length >= 2;
    overview.replaceChildren();
    caption.replaceChildren();
    canvas.hidden = !enough;
    empty.hidden = enough;
    for (const card of document.querySelectorAll(".stock-card")) {
      card.setAttribute("aria-pressed", String(card.dataset.key === primary.value));
    }
    if (!enough) {
      nearest = null;
      empty.textContent = peer ? "所选区间没有足够的共同观测日，请更换指标或延长区间。" : "所选时段不足两个观测值。";
      overview.append(el("strong", "", price(latest(item)[1], item.kind)), observation(item));
      caption.append(link(item.source, item.url));
      return;
    }
    const first = chartRows[0];
    const last = chartRows.at(-1);
    const interval = stamp(first[0], item.frequency) + " — " + stamp(last[0], item.frequency);
    chartItems.forEach((entry, i) => {
      const legend = el("div", "chart-stat");
      if (peer) legend.append(el("span", i ? "peer" : "primary", i ? "右轴" : "左轴"));
      legend.append(el("strong", "", price(last[i + 1], entry.kind)));
      if (!peer) {
        const label = { daily: "日变动", weekly: "周变动", monthly: "较上月" }[item.frequency];
        legend.append(el("span", "dim", label), lastChange(item));
      }
      legend.append(el("span", "dim", "区间"), delta(change(last[i + 1], first[i + 1], entry.kind), entry.kind));
      overview.append(legend);
    });
    const monthly = chartItems.some((entry) => entry.frequency === "monthly");
    caption.append(el("span", "", interval + (peer ? " · 共同观测日" : "")
      + (monthly ? " · 月度数据按统计期标注，公布时间通常更晚" : "")));
    for (const entry of chartItems) {
      const health = indicatorHealth(entry, latest(entry)[0]);
      const source = link([entry.source, health.label].filter(Boolean).join(" · "), entry.url);
      if (health.warning) source.className = "warn";
      caption.append(source);
    }
    canvas.setAttribute("aria-label", chartItems.map((x) => x.label).join(" 对比 ") + "，" + interval + "，使用左右方向键逐日查看");
    trace();
  }

  canvas.addEventListener("pointermove", (event) => {
    if (!nearest) return;
    cursor = nearest(event.clientX - canvas.getBoundingClientRect().left);
    trace();
  });
  function hideCursor() {
    cursor = -1;
    trace();
  }
  canvas.addEventListener("pointerleave", hideCursor);
  canvas.addEventListener("blur", hideCursor);
  canvas.addEventListener("keydown", (e) => {
    if (e.key === "Escape") return hideCursor();
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    if (cursor < 0) cursor = chartRows.length - 1;
    else cursor = Math.min(chartRows.length - 1, Math.max(0, cursor + (e.key === "ArrowRight" ? 1 : -1)));
    trace();
  });

  function watchList(target, entries) {
    const list = id(target);
    list.replaceChildren();
    for (const [key, name] of entries) {
      const item = series[key];
      if (!item) continue;
      const button = el("button", "watch-row");
      const rank = percentile(item);
      button.title = item.label + (rank == null ? "" : " · 近一年分位 " + rank + "%") + " · 查看走势";
      const label = el("span", "watch-label", name);
      label.append(observation(item, true));
      button.append(label, el("strong", "", price(latest(item)[1], item.kind)), lastChange(item));
      button.addEventListener("click", () => showChart(key));
      list.append(button);
    }
    if (!list.children.length) list.append(el("p", "empty", "当前快照暂无数据。"));
  }

  function drawLiquidity() {
    if (series.net) plot(id("liquidity-chart"), windowRows(series.net, null, 365), [series.net]);
  }

  function renderPolicy() {
    const net = series.net;
    id("net-compare").disabled = !net || !series.sp500;
    id("net-value").replaceChildren();
    id("liquidity-chart").hidden = !net;
    if (net) {
      const [day, value] = latest(net);
      const history = new Map(net.history);
      const target = id("net-value");
      target.append(el("strong", "", price(value, net.kind)));
      for (const weeks of [4, 13]) {
        const start = new Date(Date.parse(day) - weeks * 7 * dayMs).toISOString().slice(0, 10);
        const diff = delta(change(value, history.get(start), net.kind), net.kind);
        if (!history.has(start)) diff.textContent = "缺值";
        diff.title = start + (history.has(start) ? " 至 " + day : " 缺少同日观测");
        target.append(el("span", "dim", weeks + " 周"), diff);
      }
      id("net-note").textContent = day + " · 美联储总资产 − TGA − 隔夜逆回购。以下分项按该日对齐，缺值时不跨日填补。";
      drawLiquidity();
    } else id("net-note").textContent = "净流动性暂缺同日观测。";
    id("balances").replaceChildren();
    for (const key of ["fed_assets", "tga", "rrp"].filter(has)) {
      const item = series[key];
      const btn = el("button", "balance");
      const asOf = net ? new Map(item.history).get(latest(net)[0]) : latest(item)[1];
      btn.append(el("span", "", item.label), el("strong", "", price(asOf, "balance")), observation(item, false, latest(net)?.[0]));
      btn.addEventListener("click", () => showChart(key));
      id("balances").append(btn);
    }
    const rate = id("policy-rate");
    const rates = has("fed_lower") && has("fed_upper") ? windowRows(series.fed_lower, series.fed_upper, 365) : [];
    const next = events.find((x) => x.source === "Federal Reserve" && x.date >= easternDate.format(new Date()));
    id("next-fed").textContent = next ? "决议日 " + next.date + " 美东" : "";
    rate.replaceChildren();
    if (rates.length) {
      const [day, lower, upper] = rates.at(-1);
      rate.append(el("span", "", "联邦基金目标区间"), el("strong", "", num(lower) + "% – " + num(upper) + "%"),
        el("span", "", day));
    }
    watchList("credit", [["ust2y", "2 年期美债"], ["ust10y", "10 年期美债"], ["yield_curve", "10 年 − 2 年"],
      ["breakeven", "10 年盈亏平衡通胀率"], ["ig_oas", "投资级债 OAS"], ["hy_oas", "高收益债 OAS"]]);
  }

  function surprise(event) {
    const parse = (value) => /^([+-]?\d*\.?\d+)([%KMB]?)$/i.exec(value?.replaceAll(",", "") || "");
    const a = parse(event.actual);
    const b = parse(event.forecast);
    if (!a || !b || a[2].toUpperCase() !== b[2].toUpperCase()) return "—";
    const digits = Math.max(...[a, b].map((v) => v[1].split(".")[1]?.length || 0));
    return num(Number(a[1]) - Number(b[1]), digits, true) + (a[2] === "%" ? " 个百分点" : a[2]);
  }

  function renderMacro() {
    const actual = active("macro-tabs").dataset.tab === "surprise";
    const columns = actual ? ["美国经济发布", "实际", "预期", "前值", "预期差"] : ["指标", "最新值", "前值", "变化", "观测期"];
    const head = el("tr");
    for (const c of columns) head.append(el("th", "", c));
    id("macro-head").replaceChildren(head);
    const rows = id("macro-rows");
    rows.replaceChildren();
    if (actual) {
      const published = events.filter((x) => x.actual && Date.parse(x.at) <= Date.now()).reverse();
      for (const event of published.slice(0, 15)) {
        const row = el("tr");
        const title = el("td");
        title.append(link(event.name, event.url), el("small", "sub", dateTime.format(new Date(event.at)) + " · " + (event.period || "美国")));
        const forecast = el("td", "", event.forecast || "—");
        if (event.forecast) {
          forecast.title = event.forecast_at ? "公布前记录于 " + dateTime.format(new Date(event.forecast_at)) + " " + zoneName :
            "MarketWatch 发布页列示的预期，未在公布前存档";
          if (!event.forecast_at) forecast.append(" *");
        }
        row.append(title, el("td", "", event.actual), forecast, el("td", "", event.previous || "—"), el("td", "", surprise(event)));
        rows.append(row);
      }
      id("macro-note").textContent = published.length ?
        "实际值减市场预期。* 为 MarketWatch 发布后列示的预期，未在公布前存档。缺值或单位不一致时不计算。" :
        "暂缺附带实际值的发布，请查看宏观指标。";
    } else {
      for (const key of ["cpi", "cpi_mom", "core_cpi", "core_cpi_mom", "core_pce", "ppi", "payroll", "unemployment",
        "claims", "nfci", "us_cli", "china_cli", "japan_cli"].filter(has)) {
        const item = series[key];
        const row = el("tr");
        const label = el("td");
        const button = el("button", "action", item.label);
        button.addEventListener("click", () => showChart(key));
        label.append(button);
        const fmt = (p) => {
          if (!p) return "—";
          if (["cpi", "cpi_mom", "core_cpi", "core_cpi_mom", "ppi", "unemployment"].includes(key)) return num(p[1], 1) + "%";
          return price(p[1], item.kind);
        };
        const diff = el("td");
        diff.append(lastChange(item));
        const date = el("td");
        date.append(observation(item));
        row.append(label, el("td", "", fmt(latest(item))), el("td", "", fmt(previous(item))), diff, date);
        rows.append(row);
      }
      id("macro-note").textContent = "CPI 的季调口径见指标名称。变化按显示前的精度计算，缺月不跨期比较。OECD 领先指标以 100 为趋势线。";
    }
  }

  function renderCalendar() {
    const end = Date.now() + Number(active("calendar-window").dataset.tab) * dayMs;
    const list = id("events-list");
    list.replaceChildren();
    const today = easternDate.format(new Date());
    const upcoming = events.filter((event) => event.at ? Date.parse(event.at) > Date.now() && Date.parse(event.at) <= end :
      event.date >= today && event.date <= easternDate.format(end));
    for (const event of upcoming) {
      const row = el("div", "event-row");
      const date = el("time", "", event.at ? dateTime.format(new Date(event.at)) : event.date.slice(5) + " 美东");
      const title = el("div");
      title.append(link(event.name, event.url), el("small", "sub", [event.source, event.period].filter(Boolean).join(" · ")));
      const details = el("div", "estimates");
      if (event.forecast) details.append("预期 " + event.forecast);
      if (event.previous) details.append(el("small", "sub", "前值 " + event.previous));
      row.append(date, title, details);
      list.append(row);
    }
    if (!upcoming.length) list.append(el("p", "empty", "未来时段暂无可确认的安排，可查阅发布机构日历。"));
  }

  async function indicators() {
    const status = id("dashboard-status");
    try {
      const { data, bundled } = await load("market_dashboard.json", 13 * 3600000, validDashboard);
      if (Date.parse(data.collected_at) < snapshotTime) {
        status.textContent = "保留上次快照 · " + dateTime.format(new Date(snapshotTime));
        return;
      }
      snapshotTime = Date.parse(data.collected_at);
      series = prepare(data);
      const current = primary.value;
      const other = compare.value;
      groups(primary, series);
      groups(compare, series, true);
      if (series[current]) primary.value = current;
      if (series[other]) compare.value = other;
      const flagged = Object.entries(series).filter(([k, s]) => k !== "net" && indicatorHealth(s, latest(s)[0]).warning).length;
      status.replaceChildren(el("span", "", (bundled ? "随站快照 " : "最近采集 ") + dateTime.format(new Date(snapshotTime))));
      if (flagged) {
        const warning = el("a", "warn", flagged + " 项需留意");
        warning.href = "data-center.html#health";
        status.append(warning);
      }
      events = data.calendar?.events || [];
      id("calendar-zone").textContent = zoneName;
      const retained = data.calendar?.retained || [];
      const checked = data.calendar?.updated?.MarketWatch;
      id("calendar-note").textContent = [checked ? "预期更新 " + dateTime.format(new Date(checked)) : "预期暂缺",
        retained.length ? "来源待更新 " + retained.join("、") : "仅列已公布的日程"].join(" · ");
      renderRisk();
      renderQuotes();
      watchList("risk-list", [["vix", "VIX 波动率"], ["move", "MOVE 债市波动率"], ["real10y", "10 年实际收益率"],
        ["hy_oas", "高收益债 OAS"], ["dollar", "广义美元指数"], ["breadth", "等权相对强弱 · 20 日"], ["forward_pe", "标普远期市盈率"]]);
      renderTrend();
      renderPolicy();
      renderMacro();
      renderCalendar();
    } catch (error) {
      console.error(error);
      status.textContent = snapshotTime ? "刷新失败，保留 " + dateTime.format(new Date(snapshotTime)) + " 快照" : "暂时无法读取指标，请重试";
    }
  }

  async function headlines() {
    const health = id("headline-status");
    try {
      const { data } = await load("market_news.json", NEWS_MAX_AGE, validNews);
      if (Date.parse(data.collected_at) < newsTime) return;
      newsTime = Date.parse(data.collected_at);
      health.hidden = Date.now() - newsTime <= NEWS_MAX_AGE;
      health.textContent = "新闻已超过 90 分钟未更新 · 最近采集 " + dateTime.format(new Date(newsTime));
      const items = data.items.filter((item) => item.url?.startsWith("https://") && Date.parse(item.published_at) <= Date.now());
      const media = (item) => ["bbc", "bloomberg"].includes(item.group);
      const recent = items.filter((x) => media(x) && Date.now() - Date.parse(x.published_at) < 7 * dayMs);
      const focus = recent.filter((x) => x.priority === "high" && Date.now() - Date.parse(x.published_at) < dayMs);
      const official = items.filter((x) => !media(x) && Date.now() - Date.parse(x.published_at) < 95 * dayMs);
      const fed = official.find((x) => x.group === "fed" && /issues FOMC statement/i.test(x.title));
      for (const [key, picks] of [["headline-list", [...focus, ...recent]], ["official", fed ? [fed, ...official] : official]]) {
        const list = id(key);
        list.replaceChildren();
        for (const item of Array.from(new Set(picks)).slice(0, 4)) {
          const row = el("div", "headline");
          const meta = el("span", "dim", dateTime.format(new Date(item.published_at)) + "  ·  " + item.source);
          row.append(meta, link(item.title, item.url));
          if (media(item) && item.impact?.watch) row.append(el("small", "sub", "跟踪  " + item.impact.watch));
          list.append(row);
        }
        if (!list.children.length) list.append(el("p", "empty", "暂无近期发布"));
      }
    } catch {
      health.hidden = false;
      health.textContent = "新闻加载失败，可在市场新闻页重试。";
    }
  }

  tabs("quotes", renderQuotes);
  tabs("trend-window", renderTrend);
  tabs("macro-tabs", renderMacro);
  tabs("calendar-window", renderCalendar);
  primary.addEventListener("change", renderTrend);
  compare.addEventListener("change", renderTrend);
  id("net-compare").addEventListener("click", () => showChart("net", "sp500"));
  const resize = new ResizeObserver(() => {
    if (latestRisk) dial(id("dial"), latestRisk.score);
    for (const node of document.querySelectorAll(".stock-card")) spark(node.querySelector("canvas"), series[node.dataset.key]);
    trace();
    drawLiquidity();
  });
  resize.observe(canvas.parentElement);
  resize.observe(id("stocks"));
  resize.observe(id("liquidity-chart").parentElement);

  async function refresh() {
    if (id("reload").disabled) return;
    id("reload").disabled = true;
    await Promise.all([indicators(), headlines()]);
    id("reload").disabled = false;
  }
  id("reload").addEventListener("click", refresh);
  refresh().then(() => {
    if (["#macro", "#policy", "#risk", "#headlines"].includes(location.hash)) id(location.hash.slice(1)).scrollIntoView();
  });
  setInterval(() => { if (!document.hidden) refresh(); }, 5 * 60000);
})();
