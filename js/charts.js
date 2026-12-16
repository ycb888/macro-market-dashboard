(() => {
  "use strict";
  const { el, num, dayMs, nextMonth, precision, price, stamp } = window.marketAnalytics;
  const mint = "#3edbc2";
  const blue = "#85aafa";
  const amber = "#ffbd6b";
  const red = "#ff7886";
  const riskColors = [mint, "#ced67b", amber, red];

  function context(canvas) {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const dpi = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * dpi);
    canvas.height = Math.round(h * dpi);
    const ctx = canvas.getContext("2d");
    ctx.scale(dpi, dpi);
    ctx.lineJoin = ctx.lineCap = "round";
    ctx.textBaseline = "middle";
    ctx.font = "11px system-ui, sans-serif";
    return { ctx, w, h };
  }

  function dial(canvas, score) {
    const { ctx, w, h } = context(canvas);
    const r = Math.min(w / 2, h) - 7;
    if (r <= 0) return;
    ctx.translate(w / 2, h - 4);
    ctx.lineWidth = 7;
    const unit = Math.PI / 7;
    for (let i = 0; i <= 6; i++) {
      ctx.beginPath();
      ctx.strokeStyle = riskColors[Math.floor(i / 2)];
      ctx.arc(0, 0, r, Math.PI + (i + .25) * unit, Math.PI + (i + .75) * unit);
      ctx.stroke();
    }
    ctx.rotate(Math.PI + (score + .5) * unit);
    ctx.beginPath();
    ctx.fillStyle = "#fff";
    ctx.strokeStyle = "#182437";
    ctx.lineWidth = 2;
    ctx.arc(r, 0, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }

  function spark(canvas, item) {
    const { ctx, w, h } = context(canvas);
    const data = item.history.slice(-30).map((row) => row[1]);
    if (data.length < 2 || !w || !h) return;
    const range = Math.max(...data) - Math.min(...data) || 1;
    const color = data.at(-1) >= data.at(-2) ? mint : red;
    const high = Math.max(...data);
    ctx.beginPath();
    data.forEach((value, i) => ctx.lineTo(i * w / (data.length - 1), 3 + (high - value) / range * (h - 6)));
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = color;
    ctx.stroke();
    ctx.lineTo(w, h);
    ctx.lineTo(0, h);
    const fill = ctx.createLinearGradient(0, 0, 0, h);
    fill.addColorStop(0, color + "35");
    fill.addColorStop(1, color + "00");
    ctx.fillStyle = fill;
    ctx.fill();
  }

  // Comparisons use exact common dates, so both interval labels refer to the same closes.
  function windowRows(primary, other, days) {
    const peers = other && new Map(other.history);
    const rows = peers ? primary.history.filter(([day]) => peers.has(day))
      .map(([day, value]) => [day, value, peers.get(day)]) : primary.history;
    if (!rows.length) return [];
    const end = Date.parse(rows.at(-1)[0]);
    return rows.filter(([day]) => Date.parse(day) >= end - days * dayMs);
  }

  function axis(values, kind) {
    const low = Math.min(...values);
    const high = Math.max(...values);
    const padding = (high - low) * .1 || Math.max(.01, Math.abs(low) * .015);
    const digits = Math.min(5, Math.max(precision(kind), Math.ceil(-Math.log10(padding))));
    return { min: low - padding, max: high + padding, format: (value) => num(value, digits) };
  }

  function plot(canvas, rows, items, cursor = -1, tip = null) {
    const { ctx, w, h } = context(canvas);
    if (rows.length < 2 || w < 120 || h < 60) return;
    const axes = items.map((item, i) => axis(rows.map((row) => row[i + 1]), item.kind));
    const margin = (axis) => Math.max(...[axis.min, axis.max].map((v) => ctx.measureText(axis.format(v)).width)) + 12;
    const left = margin(axes[0]);
    const right = w - (axes[1] ? margin(axes[1]) : 12);
    const top = 12;
    const bottom = h - 26;
    const start = Date.parse(rows[0][0]);
    const end = Date.parse(rows.at(-1)[0]);
    const x = (day) => left + (Date.parse(day) - start) / (end - start) * (right - left);
    const y = (v, a) => bottom - (v - a.min) / (a.max - a.min) * (bottom - top);
    const colors = [mint, blue];
    const count = h < 185 ? 3 : 5;
    ctx.lineWidth = 1;
    for (let i = 0; i <= count; i++) {
      const py = bottom - i / count * (bottom - top);
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "#2a384a";
      ctx.beginPath();
      ctx.moveTo(left, py);
      ctx.lineTo(right, py);
      ctx.stroke();
      axes.forEach((a, j) => {
        ctx.fillStyle = items.length === 1 ? "#93a3b9" : colors[j];
        ctx.textAlign = j ? "left" : "right";
        ctx.fillText(a.format(a.min + i / count * (a.max - a.min)), j ? right + 10 : left - 10, py);
      });
    }
    ctx.setLineDash([]);
    const monthly = items.some((item) => item.frequency === "monthly");
    const ticks = Math.min(rows.length - 1, Math.max(1, Math.floor((right - left) / 78)));
    ctx.fillStyle = "#93a3b9";
    for (let i = 0; i <= ticks; i++) {
      const date = monthly ? rows[Math.round((rows.length - 1) * i / ticks)][0]
        : new Date(start + (end - start) * i / ticks).toISOString().slice(0, 10);
      const label = monthly ? date.slice(0, 7) : date.slice(5).replace("-", "/");
      ctx.textAlign = i === 0 ? "left" : i === ticks ? "right" : "center";
      ctx.fillText(label, x(date), h - 8);
    }
    items.forEach((item, j) => {
      const a = axes[j];
      const points = rows.map((row) => [x(row[0]), y(row[j + 1], a)]);
      const path = new Path2D();
      let gap = false;
      points.forEach(([px, py], i) => {
        const skip = i && item.frequency === "monthly" && nextMonth(rows[i - 1][0]) !== rows[i][0];
        if (skip) gap = true;
        if (!i || skip) path.moveTo(px, py);
        else path.lineTo(px, py);
      });
      ctx.lineWidth = 2;
      ctx.strokeStyle = colors[j];
      ctx.stroke(path);
      if (!j && !gap) {
        path.lineTo(right, bottom);
        path.lineTo(left, bottom);
        const grad = ctx.createLinearGradient(0, top, 0, bottom);
        grad.addColorStop(0, "#30dbc538");
        grad.addColorStop(1, "#30dbc502");
        ctx.fillStyle = grad;
        ctx.fill(path);
      }
      ctx.fillStyle = colors[j];
      const dot = (i, radius) => {
        ctx.beginPath();
        ctx.arc(points[i][0], points[i][1], radius, 0, Math.PI * 2);
        ctx.fill();
      };
      if (points.length <= 15 || gap) points.forEach((_, i) => dot(i, 2.7));
      dot(cursor >= 0 ? cursor : points.length - 1, 3.8);
    });
    if (tip && cursor >= 0) {
      const row = rows[cursor];
      const px = x(row[0]);
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = "#9ab0c3aa";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(px, top);
      ctx.lineTo(px, bottom);
      ctx.stroke();
      tip.hidden = false;
      tip.replaceChildren(el("strong", "", stamp(row[0], items[0].frequency)));
      items.forEach((item, j) => tip.append(el("p", j ? "peer" : "primary", item.label + "  " + price(row[j + 1], item.kind))));
      tip.style.left = Math.max(0, Math.min(w - tip.offsetWidth, px > w / 2 ? px - tip.offsetWidth - 12 : px + 12)) + "px";
    }
    return (px) => {
      let nearest = 0;
      for (let i = 1; i < rows.length; i++) {
        if (Math.abs(x(rows[i][0]) - px) < Math.abs(x(rows[nearest][0]) - px)) nearest = i;
      }
      return nearest;
    };
  }

  window.marketCharts = { dial, riskColors, spark, windowRows, plot };
})();
