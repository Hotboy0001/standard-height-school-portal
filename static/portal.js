(() => {
  "use strict";
  const updateFrame = frame => {
    const scroll = frame.querySelector(".table-scroll");
    if (scroll) frame.dataset.overflow = String(scroll.scrollWidth > scroll.clientWidth + 1);
  };
  const refreshFrames = () => document.querySelectorAll("[data-table-frame]").forEach(updateFrame);
  if ("ResizeObserver" in window) {
    const observer = new ResizeObserver(entries => entries.forEach(entry => updateFrame(entry.target)));
    document.querySelectorAll("[data-table-frame]").forEach(frame => observer.observe(frame));
  } else window.addEventListener("resize", refreshFrames);
  refreshFrames();
  const validate = input => {
    if (!input.matches("[data-gradebook] input[type=number]") || input.disabled) return;
    const value = input.valueAsNumber;
    input.setCustomValidity(input.value && (!Number.isFinite(value) || value < 0 ||
      value > Number(input.max) || !Number.isInteger(value * 2)) ? "Use whole or half marks within the limit." : "");
    input.setAttribute("aria-invalid", String(!input.validity.valid));
  };
  document.addEventListener("click", event => {
    if (event.target.closest("[data-print]")) window.print();
  });
  document.addEventListener("input", event => {
    const input = event.target;
    validate(input);
    const row = input.closest("[data-grade-row]");
    if (row) {
      row.dataset.dirty = "true";
      const status = row.querySelector("[data-row-status]");
      if (status) status.textContent = "Unsaved changes";
    }
  });
  document.addEventListener("keydown", event => {
    const input = event.target;
    if (!event.altKey || !input.matches("[data-gradebook] input[type=number]") ||
      !["ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(event.key)) return;
    const rows = Array.from(document.querySelectorAll("[data-grade-row]"));
    const row = input.closest("[data-grade-row]");
    const fields = Array.from(row.querySelectorAll("input[type=number]"));
    let r = rows.indexOf(row), c = fields.indexOf(input);
    if (event.key === "ArrowUp") r--;
    if (event.key === "ArrowDown") r++;
    if (event.key === "ArrowLeft") c--;
    if (event.key === "ArrowRight") c++;
    const next = rows[r]?.querySelectorAll("input[type=number]")[c];
    if (next && !next.disabled) { event.preventDefault(); next.focus(); next.select(); }
  });
  document.addEventListener("submit", async event => {
    const form = event.target;
    if (!form.matches("[data-mark-form]") || !window.fetch) return;
    event.preventDefault();
    const row = form.closest("[data-grade-row]");
    const inputs = Array.from(row.querySelectorAll("input[type=number]"));
    inputs.forEach(validate);
    if (inputs.some(input => !input.disabled && !input.reportValidity()) || !form.reportValidity()) return;
    const status = form.querySelector("[data-row-status]");
    const button = form.querySelector("button[type=submit]");
    const data = new FormData(form);
    button.disabled = true;
    status.textContent = "Saving…";
    try {
      const response = await fetch(form.action, {method:"POST", body:data, credentials:"same-origin",
        headers:{"X-Gradebook-Row":"1"}});
      if (!response.ok || response.redirected || !response.headers.has("X-Missing-Count")) throw new Error("save");
      const html = await response.text();
      const doc = new DOMParser().parseFromString("<table><tbody>" + html + "</tbody></table>", "text/html");
      const replacement = doc.getElementById(row.id);
      if (!replacement) throw new Error("row");
      row.replaceWith(document.importNode(replacement, true));
      const count = document.getElementById("missing-count");
      if (count) count.textContent = response.headers.get("X-Missing-Count");
      refreshFrames();
    } catch (_) {
      status.textContent = "Could not save. Your edits are still here. Try again.";
      button.disabled = false;
    }
  });
  document.addEventListener("htmx:beforeRequest", event => {
    const form = event.detail.elt?.closest("[data-roster-filter]");
    if (form) {
      const status = form.querySelector("[data-filter-status]");
      status.textContent = "Loading results…";
      status.classList.add("loading-hint-active");
    }
  });
  document.addEventListener("htmx:afterRequest", event => {
    const form = event.detail.elt?.closest("[data-roster-filter]");
    if (!form) return;
    const status = form.querySelector("[data-filter-status]");
    status.textContent = event.detail.successful ? "Results updated." : "Could not load results. Existing results are still shown.";
    status.classList.remove("loading-hint-active");
  });
  document.addEventListener("htmx:sendError", event => {
    const form = event.detail.elt?.closest("[data-roster-filter]");
    if (form) form.querySelector("[data-filter-status]").textContent = "Connection failed. Existing results are still shown.";
  });
  document.addEventListener("htmx:afterSwap", refreshFrames);
})();
