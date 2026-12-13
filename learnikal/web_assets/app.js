"use strict";
const $ = id => document.getElementById(id);
const loginPanel = $("login-panel"), registerPanel = $("register-panel"), message = $("auth-message");
const landing = $("landing"), dashboard = $("dashboard"), stats = $("stats");

function modeFromPath() { return location.pathname === "/register" ? "register" : "login"; }
function showMode(mode) {
  loginPanel.hidden = mode !== "login";
  registerPanel.hidden = mode !== "register";
  $("login-tab").setAttribute("aria-current", mode === "login" ? "page" : "false");
  $("register-tab").setAttribute("aria-current", mode === "register" ? "page" : "false");
  message.textContent = "";
}
function navigate(path) {
  if (location.pathname !== path) history.pushState({}, "", path);
  showMode(modeFromPath());
}
function showLanding() {
  dashboard.hidden = true; landing.hidden = false; stats.hidden = false;
  $("topic-list").replaceChildren(); $("welcome").textContent = "Welcome"; $("account-name").textContent = "";
  if (location.pathname === "/app") navigate("/login");
}
async function request(path, data) {
  const options = {credentials: "same-origin", cache: "no-store"};
  if (data !== undefined) {
    options.method = "POST"; options.headers = {"Content-Type": "application/json"};
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  let payload = {};
  try { payload = await response.json(); } catch (_) { /* no JSON response */ }
  return {response, payload};
}
function showDashboard(data) {
  landing.hidden = true; stats.hidden = true; dashboard.hidden = false;
  if (location.pathname !== "/app") history.replaceState({}, "", "/app");
  $("welcome").textContent = "Welcome, " + data.user.first_name;
  $("account-name").textContent = "@" + data.user.username;
  const list = $("topic-list");
  list.replaceChildren();
  if (!data.subscriptions.length) {
    const p = document.createElement("p"); p.className = "muted";
    p.textContent = "No learning topics are selected yet. Topic selection is coming next.";
    list.append(p);
  }
  for (const topic of data.subscriptions) {
    const item = document.createElement("div"); item.className = "topic";
    const title = document.createElement("strong"); title.textContent = topic.topic_name;
    const detail = document.createElement("span");
    const ratings = topic.ratings;
    detail.textContent = ratings.answer_count + " answers · " +
      (ratings.average_score === null ? "Not scored" : ratings.average_score + " / 5");
    item.append(title, detail); list.append(item);
  }
}
async function refreshSession() {
  try {
    const {response, payload} = await request("/web/session");
    if (response.ok && payload.user && Array.isArray(payload.subscriptions)) {
      showDashboard(payload); return true;
    }
    showLanding();
    if (response.status !== 401) message.textContent = "Account service is temporarily unavailable.";
  } catch (_) { showLanding(); message.textContent = "Unable to connect. Please try again."; }
  return false;
}
async function submit(form, endpoint, data) {
  const button = form.querySelector("button");
  button.disabled = true; message.textContent = "";
  try {
    const {response, payload} = await request(endpoint, data);
    if (!response.ok) {
      message.textContent = typeof payload.detail === "string" ? payload.detail : "Request failed. Please try again.";
      return;
    }
    form.reset();
    await refreshSession();
  } catch (_) { message.textContent = "Unable to connect. Please try again."; }
  finally { button.disabled = false; }
}
$("login-form").addEventListener("submit", event => {
  event.preventDefault(); const form = event.currentTarget;
  submit(form, "/web/login", Object.fromEntries(new FormData(form)));
});
$("register-form").addEventListener("submit", event => {
  event.preventDefault(); const form = event.currentTarget;
  if ($("register-password").value !== $("confirm-password").value) {
    message.textContent = "Passwords do not match."; return;
  }
  submit(form, "/web/register", Object.fromEntries(new FormData(form)));
});
document.querySelectorAll(".tabs a,.switch").forEach(link => link.addEventListener("click", event => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault(); navigate(link.pathname);
}));
$("logout").addEventListener("click", async () => {
  const button = $("logout"); button.disabled = true;
  try {
    const {response} = await request("/web/logout", {});
    if (!response.ok) throw new Error("logout failed");
    $("dashboard-message").textContent = "";
    showLanding(); navigate("/login"); $("login-form").reset();
  } catch (_) { $("dashboard-message").textContent = "Sign out failed. Please try again."; }
  finally { button.disabled = false; }
});
window.addEventListener("popstate", () => { showMode(modeFromPath()); refreshSession(); });
window.addEventListener("pageshow", event => { if (event.persisted) refreshSession(); });
showMode(modeFromPath());
refreshSession();
