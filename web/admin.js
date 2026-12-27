"use strict"
const $=s=>document.querySelector(s), msg=$('[role=status]')
let token=''
async function api(path,body){
 const res=await fetch('/api/'+path,{cache:'no-store',method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-Observer-Token':token},body:JSON.stringify(body)})
 const data=await res.json()
 if(!res.ok){if(res.status===401){$('form').hidden=false;$('section').hidden=true}throw Error(data.error)}
 return data
}
function action(fn){return async e=>{e.preventDefault();msg.textContent='';const b=e.currentTarget;b.disabled=true;try{await fn()}catch(err){msg.textContent=err.message}finally{b.disabled=false}}}
function make(tag,label,fn){const e=document.createElement(tag);e.textContent=label;if(fn)e.onclick=action(fn);return e}
async function refresh(){
 const {devices}=await api('manage/devices')
 $('#list').replaceChildren(...devices.map(d=>{
 const row=make('article','')
 row.append(make('strong',d.name),make('p',(!d.enabled?'已停用':d.online?'在线':'离线')+' · '+d.id+(d.lastSeen?' · 最近连接 '+new Date(d.lastSeen*1000).toLocaleString():'')),
 make('button','改名',async()=>{const name=prompt('电脑名称',d.name)?.trim();if(name){await api('manage/device',{device:d.id,name});await refresh()}}),
 make('button',d.enabled?'停用':'启用',async()=>{if(!d.enabled||confirm('停用后将停止接收新请求，已执行的任务不受影响。')){await api('manage/device',{device:d.id,enabled:!d.enabled});await refresh()}}))
 return row}))
}
async function start(){token=(await api('session')).token;$('form').hidden=true;$('section').hidden=false;await refresh()}
$('form').onsubmit=action(async()=>{await api('login',Object.fromEntries(new FormData($('form'))));$('form').reset();await start()})
$('#pair').onclick=action(async()=>{$('output').textContent=(await api('manage/pair',{})).code+' · 10 分钟内有效，仅限一次'})
$('#logout').onclick=action(async()=>{await api('logout',{});location.reload()})
$('#refresh').onclick=action(refresh)
start().catch(()=>{$('form').hidden=false})
