(function () {
  var ORDER = ["DRAM", "ARTY", "XBI", "TMF"];
  var SLEEVE_COLOR = { DRAM: "#5b6cff", ARTY: "#2fcf91", XBI: "#f0b13a", TMF: "#ff6b6b", cash: "#9aa3b5" };

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function pct(value, digits, signed) {
    if (value == null || !isFinite(value)) return "—";
    var n = Number(value) * 100;
    var body = n.toFixed(digits == null ? 1 : digits);
    if (signed === false) return body + "%";
    return (n > 0 ? "+" : "") + body + "%";
  }

  function num(value, digits) {
    if (value == null || !isFinite(Number(value))) return "—";
    return Number(value).toLocaleString("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits
    });
  }

  function cssVar(name, fallback) {
    var value = getComputedStyle(document.body).getPropertyValue(name).trim();
    return value || fallback;
  }

  function palette() {
    return {
      mix: cssVar("--accent", "#4f46e5"),
      order: cssVar("--warn", "#c27a00"),
      ink: cssVar("--ink2", "#4b5468"),
      muted: cssVar("--muted", "#8890a3"),
      line: cssVar("--line", "#e4e7ef"),
      up: cssVar("--up", "#0f9d6b"),
      base: "#8b93a7"
    };
  }

  function kpi(label, value, sub, cls) {
    var box = el("div", "kpi");
    box.appendChild(el("div", "k", label));
    box.appendChild(el("div", "v" + (cls ? " " + cls : ""), value));
    if (sub) box.appendChild(el("div", "s", sub));
    return box;
  }

  function legend(id, items) {
    var host = document.getElementById(id);
    if (!host) return;
    host.innerHTML = "";
    items.forEach(function (item) {
      var row = el("span", "lg");
      var sw = el("i", "swatch");
      sw.style.background = item.color;
      row.appendChild(sw);
      row.appendChild(document.createTextNode(item.name));
      host.appendChild(row);
    });
  }

  var tip = document.getElementById("tip");

  function hideTip() {
    if (tip) tip.hidden = true;
  }

  function showTip(x, y, text) {
    if (!tip || !text) return;
    tip.hidden = false;
    tip.textContent = text;
    tip.style.left = (x + 14) + "px";
    tip.style.top = (y + 16) + "px";
    var box = tip.getBoundingClientRect();
    if (box.right > window.innerWidth - 8) tip.style.left = Math.max(8, x - box.width - 12) + "px";
    if (box.bottom > window.innerHeight - 8) tip.style.top = Math.max(8, y - box.height - 12) + "px";
  }

  function ensureBarHover(canvas) {
    if (canvas.__barHover) return;
    canvas.__barHover = true;
    canvas.addEventListener("mousemove", function (ev) {
      var hit = canvas.__hit;
      if (!hit || hit.kind !== "bars") return;
      var rect = canvas.getBoundingClientRect();
      var y = ev.clientY - rect.top;
      var index = Math.floor((y - hit.top) / hit.rowH);
      if (index < 0 || index >= hit.labels.length) { hideTip(); return; }
      var lines = [hit.labels[index]];
      hit.series.forEach(function (series) {
        lines.push((series.name ? series.name + "  " : "") + pct(series.values[index], 1, hit.signed !== false));
      });
      showTip(ev.clientX, ev.clientY, lines.join("\n"));
    });
    canvas.addEventListener("mouseleave", hideTip);
  }

  function ensureLineHover(canvas) {
    if (canvas.__lineHover) return;
    canvas.__lineHover = true;
    canvas.addEventListener("mousemove", function (ev) {
      var hit = canvas.__hit;
      if (!hit || hit.kind !== "line") return;
      var rect = canvas.getBoundingClientRect();
      var x = ev.clientX - rect.left;
      var y = ev.clientY - rect.top;
      if (x < hit.padL || x > rect.width - hit.padR || y < hit.padT || y > rect.height - hit.padB) {
        if (canvas.__hoverIndex != null) {
          canvas.__hoverIndex = null;
          if (canvas.__paint) canvas.__paint(null);
        }
        hideTip();
        return;
      }
      var index = Math.round((x - hit.padL) / Math.max(1, rect.width - hit.padL - hit.padR) * (hit.n - 1));
      index = Math.max(0, Math.min(hit.n - 1, index));
      if (canvas.__hoverIndex !== index && canvas.__paint) {
        canvas.__hoverIndex = index;
        canvas.__paint(index);
      }
      showTip(ev.clientX, ev.clientY, hit.tip(index));
    });
    canvas.addEventListener("mouseleave", function () {
      hideTip();
      if (canvas.__hoverIndex != null) {
        canvas.__hoverIndex = null;
        if (canvas.__paint) canvas.__paint(null);
      }
    });
  }

  function setupCanvas(canvas) {
    var ctx = canvas.getContext("2d");
    var width = canvas.clientWidth;
    var height = canvas.clientHeight;
    var ratio = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(width * ratio));
    canvas.height = Math.max(1, Math.floor(height * ratio));
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    return { ctx: ctx, w: width, h: height };
  }

  function finiteOf(series) {
    var out = [];
    series.forEach(function (item) {
      (item.values || []).forEach(function (value) {
        if (value != null && isFinite(value)) out.push(Number(value));
      });
    });
    return out;
  }

  function drawHBars(canvas, labels, series, opts) {
    if (!canvas) return;
    var view = setupCanvas(canvas);
    var ctx = view.ctx;
    var colors = palette();
    ctx.fillStyle = colors.muted;
    ctx.font = "12px sans-serif";
    if (!labels.length || !finiteOf(series).length) {
      ctx.fillText("그릴 값이 없습니다.", 12, 28);
      return;
    }
    var values = finiteOf(series);
    var minV = opts.signed ? Math.min(0, Math.min.apply(null, values)) : 0;
    var maxV = Math.max(0, Math.max.apply(null, values));
    if (opts.signed) {
      var span = Math.max(Math.abs(minV), Math.abs(maxV), 0.001) * 1.15;
      minV = -span;
      maxV = span;
    } else if (maxV === minV) {
      maxV = minV + 1;
    } else {
      maxV *= 1.12;
    }
    var left = 78;
    var right = 10;
    var top = 8;
    var bottom = 22;
    var plotW = Math.max(10, view.w - left - right);
    function xOf(value) {
      return left + (value - minV) / (maxV - minV) * plotW;
    }
    var rowH = (view.h - top - bottom) / labels.length;
    var gap = 2;
    var barH = Math.max(4, Math.min(9, (rowH - 8) / series.length - gap));
    ctx.strokeStyle = colors.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(xOf(0), top);
    ctx.lineTo(xOf(0), view.h - bottom);
    ctx.stroke();
    labels.forEach(function (label, index) {
      var y0 = top + index * rowH;
      ctx.fillStyle = colors.ink;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(label, left - 8, y0 + rowH / 2);
      series.forEach(function (item, slot) {
        var value = item.values[index];
        if (value == null || !isFinite(value)) return;
        var y = y0 + (rowH - (barH * series.length + gap * (series.length - 1))) / 2 + slot * (barH + gap);
        var x0 = xOf(0);
        var x1 = xOf(value);
        ctx.fillStyle = item.color;
        ctx.fillRect(Math.min(x0, x1), y, Math.max(1, Math.abs(x1 - x0)), barH);
      });
    });
    ctx.fillStyle = colors.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "alphabetic";
    ctx.font = "11px sans-serif";
    var ticks = opts.signed ? [minV / 1.15, 0, maxV / 1.15] : [0, maxV / 2.24, maxV / 1.12];
    ticks.forEach(function (tick) {
      var shown = opts.percent ? (tick * 100).toFixed(0) + "%" : tick.toFixed(1);
      ctx.fillText(shown, xOf(tick), view.h - 4);
    });
    canvas.__hit = {
      kind: "bars",
      labels: labels,
      series: series,
      top: top,
      rowH: rowH,
      signed: opts.signed !== false
    };
    ensureBarHover(canvas);
  }

  function wealthLines(colors) {
    return [
      { key: "order", name: "주문 장부", color: colors.order, width: 2.2 },
      { key: "order_net", name: "주문 장부 · 펀딩 차감", color: colors.order, width: 1.4, dash: [4, 3] },
      { key: "mix", name: "구성 100%", color: colors.mix, width: 1.6 },
      { key: "bench", name: "주식 3종 동일가중", color: colors.base, width: 1.2 }
    ];
  }

  function drawWealth(canvas, path, hoverIndex) {
    if (!canvas) return;
    var view = setupCanvas(canvas);
    var ctx = view.ctx;
    var colors = palette();
    var months = (path && path.months) || [];
    var lines = wealthLines(colors).filter(function (line) {
      return path && path[line.key] && path[line.key].length === months.length;
    });
    if (months.length < 2 || !lines.length) {
      ctx.fillStyle = colors.muted;
      ctx.font = "13px sans-serif";
      ctx.fillText("검증 경로가 아직 없습니다.", 12, 28);
      return;
    }
    var logs = [];
    lines.forEach(function (line) {
      path[line.key].forEach(function (v) { if (v > 0) logs.push(Math.log(v)); });
    });
    var min = Math.min.apply(null, logs);
    var max = Math.max.apply(null, logs);
    if (max - min < 0.1) { min -= 0.05; max += 0.05; }
    var padL = 42;
    var padR = 12;
    var padT = 16;
    var padB = 22;
    var n = months.length;
    function xOf(i) { return padL + (view.w - padL - padR) * (i / (n - 1)); }
    function yOf(v) {
      var lv = Math.log(Math.max(v, 1e-6));
      return view.h - padB - (view.h - padT - padB) * ((lv - min) / (max - min));
    }
    ctx.strokeStyle = colors.line;
    ctx.lineWidth = 1;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "left";
    [0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].forEach(function (level) {
      var lv = Math.log(level);
      if (lv < min - 1e-9 || lv > max + 1e-9) return;
      ctx.beginPath();
      ctx.moveTo(padL, yOf(level));
      ctx.lineTo(view.w - padR, yOf(level));
      ctx.stroke();
      ctx.fillStyle = colors.muted;
      ctx.fillText(level + "×", 4, yOf(level) + 4);
    });
    lines.slice().reverse().forEach(function (line) {
      ctx.save();
      ctx.beginPath();
      ctx.strokeStyle = line.color;
      ctx.lineWidth = line.width;
      if (line.dash) ctx.setLineDash(line.dash);
      path[line.key].forEach(function (value, i) {
        if (i === 0) ctx.moveTo(xOf(i), yOf(value));
        else ctx.lineTo(xOf(i), yOf(value));
      });
      ctx.stroke();
      ctx.restore();
    });
    if (hoverIndex != null && hoverIndex < n) {
      var xi = xOf(hoverIndex);
      ctx.save();
      ctx.strokeStyle = colors.ink;
      ctx.globalAlpha = 0.45;
      ctx.beginPath();
      ctx.moveTo(xi, padT);
      ctx.lineTo(xi, view.h - padB);
      ctx.stroke();
      ctx.restore();
      lines.forEach(function (line) {
        ctx.fillStyle = line.color;
        ctx.beginPath();
        ctx.arc(xi, yOf(path[line.key][hoverIndex]), 3.5, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    ctx.fillStyle = colors.muted;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(months[0] || "", padL, view.h - 6);
    ctx.textAlign = "right";
    ctx.fillText(months[n - 1] || "", view.w - padR, view.h - 6);
    canvas.__hit = {
      kind: "line",
      padL: padL,
      padR: padR,
      padT: padT,
      padB: padB,
      n: n,
      tip: function (index) {
        var out = [months[index] || ""];
        lines.forEach(function (line) {
          out.push(line.name + "  " + Number(path[line.key][index]).toFixed(2) + "×");
        });
        return out.join("\n");
      }
    };
    canvas.__paint = function (index) { drawWealth(canvas, path, index); };
    ensureLineHover(canvas);
  }

  function drawEquity(days, hoverIndex) {
    var canvas = document.getElementById("eq");
    if (!canvas) return;
    var view = setupCanvas(canvas);
    var ctx = view.ctx;
    var colors = palette();
    if (!days || !days.length) {
      ctx.fillStyle = colors.muted;
      ctx.font = "13px sans-serif";
      ctx.fillText("아직 장부 행이 없습니다.", 12, 28);
      return;
    }
    var values = days.map(function (day) { return Number(day.equity); });
    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    if (max === min) { min -= 1; max += 1; }
    var pad = 16;
    function xOf(i) {
      if (days.length === 1) return view.w / 2;
      return pad + (view.w - pad * 2) * (i / (days.length - 1));
    }
    function yOf(v) {
      return view.h - pad - (view.h - pad * 2) * ((v - min) / (max - min));
    }
    ctx.strokeStyle = colors.line;
    ctx.beginPath();
    ctx.moveTo(pad, yOf(values[0]));
    ctx.lineTo(view.w - pad, yOf(values[0]));
    ctx.stroke();
    ctx.beginPath();
    ctx.strokeStyle = colors.mix;
    ctx.lineWidth = 2;
    values.forEach(function (value, i) {
      if (i === 0) ctx.moveTo(xOf(i), yOf(value));
      else ctx.lineTo(xOf(i), yOf(value));
    });
    ctx.stroke();
    ctx.fillStyle = colors.mix;
    values.forEach(function (value, i) {
      ctx.beginPath();
      ctx.arc(xOf(i), yOf(value), 3, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.fillStyle = colors.muted;
    ctx.font = "11px sans-serif";
    ctx.fillText(num(max, 0), 4, 12);
    ctx.fillText(num(min, 0), 4, view.h - 4);
    if (hoverIndex != null && values[hoverIndex] != null) {
      ctx.strokeStyle = colors.ink;
      ctx.beginPath();
      ctx.arc(xOf(hoverIndex), yOf(values[hoverIndex]), 5, 0, Math.PI * 2);
      ctx.stroke();
    }
    canvas.__hit = {
      kind: "line",
      padL: pad,
      padR: pad,
      padT: pad,
      padB: pad,
      n: days.length,
      tip: function (index) {
        var day = days[index] || {};
        return (day.date || "") + "\n평가  " + num(day.equity, 2) + " USDT\n일손익  " + pct(day.ret, 2);
      }
    };
    canvas.__paint = function (index) { drawEquity(days, index); };
    ensureLineHover(canvas);
  }

  function periodValue(periods, label, key) {
    var row = null;
    (periods || []).forEach(function (item) { if (item.label === label) row = item; });
    if (!row) return null;
    if (row[key] != null) return row[key];
    return row[key + "_ann"];
  }

  function paintCharts(data) {
    var colors = palette();
    var sheet = data.factsheet || {};
    var books = sheet.books || {};
    var mix = books.mix || {};
    var order = books.order || {};
    var mixH = mix.hist || {};
    var ordH = order.hist || {};
    var trio = [
      { name: "구성 100%", color: colors.mix },
      { name: "주문 장부", color: colors.order },
      { name: "펀딩 차감", color: colors.base }
    ];
    legend("wealthLegend", wealthLines(colors));
    legend("recentLegend", trio);
    legend("longLegend", trio);
    legend("expectLegend", [
      { name: "전망(펀딩 뺀)", color: colors.mix },
      { name: "검증", color: colors.order }
    ]);
    legend("volLegend", [
      { name: "예상", color: colors.mix },
      { name: "검증", color: colors.order }
    ]);
    legend("mixLegend", [
      { name: "위험균등", color: colors.base },
      { name: "구성", color: colors.mix },
      { name: "주문", color: colors.order }
    ]);
    drawWealth(document.getElementById("wealth"), sheet.path, null);
    var recentLabels = ["연초 이후", "1개월", "3개월", "6개월", "1년"];
    var longLabels = ["1년", "3년", "5년", "10년", "전체(연)"];
    function periodSeries(labels, suffix) {
      return [["mix", "구성 100%", colors.mix], ["order", "주문 장부", colors.order], ["order_net", "펀딩 차감", colors.base]].map(function (item) {
        return {
          name: item[1],
          color: item[2],
          values: labels.map(function (label) { return periodValue(sheet.periods, label, item[0] + suffix); })
        };
      });
    }
    drawHBars(document.getElementById("recent"), recentLabels, periodSeries(recentLabels, ""), { signed: true, percent: true });
    drawHBars(document.getElementById("longrun"), longLabels, periodSeries(longLabels, "_ann"), { signed: true, percent: true });
    drawHBars(document.getElementById("expect"), ["구성", "주문 장부"], [
      { name: "전망(펀딩 뺀)", color: colors.mix, values: [mix.net_raw, order.net_raw] },
      { name: "검증", color: colors.order, values: [mixH.cagr, ordH.cagr] }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("volChart"), ["구성", "주문 장부"], [
      { name: "예상", color: colors.mix, values: [mix.ex_ante_vol, order.ex_ante_vol] },
      { name: "검증", color: colors.order, values: [mixH.vol, ordH.vol] }
    ], { signed: false, percent: true });

    var sleeves = data.sleeves || [];
    drawHBars(document.getElementById("mixBars"), ORDER, [
      { name: "위험균등", color: colors.base, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "base_weight"); }) },
      { name: "구성", color: colors.mix, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "mix_weight"); }) },
      { name: "주문", color: colors.order, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "weight"); }) }
    ], { signed: false, percent: true });
    legend("multLegend", [
      { name: "전망 가감", color: colors.mix },
      { name: "펀딩 가감", color: colors.order }
    ]);
    function lift(code, key) {
      var value = sleeveField(sleeves, code, key);
      if (sleeveField(sleeves, code, "base_weight") === 0) return null;
      return value == null ? null : value - 1;
    }
    drawHBars(document.getElementById("multBars"), ORDER, [
      { name: "전망 가감", color: colors.mix, values: ORDER.map(function (code) { return lift(code, "tilt"); }) },
      { name: "펀딩 가감", color: colors.order, values: ORDER.map(function (code) { return lift(code, "carry"); }) }
    ], { signed: true, percent: true });
    var live = data.live;
    if (live && live.rows) {
      legend("liveLegend", [
        { name: "목표", color: colors.base },
        { name: "실제", color: colors.order }
      ]);
      drawHBars(document.getElementById("liveBars"), live.rows.map(function (row) { return row.code; }), [
        { name: "목표", color: colors.base, values: live.rows.map(function (row) { return row.target; }) },
        { name: "실제", color: colors.order, values: live.rows.map(function (row) { return row.actual; }) }
      ], { signed: false, percent: true });
    } else {
      drawHBars(document.getElementById("liveBars"), [], [], { signed: false, percent: true });
    }
    drawHBars(document.getElementById("retBars"), ORDER, [
      { name: "기간 수익", color: colors.up, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "ann_return"); }) }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("sleeveVol"), ORDER, [
      { name: "변동성", color: colors.order, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "vol"); }) }
    ], { signed: false, percent: true });
    drawEquity((data.ledger || {}).days || [], null);
    drawBookChart(data.live_book, null);
  }

  function sleeveField(sleeves, code, key) {
    var found = null;
    sleeves.forEach(function (card) { if (card.code === code) found = card; });
    return found ? found[key] : null;
  }

  function renderDonut(donutId, legendId, slices) {
    var donut = document.getElementById(donutId);
    var host = document.getElementById(legendId);
    if (!donut || !host) return;
    var cursor = 0;
    var stops = [];
    var built = [];
    host.innerHTML = "";
    slices.forEach(function (slice) {
      var weight = Math.max(0, Number(slice.weight) || 0);
      if (weight <= 0) return;
      var next = Math.min(360, cursor + weight * 360);
      stops.push(slice.color + " " + cursor.toFixed(2) + "deg " + next.toFixed(2) + "deg");
      built.push({ name: slice.name, weight: weight, start: cursor, end: next });
      cursor = next;
      var row = el("span", "lg");
      var sw = el("i", "swatch");
      sw.style.background = slice.color;
      row.appendChild(sw);
      row.appendChild(document.createTextNode(slice.name));
      host.appendChild(row);
    });
    donut.style.background = stops.length ? ("conic-gradient(" + stops.join(",") + ")") : "var(--line)";
    donut.__slices = built;
    if (donut.__bound) return;
    donut.__bound = true;
    donut.addEventListener("mousemove", function (ev) {
      var rect = donut.getBoundingClientRect();
      var dx = ev.clientX - rect.left - rect.width / 2;
      var dy = ev.clientY - rect.top - rect.height / 2;
      var dist = Math.sqrt(dx * dx + dy * dy);
      var outer = rect.width / 2;
      if (dist < outer - 34 || dist > outer) { hideTip(); return; }
      var deg = Math.atan2(dx, -dy) * 180 / Math.PI;
      if (deg < 0) deg += 360;
      var found = null;
      (donut.__slices || []).forEach(function (slice) {
        if (deg >= slice.start && deg < slice.end + 0.05) found = slice;
      });
      if (!found) { hideTip(); return; }
      showTip(ev.clientX, ev.clientY, found.name + "\n" + pct(found.weight, 1, false));
    });
    donut.addEventListener("mouseleave", hideTip);
  }

  function renderHeat(risk) {
    var host = document.getElementById("heat");
    if (!host) return;
    host.innerHTML = "";
    var codes = (risk && risk.codes) || ORDER;
    var corr = (risk && risk.corr) || [];
    host.style.gridTemplateColumns = "40px repeat(" + codes.length + ", 1fr)";
    host.appendChild(el("div", "lab", ""));
    codes.forEach(function (code) { host.appendChild(el("div", "lab", code)); });
    codes.forEach(function (code, i) {
      host.appendChild(el("div", "lab", code));
      (corr[i] || []).forEach(function (value, j) {
        var corrV = Number(value);
        var cell = el("div", "cell", i === j ? "" : (isFinite(corrV) ? corrV.toFixed(2) : ""));
        var mag = Math.max(0, Math.min(1, Math.abs(corrV)));
        cell.style.background = corrV >= 0
          ? "rgba(47,207,145," + (0.14 + 0.76 * mag) + ")"
          : "rgba(255,107,107," + (0.14 + 0.76 * mag) + ")";
        cell.addEventListener("mousemove", function (ev) {
          showTip(ev.clientX, ev.clientY, code + " · " + codes[j] + "\n" + (isFinite(corrV) ? corrV.toFixed(2) : "—"));
        });
        cell.addEventListener("mouseleave", hideTip);
        host.appendChild(cell);
      });
    });
  }

  function axisBar(label, value, scale) {
    var row = el("div", "row slim-row");
    row.appendChild(el("div", null, label));
    var track = el("div", "track slim");
    track.appendChild(el("div", "axis"));
    var bar = el("div", "bar");
    var width = Math.min(50, Math.abs(value || 0) / scale * 50);
    if ((value || 0) >= 0) {
      bar.style.left = "50%";
      bar.style.width = width + "%";
    } else {
      bar.style.left = (50 - width) + "%";
      bar.style.width = width + "%";
    }
    track.appendChild(bar);
    row.appendChild(track);
    row.addEventListener("mousemove", function (ev) {
      showTip(ev.clientX, ev.clientY, label + "\n" + pct(value, 1));
    });
    row.addEventListener("mouseleave", hideTip);
    return row;
  }

  function renderFact(data) {
    var sheet = data.factsheet;
    if (!sheet) return;
    var asof = document.getElementById("factAsOf");
    if (asof) {
      asof.textContent = sheet.n_months
        ? (sheet.sample_start + " ~ " + sheet.sample_end)
        : "";
    }
    var host = document.getElementById("factBooks");
    if (!host) return;
    host.innerHTML = "";
    [["mix", "구성 100%"], ["order", "주문 장부(현금 포함)"]].forEach(function (pair) {
      var book = (sheet.books || {})[pair[0]] || {};
      var hist = book.hist || {};
      var box = el("div", "book-box");
      box.appendChild(el("h3", null, pair[1]));
      var grid = el("div", "statgrid");
      [
        ["전망 기대수익(연)", pct(book.expected_raw, 1)],
        ["펀딩 비용(연)", pct(-(book.funding || 0), 2)],
        ["펀딩 뺀 기대수익", pct(book.net_raw, 1)],
        ["예측력으로 깎은 기대", pct(book.net_shrunk, 2)],
        ["예상 변동성(연)", pct(book.ex_ante_vol, 1, false)],
        ["투자위험등급", (book.grade || "—") + " " + (book.grade_name || "")],
        ["검증 연수익", pct(hist.cagr, 1)],
        ["검증 표준편차", pct(hist.vol, 1, false)],
        ["샤프(이자 0)", hist.sharpe == null ? "—" : Number(hist.sharpe).toFixed(2)],
        ["최대낙폭", pct(hist.maxdd, 1)]
      ].forEach(function (item) {
        var cell = el("div");
        cell.appendChild(el("div", "k", item[0]));
        cell.appendChild(el("div", "v", item[1]));
        grid.appendChild(cell);
      });
      box.appendChild(grid);
      host.appendChild(box);
    });
    fillTable("factPerf", ["기간", "구성 누적", "구성 연환산", "주문 누적", "주문 연환산", "펀딩 차감 연환산"], (sheet.periods || []).map(function (row) {
      return [row.label, pct(row.mix, 1), pct(row.mix_ann, 1), pct(row.order, 1), pct(row.order_ann, 1), pct(row.order_net_ann, 1)];
    }));
    var mixH = ((sheet.books || {}).mix || {}).hist || {};
    var ordH = ((sheet.books || {}).order || {}).hist || {};
    var netH = ((sheet.books || {}).order || {}).hist_net || {};
    function num2(value) { return value == null ? "—" : Number(value).toFixed(2); }
    function span(h) { return (h.maxdd_from || "—") + " → " + (h.maxdd_to || "—"); }
    function month(h, key) { return pct(h[key], 1) + " (" + (h[key + "_month"] || "—") + ")"; }
    fillTable("factRisk", ["지표", "구성 100%", "주문 장부", "펀딩 차감"], [
      ["연수익", pct(mixH.cagr, 1), pct(ordH.cagr, 1), pct(netH.cagr, 1)],
      ["변동성", pct(mixH.vol, 1, false), pct(ordH.vol, 1, false), pct(netH.vol, 1, false)],
      ["샤프지수 (무위험 0%)", num2(mixH.sharpe), num2(ordH.sharpe), num2(netH.sharpe)],
      ["소르티노", num2(mixH.sortino), num2(ordH.sortino), num2(netH.sortino)],
      ["칼마 (연수익/낙폭)", num2(mixH.calmar), num2(ordH.calmar), num2(netH.calmar)],
      ["최대낙폭", pct(mixH.maxdd, 1), pct(ordH.maxdd, 1), pct(netH.maxdd, 1)],
      ["낙폭 구간", span(mixH), span(ordH), span(netH)],
      ["최고 월", month(mixH, "best"), month(ordH, "best"), month(netH, "best")],
      ["최저 월", month(mixH, "worst"), month(ordH, "worst"), month(netH, "worst")],
      ["월간 플러스 비율", pct(mixH.win_rate, 0, false), pct(ordH.win_rate, 0, false), pct(netH.win_rate, 0, false)],
      ["베타 (주식 3종 동일가중)", num2(mixH.beta), num2(ordH.beta), num2(netH.beta)]
    ]);
    var note = document.getElementById("factNote");
    if (note) {
      note.textContent = (sheet.sample_start || "") + "부터 " + (sheet.n_months || 0) + "개월, 수수료 편도 0.04% 포함. " +
        "연 회전율 " + (sheet.turnover_yr == null ? "—" : Number(sheet.turnover_yr).toFixed(2)) + "배, " +
        "TMF를 담은 달 " + pct(sheet.hedge_share, 0, false) + " (평균 비중 " + pct(sheet.tmf_avg, 1, false) + "). " +
        "펀딩 차감선은 오늘 펀딩을 전 기간에 적용한 값입니다. 사이트 전망 가감은 과거 기록이 없어 빠졌고, 바스켓에는 생존편향이 있으며, 실제 운용 실적이 아닙니다.";
    }
  }

  function move(value) {
    var p = Math.round((value - 1) * 100);
    if (Math.abs(p) < 3) return null;
    return p > 0 ? p + "% 늘렸습니다" : Math.abs(p) + "% 줄였습니다";
  }

  function plainNotes(card, risk) {
    var out = [];
    function say(text, verdict) { out.push({ text: text, verdict: !!verdict }); }
    function dir(v) {
      if (v == null || !isFinite(v)) return "—";
      return (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%";
    }
    say("사이트 전망: 6개월 뒤 " + dir(card.exp6) + ", 1년 뒤 " + dir(card.exp12) + ".");

    if (card.stale) {
      say("분석이 3일 넘게 갱신되지 않아 이번에는 담지 않습니다.", true);
      return out;
    }
    if (card.code === "TMF" && !risk.hedge_on) {
      say("TMF는 원래 주식이 빠질 때 오르는 '보험' 역할인데, 최근 3년은 주식과 같이 움직였습니다(상관 " +
        (risk.hedge_corr == null ? "—" : Number(risk.hedge_corr).toFixed(2)) + ", 0보다 작아야 보험).");
      say("보험 역할을 못 하면 손실만 키울 수 있어 전망과 상관없이 이번에는 담지 않습니다. 상관이 다시 음수가 되면 자동으로 담습니다.", true);
      return out;
    }
    var tiltMove = move(card.tilt || 1);
    if ((card.skill || 0) <= 0) {
      say("이 사이트의 과거 예측은 실제 결과와 잘 맞지 않았습니다. 그래서 전망은 비중을 " +
        (tiltMove ? "조금만 움직였습니다(" + tiltMove + ")." : "거의 바꾸지 않았습니다."));
    } else {
      say("과거 예측이 어느 정도는 맞았지만 빗나간 폭도 커서 전망을 일부만 반영했습니다" +
        (tiltMove ? " → 비중을 " + tiltMove + "." : "."));
    }
    if ((card.n_evaluated || 0) < 20) {
      say((card.n_evaluated ? "실제로 채점된 예측이 " + card.n_evaluated + "건뿐이라" : "이 전망이 실제로 맞았는지 채점된 기록이 아직 없어") +
        ", 기록이 쌓일 때까지 조심스럽게 반영합니다.");
    }
    if (card.prob_dd50_6 != null && card.prob_dd50_6 >= 0.08) {
      say("6개월 안에 반토막 날 확률이 " + pct(card.prob_dd50_6, 0, false) + "로 높아 기대수익을 절반으로 낮췄습니다.");
    }

    var fund = card.funding_ann || 0;
    var carryMove = move(card.carry || 1);
    if (fund > 0.005) {
      say("선물을 들고 있는 비용(펀딩)이 연 " + pct(fund, 1, false) + "라 " + (carryMove ? "비중을 " + carryMove + "." : "비중을 조금 줄였습니다."));
    } else if (fund < -0.005) {
      say("지금은 들고 있으면 오히려 펀딩을 받는 쪽(연 " + pct(-fund, 1, false) + ")이라 " + (carryMove ? "비중을 " + carryMove + "." : "비중을 조금 늘렸습니다."));
    } else if ((card.funding_raw || 0) < -0.005) {
      say("지금은 펀딩을 받는 쪽이지만 상장한 지 얼마 안 돼 기록이 짧아 수익으로 치지 않았습니다.");
    } else {
      say("펀딩 비용은 거의 없습니다.");
    }

    var vol = card.vol || 0;
    var size = vol >= 0.5 ? "매우 큰 편" : vol >= 0.35 ? "큰 편" : "보통";
    say("가격 흔들림이 연 " + pct(vol, 0, false) + "로 " + size + "입니다. 네 상품이 위험을 똑같이 나눠 지도록 맞추면 " +
      pct(card.base_weight, 0, false) + "에서 출발합니다.");
    if (Math.abs(card.weight || 0) >= 0.005) {
      say("결론: 네 상품 안에서 " + pct(card.mix_weight, 0, false) + ", 실제 계좌에는 " + pct(card.weight, 1, false) +
        "를 담습니다. 나머지는 전체 변동성을 연 10%로 맞추려고 현금으로 둡니다.", true);
    } else {
      say("결론: 이번에는 담지 않습니다.", true);
    }
    return out;
  }

  function usd(value, digits, signed) {
    if (value == null || !isFinite(value)) return "—";
    var n = Number(value);
    var body = Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    if (signed) return (n > 0 ? "+" : n < 0 ? "−" : "") + body;
    return (n < 0 ? "−" : "") + body;
  }

  function signCls(value) {
    if (value == null || !isFinite(value) || Math.abs(value) < 1e-9) return "";
    return value > 0 ? "up" : "down";
  }

  function drawBookChart(book, hoverIndex) {
    var canvas = document.getElementById("bookChart");
    if (!canvas) return;
    var view = setupCanvas(canvas);
    var ctx = view.ctx;
    var colors = palette();
    var hist = (book && book.history) || [];
    if (hist.length < 2) {
      ctx.fillStyle = colors.muted;
      ctx.font = "13px sans-serif";
      ctx.fillText("기록이 두 점 이상 쌓이면 평가금액 곡선이 그려집니다.", 12, 28);
      canvas.__hit = null;
      return;
    }
    var values = hist.map(function (row) { return Number(row.value); });
    var base = Number(book.base) || values[0];
    var min = Math.min.apply(null, values.concat([base]));
    var max = Math.max.apply(null, values.concat([base]));
    if (max - min < base * 0.001) { min -= base * 0.0005; max += base * 0.0005; }
    var padL = 48, padR = 10, padT = 12, padB = 22;
    function xOf(i) { return padL + (view.w - padL - padR) * (i / (values.length - 1)); }
    function yOf(v) { return view.h - padB - (view.h - padT - padB) * ((v - min) / (max - min)); }
    ctx.strokeStyle = colors.line;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(padL, yOf(base));
    ctx.lineTo(view.w - padR, yOf(base));
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = colors.muted;
    ctx.font = "11px sans-serif";
    ctx.fillText(usd(max, 2), 2, yOf(max) + 4);
    ctx.fillText(usd(min, 2), 2, yOf(min));
    ctx.beginPath();
    ctx.strokeStyle = values[values.length - 1] >= base ? colors.up : cssVar("--down", "#d64545");
    ctx.lineWidth = 2;
    values.forEach(function (v, i) { if (i === 0) ctx.moveTo(xOf(i), yOf(v)); else ctx.lineTo(xOf(i), yOf(v)); });
    ctx.stroke();
    if (hoverIndex != null && values[hoverIndex] != null) {
      ctx.fillStyle = colors.ink;
      ctx.beginPath();
      ctx.arc(xOf(hoverIndex), yOf(values[hoverIndex]), 4, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = colors.muted;
    ctx.textAlign = "left";
    ctx.fillText(hist[0].t, padL, view.h - 6);
    ctx.textAlign = "right";
    ctx.fillText(hist[hist.length - 1].t, view.w - padR, view.h - 6);
    ctx.textAlign = "left";
    canvas.__hit = {
      kind: "line", padL: padL, padR: padR, padT: padT, padB: padB, n: values.length,
      tip: function (i) {
        return hist[i].t + "\n평가금액  " + usd(values[i], 2) + " USDT\n순손익  " + usd(hist[i].net, 2, true) +
          " (" + pct(hist[i].net / base, 2) + ")";
      }
    };
    canvas.__paint = function (i) { drawBookChart(book, i); };
    ensureLineHover(canvas);
  }

  function renderBook(book) {
    var kpis = document.getElementById("bookKpis");
    if (!kpis) return;
    kpis.innerHTML = "";
    var metricsHost = document.getElementById("bookMetrics");
    metricsHost.innerHTML = "";
    var note = document.getElementById("bookNote");
    if (!book || !book.pnl) {
      note.textContent = "실계좌 기록이 아직 없습니다.";
      return;
    }
    document.getElementById("bookAsOf").textContent = "갱신 " + book.asof + " · 시작 " + book.start;
    var p = book.pnl;
    [
      ["평가금액", usd(p.value, 2) + " USDT", "기준 " + usd(book.base, 0) + " USDT", ""],
      ["순손익", usd(p.net, 2, true), pct(p.ret_base, 2), signCls(p.net)],
      ["실현손익", usd(p.realized, 2, true), "청산된 손익", signCls(p.realized)],
      ["평가손익", usd(p.unrealized, 2, true), "보유 포지션", signCls(p.unrealized)],
      ["펀딩", usd(p.funding, 2, true), "받으면 +", signCls(p.funding)],
      ["수수료", usd(-p.fee, 2, true), "체결 " + p.n_fills + "건", signCls(-p.fee)]
    ].forEach(function (item) { kpis.appendChild(kpi(item[0], item[1], item[2], item[3])); });
    var m = book.metrics || {};
    function n2(v) { return v == null ? "—" : Number(v).toFixed(2); }
    [
      ["운용 일수", (m.n_days || 0) + "일"],
      ["누적 수익률", pct(m.cum, 2)],
      ["연환산 수익률", m.cagr == null ? "30일 이후" : pct(m.cagr, 1)],
      ["연환산 변동성", m.vol == null ? "2일 이후" : pct(m.vol, 1, false)],
      ["샤프 (rf 0)", m.sharpe == null ? "2일 이후" : n2(m.sharpe)],
      ["소르티노", m.sortino == null ? "2일 이후" : n2(m.sortino)],
      ["최대낙폭", pct(m.maxdd, 2)],
      ["최고 / 최저 일", pct(m.best, 2) + " / " + pct(m.worst, 2)],
      ["플러스 일 비율", pct(m.win_rate, 0, false)],
      ["총노출", usd(p.gross, 2) + " (" + pct(p.gross_pct, 1, false) + ")"],
      ["누적 거래대금", usd(p.turnover, 2) + " USDT"],
      ["레버리지 설정", (book.leverage || 1) + "배"]
    ].forEach(function (item) {
      var cell = el("div");
      cell.appendChild(el("div", "k", item[0]));
      cell.appendChild(el("div", "v", item[1]));
      metricsHost.appendChild(cell);
    });
    fillTable("posTbl", ["종목", "수량", "진입가", "현재가", "평가금액", "비중", "평가손익", "등락"], (book.positions || []).filter(function (row) {
      return Math.abs(row.qty) > 0;
    }).map(function (row) {
      return [row.code, num(row.qty, 2), num(row.entry, 2), num(row.mark, 2), usd(row.notional, 2), pct(row.weight, 1, false),
        usd(row.upnl, 3, true), pct(row.upnl_pct, 2)];
    }));
    fillTable("fillTbl", ["시각", "종목", "방향", "수량", "체결가", "금액", "수수료", "실현손익", "유형"], (book.fills || []).map(function (row) {
      return [row.time, row.code, row.side === "BUY" ? "매수" : "매도", num(row.qty, 2), num(row.price, 2), usd(row.quote, 2),
        usd(row.fee, 4), usd(row.realized, 3, true), row.maker ? "지정(메이커)" : "즉시(테이커)"];
    }));
    var acc = book.account || {};
    note.textContent = "수익률은 운용 기준금액 " + usd(book.base, 0) + " USDT 대비입니다. 계좌 USDT 지갑 " + usd(acc.wallet_usdt, 2) +
      ", 사용 증거금 " + usd(acc.initial_margin, 2) + ", 주문 가능 " + usd(acc.available, 2) + " (계좌 전체 기준). " +
      (acc.note || "") + " 샤프·변동성은 2일, 연환산 수익률은 30일이 쌓여야 의미가 있습니다.";
  }

  var LIVE_ACTION = { order: "주문", skip: "건너뜀", halt: "멈춤", none: "—" };

  function renderLive(live, meta) {
    var stats = document.getElementById("liveStats");
    var note = document.getElementById("liveNote");
    var asof = document.getElementById("liveAsOf");
    if (!stats) return;
    stats.innerHTML = "";
    if (!live || !live.rows) {
      note.textContent = "실계좌 기록이 아직 없습니다. 매일 19:30 자동 실행 뒤에 목표와 실제 비중이 표시됩니다.";
      asof.textContent = "";
      fillTable("liveTbl", ["슬리브"], []);
      return;
    }
    asof.textContent = live.date + " " + (live.time || "") + (live.date !== meta.asof ? " · 장부보다 이전 기록" : "");
    [
      ["모드", live.halted ? "멈춤" : (live.mode === "live" ? "실주문" : "종이")],
      ["목표 총노출", pct(live.target_gross, 1, false)],
      ["실제 총노출", pct(live.actual_gross, 1, false)],
      ["목표와 차이 합", pct(live.tracking_gap, 1, false)],
      ["모든 슬리브에 필요한 지갑", live.min_equity_usdt ? ("약 " + num(live.min_equity_usdt, 0) + " USDT") : "—"],
      ["지갑 충분", live.wallet_ok ? "예" : "아니오"]
    ].forEach(function (item) {
      var cell = el("div");
      cell.appendChild(el("div", "k", item[0]));
      cell.appendChild(el("div", "v", item[1]));
      stats.appendChild(cell);
    });
    var reasons = live.rows.filter(function (row) { return row.reason; }).map(function (row) { return row.code + ": " + row.reason; });
    note.textContent = (live.halted ? live.halted + " " : "") +
      (live.wallet_ok ? "" : "지갑이 작아 최소 주문 금액(5 USDT)에 못 미치는 슬리브가 있습니다. ") +
      (reasons.length ? reasons.join(" · ") : "");
    fillTable("liveTbl", ["슬리브", "목표", "실제", "처리", "체결률", "슬리피지", "사유"], live.rows.map(function (row) {
      return [
        row.code,
        pct(row.target, 1, false),
        pct(row.actual, 1, false),
        (LIVE_ACTION[row.action] || row.action) + (row.side ? " " + row.side : ""),
        row.fill_ratio == null ? "—" : pct(row.fill_ratio, 0, false),
        row.slippage_bp == null ? "—" : Number(row.slippage_bp).toFixed(1) + "bp",
        row.reason || ""
      ];
    }));
  }

  function fillTable(id, headers, rows) {
    var table = document.getElementById(id);
    if (!table) return;
    table.innerHTML = "";
    var head = el("thead");
    var hr = el("tr");
    headers.forEach(function (name) { hr.appendChild(el("th", null, name)); });
    head.appendChild(hr);
    table.appendChild(head);
    var body = el("tbody");
    rows.forEach(function (row) {
      var tr = el("tr");
      row.forEach(function (value) { tr.appendChild(el("td", null, value)); });
      body.appendChild(tr);
    });
    table.appendChild(body);
  }

  function orderMode(live) {
    if (!live) return "종이 장부만 (실계좌 주문 기록 없음)";
    if (live.halted) return "멈춤 (HALT)";
    var when = live.asof || live.date;
    return (live.mode === "live" ? "실계좌 주문" : "종이 장부") + (when ? " · 최근 리밸런스 " + when : "");
  }

  function render(data) {
    var meta = data.meta || {};
    document.getElementById("headline").textContent = meta.headline || "비중 없음";
    document.getElementById("summary").textContent = (meta.summary || "") +
      " 구성은 네 상품만으로 100%를 나눈 비율이고, 주문 장부는 그 구성을 연 변동성 10%에 맞게 줄여 실제로 내는 주문입니다.";
    document.getElementById("stanceNote").textContent =
      "기준일 " + (meta.asof || "—") + " · 주문 모드 " + orderMode(data.live);

    var ledger = data.ledger || {};
    var days = ledger.days || [];
    var sleeves = data.sleeves || [];
    var books = ((data.factsheet || {}).books) || {};
    var mixBook = books.mix || {};
    var orderBook = books.order || {};
    [["mix", mixBook], ["order", orderBook]].forEach(function (pair) {
      var book = pair[1];
      var hist = book.hist || {};
      document.getElementById(pair[0] + "Ret").textContent = pct(book.net_raw, 1);
      document.getElementById(pair[0] + "RetSub").textContent =
        "전망 " + pct(book.expected_raw, 1) + " − 펀딩 " + pct(book.funding, 2, false);
      document.getElementById(pair[0] + "Vol").textContent = pct(book.ex_ante_vol, 1, false);
      document.getElementById(pair[0] + "VolSub").textContent =
        "검증 " + pct(hist.vol, 1, false) + " · 낙폭 " + pct(hist.maxdd, 0);
      document.getElementById(pair[0] + "Grade").textContent = book.grade || "";
    });
    renderLive(data.live, meta);
    renderBook(data.live_book);
    renderDonut("donutMix", "legendMix", sleeves.map(function (card) {
      return { name: card.code, weight: card.mix_weight, color: SLEEVE_COLOR[card.code] };
    }));
    var orderSlices = sleeves.map(function (card) {
      return { name: card.code, weight: card.weight, color: SLEEVE_COLOR[card.code] };
    });
    orderSlices.push({ name: "현금", weight: Math.max(0, 1 - (Number(meta.gross) || 0)), color: SLEEVE_COLOR.cash });
    renderDonut("donutOrder", "legendOrder", orderSlices);
    document.getElementById("upd").textContent = meta.generated_at ? meta.generated_at.replace("T", " ") : "";
    var badge = document.getElementById("fresh");
    badge.textContent = meta.stance || "";
    badge.className = "badge" + (meta.stance === "관망" ? " stale" : "");

    renderFact(data);
    renderHeat(data.risk || {});

    var fScale = 0.1;
    var wScale = 0.1;
    sleeves.forEach(function (card) {
      fScale = Math.max(fScale, Math.abs(card.exp6 || 0), Math.abs(card.exp12 || 0));
      wScale = Math.max(wScale, Math.abs(card.mix_weight || 0), Math.abs(card.weight || 0));
    });
    var cards = document.getElementById("cards");
    cards.innerHTML = "";
    sleeves.forEach(function (card) {
      var box = el("article", "sleeve");
      var head = el("header");
      var title = el("h3");
      var link = el("a", null, card.code + " · " + card.name);
      link.href = card.page || "#";
      link.target = "_blank";
      link.rel = "noreferrer";
      title.appendChild(link);
      head.appendChild(title);
      var held = Math.abs(card.weight || 0) >= 0.005;
      head.appendChild(el("span", "pill " + (held ? "on" : "flat"), held ? "보유" : "현금"));
      box.appendChild(head);
      box.appendChild(el("p", "regime", (card.regime || "") + (card.asof ? " · 분석 " + card.asof : "")));
      box.appendChild(el("p", "lead", card.headline || ""));
      box.appendChild(axisBar("6개월", card.exp6, fScale));
      box.appendChild(axisBar("12개월", card.exp12, fScale));
      box.appendChild(axisBar("펀딩", -(card.funding_ann || 0), fScale));
      box.appendChild(axisBar("주문", card.weight, wScale));
      var plain = el("ul", "plain");
      plainNotes(card, data.risk || {}).forEach(function (item) {
        plain.appendChild(el("li", item.verdict ? "verdict" : null, item.text));
      });
      box.appendChild(plain);
      var btn = el("button", "btn-ghost", "자세한 근거");
      btn.type = "button";
      btn.setAttribute("data-detail", "d-" + card.code);
      btn.setAttribute("aria-expanded", "false");
      box.appendChild(btn);
      var panel = el("div", "detail");
      panel.id = "d-" + card.code;
      panel.hidden = true;
      var metrics = el("div", "metrics");
      [
        ["6개월", pct(card.exp6, 1)],
        ["12개월", pct(card.exp12, 1)],
        ["연율 전망", pct(card.mu_raw, 1)],
        ["펀딩(연)", pct(card.funding_ann, 1)],
        ["펀딩 뺀 전망", pct(card.net_raw, 1)],
        ["반영 비율", pct(card.skill, 0, false)],
        ["깎은 기대", pct(card.mu, 2)],
        ["변동성", pct(card.vol, 0, false)],
        ["위험균등", pct(card.base_weight, 0)],
        ["전망 배수", card.tilt == null ? "—" : Number(card.tilt).toFixed(2)],
        ["펀딩 배수", card.carry == null ? "—" : Number(card.carry).toFixed(2)],
        ["구성", pct(card.mix_weight, 0)],
        ["주문 비중", pct(card.weight, 1)],
        ["기각된 안", pct(card.naive_weight, 1)],
        ["마크/ETF", card.basis == null ? "—" : pct(card.basis, 2)],
        ["36개월 수익", pct(card.ann_return, 0)]
      ].forEach(function (pair) {
        var cell = el("div");
        cell.appendChild(el("div", "k", pair[0]));
        cell.appendChild(el("div", "v", pair[1]));
        metrics.appendChild(cell);
      });
      panel.appendChild(el("h4", null, "숫자"));
      panel.appendChild(metrics);
      panel.appendChild(el("h4", null, "규칙이 적용된 순서 (원문)"));
      var why = el("ul", "why");
      (card.notes || []).forEach(function (note) { why.appendChild(el("li", null, note)); });
      if (card.blocked) why.appendChild(el("li", null, card.blocked));
      panel.appendChild(why);
      box.appendChild(panel);
      cards.appendChild(box);
    });

    document.getElementById("eqNote").textContent = "시작 " + num(ledger.start_equity, 0) + " USDT";
    fillTable("days", ["날짜", "평가", "일손익", "수수료", "스탠스"].concat(ORDER), days.slice().reverse().map(function (day) {
      var row = [day.date, num(day.equity, 2), pct(day.ret, 2), num(day.fee, 2), day.stance || ""];
      ORDER.forEach(function (code) {
        row.push(pct(day.weights ? day.weights[code] : 0, 1));
      });
      return row;
    }));

    var risk = data.risk || {};
    var riskNote = document.getElementById("riskNote");
    if (riskNote) {
      riskNote.textContent = risk.n_months ? (risk.sample_start + " ~ " + risk.sample_end + " · " + risk.n_months + "개월") : "표본 부족";
    }
    var hedgeNote = document.getElementById("hedgeNote");
    if (hedgeNote) {
      var hc = risk.hedge_corr;
      hedgeNote.textContent = hc == null
        ? "TMF 헤지 조건: 상관을 잴 표본이 없어 담지 않습니다."
        : "TMF 헤지 조건: 최근 36개월 주식 3종 동일가중과 상관 " + Number(hc).toFixed(2) +
          (risk.hedge_on ? " (음수) → 헤지로 담습니다." : " (0 이상) → 같이 떨어질 수 있어 담지 않습니다.");
    }
    var contrib = risk.risk_contrib || {};
    fillTable("riskTbl", ["슬리브", "36개월 수익", "사용 변동성", "위험균등", "전망 배수", "펀딩 배수", "합친 배수", "구성", "위험 기여", "주문"], sleeves.map(function (card) {
      function x(v) { return v == null ? "—" : Number(v).toFixed(2); }
      return [
        card.code,
        pct(card.ann_return, 0),
        pct(card.vol, 0, false),
        pct(card.base_weight, 0),
        x(card.tilt),
        x(card.carry),
        x(card.multiplier),
        pct(card.mix_weight, 0),
        pct(contrib[card.code], 0, false),
        pct(card.weight, 1)
      ];
    }));
    var codes = risk.codes || ORDER;
    var corrRows = codes.map(function (code, i) {
      var row = [code];
      (risk.corr && risk.corr[i] ? risk.corr[i] : []).forEach(function (value) {
        row.push(Number(value).toFixed(2));
      });
      return row;
    });
    if (risk.corr) fillTable("corrTbl", ["상관"].concat(codes), corrRows);

    var rules = document.getElementById("rules");
    rules.innerHTML = "";
    (data.rules || []).forEach(function (rule) { rules.appendChild(el("li", null, rule)); });
    paintCharts(data);
  }

  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-detail]");
    if (!btn) return;
    var panel = document.getElementById(btn.getAttribute("data-detail"));
    if (!panel) return;
    var willOpen = panel.hasAttribute("hidden");
    if (willOpen) panel.removeAttribute("hidden");
    else panel.setAttribute("hidden", "");
    btn.setAttribute("aria-expanded", willOpen ? "true" : "false");
    btn.textContent = willOpen ? "닫기" : "세부내역";
  });

  var stored = localStorage.getItem("dream-etf-theme");
  if (stored) document.documentElement.setAttribute("data-theme", stored);
  document.getElementById("theme").addEventListener("click", function () {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("dream-etf-theme", next);
    if (window.__book) paintCharts(window.__book);
  });

  fetch("data/latest.json?t=" + Date.now())
    .then(function (res) {
      if (!res.ok) throw new Error("latest.json " + res.status);
      return res.json();
    })
    .then(function (data) {
      window.__book = data;
      render(data);
    })
    .catch(function (err) {
      document.getElementById("headline").textContent = "장부를 읽지 못했습니다";
      document.getElementById("summary").textContent = String(err);
    });

  window.addEventListener("resize", function () {
    if (window.__book) paintCharts(window.__book);
  });
})();
