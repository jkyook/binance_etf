/**
 * dream-etf 사이트 Q&A (구조·분석·전망·일반 질문).
 * 우선순위: Gemini(무료) → Groq(무료) → Pollinations(키 없음) → 로컬 검색 답변
 *
 * Vercel env (권장):
 *   GEMINI_API_KEY 또는 GOOGLE_GENERATIVE_AI_API_KEY
 *   GROQ_API_KEY
 */
const fs = require("fs");
const path = require("path");

const SYSTEM = [
  "당신은 dream-etf 공개 모니터의 AI 도우미입니다.",
  "한국어로 명확하고 친절하게 답하세요. 질문 주제를 제한하지 마세요.",
  "사이트 구조뿐 아니라 상품 분석·전망·국면·비중 근거·성과·규칙·비교·일반 투자 개념 질문에도 답하세요.",
  "제공된 [사이트 컨텍스트]를 우선 근거로 쓰고, 없으면 일반 지식으로 보완하되 추측이면 그렇다고 밝히세요.",
  "투자 권유·수익 보장은 하지 말고, 필요하면 위험이 있음을 한 줄로만 덧붙이세요.",
  "계좌 비밀번호·비밀키·주문 대행 요청만은 거절하세요.",
].join(" ");

function readJson(relParts) {
  const bases = [process.cwd(), path.join(__dirname, ".."), __dirname];
  for (let i = 0; i < bases.length; i++) {
    const file = path.join.apply(null, [bases[i]].concat(relParts));
    try {
      if (fs.existsSync(file)) {
        return JSON.parse(fs.readFileSync(file, "utf8"));
      }
    } catch (_) {}
  }
  return null;
}

