(() => {
  const panel = document.getElementById("assistant-panel");
  if (!panel) return;
  const thread = document.getElementById("assistant-thread");
  const form = document.getElementById("assistant-form");
  const input = document.getElementById("assistant-input");
  const launcher = document.querySelector(".assistant-launcher");
  const history = [];

  const message = (text, role, error = false) => {
    const node = document.createElement("div");
    node.className = `assistant-message assistant-${role}${error ? " assistant-error" : ""}`;
    node.textContent = text;
    thread.append(node);
    thread.scrollTop = thread.scrollHeight;
    return node;
  };
  const open = () => {
    panel.hidden = false;
    launcher?.setAttribute("aria-expanded", "true");
    document.dispatchEvent(new CustomEvent("warehouse:assistant-open", { detail: { panel } }));
    input.focus();
  };
  const close = () => {
    document.dispatchEvent(new CustomEvent("warehouse:assistant-close", { detail: { panel } }));
    if (!window.gsap) panel.hidden = true;
    launcher?.setAttribute("aria-expanded", "false");
    launcher?.focus();
  };

  document.querySelectorAll("[data-assistant-toggle]").forEach(button => button.addEventListener("click", () => {
    if (panel.hidden) open(); else close();
  }));
  panel.querySelector("[data-assistant-close]")?.addEventListener("click", close);
  document.addEventListener("keydown", event => { if (event.key === "Escape" && !panel.hidden) close(); });
  panel.querySelectorAll("[data-assistant-prompt]").forEach(button => button.addEventListener("click", () => {
    input.value = button.dataset.assistantPrompt;
    input.focus();
  }));

  form.addEventListener("submit", async event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;
    const data = new URLSearchParams(new FormData(form));
    data.set("message", question);
    history.push({ role: "user", content: question });
    data.set("history", JSON.stringify(history.slice(0, -1).slice(-8)));
    const submit = form.querySelector("button[type=submit]");
    message(question, "user");
    input.value = "";
    input.disabled = true;
    submit.disabled = true;
    submit.textContent = "Thinking...";
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: {
          "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
          "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value,
          "X-Requested-With": "XMLHttpRequest",
        },
        body: data,
        credentials: "same-origin",
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "The assistant could not answer right now.");
      message(result.answer, "bot");
      history.push({ role: "assistant", content: result.answer });
      if (history.length > 8) history.splice(0, history.length - 8);
    } catch (error) {
      message(error.message || "The assistant is unavailable. Please try again.", "bot", true);
    } finally {
      input.disabled = false;
      submit.disabled = false;
      submit.textContent = "Ask";
      input.focus();
    }
  });
})();
