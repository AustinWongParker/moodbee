// Sign-in page: email -> code -> signed in.
import { api } from "../api.js";
import { session } from "../layout.js";

const emailForm = document.getElementById("email-form");
const codeForm = document.getElementById("code-form");
const emailInput = document.getElementById("email");
const codeInput = document.getElementById("code");
const emailError = document.getElementById("email-error");
const codeError = document.getElementById("code-error");
const status = document.getElementById("status");

// /signin?new=1 ("Create account"): the same email-code flow, worded for someone new.
// The server creates the account on the first code either way.
if (new URLSearchParams(location.search).get("new") === "1") {
  document.title = "Create account · moodbee";
  document.getElementById("email-heading").textContent = "Create your account";
  document.getElementById("email-intro").innerHTML =
    'Enter your email and we\'ll send you a 6-digit code to create your account. No password needed. ' +
    'Already have one? <a href="/signin">Sign in</a> instead.';
  document.getElementById("code-submit").textContent = "Create my account";
}

// Only follow ?next= to a page on this site. The browser parses it, so tricks a pattern would miss
// (tabs or newlines inside "//", backslashes, "/\t/evil.example") can't lead to another site.
function nextUrl() {
  const next = new URLSearchParams(location.search).get("next") || "";
  if (!next.startsWith("/")) return "/dashboard";
  try {
    const url = new URL(next, location.origin);
    if (url.origin === location.origin) return url.pathname + url.search + url.hash;
  } catch {
    /* not a URL */
  }
  return "/dashboard";
}

function setBusy(form, busy) {
  const button = form.querySelector('button[type="submit"]');
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
}

function showError(box, input, message) {
  box.textContent = message;
  input.setAttribute("aria-invalid", message ? "true" : "false");
  if (message) input.focus();
}

let email = "";

// Cloudflare Turnstile "I'm human" check, only when /api/meta gives a site key. Each token works once.
const humanCheck = document.getElementById("human-check");
let turnstileWidget = null;
let turnstileToken = "";

function startHumanCheck(siteKey) {
  window.onMoodbeeTurnstile = () => {
    turnstileWidget = window.turnstile.render(humanCheck, {
      sitekey: siteKey,
      action: "sign-in",
      callback: (token) => { turnstileToken = token; },
      "expired-callback": () => { turnstileToken = ""; },
      "error-callback": () => { turnstileToken = ""; },
    });
  };
  const script = document.createElement("script");
  script.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit&onload=onMoodbeeTurnstile";
  script.async = true;
  document.head.append(script);
  humanCheck.hidden = false;
}

function resetHumanCheck() {
  turnstileToken = "";
  if (turnstileWidget !== null) window.turnstile.reset(turnstileWidget);
}

async function sendCode() {
  if (turnstileWidget === null && !humanCheck.hidden) {
    throw new Error("The \u201cI'm human\u201d check is still loading. Try again in a moment.");
  }
  const body = { email };
  if (!humanCheck.hidden) body.turnstile = turnstileToken;
  try {
    await api.post("/auth/start", body);
  } finally {
    if (!humanCheck.hidden) resetHumanCheck();
  }
}

emailForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  email = emailInput.value.trim();
  if (!emailInput.checkValidity() || !email) {
    showError(emailError, emailInput, "Please enter a valid email address.");
    return;
  }
  showError(emailError, emailInput, "");
  setBusy(emailForm, true);
  try {
    await sendCode();
    document.getElementById("sent-to").textContent = email;
    emailForm.hidden = true;
    codeForm.hidden = false;
    codeInput.value = "";
    codeInput.focus();
    status.textContent = `Code sent to ${email}.`;
  } catch (err) {
    showError(emailError, emailInput, err.message);
  } finally {
    setBusy(emailForm, false);
  }
});

codeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const code = codeInput.value.replace(/\s/g, "");
  if (!/^\d{6}$/.test(code)) {
    showError(codeError, codeInput, "Enter the 6-digit code from the email.");
    return;
  }
  showError(codeError, codeInput, "");
  setBusy(codeForm, true);
  try {
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    await api.post("/auth/verify", { email, code, timezone });
    status.textContent = "Signed in.";
    location.assign(nextUrl());
  } catch (err) {
    showError(codeError, codeInput, err.message);
    setBusy(codeForm, false);
  }
});

document.getElementById("resend").addEventListener("click", async () => {
  if (!humanCheck.hidden) {
    // The check lives on the email step: go back there, ready to send again.
    codeForm.hidden = true;
    emailForm.hidden = false;
    emailInput.value = email;
    status.textContent = "Confirm you're human, then send a new code.";
    emailForm.querySelector('button[type="submit"]').focus();
    return;
  }
  try {
    await sendCode();
    showError(codeError, codeInput, "");
    status.textContent = "A new code is on its way.";
    codeError.textContent = "";
    codeInput.value = "";
    codeInput.focus();
  } catch (err) {
    showError(codeError, codeInput, err.message);
  }
});

document.getElementById("change-email").addEventListener("click", () => {
  codeForm.hidden = true;
  emailForm.hidden = false;
  emailInput.focus();
});

// Already signed in? Go straight in.
session.then((user) => {
  if (user) location.replace(nextUrl());
});

// UAT on this computer: offer to skip the code (the server answers 404 everywhere else).
const uatBox = document.getElementById("uat-shortcut");
api.get("/uat/sign-in").then((info) => {
  uatBox.innerHTML = `<p><strong>Testing on this computer?</strong> Skip the code and sign in as
    <code></code>, or as the email typed above. Only on UAT, never on the live site.</p>
    <button class="btn btn--block btn--ghost" type="button">Skip sign-in (UAT only)</button>`;
  uatBox.querySelector("code").textContent = info.email;
  uatBox.querySelector("button").addEventListener("click", skipSignIn);
  uatBox.hidden = false;
}).catch(() => {});
async function skipSignIn() {
  emailError.textContent = "";
  try {
    await api.post("/uat/sign-in", emailInput.value.trim() ? { email: emailInput.value.trim() } : {});
    location.replace(nextUrl());
  } catch (err) {
    emailError.textContent = err.message || "Couldn't skip sign-in.";
  }
}

// Outside production there's no real email: tell testers where the code is.
api.get("/meta").then((meta) => {
  if (meta.dev_mail) document.getElementById("dev-hint").hidden = false;
  if (meta.turnstile_site_key) startHumanCheck(meta.turnstile_site_key);
}).catch(() => {});

emailInput.focus();
