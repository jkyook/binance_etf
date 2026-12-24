(function () {
  var ORDER = ["DRAM", "ARTY", "XBI", "XLE", "XLP", "XAU", "BTC", "TMF"];
  var SLEEVE_COLOR = { DRAM: "#5b6cff", ARTY: "#2fcf91", XBI: "#f0b13a", XLE: "#5aa6a0", XLP: "#d66ba0", XAU: "#c9a227", BTC: "#f7931a", TMF: "#ff6b6b", SPY: "#7c5cff", cash: "#9aa3b5" };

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

  // 0.01%보다 작은 값은 자릿수를 늘려 "−0.00%" 같은 표시를 피한다.
  // 브라우저 탭 제목에 운용개시 이후 수익률(기준지수)을 띄운다. 예: "▲ +1.23% · dream-etf"
  var BASE_TITLE = document.title;
  function setTabTitle(ret) {
    if (ret == null || !isFinite(ret)) { document.title = BASE_TITLE; return; }
    var mark = ret > 0 ? "▲ " : ret < 0 ? "▼ " : "";
    document.title = mark + pctFine(ret) + " · dream-etf";
  }

  function pctFine(value, signed) {
    if (value == null || !isFinite(value)) return "—";
    var a = Math.abs(Number(value));
    var digits = a === 0 ? 2 : a < 0.0001 ? 4 : a < 0.001 ? 3 : 2;
    return pct(value, digits, signed);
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
      var row = el("span", "lg" + (item.bold ? " emph" : ""));
      var sw = el("i", "swatch");
      sw.style.background = item.color;
      row.appendChild(sw);
      row.appendChild(document.createTextNode(item.name));
      host.appendChild(row);
    });
  }

  function cell(value, opts) {
    if (opts == null) return value;
    return { text: value, cls: opts.cls || "", bold: !!opts.bold };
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
    // 핵심 3선만 · 색을 겹치지 않게
    return [
      { key: "order", name: "실제 주문", color: "#c27a00", width: 2.4 },
      { key: "mix", name: "목표 비중", color: "#4f46e5", width: 2.0 },
      { key: "bench", name: "주식 3종 동일가중", color: "#0f9d6b", width: 1.6 }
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
      path[line.key].forEach(function (v) { if (v != null && v > 0) logs.push(Math.log(v)); });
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
      var pen = false;
      path[line.key].forEach(function (value, i) {
        if (value == null) { pen = false; return; }
        if (!pen) ctx.moveTo(xOf(i), yOf(value));
        else ctx.lineTo(xOf(i), yOf(value));
        pen = true;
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
        var hv = path[line.key][hoverIndex];
        if (hv == null) return;
        ctx.fillStyle = line.color;
        ctx.beginPath();
        ctx.arc(xi, yOf(hv), 3.5, 0, Math.PI * 2);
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
          var tv = path[line.key][index];
          out.push(line.name + "  " + (tv == null ? "—" : Number(tv).toFixed(2) + "×"));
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
      { name: "목표 비중", color: colors.mix },
      { name: "실제 주문", color: colors.order },
      { name: "보유비용 차감", color: colors.base }
    ];
    legend("wealthLegend", wealthLines(colors));
    legend("recentLegend", trio);
    legend("longLegend", trio);
    legend("expectLegend", [
      { name: "전망 그대로(보유비용 뺀)", color: colors.base },
      { name: "전망 신뢰도 반영", color: colors.mix },
      { name: "과거 검증(구성종목)", color: colors.order }
    ]);
    legend("volLegend", [
      { name: "예상", color: colors.mix },
      { name: "검증", color: colors.order }
    ]);
    legend("mixLegend", [
      { name: "위험 나눔", color: colors.base },
      { name: "목표 비중", color: colors.mix },
      { name: "주문", color: colors.order }
    ]);
    drawWealth(document.getElementById("wealth"), sheet.path, null);
    var recentLabels = ["연초 이후", "1개월", "3개월", "6개월", "1년"];
    var longLabels = ["1년", "3년", "5년", "10년", "전체(연)"];
    function periodSeries(labels, suffix) {
      return [["mix", "목표 비중", colors.mix], ["order", "실제 주문", colors.order], ["order_net", "보유비용 차감", colors.base]].map(function (item) {
        return {
          name: item[1],
          color: item[2],
          values: labels.map(function (label) { return periodValue(sheet.periods, label, item[0] + suffix); })
        };
      });
    }
    drawHBars(document.getElementById("recent"), recentLabels, periodSeries(recentLabels, ""), { signed: true, percent: true });
    drawHBars(document.getElementById("longrun"), longLabels, periodSeries(longLabels, "_ann"), { signed: true, percent: true });
    drawHBars(document.getElementById("expect"), ["목표 비중", "실제 주문"], [
      { name: "전망 그대로(보유비용 뺀)", color: colors.base, values: [mix.net_raw, order.net_raw] },
      { name: "전망 신뢰도 반영", color: colors.mix, values: [mix.net_shrunk, order.net_shrunk] },
      { name: "과거 검증(구성종목)", color: colors.order, values: [mixH.cagr, ordH.cagr] }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("volChart"), ["목표 비중", "실제 주문"], [
      { name: "예상", color: colors.mix, values: [mix.ex_ante_vol, order.ex_ante_vol] },
      { name: "검증", color: colors.order, values: [mixH.vol, ordH.vol] }
    ], { signed: false, percent: true });

    var sleeves = data.sleeves || [];
    drawHBars(document.getElementById("mixBars"), ORDER, [
      { name: "위험 나눔", color: colors.base, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "base_weight"); }) },
      { name: "목표 비중", color: colors.mix, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "mix_weight"); }) },
      { name: "주문", color: colors.order, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "weight"); }) }
    ], { signed: false, percent: true });
    legend("multLegend", [
      { name: "전망으로 조정", color: colors.mix },
      { name: "보유비용으로 조정", color: colors.order },
      { name: "종합 판단으로 조정", color: colors.base }
    ]);
    function lift(code, key) {
      var value = sleeveField(sleeves, code, key);
      if (sleeveField(sleeves, code, "base_weight") === 0) return null;
      return value == null ? null : value - 1;
    }
    drawHBars(document.getElementById("multBars"), ORDER, [
      { name: "전망으로 조정", color: colors.mix, values: ORDER.map(function (code) { return lift(code, "tilt"); }) },
      { name: "보유비용으로 조정", color: colors.order, values: ORDER.map(function (code) { return lift(code, "carry"); }) },
      { name: "종합 판단으로 조정", color: colors.base, values: ORDER.map(function (code) { return lift(code, "review_eff"); }) }
    ], { signed: true, percent: true });
    var live = data.live;
    if (live && live.rows) {
      legend("liveLegend", [
        { name: "목표", color: colors.base },
        { name: "실제", color: colors.order }
      ]);
      // 현금 = 1 − 상품 비중 합(목표는 보통 0, 실제는 덜 체결·밴드로 남은 몫).
      // 시장 헤지(SPY 숏)는 음수 막대로 보이고 현금 계산에서는 뺀다. 꺼져 있고 보유도 없으면 줄을 숨긴다.
      var isHedge = function (row) { return row.code === "SPY"; };
      var sumOf = function (key) {
        return live.rows.reduce(function (acc, row) { return acc + (isHedge(row) ? 0 : (Number(row[key]) || 0)); }, 0);
      };
      var baseRows = live.rows.filter(function (row) {
        return !isHedge(row) || Math.abs(Number(row.target) || 0) > 1e-9 || Math.abs(Number(row.actual) || 0) > 1e-9;
      }).map(function (row) {
        if (!isHedge(row)) return row;
        var copy = {};
        Object.keys(row).forEach(function (k) { copy[k] = row[k]; });
        copy.code = "SPY 헤지";
        return copy;
      });
      var anyShort = baseRows.some(function (row) { return (Number(row.target) || 0) < 0 || (Number(row.actual) || 0) < 0; });
      var liveRows = baseRows.concat([{
        code: "현금",
        target: Math.max(0, 1 - sumOf("target")),
        actual: Math.max(0, 1 - sumOf("actual"))
      }]);
      drawHBars(document.getElementById("liveBars"), liveRows.map(function (row) { return row.code; }), [
        { name: "목표", color: colors.base, values: liveRows.map(function (row) { return row.target; }) },
        { name: "실제", color: colors.order, values: liveRows.map(function (row) { return row.actual; }) }
      ], { signed: anyShort, percent: true });
    } else {
      drawHBars(document.getElementById("liveBars"), [], [], { signed: false, percent: true });
    }
    drawHBars(document.getElementById("retBars"), ORDER, [
      { name: "기간 수익", color: colors.up, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "ann_return"); }) }
    ], { signed: true, percent: true });
    drawHBars(document.getElementById("sleeveVol"), ORDER, [
      { name: "가격 흔들림", color: colors.order, values: ORDER.map(function (code) { return sleeveField(sleeves, code, "vol"); }) }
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
        var cell = el("div", "cell", isFinite(corrV) ? corrV.toFixed(2) : "");
        var mag = Math.max(0, Math.min(1, Math.abs(corrV)));
        // 양의 상관(같이 움직임, 분산 효과 작음) = 주황, 음의 상관(분산 효과 큼) = 파랑.
        cell.style.background = i === j
          ? "rgba(139,147,167,.18)"
          : corrV >= 0
            ? "rgba(240,140,40," + (0.10 + 0.70 * mag) + ")"
            : "rgba(70,120,240," + (0.10 + 0.70 * mag) + ")";
        cell.addEventListener("mousemove", function (ev) {
          showTip(ev.clientX, ev.clientY, code + " · " + codes[j] + "\n" + (isFinite(corrV) ? corrV.toFixed(2) : "—"));
        });
        cell.addEventListener("mouseleave", hideTip);
        host.appendChild(cell);
      });
    });
  }

  function axisBar(label, value, scale, text) {
    var row = el("div", "row slim-row val-row");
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
    var shown = text != null ? text : pct(value, 1);
    row.appendChild(el("b", null, shown));
    row.addEventListener("mousemove", function (ev) {
      showTip(ev.clientX, ev.clientY, label + "\n" + shown);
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
    [["mix", "목표 비중"], ["order", "실제 주문(현금 포함)"]].forEach(function (pair) {
      var book = (sheet.books || {})[pair[0]] || {};
      var hist = book.hist || {};
      var box = el("div", "book-box");
      box.appendChild(el("h3", null, pair[1]));
      var grid = el("div", "statgrid");
      [
        ["전망 기대수익(연)", pct(book.expected_raw, 1)],
        ["보유비용·펀딩(연)", pct(-(book.funding || 0), 2)],
        ["보유비용 뺀 기대 수익", pct(book.net_raw, 1)],
        ["장기 평균 쪽으로 깎은 기대(비용 뺌)", pct(book.net_shrunk, 2)],
        ["예상 가격 흔들림(연)", pct(book.ex_ante_vol, 1, false)],
        ["투자위험등급", (book.grade || "—") + " " + (book.grade_name || "")],
        ["검증 연수익", pct(hist.cagr, 1)],
        ["검증 표준편차", pct(hist.vol, 1, false)],
        ["수익÷위험 (샤프)", hist.sharpe == null ? "—" : Number(hist.sharpe).toFixed(2)],
        ["최악 구간 손실", pct(hist.maxdd, 1)]
      ].forEach(function (item) {
        var cell = el("div");
        cell.appendChild(el("div", "k", item[0]));
        cell.appendChild(el("div", "v", item[1]));
        grid.appendChild(cell);
      });
      box.appendChild(grid);
      host.appendChild(box);
    });
    fillTable("factPerf", ["기간", "목표 누적", "목표 연환산", "주문 누적", "주문 연환산", "보유비용 차감 연환산"], (sheet.periods || []).map(function (row) {
      return [row.label, pct(row.mix, 1), pct(row.mix_ann, 1), pct(row.order, 1), pct(row.order_ann, 1), pct(row.order_net_ann, 1)];
    }));
    var mixH = ((sheet.books || {}).mix || {}).hist || {};
    var ordH = ((sheet.books || {}).order || {}).hist || {};
    var netH = ((sheet.books || {}).order || {}).hist_net || {};
    function num2(value) { return value == null ? "—" : Number(value).toFixed(2); }
    function span(h) { return (h.maxdd_from || "—") + " → " + (h.maxdd_to || "—"); }
    function month(h, key) { return pct(h[key], 1) + " (" + (h[key + "_month"] || "—") + ")"; }
    fillTable("factRisk", ["지표", "목표 비중", "실제 주문", "보유비용 차감"], [
      ["연수익", pct(mixH.cagr, 1), pct(ordH.cagr, 1), pct(netH.cagr, 1)],
      ["가격 흔들림", pct(mixH.vol, 1, false), pct(ordH.vol, 1, false), pct(netH.vol, 1, false)],
      ["수익÷위험 (샤프, 이자 0%)", num2(mixH.sharpe), num2(ordH.sharpe), num2(netH.sharpe)],
      ["소르티노", num2(mixH.sortino), num2(ordH.sortino), num2(netH.sortino)],
      ["연수익÷최악손실 (칼마)", num2(mixH.calmar), num2(ordH.calmar), num2(netH.calmar)],
      ["최악 구간 손실", pct(mixH.maxdd, 1), pct(ordH.maxdd, 1), pct(netH.maxdd, 1)],
      ["최악 구간", span(mixH), span(ordH), span(netH)],
      ["최고 월", month(mixH, "best"), month(ordH, "best"), month(netH, "best")],
      ["최저 월", month(mixH, "worst"), month(ordH, "worst"), month(netH, "worst")],
      ["월간 플러스 비율", pct(mixH.win_rate, 0, false), pct(ordH.win_rate, 0, false), pct(netH.win_rate, 0, false)],
      ["시장 민감도 (주식 동일가중 대비)", num2(mixH.beta), num2(ordH.beta), num2(netH.beta)]
    ]);
    var px = sheet.proxy || null;
    var sp = (px && px.same_period) || {};
    var spO = sp.order || {}, spM = sp.mix || {};
    fillTable("factProxy", ["같은 기간 (" + (sp.start || "—") + "~)", "목표·구성종목", "목표·시장지수", "주문·구성종목", "주문·시장지수"], px ? [
      ["연수익", pct(mixH.cagr, 1), pct(spM.cagr, 1), pct(ordH.cagr, 1), pct(spO.cagr, 1)],
      ["가격 흔들림", pct(mixH.vol, 1, false), pct(spM.vol, 1, false), pct(ordH.vol, 1, false), pct(spO.vol, 1, false)],
      ["수익÷위험", num2(mixH.sharpe), num2(spM.sharpe), num2(ordH.sharpe), num2(spO.sharpe)],
      ["최악 구간 손실", pct(mixH.maxdd, 1), pct(spM.maxdd, 1), pct(ordH.maxdd, 1), pct(spO.maxdd, 1)]
    ] : []);
    var pxNote = document.getElementById("factProxyNote");
    if (pxNote) {
      pxNote.innerHTML = "";
      [
        "<b>목표 vs 주문 — 비중을 어떻게 잡느냐.</b> 목표는 위험균등으로 나눈 기본 비중을 그대로 들고 있는 경우(하락장 방어 장치·거래비용 없음)이고, " +
          "주문은 실제 방식입니다: 10개월 하락 추세 상품은 비우고(추세 이탈), 미국장이 하락 추세면 SPY를 숏하고, 수수료를 뺍니다. 펀딩비는 아래 ‘위험 지표’의 보유비용 차감 칸에서 따로 봅니다.",
        "<b>구성종목 vs 시장지수 — 과거 가격을 어디서 가져오느냐.</b> 구성종목은 각 사이트가 지금 ETF에 든 종목으로 과거를 거꾸로 만든 바스켓이라, 살아남은 잘된 종목만 담겨 과거가 실제보다 좋아 보입니다(생존편향). " +
          "시장지수는 그 시절 실제로 있던 지수(반도체 SOX·나스닥100·나스닥 바이오·XLE·XLP ETF)로 대신해 이 편향이 없습니다. 금·비트코인·TMF는 가격 그 자체라 양쪽이 같습니다.",
        "<b>읽는 법.</b> 목표→주문으로 가면 연수익은 " + pct((mixH.cagr || 0) - (ordH.cagr || 0), 1, false) + "p 줄고 최악 손실은 " +
          pct(mixH.maxdd, 0) + "에서 " + pct(ordH.maxdd, 0) + "로 줄어듭니다(추세 이탈·SPY 헤지의 효과). " +
          "구성종목→시장지수로 가면 연수익이 " + pct((ordH.cagr || 0) - (spO.cagr || 0), 1, false) + "p 줄어드는데, 이것이 생존편향의 크기입니다. " +
          "현실에 가장 가까운 칸은 <b>주문·시장지수</b>(연 " + pct(spO.cagr, 1, false) + ", 최악 손실 " + pct(spO.maxdd, 1) + ")입니다. 그래도 운용보수 없는 시뮬이고 상품을 지금 시점에 골랐다는 한계는 남습니다."
      ].forEach(function (html) {
        var p = document.createElement("p");
        p.innerHTML = html;
        p.style.margin = "6px 0";
        pxNote.appendChild(p);
      });
    }
    // 헤지펀드 수치는 공개 보도·지수 발표를 옮긴 대략값(2026-12 확인). 확인하지 못한 칸은 —.
    var HF = [
      ["S&P500 (배당 포함)", "약 10~11%", "2003~", -0.37, -0.18, "주식 시장"],
      ["헤지펀드 평균 (HFRI 종합)", "약 5~7%", "2000~", -0.19, -0.04, "업계 평균"],
      ["추세추종 CTA (SG CTA 지수)", "4.8%", "2000~", null, 0.20, "추세추종 평균"],
      ["추세추종 (SG Trend 지수)", "6.1%", "2000~", null, 0.27, "추세추종 상위"],
      ["브리지워터 올웨더", "—", "", -0.20, -0.22, "위험균등(리스크 패리티)"],
      ["시타델 웰링턴", "19.1%", "1990~", null, 0.38, "멀티전략 최상위"],
      ["밀레니엄", "약 14%", "1989~", null, 0.12, "멀티매니저 최상위"]
    ];
    var yrs = sheet.years || {};
    var pyrs = (px && px.years) || {};
    var pNet = (px && px.order_net) || {};
    var hfRows = [
      ["dream-etf 시뮬 · 구성종목 바스켓", pct(netH.cagr, 1), (sheet.sample_start || "") + "~", pct(yrs["2008"], 1), pct(yrs["2022"], 1), "과거 검증(비용 차감, 수수료 없음)"],
      ["dream-etf 시뮬 · 실제 시장지수", pct(pNet.cagr, 1), ((px && px.start) || "") + "~", pct(pyrs["2008"], 1), pct(pyrs["2022"], 1), "생존편향을 뺀 보수적 값"]
    ].concat(HF.map(function (r) {
      return [r[0], r[1], r[2], r[3] == null ? "—" : pct(r[3], 0), r[4] == null ? "—" : pct(r[4], 0), r[5]];
    }));
    fillTable("factHF", ["", "장기 연수익", "기간", "2008년", "2022년", "성격"], hfRows);
    var hfNote = document.getElementById("factHFNote");
    if (hfNote) {
      hfNote.textContent = "헤지펀드는 운용보수(보통 연 2% + 수익의 20%)를 뺀 실제 성과이고, dream-etf는 운용보수 없는 과거 검증입니다. " +
        "상품 구성과 규칙을 지금 시점에 골랐기 때문에 실전 성과는 이보다 낮을 가능성이 큽니다(과거 검증의 수익÷위험은 실전에서 30~50% 깎이는 경우가 흔합니다). " +
        "헤지펀드 수치는 공개 보도·지수 발표를 옮긴 대략값이며 기간이 서로 다릅니다. 시타델은 2008년 주요 펀드가 약 −55%로 보도됐으나 웰링턴 단독 수치는 확인하지 못해 비웠습니다. " +
        "SG CTA·Trend: Société Générale 지수, HFRI: HFR, 올웨더 2022: Fortune 보도, 시타델·밀레니엄: Bloomberg·언론 보도.";
    }
    var note = document.getElementById("factNote");
    if (note) {
      note.textContent = (sheet.sample_start || "") + "부터 " + (sheet.n_months || 0) +
        "개월 검증 · 실제 운용 실적은 아닙니다. 점선은 시장 지수로 같은 규칙을 돌린 참고값입니다.";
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
    if (card.age_days) {
      say("이 전망은 " + card.age_days + "일 전 분석입니다(오늘 갱신되지 않음). 3일까지는 그대로 쓰고, 넘기면 비중을 0으로 둡니다.");
    }
    var hcTxt = risk.hedge_corr == null ? "—" : Number(risk.hedge_corr).toFixed(2);
    var hFull = risk.hedge_corr_full == null ? -0.2 : Number(risk.hedge_corr_full);
    var hZero = risk.hedge_corr_zero == null ? 0.1 : Number(risk.hedge_corr_zero);
    if (card.code === "TMF" && !risk.hedge_on) {
      say("TMF는 원래 주식이 빠질 때 오르는 '보험' 역할인데, 최근 3년은 주식과 같이 움직였습니다(상관 " + hcTxt +
        "). 상관이 " + hFull.toFixed(1) + " 이하면 다른 상품과 같은 위험 예산, +" + hZero.toFixed(1) + " 이상이면 0, 그 사이는 비례해서 줄입니다.");
      say("보험 역할을 못 하면 손실만 키울 수 있어 전망과 상관없이 이번에는 담지 않습니다. 상관이 +" + hZero.toFixed(1) + " 아래로 내려오면 조금씩 담기 시작합니다.", true);
      return out;
    }
    if (card.code === "TMF" && risk.hedge_scale != null && risk.hedge_scale < 1) {
      say("주식 3종과 상관이 " + hcTxt + "로 0 근처라 TMF 위험 예산을 " + pct(risk.hedge_scale, 0, false) + "만 줍니다.");
    }
    var tiltMove = move(card.tilt || 1);
    var icTxt = card.ic == null ? "—" : (card.ic >= 0 ? "+" : "") + Number(card.ic).toFixed(2);
    if ((card.skill || 0) <= 0) {
      say("과거에도 같은 방식으로 예측해 보면 맞힌 정도가 약했습니다(예측력 점수 " + icTxt + "). 그래서 전망은 비중을 " +
        (tiltMove ? "조금만 움직였습니다(" + tiltMove + ")." : "거의 바꾸지 않았습니다."));
    } else {
      say("과거 예측이 어느 정도는 맞았지만(예측력 점수 " + icTxt + ") 빗나간 폭도 커서 전망을 일부만 반영했습니다" +
        (tiltMove ? " → 비중을 " + tiltMove + "." : "."));
    }
    if ((card.n_evaluated || 0) < 20) {
      say("백테스트와 별개로, 공개 후 실제로 채점된 예측은 " + (card.n_evaluated || 0) +
        "건입니다. 20건이 쌓일 때까지 전망을 더 조심스럽게만 반영합니다.");
    }
    if (card.prob_dd50_6 != null && card.prob_dd50_6 >= 0.08) {
      say("6개월 안에 반토막 날 확률이 " + pct(card.prob_dd50_6, 0, false) + "로 높아 기대수익을 절반으로 낮췄습니다.");
    }

    var fund = card.funding_ann || 0;
    var carryMove = move(card.carry || 1);
    if (fund > 0.005) {
      say("선물을 들고 있으면 내는 비용(펀딩)이 연 " + pct(fund, 1, false) + "라 " + (carryMove ? "비중을 " + carryMove + "." : "비중을 조금 줄였습니다."));
    } else if (fund < -0.005) {
      say("지금은 들고 있으면 오히려 이자를 받는 쪽(연 " + pct(-fund, 1, false) + ")이라 " + (carryMove ? "비중을 " + carryMove + "." : "비중을 조금 늘렸습니다."));
    } else if ((card.funding_raw || 0) < -0.005) {
      say("지금은 이자를 받는 쪽이지만 상장한 지 얼마 안 돼 기록이 짧아 수익으로 치지 않았습니다.");
    } else {
      say("보유 비용(펀딩)은 거의 없습니다.");
    }

    var vol = card.vol || 0;
    var size = vol >= 0.5 ? "매우 큰 편" : vol >= 0.35 ? "큰 편" : "보통";
    say("가격 흔들림이 연 " + pct(vol, 0, false) + "로 " + size + "입니다. " + ORDER.length + "개 상품이 위험을 똑같이 나눠 지도록 맞추면 " +
      pct(card.base_weight, 0, false) + "에서 출발합니다.");
    if (Math.abs(card.weight || 0) >= 0.005) {
      say("결론: " + ORDER.length + "개 상품 안에서 " + pct(card.mix_weight, 0, false) + ", 실제 계좌에도 " + pct(card.weight, 1, false) +
        "를 담습니다(목표 비중을 축소 없이 주문).", true);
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

  function closeTradeWhy() {
    var modal = document.getElementById("tradeWhy");
    if (modal) modal.hidden = true;
  }

  function whyParagraphs(text, fallback) {
    var raw = String(text || "").trim() || String(fallback || "").trim();
    if (!raw) return [];
    return raw.split(/\n+/).map(function (part) {
      return String(part || "").trim();
    }).filter(Boolean);
  }

  function appendWhyBlock(host, fill, opts) {
    opts = opts || {};
    var isBuy = String(fill.side || "").toUpperCase() === "BUY";
    var sideLabel = isBuy ? "매수" : "매도";
    var section = el("section", "why-block" + (opts.multi ? " why-block-multi" : ""));
    if (opts.multi) {
      var heading = el(
        "h4",
        "why-block-title",
        (opts.index != null ? opts.index + ". " : "") +
          (fill.code || "") + " · " + sideLabel +
          (fill.quote == null ? "" : " · " + usd(fill.quote, 2) + " USDT")
      );
      section.appendChild(heading);
    }
    var meta = [
      ["언제", fill.time || "—"],
      ["무엇", fill.code || "—"],
      ["어떻게", sideLabel],
      ["얼마", fillAmount(fill, true)]
    ];
    var dl = el("dl", "why-meta");
    meta.forEach(function (pair) {
      // 여러 건일 때는 제목에 이미 있으므로 메타는 시각만
      if (opts.multi && pair[0] !== "언제") return;
      dl.appendChild(el("dt", "", pair[0]));
      var dd = el("dd", pair[0] === "어떻게" ? ("why-side " + (isBuy ? "buy" : "sell")) : "", pair[1]);
      dl.appendChild(dd);
    });
    if (dl.children.length) section.appendChild(dl);
    whyParagraphs(
      fill.why,
      (fill.code || "") + "를 " + sideLabel + "해 목표 비중에 맞췄습니다."
    ).forEach(function (para) {
      section.appendChild(el("p", "why-text", para));
    });
    host.appendChild(section);
  }

  // 체결 금액: 현재 운용 규모 환산(계좌현황과 같은 기준). 환산이 실제와 다르면 실제 금액을 덧붙인다.
  function fillAmount(fill, long) {
    if (fill && fill.quote_actual != null) return usd(fill.quote_actual, 2) + " USDT";
    if (fill == null || fill.quote == null) return "—";
    var text = usd(fill.quote, 2) + " USDT";
    var actual = fill.quote_actual;
    if (actual != null && Math.abs(Number(actual) - Number(fill.quote)) >= 0.01) {
      text += long ? " (실제 " + usd(actual, 2) + " USDT · 당시 규모 " + usd(fill.base_then, 0) + ")" : " (실제 " + usd(actual, 2) + ")";
    }
    return text;
  }

  function showTradeWhy(fillOrList) {
    var modal = document.getElementById("tradeWhy");
    var body = document.getElementById("tradeWhyBody");
    var title = document.getElementById("tradeWhyTitle");
    if (!modal || !body || fillOrList == null) return;
    var list = Array.isArray(fillOrList) ? fillOrList.slice() : [fillOrList];
    list = list.filter(Boolean);
    if (!list.length) return;
    body.innerHTML = "";
    if (list.length === 1) {
      var one = list[0];
      var isBuy = String(one.side || "").toUpperCase() === "BUY";
      if (title) {
        title.textContent = "왜 " + (one.code || "") + "를 " + (isBuy ? "매수" : "매도") + "했나요?";
      }
      appendWhyBlock(body, one, { multi: false });
    } else {
      if (title) title.textContent = "이날 바뀐 항목 " + list.length + "건";
      list.forEach(function (fill, i) {
        appendWhyBlock(body, fill, { multi: true, index: i + 1 });
      });
    }
    modal.hidden = false;
  }

  function placeTradeMarks(fillsByIndex, values, xOf, yOf) {
    var host = document.getElementById("bookTradeMarks");
    if (!host) return;
    host.innerHTML = "";
    Object.keys(fillsByIndex).forEach(function (key) {
      var idx = Number(key);
      var bundle = fillsByIndex[idx] || [];
      var x = xOf(idx);
      var y = yOf(values[idx]);
      var buys = bundle.filter(function (f) { return String(f.side || "").toUpperCase() === "BUY"; });
      var sells = bundle.filter(function (f) { return String(f.side || "").toUpperCase() === "SELL"; });
      function addMark(list, isBuy, yOffset) {
        if (!list.length) return;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "trade-mark " + (isBuy ? "buy" : "sell");
        btn.style.left = x + "px";
        btn.style.top = (y + yOffset) + "px";
        // 같은 시각 같은 방향은 화살표 하나. 상품은 코인별로 합쳐진 상태(서버에서 쪼개진 체결 병합).
        var codes = list.map(function (f) { return f.code; }).filter(function (c, i, arr) { return arr.indexOf(c) === i; });
        btn.textContent = (isBuy ? "▲" : "▼") + (codes.length > 1 ? codes.length : "");
        btn.title = (isBuy ? "매수 " : "매도 ") + codes.join("·") + " · 클릭하면 변경 사유";
        btn.setAttribute("aria-label", btn.title);
        btn.addEventListener("click", function (ev) {
          ev.stopPropagation();
          showTradeWhy(list);
        });
        host.appendChild(btn);
      }
      addMark(buys, true, 14);
      addMark(sells, false, -14);
    });
  }

  // 두 층 표시: 그래프·성과·비교는 기준지수(운용 개시 = 100), 금액은 바이낸스 실제 값.
  function indexView(book) {
    if (!book || !book.index || !(book.index.history || []).length) return book;
    var idx = book.index;
    var peers = (idx.peers || []).map(function (peer) {
      return {
        code: peer.code, name: peer.name, color: peer.color,
        history: (peer.history || []).map(function (v) { return { ret: Number(v) / 100 - 1 }; })
      };
    });
    var copy = {};
    Object.keys(book).forEach(function (k) { copy[k] = book[k]; });
    copy.history = idx.history.map(function (row) { return { t: row.t, ret: Number(row.v) / 100 - 1 }; });
    copy.peers = peers;
    return copy;
  }

  function drawBookChart(book, hoverIndex) {
    book = indexView(book);
    var canvas = document.getElementById("bookChart");
    if (!canvas) return;
    var view = setupCanvas(canvas);
    var ctx = view.ctx;
    var colors = palette();
    var hist = (book && book.history) || [];
    var peers = (book && book.peers) || [];
    if (hist.length < 2) {
      ctx.fillStyle = colors.muted;
      ctx.font = "13px sans-serif";
      ctx.fillText("기록이 두 점 이상 쌓이면 평가금액 곡선이 그려집니다.", 12, 28);
      canvas.__hit = null;
      legend("bookLegend", []);
      var emptyMarks = document.getElementById("bookTradeMarks");
      if (emptyMarks) emptyMarks.innerHTML = "";
      return;
    }
    var useMoney = hist.some(function (row) { return row.value_usdt != null; });
    var values = hist.map(function (row) {
      return useMoney ? Number(row.value_usdt) : (Number(row.ret) || 0);
    });
    var peerSeries = peers.map(function (peer) {
      var ph = peer.history || [];
      return {
        code: peer.code,
        name: peer.name || peer.code,
        color: peer.color || colors.muted,
        values: hist.map(function (_, i) {
          var row = ph[i] || {};
          return useMoney ? Number(row.value_usdt) : (Number(row.ret) || 0);
        })
      };
    });
    var zero = useMoney ? Number(book.base) || values[0] || 0 : 0;
    var allVals = values.slice();
    peerSeries.forEach(function (series) {
      series.values.forEach(function (v) { if (isFinite(v)) allVals.push(v); });
    });
    var min = Math.min.apply(null, allVals.concat([zero]));
    var max = Math.max.apply(null, allVals.concat([zero]));
    if (max - min < (useMoney ? 0.05 : 0.001)) {
      var pad = useMoney ? 0.25 : 0.0005;
      min -= pad; max += pad;
    }
    var padL = useMoney ? 58 : 52, padR = 72, padT = 16, padB = 24;
    function xOf(i) { return padL + (view.w - padL - padR) * (i / (values.length - 1)); }
    function yOf(v) { return view.h - padB - (view.h - padT - padB) * ((v - min) / (max - min)); }
    function axisLabel(v) { return useMoney ? usd(v, 1) : pct(v, 2); }
    function yTicks(lo, hi, count) {
      var n = count || 6;
      var out = [];
      for (var i = 0; i < n; i++) out.push(lo + (hi - lo) * (i / (n - 1)));
      if (zero >= lo && zero <= hi) {
        var near = out.some(function (t) { return Math.abs(t - zero) < (hi - lo) * 0.04; });
        if (!near) out.push(zero);
        out.sort(function (a, b) { return a - b; });
      }
      return out;
    }
    // Y축 눈금·보조선
    ctx.font = "11px sans-serif";
    ctx.textAlign = "right";
    yTicks(min, max, 6).forEach(function (tick) {
      var y = yOf(tick);
      var isZero = Math.abs(tick - zero) < 1e-9;
      ctx.strokeStyle = colors.line;
      ctx.globalAlpha = isZero ? 0.9 : 0.45;
      ctx.setLineDash(isZero ? [3, 3] : [2, 4]);
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(view.w - padR, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      // 눈금 짧은 틱
      ctx.beginPath();
      ctx.moveTo(padL - 4, y);
      ctx.lineTo(padL, y);
      ctx.stroke();
      ctx.fillStyle = colors.muted;
      ctx.fillText(axisLabel(tick), padL - 6, y + 4);
    });
    ctx.textAlign = "left";
    // Y축 본체
    ctx.strokeStyle = colors.line;
    ctx.beginPath();
    ctx.moveTo(padL, padT);
    ctx.lineTo(padL, view.h - padB);
    ctx.stroke();
    peerSeries.forEach(function (series) {
      ctx.beginPath();
      ctx.strokeStyle = series.color;
      ctx.lineWidth = 1.4;
      ctx.setLineDash([4, 3]);
      series.values.forEach(function (v, i) {
        if (!isFinite(v)) return;
        if (i === 0) ctx.moveTo(xOf(i), yOf(v));
        else ctx.lineTo(xOf(i), yOf(v));
      });
      ctx.stroke();
      ctx.setLineDash([]);
    });
    var dreamColor = values[values.length - 1] >= zero ? colors.up : cssVar("--down", "#d64545");
    ctx.beginPath();
    ctx.strokeStyle = dreamColor;
    ctx.lineWidth = 2.2;
    values.forEach(function (v, i) { if (i === 0) ctx.moveTo(xOf(i), yOf(v)); else ctx.lineTo(xOf(i), yOf(v)); });
    ctx.stroke();

    // 선 끝에 펀드명 표시 (겹치면 위아래로 살짝 분리)
    var endLabels = [{ name: "DREAM-ETF", color: dreamColor, lineY: yOf(values[values.length - 1]), bold: true }].concat(
      peerSeries.map(function (series) {
        var last = series.values[series.values.length - 1];
        return { name: series.code, color: series.color, lineY: yOf(last), bold: false };
      })
    );
    endLabels.forEach(function (lab) { lab.y = lab.lineY; });
    endLabels.sort(function (a, b) { return a.y - b.y; });
    var labelGap = 13;
    for (var li = 1; li < endLabels.length; li++) {
      if (endLabels[li].y - endLabels[li - 1].y < labelGap) {
        endLabels[li].y = endLabels[li - 1].y + labelGap;
      }
    }
    for (var lj = endLabels.length - 2; lj >= 0; lj--) {
      if (endLabels[lj + 1].y - endLabels[lj].y < labelGap) {
        endLabels[lj].y = endLabels[lj + 1].y - labelGap;
      }
    }
    var labelX = view.w - padR + 6;
    var lastX = xOf(values.length - 1);
    var dreamEndY = yOf(values[values.length - 1]);
    endLabels.forEach(function (lab) {
      var y = Math.max(padT + 8, Math.min(view.h - padB - 4, lab.y));
      if (lab.name !== "DREAM-ETF") {
        ctx.fillStyle = lab.color;
        ctx.beginPath();
        ctx.arc(lastX, lab.lineY, 2.6, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.font = (lab.bold ? "bold " : "") + "11px sans-serif";
      ctx.textAlign = "left";
      ctx.fillStyle = lab.color;
      ctx.fillText(lab.name, labelX, y + 4);
    });
    // DREAM-ETF 끝점: 빨간 점 깜박임 (CSS)
    var pulse = document.getElementById("bookPulse");
    if (pulse) {
      pulse.hidden = false;
      pulse.style.left = lastX + "px";
      pulse.style.top = dreamEndY + "px";
    }

    function tsKey(text) {
      return String(text || "").replace("T", " ").slice(0, 16);
    }
    function nearestIndex(time) {
      var key = tsKey(time);
      var best = 0;
      for (var i = 0; i < hist.length; i++) {
        if (tsKey(hist[i].t) <= key) best = i;
        else break;
      }
      // 체결이 첫 평가보다 이르면 0, 마지막 이후면 끝
      if (key < tsKey(hist[0].t)) return 0;
      return best;
    }
    var fillsByIndex = {};
    ((book && book.fills) || []).forEach(function (fill) {
      var idx = nearestIndex(fill.time);
      if (!fillsByIndex[idx]) fillsByIndex[idx] = [];
      fillsByIndex[idx].push(fill);
    });
    placeTradeMarks(fillsByIndex, values, xOf, yOf);

    // 시작점 마커 + 「운용개시」
    var x0 = xOf(0), y0 = yOf(values[0]);
    ctx.fillStyle = colors.ink;
    ctx.beginPath();
    ctx.arc(x0, y0, 3.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = colors.ink;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "left";
    var startLabelY = y0 - 10;
    if (startLabelY < padT + 10) startLabelY = y0 + 14;
    ctx.fillText("운용개시", x0 + 6, startLabelY);
    if (hoverIndex != null && values[hoverIndex] != null) {
      ctx.fillStyle = colors.ink;
      ctx.beginPath();
      ctx.arc(xOf(hoverIndex), yOf(values[hoverIndex]), 4, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = colors.muted;
    ctx.font = "11px sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(hist[0].t || "", padL, view.h - 6);
    ctx.textAlign = "right";
    ctx.fillText(hist[hist.length - 1].t, view.w - padR, view.h - 6);
    ctx.textAlign = "left";
    legend("bookLegend", [
      { name: "DREAM-ETF", color: values[values.length - 1] >= zero ? colors.up : cssVar("--down", "#d64545"), bold: true },
      { name: "▲ 매수(클릭)", color: colors.up || "#1a7f4b" },
      { name: "▼ 매도(클릭)", color: cssVar("--down", "#d64545") }
    ].concat(peerSeries.map(function (series) { return { name: series.code, color: series.color }; })));
    canvas.__hit = {
      kind: "line", padL: padL, padR: padR, padT: padT, padB: padB, n: values.length,
      tip: function (i) {
        var when = (i === 0 ? "운용개시 · " : "") + hist[i].t;
        var lines = [when];
        if (useMoney) {
          lines.push("DREAM-ETF  " + usd(values[i], 2) + " USDT (" + pctFine(hist[i].ret) + ")");
          peerSeries.forEach(function (series) {
            var v = series.values[i];
            if (!isFinite(v)) return;
            lines.push(series.code + "  " + usd(v, 2) + " USDT");
          });
        } else {
          lines.push("DREAM-ETF  지수 " + (100 * (1 + values[i])).toFixed(2) + " (" + pctFine(values[i]) + ")");
          peerSeries.forEach(function (series) {
            var v = series.values[i];
            if (isFinite(v)) lines.push(series.code + "  지수 " + (100 * (1 + v)).toFixed(2) + " (" + pctFine(v) + ")");
          });
        }
        (fillsByIndex[i] || []).forEach(function (fill) {
          var side = String(fill.side || "").toUpperCase() === "BUY" ? "매수 ▲" : "매도 ▼";
          var amt = fill.quote != null ? fillAmount(fill, true) : "";
          lines.push(side + " " + (fill.code || "") + (amt ? "  " + amt : ""));
        });
        return lines.join("\n");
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
    if (metricsHost) metricsHost.innerHTML = "";
    var note = document.getElementById("bookNote");
    if (!book || !book.pnl) {
      note.textContent = "실계좌 기록이 아직 없습니다.";
      renderPerf(book);
      renderPeers(book);
      return;
    }
    document.getElementById("bookAsOf").textContent = book.asof || "";
    var p = book.pnl;
    var acc = book.account || {};
    function moneyLine(usdt, ratio, digits) {
      if (usdt == null && ratio == null) return "—";
      if (usdt == null) return pctFine(ratio);
      return usd(usdt, digits == null ? 2 : digits, true) + " USDT";
    }
    var ix = book.index || {};
    var ac = book.actual || {};
    var ixRet = ix.ret != null ? ix.ret : p.ret_base;
    setTabTitle(ixRet);
    var acNet = ac.net != null ? ac.net : p.net_actual_usdt;
    var acBase = ac.base != null ? ac.base : book.base;
    [
      ["수익률", pctFine(ixRet), "기준지수 " + (ix.value != null ? Number(ix.value).toFixed(2) : "—") + " (개시 = 100)", signCls(ixRet)],
      ["손익", usd(acNet, 2, true) + " USDT", "실제 계좌 누적", signCls(acNet)],
      ["평가 잔고", usd((Number(acBase) || 0) + (Number(acNet) || 0), 2) + " USDT", "운용 규모 " + usd(acBase, 0) + " + 실제 손익", signCls(acNet)],
      ["투자금액", usd(ac.gross != null ? ac.gross : p.gross_usdt, 2) + " USDT",
        pct(ac.invested_pct != null ? ac.invested_pct : p.gross_pct, 0, false) + " 투자 중", ""]
    ].forEach(function (item) { kpis.appendChild(kpi(item[0], item[1], item[2], item[3])); });
    if (metricsHost) {
      [
        ["시작", book.start || "—"],
        ["운용 기준금액", usd(book.base, 2) + " USDT"],
        ["바이낸스 증거금", usd(acc.margin_balance, 2) + " USDT · 주문가능 " + usd(acc.available, 2)],
        ["평가손익(실제)", ac.unrealized != null ? usd(ac.unrealized, 2, true) + " USDT" : moneyLine(p.unrealized_usdt, p.unrealized)],
        ["실현손익(실제)", ac.realized != null ? usd(ac.realized, 2, true) + " USDT" : moneyLine(p.realized_usdt, p.realized)],
        ["보유비용(실제)", ac.funding != null ? usd(ac.funding, 4, true) + " USDT" : moneyLine(p.funding_usdt, p.funding)],
        ["수수료(실제)", ac.fee != null ? usd(-Math.abs(ac.fee), 4, true) + " USDT" : moneyLine(p.fee_usdt == null ? null : -Math.abs(p.fee_usdt), p.fee)],
        ["체결", (p.n_fills || 0) + "건 · " + usd(p.turnover_usdt, 0) + " USDT"]
      ].forEach(function (item) {
        var cell = el("div");
        cell.appendChild(el("div", "k", item[0]));
        cell.appendChild(el("div", "v", item[1]));
        metricsHost.appendChild(cell);
      });
    }
    renderPerf(book);
    var held = (book.positions || []).filter(function (row) { return row.held; });
    var sumNotional = 0, sumWeight = 0, sumUpnl = 0, hasUpnl = false;
    held.forEach(function (row) {
      if (row.notional != null) sumNotional += Number(row.notional) || 0;
      if (row.weight != null) sumWeight += Number(row.weight) || 0;
      if (row.upnl != null) { sumUpnl += Number(row.upnl) || 0; hasUpnl = true; }
    });
    var investedW = p.gross_pct != null ? Number(p.gross_pct) : sumWeight;
    var cashW = Math.max(0, 1 - investedW);
    var investedAmt = p.gross_usdt != null ? Number(p.gross_usdt) : sumNotional;
    var cashAmt = book.base != null
      ? Math.max(0, Number(book.base) - investedAmt)
      : (investedW > 0 ? investedAmt * cashW / investedW : 0);
    var rows = held.map(function (row) {
      return [
        codeLabel(row.code, row.sleeve),
        row.notional == null ? "—" : usd(row.notional, 2) + " USDT",
        pct(row.weight, 1, false),
        row.upnl == null ? pctFine(row.contrib) : (usd(row.upnl, 2, true) + " USDT")
      ];
    });
    rows.push(["현금", usd(cashAmt, 2) + " USDT", pct(cashW, 1, false), "—"]);
    fillTable("posTbl", ["상품", "투자액", "비중", "손익"], rows, [
      "합계",
      usd(investedAmt + cashAmt, 2) + " USDT",
      pct(1, 0, false),
      hasUpnl ? (usd(sumUpnl, 2, true) + " USDT") : "—"
    ]);
    fillTable("fillTbl", ["시각", "상품", "매수/매도", "금액(실제)", "사유"], (book.fills || []).map(function (row) {
      var whyBtn = document.createElement("button");
      whyBtn.type = "button";
      whyBtn.className = "fill-why-btn";
      whyBtn.textContent = "보기";
      whyBtn.title = "변경 사유 보기";
      whyBtn.addEventListener("click", function (ev) {
        ev.stopPropagation();
        showTradeWhy(row);
      });
      return [
        row.time, codeLabel(row.code), row.side === "BUY" ? "매수" : "매도",
        fillAmount(row, false),
        whyBtn
      ];
    }));
    renderHoldingsTrail(book);
    note.textContent = "";
    renderPeers(book);
  }

  // XLP 는 바이낸스에 선물이 없어 KO·WMT·COST 로 나눠 담는다. 보유·체결에는 어느 상품 몫인지 붙인다.
  var LEG_OF = { KO: "XLP", WMT: "XLP", COST: "XLP" };
  function codeLabel(code, sleeve) {
    if (code === "SPY") return "SPY (시장 헤지 숏)";
    var parent = sleeve || LEG_OF[code];
    return parent && parent !== code ? code + " (" + parent + " 대용)" : code;
  }

  function fmtQty(value) {
    var n = Number(value);
    if (!isFinite(n)) return "—";
    var a = Math.abs(n);
    var digits = a === 0 ? 0 : a >= 100 ? 2 : a >= 1 ? 3 : a >= 0.01 ? 4 : 6;
    return n.toLocaleString("en-US", {
      minimumFractionDigits: 0,
      maximumFractionDigits: digits
    });
  }

  function buildHoldingsTrail(book) {
    var fills = (book && book.fills) || [];
    var positions = (book && book.positions) || [];
    var byCode = {};
    fills.forEach(function (fill) {
      var code = fill.code || "";
      if (!code) return;
      if (!byCode[code]) byCode[code] = [];
      byCode[code].push(fill);
    });
    positions.forEach(function (pos) {
      var code = pos.code || "";
      if (!code) return;
      if (!byCode[code]) byCode[code] = [];
    });
    var order = (typeof ORDER !== "undefined" && ORDER.length)
      ? ORDER.slice()
      : Object.keys(byCode).sort();
    Object.keys(byCode).forEach(function (code) {
      if (order.indexOf(code) < 0) order.push(code);
    });
    return order.map(function (code) {
      var rows = (byCode[code] || []).slice().sort(function (a, b) {
        return String(a.time || "").localeCompare(String(b.time || ""));
      });
      var pos = positions.filter(function (p) { return p.code === code; })[0] || {};
      var running = 0;
      var realizedSum = 0;
      var feeSum = 0;
      var firstEntryW = null;
      var steps = rows.map(function (fill) {
        var qty = Math.abs(Number(fill.qty) || 0);
        var isBuy = String(fill.side || "").toUpperCase() === "BUY";
        var before = running;
        running = isBuy ? running + qty : Math.max(0, running - qty);
        var price = Number(fill.price);
        var baseThen = Number(fill.base_then);
        var weightAfter = null;
        if (isFinite(price) && isFinite(baseThen) && baseThen > 0) {
          weightAfter = (running * price) / baseThen;
        } else if (fill.weight != null && isFinite(Number(fill.weight))) {
          // 체결 비중만 있을 때는 누적 근사: 매수 +, 매도 −
          weightAfter = Number(fill.weight);
        }
        if (firstEntryW == null && before <= 1e-12 && running > 1e-12 && weightAfter != null) {
          firstEntryW = weightAfter;
        }
        var realized = fill.realized_usdt != null ? Number(fill.realized_usdt) : Number(fill.realized) || 0;
        if (!isFinite(realized)) realized = 0;
        var fee = Number(fill.fee) || 0;
        if (!isFinite(fee)) fee = 0;
        realizedSum += realized;
        feeSum += Math.abs(fee);
        return {
          time: fill.time || "—",
          side: isBuy ? "매수" : "매도",
          isBuy: isBuy,
          qty: qty,
          before: before,
          after: running,
          weightAfter: weightAfter,
          tradeWeight: fill.weight != null ? Number(fill.weight) : null,
          quote: fill.quote_actual != null ? fill.quote_actual : fill.quote,
          realized: realized,
          fee: fee,
          fill: fill
        };
      });
      var currentW = pos.weight != null && isFinite(Number(pos.weight))
        ? Number(pos.weight)
        : (steps.length && steps[steps.length - 1].weightAfter != null
          ? steps[steps.length - 1].weightAfter
          : null);
      return {
        code: code,
        label: codeLabel(code, pos.sleeve),
        firstEntryW: firstEntryW,
        currentW: currentW,
        current: pos.qty != null ? Number(pos.qty) : (steps.length ? steps[steps.length - 1].after : 0),
        held: !!pos.held,
        upnl: pos.upnl != null ? Number(pos.upnl) : null,
        realizedSum: realizedSum,
        feeSum: feeSum,
        tradeNet: realizedSum - feeSum,
        steps: steps
      };
    }).filter(function (item) {
      return item.steps.length > 0 || item.held;
    });
  }

  function renderHoldingsTrail(book) {
    var host = document.getElementById("posTrail");
    if (!host) return;
    host.innerHTML = "";
    var trails = buildHoldingsTrail(book);
    if (!trails.length) {
      host.appendChild(el("p", "note", "아직 체결 기록이 없어 보유량 변화를 그릴 수 없습니다."));
      return;
    }
    trails.forEach(function (trail) {
      var card = el("div", "pos-trail-card");
      var head = el("div", "pos-trail-head");
      head.appendChild(el("strong", null, trail.label));
      var firstTxt = trail.firstEntryW != null ? pct(trail.firstEntryW, 1, false) : "—";
      var curTxt = trail.currentW != null ? pct(trail.currentW, 1, false) : "—";
      head.appendChild(el(
        "span",
        "muted",
        "첫 진입 " + firstTxt + " → 현재 " + curTxt +
          (trail.held ? "" : " (정리됨)")
      ));
      card.appendChild(head);

      if (!trail.steps.length) {
        card.appendChild(el("p", "note", "체결 기록이 없습니다. 현재 비중 " + curTxt + "입니다."));
        host.appendChild(card);
        return;
      }

      var summary = el("p", "pos-trail-summary");
      summary.textContent =
        "첫 진입 비중 " + firstTxt + " 이후 매수 " +
        trail.steps.filter(function (s) { return s.isBuy; }).length +
        "건 · 매도 " +
        trail.steps.filter(function (s) { return !s.isBuy; }).length +
        "건을 거쳐 현재 " +
        curTxt +
        "입니다.";
      card.appendChild(summary);

      var table = document.createElement("table");
      table.className = "tbl pos-trail-tbl";
      var thead = el("thead");
      var hr = el("tr");
      ["시각", "구분", "수량", "보유량 변화", "투자비중", "거래손익"].forEach(function (name) {
        hr.appendChild(el("th", null, name));
      });
      thead.appendChild(hr);
      table.appendChild(thead);
      var tbody = el("tbody");
      // 시작 행
      var startTr = el("tr", "pos-trail-start");
      ["—", "시작", "—", "0", "0%", "—"].forEach(function (v) {
        startTr.appendChild(el("td", null, v));
      });
      tbody.appendChild(startTr);
      trail.steps.forEach(function (step) {
        var tr = el("tr");
        tr.appendChild(el("td", null, step.time));
        tr.appendChild(el("td", step.isBuy ? "up" : "down", step.side));
        tr.appendChild(el("td", null, fmtQty(step.qty)));
        tr.appendChild(el(
          "td",
          null,
          fmtQty(step.before) + " → " + fmtQty(step.after)
        ));
        tr.appendChild(el(
          "td",
          null,
          step.weightAfter == null ? "—" : pct(step.weightAfter, 1, false)
        ));
        var pnlText = (!step.realized && step.isBuy)
          ? "—"
          : usd(step.realized, 2, true) + " USDT";
        tr.appendChild(el(
          "td",
          Math.abs(step.realized) < 1e-9 ? "" : signCls(step.realized),
          pnlText
        ));
        tbody.appendChild(tr);
      });
      var endTr = el("tr", "pos-trail-end");
      [
        "현재",
        trail.held ? "보유" : "정리",
        "—",
        fmtQty(trail.current),
        curTxt,
        "—"
      ].forEach(function (v) {
        endTr.appendChild(el("td", null, v));
      });
      tbody.appendChild(endTr);
      table.appendChild(tbody);

      var tfoot = el("tfoot");
      var sumTr = el("tr", "pos-trail-sum");
      sumTr.appendChild(el("td", null, "합계"));
      sumTr.appendChild(el("td", null, "거래손익"));
      sumTr.appendChild(el("td", null, ""));
      sumTr.appendChild(el("td", null, ""));
      sumTr.appendChild(el(
        "td",
        null,
        "수수료 −" + usd(trail.feeSum, 2) + " USDT"
      ));
      sumTr.appendChild(el(
        "td",
        signCls(trail.realizedSum),
        usd(trail.realizedSum, 2, true) + " USDT"
      ));
      tfoot.appendChild(sumTr);
      var netTr = el("tr", "pos-trail-sum");
      netTr.appendChild(el("td", null, ""));
      netTr.appendChild(el("td", null, "수수료 차감 후"));
      netTr.appendChild(el("td", null, ""));
      netTr.appendChild(el("td", null, ""));
      netTr.appendChild(el("td", null, ""));
      netTr.appendChild(el(
        "td",
        signCls(trail.tradeNet),
        usd(trail.tradeNet, 2, true) + " USDT"
      ));
      tfoot.appendChild(netTr);
      if (trail.held && trail.upnl != null && isFinite(trail.upnl)) {
        var uTr = el("tr", "pos-trail-sum");
        uTr.appendChild(el("td", null, ""));
        uTr.appendChild(el("td", null, "평가손익(미실현)"));
        uTr.appendChild(el("td", null, ""));
        uTr.appendChild(el("td", null, ""));
        uTr.appendChild(el("td", null, ""));
        uTr.appendChild(el(
          "td",
          signCls(trail.upnl),
          usd(trail.upnl, 2, true) + " USDT"
        ));
        tfoot.appendChild(uTr);
      }
      table.appendChild(tfoot);
      card.appendChild(table);
      host.appendChild(card);
    });
  }

  function renderPeers(book) {
    var note = document.getElementById("peerNote");
    if (!book || !book.pnl) {
      fillTable("peerTbl", ["비교"], []);
      if (note) note.textContent = "";
      return;
    }
    var ix = book.index || {};
    var peers = ix.peers || [];
    var liveRet = ix.ret != null ? ix.ret : book.pnl.ret_base;
    var rows = [[
      cell("DREAM-ETF", { bold: true, cls: "name-emph" }),
      cell("기준지수", { bold: true }),
      cell(ix.value != null ? Number(ix.value).toFixed(2) : "—", { bold: true }),
      cell(pctFine(liveRet), { bold: true }),
      cell("—", { bold: true })
    ]].concat(peers.map(function (peer) {
      // DREAM 대비 = 상대 펀드 − DREAM (상대가 뒤지면 −)
      var gap = (peer.ret == null || liveRet == null) ? null : (peer.ret - liveRet);
      return [
        peer.code,
        peer.name || peer.code,
        peer.value != null ? Number(peer.value).toFixed(2) : "—",
        pctFine(peer.ret),
        gap == null ? "—" : pctFine(gap)
      ];
    }));
    fillTable("peerTbl", ["코드", "상품", "지수", "수익률", "DREAM 대비"], rows, null, "peer-row");
    if (note) {
      note.textContent = peers.length
        ? "운용 개시(" + (ix.start || book.start || "—") + ") = 100 으로 맞춘 지수 비교입니다. DREAM-ETF 기준지수는 구간마다 손익을 그때 운용 규모로 나눠 이어 붙인 수익률(펀딩·수수료 포함)이라 운용 규모를 바꿔도 끊기지 않습니다. 「DREAM 대비」는 상대 펀드 − DREAM입니다."
        : "비교 ETF 가격을 아직 불러오지 못했습니다.";
    }
  }

  function renderPerf(book) {
    var kpis = document.getElementById("perfKpis");
    var stats = document.getElementById("perfStats");
    var note = document.getElementById("perfNote");
    var asof = document.getElementById("perfAsOf");
    if (!kpis || !stats) return;
    kpis.innerHTML = "";
    stats.innerHTML = "";
    if (!book || !book.pnl) {
      if (asof) asof.textContent = "";
      if (note) note.textContent = "실계좌 기록이 쌓이면 성과 지표가 표시됩니다.";
      return;
    }
    var m = (book.index && book.index.metrics) || book.metrics || {};
    var p = book.pnl || {};
    var ac = book.actual || {};
    var nd = m.n_days || 0;
    function later(v, need, fmt) { return v == null ? "아직 (" + nd + "/" + need + "일)" : fmt(v); }
    function n2(v) { return v == null ? "—" : Number(v).toFixed(2); }
    if (asof) asof.textContent = (nd ? nd + "일 집계" : "") + (m.start ? " · " + m.start + "~" : "");
    [
      ["수익률", pctFine(m.cum), "기준지수 · 개시 = 100", signCls(m.cum)],
      ["손익", usd(ac.net, 2, true) + " USDT", "실제 계좌 누적", signCls(ac.net)],
      ["최악 손실", pct(m.maxdd, 2), "고점 대비", signCls(m.maxdd)],
      ["샤프", later(m.sharpe, 20, n2), "연환산 · 무위험 0%", ""]
    ].forEach(function (item) { kpis.appendChild(kpi(item[0], item[1], item[2], item[3])); });
    [
      ["운용 일수", nd + "일"],
      ["연환산 수익", later(m.cagr, 30, function (v) { return pct(v, 1); })],
      ["흔들림(연)", later(m.vol, 20, function (v) { return pct(v, 1, false); })],
      ["소르티노", later(m.sortino, 20, n2)],
      ["승률", m.win_rate == null ? "—" : pct(m.win_rate, 0, false)],
      ["최고 일", m.best == null ? "—" : pctFine(m.best)],
      ["최저 일", m.worst == null ? "—" : pctFine(m.worst)],
      ["보유비용(실제)", ac.funding == null ? "—" : usd(ac.funding, 4, true) + " USDT"],
      ["수수료(실제)", ac.fee == null ? "—" : usd(-Math.abs(ac.fee), 4, true) + " USDT"]
    ].forEach(function (item) {
      var cell = el("div");
      cell.appendChild(el("div", "k", item[0]));
      cell.appendChild(el("div", "v", item[1]));
      stats.appendChild(cell);
    });
    if (note) {
      note.textContent = nd < 20
        ? "샤프·흔들림·소르티노는 20일, 연환산은 30일 기록이 쌓인 뒤 표시합니다. 지금은 " + nd + "일입니다."
        : "일별 마지막 평가로 계산합니다. 샤프·소르티노는 무위험 이자 0% 기준입니다.";
    }
  }

  var LIVE_ACTION = { order: "주문", skip: "건너뜀", halt: "멈춤", none: "—" };

  function renderLive(live, meta) {
    var stats = document.getElementById("liveStats");
    var note = document.getElementById("liveNote");
    var asof = document.getElementById("liveAsOf");
    if (!stats) return;
    stats.innerHTML = "";
    if (!live || !live.rows) {
      note.textContent = "실계좌 기록이 아직 없습니다. 매일 16:00 자동 실행 뒤에 목표와 실제 비중이 표시됩니다.";
      asof.textContent = "";
      fillTable("liveTbl", ["상품"], []);
      return;
    }
    asof.textContent = (live.date || "") + (live.time ? " " + live.time : "");
    [
      ["모드", live.halted ? "멈춤" : (live.mode === "live" ? "실주문" : "종이")],
      ["목표", pct(live.target_gross, 0, false)],
      ["실제", pct(live.actual_gross, 0, false)],
      ["차이", pct(live.tracking_gap, 1, false)]
    ].forEach(function (item) {
      var cell = el("div");
      cell.appendChild(el("div", "k", item[0]));
      cell.appendChild(el("div", "v", item[1]));
      stats.appendChild(cell);
    });
    var reasons = live.rows.filter(function (row) { return row.reason; }).map(function (row) { return row.code + ": " + row.reason; });
    var baseOk = live.base_ok != null ? live.base_ok : live.wallet_ok;
    note.textContent = (live.halted ? live.halted + " " : "") +
      (baseOk ? "" : "여유금이 작아 일부 상품은 최소 주문(5 USDT)에 못 미칩니다. ") +
      (reasons.length ? reasons.join(" · ") : "");
    fillTable("liveTbl", ["상품", "목표", "실제", "처리", "사유"], live.rows.map(function (row) {
      return [
        row.code,
        pct(row.target, 1, false),
        pct(row.actual, 1, false),
        (LIVE_ACTION[row.action] || row.action) + (row.side ? " " + row.side : ""),
        row.reason || ""
      ];
    }));
  }

  function fillTable(id, headers, rows, footer, emphFirstCls) {
    var table = document.getElementById(id);
    if (!table) return;
    table.innerHTML = "";
    var head = el("thead");
    var hr = el("tr");
    headers.forEach(function (name) { hr.appendChild(el("th", null, name)); });
    head.appendChild(hr);
    table.appendChild(head);
    var body = el("tbody");
    rows.forEach(function (row, rowIndex) {
      var tr = el("tr", rowIndex === 0 && emphFirstCls ? emphFirstCls : null);
      row.forEach(function (value) {
        if (value && typeof value === "object" && value.nodeType) {
          var tdNode = el("td");
          tdNode.appendChild(value);
          tr.appendChild(tdNode);
        } else if (value && typeof value === "object" && !Array.isArray(value)) {
          var td = el("td", value.cls || null);
          if (value.bold) {
            var strong = el("strong", null, value.text);
            td.appendChild(strong);
          } else {
            td.textContent = value.text == null ? "" : String(value.text);
          }
          tr.appendChild(td);
        } else {
          tr.appendChild(el("td", null, value));
        }
      });
      body.appendChild(tr);
    });
    table.appendChild(body);
    if (footer && footer.length) {
      var foot = el("tfoot");
      var fr = el("tr");
      footer.forEach(function (value) { fr.appendChild(el("td", null, value)); });
      foot.appendChild(fr);
      table.appendChild(foot);
    }
  }

  function orderMode(live) {
    if (!live) return "종이 장부만 (실계좌 주문 기록 없음)";
    if (live.halted) return "멈춤 (HALT)";
    var when = live.asof || live.date;
    return (live.mode === "live" ? "실계좌 주문" : "종이 장부") + (when ? " · 최근 리밸런스 " + when : "");
  }

  function gradeHelp(grade, name, vol) {
    var lines = [
      (grade || "등급 없음") + (name ? " · " + name : ""),
      "예상 가격 흔들림(연)으로 매긴 투자위험등급입니다.",
      "1등급 매우 높은 위험 ≥25%",
      "2등급 높은 위험 ≥15%",
      "3등급 다소 높은 위험 ≥10%",
      "4등급 보통 위험 ≥5%",
      "5등급 낮은 위험 ≥0.5%",
      "6등급 매우 낮은 위험 <0.5%"
    ];
    if (vol != null) lines.splice(2, 0, "지금 예상 흔들림 " + pct(vol, 1, false));
    return lines.join("\n");
  }

  // ---- 전망 검증 · 종합 판단 카드
  var STANCE_CLS = { "동의": "agree", "부분 동의": "partial", "반대": "against" };
  function stancePill(stance) {
    var span = el("span", "pill " + (STANCE_CLS[stance] || ""), stance || "판단 없음");
    return span;
  }
  function listInto(id, items) {
    var host = document.getElementById(id);
    if (!host) return;
    host.innerHTML = "";
    (items || []).forEach(function (text) { host.appendChild(el("li", null, text)); });
    if (!items || !items.length) host.appendChild(el("li", null, "—"));
  }
  function trackCell(row, withBand) {
    if (!row || !row.n) return "대기";
    var out = (row.hit == null ? "—" : pct(row.hit, 0, false)) + " · n" + row.n + "(" + (row.n_eff || 0) + ")";
    if (withBand && row.cover80 != null) out += " · 구간 " + pct(row.cover80, 0, false);
    return out;
  }
  function btOf(card, months) {
    var hit = null;
    (card.bt || []).forEach(function (row) { if (Number(row.m) === months) hit = row.model || {}; });
    return hit || {};
  }
  function renderReview(data) {
    if (!document.getElementById("reviewCard")) return;
    var review = data.review || {};
    var track = data.track || {};
    var sleeves = data.sleeves || [];
    document.getElementById("reviewAsOf").textContent = review.present ? "판단 " + (review.date || "") : "오늘 판단 없음";
    document.getElementById("reviewHeadline").textContent = review.present ? (review.headline || "") : "오늘은 독립 종합 판단이 없어 사이트 전망과 기록 검증만으로 배분했습니다.";
    document.getElementById("reviewSummary").textContent = review.summary || "";
    document.getElementById("reviewVerdict").textContent = review.track_verdict ? "기록 검증 판단: " + review.track_verdict : "";
    var selfEl = document.getElementById("reviewSelf");
    if (selfEl) selfEl.textContent = review.self_check ? "지난 판단 되돌아보기: " + review.self_check : "";
    fillTable("reviewTbl", ["상품", "사이트 결론", "판단", "독립 시각", "판단 배수", "반영 배수", "최종 조정"], sleeves.map(function (card) {
      var rv = card.review || {};
      function x(v) { return v == null ? "—" : Number(v).toFixed(2); }
      return [
        card.code,
        cell(rv.site_view || card.headline || "—", { cls: "wrap" }),
        stancePill(rv.stance),
        cell(rv.our_view || "—", { cls: "wrap" }),
        x(card.review_mult),
        x(card.review_eff),
        cell(x(card.multiplier), { bold: true })
      ];
    }));
    document.getElementById("reviewWeight").textContent = (review.weight_note || "") +
      " 최종 조정 = 전망 조정 × 보유비용 조정 × 반영 배수(0~1.6배).";
    fillTable("trackTbl", ["상품", "백테스트 12개월 IC", "백테스트 80% 구간 적중", "실전 1주 방향", "실전 1개월 방향·구간", "실전 3개월", "전망 반영 비율"], sleeves.map(function (card) {
      var b12 = btOf(card, 12);
      var live = card.track_live || {};
      return [
        card.code,
        b12.ic == null ? "—" : (b12.ic >= 0 ? "+" : "") + Number(b12.ic).toFixed(3),
        b12.cover80 == null ? "—" : pct(b12.cover80, 0, false),
        trackCell(live["5"], false),
        trackCell(live["21"], true),
        trackCell(live["63"], false),
        cell(pct(card.skill, 0, false), { bold: true })
      ];
    }));
    var cross = (track.cross || {})["21"] || {};
    var own = (track.review || {})["21"] || {};
    document.getElementById("trackNote").textContent =
      "실전 기록은 " + (track.first_forecast || "—") + "부터 사이트가 실제로 낸 전망 " + (track.n_forecasts || 0) + "건을 이 포트폴리오가 직접 채점합니다(채점 완료 " +
      (track.n_scored || 0) + "개, 만기 대기 " + (track.n_pending || 0) + "개). 방향 적중 · n 표본(겹치지 않는 표본) · 구간 = 전망의 80% 범위 안에 실제가 들어온 비율(80% 근처가 정상). " +
      "1개월 기준 상품 간 순위 IC " + (cross.ic == null ? "—(표본 대기)" : Number(cross.ic).toFixed(2) + " (" + cross.n_dates + "일)") +
      ", 종합 판단 자체의 순위 IC " + (own.ic == null ? "—(표본 대기)" : Number(own.ic).toFixed(2) + " (" + own.n_dates + "일)") +
      ". 백테스트는 하위 사이트가 과거 시점마다 정량 모델을 다시 돌린 기록이라 클로드 업황 분석은 들어 있지 않습니다. 실전 1개월 겹치지 않는 표본이 20개가 되기 전에는 반영 비율을 절반으로 둡니다.";
    listInto("crossList", review.cross_checks);
    listInto("pfRisk", review.portfolio_risks);
    listInto("reviewWatch", review.watch);
    var host = document.getElementById("reviewSleeves");
    host.innerHTML = "";
    sleeves.forEach(function (card) {
      var rv = card.review;
      var box = el("div", "review-sleeve");
      var h = el("h4", null, card.code + " ");
      h.appendChild(stancePill(rv ? rv.stance : null));
      if (rv && rv.confidence != null) h.appendChild(el("span", "muted", "확신 " + pct(rv.confidence, 0, false)));
      box.appendChild(h);
      if (!rv) { box.appendChild(el("div", "muted", "판단 없음")); host.appendChild(box); return; }
      if (rv.record) box.appendChild(el("div", null, "기록: " + rv.record));
      (rv.issues || []).forEach(function (text) { box.appendChild(el("div", null, "· " + text)); });
      (rv.evidence || []).forEach(function (ev) {
        var line = el("div", "ev", "[" + (ev.result || "—") + "] " + (ev.claim || "") + (ev.note ? " — " + ev.note : "") + " ");
        if (ev.url) { var a = el("a", null, "출처"); a.href = ev.url; a.target = "_blank"; a.rel = "noopener"; line.appendChild(a); }
        box.appendChild(line);
      });
      if (rv.why) box.appendChild(el("div", null, "배수 " + (card.review_mult == null ? "—" : Number(card.review_mult).toFixed(2)) + ": " + rv.why));
      host.appendChild(box);
    });
  }

  function render(data) {
    var meta = data.meta || {};
    document.getElementById("headline").textContent = meta.headline || "비중 없음";
    document.getElementById("summary").textContent = meta.summary ||
      ("목표는 " + ORDER.length + "개 상품 비율이고, 실제 주문도 같은 비중을 씁니다.");
    document.getElementById("stanceNote").textContent =
      (meta.asof || "—") + " · " + orderMode(data.live);

    var ledger = data.ledger || {};
    var days = ledger.days || [];
    var sleeves = data.sleeves || [];
    var books = ((data.factsheet || {}).books) || {};
    var mixBook = books.mix || {};
    var orderBook = books.order || {};
    [["mix", mixBook], ["order", orderBook]].forEach(function (pair) {
      var book = pair[1];
      var hist = book.hist || {};
      // 크게 보여 줄 값은 장기 평균 쪽으로 깎은 기대수익(예측력만큼만 전망 반영). 전망을 그대로 믿은 값은 참고로만.
      document.getElementById(pair[0] + "Ret").textContent = pct(book.net_shrunk, 1);
      document.getElementById(pair[0] + "RetSub").textContent =
        "펀딩 " + pct(-(book.funding || 0), 1) + " 반영 · 과거 " + pct(hist.cagr, 1);
      document.getElementById(pair[0] + "Vol").textContent = pct(book.ex_ante_vol, 1, false);
      document.getElementById(pair[0] + "VolSub").textContent =
        "과거 " + pct(hist.vol, 1, false);
      var gradeEl = document.getElementById(pair[0] + "Grade");
      gradeEl.textContent = book.grade || "";
      var gradeTip = gradeHelp(book.grade, book.grade_name, book.ex_ante_vol);
      gradeEl.title = gradeTip.replace(/\n/g, " · ");
      gradeEl.setAttribute("aria-label", gradeTip.replace(/\n/g, " "));
      gradeEl.style.cursor = "help";
      if (!gradeEl.__tipBound) {
        gradeEl.__tipBound = true;
        gradeEl.addEventListener("mousemove", function (ev) {
          showTip(ev.clientX, ev.clientY, gradeEl.__gradeTip || "");
        });
        gradeEl.addEventListener("mouseleave", hideTip);
      }
      gradeEl.__gradeTip = gradeTip;
    });
    renderLive(data.live, meta);
    renderBook(data.live_book);
    renderDonut("donutMix", "legendMix", sleeves.map(function (card) {
      return { name: card.code, weight: card.mix_weight, color: SLEEVE_COLOR[card.code] };
    }));
    var orderSlices = sleeves.map(function (card) {
      return { name: card.code, weight: card.weight, color: SLEEVE_COLOR[card.code] };
    });
    var orderSum = orderSlices.reduce(function (acc, s) { return acc + Math.max(0, Number(s.weight) || 0); }, 0);
    orderSlices.push({ name: "현금", weight: Math.max(0, 1 - orderSum), color: SLEEVE_COLOR.cash });
    renderDonut("donutOrder", "legendOrder", orderSlices);
    var lb = data.live_book || {};
    document.getElementById("upd").textContent =
      (meta.generated_at ? "장부 " + meta.generated_at.replace("T", " ").replace("+09:00", "") : "") +
      (lb.asof ? " · 계좌 " + lb.asof : "");
    var badge = document.getElementById("fresh");
    badge.textContent = meta.stance || "";
    badge.className = "badge" + (meta.stance === "관망" ? " stale" : "");

    renderFact(data);
    renderReview(data);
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
      var reg = el("p", "regime", (card.regime || "") + (card.asof ? " · 분석 " + card.asof : ""));
      if (card.age_days) reg.appendChild(el("span", "age", " " + card.age_days + "일 전 전망"));
      box.appendChild(reg);
      box.appendChild(el("p", "lead", card.headline || ""));
      box.appendChild(axisBar("6개월", card.exp6, fScale));
      box.appendChild(axisBar("12개월", card.exp12, fScale));
      box.appendChild(axisBar("보유비용", -(card.funding_ann || 0), fScale, pct(-(card.funding_ann || 0), 1) + "/년"));
      box.appendChild(axisBar("주문", card.weight, wScale, pct(card.weight, 1, false)));
      var plain = el("ul", "plain");
      plainNotes(card, data.risk || {}).forEach(function (item) {
        plain.appendChild(el("li", item.verdict ? "verdict" : null, item.text));
      });
      box.appendChild(plain);
      var btn = el("button", "btn-ghost", "자세한 근거");
      btn.type = "button";
      btn.setAttribute("data-label", "자세한 근거");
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
        ["보유비용(연)", pct(card.funding_ann, 1)],
        ["비용 뺀 전망", pct(card.net_raw, 1)],
        ["전망 신뢰도", pct(card.skill, 0, false)],
        ["장기 평균 기대", pct(card.prior, 1)],
        ["깎은 기대", pct(card.mu, 2)],
        ["가격 흔들림", pct(card.vol, 0, false)],
        ["위험 나눔", pct(card.base_weight, 0)],
        ["전망 조정(배)", card.tilt == null ? "—" : Number(card.tilt).toFixed(2)],
        ["보유비용 조정(배)", card.carry == null ? "—" : Number(card.carry).toFixed(2)],
        ["목표 비중", pct(card.mix_weight, 0)],
        ["주문 비중", pct(card.weight, 1)],
        ["쓰지 않은 단순 비중", pct(card.naive_weight, 1)],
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
      if (card.trend_note) why.appendChild(el("li", null, card.trend_note));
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
      riskNote.textContent = risk.n_months ? (risk.sample_start + " ~ " + risk.sample_end + " · " + risk.n_months + "개월") : "자료가 아직 부족합니다";
    }
    var hedgeNote = document.getElementById("hedgeNote");
    if (hedgeNote) {
      var hc = risk.hedge_corr;
      hedgeNote.textContent = hc == null
        ? "TMF(보험용 장기채)는 주식과의 움직임을 잴 자료가 없어 이번에는 담지 않습니다."
        : "TMF는 주식이 빠질 때 오르는 보험 역할입니다. 최근 3년 주식과 같이 움직인 정도(상관 " + Number(hc).toFixed(2) +
          ")라 보험 비중을 " + pct(risk.hedge_scale || 0, 0, false) + "만 줍니다. 상관이 " +
          Number(risk.hedge_corr_full == null ? -0.2 : risk.hedge_corr_full).toFixed(1) + " 이하면 100%, +" +
          Number(risk.hedge_corr_zero == null ? 0.1 : risk.hedge_corr_zero).toFixed(1) + " 이상이면 0입니다.";
    }
    var contrib = risk.risk_contrib || {};
    fillTable("riskTbl", ["상품", "3년 수익", "흔들림", "위험 나눔", "전망 조정", "비용 조정", "판단 조정", "합친 조정", "목표 비중", "위험 기여", "실제 주문"], sleeves.map(function (card) {
      function x(v) { return v == null ? "—" : Number(v).toFixed(2); }
      return [
        card.code,
        pct(card.ann_return, 0),
        pct(card.vol, 0, false),
        pct(card.base_weight, 0),
        x(card.tilt),
        x(card.carry),
        x(card.review_eff),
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
    if (risk.corr) fillTable("corrTbl", ["상관관계"].concat(codes), corrRows);

    var rules = document.getElementById("rules");
    rules.innerHTML = "";
    (data.rules || []).forEach(function (rule) { rules.appendChild(el("li", null, rule)); });
    paintCharts(data);
  }

  document.addEventListener("click", function (ev) {
    var closer = ev.target.closest("[data-close]");
    if (closer) {
      var closeId = closer.getAttribute("data-close");
      if (closeId === "tradeWhy") closeTradeWhy();
      return;
    }
    var btn = ev.target.closest("[data-detail]");
    if (!btn) return;
    var panel = document.getElementById(btn.getAttribute("data-detail"));
    if (!panel) return;
    var willOpen = panel.hasAttribute("hidden");
    if (willOpen) panel.removeAttribute("hidden");
    else panel.setAttribute("hidden", "");
    btn.setAttribute("aria-expanded", willOpen ? "true" : "false");
    btn.textContent = willOpen ? "닫기" : (btn.getAttribute("data-label") || "세부내역");
    // 숨겨져 있던 캔버스(종이 장부 등)는 폭이 0이라 열릴 때 다시 그린다.
    if (willOpen && window.__book) paintCharts(window.__book);
  });
  // 「기록 검증」 제목을 눌러도 옆의 보기 버튼과 같이 열고 닫는다.
  (function () {
    var title = document.getElementById("trackTitle");
    var btn = document.getElementById("trackBtn");
    if (!title || !btn) return;
    title.addEventListener("click", function () { btn.click(); });
    title.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); btn.click(); }
    });
  })();
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") closeTradeWhy();
  });

  // 실시간 반영: 매시 기록(서버) 사이에는 바이낸스 공개 시세(마크가격)로 보유 수량 × 가격 변화를 더해
  // 계좌현황 수치와 그래프 끝점을 갱신한다. 키 없이 공개 API만 쓰며, 펀딩·수수료는 다음 매시 기록에서 반영된다.
  var LIVE_TICK_MS = 15000;
  var SNAPSHOT_RELOAD_MS = 5 * 60 * 1000;
  var liveSnap = null;

  function seoulStamp(date) {
    var parts = {};
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false
    }).formatToParts(date).forEach(function (p) { parts[p.type] = p.value; });
    var hh = parts.hour === "24" ? "00" : parts.hour;
    return {
      minute: parts.year + "-" + parts.month + "-" + parts.day + " " + hh + ":" + parts.minute,
      clock: hh + ":" + parts.minute + ":" + parts.second
    };
  }

  function liveBook(snap, marks) {
    var held = (snap.positions || []).filter(function (row) { return row.held && Number(row.qty); });
    var delta = 0, priced = 0;
    var positions = (snap.positions || []).map(function (row) {
      var copy = {};
      Object.keys(row).forEach(function (k) { copy[k] = row[k]; });
      var m = marks[row.code];
      if (row.held && Number(row.qty) && m != null && Number(row.mark) > 0) {
        var d = Number(row.qty) * (m - Number(row.mark));
        delta += d;
        priced += 1;
        copy.mark = m;
        copy.notional = Number(row.qty) * m;
        copy.upnl = (Number(row.upnl) || 0) + d;
      }
      return copy;
    });
    if (!held.length || !priced) return null;
    var base = Number(snap.base) || 1000;
    var book = {};
    Object.keys(snap).forEach(function (k) { book[k] = snap[k]; });
    book.positions = positions;
    var gross = positions.reduce(function (acc, row) { return acc + (row.held ? Math.abs(Number(row.notional) || 0) : 0); }, 0);
    book.pnl = {};
    Object.keys(snap.pnl || {}).forEach(function (k) { book.pnl[k] = snap.pnl[k]; });
    book.pnl.gross_usdt = gross;
    book.pnl.gross_pct = gross / base;
    positions.forEach(function (row) { row.weight = row.held ? (Number(row.notional) || 0) / base : 0; });

    var ac = snap.actual || {};
    book.actual = {};
    Object.keys(ac).forEach(function (k) { book.actual[k] = ac[k]; });
    if (ac.net != null) book.actual.net = Number(ac.net) + delta;
    if (ac.unrealized != null) book.actual.unrealized = Number(ac.unrealized) + delta;
    book.actual.gross = gross;
    book.actual.invested_pct = gross / base;

    var ix = snap.index || {};
    var hist = ix.history || [];
    if (hist.length) {
      var lastV = Number(hist[hist.length - 1].v);
      var v = lastV * (1 + delta / base);
      var stamp = seoulStamp(new Date());
      book.index = {};
      Object.keys(ix).forEach(function (k) { book.index[k] = ix[k]; });
      book.index.value = v;
      book.index.ret = v / 100 - 1;
      book.index.history = hist.concat(stamp.minute > String(hist[hist.length - 1].t) ? [{ t: stamp.minute, v: v }] : []);
      if (book.index.history.length === hist.length) {
        book.index.history = hist.slice(0, -1).concat([{ t: hist[hist.length - 1].t, v: v }]);
      }
      var extra = book.index.history.length - hist.length;
      book.index.peers = (ix.peers || []).map(function (peer) {
        var copy = {};
        Object.keys(peer).forEach(function (k) { copy[k] = peer[k]; });
        var ph = peer.history || [];
        copy.history = extra && ph.length ? ph.concat([ph[ph.length - 1]]) : ph;
        return copy;
      });
      book.liveClock = stamp.clock;
    }
    return book;
  }

  function fetchMarks(codes) {
    return Promise.all(codes.map(function (code) {
      return fetch("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=" + code + "USDT")
        .then(function (res) { return res.ok ? res.json() : null; })
        .then(function (j) { return [code, j && Number(j.markPrice) > 0 ? Number(j.markPrice) : null]; })
        .catch(function () { return [code, null]; });
    })).then(function (pairs) {
      var out = {};
      pairs.forEach(function (p) { if (p[1] != null) out[p[0]] = p[1]; });
      return out;
    });
  }

  var lastTick = 0;
  function liveTick() {
    if (!liveSnap) return;
    // 숨은 탭도 탭 제목 수익률이 갱신되도록 1분에 한 번은 시세를 받는다(보일 때는 15초마다).
    if (document.hidden && Date.now() - lastTick < 60000) return;
    lastTick = Date.now();
    var codes = (liveSnap.positions || []).filter(function (row) { return row.held && Number(row.qty); })
      .map(function (row) { return row.code; });
    if (!codes.length) return;
    fetchMarks(codes).then(function (marks) {
      var book = liveBook(liveSnap, marks);
      if (!book || !window.__book) return;
      window.__book.live_book = book;
      renderBook(book);
      drawBookChart(book, null);
      var asOf = document.getElementById("bookAsOf");
      if (asOf) asOf.textContent = "실시간 " + book.liveClock + " · 시세 반영 (기록 " + (liveSnap.asof || "—") + ")";
    });
  }

  function reloadSnapshot() {
    fetch("data/latest.json?t=" + Date.now())
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data || !data.live_book) return;
        if (liveSnap && data.live_book.asof === liveSnap.asof) return;
        window.__book = data;
        liveSnap = data.live_book;
        render(data);
        liveTick();
      })
      .catch(function () {});
  }

  var stored = localStorage.getItem("dream-etf-theme");
  if (stored) document.documentElement.setAttribute("data-theme", stored);
  document.getElementById("theme").addEventListener("click", function () {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("dream-etf-theme", next);
    if (window.__book) paintCharts(window.__book);
  });

  // 「규칙 검토 기록」: 규칙을 바꾸기 전 돌린 검증들. 정적 파일(research.json)을 버튼으로 하나씩 보여 준다.
  var VERDICT_CLS = { "채택": "agree", "일부 채택": "partial", "기각": "against" };
  function renderResearch(data) {
    var items = (data && data.items) || [];
    var tabs = document.getElementById("researchTabs");
    var panel = document.getElementById("researchPanel");
    if (!tabs || !panel || !items.length) return;
    var asOf = document.getElementById("researchAsOf");
    if (asOf) asOf.textContent = items.length + "건 · " + (data.updated || "");
    var adopted = items.filter(function (it) { return it.verdict !== "기각"; }).length;
    var lead = document.getElementById("researchLead");
    if (lead) lead.textContent = "규칙을 바꾸기 전에 돌린 검증 " + items.length + "건 — 채택 " + adopted + " · 기각 " + (items.length - adopted) + ". 항목을 눌러 근거 숫자를 봅니다.";
    function show(index) {
      var it = items[index];
      Array.prototype.forEach.call(tabs.children, function (b, i) {
        b.classList.toggle("active", i === index);
        b.setAttribute("aria-selected", i === index ? "true" : "false");
      });
      panel.innerHTML = "";
      var head = el("div", "rs-head");
      head.appendChild(el("h3", null, it.title));
      head.appendChild(el("span", "pill " + (VERDICT_CLS[it.verdict] || ""), it.verdict));
      head.appendChild(el("span", "muted", it.date || ""));
      panel.appendChild(head);
      panel.appendChild(el("p", "rs-q", "질문 · " + it.question));
      panel.appendChild(el("p", "rs-a", it.answer));
      if (it.headers && it.rows) {
        var wrap = el("div", "table-wrap");
        var table = el("table", "tbl");
        table.id = "researchTbl";
        wrap.appendChild(table);
        panel.appendChild(wrap);
        fillTable("researchTbl", it.headers, it.rows);
      }
      if (it.basis) panel.appendChild(el("p", "note", "검증: " + it.basis));
      if (it.points && it.points.length) {
        var ul = el("ul", "rs-points");
        it.points.forEach(function (pt) { ul.appendChild(el("li", null, pt)); });
        panel.appendChild(ul);
      }
      if (it.rule) panel.appendChild(el("p", "note rs-rule", "적용: " + it.rule));
    }
    tabs.innerHTML = "";
    items.forEach(function (it, i) {
      var b = el("button", "rs-tab");
      b.type = "button";
      b.setAttribute("role", "tab");
      b.appendChild(el("span", "rs-dot " + (VERDICT_CLS[it.verdict] || "")));
      b.appendChild(document.createTextNode(it.title));
      b.addEventListener("click", function () { show(i); });
      tabs.appendChild(b);
    });
    show(items.length - 1);
  }
  fetch("research.json?t=" + Date.now())
    .then(function (res) { return res.ok ? res.json() : null; })
    .then(renderResearch)
    .catch(function () { /* 검토 기록이 없어도 장부는 그대로 */ });

  fetch("data/latest.json?t=" + Date.now())
    .then(function (res) {
      if (!res.ok) throw new Error("latest.json " + res.status);
      return res.json();
    })
    .then(function (data) {
      window.__book = data;
      render(data);
      liveSnap = data.live_book || null;
      liveTick();
      setInterval(liveTick, LIVE_TICK_MS);
      setInterval(reloadSnapshot, SNAPSHOT_RELOAD_MS);
      document.addEventListener("visibilitychange", function () { if (!document.hidden) liveTick(); });
    })
    .catch(function (err) {
      document.getElementById("headline").textContent = "장부를 읽지 못했습니다";
      document.getElementById("summary").textContent = String(err);
    });

  window.addEventListener("resize", function () {
    if (window.__book) paintCharts(window.__book);
  });
})();
