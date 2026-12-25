"use strict";
const $ = id => document.getElementById(id);
let staged;
chrome.storage.session.get("key").then(d => $("token").value = d.key || "");

function form(expected, answers) {
  const url = location.origin + location.pathname;
  if (location.protocol !== "https:" || (expected && expected !== url)) throw Error("Tab changed");
  const mapping = {name:"name", fullname:"name", email:"email", tel:"phone", phone:"phone",
    linkedin:"linkedin", linkedinurl:"linkedin", github:"github", githuburl:"github",
    city:"city", website:"website", url:"website"};
  const candidates = new Map();
  for (const el of document.querySelectorAll("input")) {
    if (!["text","email","tel","url"].includes(el.type) || el.disabled || el.readOnly ||
        !el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) || !el.getClientRects().length) continue;
    const keys = [el.name,el.autocomplete,el.labels?.[0]?.textContent,el.id,el.type]
      .map(s => (s || "").toLowerCase().replace(/[^a-z]/g,""));
    const key = keys.find(k => Object.hasOwn(mapping,k));
    if (key) {
      const field = mapping[key];
      candidates.set(field,candidates.has(field) ? null : el);
    }
  }
  const fields = [...candidates.keys()].filter(k => candidates.get(k));
  const filled=[];
  for(const [field,value] of Object.entries(answers || {})) {
    const el=candidates.get(field);
    if(!el || el.value || location.origin+location.pathname!==expected) continue;
    el.value=value;
    for(const event of ["input","change"]) el.dispatchEvent(new Event(event,{bubbles:true}));
    filled.push(field);
  }
  return {url,title:document.title.slice(0,250),fields,filled};
}
async function run(action) {
  const [tab] = await chrome.tabs.query({active:true,currentWindow:true});
  if (!tab?.url?.startsWith("https://")) throw Error("Open an HTTPS form first.");
  const target = {tabId:tab.id};
  if(action==="fill"){
    const draft=staged;
    staged=null;
    if (!draft || draft.tabId !== tab.id) throw Error("Inspect the page again.");
    const [r]=await chrome.scripting.executeScript({target:{...target,documentIds:[draft.doc]},
      func:form,args:[draft.url,draft.answers]});
    $("output").textContent="Filled: "+r.result.filled.join(", ")+". Review and submit manually.";
    return;
  }
  staged=null;
  const [r]=await chrome.scripting.executeScript({target,func:form,args:[null,null]});
  const {url,title,fields}=r.result;
  const key=$("token").value.trim();
  const response=await fetch("http://127.0.0.1:28491/api/v1/extension/"+action,
    {method:"POST",headers:{"Content-Type":"application/json","X-Extension-Key":key},
    body:JSON.stringify({url,title,fields})});
  const data=await response.json();
  if(!response.ok) throw Error(data.detail || "Request failed");
  await chrome.storage.session.set({key});
  if(data.answers){
    staged={url,doc:r.documentId,tabId:tab.id,answers:data.answers};
    $("fill").hidden=false;
  }
  $("output").textContent=url+"\n"+JSON.stringify(data.answers||data.fields,null,2);
}
for(const [button,action] of [["inspect","inspect"],["review","collect"],["fill","fill"]]){
  $(button).onclick=()=>{
    $("fill").hidden=true;
    run(action).catch(e=> $("output").textContent=e.message);
  };
}
