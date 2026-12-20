(() => {
  "use strict";

  const DAY = 86_400_000;
  const zones = { "America/Chicago": "芝加哥", "Asia/Shanghai": "北京" };
  let zone = "America/Chicago";
  try {
    const saved = localStorage.getItem("market-zone");
    if (Object.hasOwn(zones, saved)) zone = saved;
  } catch { /* Storage may be unavailable on a local copy. */ }

  const dateTime = new Intl.DateTimeFormat("zh-CN", {
    timeZone: zone, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const zoneName = zones[zone] + "时间";
  const picker = document.getElementById("time-zone");
  if (picker) {
    picker.value = zone;
    picker.addEventListener("change", () => {
      try {
        localStorage.setItem("market-zone", picker.value);
        location.reload();
      } catch {
        picker.value = zone;
        picker.title = "当前浏览器无法保存时区";
      }
    });
  }

  const NEWS_MAX_AGE = 90 * 60_000;

  // Read published snapshots only. The repository workflow owns collection and writes.
  function autoRefresh(refresh) {
    const interval = 5 * 60_000;
    let timer, running = false, next = 0;
    function schedule() {
      clearTimeout(timer);
      if (!document.hidden && !running) {
        timer = setTimeout(run, Math.max(0, next - Date.now()));
      }
    }
    async function run() {
      if (running) return;
      running = true;
      clearTimeout(timer);
      try {
        await refresh();
      } finally {
        running = false;
        next = Date.now() + interval;
        schedule();
      }
    }
    document.addEventListener("visibilitychange", schedule);
    window.addEventListener("pageshow", schedule);
    window.addEventListener("online", schedule);
    return run;
  }

  function branchUrl(file) {
    const match = location.hostname.match(/^([\w-]+)\.github\.io$/);
    const repository = location.pathname.split("/")[1];
    if (!match || !repository || !/^[\w.-]+$/.test(repository) || repository.endsWith(".html")) return null;
    return `https://raw.githubusercontent.com/${match[1]}/${repository}/market-news-data/data/${file}`;
  }

  async function fetchJson(url) {
    const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(6000) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function load(file, maxAge, validate) {
    const remote = branchUrl(file);
    let candidate = null;
    if (remote) {
      try {
        candidate = await fetchJson(remote);
        if (!validate(candidate)) throw new Error("Invalid data snapshot");
        // A cached branch can still contain the previous dashboard release.
        const currentFormat = file === "market_dashboard.json" ? candidate.calendar :
          !candidate.items.length || candidate.items[0].priority;
        if (currentFormat && Date.now() - Date.parse(candidate.collected_at) <= maxAge) {
          return { data: candidate, bundled: false };
        }
      } catch {
        candidate = null;
      }
    }
    try {
      const bundled = await fetchJson(`data/${file}`);
      if (!validate(bundled)) throw new Error("Invalid bundled snapshot");
      if (!candidate || Date.parse(bundled.collected_at) > Date.parse(candidate.collected_at)) {
        return { data: bundled, bundled: true };
      }
    } catch (error) {
      if (!candidate) throw error;
    }
    return { data: candidate, bundled: false };
  }

  const validNews = (data) => Number.isFinite(Date.parse(data?.collected_at))
    && Array.isArray(data.items) && data.feeds && typeof data.feeds === "object";
  const validDashboard = (data) => Number.isFinite(Date.parse(data?.collected_at))
    && data.series && typeof data.series === "object";

  function indicatorHealth(series, day, now = Date.now()) {
    const limit = series?.stale_after_days ?? ({ daily: 5, weekly: 16, monthly: 85 }[series?.frequency]);
    const age = Math.floor(now / DAY) - Math.floor(Date.parse(day) / DAY);
    const stale = age > (series?.kind === "oil" ? Math.min(limit, 4) : limit);
    const late = now - Date.parse(series?.last_success_at) > 13 * 3600000;
    const retained = series?.fetch_status === "retained";
    const label = [stale ? `滞后 ${age} 天` : "", retained ? "沿用上次" : late ? "采集延迟" : series?.fetch_status === "fallback" ? "备用来源" : ""]
      .filter(Boolean).join(" · ");
    return { label, age, stale, warning: stale || retained || late };
  }

  function reportedMove(item) {
    const move = item.reported_move;
    if (move && ["up", "down"].includes(move.direction) && move.market) {
      return `${move.market}${move.direction === "up" ? "上涨" : "下跌"}`;
    }
    return "";
  }

  window.marketData = { dateTime, zone, zoneName, load, autoRefresh, validNews, validDashboard, indicatorHealth, reportedMove, NEWS_MAX_AGE };
})();
