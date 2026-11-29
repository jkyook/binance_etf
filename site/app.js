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

  function drawWealth(canvas, path, hoverIndex) {
    if (!canvas) return;
    var view = setupCanvas(canvas);
    var ctx = view.ctx;
    var colors = palette();
    var months = (path && path.months) || [];
    var mix = (path && path.mix) || [];
    var order = (path && path.order) || [];
    if (mix.length < 2) {
      ctx.fillStyle = colors.muted;
      ctx.font = "13px sans-serif";
      ctx.fillText("모의 경로가 아직 없습니다.", 12, 28);
      return;
    }
    var all = mix.concat(order);
    var min = Math.min.apply(null, all);
    var max = Math.max.apply(null, all);
    if (max === min) { min -= 0.05; max += 0.05; }
    var padL = 42;
    var padR = 12;
    var padT = 16;
    var padB = 22;
    function xOf(i) { return padL + (view.w - padL - padR) * (i / (mix.length - 1)); }
    function yOf(v) { return view.h - padB - (view.h - padT - padB) * ((v - min) / (max - min)); }
    ctx.strokeStyle = colors.line;
    ctx.lineWidth = 1;
    [min, (min + max) / 2, max].forEach(function (level) {
      ctx.beginPath();
      ctx.moveTo(padL, yOf(level));
      ctx.lineTo(view.w - padR, yOf(level));
      ctx.stroke();
      ctx.fillStyle = colors.muted;
      ctx.font = "11px sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(String(Math.round(level * 100)), 4, yOf(level) + 4);
    });
    function stroke(values, color, width) {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      values.forEach(function (value, i) {
        if (i === 0) ctx.moveTo(xOf(i), yOf(value));
        else ctx.lineTo(xOf(i), yOf(value));
      });
      ctx.stroke();
    }
    ctx.save();
    ctx.beginPath();
    mix.forEach(function (value, i) {
      if (i === 0) ctx.moveTo(xOf(i), yOf(value));
      else ctx.lineTo(xOf(i), yOf(value));
    });
    ctx.lineTo(xOf(mix.length - 1), yOf(min));
    ctx.lineTo(xOf(0), yOf(min));
    ctx.closePath();
    ctx.globalAlpha = 0.13;
    ctx.fillStyle = colors.mix;
    ctx.fill();
    ctx.restore();
    stroke(mix, colors.mix, 2.2);
    stroke(order, colors.order, 2);
    if (hoverIndex != null && mix[hoverIndex] != null) {
      var xi = xOf(hoverIndex);
      ctx.save();
      ctx.strokeStyle = colors.ink;
      ctx.globalAlpha = 0.45;
      ctx.beginPath();
      ctx.moveTo(xi, padT);
      ctx.lineTo(xi, view.h - padB);
      ctx.stroke();
      ctx.restore();
      [[mix[hoverIndex], colors.mix], [order[hoverIndex], colors.order]].forEach(function (pair) {
        ctx.fillStyle = pair[1];
        ctx.beginPath();
        ctx.arc(xi, yOf(pair[0]), 4, 0, Math.PI * 2);
        ctx.fill();
      });
    }
    ctx.fillStyle = colors.muted;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(months[0] || "", padL, view.h - 6);
    ctx.textAlign = "right";
    ctx.fillText(months[months.length - 1] || "", view.w - padR, view.h - 6);
    canvas.__hit = {
      kind: "line",
      padL: padL,
      padR: padR,
      padT: padT,
      padB: padB,
      n: mix.length,
      tip: function (index) {
        return (months[index] || "") + "\n구성  " + pct(mix[index] - 1, 1) +
          "\n주문 장부  " + pct((order[index] || 1) - 1, 1);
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
    var pair = [
      { name: "구성", color: colors.mix },
      { name: "주문 장부", color: colors.order }
    ];
    legend("wealthLegend", pair);
    legend("recentLegend", pair);
    legend("longLegend", pair);
    legend("expectLegend", [
      { name: "전망", color: colors.mix },
      { name: "모의", color: colors.order }
    ]);
    legend("volLegend", [
      { name: "예상", color: colors.mix },
      { name: "모의", color: colors.order }
    ]);
    legend("mixLegend", [
      { name: "위험균등", color: colors.base },
      { name: "구성", color: colors.mix },
      { name: "주문", color: colors.order }
    ]);
    drawWealth(document.getElementById("wealth"), sheet.path, null);
    var recentLabels = ["연초 이후", "1개월", "3개월", "6개월", "1년"];
    var longLabels = ["1년", "3년", "5년", "10년", "전체(연)"];
    drawHBars(document.getElementById("recent"), recentLabels, [
      { name: "구성", color: colors.mix, values: recentLabels.map(function (label) { return periodValue(sheet.periods, label, "mix"); }) },
      { name: "주문 장부", color: colors.order, values: recentLabels.map(function (label) { return periodValue(sheet.periods, label, "order"); }) }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("longrun"), longLabels, [
      { name: "구성", color: colors.mix, values: longLabels.map(function (label) { return periodValue(sheet.periods, label, "mix_ann"); }) },
      { name: "주문 장부", color: colors.order, values: longLabels.map(function (label) { return periodValue(sheet.periods, label, "order_ann"); }) }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("expect"), ["구성", "주문 장부"], [
      { name: "전망", color: colors.mix, values: [mix.expected_raw, order.expected_raw] },
      { name: "모의", color: colors.order, values: [mixH.cagr, ordH.cagr] }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("volChart"), ["구성", "주문 장부"], [
      { name: "예상", color: colors.mix, values: [mix.ex_ante_vol, order.ex_ante_vol] },
      { name: "모의", color: colors.order, values: [mixH.vol, ordH.vol] }
    ], { signed: false, percent: true });

    var sleeves = data.sleeves || [];
    drawHBars(document.getElementById("mixBars"), ORDER, [
      { name: "위험균등", color: colors.base, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "base_weight"); }) },
      { name: "구성", color: colors.mix, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "mix_weight"); }) },
      { name: "주문", color: colors.order, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "weight"); }) }
    ], { signed: false, percent: true });
    drawHBars(document.getElementById("retBars"), ORDER, [
      { name: "기간 수익", color: colors.up, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "ann_return"); }) }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("sleeveVol"), ORDER, [
      { name: "변동성", color: colors.order, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "vol"); }) }
    ], { signed: false, percent: true });
    drawEquity((data.ledger || {}).days || [], null);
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
    host.style.gridTemplateColumns = "52px repeat(" + codes.length + ", 1fr)";
    host.appendChild(el("div", "lab", ""));
    codes.forEach(function (code) { host.appendChild(el("div", "lab", code)); });
    codes.forEach(function (code, i) {
      host.appendChild(el("div", "lab", code));
      (corr[i] || []).forEach(function (value, j) {
        var cell = el("div", "cell");
        var corrV = Number(value);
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
        ["깎은 기대수익(연)", pct(book.expected_shrunk, 2)],
        ["예상 변동성(연)", pct(book.ex_ante_vol, 1, false)],
        ["투자위험등급", (book.grade || "—") + " " + (book.grade_name || "")],
        ["모의 연수익", pct(hist.cagr, 1)],
        ["모의 표준편차", pct(hist.vol, 1, false)],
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
    fillTable("factPerf", ["기간", "구성 누적", "구성 연환산", "주문 누적", "주문 연환산"], (sheet.periods || []).map(function (row) {
      return [row.label, pct(row.mix, 1), pct(row.mix_ann, 1), pct(row.order, 1), pct(row.order_ann, 1)];
    }));
    var mixH = ((sheet.books || {}).mix || {}).hist || {};
    var ordH = ((sheet.books || {}).order || {}).hist || {};
    function num2(value) { return value == null ? "—" : Number(value).toFixed(2); }
    fillTable("factRisk", ["지표", "구성", "주문 장부"], [
      ["샤프지수 (무위험 0%)", num2(mixH.sharpe), num2(ordH.sharpe)],
      ["소르티노", num2(mixH.sortino), num2(ordH.sortino)],
      ["칼마 (연수익/낙폭)", num2(mixH.calmar), num2(ordH.calmar)],
      ["최대낙폭", pct(mixH.maxdd, 1), pct(ordH.maxdd, 1)],
      ["낙폭 구간", (mixH.maxdd_from || "—") + " → " + (mixH.maxdd_to || "—"), (ordH.maxdd_from || "—") + " → " + (ordH.maxdd_to || "—")],
      ["최고 월", pct(mixH.best, 1) + " (" + (mixH.best_month || "—") + ")", pct(ordH.best, 1) + " (" + (ordH.best_month || "—") + ")"],
      ["최저 월", pct(mixH.worst, 1) + " (" + (mixH.worst_month || "—") + ")", pct(ordH.worst, 1) + " (" + (ordH.worst_month || "—") + ")"],
      ["월간 플러스 비율", pct(mixH.win_rate, 0, false), pct(ordH.win_rate, 0, false)],
      ["베타 (주식 3종 동일가중)", num2(mixH.beta), num2(ordH.beta)]
    ]);
    var note = document.getElementById("factNote");
    if (note) {
      note.textContent = "곡선과 막대는 오늘 비중을 " + (sheet.sample_start || "") +
        " 이후에 고정한 모의 성과입니다. 실제 운용 실적이 아니고, 바스켓에는 생존편향이 있습니다. 숫자는 세부내역에 있습니다.";
    }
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

  function render(data) {
    var meta = data.meta || {};
    document.getElementById("headline").textContent = meta.headline || "비중 없음";
    document.getElementById("summary").textContent =
      "구성은 네 상품만으로 100%를 나눈 비율입니다. 주문 장부는 그 구성을 연 변동성 10%에 맞게 줄여 실제로 내는 주문이고, 나머지는 현금입니다.";
    document.getElementById("stanceNote").textContent =
      "기준일 " + (meta.asof || "—") + " · 주문 모드 " + (meta.mode || "paper");

    var ledger = data.ledger || {};
    var days = ledger.days || [];
    var sleeves = data.sleeves || [];
    var books = ((data.factsheet || {}).books) || {};
    var mixBook = books.mix || {};
    var orderBook = books.order || {};
    document.getElementById("mixRet").textContent = pct(mixBook.expected_raw, 1);
    document.getElementById("mixVol").textContent = pct(mixBook.ex_ante_vol, 1, false);
    document.getElementById("mixGrade").textContent = mixBook.grade || "";
    document.getElementById("orderRet").textContent = pct(orderBook.expected_raw, 1);
    document.getElementById("orderVol").textContent = pct(orderBook.ex_ante_vol, 1, false);
    document.getElementById("orderGrade").textContent = orderBook.grade || "";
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
      box.appendChild(axisBar("주문", card.weight, wScale));
      var why = el("ul", "why");
      (card.notes || []).forEach(function (note) { why.appendChild(el("li", null, note)); });
      if (card.blocked) why.appendChild(el("li", null, card.blocked));
      box.appendChild(why);
      var btn = el("button", "btn-ghost", "세부내역");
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
        ["연율 원시", pct(card.mu_raw, 1)],
        ["반영 비율", pct(card.skill, 0, false)],
        ["깎은 기대", pct(card.mu, 2)],
        ["변동성", pct(card.vol, 0, false)],
        ["위험균등", pct(card.base_weight, 0)],
        ["구성", pct(card.mix_weight, 0)],
        ["주문 비중", pct(card.weight, 1)],
        ["기각된 안", pct(card.naive_weight, 1)],
        ["마크/ETF", card.basis == null ? "—" : pct(card.basis, 2)],
        ["기간 수익", pct(card.ann_return, 0)]
      ].forEach(function (pair) {
        var cell = el("div");
        cell.appendChild(el("div", "k", pair[0]));
        cell.appendChild(el("div", "v", pair[1]));
        metrics.appendChild(cell);
      });
      panel.appendChild(metrics);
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
      riskNote.textContent = risk.n_months ? (risk.n_months + "개월") : "표본 부족";
    }
    fillTable("riskTbl", ["슬리브", "기간 수익", "사용 변동성", "위험균등", "분석 배수", "구성", "주문"], sleeves.map(function (card) {
      return [
        card.code,
        pct(card.ann_return, 0),
        pct(card.sample_vol, 0, false),
        pct(card.base_weight, 0),
        card.multiplier == null ? "—" : Number(card.multiplier).toFixed(2),
        pct(card.mix_weight, 0),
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
