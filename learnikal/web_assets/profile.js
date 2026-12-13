"use strict";
const $=id=>document.getElementById(id);
let profile=null, epoch=0;
async function request(path,data){
 const options={credentials:"same-origin",cache:"no-store"};
 if(data!==undefined){options.method="POST";options.headers={"Content-Type":"application/json"};options.body=JSON.stringify(data)}
 const response=await fetch(path,options);let p={};try{p=await response.json()}catch(_){}
 return {response,p};
}
function render(){
 if(!profile)return;
 for(const [id,key] of [["profile-first","first_name"],["profile-last","last_name"],["profile-username","username"],["profile-email","email"]])$(id).textContent=profile[key];
 $("profile-verified").textContent=tr(profile.verified?"Email verified":"Email not verified");
 $("profile-verify").hidden=!profile.verification_available;
 $("admin-link").hidden=!profile.admin;$("profile-grid").hidden=false;
}
async function load(){
 const current=++epoch;
 try{
  const {response,p}=await request("/web/account/profile");
  if(current!==epoch)return;
  if(response.status===401||response.status===403){location.replace("/app");return}
  if(!response.ok)throw Error();
  profile=p;render();
 }catch(_){if(current===epoch)$("profile-message").textContent=tr("Account information unavailable.")}
}
$("profile-verify").addEventListener("click",async()=>{
 const b=$("profile-verify"),current=epoch;b.disabled=true;
 try{
  const {response}=await request("/web/account/verify/request",{language:portalLanguage});
  if(current!==epoch)return;
  if(response.status===401){location.replace("/login");return}
  if(!response.ok)throw Error();
  $("verify-message").textContent=tr("If needed, a verification link will be sent. Check your inbox.");
 }catch(_){if(current===epoch)$("verify-message").textContent=tr("Unable to send verification link. Try again later.")}
 finally{b.disabled=false}
});
$("password-form").addEventListener("submit",async e=>{
 e.preventDefault();const form=e.currentTarget,b=form.querySelector("button"),current=epoch;
 if($("new-password").value!==$("confirm-password").value){$("password-message").textContent=tr("Passwords do not match.");return}
 b.disabled=true;$("password-message").textContent="";
 try{
  const {response,p}=await request("/web/account/password",{current_password:$("current-password").value,new_password:$("new-password").value});
  if(current!==epoch)return;
  if(!response.ok)throw Error(typeof p.detail==="string"?p.detail:"Request failed. Please try again.");
  form.reset();profile=null;epoch++;$("profile-grid").hidden=true;$("admin-link").hidden=true;$("profile-logout").hidden=true;
  const message=$("profile-message");message.textContent=tr("Password changed. Please sign in again.");
  const a=document.createElement("a");a.href="/login";a.textContent=tr("Back to sign in");message.append(document.createTextNode(" "),a);
 }catch(e){if(current===epoch)$("password-message").textContent=tr(e.message)}
 finally{b.disabled=false}
});
$("profile-logout").addEventListener("click",async()=>{
 const b=$("profile-logout");b.disabled=true;epoch++;
 try{const {response}=await request("/web/logout",{});if(!response.ok)throw Error();profile=null;$("password-form").reset();location.replace("/login")}
 catch(_){$("profile-message").textContent=tr("Sign out failed. Please try again.")}
 finally{b.disabled=false}
});
document.addEventListener("portal-language-change",render);
window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
load();