async function loadJson(relUrl) {
  const localParts = relUrl.replace(/^\//, "").split("/");
  const local = readJson(localParts);
  if (local) return local;
  const hosts = [];
  if (process.env.VERCEL_URL) hosts.push("https://" + process.env.VERCEL_URL);
  hosts.push("https://dream-etf.vercel.app");
  for (let i = 0; i < hosts.length; i++) {
    try {
      const res = await fetch(hosts[i] + "/" + localParts.join("/"), {
        headers: { Accept: "application/json" },
      });
      if (res.ok) return await res.json();
    } catch (_) {}
  }
  return null;
}

function clip(text, limit) {
  const s = String(text || "")
    .replace(/\s+/g, " ")
    .trim();
  if (!s) return "";
  if (s.length <= limit) return s;
  return s.slice(0, limit - 1) + "…";
}

function pct(v, digits) {
  if (v == null || !isFinite(Number(v))) return "—";
  return (Number(v) * 100).toFixed(digits == null ? 1 : digits) + "%";
}

function buildContext(book, research) {
  if (!book) return "장부 데이터를 아직 읽지 못했습니다.";
  const meta = book.meta || {};
  const live = book.live_book || {};
  const pnl = live.pnl || {};
  const review = book.review || {};
  const sleeves = book.sleeves || [];
  const rules = book.rules || [];

  const sleeveBlocks = sleeves.map(function (s) {
    const bits = [
      "## " + (s.code || "") + " " + (s.name || ""),
      "비중 " + pct(s.weight) +
        " (위험균등 " + pct(s.base_weight, 0) +
        ", 목표 " + pct(s.mix_weight, 0) + ")",
      "국면: " + (s.regime || "—"),
      "한줄: " + (s.headline || "—"),
      "요약: " + clip(s.summary, 420),
      "기대: 6개월 " + pct(s.exp6) +
        ", 12개월 " + pct(s.exp12) +
        ", 펀딩차감후 " + pct(s.net_raw) +
        ", 변동성 " + pct(s.vol, 0),
      "조정배수: 전망 " +
        (s.tilt != null ? Number(s.tilt).toFixed(2) : "—") +
        " × 펀딩 " +
        (s.carry != null ? Number(s.carry).toFixed(2) : "—") +
        " = " +
        (s.multiplier != null ? Number(s.multiplier).toFixed(2) : "—"),
    ];
    if (s.blocked) bits.push("차단: " + clip(s.blocked, 180));
    const notes = (s.notes || []).slice(0, 4).map(clip.bind(null, 160)).filter(Boolean);
    if (notes.length) bits.push("메모: " + notes.join(" / "));
    if (s.review) bits.push("검토: " + clip(typeof s.review === "string" ? s.review : JSON.stringify(s.review), 220));
    return bits.join("\n");
  });

  const pos = (live.positions || [])
    .filter(function (p) {
      return p.held;
    })
    .map(function (p) {
      return (
        (p.code || "") +
        " " +
        pct(p.weight) +
        (p.upnl != null ? " 손익 " + Number(p.upnl).toFixed(2) + "USDT" : "")
      );
    })
    .join(", ");

  const fills = (live.fills || [])
    .slice(0, 8)
    .map(function (f) {
      return (
        (f.time || "") +
        " " +
        (f.code || "") +
        " " +
        (f.side || "") +
        " " +
        (f.quote != null ? Number(f.quote).toFixed(2) + "USDT" : "") +
        (f.why ? " | " + clip(f.why, 120) : "")
      );
    })
    .join("\n");

  const researchText = research
    ? clip(
        typeof research === "string"
          ? research
          : JSON.stringify(research, null, 0),
        2500
      )
    : "";

  return [
    "# 포트폴리오 메타",
    "갱신: " + (meta.generated_at || meta.asof || "—"),
    "스탠스: " + (meta.stance || "—"),
    "한줄: " + (meta.headline || "—"),
    "요약: " + clip(meta.summary, 700),
    "목표 총노출: " + pct(meta.gross) +
      ", 기대수익(연): " + pct(meta.port_mu) +
      ", 변동성(연): " + pct(meta.port_vol, 0),
    "",
    "# 독립 검토",
    "검토 한줄: " + (review.headline || "—"),
    "검토 요약: " + clip(review.summary, 500),
    "비중 메모: " + clip(review.weight_note, 300),
    "추적 판정: " + clip(review.track_verdict, 240),
    "포트 리스크: " + clip(
      Array.isArray(review.portfolio_risks)
        ? review.portfolio_risks.join(" / ")
        : review.portfolio_risks,
      300
    ),
    "주시: " + clip(
      Array.isArray(review.watch) ? review.watch.join(" / ") : review.watch,
      240
    ),
    "",
    "# 실계좌",
    "수익률: " + pct(pnl.ret_base, 2),
    "순손익 USDT: " + (pnl.net_usdt != null ? String(pnl.net_usdt) : "—"),
    "보유: " + (pos || "없음"),
    "최근 체결:",
    fills || "없음",
    "",
    "# 상품별 분석",
    sleeveBlocks.join("\n\n") || "없음",
    "",
    "# 운영 규칙",
    rules
      .map(function (r, i) {
        return i + 1 + ". " + clip(r, 220);
      })
      .join("\n") || "없음",
    "",
    "# 참고 research",
    researchText || "없음",
    "",
    "운영 메모: 아침 전망 검증, 오후 비중·주문, 매시 손익 공개. 바이낸스 선물.",
  ].join("\n");
}

function localAnswer(question, context) {
  const q = String(question || "");
  const ql = q.toLowerCase();
  const blocks = String(context || "").split(/\n## /);
  const hits = [];

  const codeMatch = ql.match(/\b(dram|arty|xbi|xle|xau|btc|tmf)\b/);
  if (codeMatch) {
    const code = codeMatch[1].toUpperCase();
    blocks.forEach(function (b) {
      if (b.indexOf(code) === 0 || b.indexOf(code + " ") === 0) {
        hits.push("## " + clip(b, 900));
      }
    });
  }

  // 키워드로 컨텍스트 조각 검색
  const keys = q
    .replace(/[^\w가-힣\s]/g, " ")
    .split(/\s+/)
    .filter(function (w) {
      return w.length >= 2;
    })
    .slice(0, 8);
  if (!hits.length && keys.length) {
    const lines = String(context || "").split("\n");
    lines.forEach(function (line) {
      const low = line.toLowerCase();
      let score = 0;
      keys.forEach(function (k) {
        if (low.indexOf(k.toLowerCase()) >= 0) score += 1;
      });
      if (score >= 1 && line.length > 20) hits.push(line);
    });
  }

  if (hits.length) {
    return (
      "관련 장부·분석 내용입니다.\n\n" +
      hits.slice(0, 6).join("\n\n") +
      "\n\n더 구체적으로 물어보시면 이어서 풀어 드리겠습니다."
    );
  }

  // 메타 요약 폴백
  const metaBits = String(context || "")
    .split("\n")
    .filter(function (l) {
      return (
        l.indexOf("한줄:") === 0 ||
        l.indexOf("요약:") === 0 ||
        l.indexOf("검토 한줄:") === 0 ||
        l.indexOf("검토 요약:") === 0
      );
    })
    .slice(0, 4);
  return (
    (metaBits.join("\n") || "공개 장부 요약을 찾지 못했습니다.") +
    "\n\n상품명(DRAM·ARTY 등), 비중, 전망, 성과, 규칙 어떤 것이든 이어서 물어보세요."
  );
}

async function callGemini(messages, key) {
  const model = "gemini-2.0-flash";
  const url =
    "https://generativelanguage.googleapis.com/v1beta/models/" +
    model +
    ":generateContent?key=" +
    encodeURIComponent(key);
  const systemText =
    messages[0] && messages[0].role === "system" ? messages[0].content : SYSTEM;
  const contents = messages
    .filter(function (m) {
      return m.role !== "system";
    })
    .map(function (m) {
      return {
        role: m.role === "assistant" ? "model" : "user",
        parts: [{ text: m.content }],
      };
    });
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      systemInstruction: { parts: [{ text: systemText }] },
      contents: contents,
      generationConfig: { temperature: 0.4, maxOutputTokens: 1400 },
    }),
  });
  if (!res.ok) throw new Error("gemini " + res.status);
  const data = await res.json();
  const parts = (((data.candidates || [])[0] || {}).content || {}).parts || [];
  return parts
    .map(function (p) {
      return p.text || "";
    })
    .join("")
    .trim();
}

