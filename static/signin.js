"use strict";

const form = document.querySelector("[data-signin]");

if (form) {
  const roleSwitch = form.querySelector("[data-role-switch]");
  const identifier = form.elements.username;
  const help = form.querySelector("[data-identifier-help]");
  const password = form.elements.password;
  const reveal = form.querySelector("[data-password-toggle]");
  const submit = form.querySelector("[data-signin-submit]");
  const status = document.querySelector("[data-signin-status]");

  function updateHint() {
    const choice = roleSwitch.querySelector(":checked");
    identifier.placeholder = choice.dataset.placeholder;
    help.textContent = choice.dataset.help;
  }

  roleSwitch.hidden = false;
  updateHint();
  roleSwitch.addEventListener("change", updateHint);

  reveal.hidden = false;
  reveal.addEventListener("click", () => {
    const show = password.type === "password";
    password.type = show ? "text" : "password";
    reveal.firstChild.textContent = show ? "Hide" : "Show";
  });

  form.addEventListener("submit", (event) => {
    if (form.getAttribute("aria-busy") === "true") {
      event.preventDefault();
      return;
    }
    if (password.type === "text") {
      password.type = "password";
      reveal.firstChild.textContent = "Show";
    }
    form.setAttribute("aria-busy", "true");
    submit.setAttribute("aria-disabled", "true");
    submit.textContent = "Signing in…";
    status.textContent = "Signing in.";
  });

  const submittedError = form.querySelector('[role="alert"], [aria-invalid="true"]');
  if (submittedError) submittedError.focus();

  window.addEventListener("pageshow", () => {
    form.removeAttribute("aria-busy");
    submit.removeAttribute("aria-disabled");
    submit.textContent = "Sign in";
    status.textContent = "";
    password.type = "password";
    reveal.firstChild.textContent = "Show";
    updateHint();
  });
}
