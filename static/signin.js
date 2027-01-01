(() => {
  "use strict";
  const form = document.querySelector("[data-signin]");
  if (!form) return;

  const roles = form.querySelector("[data-role-switch]");
  const identifier = form.elements.username;
  const help = form.querySelector("[data-identifier-help]");
  const password = form.elements.password;
  const reveal = form.querySelector("[data-password-toggle]");
  const label = reveal.querySelector("[data-toggle-label]");
  const submit = form.querySelector("[data-signin-submit]");
  const status = document.querySelector("[data-signin-status]");

  function updateHint() {
    const choice = roles.querySelector(":checked");
    if (!choice) return;
    identifier.placeholder = choice.dataset.placeholder;
    help.textContent = choice.dataset.help;
  }

  function showPassword(show) {
    password.type = show ? "text" : "password";
    label.textContent = show ? "Hide" : "Show";
  }

  updateHint();
  roles.addEventListener("change", updateHint);
  reveal.hidden = false;
  reveal.addEventListener("click", () => showPassword(password.type === "password"));
  form.addEventListener("submit", (event) => {
    if (form.getAttribute("aria-busy") === "true") {
      event.preventDefault();
      return;
    }
    showPassword(false);
    form.setAttribute("aria-busy", "true");
    submit.disabled = true;
    submit.textContent = "Signing in…";
    status.textContent = "Signing in.";
  });
  const error = form.querySelector('[role="alert"]');
  if (error) error.focus();

  window.addEventListener("pageshow", () => {
    form.removeAttribute("aria-busy");
    submit.disabled = false;
    submit.textContent = "Sign in";
    status.textContent = "";
    showPassword(false);
    updateHint();
  });
})();