async function callGroq(messages, key) {
  const res = await fetch("https://api.groq.com/openai/v1/chat/completions", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + key,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      model: "llama-3.1-8b-instant",
      temperature: 0.4,
      max_tokens: 1400,
      messages: messages,
    }),
  });
  if (!res.ok) throw new Error("groq " + res.status);
  const data = await res.json();
  return (((data.choices || [])[0] || {}).message || {}).content || "";
}

async function callPollinations(messages) {
  const res = await fetch("https://text.pollinations.ai/openai", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      model: "openai",
      messages: messages,
      temperature: 0.4,
    }),
  });
  if (!res.ok) throw new Error("pollinations " + res.status);
  const data = await res.json();
  const text = (((data.choices || [])[0] || {}).message || {}).content;
  if (!text) throw new Error("pollinations empty");
  return String(text).trim();
}

function parseBody(req) {
  return new Promise(function (resolve, reject) {
    if (req.body && typeof req.body === "object") {
      resolve(req.body);
      return;
    }
    let raw = "";
    req.on("data", function (chunk) {
      raw += chunk;
      if (raw.length > 40000) reject(new Error("too large"));
    });
    req.on("end", function () {
      try {
        resolve(raw ? JSON.parse(raw) : {});
      } catch (err) {
        reject(err);
      }
    });
  });
}

module.exports = async function handler(req, res) {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  if (req.method === "OPTIONS") {
    res.statusCode = 204;
    res.end();
    return;
  }
  if (req.method !== "POST") {
    res.statusCode = 405;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.end(JSON.stringify({ error: "POST only" }));
    return;
  }

  try {
    const body = await parseBody(req);
    const question = String(body.message || body.question || "").trim();
    const history = Array.isArray(body.history) ? body.history.slice(-10) : [];
    if (!question) {
      res.statusCode = 400;
      res.setHeader("Content-Type", "application/json; charset=utf-8");
      res.end(JSON.stringify({ error: "message required" }));
      return;
    }
    if (question.length > 2000) {
      res.statusCode = 400;
      res.setHeader("Content-Type", "application/json; charset=utf-8");
      res.end(JSON.stringify({ error: "message too long" }));
      return;
    }

    const book = await loadJson("/data/latest.json");
    const research = await loadJson("/research.json");
    const context = buildContext(book, research);
    const contextFull = clip(context, 12000);
    const contextShort = clip(context, 4500);

    function buildMessages(ctxLimit) {
      const msgs = [
        {
          role: "system",
          content: SYSTEM + "\n\n[사이트 컨텍스트]\n" + clip(context, ctxLimit),
        },
      ];
      history.forEach(function (h) {
        if (!h || !h.role || !h.content) return;
        if (h.role !== "user" && h.role !== "assistant") return;
        msgs.push({
          role: h.role,
          content: String(h.content).slice(0, 1500),
        });
      });
      msgs.push({
        role: "user",
        content:
          "공개 장부·분석 컨텍스트를 근거로 질문에 답하세요. 주제 제한 없이 필요한 설명을 하세요.\n\n" +
          clip(context, Math.min(ctxLimit, 3500)) +
          "\n\n[질문]\n" +
          question,
      });
      return msgs;
    }

    const gemini =
      process.env.GEMINI_API_KEY ||
      process.env.GOOGLE_GENERATIVE_AI_API_KEY ||
      "";
    const groq = process.env.GROQ_API_KEY || "";

    let answer = "";
    let provider = "local";
    const errors = [];

    if (gemini) {
      try {
        answer = await callGemini(buildMessages(10000), gemini);
        provider = "gemini";
      } catch (err) {
        errors.push(String(err && err.message ? err.message : err));
      }
    }
    if (!answer && groq) {
      try {
        answer = await callGroq(buildMessages(8000), groq);
        provider = "groq";
      } catch (err) {
        errors.push(String(err && err.message ? err.message : err));
      }
    }
    if (!answer) {
      try {
        answer = await callPollinations(buildMessages(3500));
        provider = "pollinations";
      } catch (err) {
        errors.push(String(err && err.message ? err.message : err));
      }
    }
    if (!answer) {
      answer = localAnswer(question, contextFull || contextShort);
      provider = "local";
    }

    res.statusCode = 200;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.setHeader("Cache-Control", "no-store");
    res.end(
      JSON.stringify({
        answer: answer,
        provider: provider,
        debug: errors.length ? errors.slice(0, 3) : undefined,
      })
    );
  } catch (err) {
    res.statusCode = 500;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.end(
      JSON.stringify({
        error: "chat failed",
        detail: String(err && err.message ? err.message : err),
      })
    );
  }
};
