(() => {
  const root = document.querySelector("[data-app]");
  if (!root) return;
  const staticMode = root.dataset.mode === "static";

  document.body.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const investigate = target.closest("[data-investigate]");
    if (investigate instanceof HTMLButtonElement) {
      if (staticMode) {
        loadPanel(investigate, "investigate", "/partials/alerts/");
      } else {
        streamInvestigation(investigate);
      }
      return;
    }
    const recap = target.closest("[data-recap]");
    if (recap instanceof HTMLButtonElement) {
      loadPanel(recap, "recap", "/partials/alerts/");
      return;
    }
    const button = target.closest("[data-explain]");
    if (!(button instanceof HTMLButtonElement)) return;
    const id = button.getAttribute("data-explain");
    const panel = document.getElementById(`explain-${id}`);
    if (!panel) return;
    if (staticMode || panel.dataset.loaded === "1") {
      panel.hidden = !panel.hidden;
      button.setAttribute("aria-expanded", String(!panel.hidden));
      return;
    }
    button.disabled = true;
    fetch(`/partials/alerts/${id}/explain`, { method: "POST" })
      .then((response) => {
        if (!response.ok) throw new Error(String(response.status));
        return response.text();
      })
      .then((html) => {
        panel.innerHTML = html;
        panel.hidden = false;
        panel.dataset.loaded = "1";
        button.setAttribute("aria-expanded", "true");
      })
      .catch(() => {
        panel.hidden = false;
        panel.innerHTML = "<p class=\"notice\">The explanation could not be loaded.</p>";
      })
      .finally(() => {
        button.disabled = false;
      });
  });

  const form = document.querySelector("[data-chat-form]");
  if (form instanceof HTMLFormElement) {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const input = form.querySelector("input[name=message]");
      const log = document.querySelector("[data-chat-log]");
      if (!(input instanceof HTMLInputElement) || !(log instanceof HTMLElement)) return;
      const question = input.value.trim();
      if (!question) return;
      appendBubble(log, "you", question);
      input.value = "";
      if (staticMode) {
        appendBubble(log, "copilot", staticReply(question));
        return;
      }
      const bubble = appendBubble(log, "copilot", "");
      const body = new FormData();
      body.set("message", question);
      fetch("/api/chat/stream", { method: "POST", body })
        .then((response) => {
          if (!response.ok || !response.body) throw new Error(String(response.status));
          return readSse(response.body, (chunk) => {
            bubble.textContent += chunk;
            log.scrollTop = log.scrollHeight;
          });
        })
        .catch(() => {
          bubble.textContent = bubble.textContent || "The answer could not be loaded.";
        });
    });
  }

  if (!staticMode) {
    window.setInterval(() => {
      if (document.querySelector(".explain:not([hidden])")) return;
      replace("#status", "/partials/status");
      replace("#alerts-list", "/partials/alerts");
    }, 15000);
  }

  function streamInvestigation(button) {
    const id = button.getAttribute("data-investigate");
    const panel = document.getElementById("explain-" + id);
    if (!panel) return;
    panel.hidden = false;
    panel.innerHTML = "<p class=\"stream\"></p>";
    const stream = panel.querySelector(".stream");
    button.disabled = true;
    fetch("/api/alerts/" + id + "/investigate/stream", { method: "POST" })
      .then((response) => {
        if (!response.ok || !response.body) throw new Error(String(response.status));
        return readSse(response.body, (chunk, eventName) => {
          if (eventName === "runbook") {
            panel.innerHTML = renderRunbook(chunk);
            return;
          }
          if (stream) stream.textContent += chunk;
        });
      })
      .catch(() => {
        panel.innerHTML = "<p class=\"notice\">The investigation could not be streamed.</p>";
      })
      .finally(() => {
        button.disabled = false;
      });
  }

  function renderRunbook(raw) {
    let book;
    try {
      book = JSON.parse(raw);
    } catch (_error) {
      return "<p class=\"notice\">The runbook was not valid JSON.</p>";
    }
    const steps = (book.steps || []).map((step, index) => {
      const gate = step.needs_approval
        ? "<p class=\"notice\">This would change the system. It is not run automatically.</p>"
        : "";
      const command = step.command ? "<p class=\"meta\">" + escapeText(step.command) + "</p>" : "";
      return "<article class=\"step\"><h4>" + (index + 1) + ". " + escapeText(step.title) +
        "</h4><p>" + escapeText(step.detail) + "</p>" + command + gate + "</article>";
    }).join("");
    return "<div class=\"runbook\"><p class=\"risk risk-" + escapeText(book.risk) + "\">risk " +
      escapeText(book.risk) + " · " + escapeText(book.source) + "</p><p>" +
      escapeText(book.summary) + "</p>" + steps + "</div>";
  }

  function escapeText(value) {
    return String(value || "").replace(/[&<>"]/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;"
    }[char]));
  }

  async function readSse(body, onData) {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const next = await reader.read();
      if (next.done) break;
      buffer += decoder.decode(next.value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";
      for (const block of blocks) {
        let eventName = "message";
        const data = [];
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        }
        if (data.length) onData(data.join("\n"), eventName);
      }
    }
  }

  function loadPanel(button, kind, prefix) {
    const id = button.getAttribute("data-" + kind);
    const panel = document.getElementById("explain-" + id);
    if (!panel) return;
    button.disabled = true;
    fetch(prefix + id + "/" + kind, { method: "POST" })
      .then((response) => {
        if (!response.ok) throw new Error(String(response.status));
        return response.text();
      })
      .then((html) => {
        panel.innerHTML = html;
        panel.hidden = false;
      })
      .catch(() => {
        panel.hidden = false;
        panel.innerHTML = "<p class=\"notice\">That request did not complete.</p>";
      })
      .finally(() => {
        button.disabled = false;
      });
  }

  function replace(selector, url) {
    const node = document.querySelector(selector);
    if (!node) return;
    fetch(url)
      .then((response) => (response.ok ? response.text() : Promise.reject()))
      .then((html) => {
        node.innerHTML = html;
      })
      .catch(() => {});
  }

  function appendBubble(log, role, text) {
    const bubble = document.createElement("div");
    bubble.className = `bubble ${role}`;
    bubble.textContent = text;
    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }

  function staticReply(question) {
    const node = document.getElementById("static-replies");
    let replies = {};
    if (node && node.textContent) {
      try {
        replies = JSON.parse(node.textContent);
      } catch (_error) {
        replies = {};
      }
    }
    const lowered = question.toLowerCase();
    if (/node|homebridge|plugin|ffmpeg|rollback/.test(lowered)) return replies.node || replies.default;
    if (/pi-?hole|gravity|block|ad/.test(lowered)) return replies.pihole || replies.default;
    if (/tailscale|peer|phone|vpn|tailnet/.test(lowered)) return replies.tailscale || replies.default;
    if (/temp|hot|throttl|cpu|memory|disk/.test(lowered)) return replies.temp || replies.default;
    return replies.default || "This static preview has no live snapshot.";
  }
})();
