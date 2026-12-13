"use strict";
const $ = id => document.getElementById(id);
const loginPanel = $("login-panel"), registerPanel = $("register-panel"), message = $("auth-message");
const landing = $("landing"), dashboard = $("dashboard"), stats = $("stats");
let generation = 0;
let busy = false;
let lesson = null, lessonBusy = false, lessonEpoch = 0, accountId = null;
let lastDashboard=null,lastLearning=null,tutorContext=[],lastAnswer='',lastFeedback='',lessonGraded=false;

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
  generation++;
  dashboard.hidden = true; $("pending-panel").hidden=true; $("admin-link").hidden=true; landing.hidden = false; stats.hidden = false;
  clearLearning(); resetLesson(); accountId = null; lastDashboard=null; lastLearning=null;
  $("welcome").textContent = "Welcome"; $("account-name").textContent = "";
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
  lastDashboard=data;
  if (accountId !== data.user.id) { resetLesson(); accountId = data.user.id; }
  landing.hidden = true; stats.hidden = true; dashboard.hidden = false; $("pending-panel").hidden=true; $("admin-link").hidden=!data.admin;
  if (location.pathname !== "/app") history.replaceState({}, "", "/app");
  $("welcome").textContent = tr("Welcome, ") + data.user.first_name;
  $("account-name").textContent = "@" + data.user.username;
  const list = $("topic-list");
  list.replaceChildren();
  if (!data.subscriptions.length) {
    const p = document.createElement("p"); p.className = "muted";
    p.textContent = tr("No topics selected. Choose a topic from the catalog to get started.");
    list.append(p);
  }
  for (const topic of data.subscriptions) {
    const item = document.createElement("div"); item.className = "topic";
    const title = document.createElement("strong"); title.textContent = topic.topic_name;
    const detail = document.createElement("span");
    const ratings = topic.ratings;
    detail.textContent = ratings.answer_count + tr(" answers") + " · " +
      (ratings.average_score === null ? tr("Not scored") : ratings.average_score + " / 5");
    item.append(title, detail); list.append(item);
  }
}
function clearLearning() {
  for (const id of ["topic-list", "catalog-list", "skill-list", "history-list"]) $(id).replaceChildren();
  for (const id of ["metric-topics", "metric-answers", "metric-questions", "metric-score"]) $(id).textContent = "—";
  $("dashboard-message").textContent = "";
  for(const id of ["activity-chart","topic-chart","recommendations"]) $(id).replaceChildren();
  $("email-address").textContent=""; $("email-state").textContent=""; $("verify-email").hidden=true;
  $("goal-count").textContent="—"; $("goal-meter").value=0; $("goal-message").textContent=""; $("review-count").textContent="";
}
function empty(list, text) {
  const p = document.createElement("p"); p.className = "muted"; p.textContent = tr(text); list.append(p);
}
function formatScore(value) {
  return value == null ? "—" : Number(value).toFixed(2) + " / 5";
}
function infoRow(title, detail) {
  const item = document.createElement("div"); item.className = "topic";
  const info = document.createElement("div"); info.className = "topic-info";
  const strong = document.createElement("strong"); strong.textContent = title;
  const span = document.createElement("span"); span.textContent = detail;
  info.append(strong, span); item.append(info); return item;
}
function renderLearning(data) {
  lastLearning=data;
  const catalog = $("catalog-list"), skills = $("skill-list"), historyList = $("history-list");
  catalog.replaceChildren(); skills.replaceChildren(); historyList.replaceChildren();
  $("metric-topics").textContent = data.topics.filter(t => t.subscribed).length;
  $("metric-answers").textContent = data.summary.answer_count;
  $("metric-questions").textContent = data.summary.distinct_questions;
  $("metric-score").textContent = formatScore(data.summary.average_score);
  if (!data.topics.length) empty(catalog, "No active topics are available.");
  for (const topic of data.topics) {
    const item = infoRow(topic.topic_name, topic.subtopic_count + tr(" subtopics · ") + topic.question_count + tr(" questions"));
    const button = document.createElement("button"); button.type = "button";
    button.className = "secondary topic-action";
    button.textContent = tr(topic.subscribed ? "Remove" : "Add topic");
    button.setAttribute("aria-label", (topic.subscribed ? "Remove " : "Add ") + topic.topic_name);
    button.setAttribute("aria-pressed", String(topic.subscribed));
    button.disabled = busy;
    button.addEventListener("click", () => changeTopic(topic, button));
    item.append(button); catalog.append(item);
  }
  for (const [label, key] of [["Independence","average_independence_score"],["Clarity","average_clarity_score"],["Completeness","average_completeness_score"]]) {
    const row = document.createElement("div"); row.className = "skill-row";
    const line = document.createElement("div"), name = document.createElement("strong"), value = document.createElement("span");
    name.textContent = tr(label); value.textContent = formatScore(data.summary[key]); line.append(name,value); row.append(line);
    if (data.summary[key] != null) {
      const meter = document.createElement("progress"); meter.max = 5; meter.value = Number(data.summary[key]);
      meter.setAttribute("aria-label", label); row.append(meter);
    }
    skills.append(row);
  }
  if (!data.recent.length) empty(historyList, "No rated answers yet. Your learning history will appear here.");
  for (const answer of data.recent) {
    const date = new Date(answer.created_at);
    const item = infoRow(answer.topic_name, [answer.subtopic_name, date.toLocaleDateString(portalLanguage==="bg"?"bg-BG":"en"), tr("Level ") + answer.difficulty].filter(Boolean).join(" · "));
    const score = document.createElement("span"); score.className = "history-score"; score.textContent = answer.score + " / 5";
    item.append(score); historyList.append(item);
  }
  renderProgress(data);
}
function renderProgress(data){
  const activity=data.activity||[], goal=data.daily_goal||5, today=activity.at(-1)?.count||0;
  $("goal-value").value=goal; $("goal-count").textContent=today+" / "+goal;
  $("goal-meter").max=goal; $("goal-meter").value=Math.min(today,goal);
  const chart=$("activity-chart");chart.replaceChildren();
  const max=Math.max(1,...activity.map(a=>a.count));
  for(const day of activity){
    const row=document.createElement("div");row.className="activity-row";
    const label=document.createElement("span");label.textContent=day.day.slice(5);
    const meter=document.createElement("progress");meter.max=max;meter.value=day.count;meter.setAttribute("aria-label",day.day+": "+day.count);
    const count=document.createElement("span");count.textContent=day.count;
    row.append(label,meter,count);chart.append(row);
  }
  const topics=lastDashboard?.subscriptions||[], topicChart=$("topic-chart"), recommendations=$("recommendations");
  topicChart.replaceChildren();recommendations.replaceChildren();
  for(const topic of topics){
    const row=document.createElement("div");row.className="skill-row";
    const line=document.createElement("div"),name=document.createElement("strong"),value=document.createElement("span");
    name.textContent=topic.topic_name;value.textContent=formatScore(topic.ratings.average_score);line.append(name,value);row.append(line);
    if(topic.ratings.average_score!=null){const bar=document.createElement("progress");bar.max=5;bar.value=Number(topic.ratings.average_score);bar.setAttribute("aria-label",topic.topic_name);row.append(bar)}
    topicChart.append(row);
  }
  const weak=topics.filter(t=>t.ratings.average_score!=null&&Number(t.ratings.average_score)<=3).sort((a,b)=>a.ratings.average_score-b.ratings.average_score).slice(0,3);
  const newTopics=topics.filter(t=>!t.ratings.answer_count).slice(0,3);
  for(const topic of weak)recommendations.append(infoRow(topic.topic_name,tr("Improve your weakest topics")+" · "+formatScore(topic.ratings.average_score)));
  for(const topic of newTopics)recommendations.append(infoRow(topic.topic_name,tr("Practice untested topics")));
  if(!weak.length&&!newTopics.length)empty(recommendations,"No weak topics identified yet.");
  $("review-count").textContent=(data.weak_questions||0)+(portalLanguage==="bg"?" активни въпроса с последна оценка до 2.":" active questions with latest score of 2 or less.");
}
$("goal-form").addEventListener("submit",async event=>{
  event.preventDefault();const epoch=generation,owner=accountId,button=event.currentTarget.querySelector("button");
  button.disabled=true;
  try{const {response}=await request("/web/preferences",{daily_goal:Number($("goal-value").value)});
    if(epoch!==generation)return;if(response.status===401){showLanding();return}
    if(!response.ok)throw Error();await refreshSession();if(owner===accountId&&!dashboard.hidden)$("goal-message").textContent=tr("Goal saved.");
  }catch(_){if(epoch===generation)$("goal-message").textContent="Unable to save goal."}finally{button.disabled=false}
});
document.addEventListener("portal-language-change",()=>{
  if(lastDashboard&&!dashboard.hidden){showDashboard(lastDashboard);if(lastLearning)renderLearning(lastLearning)}
  if(lesson)renderLessonContext();
});
async function loadLearning(epoch) {
  try {
    const {response, payload} = await request("/web/learning");
    if (generation !== epoch || dashboard.hidden) return;
    if (response.status === 401) { showLanding(); return; }
    if (!response.ok) throw new Error("overview unavailable");
    renderLearning(payload);
  } catch (_) {
    if (generation === epoch && !dashboard.hidden) $("dashboard-message").textContent = "Unable to load learning progress. Refresh the page to retry.";
  }
}
async function changeTopic(topic, button) {
  if (busy) return;
  busy = true;
  const epoch = generation;
  $("dashboard-message").textContent = "";
  document.querySelectorAll(".topic-action").forEach(b => b.disabled = true);
  try {
    const {response} = await request("/web/topics/" + topic.topic_id, {subscribed: !topic.subscribed});
    if (generation !== epoch) return;
    if (response.status === 401) { showLanding(); return; }
    if (!response.ok) throw new Error("update failed");
    busy = false;
    await refreshSession();
  } catch (_) {
    if (generation === epoch && !dashboard.hidden) $("dashboard-message").textContent = "Could not update the topic. Please try again.";
  } finally {
    busy = false;
    document.querySelectorAll(".topic-action").forEach(b => b.disabled = false);
  }
}
async function refreshSession() {
  const epoch = ++generation;
  try {
    const {response, payload} = await request("/web/session");
    if (generation !== epoch) return false;
    if(response.ok && ["pending","blocked"].includes(payload.access)){
      clearLearning();resetLesson();accountId=null;lastDashboard=null;lastLearning=null;
      landing.hidden=true;dashboard.hidden=true;stats.hidden=true;$("admin-link").hidden=true;
      $("pending-panel").hidden=false;
      $("pending-title").textContent=tr(payload.access==="blocked"?"Account blocked":"Account awaiting approval");
      $("pending-state").textContent=tr(payload.access==="blocked"?"Contact the administrator.":payload.verified?"Email verified. Wait for administrator approval.":payload.mail_available?"Verify your email, then wait for administrator approval.":"Email delivery is not configured. Contact the administrator.");
      $("pending-verify").hidden=payload.verified||!payload.mail_available||payload.access==="blocked";
      $("pending-message").textContent="";
      return true;
    }
    if (response.ok && payload.user && Array.isArray(payload.subscriptions)) {
      clearLearning(); showDashboard(payload); await Promise.all([loadLearning(epoch),loadEmailStatus(epoch)]); return true;
    }
    showLanding();
    if (response.status !== 401) message.textContent = "Account service is temporarily unavailable.";
  } catch (_) { if (generation === epoch) { showLanding(); message.textContent = "Unable to connect. Please try again."; } }
  return false;
}
$("pending-refresh").addEventListener("click",refreshSession);
$("pending-logout").addEventListener("click",()=>$("logout").click());
$("pending-verify").addEventListener("click",async()=>{
  const epoch=generation,button=$("pending-verify");button.disabled=true;
  try{
    const {response,payload}=await request("/web/account/verify/request",{language:portalLanguage});
    if(epoch!==generation)return;
    if(!response.ok)throw Error(payload.detail||"Request failed. Please try again.");
    $("pending-message").textContent=tr("If needed, a verification link will be sent. Check your inbox.");
  }catch(e){if(epoch===generation)$("pending-message").textContent=tr(e.message)}
  finally{button.disabled=false}
});
async function loadEmailStatus(epoch){
  try{
    const {response,payload}=await request("/web/account/email");
    if(epoch!==generation||dashboard.hidden)return;
    if(!response.ok)throw Error();
    $("email-address").textContent=payload.email;
    $("email-state").textContent=tr(payload.verified?"Email verified":payload.available?"Email not verified":"Email delivery is not configured.");
    $("verify-email").hidden=payload.verified||!payload.available;
  }catch(_){if(epoch===generation&&!dashboard.hidden)$("email-state").textContent=tr("Email status unavailable.")}
}
$("verify-email").addEventListener("click",async()=>{
  const epoch=generation,button=$("verify-email");button.disabled=true;
  try{
    const {response,payload}=await request("/web/account/verify/request",{language:portalLanguage});
    if(epoch!==generation||dashboard.hidden)return;
    if(response.status===401){showLanding();return}
    if(!response.ok)throw Error(payload.detail||"Request failed. Please try again.");
    $("email-state").textContent=tr("If needed, a verification link will be sent. Check your inbox.");
  }catch(e){if(epoch===generation)$("email-state").textContent=tr(e.message)}
  finally{button.disabled=false}
});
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
function resetLesson() {
  lessonEpoch++; lesson = null; lessonBusy = false; resetTutor();
  $("lesson-panel").hidden = true; $("lesson-result").hidden = true;
  $("lesson-form").hidden = false; $("lesson-answer").value = "";
  $("lesson-question").textContent = ""; $("lesson-context").textContent = "";
  $("lesson-feedback").textContent = ""; $("lesson-ratings").replaceChildren();
  $("lesson-message").textContent = ""; $("lesson-start").disabled = false;
  $("lesson-start").hidden = false; $("lesson-review").hidden=false; $("lesson-next").disabled = false;
}
function lessonControls(disabled) {
  $("lesson-start").disabled = disabled; $("lesson-review").disabled=disabled;
  for(const id of ["lesson-hint","tutor-translate","tutor-explain","tutor-exercise","tutor-ask","tutor-code"]) $(id).disabled=disabled||!lesson?.ai_enabled;
  $("lesson-skip").disabled = disabled;
  $("lesson-next").disabled = disabled;
  $("lesson-evaluate").disabled = disabled || !lesson?.ai_enabled;
}
function showLesson(data) {
  resetTutor(); lesson = data;
  $("lesson-panel").hidden = false; $("lesson-result").hidden = true;
  $("lesson-form").hidden = false; $("lesson-start").hidden = true; $("lesson-review").hidden=true; $("tutor-panel").hidden=!data.ai_enabled;
  $("lesson-answer").value = "";
  renderLessonContext();
  $("lesson-question").textContent = data.question.text;
  $("lesson-message").textContent = data.evaluating ? "An evaluation is in progress. If it does not finish, try again shortly." :
    data.ai_enabled ? "" : "Practice mode: automatic AI scoring is not configured. You can practice and skip questions; no scores are recorded.";
  $("lesson-disclosure").hidden = !data.ai_enabled;
  lessonControls(false);
}
async function lessonRequest(path, payload) {
  const epoch = lessonEpoch;
  const {response, payload: data} = await request(path, payload);
  if (epoch !== lessonEpoch) throw new Error("Session changed.");
  if (response.status === 401) { showLanding(); throw new Error("Please sign in again."); }
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Learning request failed. Please try again.");
  return data;
}
function renderLessonContext(){const q=lesson.question;$("lesson-context").textContent=q.topic_name+" · "+q.subtopic_name+" · "+tr("Difficulty")+" "+q.difficulty+"/5"+(lesson.mode==="review"?" · "+tr("Review weak questions"):"")}
async function startLesson(skip,mode="adaptive") {
  if (lessonBusy) return;
  lessonBusy = true; const epoch = lessonEpoch; lessonControls(true);
  $("lesson-message").textContent = "";
  try {
    if (skip && lesson) {
      await lessonRequest("/web/lesson/" + lesson.attempt_id + "/skip", {});
      if (epoch !== lessonEpoch) return;
      $("lesson-answer").value = "";
    }
    const data = await lessonRequest("/web/lesson/start", {mode});
    if (epoch === lessonEpoch && !dashboard.hidden) showLesson(data);
  } catch (e) {
    if (epoch === lessonEpoch && !dashboard.hidden) $("lesson-message").textContent = e.message;
  } finally { if (epoch === lessonEpoch) { lessonBusy = false; lessonControls(false); } }
}
$("lesson-start").addEventListener("click", () => startLesson(false));
$("lesson-skip").addEventListener("click", () => startLesson(true));
$("lesson-next").addEventListener("click", () => startLesson(false,lesson?.mode||"adaptive"));
$("lesson-review").addEventListener("click",()=>startLesson(false,"review"));
$("lesson-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (lessonBusy || !lesson?.ai_enabled) return;
  const text = $("lesson-answer").value.trim();
  if (!text) return;
  lessonBusy = true; const epoch = lessonEpoch; lessonControls(true);
  $("lesson-message").textContent = tr("Evaluating your answer…");
  try {
    const data = await lessonRequest("/web/lesson/" + lesson.attempt_id + "/evaluate", {text,language:portalLanguage});
    if (epoch !== lessonEpoch || dashboard.hidden) return;
    $("lesson-answer").value = ""; $("lesson-form").hidden = true;
    const ratings = $("lesson-ratings"); ratings.replaceChildren();
    for (const [label,key] of [["Score","score"],["Independence","independence_score"],["Clarity","clarity_score"],["Completeness","completeness_score"]]) {
      const tile = document.createElement("div"), n = document.createElement("strong"), t = document.createElement("span");
      n.textContent = data.ratings[key] + " / 5"; t.textContent = tr(label);
      tile.append(n,t); ratings.append(tile);
    }
    $("lesson-feedback").textContent = data.feedback || "This result was already saved. Feedback is not retained.";
    $("lesson-result").hidden = false; $("lesson-message").textContent = ""; lessonGraded=true;lastAnswer=text;lastFeedback=data.feedback||"";
    $("lesson-start").hidden=false; $("lesson-review").hidden=false;for(const id of ["tutor-explain","tutor-exercise","tutor-code"]) $(id).hidden=false;
    await refreshSession();
  } catch (e) {
    if (epoch === lessonEpoch && !dashboard.hidden) $("lesson-message").textContent = e.message;
  } finally { if (epoch === lessonEpoch) { lessonBusy = false; lessonControls(false); } }
});
function resetTutor(){
  tutorContext=[];lastAnswer="";lastFeedback="";lessonGraded=false;
  $("tutor-chat").replaceChildren();$("tutor-text").value="";$("tutor-message").textContent="";
  $("tutor-panel").hidden=true;for(const id of ["tutor-explain","tutor-exercise","tutor-code"]) $(id).hidden=true;
}
function chatLine(who,text){
  const node=document.createElement("article"),name=document.createElement("strong"),p=document.createElement("p");
  name.textContent=tr(who);p.textContent=text;node.append(name,p);$("tutor-chat").append(node);
  $("tutor-chat").scrollTop=$("tutor-chat").scrollHeight;
}
async function askTutor(mode){
  if(lessonBusy||!lesson?.ai_enabled)return;
  const text=["ask","code_review"].includes(mode)?$("tutor-text").value.trim():"";
  if(["ask","code_review"].includes(mode)&&!text)return;
  const context=mode==="translate"?"":[lastAnswer&&"Learner answer: "+lastAnswer,lastFeedback&&"Feedback: "+lastFeedback,...tutorContext.slice(-4)].filter(Boolean).join("\n").slice(-2500);
  lessonBusy=true;const epoch=lessonEpoch;lessonControls(true);$("tutor-message").textContent=tr("Thinking…");
  try{
    const data=await lessonRequest("/web/lesson/"+lesson.attempt_id+"/tutor",{mode,language:portalLanguage,text,context});
    if(epoch!==lessonEpoch||dashboard.hidden)return;
    const label={hint:"Get a hint",ask:"Ask tutor",explain:"Explain with examples",exercise:"Practical exercise",code_review:"Review my code",translate:"Translate question"}[mode];
    chatLine("You",text||tr(label));chatLine("Tutor",data.reply);
    tutorContext.push("Learner: "+(text||label),"Tutor: "+data.reply);if(tutorContext.length>8)tutorContext=tutorContext.slice(-8);
    if(mode==="translate")$("lesson-question").textContent=data.reply;
    if(text)$("tutor-text").value="";
    $("tutor-message").textContent="";
  }catch(e){if(epoch===lessonEpoch)$("tutor-message").textContent=e.message}
  finally{if(epoch===lessonEpoch){lessonBusy=false;lessonControls(false)}}
}
$("lesson-hint").addEventListener("click",()=>askTutor("hint"));
$("tutor-translate").addEventListener("click",()=>askTutor("translate"));
$("tutor-explain").addEventListener("click",()=>askTutor("explain"));
$("tutor-exercise").addEventListener("click",()=>askTutor("exercise"));
$("tutor-code").addEventListener("click",()=>askTutor("code_review"));
$("tutor-form").addEventListener("submit",event=>{event.preventDefault();askTutor("ask")});
$("logout").addEventListener("click", async () => {
  const button = $("logout"); button.disabled = true;
  generation++; resetLesson();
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
