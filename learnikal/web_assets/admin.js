"use strict";
const $=id=>document.getElementById(id);
const F={
 users:{title:"Users & approvals",columns:["id","username","first_name","last_name","email","verified","state","admin"],fields:[["username","text",40],["first_name","text",100],["last_name","text",100],["email","email",320],["password","password",200]]},
 topics:{title:"Topics",columns:["id","slug","name","is_active"],fields:[["slug","text",40],["name","text",100],["is_active","boolean"]]},
 subtopics:{title:"Subtopics",columns:["id","topic_id","slug","name","is_active"],fields:[["topic_id","number"],["slug","text",40],["name","text",100],["is_active","boolean"]]},
 questions:{title:"Questions",columns:["id","topic_id","subtopic_id","text","difficulty","is_active"],fields:[["topic_id","number"],["subtopic_id","number"],["text","textarea",20000],["difficulty","number",5],["is_active","boolean"]]},
 instructions:{title:"Instructions",columns:["id","type","text","position","is_active"],fields:[["type","select",["behavior","plan","knowledge","handoff","history","patterns"]],["text","textarea",250000],["position","optional"],["is_active","boolean"]]},
 subscriptions:{title:"Subscriptions",columns:["user_id","topic_id","created_at"],fields:[["user_id","number"],["topic_id","number"]]},
 answers:{title:"Answers",columns:["id","user_id","topic_id","subtopic_id","question_id","score","difficulty","independence_score","clarity_score","completeness_score","created_at"],fields:[["user_id","number"],["topic_id","number"],["subtopic_id","optional"],["question_id","optional"],["score","number",5],["difficulty","number",5],["independence_score","number",5],["clarity_score","number",5],["completeness_score","number",5]]}
};
let resource="users",offset=0,previous=[],nextOffset=null,epoch=0,editing=null,writing=false;
function node(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);return n}
function button(label,fn,disabled=false){const b=node("button",label);b.type="button";b.className="secondary compact";b.disabled=disabled;b.addEventListener("click",fn);return b}
function message(text){$("admin-message").textContent=text}
async function request(path,data){
 const options={credentials:"same-origin",cache:"no-store"};
 if(data!==undefined){options.method="POST";options.headers={"Content-Type":"application/json"};options.body=JSON.stringify(data)}
 const res=await fetch(path,options);let p={};try{p=await res.json()}catch(_){}
 if(res.status===401){location.replace("/login");throw Error("Sign in required.")}
 if(res.status===403){throw Error(typeof p.detail==="string"?p.detail:"Access denied.")}
 if(!res.ok)throw Error(typeof p.detail==="string"?p.detail:"Operation failed.")
 return p;
}
async function load(){
 const current=++epoch,selected=resource;message("");$("admin-rows").replaceChildren();$("admin-columns").replaceChildren();
 $("resource-title").textContent=F[selected].title;$("admin-search").hidden=selected==="users";
 $("retry-notices").hidden=true;$("notice-state").textContent="";
 $("admin-prev").disabled=true;$("admin-next").disabled=true;
 try{
  const path=selected==="users"?"/web/admin/accounts?offset="+offset:"/web/admin/resources/"+selected+"?offset="+offset+"&search="+encodeURIComponent($("admin-search").value);
  const p=await request(path);if(current!==epoch)return;
  nextOffset=p.next_offset;
  const rows=p.accounts||p.items;
  const header=node("tr");for(const c of F[selected].columns)header.append(node("th",c.replaceAll("_"," ")));header.append(node("th","Actions"));$("admin-columns").append(header);
  for(const record of rows){
   const row=node("tr");
   for(const c of F[selected].columns){const cell=node("td",record[c]??"—");if(c==="text"){cell.className="admin-long";cell.title=String(record[c]||"").slice(0,2000)}row.append(cell)}
   const actions=node("td");actions.className="admin-actions";
   if(selected==="users"&&!record.admin){
    actions.append(button("Approve",()=>decide(record,"approved"),!record.verified||record.state==="approved"),
     button("Block",()=>decide(record,"blocked"),record.state==="blocked"));
   }
   if(!["answers","subscriptions"].includes(selected)&&!record.admin)actions.append(button("Edit",()=>editor(record)));
   if(selected!=="answers"&&!record.admin)actions.append(button("Delete",()=>remove(record)));
   if(selected==="answers")actions.append(button("Details",()=>details(record)));
   row.append(actions);$("admin-rows").append(row);
  }
  $("admin-page-number").textContent="Records "+(rows.length?offset+1:0)+"–"+(offset+rows.length);
  $("admin-prev").disabled=!previous.length;$("admin-next").disabled=nextOffset==null;
  if(selected==="users"){$("notice-state").textContent=(p.mail_available?"Email delivery configured. ":"Email delivery is not configured. ")+p.unsent_notices+" unsent registration notifications";$("retry-notices").hidden=!p.unsent_notices||!p.mail_available}
 }catch(e){if(current===epoch)message(e.message)}
}
function closeEditor(){editing=null;$("admin-editor").hidden=true;$("editor-fields").replaceChildren()}
function editor(record=null){
 if(writing)return;editing={resource,record};$("admin-form").querySelector("button[type=submit]").hidden=false;
 $("editor-title").textContent=(record?"Edit ":"Add ")+F[resource].title;
 const fields=$("editor-fields");fields.replaceChildren();
 for(const [name,type,option] of F[resource].fields){
  if(record&&resource==="users"&&name==="password")continue;
  const label=node("label",name.replaceAll("_"," "));let input;
  if(type==="textarea"){input=node("textarea");input.rows=8;input.maxLength=option}
  else if(type==="select"||type==="boolean"){input=node("select");for(const v of type==="boolean"?["true","false"]:option){const o=node("option",v);o.value=v;input.append(o)}}
  else{input=node("input");input.type=["number","optional"].includes(type)?"number":type;
   if(type==="number"||type==="optional"){input.min=name==="score"?0:1;input.max=option||2147483647;input.step=1}
   else if(option)input.maxLength=option;
   if(type==="password"){input.minLength=12;input.autocomplete="new-password"}
  }
  input.name=name;input.required=type!=="optional";input.value=record?.[name]??(type==="boolean"?"true":"");
  label.append(input);fields.append(label);
 }
 $("admin-editor").hidden=false;$("admin-editor").scrollIntoView({block:"start"});
}
function details(record){closeEditor();$("admin-form").querySelector("button[type=submit]").hidden=true;$("editor-title").textContent="Answer details";const p=node("pre",JSON.stringify(record,null,2));$("editor-fields").append(p);$("admin-editor").hidden=false;$("admin-editor").scrollIntoView({block:"start"})}
async function mutate(selected,action,payload){
 if(writing)return;writing=true;message("");
 try{await request("/web/admin/resources/"+selected+"/"+action,payload);closeEditor();await load();message("Saved.")}
 catch(e){message(e.message)}
 finally{writing=false}
}
$("admin-form").addEventListener("submit",event=>{
 event.preventDefault();if(!editing)return;
 const {resource:selected,record}=editing;const payload={};if(record)payload.id=record.id;
 for(const [name,type] of F[selected].fields){const input=event.currentTarget.elements.namedItem(name);if(!input)continue;
  if(type==="optional"&&input.value==="")continue;
  payload[name]=["number","optional"].includes(type)?Number(input.value):type==="boolean"?input.value==="true":input.value;
 }
 mutate(selected,record?"update":"create",payload);
});
function remove(record){
 if(!confirm(resource==="users"?"Permanently delete this user and all learning history?":"Permanently delete this record? Related records may also be affected."))return;
 const payload=resource==="subscriptions"?{user_id:record.user_id,topic_id:record.topic_id,confirm:true}:{id:record.id,confirm:true};
 mutate(resource,"delete",payload);
}
async function decide(record,state){
 if(writing||!confirm((state==="approved"?"Approve ":"Block ")+record.username+"?"))return;
 writing=true;try{await request("/web/admin/accounts/"+record.id,{state});await load();message("Account updated.")}catch(e){message(e.message)}finally{writing=false}
}
$("admin-tabs").addEventListener("click",e=>{const b=e.target.closest("[data-resource]");if(!b||writing)return;resource=b.dataset.resource;offset=0;previous=[];$("admin-search").value="";closeEditor();load()});
$("admin-refresh").addEventListener("click",()=>{offset=0;previous=[];load()});
$("admin-search").addEventListener("change",()=>{offset=0;previous=[];load()});
$("admin-new").addEventListener("click",()=>editor());
$("editor-cancel").addEventListener("click",closeEditor);
$("admin-prev").addEventListener("click",()=>{if(previous.length){offset=previous.pop();load()}});
$("admin-next").addEventListener("click",()=>{if(nextOffset!=null){previous.push(offset);offset=nextOffset;load()}});
$("retry-notices").addEventListener("click",async()=>{try{await request("/web/admin/notifications/retry",{});await load();message("Notification retry requested.")}catch(e){message(e.message)}});
$("admin-logout").addEventListener("click",async()=>{try{await request("/web/logout",{});location.replace("/login")}catch(e){message(e.message)}});
window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
load();

