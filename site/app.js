(function () {
  var ORDER = ["DRAM", "ARTY", "XBI", "TMF"];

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

  function kpi(label, value, sub, cls) {
    var box = el("div", "kpi");
    box.appendChild(el("div", "k", label));
    var v = el("div", "v" + (cls ? " " + cls : ""), value);
    box.appendChild(v);
    if (sub) box.appendChild(el("div", "s", sub));
    return box;
  }

  function drawEquity(days) {
    var canvas = document.getElementById("eq");
    var ctx = canvas.getContext("2d");
    var width = canvas.clientWidth;
    var height = canvas.clientHeight;
    var ratio = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(width * ratio));
    canvas.height = Math.max(1, Math.floor(height * ratio));
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    var style = getComputedStyle(document.body);
    var ink = style.getPropertyValue("--accent").trim() || "#4f46e5";
    var muted = style.getPropertyValue("--muted").trim() || "#8890a3";
    var line = style.getPropertyValue("--line").trim() || "#e4e7ef";
    if (!days || !days.length) {
      ctx.fillStyle = muted;
      ctx.font = "13px sans-serif";
      ctx.fillText("아직 장부 행이 없습니다.", 12, 28);
      return;
    }
    var values = days.map(function (d) { return Number(d.equity); });
    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    if (max === min) { min -= 1; max += 1; }
    var pad = 16;
    function x(i) {
      if (days.length === 1) return width / 2;
      return pad + (width - pad * 2) * (i / (days.length - 1));
    }
    function y(v) {
      return height - pad - (height - pad * 2) * ((v - min) / (max - min));
    }
    ctx.strokeStyle = line;
    ctx.beginPath();
    ctx.moveTo(pad, y(values[0] > 0 ? values[0] : min));
    ctx.lineTo(width - pad, y(values[0] > 0 ? values[0] : min));
    ctx.stroke();
    ctx.beginPath();
    ctx.strokeStyle = ink;
    ctx.lineWidth = 2;
    values.forEach(function (v, i) {
      if (i === 0) ctx.moveTo(x(i), y(v));
      else ctx.lineTo(x(i), y(v));
    });
    ctx.stroke();
    ctx.fillStyle = ink;
    values.forEach(function (v, i) {
      ctx.beginPath();
      ctx.arc(x(i), y(v), 3, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.fillStyle = muted;
    ctx.font = "11px sans-serif";
    ctx.fillText(num(max, 0), 4, 12);
    ctx.fillText(num(min, 0), 4, height - 4);
  }

  function render(data) {
    var meta = data.meta || {};
    document.getElementById("headline").textContent = meta.headline || "비중 없음";
    document.getElementById("summary").textContent = meta.summary || "";
    document.getElementById("upd").textContent = meta.generated_at ? meta.generated_at.replace("T", " ") : "";
    var badge = document.getElementById("fresh");
    badge.textContent = meta.stance || "";
    badge.className = "badge" + (meta.stance === "관망" ? " stale" : "");
    document.getElementById("stanceNote").textContent =
      "기준일 " + (meta.asof || "—") + " · 주문 모드 " + (meta.mode || "paper") +
      " · 예상 변동성 " + pct(meta.port_vol, 1) + " / 한도 " + pct(meta.target_vol, 0);
    renderFact(data);

  function renderFact(data) {
    var sheet = data.factsheet;
    var host = document.getElementById("factBooks");
    if (!sheet || !host) return;
    var asof = document.getElementById("factAsOf");
    if (asof) {
      asof.textContent = sheet.n_months
        ? (sheet.sample_start + " ~ " + sheet.sample_end + " · 모의 " + sheet.n_months + "개월")
        : "";
    }
    host.innerHTML = "";
    [
      ["mix", "구성 100%"],
      ["order", "주문 장부(현금 포함)"]
    ].forEach(function (pair) {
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

    var perf = document.getElementById("factPerf");
    perf.innerHTML = "";
    var head = el("tr");
    ["기간", "구성 누적", "구성 연환산", "주문 누적", "주문 연환산"].forEach(function (name) {
      head.appendChild(el("th", null, name));
    });
    var thead = el("thead");
    thead.appendChild(head);
    perf.appendChild(thead);
    var body = el("tbody");
    (sheet.periods || []).forEach(function (row) {
      var tr = el("tr");
      [row.label, pct(row.mix, 1), pct(row.mix_ann, 1), pct(row.order, 1), pct(row.order_ann, 1)].forEach(function (value) {
        tr.appendChild(el("td", null, value));
      });
      body.appendChild(tr);
    });
    perf.appendChild(body);

    var risk = document.getElementById("factRisk");
    risk.innerHTML = "";
    var rh = el("tr");
    ["지표", "구성", "주문 장부"].forEach(function (name) { rh.appendChild(el("th", null, name)); });
    var rhead = el("thead");
    rhead.appendChild(rh);
    risk.appendChild(rhead);
    var mixH = ((sheet.books || {}).mix || {}).hist || {};
    var ordH = ((sheet.books || {}).order || {}).hist || {};
    function num2(value) { return value == null ? "—" : Number(value).toFixed(2); }
    var rows = [
      ["샤프지수 (무위험 0%)", num2(mixH.sharpe), num2(ordH.sharpe)],
      ["소르티노", num2(mixH.sortino), num2(ordH.sortino)],
      ["칼마 (연수익/낙폭)", num2(mixH.calmar), num2(ordH.calmar)],
      ["최대낙폭", pct(mixH.maxdd, 1), pct(ordH.maxdd, 1)],
      ["낙폭 구간", (mixH.maxdd_from || "—") + " → " + (mixH.maxdd_to || "—"), (ordH.maxdd_from || "—") + " → " + (ordH.maxdd_to || "—")],
      ["최고 월", pct(mixH.best, 1) + " (" + (mixH.best_month || "—") + ")", pct(ordH.best, 1) + " (" + (ordH.best_month || "—") + ")"],
      ["최저 월", pct(mixH.worst, 1) + " (" + (mixH.worst_month || "—") + ")", pct(ordH.worst, 1) + " (" + (ordH.worst_month || "—") + ")"],
      ["월간 플러스 비율", pct(mixH.win_rate, 0, false), pct(ordH.win_rate, 0, false)],
      ["베타 (주식 3종 동일가중)", num2(mixH.beta), num2(ordH.beta)]
    ];
    var rbody = el("tbody");
    rows.forEach(function (row) {
      var tr = el("tr");
      row.forEach(function (value) { tr.appendChild(el("td", null, value)); });
      rbody.appendChild(tr);
    });
    risk.appendChild(rbody);
    var note = document.getElementById("factNote");
    if (note) {
      note.textContent = "전망 기대수익은 각 사이트 6·12개월 전망을 연율로 바꿔 오늘 비중에 곱한 값입니다. 깎은 기대수익은 표본외 성적으로 줄인 값입니다. 모의 수치는 오늘 비중을 " +
        (sheet.sample_start || "") + " 이후에 고정한 결과이며 실제 운용 실적이 아닙니다. 바스켓은 생존편향이 있습니다. 샤프·소르티노의 무위험수익률은 0%입니다. 베타 기준은 " +
        (sheet.benchmark || "") + "입니다. 총보수는 없고, 리밸런스할 때 바뀐 명목의 0.04%를 비용으로 둡니다. 위험등급 경계는 국내 펀드 변동성 구간과 같습니다.";
    }
  }

  var ledger = data.ledger || {};
    var days = ledger.days || [];
    var last = days.length ? days[days.length - 1] : null;
    var dayCls = last && last.pnl < 0 ? "down" : "up";
    var kpis = document.getElementById("kpis");
    kpis.innerHTML = "";
    kpis.appendChild(kpi("종이 평가", num(ledger.equity, 2) + " USDT", "시작 " + num(ledger.start_equity, 0), ""));
    kpis.appendChild(kpi("누적", pct(last ? last.cum : 0, 2), last ? ("오늘 " + pct(last.ret, 2)) : "첫 기록", dayCls));
    kpis.appendChild(kpi("총노출", pct(meta.gross, 1), "순비중 " + pct(meta.net, 1), ""));
    kpis.appendChild(kpi("깎은 기대", pct(meta.port_mu, 2), "연율, 수수료 전", meta.port_mu < 0 ? "down" : ""));

    var host = document.getElementById("weights");
    host.innerHTML = "";
    var sleeves = data.sleeves || [];
    var maxAbs = 0.25;
    sleeves.forEach(function (card) {
      maxAbs = Math.max(maxAbs, Math.abs(card.weight || 0), Math.abs(card.naive_weight || 0));
    });
    sleeves.forEach(function (card) {
      var row = el("div", "row");
      row.appendChild(el("div", null, card.code));
      var track = el("div", "track");
      track.appendChild(el("div", "axis"));
      function place(cls, weight) {
        var bar = el("div", cls);
        var half = 50;
        var width = Math.min(50, Math.abs(weight) / maxAbs * half);
        if (weight >= 0) {
          bar.style.left = "50%";
          bar.style.width = width + "%";
        } else {
          bar.style.left = (50 - width) + "%";
          bar.style.width = width + "%";
        }
        track.appendChild(bar);
      }
      place("ghost", card.naive_weight || 0);
      place("bar", card.weight || 0);
      row.appendChild(track);
      row.appendChild(el("b", null, pct(card.weight, 1)));
      host.appendChild(row);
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
        ["마크/ETF", card.basis == null ? "—" : pct(card.basis, 2)]
      ].forEach(function (pair) {
        var cell = el("div");
        cell.appendChild(el("div", "k", pair[0]));
        cell.appendChild(el("div", "v", pair[1]));
        metrics.appendChild(cell);
      });
      box.appendChild(metrics);
      var why = el("ul", "why");
      (card.notes || []).forEach(function (note) { why.appendChild(el("li", null, note)); });
      if (card.blocked) why.appendChild(el("li", null, card.blocked));
      box.appendChild(why);
      cards.appendChild(box);
    });

    document.getElementById("eqNote").textContent =
      "시작 " + num(ledger.start_equity, 0) + " USDT · 체결은 마크 가격, 왕복이 아닌 변동 명목에 4bp";
    drawEquity(days);

    var table = document.getElementById("days");
    table.innerHTML = "";
    var head = el("thead");
    var hr = el("tr");
    ["날짜", "평가", "일손익", "수수료", "스탠스"].concat(ORDER).forEach(function (name) {
      hr.appendChild(el("th", null, name));
    });
    head.appendChild(hr);
    table.appendChild(head);
    var body = el("tbody");
    days.slice().reverse().forEach(function (day) {
      var tr = el("tr");
      tr.appendChild(el("td", null, day.date));
      tr.appendChild(el("td", null, num(day.equity, 2)));
      var pnl = el("td", day.pnl < 0 ? "down" : "up", pct(day.ret, 2));
      tr.appendChild(pnl);
      tr.appendChild(el("td", null, num(day.fee, 2)));
      tr.appendChild(el("td", null, day.stance || ""));
      ORDER.forEach(function (code) {
        var w = day.weights ? day.weights[code] : 0;
        tr.appendChild(el("td", null, pct(w, 1)));
      });
      body.appendChild(tr);
    });
    table.appendChild(body);

    var risk = data.risk || {};
    var riskNote = document.getElementById("riskNote");
    if (riskNote) {
      riskNote.textContent = risk.n_months
        ? (risk.sample_start + " ~ " + risk.sample_end + " · " + risk.n_months + "개월")
        : "표본 부족, 기본 상관을 사용";
    }
    var riskTbl = document.getElementById("riskTbl");
    if (riskTbl) {
      riskTbl.innerHTML = "";
      var head = el("tr");
      ["슬리브", "기간 수익", "사용 변동성", "위험균등", "분석 배수", "구성", "주문"].forEach(function (name) {
        head.appendChild(el("th", null, name));
      });
      var thead = el("thead");
      thead.appendChild(head);
      riskTbl.appendChild(thead);
      var body = el("tbody");
      sleeves.forEach(function (card) {
        var tr = el("tr");
        [card.code, pct(card.ann_return, 0), pct(card.sample_vol, 0, false), pct(card.base_weight, 0),
          card.multiplier == null ? "—" : Number(card.multiplier).toFixed(2),
          pct(card.mix_weight, 0), pct(card.weight, 1)].forEach(function (value) {
          tr.appendChild(el("td", null, value));
        });
        body.appendChild(tr);
      });
      riskTbl.appendChild(body);
    }
    var corrTbl = document.getElementById("corrTbl");
    if (corrTbl && risk.corr) {
      corrTbl.innerHTML = "";
      var codes = risk.codes || ORDER;
      var hr = el("tr");
      hr.appendChild(el("th", null, "상관"));
      codes.forEach(function (code) { hr.appendChild(el("th", null, code)); });
      var ch = el("thead");
      ch.appendChild(hr);
      corrTbl.appendChild(ch);
      var cb = el("tbody");
      codes.forEach(function (code, i) {
        var tr = el("tr");
        tr.appendChild(el("td", null, code));
        (risk.corr[i] || []).forEach(function (value) {
          tr.appendChild(el("td", null, Number(value).toFixed(2)));
        });
        cb.appendChild(tr);
      });
      corrTbl.appendChild(cb);
    }

    var rules = document.getElementById("rules");
    rules.innerHTML = "";
    (data.rules || []).forEach(function (rule) { rules.appendChild(el("li", null, rule)); });
  }

  var stored = localStorage.getItem("dream-etf-theme");
  if (stored) document.documentElement.setAttribute("data-theme", stored);
  document.getElementById("theme").addEventListener("click", function () {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("dream-etf-theme", next);
    if (window.__book) drawEquity((window.__book.ledger || {}).days || []);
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
    if (window.__book) drawEquity((window.__book.ledger || {}).days || []);
  });
})();
