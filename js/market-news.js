(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const hour = 3_600_000;
  const pageSize = 20;
  const categories = {
    markets: "股市与资金", macro: "宏观与央行", geopolitics: "政策与地缘", corporate: "公司与行业",
  };
  const directions = { bullish: "利好", bearish: "利空", mixed: "分化", watch: "待确认" };
  const marketData = window.marketData;
  const { dateTime, zoneName } = marketData;
  const search = byId("search");
  let mode = "all";
  const number = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
  const signed = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2, signDisplay: "exceptZero" });

  const controls = ["period", "category", "direction", "publisher"].map(byId);
  const refresh = byId("refresh-news");
  const feedStatus = byId("feed-status");
  const events = byId("events");
  const streamStatus = byId("stream-status");
  const itemCount = byId("item-count");
  const more = byId("more-events");
  const template = byId("event-template");

  let snapshot = null;
  let retainedFrom = "";
  let visibleLimit = pageSize;
  let metricSnapshot = null;

  function safeArticle(item) {
    if (!item || typeof item.url !== "string" || typeof item.title !== "string" || !item.impact
        || !Object.hasOwn(directions, item.impact.direction) || !Object.hasOwn(categories, item.category)) return false;
    try {
      return new URL(item.url).protocol === "https:";
    } catch {
      return false;
    }
  }

  function createEvent(item) {
    const row = template.content.cloneNode(true);
    const set = (selector, value) => { row.querySelector(selector).textContent = value; };
    const time = row.querySelector("time");
    time.dateTime = item.published_at;
    time.textContent = dateTime.format(new Date(item.published_at));
    set(".event-source", item.source);
    set(".event-category", categories[item.category]);

    const link = row.querySelector(".event-link");
    link.href = item.url;
    link.textContent = item.title;

    const facts = row.querySelector(".event-facts-text");
    facts.textContent = item.facts_zh || item.facts || item.title;
    facts.lang = item.facts_zh ? "zh-CN" : "en";
    const basis = item.facts_basis === "headline" ? "依据标题" : item.facts_zh ? "" : "来源英文";
    set(".event-facts-label", basis ? `内容摘要 · ${basis}` : "内容摘要");
    if (item.facts_zh && item.facts) {
      const source = document.createElement("details");
      source.className = "source-text";
      const summary = document.createElement("summary");
      summary.textContent = "查看英文原文";
      const body = document.createElement("p");
      body.lang = "en";
      body.textContent = item.facts;
      source.append(summary, body);
      facts.after(source);
    }

    row.querySelector(".priority-tag").hidden = item.priority !== "high";
    for (const related of item.related || []) {
      if (!related.url?.startsWith("https://")) continue;
      const a = document.createElement("a");
      a.href = related.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = "同题报道 · " + related.source + " ↗";
      row.querySelector(".related").append(a);
    }
    const movement = marketData.reportedMove(item);
    row.querySelector(".event-observed").hidden = !movement;
    if (movement) set(".event-move", movement);

    const impact = item.impact;
    const tag = row.querySelector(".tag");
    tag.dataset.direction = impact.direction;
    tag.textContent = impact.direction === "watch" && impact.basis !== "待确认" ? "跟踪" : directions[impact.direction];
    set(".event-market", impact.market);
    set(".event-basis", impact.basis === "待确认" ? "" : impact.basis);
    set(".event-summary", impact.summary);
    set(".event-watch", `关注 ${impact.watch}`);
    return row;
  }

  function renderEvents() {
    if (!snapshot) return;
    const [hours, category, direction, publisher] = controls.map((control) => control.value);
    const now = Date.now();
    const cutoff = now - Number(hours) * hour;
    const query = search.value.trim().toLocaleLowerCase();
    const items = snapshot.items.filter((item) => {
      if (mode === "important" && item.priority !== "high") return false;
      if (!safeArticle(item)) return false;
      if (query && ![item.title, item.facts, item.facts_zh, item.impact.market, item.impact.watch, item.source]
        .some((part) => part?.toLocaleLowerCase().includes(query))) return false;
      const published = Date.parse(item.published_at);
      const groupMatches = publisher === "official"
        ? !["bloomberg", "bbc"].includes(item.group)
        : !publisher || item.group === publisher;
      return published >= cutoff && published <= now
        && (!category || item.category === category)
        && (!direction || (direction === "reported" ? marketData.reportedMove(item) : item.impact.direction === direction))
        && groupMatches;
    }).sort((a, b) => b.published_at.localeCompare(a.published_at));

    const limit = Math.min(visibleLimit, items.length);
    events.replaceChildren(...items.slice(0, limit).map(createEvent));
    itemCount.textContent = items.length ? `${limit} / ${items.length} 条 · ${zoneName}` : "";
    streamStatus.hidden = items.length > 0;
    streamStatus.textContent = now - Date.parse(snapshot.collected_at) > 168 * hour
      ? "快照已超过 7 天。可通过来源链接查阅最新发布。"
      : "这个时间范围内没有匹配事件。可以延长时间范围或清除筛选。";
    more.hidden = items.length <= visibleLimit;
  }

  function renderOfficial() {
    const list = byId("notice-list");
    list.replaceChildren();
    const official = snapshot.items.filter((item) => safeArticle(item) && Date.now() - Date.parse(item.published_at) <= 95 * 24 * hour);
    const notices = [
      ["美联储议息声明", official.find((item) => item.group === "fed" && /issues FOMC statement/i.test(item.title))],
      ["美联储经济预测", official.find((item) => item.group === "fed" && /economic projections/i.test(item.title))],
      ["美国劳工统计局", official.find((item) => item.group === "bls")],
      ["美国经济分析局", official.find((item) => item.group === "bea")],
    ];
    for (const [label, item] of notices) {
      if (!item) continue;
      const anchor = document.createElement("a");
      anchor.href = item.url;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      const heading = document.createElement("strong");
      heading.textContent = label + " ↗";
      const date = document.createElement("time");
      date.dateTime = item.published_at;
      date.textContent = dateTime.format(new Date(item.published_at));
      const title = document.createElement("span");
      title.textContent = item.title;
      anchor.append(heading, date, title);
      list.append(anchor);
    }
    if (!list.children.length) list.textContent = "暂缺近期官方发布，请查看消息源。";
  }

  function renderFeedStatus() {
    const age = Date.now() - Date.parse(snapshot.collected_at);
    const stamp = dateTime.format(new Date(snapshot.collected_at));
    const late = age > marketData.NEWS_MAX_AGE;
    const qualifiers = [retainedFrom, late ? "超过 90 分钟未更新" : ""].filter(Boolean);
    feedStatus.dataset.state = late ? "warning" : "ok";
    feedStatus.textContent = `上次成功采集 ${stamp} ${zoneName}${qualifiers.length ? ` · ${qualifiers.join(" · ")}` : ""}`;

    const feeds = Object.values(snapshot.feeds);
    for (const label of document.querySelectorAll("[data-feed-state]")) {
      const group = feeds.filter((feed) => feed?.group === label.dataset.feedState);
      const working = group.filter((feed) => feed.status === "ok").length;
      const latest = group.map((feed) => feed.latest_published_at).filter(Boolean).sort().at(-1);
      const warning = late || working < group.length || !group.length;
      label.dataset.state = warning ? "warning" : "ok";
      if (!working) label.textContent = "暂不可用";
      else if (working < group.length) label.textContent = "部分可用";
      else label.textContent = late ? "采集延迟" : "已同步";
      label.title = latest ? `来源最新发布 ${dateTime.format(new Date(latest))} ${zoneName}` : "";
    }
  }

  async function loadNews() {
    try {
      const { data: candidate, bundled } = await marketData.load(
        "market_news.json", marketData.NEWS_MAX_AGE, marketData.validNews
      );
      if (!snapshot || Date.parse(candidate.collected_at) >= Date.parse(snapshot.collected_at)) {
        snapshot = candidate;
        retainedFrom = bundled ? "随站快照" : "";
      } else {
        retainedFrom = "保留上次结果";
      }
    } catch {
      if (snapshot) {
        retainedFrom = "保留上次结果";
      } else {
        feedStatus.textContent = "暂时无法读取快照";
        streamStatus.textContent = "当前无法加载新闻。可重试，或打开消息源查看最新发布。";
      }
    }
    if (snapshot) {
      renderOfficial();
      renderFeedStatus();
      renderEvents();
    }
  }

  const metrics = [
    { key: "sp500", label: "标普 500", unit: "", change: "%" },
    { key: "vix", label: "VIX 波动率", unit: "", change: "点" },
    { key: "ust2y", label: "2 年期美债收益率", unit: "%", change: "bp" },
    { key: "ust10y", label: "10 年期美债收益率", unit: "%", change: "bp" },
    { key: "hy_oas", label: "美国高收益债 OAS", unit: "%", change: "bp" },
    { key: "wti_future", label: "WTI 期货 · 美元/桶", unit: "", change: "%" },
  ];

  function changeText(metric, current, previous) {
    if (!previous) return "";
    const difference = current.value - previous.value;
    if (metric.change === "%" && previous.value === 0) return "";
    const change = metric.change === "%" ? difference / Math.abs(previous.value) * 100
      : metric.change === "bp" ? difference * 100 : difference;
    return `${signed.format(change)} ${metric.change}`;
  }

  function metricCard(metric, series) {
    const points = (series?.history || [])
      .map(([date, value]) => ({ date, value }))
      .filter((point) => /^\d{4}-\d{2}-\d{2}$/.test(point.date) && Number.isFinite(point.value))
      .sort((a, b) => a.date.localeCompare(b.date));
    const current = points.at(-1);
    const previous = current && points.findLast((point) => point.date < current.date);

    const article = document.createElement("article");
    article.className = "metric";
    const title = document.createElement("h3");
    if (series?.url?.startsWith("https://")) {
      const link = document.createElement("a");
      link.href = series.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = metric.label;
      title.append(link);
    } else {
      title.textContent = metric.label;
    }

    const row = document.createElement("div");
    row.className = "metric-data";
    const value = document.createElement("span");
    value.className = "metric-value";
    value.textContent = current ? `${number.format(current.value)}${metric.unit}` : "—";
    row.append(value);
    if (current && previous) {
      const delta = document.createElement("span");
      delta.className = "metric-change";
      delta.title = `较上一观测日 ${previous.date}`;
      delta.textContent = changeText(metric, current, previous);
      row.append(delta);
    }

    const date = document.createElement(current ? "time" : "span");
    date.className = "metric-date";
    if (current) date.dateTime = current.date;
    date.textContent = current ? current.date : "暂无数据";
    if (series?.last_success_at) {
      date.title = `上次成功采集 ${dateTime.format(new Date(series.last_success_at))} ${zoneName} · ${series.source}`;
    }
    article.append(title, row, date);
    const status = marketData.indicatorHealth(series, current?.date);
    if (status.label) {
      const flag = document.createElement("div");
      flag.className = "data-flag";
      flag.dataset.warning = String(status.warning);
      flag.textContent = status.label;
      article.append(flag);
    }
    return article;
  }

  async function loadMetrics() {
    try {
      const { data } = await window.marketData.load(
        "market_dashboard.json", 13 * hour, window.marketData.validDashboard
      );
      if (!metricSnapshot || Date.parse(data.collected_at) >= Date.parse(metricSnapshot.collected_at)) {
        metricSnapshot = data;
      }
    } catch {
      // Keep the last good figures while a later poll retries the request.
    }
    const series = metricSnapshot?.series || {};
    byId("metrics").replaceChildren(...metrics.map((metric) => {
      if (metric.key === "wti_future" && !series.wti_future && series.wti) {
        return metricCard({ ...metric, label: "WTI 现货 · 美元/桶" }, series.wti);
      }
      return metricCard(metric, series[metric.key]);
    }));
  }

  const social = byId("social-news");
  social.addEventListener("toggle", function loadTimeline() {
    if (!social.open) return;
    social.removeEventListener("toggle", loadTimeline);
    const mount = byId("x-timeline");
    const timeline = document.createElement("a");
    timeline.className = "twitter-timeline";
    timeline.href = "https://x.com/Reuters";
    timeline.textContent = "在 X 查看 Reuters 时间线";
    timeline.target = "_blank";
    timeline.rel = "noopener noreferrer";
    timeline.dataset.theme = "dark";
    timeline.dataset.height = "380";
    timeline.dataset.dnt = "true";
    mount.append(timeline);

    const script = document.createElement("script");
    script.src = "https://platform.twitter.com/widgets.js";
    script.async = true;
    document.head.append(script);
  });

  function setMode(value) {
    mode = value;
    for (const button of byId("priority").querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(mode === button.dataset.mode));
    }
    const archive = mode === "official";
    controls[0].value = archive ? "2280" : "48";
    controls[0].disabled = archive;
    controls[0].lastElementChild.hidden = !archive;
    controls[3].value = archive ? "official" : "";
    controls[3].disabled = archive;
    controls[1].value = controls[2].value = search.value = "";
    visibleLimit = pageSize;
    renderEvents();
  }
  byId("show-official").addEventListener("click", () => {
    setMode("official");
    byId("stream-heading").scrollIntoView();
  });
  byId("priority").addEventListener("click", (event) => {
    if (event.target.dataset.mode) setMode(event.target.dataset.mode);
  });
  search.addEventListener("input", () => {
    visibleLimit = pageSize;
    renderEvents();
  });

  for (const control of controls) {
    control.addEventListener("change", () => {
      visibleLimit = pageSize;
      renderEvents();
    });
  }
  more.addEventListener("click", () => {
    visibleLimit += pageSize;
    renderEvents();
  });
  const update = marketData.autoRefresh(async () => {
    refresh.disabled = true;
    try {
      await Promise.all([loadNews(), loadMetrics()]);
    } finally {
      refresh.disabled = false;
    }
  });
  refresh.addEventListener("click", update);
  update();
})();