let contentOffset = 0;
async function loadContent(page) {
  const status = $("content-status");
  const controls = ["content-back", "content-more", "content-reload"];
  controls.forEach(id => $(id).disabled = true);
  $("content-list").replaceChildren();
  status.textContent = "Loading...";
  try {
    const data = await request("/web/admin/content?offset=" + page);
    contentOffset = page;
    $("coverage").replaceChildren();
    for (const row of data.coverage) {
      const tr = node("tr");
      for (const value of [row.topic, row.covered, row.available, row.starter]) {
        tr.append(node("td", value));
      }
      $("coverage").append(tr);
    }
    status.textContent = data.items.length ? "" : "No revisions on this page.";
    for (const row of data.items) {
      const item = node("article");
      item.append(node("strong", row.question_id + " / v" + row.revision + " / " + row.state),
                  node("p", row.prompt),
                  node("p", "Level " + row.difficulty + " / Reports " + row.reports +
                    (row.reasons ? " (" + row.reasons + ")" : "")));
      if (["approved", "draft", "validated"].includes(row.state)) {
        const action = row.state === "approved" ? "retire" : "reject";
        const decision = button(action === "retire" ? "Retire revision" : "Reject draft", async () => {
          const reason = window.prompt("Why should we " + action + " this revision?");
          if (!reason?.trim()) return;
          decision.disabled = true;
          try {
            await request("/web/admin/content/" + row.id, {action, reason});
            await loadContent(contentOffset);
          } catch (error) {
            decision.disabled = false;
            status.textContent = error.message;
          }
        });
        item.append(decision);
      }
      $("content-list").append(item, node("hr"));
    }
    $("content-back").disabled = page === 0;
    $("content-more").disabled = !data.more;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    $("content-reload").disabled = false;
  }
}
$("content-panel").addEventListener("toggle", () => {
  if ($("content-panel").open) loadContent(0);
});
$("content-back").onclick = () => loadContent(Math.max(0, contentOffset - 20));
$("content-more").onclick = () => loadContent(contentOffset + 20);
$("content-reload").onclick = () => loadContent(contentOffset);
