"use strict";
const $=id=>document.getElementById(id);
let token=new URLSearchParams(location.hash.slice(1)).get("token")||"";
if(location.hash)history.replaceState(null,"",location.pathname);
const mode=location.pathname==="/reset-password"?"reset":location.pathname==="/verify-email"?"verify":"forgot";
$(mode+"-panel").hidden=false;
const valid=/^[A-Za-z0-9_-]{43}$/.test(token);
if(mode!=="forgot"&&!valid){
  $("account-message").textContent=tr("Invalid or expired link.");
  if(mode==="reset")$("reset-form").hidden=true;else $("confirm-verify").hidden=true;
}
async function send(path,data,button,success){
  button.disabled=true;$("account-message").textContent="";
  try{
    const response=await fetch(path,{method:"POST",credentials:"same-origin",cache:"no-store",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    const result=await response.json();
    if(!response.ok)throw Error(typeof result.detail==="string"?result.detail:"Request failed. Please try again.");
    $("account-message").textContent=tr(success);
    if(mode!=="forgot"){token="";if(mode==="reset"){$("reset-form").reset();$("reset-form").hidden=true}else button.hidden=true}
    else $("forgot-form").reset();
  }catch(e){$("account-message").textContent=tr(e.message)}
  finally{button.disabled=false}
}
$("forgot-form").addEventListener("submit",e=>{e.preventDefault();send("/web/account/reset/request",
  {email:$("recovery-email").value,language:portalLanguage},e.currentTarget.querySelector("button"),
  "If your verified email is registered, a reset link will be sent.")});
$("reset-form").addEventListener("submit",e=>{e.preventDefault();if(!token)return;
  if($("new-password").value!==$("confirm-new").value){$("account-message").textContent=tr("Passwords do not match.");return}
  send("/web/account/reset/confirm",{token,password:$("new-password").value},e.currentTarget.querySelector("button"),
       "Password changed. Sign in with your new password.")});
$("confirm-verify").addEventListener("click",e=>{if(token)send("/web/account/verify/confirm",{token},e.currentTarget,
  "Email verified. You can now recover your password.")});
