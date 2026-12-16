(() => {
  "use strict";
  const { dateTime, zoneName, indicatorHealth } = window.marketData;
  const dayMs = 86400000;
  const id = (key) => document.getElementById(key);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  function link(label, url, cls) {
    const anchor = el("a", cls, label);
    if (url?.startsWith("https://")) {
      anchor.href = url;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
    }
    return anchor;
  }

  const numberFormats = new Map();
  function num(value, digits = 2, signed = false) {
    if (!Number.isFinite(value)) return "—";
    const key = digits + "/" + signed;
    if (!numberFormats.has(key)) {
      numberFormats.set(key, new Intl.NumberFormat("zh-CN", {
        minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: signed ? "exceptZero" : "auto",
      }));
    }
    return numberFormats.get(key).format(value);
  }

  const units = {
    people: " 人", rate: "%", growth: "%", gold: " 美元/盎司", oil: " 美元/桶",
    copper: " 美元/磅", balance: " 亿美元", pe: " 倍",
  };
  const percentKinds = ["index", "gold", "oil", "copper", "fx"];
  const precision = (kind) => ({ people: 0, fx: 4, decimal: 3, copper: 4 }[kind] ?? 2);
  const latest = (series) => series?.history.at(-1);
  const stamp = (day, freq) => freq === "monthly" ? day.slice(0, 7) : day;
  const price = (amount, kind) => num(amount, precision(kind)) + (units[kind] || "");

  function change(current, previous, kind) {
    if (!Number.isFinite(previous) || !Number.isFinite(current)) return null;
    const diff = current - previous;
    if (percentKinds.includes(kind)) return previous ? diff / Math.abs(previous) * 100 : null;
    return kind === "rate" ? diff * 100 : diff;
  }

  function delta(value, kind) {
    const node = el("span", "delta", "—");
    if (!Number.isFinite(value)) return node;
    const suffix = percentKinds.includes(kind) ? "%" :
      ({ rate: " bp", growth: " 个百分点", points: " 点" }[kind] || units[kind] || "");
    const digits = kind === "rate" ? 0 : percentKinds.includes(kind) ? 2 : precision(kind);
    node.textContent = num(value, digits, true) + suffix;
    if (value) node.dataset.sign = value > 0 ? "up" : "down";
    return node;
  }

  function nextMonth(day) {
    const date = new Date(day);
    date.setUTCMonth(date.getUTCMonth() + 1);
    return date.toISOString().slice(0, 10);
  }

  function previous(item) {
    const before = item.history.at(-2);
    if (!before || (item.frequency === "monthly" && nextMonth(before[0]) !== latest(item)[0])) return null;
    return before;
  }

  function lastChange(item) {
    const result = delta(change(latest(item)[1], previous(item)?.[1], item.kind), item.kind);
    if (previous(item)) result.title = "较 " + stamp(previous(item)[0], item.frequency);
    else if (item.history.length > 1) result.textContent = "上月缺值";
    return result;
  }

  function observation(item, compact = false, day = latest(item)[0]) {
    const date = el("span", "observation");
    const health = indicatorHealth(item, latest(item)[0]);
    const status = health.label;
    const time = el("time", "", compact ? day.slice(5).replace("-", "/") : stamp(day, item.frequency));
    time.dateTime = day;
    date.append(time);
    if (status && (!compact || health.warning)) {
      const flag = el("span", "data-flag", status);
      flag.dataset.warning = String(health.warning);
      date.append(flag);
    }
    const checked = item.last_success_at ? dateTime.format(new Date(item.last_success_at)) + " " + zoneName : "未知";
    date.title = [item.source, day, status, "上次成功采集 " + checked].filter(Boolean).join(" · ");
    return date;
  }

  // A weekly balance sheet and a daily reverse repo operation must share the same date.
  function liquidity(series) {
    const parts = [series.fed_assets, series.tga, series.rrp];
    if (parts.some((x) => !x)) return null;
    const [assets, tga, rrp] = parts.map((x) => new Map(x.history));
    const history = [];
    for (const [date, value] of assets) {
      if (tga.has(date) && rrp.has(date)) history.push([date, value - tga.get(date) - rrp.get(date)]);
    }
    if (!history.length) return null;
    return {
      label: "美元净流动性代理", kind: "balance", frequency: "weekly", history, stale_after_days: 14,
      source: "WALCL − WDTGAL − ON RRP（统一单位）", url: parts[0].url,
      last_success_at: parts.map((x) => x.last_success_at).sort()[0],
      fetch_status: parts.some((x) => x.fetch_status === "retained") ? "retained" : "ok",
    };
  }

  function prepare(data) {
    const series = {};
    for (const [key, item] of Object.entries(data.series)) {
      const history = (item.history || []).filter(([day, value]) => Number.isFinite(Date.parse(day)) && Number.isFinite(value));
      if (history.length) series[key] = { ...item, history };
    }
    if (series.cpi?.url?.includes("CPIAUCSL")) series.cpi.label = "CPI 同比 · 季调";
    const net = liquidity(series);
    if (net) series.net = net;
    return series;
  }

  function percentile(item) {
    const [date, current] = latest(item);
    const cutoff = Date.parse(date) - 365 * dayMs;
    const values = item.history.filter(([day]) => Date.parse(day) >= cutoff);
    if (values.length < 10 || Date.parse(date) - Date.parse(values[0][0]) < 300 * dayMs) return null;
    const rank = values.reduce((n, [, v]) => n + (v === current ? .5 : Number(v < current)), 0);
    return Math.round(100 * rank / values.length);
  }

  const riskLevels = ["平稳", "关注", "偏高", "高压"];
  function riskSeries(series) {
    if (!series.sp500 || !series.vix || !series.hy_oas) return [];
    const stocks = series.sp500.history;
    const vols = new Map(series.vix.history);
    const credit = new Map(series.hy_oas.history);
    const points = [];
    const tier = (n, lower, upper) => Number(n >= lower) + Number(n >= upper);
    stocks.forEach(([day, close], index) => {
      if (index < 62 || !vols.has(day) || !credit.has(day)) return;
      const baseDay = stocks[index - 20][0];
      if (!credit.has(baseDay)) return;
      const high = Math.max(...stocks.slice(index - 62, index + 1).map((row) => row[1]));
      const drawdown = Number(((close / high - 1) * 100).toFixed(8));
      const vix = vols.get(day);
      const widening = Math.round((credit.get(day) - credit.get(baseDay)) * 100);
      const scores = [tier(-drawdown, 5, 10), tier(vix, 20, 30), tier(widening, 25, 50)];
      const score = scores.reduce((a, b) => a + b);
      const level = Math.floor(score / 2);
      points.push({ day, index, drawdown, vix, widening, scores, score, level, baseDay,
        stockReturn: change(close, stocks[index - 20][1], "index") });
    });
    return points;
  }

  function groups(select, series, allowEmpty = false) {
    const sections = {
      "主要股指": ["sp500", "nasdaq", "shanghai", "hang_seng", "nikkei", "eurostoxx"],
      "商品与汇率": ["gold", "copper", "wti_future", "brent_future", "wti", "brent", "dollar", "jpy", "cny"],
      "利率与风险": ["vix", "move", "breadth", "forward_pe", "ust2y", "ust10y", "real10y", "yield_curve", "breakeven", "hy_oas", "ig_oas"],
      "货币政策与流动性": ["fed_lower", "fed_upper", "net", "fed_assets", "tga", "rrp", "nfci"],
    };
    const known = new Set(Object.values(sections).flat());
    sections["宏观指标"] = Object.keys(series).filter((k) => !known.has(k));
    select.replaceChildren();
    if (allowEmpty) select.add(new Option("＋ 对比指标", ""));
    for (const [label, keys] of Object.entries(sections)) {
      const group = el("optgroup");
      group.label = label;
      for (const key of keys) {
        if (series[key]) group.append(new Option(series[key].label, key));
      }
      if (group.childElementCount) select.append(group);
    }
  }

  window.marketAnalytics = { id, el, link, num, price, units, precision, stamp, change, delta, latest, previous,
    lastChange, observation, prepare, percentile, riskLevels, riskSeries, groups, dayMs, nextMonth };
})();
