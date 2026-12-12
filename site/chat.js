(function () {
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function mount() {
    if (document.getElementById("dreamChat")) return;

    var root = el("div", "dream-chat");
    root.id = "dreamChat";

    var panel = el("div", "dream-chat-panel");
    panel.hidden = true;
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "dream-etf 도우미");

    var head = el("div", "dream-chat-head");
    head.appendChild(el("strong", null, "dream-etf 도우미"));
    head.appendChild(el("span", "muted", "사이트 안내"));
    var close = el("button", "dream-chat-x", "×");
    close.type = "button";
    close.setAttribute("aria-label", "닫기");
    head.appendChild(close);

    var log = el("div", "dream-chat-log");
    log.setAttribute("aria-live", "polite");

    var form = document.createElement("form");
    form.className = "dream-chat-form";
    var input = document.createElement("input");
    input.type = "text";
    input.name = "q";
    input.autocomplete = "off";
    input.maxLength = 800;
    input.placeholder = "예: DRAM 전망은? / 왜 XLE를 담았나?";
    input.setAttribute("aria-label", "질문 입력");
    var send = document.createElement("button");
    send.type = "submit";
    send.textContent = "보내기";
    form.appendChild(input);
    form.appendChild(send);

    panel.appendChild(head);
    panel.appendChild(log);
    panel.appendChild(form);

    var fab = document.createElement("button");
    fab.type = "button";
    fab.className = "dream-chat-fab";
    fab.setAttribute("aria-expanded", "false");
    fab.setAttribute("aria-controls", "dreamChatPanel");
    fab.innerHTML = "<span>AI</span><em>물어보기</em>";
    panel.id = "dreamChatPanel";

    root.appendChild(panel);
    root.appendChild(fab);
    document.body.appendChild(root);

    var history = [];
    var busy = false;

    function addBubble(role, text) {
      var row = el("div", "dream-chat-bubble " + role);
      row.textContent = text;
      log.appendChild(row);
      log.scrollTop = log.scrollHeight;
      return row;
    }

    addBubble(
      "bot",
      "안녕하세요. 사이트 구조뿐 아니라 상품 분석·전망·비중 근거·성과까지 물어보세요. 예: 「DRAM 전망」, 「왜 TMF를 안 담았나」, 「오늘 손익」."
    );

    function setOpen(open) {
      panel.hidden = !open;
      fab.setAttribute("aria-expanded", open ? "true" : "false");
      fab.classList.toggle("open", open);
      if (open) setTimeout(function () { input.focus(); }, 50);
    }

    fab.addEventListener("click", function () {
      setOpen(panel.hidden);
    });
    close.addEventListener("click", function () {
      setOpen(false);
    });

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (busy) return;
      var question = String(input.value || "").trim();
      if (!question) return;
      input.value = "";
      addBubble("user", question);
      history.push({ role: "user", content: question });
      busy = true;
      send.disabled = true;
      var thinking = addBubble("bot", "생각 중…");
      thinking.classList.add("pending");

      fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question, history: history.slice(0, -1) }),
      })
        .then(function (res) {
          return res.json().then(function (data) {
            if (!res.ok) throw new Error((data && data.error) || "요청 실패");
            return data;
          });
        })
        .then(function (data) {
          var answer = String((data && data.answer) || "").trim() || "답변을 만들지 못했습니다.";
          thinking.classList.remove("pending");
          thinking.textContent = answer;
          history.push({ role: "assistant", content: answer });
          if (history.length > 12) history = history.slice(-12);
        })
        .catch(function (err) {
          thinking.classList.remove("pending");
          thinking.textContent =
            "지금은 연결에 문제가 있습니다. 잠시 후 다시 시도해 주세요. (" +
            String(err && err.message ? err.message : err) +
            ")";
        })
        .finally(function () {
          busy = false;
          send.disabled = false;
          log.scrollTop = log.scrollHeight;
        });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
