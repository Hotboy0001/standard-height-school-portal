"use strict";

function watchScroll(area) {
  area.setAttribute("data-watched", "");
  const update = () => {
    const edge = area.scrollWidth - area.clientWidth;
    area.toggleAttribute("data-overflow-left", area.scrollLeft > 1);
    area.parentElement.toggleAttribute("data-overflow-right", edge - area.scrollLeft > 1);
  };
  area.addEventListener("scroll", update, { passive: true });
  const observer = new ResizeObserver(update);
  observer.observe(area);
  const table = area.querySelector("table");
  if (table) observer.observe(table);
  update();
}

document.querySelectorAll("[data-scroll]").forEach(watchScroll);

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-print]")) window.print();
});

function validateScore(field) {
  const hint = field.closest("td").querySelector("[data-score-hint]");
  const validity = field.validity;
  let message = "";
  if (validity.badInput) message = "Enter a number or leave blank.";
  else if (validity.rangeUnderflow || validity.rangeOverflow) message = "Enter 0 to " + field.max + ".";
  else if (validity.stepMismatch) message = "Use a whole or half mark.";
  hint.textContent = message;
  if (message) field.setAttribute("aria-invalid", "true");
  else if (!field.closest("td").querySelector(".errorlist")) field.removeAttribute("aria-invalid");
}

document.addEventListener("input", (event) => {
  if (event.target.matches("[data-score]")) validateScore(event.target);
});

document.addEventListener("keydown", (event) => {
  const field = event.target;
  if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !field.matches("[data-score]")) return;
  const matchingArrow = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"];
  if (!matchingArrow.includes(event.key)) return;
  const row = field.closest("[data-grade-row]");
  const fields = Array.from(row.querySelectorAll("[data-score]"));
  const index = fields.indexOf(field);
  let next;
  if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    const sibling = event.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
    next = sibling?.querySelectorAll("[data-score]")[index];
  } else {
    const direction = event.key === "ArrowLeft" ? -1 : 1;
    for (let i = index + direction; fields[i]; i += direction) {
      if (!fields[i].disabled) {
        next = fields[i];
        break;
      }
    }
  }
  if (next && !next.disabled) {
    event.preventDefault();
    next.focus();
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.matches("[data-save-grade]")) return;
  event.preventDefault();
  const row = form.closest("[data-grade-row]");
  if (row.getAttribute("aria-busy") === "true") return;
  const button = form.querySelector("button");
  const status = document.querySelector("[data-gradebook-status]");
  const values = new FormData(form);
  const fields = Array.from(row.querySelectorAll("input:not([type=hidden])"));
  const editable = fields.filter((field) => !field.readOnly);
  const name = row.querySelector("th").firstElementChild.textContent.trim();
  editable.forEach((field) => { field.readOnly = true; });
  row.setAttribute("aria-busy", "true");
  button.textContent = "Saving…";
  status.textContent = "Saving draft for " + name + ".";
  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: values,
      headers: { "X-Gradebook-Row": "1" },
      credentials: "same-origin",
    });
    if (!response.headers.has("X-Gradebook-Row")) throw new Error("Unexpected response");
    const fragment = document.createElement("template");
    fragment.innerHTML = "<table><tbody>" + await response.text() + "</tbody></table>";
    const replacement = fragment.content.querySelector("[data-grade-row]");
    if (!replacement) throw new Error("Missing row");
    const restoreFocus = row.contains(document.activeElement);
    row.replaceWith(replacement);
    if (restoreFocus) {
      const focus = replacement.querySelector('[aria-invalid="true"], [data-save-grade] a') ||
        replacement.querySelector("[data-save-grade] button");
      focus.focus({ preventScroll: true });
    }
    if (response.ok) {
      const rows = document.querySelectorAll("[data-grade-row]");
      const missing = Array.from(rows).reduce((total, item) => total + Number(item.dataset.missing), 0);
      document.querySelector("[data-gradebook-summary]").textContent =
        rows.length + " student" + (rows.length === 1 ? "" : "s") + " · " + missing + " missing score" + (missing === 1 ? "" : "s");
      status.textContent = "Draft saved for " + name + ".";
    } else {
      status.textContent = "Draft for " + name + " was not saved. Check the row for details.";
    }
  } catch {
    status.textContent = "Could not confirm the save. Your inputs are still here. Check your connection and try again.";
  } finally {
    editable.forEach((field) => { field.readOnly = false; });
    row.removeAttribute("aria-busy");
    button.textContent = "Save draft";
  }
});

document.addEventListener("htmx:afterSwap", (event) => {
  const filter = document.querySelector("[data-roster-filter]");
  if (!filter) return;
  filter.querySelector("[data-filter-error]").hidden = true;
  const scroll = document.querySelector("#roster-results [data-scroll]:not([data-watched])");
  if (scroll) watchScroll(scroll);
});
for (const name of ["htmx:responseError", "htmx:sendError", "htmx:timeout"]) {
  document.addEventListener(name, (event) => {
    const filter = event.detail.elt?.closest("[data-roster-filter]");
    if (filter) filter.querySelector("[data-filter-error]").hidden = false;
  });
}
