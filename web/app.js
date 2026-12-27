'use strict'

// The pressed state belongs to the original control, never to the layer opened by its click.
;(() => {
  let held
  function clearPress() {
    if (held) held.node.removeAttribute('data-touch-pressed')
    held = null
  }
  const passive = {capture:true, passive:true}
  document.addEventListener('pointerdown', e => {
    clearPress()
    if (!e.isPrimary || e.pointerType === 'mouse' || e.button !== 0) return
    const node = e.target.closest('button:enabled,a[href],summary,[role="button"]')
    if (!node || node.matches('[aria-disabled="true"]')) return
    held = {node, id:e.pointerId, x:e.clientX, y:e.clientY}
    node.setAttribute('data-touch-pressed','')
  }, passive)
  document.addEventListener('pointermove', e => {
    if (held && e.pointerId === held.id && Math.hypot(e.clientX-held.x, e.clientY-held.y)>10) clearPress()
  }, passive)
  for (const type of ['pointerup','pointercancel','lostpointercapture','visibilitychange','contextmenu']) {
    document.addEventListener(type, clearPress, passive)
  }
  window.addEventListener('blur', clearPress)
})()
const $=s=>document.querySelector(s)
const main=$('main'), room=$('#room'), input=$('textarea'), feed=$('#feed'), scrollArea=$('#scroll')
const paths={
 gear:'M10 2h4l.5 2.3 1.8.8 2-1.2 2.8 2.8-1.2 2 .8 1.8L23 11v2l-2.3.5-.8 1.8 1.2 2-2.8 2.8-2-1.2-1.8.8L14 22h-4l-.5-2.3-1.8-.8-2 1.2-2.8-2.8 1.2-2-.8-1.8L1 13v-2l2.3-.5.8-1.8-1.2-2 2.8-2.8 2 1.2 1.8-.8Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
 office:'M4 21V4a1 1 0 0 1 1-1h11a1 1 0 0 1 1 1v17M2 21h20M8 7h1m4 0h.1M8 11h1m4 0h.1M9 21v-5h3v5m5-12h3v12',
 home:'M3 10l9-7 9 7v9a2 2 0 0 1-2 2h-5v-7h-4v7H5a2 2 0 0 1-2-2z',
 monitor:'M4 4h16a2 2 0 0 1 2 2v10H2V6a2 2 0 0 1 2-2M12 16v4m-4 0h8',
 down:'M6 9l6 6 6-6',
 swap:'M3 7h18m-4-4 4 4-4 4M21 17H3m4-4-4 4 4 4',
 back:'M15 4l-8 8 8 8',tick:'M4 12l5 5 11-11',
 cross:'M5 5l14 14M19 5L5 19',enlarge:'M20 20l-5-5M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M7 10h6m-3-3v6',shrink:'M20 20l-5-5M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M7 10h6',
 panel:'M3 4h18v16H3zM9 4v16',menu:'M3 7h18M3 16h12',edit:'M13 5H4v15h15v-9M11 14l-2 1 1-3L19 3l2 2z',
 plus:'M12 4v16M4 12h16',up:'M12 20V4m-7 7 7-7 7 7',search:'M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0',
 more:'M5 12h.4m6.4 0h.4m6.4 0h.4',refresh:'M20 10a8 8 0 0 0-14-3L4 10m0-5v5h5M4 14a8 8 0 0 0 14 3l2-3m0 5v-5h-5',
 exit:'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5',chat:'M21 11a9 8 0 0 1-12 8l-6 1 1-5A9 8 0 1 1 21 11Z'
}
function icon(k){return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="'+(k==='more'?3:1.8)+'" stroke-linejoin="round" stroke-linecap="round"><path d="'+paths[k]+'"/></svg>'}
document.querySelectorAll('[data-icon]').forEach(b=>b.insertAdjacentHTML('afterbegin',icon(b.dataset.icon)))
const el=(tag,text='',c='')=>Object.assign(document.createElement(tag),{textContent:text,className:c})
const button=(text,click)=>Object.assign(el('button',text),{type:'button',onclick:click})
const uid=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('')
let token='',db,threads=[],pins=[],current='',page=[],generation=0,activeSync=0,editing='',maxRows=20
const sending=new Map(), sendErrors=new Map()
const desktopClient=Boolean(window.codexClient)
main.classList.toggle('desktop',desktopClient)
if (desktopClient) attachSidebarResize($('.sidebar-resizer'))

function attachSidebarResize(handle) {
  const rail = handle.parentElement;
  const key = 'sidebar.width.v1';
  const min = 184;
  const max = () => Math.max(min, Math.min(520, Math.floor(window.innerWidth * 0.48)));
  let drag = null;
  const events = new AbortController();
  const options = { signal: events.signal };
  function describe() {
    handle.setAttribute('aria-valuenow', String(rail.offsetWidth));
    handle.setAttribute('aria-valuemax', String(max()));
  }
  function resize(width) {
    const bounded = Math.round(Math.min(max(), Math.max(min, width)));
    rail.style.setProperty('--list-width', bounded + 'px');
  }
  function save() {
    try {
      const value = rail.style.getPropertyValue('--list-width');
      if (value) localStorage.setItem(key, String(parseInt(value, 10)));
      else localStorage.removeItem(key);
    } catch { /* A read-only profile can still resize the current window. */ }
  }
  try {
    const width = Number(localStorage.getItem(key));
    if (width >= min && width <= 520) rail.style.setProperty('--list-width', width + 'px');
  } catch { /* Use the responsive default. */ }
  handle.setAttribute('aria-valuemin', String(min));
  const observer = new ResizeObserver(describe);
  observer.observe(rail);
  window.addEventListener('resize', describe, options);
  handle.addEventListener('pointerdown', event => {
    if (event.button !== 0 || !event.isPrimary || drag) return;
    handle.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, start: event.clientX, width: rail.offsetWidth };
    handle.classList.add('is-resizing');
  }, options);
  handle.addEventListener('pointermove', event => {
    if (event.pointerId === drag?.id) resize(drag.width + event.clientX - drag.start);
  }, options);
  function finish(event) {
    if (event.pointerId !== drag?.id) return;
    drag = null;
    handle.classList.remove('is-resizing');
    save();
  }
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    handle.addEventListener(type, finish, options);
  }
  function reset() {
    rail.style.removeProperty('--list-width');
    save();
  }
  handle.addEventListener('dblclick', reset, options);
  handle.addEventListener('keydown', event => {
    if (event.key === 'Enter') return reset();
    const targets = { ArrowLeft: rail.offsetWidth - 12, ArrowRight: rail.offsetWidth + 12,
      Home: min, End: max() };
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    resize(targets[event.key]);
    save();
  }, options);
  return () => {
    observer.disconnect();
    events.abort();
  };
}

const drafts=new Map(), pending=new Map()
const phoneClient=/Android|CodexDeskAndroid\/|iPhone|iPad/i.test(navigator.userAgent)
const mobile=matchMedia(desktopClient?'not all':phoneClient?'all':'(max-width:760px)')
function updateSidebarLayout(){
  main.classList.toggle('mobile',mobile.matches)
  main.classList.remove('drawer','compact')
}
updateSidebarLayout()
mobile.addEventListener('change',updateSidebarLayout)
const selected=id=>threads.find(t=>t.id===id)
function note(text=''){ $('#notice').hidden=!text;$('#notice').textContent=text }
function gate(message=''){
  cancelSwipe()
  $('#accountPage').hidden=true
  clearInterval(runTicker);detailUnavailable=false
  clearTimeout(queueTimer)
  resumePending=false;away=false
  generation++;token='';main.hidden=true;$('#gate').hidden=false;$('#error').textContent=message
  document.querySelectorAll('dialog[open]').forEach(x=>x.close())
  sharedRows=[];sharedRevision='';stopFeed?.abort()
  clearPhotos();$('#files').replaceChildren()
  feed.replaceChildren();$('nav').replaceChildren();input.value='';current='';page=[];threads=[];drafts.clear();pending.clear();sending.clear();sendErrors.clear();replyHTML.retain([])
  clearTimeout(draftTimer);db?.close();db=null
}
let machine='',machines=[],account='',switching=false
const scoped = path => /^(threads|detail|uploads|messages|handoff)([/?]|$)/.test(path)
const address = path => '/api/'+path+(scoped(path)?(path.includes('?')?'&':'?')+'device='+encodeURIComponent(machine):'')
const switcher=$('#computers')
{
  const panel=$('#accountPage'),settings=$('#settings')
  $('aside .checkUpdate').remove()
  settings.replaceChildren($('#avatar'),$('#identity'))
  for(const action of [$('#reload'),$('#out')]){
    panel.querySelector('.accountActions').append(action)
    action.append(action.getAttribute('aria-label'))
    action.addEventListener('click',leaveMine)
  }
  $('aside footer').append(settings,$('#computer'))
  settings.hidden=false
  settings.onclick=()=>{
    $('#accountName').textContent=account
    drawer(false)
    main.hidden=true
    panel.hidden=false
    $('#settingsTitle').focus()
  }
  $('#backMine').onclick=leaveMine
}
function leaveMine(){
  if($('#accountPage').hidden)return
  $('#accountPage').hidden=true
  main.hidden=!token
  followQueue()
  syncOnReturn()
}
function shortComputerName(device){
  return device.name.replace(/^(公司|家里)电脑$/,'$1')
}
function computerStatus(device){
  return device.name+' · '+(device.online?'在线':'离线')
}
const hostButton=$('#computer')
const choices=switcher.querySelector('div')
function showComputer(){
  const item=machines.find(d=>d.id===machine)
  const other=desktopClient&&machines.length===2&&machines.find(d=>d.id!==machine)
  const picker=!desktopClient||machines.length>2
  const label=other?'切换到'+other.name:picker?'切换电脑':'当前主机'
  hostButton.title=item?label+' · '+computerStatus(item):label
  hostButton.setAttribute('aria-label',hostButton.title)
  if(picker)hostButton.setAttribute('aria-haspopup','dialog')
  else hostButton.removeAttribute('aria-haspopup')
  hostButton.dataset.online=String(Boolean(item?.online))
  hostButton.replaceChildren(el('span',item?shortComputerName(item):'选择电脑'))
  if(picker||other)hostButton.insertAdjacentHTML('beforeend',icon(other?'swap':'down'))
  if(switcher.open)renderComputers()
}
function renderComputers(){
  // Presence refreshes also run while the picker is open. Keep focus and scroll stable.
  const rows=Array.from(choices.children)
  const buttons=machines.map(d=>{
    const current=d.id===machine
    const row=rows.find(b=>b.dataset.device===d.id)||button('',()=>switchComputer(d))
    row.dataset.device=d.id
    row.dataset.online=String(Boolean(d.online))
    row.setAttribute('aria-current',String(current))
    row.setAttribute('aria-label',computerStatus(d))
    if(desktopClient){
      row.textContent=(current?'✓ ':'')+(d.online?'🟢 ':'○ ')+computerStatus(d)
    }else if(row.dataset.name!==d.name){
      const name=shortComputerName(d)
      row.dataset.name=d.name
      const mark=el('span','','machine-icon')
      mark.innerHTML=icon(name==='公司'?'office':name==='家里'?'home':'monitor')
      row.replaceChildren(mark,el('span',name,'machine-name'))
      row.insertAdjacentHTML('beforeend',icon('tick'))
    }
    return row
  })
  if(!buttons.length){choices.replaceChildren(el('p','暂无可用电脑'));return}
  if(rows.length!==buttons.length||buttons.some((btn,i)=>btn!==rows[i]))choices.replaceChildren(...buttons)
}
function placeSwitcher(){
  if(!switcher.open||desktopClient)return
  const rect=hostButton.getBoundingClientRect()
  switcher.style.right=Math.max(10,innerWidth-rect.right)+'px'
  switcher.style.bottom=Math.max(10,innerHeight-rect.top+8)+'px'
}
if(!desktopClient){
  switcher.classList.add('phone-picker')
  const close=switcher.querySelector('button')
  close.setAttribute('aria-label','关闭')
  close.innerHTML=icon('cross')
  switcher.addEventListener('click',event=>{
    if(event.target!==switcher)return
    const r=switcher.getBoundingClientRect()
    if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)switcher.close()
  })
  switcher.addEventListener('close',()=>hostButton.setAttribute('aria-expanded','false'))
  window.addEventListener('resize',placeSwitcher)
}
async function machinesForUser(){
  const data=await api('devices')
  machines=data.devices
  const preferred=localStorage.getItem('computer:'+account)||data.default
  if(!machine) machine=machines.find(x=>x.id===preferred)?.id||machines[0]?.id||''
  showComputer()
  if(!machine)throw Error('暂无可用电脑，请在管理页面配对或启用电脑')
  return data
}
async function switchComputer(d){
  if(switcher.open)switcher.close()
  if(!d||d.id===machine||switching)return
  if(sending.size||delivering)return note('请等当前消息提交后再切换电脑')
  switching=true
  captureInput();await store('drafts',Array.from(drafts.entries()))
  localStorage.setItem('computer:'+account,d.id)
  location.reload()
}
hostButton.onclick=async()=>{
  if(switching||switcher.open)return
  if(!desktopClient){
    renderComputers()
    switcher.showModal()
    placeSwitcher()
    hostButton.setAttribute('aria-expanded','true')
  }
  try{await machinesForUser()}catch(e){
    note(e.message)
    if(desktopClient)return
  }
  if(!desktopClient||!token||switching||machines.length<2)return
  if(machines.length===2)return switchComputer(machines.find(d=>d.id!==machine))
  renderComputers()
  switcher.showModal()
}
switcher.querySelector('button').onclick=()=>switcher.close()
async function api(path,body,signal){
  if(scoped(path)&&!machine)throw Error('请先选择电脑')
  const options={signal,cache:'no-store',headers:{'X-Observer-Token':token}}
  if(body){options.method='POST';options.headers['Content-Type']='application/json';options.body=JSON.stringify(body)}
  let res
  try{res=await fetch(address(path),options)}catch{throw Error('连接中断，请检查网络')}
  if(res.status===401 && path!=='login' && token===options.headers['X-Observer-Token'])gate(token?'登录已过期，请重新登录':'')
  const data=await res.json().catch(()=>({error:'服务暂不可用'}))
  if(!res.ok||data.error)throw Error(data.error||'请求失败')
  return data
}
function openDB(name){
  return new Promise((resolve,reject)=>{
    const q=indexedDB.open('desk-office-'+name,1)
    q.onupgradeneeded=()=>q.result.createObjectStore('data')
    q.onsuccess=()=>resolve(q.result);q.onerror=()=>reject(q.error)
  })
}
async function store(key,value){
  if(!db)return
  try{
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction('data',value===undefined?'readonly':'readwrite')
      const table=tx.objectStore('data')
      const op=value===undefined?table.get(key):table.put(value,key)
      tx.oncomplete=()=>resolve(op.result);tx.onabort=()=>reject(tx.error)
    })
  }catch{note('本机存储不可用，本次内容可能无法保存')}
}
async function start(){
  const session=await api('session')
  token=session.token
  $('#identity').textContent=session.username;$('#avatar').textContent=session.username[0].toUpperCase()
  account=session.username
  machine='';machines=[]
  let config
  try{config=await machinesForUser();localStorage.setItem('machines:'+account,JSON.stringify(config))}
  catch(err){
    if(!token||!err.message.includes('连接中断'))throw err
    config=JSON.parse(localStorage.getItem('machines:'+account)||'null')
    if(!config)throw err
    machines=config.devices.map(d=>({...d,online:false}))
    machine=machines.find(d=>d.id===localStorage.getItem('computer:'+account))?.id||config.default
    showComputer()
  }
  try{db=await openDB(machine===config.default?session.username:session.username+'@'+machine);navigator.storage?.persist?.().catch(()=>{})}catch{}
  $('#gate').hidden=true;main.hidden=false
  for(const [key,value] of await store('drafts')||[])drafts.set(key,value)
  // Retain drafts across restarts. An accepted send removes its own draft.
  const list=await store('list')
  if(list)useList(list)
  sharedRows=await store('handoff')||[]
  sharedRevision=''
  choose('',true)
  void pollShared()
  await refresh()
  void drain()
}
$('#login').onsubmit=async e=>{
  e.preventDefault()
  const f=e.currentTarget,b=f.querySelector('button')
  if(b.disabled)return
  b.disabled=true;$('#error').textContent=''
  try{
    await api('login',Object.fromEntries(new FormData(f)));f.reset();await start()
  }catch(err){$('#error').textContent=err.message}
  finally{b.disabled=false}
}
$('#out').onclick=async()=>{try{await api('logout',{});gate();location.reload()}catch(e){note(e.message);drawer(false)}}
// Keep the list's right edge and the conversation's left edge together.
const lessMotion=matchMedia('(prefers-reduced-motion: reduce)')
function revealContent(node){
  if(!node||lessMotion.matches||!node.animate||!mobile.matches)return
  node.animate([{opacity:.65},{opacity:1}],{duration:145,easing:'cubic-bezier(.2,.75,.25,1)'})
}
function connectPanels(shell){
  const rail=shell.querySelector('aside'),room=shell.querySelector('#room'),shade=shell.querySelector('#遮罩')
  if(desktopClient)return ()=>{}
  let drag=null
  function resetDrag(){
    if(drag?.active){
      shell.classList.remove('dragging')
      rail.style.removeProperty('transform')
      room.style.removeProperty('transform')
      shade.style.removeProperty('transform')
      shade.style.removeProperty('opacity')
    }
    drag=null
  }
  shell.addEventListener('touchstart',e=>{
    resetDrag()
    if(!mobile.matches||e.touches.length!==1||document.querySelector('dialog[open]')||!window.getSelection().isCollapsed)return
    if(e.target.closest('input,textarea,select,[contenteditable],#composer,#find,pre,.tableScroll,.table-scroll,details[open]'))return
    const t=e.touches[0]
    drag={id:t.identifier,x:t.clientX,y:t.clientY,last:t.clientX,time:e.timeStamp,speed:0,open:shell.classList.contains('drawer')}
  },{passive:true})
  shell.addEventListener('touchmove',e=>{
    const d=drag,t=e.touches[0]
    if(!d)return
    if(e.touches.length!==1||t.identifier!==d.id||!window.getSelection().isCollapsed||d.open!==shell.classList.contains('drawer'))return resetDrag()
    const dx=t.clientX-d.x,dy=Math.abs(t.clientY-d.y)
    if(!d.active){
      if(Math.max(Math.abs(dx),dy)<8)return
      if(Math.abs(dx)<dy*1.5)return resetDrag()
      const rect=rail.getBoundingClientRect()
      if(!rect.width||(dx<0&&rect.right<=0)||(dx>0&&rect.left>=0))return resetDrag()
      d.edge=rect.right
      d.width=rect.width
      d.active=true
      shell.classList.add('dragging')
    }
    if(e.cancelable)e.preventDefault()
    const edge=Math.max(0,Math.min(d.width,d.edge+dx))
    const progress=edge/d.width
    const shift='translate3d('+edge+'px,0,0)'
    rail.style.transform='translate3d('+(edge-d.width)+'px,0,0)'
    room.style.transform=shift+' scale('+(lessMotion.matches?1:1-.038*progress)+')'
    shade.style.transform=shift
    shade.style.opacity=String(progress)
    const dt=e.timeStamp-d.time
    if(dt>0)d.speed=(t.clientX-d.last)/dt
    d.last=t.clientX
    d.time=e.timeStamp
  },{passive:false})
  shell.addEventListener('touchend',e=>{
    const d=drag,t=e.changedTouches[0]
    if(!d?.active||!t||t.identifier!==d.id||e.touches.length||!mobile.matches||document.querySelector('dialog[open]')||!window.getSelection().isCollapsed)return resetDrag()
    if(e.cancelable)e.preventDefault()
    const dx=t.clientX-d.x
    const quick=Math.abs(dx)>=40&&e.timeStamp-d.time<100&&Math.abs(d.speed)>.55
    if(d.open===shell.classList.contains('drawer'))shell.classList.toggle('drawer',quick?d.speed>0:d.edge+dx>=d.width/2)
    resetDrag()
  })
  shell.addEventListener('touchcancel',resetDrag,{passive:true})
  shell.addEventListener('contextmenu',resetDrag)
  return resetDrag
}
const cancelSwipe=connectPanels(main)
document.addEventListener('visibilitychange',cancelSwipe)
window.addEventListener('resize',cancelSwipe)
function drawer(on){
  if(desktopClient)return
  cancelSwipe()
  main.classList.toggle('drawer',mobile.matches&&on)
  main.classList.toggle('compact',!mobile.matches&&!on)
}
$('#open').onclick=()=>drawer(true)
$('#遮罩').onclick=$('#close').onclick=()=>drawer(false)

window.goBack=()=>{
  if($('#updateOffer').open){$('#updateOffer').close();return true}
  const d=$('#photoEditor[open]')||$('dialog[open]')
  if(d){d.close();return true}
  if(!$('#accountPage').hidden){leaveMine();return true}
  if(main.classList.contains('drawer')){drawer(false);return true}
  if(current){choose('');return true}
  return false
}
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('dialog[open]')){leaveMine();drawer(false)}})
// Cloud snapshots include the sends waiting behind an active Codex turn.
// Acknowledge a revision only after merging it into this device's local inbox.
let sharedRows=[],sharedRevision='',stopFeed,pollTimer
function mergeThreads(){
  for(const r of sharedRows){
    if(!selected(r.threadId))threads.unshift({id:r.threadId,title:r.text.slice(0,60)||'图片消息',provisional:true})
  }
}
function useList(data){threads=data.threads;pins=data.panelPins;mergeThreads();list()}
function inboxFor(id){
  const known=new Set(page.flatMap(t=>t.events.map(e=>e.clientId)))
  const local=pending.get(id)||[]
  const rows=sharedRows.filter(r=>r.threadId===id&&!known.has(r.clientId)&&r.requestId!==sending.get(id)?.id)
  return [...rows.map(r=>({...r,images:r.imageIds.map(id=>({id})),note:({sync:'正在同步到其他客户端…',queued:'已排队，等待 Codex 执行',unknown:'投递结果待确认，请先同步查看'})[r.phase]})),
    ...local.filter(p=>!rows.some(r=>r.clientId===p.clientId)&&(!p.clientId||!known.has(p.clientId)))]
}
async function pollShared(){
  clearTimeout(pollTimer)
  if(!machine||!token||document.hidden||stopFeed)return
  const origin=machine, login=token, controller=new AbortController()
  stopFeed=controller
  let delay=100
  const timeout=setTimeout(()=>controller.abort(),12000)
  try{
    const data=await api('handoff',{revision:sharedRevision},controller.signal)
    if(!data.revision){delay=15000;return}
    if(origin!==machine||login!==token)return
    if(data.rows){
      const changed=[...sharedRows,...data.rows].some(r=>r.threadId===current)
      sharedRows=data.rows
      threads=threads.filter(t=>!t.provisional||sharedRows.some(r=>r.threadId===t.id))
      mergeThreads();list()
      if(changed&&current){
        const atBottom=scrollArea.scrollHeight-scrollArea.clientHeight-scrollArea.scrollTop<48
        render(atBottom)
      }
      await store('handoff',sharedRows)
      if(origin!==machine||login!==token)return
      if(changed&&current){void sync(false,true);followQueue()}
      delay=0
    }
    sharedRevision=data.revision
  }catch{delay=2000}
  finally{
    clearTimeout(timeout)
    stopFeed=null
    if(token&&!document.hidden)pollTimer=setTimeout(pollShared,delay)
  }
}
document.addEventListener('visibilitychange',()=>document.hidden?stopFeed?.abort():void pollShared())
window.addEventListener('online',pollShared)
// A foreground transition can fire pageshow, visibilitychange and focus together.
let away=false,resumePending=false
function leaveApp(){
  if(token&&!main.hidden)away=true
}
function enterApp(){
  if(!away||document.hidden||!token||main.hidden)return
  away=false
  resumePending=true
  syncOnReturn()
}
function syncOnReturn(){
  if(!resumePending||away||document.hidden||!token||main.hidden)return
  // Only the current detail refresh and list refresh serialize foreground checks.
  if(activeSync||$('#reload').disabled)return
  resumePending=false
  refresh(true)
  if(current)sync(false,true)
}
document.addEventListener('visibilitychange',()=>document.hidden?leaveApp():enterApp())
window.addEventListener('pagehide',leaveApp)
window.addEventListener('pageshow',enterApp)
const remoteApp=navigator.userAgent.includes('CodexDeskAndroid/')
if(remoteApp){
  window.addEventListener('blur',leaveApp)
  window.addEventListener('focus',enterApp)
}
async function refresh(automatic=false){
  const sessionToken=token
  $('#reload').disabled=true
  try{
    const data=await api('threads')
    if(!token||token!==sessionToken)return
    useList(data);await store('list',data)
    if(!automatic)note()
  }catch(e){if(token===sessionToken)note(e.message)}
  finally{$('#reload').disabled=false;syncOnReturn()}
}
$('#reload').onclick=()=>refresh()
$('#find input').oninput=list
function list(){
  const nav=$('nav'),recent=$('#recent'),search=$('#find input').value.trim().toLowerCase()
  nav.replaceChildren();recent.replaceChildren()
  const grouped=[['置顶',pins.map(selected).filter(Boolean)],['最近对话',threads.filter(t=>!pins.includes(t.id))]]
  for(const [title,items] of grouped){
    let header=false
    for(const t of items){
      if(!t.title.toLowerCase().includes(search))continue
      if(!header){nav.append(el('h3',title));header=true}
      const row=el('div','','row'+(t.id===current?' active':''))
      const open=button('',()=>choose(t.id))
      open.append(el('span',t.title));open.title=t.title
      const focused=t.id===current
      const pendingHere=focused ? inboxFor(t.id).length>0 : sharedRows.some(r=>r.threadId===t.id)||pending.get(t.id)?.length
      const running=focused && page.length ? runningTurn(page.at(-1)) : runningTurn(t)
      if(running && focused && detailUnavailable)open.append(threadBadge('waiting','等待同步'))
      else if(running)open.append(threadBadge('running',pendingHere?'执行中，有消息排队':'执行中'))
      else if(sendErrors.has(t.id))open.append(threadBadge('error','发送异常'))
      else if(pendingHere||sending.has(t.id))open.append(threadBadge('waiting','待处理'))
      const more=button('',()=>options(t.id,more))
      more.innerHTML=icon('more');more.setAttribute('aria-label','对话设置')
      row.append(open,more);nav.append(row)
    }
  }
  if(!nav.children.length)nav.append(el('h3',search?'没有找到相关对话':'暂无对话'))
  if(threads.length)recent.append(el('h3','继续最近的对话'))
  for(const t of threads.slice(0,3)){
    const b=button('',()=>choose(t.id));b.innerHTML=icon('chat');b.append(el('span',t.title));recent.append(b)
  }
  $('#title').textContent=selected(current)?.title||'Codex 随行'
}
function options(id,anchor){
  if(!selected(id))return
  editing=id
  const menu=$('#options'),box=anchor.getBoundingClientRect()
  $('#pin').textContent=pins.includes(id)?'取消置顶':'置顶'
  menu.showModal()
  const w=menu.offsetWidth,h=menu.offsetHeight
  const top=box.bottom+6+h<=innerHeight-10?box.bottom+6:box.top-h-6
  menu.style.left=Math.max(10,Math.min(box.right-w,innerWidth-w-10))+'px'
  menu.style.top=Math.max(10,Math.min(top,innerHeight-h-10))+'px'
}
$('#title').onclick=()=>options(current,$('#title'))
$('#options').onclick=e=>{
  if(e.target!==e.currentTarget)return
  const b=e.currentTarget.getBoundingClientRect()
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)e.currentTarget.close()
}
$('#editName').onclick=()=>{
  $('#options').close()
  const thread=selected(editing)
  if(!thread)return
  const field=$('#rename input')
  field.value=thread.title
  $('#nameDialog').showModal()
  field.focus()
  field.select()
}
document.querySelectorAll('.cancel').forEach(b=>b.onclick=()=>b.closest('dialog').close())
async function update(pin){
  const id=editing,title=pin?'':$('#rename input').value.trim()
  if(!pin&&!title)return
  $(pin?'#options':'#nameDialog').close()
  try{
    const r=await api('threads/'+(pin?'pin':'rename'),{threadId:id,requestId:uid(),...(pin?{pinned:!pins.includes(id)}:{title})})
    if(r.status==='unknown')throw Error(r.note)
    if(pin)pins=r.panelPins
    else if(selected(id))selected(id).title=title
    list();await store('list',{threads,panelPins:pins})
  }catch(e){drawer(false);note(e.message)}
}
$('#rename').onsubmit=e=>{e.preventDefault();update(false)}
$('#pin').onclick=()=>update(true)
// The database is scoped to this user and computer. The empty key is the
// unsent new conversation, separate from all existing threads.
let draftTimer
function saveDrafts(){
  clearTimeout(draftTimer)
  if(db && token)void store('drafts',[...drafts].filter(([,d])=>d.text||d.files.length))
}
function captureInput(){
  const d=draft()
  if(d.text!==input.value){d.text=input.value;d.id=uid()}
}
window.addEventListener('pagehide',saveDrafts)
document.addEventListener('visibilitychange',()=>{if(document.hidden)saveDrafts()})
function draft(id=current){
  if(!drafts.has(id))drafts.set(id,{text:'',files:[],id:uid()})
  return drafts.get(id)
}
// Keep only recent originals in memory. Persist small previews with this account's local history.
const photoTiles=new Map(), originals=new Map(), downloads=new Map()
const picture=$('#picture'), large=picture.querySelector('canvas'), zoom=$('#zoom')
const nearby=new IntersectionObserver(entries=>{
  for(const {target,isIntersecting} of entries){
    if(!isIntersecting||!target.isConnected)continue
    nearby.unobserve(target)
    target.loadPreview()
  }
},{root:scrollArea,rootMargin:'240px 0px'})
function clearPhotos(){
  nearby.disconnect();photoTiles.clear();originals.clear()
  for(const request of downloads.values())request.controller.abort()
  downloads.clear()
}
function rememberPhoto(id,blob){
  originals.set(id,blob)
  let bytes=0
  for(const [key,value] of Array.from(originals).reverse()){
    bytes+=value.size
    if(bytes>24*1024*1024)originals.delete(key)
  }
}
async function original({file,id}){
  if(file)return file
  if(!id)throw Error('无效图片')
  if(originals.has(id))return originals.get(id)
  if(!downloads.has(id)){
    const controller=new AbortController()
    const timer=setTimeout(()=>controller.abort(),40000)
    const promise=fetch(address('uploads?id='+encodeURIComponent(id)),{signal:controller.signal,cache:'no-store'})
      .then(async response=>{
        if(!response.ok)throw Error('图片未找到')
        const blob=await response.blob()
        if(controller.signal.aborted)throw Error('已取消')
        rememberPhoto(id,blob)
        return blob
      }).finally(()=>{
        clearTimeout(timer)
        if(downloads.get(id)?.controller===controller)downloads.delete(id)
      })
    downloads.set(id,{controller,promise})
  }
  return downloads.get(id).promise
}
async function drawPhoto(canvas,blob,limit){
  const bitmap=await createImageBitmap(blob)
  try{
    const ratio=Math.min(1,limit/Math.max(bitmap.width,bitmap.height))
    canvas.width=Math.max(1,Math.round(bitmap.width*ratio))
    canvas.height=Math.max(1,Math.round(bitmap.height*ratio))
    canvas.getContext('2d').drawImage(bitmap,0,0,canvas.width,canvas.height)
  }finally{bitmap.close()}
}
async function copyPhotoMenu(event,photo){
  event.preventDefault()
  const owner=db
  try{
    if(!await window.codexClient.photoMenu()||owner!==db)return
    // Decode the original attachment, never the cropped preview tile.
    const source=await original(photo)
    const canvas=el('canvas')
    await drawPhoto(canvas,source,Infinity)
    const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
    canvas.width=0
    const data=new Uint8Array(await png.arrayBuffer())
    if(owner!==db)return
    if(!await window.codexClient.copyPhoto(data))throw Error()
  }catch{
    if(picture.open)photoStatus.textContent='图片复制失败，请重试'
    else note('图片复制失败，请重试')
  }
}
function photoButton(photo){
  const btn=button('',()=>{
    if(photo.file)return reviewPhotos([],draft().files.indexOf(photo.file))
    if(btn.classList.contains('failed'))return btn.loadPreview()
    viewPhoto(photo,btn)
  })
  if(desktopClient)btn.oncontextmenu=e=>copyPhotoMenu(e,photo)
  btn.className='image loading'
  btn.setAttribute('aria-label','查看大图')
  btn.loadPreview=async()=>{
    btn.className='image loading';btn.textContent=''
    const canvas=el('canvas'),key='thumb:'+photo.id,owner=db
    try{
      const saved=photo.id&&await store(key)
      if(!btn.isConnected)return
      await drawPhoto(canvas,saved||await original(photo),photo.file?180:640)
      if(!btn.isConnected)return
      const bottom=scrollArea.scrollHeight-scrollArea.clientHeight-scrollArea.scrollTop<40
      const before=btn.getBoundingClientRect()
      btn.append(canvas);btn.className='image'
      btn.setAttribute('aria-label','查看大图')
      if(feed.contains(btn)){
        if(bottom)scrollArea.scrollTop=scrollArea.scrollHeight
        else if(before.bottom<scrollArea.getBoundingClientRect().top)
          scrollArea.scrollTop+=btn.getBoundingClientRect().height-before.height
      }
      if(!saved&&photo.id&&owner)canvas.toBlob(blob=>{
        if(blob&&owner===db)store(key,blob)
      },'image/webp',.85)
    }catch{
      btn.className='image failed';btn.textContent='重试'
      btn.setAttribute('aria-label','重新加载图片')
    }
  }
  if(photo.file)queueMicrotask(btn.loadPreview)
  else nearby.observe(btn)
  return btn
}

// The viewer owns its gestures, so panning a screenshot cannot open the thread drawer.
const stage=$('#photoStage'),strip=$('#photoStrip'),checkPhoto=$('#checkPhoto'),confirmPhotos=$('#confirmPhotos')
const photoStatus=picture.querySelector('[role=status]')
let review=null,swipeStart=null,slideMotion=null
checkPhoto.innerHTML=icon('tick')
function reviewPhotos(added,index){
  const owner=draft(),files=owner.files.concat(added)
  if(!files[index])return
  const chosen=files.map((_,i)=>i).slice(0,4)
  review={owner,files,chosen,index,failed:new Set()}
  picture.classList.add('reviewing')
  picture.querySelector('.cancel').innerHTML=icon('back')
  strip.replaceChildren()
  files.forEach((file,i)=>{
    const tile=button('',()=>focusPhoto(i))
    tile.setAttribute('aria-label','查看第 '+(i+1)+' 张')
    strip.append(tile)
  })
  picture.showModal()
  focusPhoto(index)
  if(files.length>1)loadStrip(review)
}
const editPhoto=$('#editPhoto')
editPhoto.onclick=()=>{
  if(!review||editPhoto.disabled||!large.width)return
  const session=review,index=session.index
  editDraftImage(large,session.files[index],file=>{
    if(session!==review||!picture.open||session.index!==index)return
    session.files[index]=file
    if(!session.chosen.includes(index)&&session.chosen.length<4)session.chosen.push(index)
    const tile=strip.children[index]
    tile.replaceChildren()
    focusPhoto(index)
    if(session.files.length>1)loadTile(session,index,file)
  })
}
async function loadTile(session,i,file){
  const tile=strip.children[i],canvas=el('canvas')
  try{
    await drawPhoto(canvas,file,144)
    if(session===review&&session.files[i]===file)tile.replaceChildren(canvas)
  }catch{if(session===review&&session.files[i]===file)tile.textContent='!'}
}
async function loadStrip(session){
  for(const [i,file] of session.files.entries()){
    if(session!==review)return
    await loadTile(session,i,file)
  }
}

function updateReview(){
  const {files,index,chosen,failed}=review
  $('#photoCount').textContent=(index+1)+' / '+files.length
  checkPhoto.setAttribute('aria-pressed',String(chosen.includes(index)))
  checkPhoto.disabled=failed.has(index)
  confirmPhotos.textContent=chosen.length?'完成 ('+chosen.length+')':'完成'
  confirmPhotos.disabled=!chosen.length
  Array.from(strip.children).forEach((tile,i)=>{
    tile.setAttribute('aria-current',String(i===index))
    const order=chosen.indexOf(i)
    if(order===-1)delete tile.dataset.order
    else tile.dataset.order=order+1
  })
}
function focusPhoto(index){
  if(!review||!review.files[index])return
  review.index=index
  updateReview()
  const tile=strip.children[index]
  strip.scrollLeft=tile.offsetLeft-strip.offsetLeft-(strip.clientWidth-tile.offsetWidth)/2
  viewPhoto({file:review.files[index]},tile)
}
checkPhoto.onclick=()=>{
  const {chosen,index}=review
  const pos=chosen.indexOf(index)
  if(pos!==-1)chosen.splice(pos,1)
  else if(chosen.length<4)chosen.push(index)
  else {photoStatus.textContent='最多选 4 张，请先取消一张';return}
  photoStatus.textContent=''
  updateReview()
}
confirmPhotos.onclick=()=>{
  if(!review||!review.chosen.length)return
  const {owner,files,chosen}=review
  picture.close()
  if(draft()!==owner)return
  owner.files=chosen.map(i=>files[i]);owner.id=uid()
  displayDraft()
}
picture.addEventListener('keydown',e=>{
  if(review&&scale===1&&['ArrowLeft','ArrowRight'].includes(e.key)){
    e.preventDefault();focusPhoto(review.index+(e.key==='ArrowRight'?1:-1))
  }
})
let scale=1,panX=0,panY=0,viewId=0
const fingers=new Map()
function transformPhoto(next=1,x=0,y=0){
  scale=Math.max(1,Math.min(6,next))
  const bound=(value,max)=>Math.sign(value)*Math.min(Math.abs(value),Math.max(0,max/2))
  panX=bound(x,large.clientWidth*scale-stage.clientWidth)
  panY=bound(y,large.clientHeight*scale-stage.clientHeight)
  large.style.transform='translate('+panX+'px,'+panY+'px) scale('+scale+')'
  if(zoom.getAttribute('aria-pressed')!==String(scale>1)){
    zoom.innerHTML=icon(scale>1?'shrink':'enlarge')
    zoom.setAttribute('aria-pressed',String(scale>1))
    zoom.setAttribute('aria-label',scale>1?'还原图片':'放大图片')
  }
}
async function viewPhoto(photo,btn){
  if(desktopClient)large.oncontextmenu=e=>copyPhotoMenu(e,photo)
  editPhoto.disabled=true
  const seq=++viewId,thumb=btn.querySelector('canvas')
  fingers.clear();swipeStart=null
  large.width=thumb?.width||0;large.height=thumb?.height||0
  if(thumb)large.getContext('2d').drawImage(thumb,0,0)
  photoStatus.textContent=thumb?'':'正在加载…'
  if(!picture.open)picture.showModal()
  transformPhoto()
  try{
    const canvas=el('canvas')
    await drawPhoto(canvas,await original(photo),4096)
    if(!picture.open||seq!==viewId)return
    photoStatus.textContent=''
    large.width=canvas.width;large.height=canvas.height
    large.getContext('2d').drawImage(canvas,0,0)
    canvas.width=0
    editPhoto.disabled=!review
    transformPhoto(scale,panX,panY)
  }catch{
    if(!picture.open||seq!==viewId)return
    if(review){
      review.failed.add(review.index)
      review.chosen=review.chosen.filter(i=>i!==review.index)
      updateReview()
      photoStatus.textContent='无法打开这张图片'
    }else photoStatus.textContent='原图加载失败，当前为预览图'
  }
}
picture.onclose=()=>{
  if(picture.open)return
  $('#photoEditor')?.close()
  large.oncontextmenu=null
  viewId++;fingers.clear();large.width=0;large.height=0
  review=null;swipeStart=null;strip.replaceChildren();picture.classList.remove('reviewing')
  picture.querySelector('.cancel').innerHTML=icon('cross')
}
picture.onclick=e=>{if(!review&&(e.target===stage||e.target===picture))picture.close()}
zoom.onclick=()=>transformPhoto(scale>1?1:2.5)
window.addEventListener('resize',()=>{if(picture.open)transformPhoto(scale,panX,panY)})
function gesture(){
  const [a,b=a]=fingers.values()
  const rect=stage.getBoundingClientRect()
  return {x:(a.clientX+b.clientX-rect.width)/2-rect.left,y:(a.clientY+b.clientY-rect.height)/2-rect.top,
    distance:Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY)}
}
stage.onpointerdown=e=>{
  if(e.button!==0||fingers.size>=2)return
  slideMotion?.cancel()
  e.target.setPointerCapture(e.pointerId)
  swipeStart=review&&scale===1&&!fingers.size?e:null
  fingers.set(e.pointerId,e)
}
stage.onpointermove=e=>{
  if(!fingers.has(e.pointerId))return
  if(swipeStart){
    const dx=e.clientX-swipeStart.clientX
    if(Math.abs(dx)>Math.abs(e.clientY-swipeStart.clientY))
      large.style.transform='translateX('+dx*(review.files[review.index-Math.sign(dx)] ? .85 : .16)+'px)'
    return
  }
  const prev=gesture()
  fingers.set(e.pointerId,e)
  const now=gesture()
  const next=prev.distance?Math.max(1,Math.min(6,scale*now.distance/prev.distance)):scale
  transformPhoto(next,now.x+(panX-prev.x)*next/scale,now.y+(panY-prev.y)*next/scale)
}
stage.onpointerup=stage.onpointercancel=stage.onlostpointercapture=e=>{
  if(!fingers.delete(e.pointerId)||!swipeStart)return
  const dx=e.clientX-swipeStart.clientX,dy=e.clientY-swipeStart.clientY
  swipeStart=null
  const next=review.index-Math.sign(dx)
  const change=e.type==='pointerup'&&Math.abs(dx)>Math.max(42,Math.abs(dy)*1.35)&&review.files[next]
  const from=large.style.transform
  if(change)focusPhoto(next)
  else transformPhoto()
  if(Math.abs(dx)>5&&large.animate&&!lessMotion.matches){
    slideMotion=large.animate([{transform:change?'translateX('+(-Math.sign(dx)*30)+'px)':from},{transform:'none'}],{duration:150,easing:'ease-out'})
  }
}
large.ondblclick=e=>{
  if(scale>1)return transformPhoto()
  const rect=stage.getBoundingClientRect()
  transformPhoto(2.5,(rect.left+rect.width/2-e.clientX)*1.5,(rect.top+rect.height/2-e.clientY)*1.5)
}

function displayDraft(){
  input.value=draft().text;$('#files').replaceChildren()
  draft().files.forEach((file,i)=>{
    const tile=el('div','','draftPhoto')
    const remove=button('',()=>{
      draft().files.splice(i,1);draft().id=uid();displayDraft()
    })
    remove.innerHTML=icon('cross');remove.setAttribute('aria-label','移除第 '+(i+1)+' 张图片')
    tile.append(photoButton({file}),remove)
    $('#files').append(tile)
  })
  resize()
}
function resize(){
  if(!desktopClient||!CSS.supports('field-sizing','content')){
    input.style.height='auto';input.style.height=input.scrollHeight+'px'
  }
  $('#send').disabled=sending.has(current)||!(input.value.trim()||draft().files.length)
}
input.oninput=()=>{
  captureInput();resize()
  clearTimeout(draftTimer);draftTimer=setTimeout(saveDrafts,180)
}
input.onkeydown=e=>{if(!mobile.matches&&e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();if(!$('#send').disabled)$('#composer').requestSubmit()}}
document.addEventListener('paste', async e=>{
  if(main.hidden || !token || document.querySelector('dialog[open]') ||
     (e.target!==input && e.target.matches('input,textarea,[contenteditable=true]')))return
  const files=Array.from(e.clipboardData?.items||[]).filter(i=>i.kind==='file'&&i.type.startsWith('image/')).map(i=>i.getAsFile()).filter(Boolean)
  if(!files.length)return
  e.preventDefault()
  const id=current,owner=draft()
  if(owner.files.length+files.length>4)return note('每条消息最多 4 张图片')
  try{
    const photos=[]
    for(const file of files){
      if(!['image/jpeg','image/webp','image/png'].includes(file.type))throw Error('请使用 JPG、PNG 或 WebP 图片')
      photos.push(await uploadImage(file))
    }
    if(drafts.get(id)!==owner||switching)return
    if(owner.files.length+photos.length>4)return note('每条消息最多 4 张图片')
    owner.files.push(...photos);owner.id=uid()
    if(current===id){note();displayDraft();input.focus()}
  }catch(err){note(err.message)}
})
$('#attach').onclick=()=>$('#picker').click()
$('#picker').onchange=e=>{
  const files=Array.from(e.target.files);e.target.value=''
  if(!files.length)return
  if(files.length>4||files.some(f=>!['image/png','image/jpeg','image/webp'].includes(f.type)))return note('最多添加 4 张 JPG、PNG 或 WebP')
  note();reviewPhotos(files,draft().files.length)
}
$('#fresh').onclick=$('#compose').onclick=()=>{choose('');input.focus()}
function choose(id,initial=false){
  if(!initial){captureInput();saveDrafts()}
  if(id&&id===current){
    drawer(false)
    sync(false,true)
    return
  }
  clearTimeout(queueTimer)
  clearInterval(runTicker);detailUnavailable=false
  generation++;current=id;maxRows=20;page=[];activeSync=0
  drawer(false);room.classList.toggle('empty',!id)
  $('#title').disabled=!id;$('#sync').hidden=!id;$('#sync').disabled=false
  clearPhotos();feed.replaceChildren();replyHTML.retain([]);note();$('#hint').textContent=''
  list();displayDraft();note(sendErrors.get(id))
  if(id)sync(true)
  else {revealContent($('#welcome'));syncOnReturn()}
}
// Older IndexedDB records still contain the desktop reply envelope.
function visibleAnswer(event){
  if(event.answers)return event.answers
  const match=/^\s*<send_user_message_question_reply>\s*([\s\S]*?)\s*<\/send_user_message_question_reply>\s*$/.exec(event.text)
  if(!match)return []
  try{
    return JSON.parse(match[1]).map(row=>{
      const [kind,id,index]=JSON.parse(row.questionItemId)
      if(kind!=='request_user_input_async'||typeof id!=='string'||!Number.isInteger(index)||typeof row.answer!=='string')throw Error()
      return {id,index,answer:row.answer}
    })
  }catch{return []}
}
function renderQuestion(reply,event,answered){
  reply.classList.add('answeredQuestion')
  reply.textContent=event.questions.map(q=>q.title).join('\n')
  if(!answered.has(event.id))reply.append(el('p','请在电脑端 Codex 中回答','note'))
}
function runDuration(ms) {
  return Math.floor(Math.max(0, ms) / 1000) + 's'
}

let runTicker, detailUnavailable = false
function runningTurn(turn) {
  return turn?.status === 'inProgress' || turn?.status === 'running'
}
function executionIndicator(turn) {
  const box = el('div','','run-indicator')
  const spinner = threadBadge('running','执行中')
  spinner.setAttribute('aria-hidden','true')
  box.append(spinner,el('span','执行中'))
  const start = Number(turn.started)
  if (start > 0 && Number.isFinite(start)) {
    const since = start < 1e12 ? 1000 * start : start
    const timer = el('span')
    timer.setAttribute('role','timer')
    timer.setAttribute('aria-label','已用时间')
    const tick = () => {timer.textContent=runDuration(Date.now()-since)}
    tick()
    runTicker=setInterval(tick,1000)
    box.append(timer)
  }
  return box
}
let queueTimer
function followQueue(){
  clearTimeout(queueTimer)
  if(!current||!token||document.hidden||main.hidden)return
  const waiting=inboxFor(current).length
  if(!waiting && !runningTurn(page.at(-1)) && !runningTurn(selected(current)))return
  queueTimer=setTimeout(()=>sync(false,true),waiting?2500:5000)
}
function threadBadge(kind,label){
  const paths={
    waiting:'<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    running:'<path d="M21 12a9 9 0 1 1-9-9"/>',
    error:'<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 4h.01"/>'
  }
  const badge=el('small','','thread-badge '+kind)
  badge.setAttribute('role','img')
  badge.setAttribute('aria-label',label)
  badge.title=label
  badge.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2">'+paths[kind]+'</svg>'
  return badge
}
function messageTime(value,kind){
  const n=Number(value)
  if(!Number.isFinite(n)||n<=0)return null
  const date=new Date(n<1e11?n*1000:n)
  if(!Number.isFinite(date.getTime()))return null
  const pad=x=>String(x).padStart(2,'0')
  const day=date.getFullYear()+'-'+pad(date.getMonth()+1)+'-'+pad(date.getDate())
  const clock=[date.getHours(),date.getMinutes(),date.getSeconds()].map(pad).join(':')
  const now=new Date()
  const prefix=date.toDateString()===now.toDateString()?'':(date.getFullYear()===now.getFullYear()?day.slice(5):day)+' '
  const stamp=el('time',prefix+clock,'message-time')
  stamp.dateTime=date.toISOString()
  stamp.title=kind+'时间 '+day+' '+clock
  stamp.setAttribute('aria-label',stamp.title)
  return stamp
}
function appendMessage(frag,line,text,status,stamp){
  frag.append(line)
  const hasText=!!text?.trim()
  if(!status&&!stamp&&!hasText)return
  line.classList.add('with-actions')
  const actions=el('div','','message-actions')
  if(status)actions.append(status)
  if(stamp)actions.append(stamp)
  frag.append(actions)
  if(!hasText)return
  const glyph='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M5 16H4a1 1 0 0 1-1-1V5a2 2 0 0 1 2-2h10a1 1 0 0 1 1 1v1"/></svg>'
  let timer
  const copy=button('',async()=>{
    try{
      if(window.codexClient?.copyText){
        if(!await window.codexClient.copyText(text))throw Error()
      }else await navigator.clipboard.writeText(text)
      copy.innerHTML=icon('tick')
      copy.title='已复制'
    }catch{
      copy.title='复制失败，请重试'
      copy.textContent='!'
    }
    copy.setAttribute('aria-label',copy.title)
    clearTimeout(timer)
    timer=setTimeout(reset,1500)
  })
  function reset(){
    copy.innerHTML=glyph
    copy.title='复制文本'
    copy.setAttribute('aria-label',copy.title)
  }
  reset()
  copy.className='copy-message'
  actions.append(copy)
}
function render(bottom=true){
  clearInterval(runTicker)
  const h=scrollArea.scrollHeight,top=scrollArea.scrollTop
  const rows=page.slice(-maxRows)
  const events=rows.flatMap(t=>t.events)
  const answered=new Set(events.filter(e=>e.role==='user').flatMap(visibleAnswer).map(a=>a.id))
  replyHTML.retain(events)
  const keep=new Set()
  function addImages(line,images){
    if(!images?.length)return
    const grid=el('div','',images.length===1?'photos single':'photos')
    if(!line.textContent)line.classList.add('photoOnly')
    for(const img of images){
      // Server metadata can contain a relative URL. Only send its ID to our own endpoint.
      const id=img.id||new URLSearchParams((img.url||'').split('?')[1]||'').get('id')
      if(!id)continue
      let tile=photoTiles.get(id)
      if(!tile||keep.has(id))tile=photoButton({id})
      photoTiles.set(id,tile);keep.add(id)
      grid.append(tile)
    }
    line.append(grid)
  }
  const frag=document.createDocumentFragment()
  if(page.length>maxRows){
    const earlier=button('查看本机更早的记录',()=>{maxRows+=20;render(false)})
    earlier.id='earlier';frag.append(earlier)
  }
  for(const t of rows){
    const running=t===rows.at(-1)&&runningTurn(t)
    const prompt=running ? t.events.filter(event=>event.role==='user').at(-1) : null
    const progress=running ? (detailUnavailable ? el('p','连接中断，等待同步','note') : executionIndicator(t)) : null
    for(const e of t.events){
      const line=el('article','',e.role)
      if(e.role==='assistant'){
        const reply=el('div','','reply')
        if(e.questions?.length)renderQuestion(reply,e,answered)
        else reply.innerHTML=replyHTML(e.text)
        line.append(Object.assign(new Image(30),{src:'/mark.svg',alt:'Codex'}),reply)
      }else{
        const answers=visibleAnswer(e)
        line.textContent=answers.length?answers.map(a=>a.answer).join('\n'):e.text
        addImages(line,e.images)
      }
      const stamp=e.role==='user'
        ? messageTime(e.sentAtMs,'发送')
        : t.status==='completed'&&e===t.events.at(-1) ? messageTime(t.completedAt,'完成') : null
      appendMessage(frag,line,e.role==='assistant'&&!e.questions?.length?e.text:line.textContent,e===prompt?progress:null,stamp)
    }
    if(progress&&!prompt){
      const fallback=el('div','','message-actions')
      fallback.append(progress)
      frag.append(fallback)
    }
    const state={failed:'执行失败',interrupted:'已中断'}[t.status]
    if(state)frag.append(el('p',state,'note'))
  }
  const queue=inboxFor(current)
  for(const p of queue){
    const line=el('article',p.text,'user')
    addImages(line,p.images)
    appendMessage(frag,line,p.text,el('p',p.note,'note'),messageTime(p.at,'发送'))
  }
  for(const [key,tile] of photoTiles){
    if(!keep.has(key)){nearby.unobserve(tile);photoTiles.delete(key)}
  }
  const outgoing=sending.get(current)
  if(outgoing){
    appendMessage(frag,el('article',outgoing.text||('图片 × '+outgoing.files.length),'user'),outgoing.text,el('p','正在提交…','note'),messageTime(outgoing.at,'发送'))
  }
  if(!rows.length&&!queue.length&&!outgoing)frag.append(el('p','还没有消息','note'))
  const first=!feed.childElementCount
  feed.replaceChildren(frag)
  if(first)revealContent(feed)
  scrollArea.scrollTop=bottom?scrollArea.scrollHeight:top+scrollArea.scrollHeight-h
}
$('#sync').onclick=()=>sync(false)
async function sync(initial,automatic=false){
  const id=current,g=generation
  if(!id||activeSync===g)return
  activeSync=g;$('#sync').disabled=true;$('#hint').textContent='正在同步…';note(sendErrors.get(id))
  try{
    if(initial){
      const saved=await store(id)
      if(g!==generation)return
      if(saved){page=saved;list()}
      if(page.length||pending.has(id)||sending.has(id)||inboxFor(id).length)render()
    }
    const wasUnavailable=detailUnavailable
    const previous=page.slice(-20).map(t=>t.mark).join('.')
    const known=previous
    const r=await api('detail?'+new URLSearchParams({id,known}))
    if(g!==generation||r.threadId!==current)return
    const all=new Map(page.map(t=>[t.id,t]))
    for(const t of r.turns)all.set(t.id,t)
    const windowRows=r.manifest.map(([id,mark])=>{
      if(all.get(id)?.mark!==mark)throw Error('记录不完整，请重新同步')
      return all.get(id)
    })
    const old=windowRows.length?page.filter(t=>t.order<windowRows[0].order):page
    page=[...old,...windowRows]
    detailUnavailable=false
    const thread=selected(id)
    if(thread && page.length)thread.status=runningTurn(page.at(-1))?'running':page.at(-1).status
    const queue=pending.get(id)||[]
    const arrived=windowRows.flatMap(t=>t.events).filter(e=>e.role==='user')
    let progressChanged=false
    for(const p of queue){
      if(r.queueState&&r.queueState!==p.note){p.note=r.queueState;progressChanged=true}
      const i=arrived.findIndex(e=>p.clientId?e.clientId===p.clientId:!p.before.includes(e.id)&&e.text.trim()===p.text.trim())
      if(i!==-1){arrived.splice(i,1);p.done=true}
    }
    pending.set(id,queue.filter(p=>!p.done))
    const changed=wasUnavailable||previous!==r.manifest.map(x=>x[1]).join('.')||queue.some(p=>p.done)
    if(changed)list()
    if(changed||!feed.childElementCount||progressChanged){
      const top=scrollArea.scrollTop
      const reading=automatic&&scrollArea.scrollHeight-top-scrollArea.clientHeight>48
      render()
      if(reading)scrollArea.scrollTop=top
    }
    $('#hint').textContent=runningTurn(page.at(-1))?'':r.queueState&&!pending.get(id)?.length?r.queueState:r.turns.length?'已同步':'已是最新'
    await store(id,page)
  }catch(e){if(g===generation){
    if(runningTurn(page.at(-1))&&!detailUnavailable){detailUnavailable=true;list();render(false)}
    $('#hint').textContent=page.length?'本机记录':'';note(e.message)
  }}
  finally{if(g===generation){activeSync=0;$('#sync').disabled=false;syncOnReturn();followQueue()}}
}
const imageLimit=1024*1024
async function uploadImage(file){
  if(file.size<=imageLimit)return file
  const bitmap=await createImageBitmap(file)
  const canvas=document.createElement('canvas')
  try{
    const ctx=canvas.getContext('2d')
    let scale=Math.min(1,4096/Math.max(bitmap.width,bitmap.height))
    for(;;){
      canvas.width=Math.max(1,Math.round(bitmap.width*scale))
      canvas.height=Math.max(1,Math.round(bitmap.height*scale))
      ctx.imageSmoothingQuality='high'
      ctx.drawImage(bitmap,0,0,canvas.width,canvas.height)
      let blob
      for(const quality of [.92,.82,.70]){
        blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/webp',quality))
        if(!blob)throw Error('图片编码失败，请重新选择')
        if(blob.size<=imageLimit){
          const ext=blob.type==='image/webp'?'webp':'png'
          return new File([blob],file.name.replace(/\.[^.]+$/,'')+'.'+ext,{type:blob.type,lastModified:file.lastModified})
        }
      }
      if(canvas.width===1&&canvas.height===1)throw Error('图片编码失败，请重新选择')
      scale*=Math.min(.85,.94*Math.sqrt(imageLimit/blob.size))
    }
  }finally{bitmap.close();canvas.width=canvas.height=0}
}
function encode(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader()
    reader.onload=()=>resolve(reader.result.split(',')[1])
    reader.onerror=()=>reject(Error('无法读取图片'))
    reader.readAsDataURL(file)
  })
}
$('#composer').onsubmit=async e=>{
  e.preventDefault()
  if(switching||sending.has(current)||$('#send').disabled)return
  let id=current
  const d=draft(id),text=d.text,requestId=d.id,files=d.files.slice()
  const before=page.flatMap(t=>t.events.map(e=>e.id))
  // The job stays attached to the originating draft across navigation and logout.
  const owns=()=>token&&sending.get(id)===d
  if(!machines.find(m=>m.id===machine)?.online){
    const saved={...d,files:d.files.slice()}
    const queue=await store('outbox')||[]
    if(!queue.some(q=>q.d.id===d.id))queue.push({id,d:saved})
    await store('outbox',queue)
    if(!(await store('outbox'))?.some(q=>q.d.id===d.id))return note('未能保存待发消息，草稿已保留')
    if(drafts.get(id)===d&&d.id===saved.id)drafts.delete(id)
    saveDrafts();displayDraft();note('已保存在本机，当前电脑上线后自动送达')
    return
  }
  d.at=Date.now()
  sending.set(id,d);sendErrors.delete(id);drafts.delete(id);saveDrafts()
  displayDraft();note();list()
  if(id)render()
  $('#hint').textContent='正在提交…'
  try{
    if(!id){
      const created=await api('threads',{requestId:'new-'+requestId})
      if(!owns())return
      if(created.status!=='created'||!created.threadId)throw Error(created.note||'新对话创建未确认')
      id=created.threadId
      sending.delete('');sending.set(id,d)
      if(!selected(id))threads.unshift({id,title:'新对话'})
      if(!current && !draft('').text && !draft('').files.length){
        choose(id)
      }else list()
    }
    const imageIds=[]
    for(const [i,original] of files.entries()){
      const f=await uploadImage(original)
      if(!owns())return
      const data=await encode(f)
      if(!owns())return
      const result=await api('uploads',{threadId:id,requestId:requestId+'-'+i,name:f.name,mime:f.type,data})
      if(!owns())return
      if(current===id)rememberPhoto(result.id,f)
      imageIds.push(result.id)
    }
    const r=await api('messages',{threadId:id,text,imageIds,requestId,...(remoteApp?{remoteApp:true}:{})})
    if(!owns())return
    if(r.status!=='queued')throw Error(r.note||'请先确认发送结果')
    if(r.title&&selected(id))selected(id).title=r.title
    const arrived=id===current&&r.clientId&&page.some(t=>t.events.some(e=>e.clientId===r.clientId))
    if(!arrived)pending.set(id,[...(pending.get(id)||[]),{text,at:r.submittedAt||d.at,clientId:r.clientId,images:imageIds.map(id=>({id})),before,note:r.note||'已排队，等待 Codex 执行'}])
    if(r.title)void store('list',{threads,panelPins:pins})
  }catch(e){
    if(!owns())return
    const next=draft(id)
    if(!next.text&&!next.files.length)drafts.set(id,d)
    else {
      next.text=[d.text,next.text].filter(Boolean).join('\n')
      next.files=[...d.files,...next.files];next.id=uid()
    }
    saveDrafts();sendErrors.set(id,e.message)
    if(current===id){displayDraft();note(e.message)}
  }finally{
    if(owns()){
      sending.delete(id);list()
      if(current===id){
        $('#hint').textContent='';resize()
        if(id)render()
        syncOnReturn();followQueue()
      }
    }
  }
}
let draining=false,delivering=false
async function drain(){
  if(!token||!db||draining||switching||document.hidden)return
  draining=true
  const origin=db, owner=machine
  try{
    const data=await api('devices')
    if(origin!==db||owner!==machine)return
    machines=data.devices;showComputer()
    if(!machines.some(m=>m.id===owner&&m.online))return
    // A background turn can finish after the user switches to another chat.
    if(!$('#reload').disabled && threads.some(t=>t.id!==current && runningTurn(t)))void refresh(true)
    for(;;){
      const queue=await store('outbox')||[], q=queue[0]
      if(!q||origin!==db||owner!==machine||switching)return
      delivering=true
      let id=q.id
      if(!id){
        const r=await api('threads',{requestId:'new-'+q.d.id})
        if(r.status!=='created'||!r.threadId)throw Error(r.note||'新对话未确认')
        id=r.threadId
      }
      const imageIds=[]
      for(const [i,original] of q.d.files.entries()){
        const file=await uploadImage(original)
        const r=await api('uploads',{threadId:id,requestId:q.d.id+'-'+i,name:file.name,mime:file.type,data:await encode(file)})
        imageIds.push(r.id)
      }
      const r=await api('messages',{threadId:id,text:q.d.text,imageIds,requestId:q.d.id,...(remoteApp?{remoteApp:true}:{})})
      if(r.status!=='queued')throw Error(r.note||'待发消息尚未确认')
      if(origin!==db||machine!==owner)return
      await store('outbox',(await store('outbox')||[]).filter(item=>item.d.id!==q.d.id))
      await refresh(true)
      if(current===id)sync(false,true)
    }
  }catch(e){if(token&&origin===db)note(e.message)}finally{draining=delivering=false}
}
setInterval(drain,12000)
window.addEventListener('online',drain)
// The native downloader owns the transfer. Closing a view only hides its progress.
{
 const panel=$('#updatePage'),offer=$('#updateOffer'),action=$('#updateAction')
 const labels={idle:'检查更新',checking:'正在检查更新',available:'发现新版本',latest:'已是最新版本',downloading:'正在下载',ready:'下载完成',error:'更新未完成'}
 const size=n=>n>=1048576?(n/1048576).toFixed(1)+' MB':(n/1024).toFixed(1)+' KB'
 let state={phase:'idle'},autoCheck=true
 function openPage(){
   leaveMine()
   if(!panel.open)panel.showModal()
 }
 function command(e,kind){
   if(desktopClient){
     e.preventDefault()
     window.codexClient.update(kind).catch(()=>window.renderUpdate({...state,phase:'error'}))
   }
   // Android follows the user-activated link. The native view accepts only
   // these fixed actions and obtains all release details independently.
 }
 window.renderUpdate=data=>{
   if(!data||!Object.prototype.hasOwnProperty.call(labels,data.phase))return
   state=data
   const {phase,version,current,total=0,received=0}=state
   const pct=total?Math.min(100,Math.floor(received*100/total)):0
   const transfer=phase==='downloading'||phase==='ready'
   const label=phase==='downloading'&&pct===100?'正在校验':labels[phase]
   $('#currentVer').textContent=current?'v'+current:'当前版本'
   $('#installedVer').textContent=current?'当前版本 v'+current:''
   $('#updateSummary').textContent=phase==='downloading'?pct+'%':phase==='available'&&version?'发现新版本 v'+version:label
   $('#updatePhase').textContent=label+(version&&['downloading','ready','available'].includes(phase)?' v'+version:'')
   $('#percent').textContent=transfer?pct+'%':''
   $('#downloadBar').hidden=!transfer
   $('#downloadBar').value=pct
   $('#downloadSize').textContent=transfer?size(received)+' / '+size(total):phase==='available'?'安装包大小 '+size(total):''
   $('#updateHint').textContent=({downloading:'返回聊天后会继续下载，可在「我的 → 应用更新」查看进度。',ready:'安装包已通过校验。安装前请保存当前工作。',error:'请检查网络和可用空间，再重新检查更新。'})[phase]||''
   action.hidden=phase==='downloading'||phase==='checking'
   action.textContent=phase==='ready'?'立即安装':phase==='available'?'更新':phase==='error'?'重新检查':'检查更新'
   action.href='/download/'+(phase==='ready'?'install':phase==='available'?'download':'check')
   $('#leaveUpdate').textContent=phase==='downloading'?'后台下载，返回聊天':'返回聊天'
   if(['idle','checking'].includes(phase))return
   const startup=autoCheck
   autoCheck=false
   if(!startup||phase!=='available'||!version||panel.open||!$('#accountPage').hidden)return
   const key='codex:update-offer:'+version
   try {
     if(localStorage.getItem(key))return
     localStorage.setItem(key,'1')
   }catch{return}
   $('#offerTitle').textContent='发现新版本 v'+version
   $('#offerInfo').textContent='当前版本 v'+current+' · 安装包 '+size(total)
   if(!offer.open)offer.showModal()
 }
 // Refresh from the native release channel on each visit. An in-flight check
 // already feeds both views, and the downloader owns its progress.
 function refreshVersion(){
   autoCheck=false
   if(state.phase==='checking'||state.phase==='downloading')return
   if(desktopClient){
     window.codexClient.update('check').catch(()=>window.renderUpdate({...state,phase:'error'}))
   }else if(remoteApp){
     // Keep the native check on the synchronous user gesture, just like the login link.
     const check=el('a')
     check.href='/download/check'
     check.hidden=true
     document.body.append(check)
     check.click()
     check.remove()
   }
 }
 $('#settings').addEventListener('click',refreshVersion)
 $('#openUpdates').onclick=()=>{openPage();refreshVersion()}
 $('#confirmUpdate').onclick=e=>{
   offer.close();openPage();command(e,'download')
 }
 action.onclick=e=>{
   const kind=state.phase==='ready'?'install':state.phase==='available'?'download':'check'
   autoCheck=false
   command(e,kind)
 }
 for(const link of document.querySelectorAll('.checkUpdate')){
   link.hidden=false
   link.onclick=e=>{
     openPage()
     autoCheck=false
     if(['checking','downloading'].includes(state.phase)){e.preventDefault();return}
     command(e,'check')
   }
 }
 window.renderUpdate(state)
 if(desktopClient){
   window.codexClient.onStatus(window.renderUpdate)
   window.codexClient.update('state').then(initial=>{
     window.renderUpdate(initial)
     if(initial?.phase==='idle')return window.codexClient.update('check')
   }).catch(()=>{})
 }
}
start().catch(e=>{if($('#gate').hidden)gate(e.message)})

// Edit only the selected draft. History stores gestures, never a stack of full bitmaps.
function editDraftImage(source,file,accept){
  const editor=document.createElement('dialog')
  editor.id='photoEditor'
  editor.setAttribute('aria-label','编辑图片')
  const paths={
 gear:'M10 2h4l.5 2.3 1.8.8 2-1.2 2.8 2.8-1.2 2 .8 1.8L23 11v2l-2.3.5-.8 1.8 1.2 2-2.8 2.8-2-1.2-1.8.8L14 22h-4l-.5-2.3-1.8-.8-2 1.2-2.8-2.8 1.2-2-.8-1.8L1 13v-2l2.3-.5.8-1.8-1.2-2 2.8-2.8 2 1.2 1.8-.8Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0',
 office:'M4 21V4a1 1 0 0 1 1-1h11a1 1 0 0 1 1 1v17M2 21h20M8 7h1m4 0h.1M8 11h1m4 0h.1M9 21v-5h3v5m5-12h3v12',
 home:'M3 10l9-7 9 7v9a2 2 0 0 1-2 2h-5v-7h-4v7H5a2 2 0 0 1-2-2z',
 monitor:'M4 4h16a2 2 0 0 1 2 2v10H2V6a2 2 0 0 1 2-2M12 16v4m-4 0h8',
 down:'M6 9l6 6 6-6',
    undo:'M9 4 3 10l6 6M3 10h11a6 6 0 0 1 0 12',
    redo:'M15 4l6 6-6 6m6-6H10a6 6 0 0 0 0 12',
    pen:'M4 16 16 4q2-2 4 0t0 4L8 20l-5 1zM14 6l4 4',
    crop:'M6 2v16h16M2 6h16v16',
    mosaic:'M3 3h18v18H3zM9 3v18m6-18v18M3 9h18M3 15h18'
  }
  const tool=(name,title)=>'<button type="button" data-tool="'+name+'" aria-label="'+title+'" title="'+title+'"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/>'+
    (name==='mosaic'?'<path fill="currentColor" stroke="none" d="M3 3h6v6H3zm12 0h6v6h-6zM9 9h6v6H9zM3 15h6v6H3zm12 0h6v6h-6z"/>':'')+'</svg></button>'
  editor.innerHTML='<div class="peTop"><button type="button" data-tool="cancel">取消</button>'+tool('undo','撤销')+tool('redo','重做')+'</div>'+
    '<div class="peStage"><div class="peFrame"><canvas aria-label="编辑画布"></canvas><div class="peCrop" hidden><i></i><i></i><i></i><i></i></div></div><div role="status"></div></div>'+
    '<div class="peOptions"></div><div class="peTools">'+tool('pen','画笔')+tool('crop','裁剪')+tool('mosaic','马赛克')+'<button type="button" data-tool="done">完成</button></div>'
  const find=s=>editor.querySelector(s),canvas=find('canvas'),ctx=canvas.getContext('2d')
  const frame=find('.peFrame'),crop=find('.peCrop'),area=find('.peStage'),options=find('.peOptions')
  const control=name=>find('[data-tool="'+name+'"]')
  const history=[],future=[]
  let mode='pen',color='#ff4237',box=null,drag=null,saving=false
  const colors=[['白','#ffffff'],['黑','#101010'],['红','#ff4237'],['橙','#ff942e'],['黄','#ffdb35'],['绿','#10cd75'],['蓝','#229aff']]
  for(const [name,value] of colors){
    const swatch=document.createElement('button')
    swatch.type='button'
    swatch.setAttribute('aria-label',name+'色')
    swatch.style.setProperty('--ink',value)
    swatch.setAttribute('aria-pressed',String(color===value))
    swatch.onclick=()=>{
      options.querySelector('[aria-pressed=true]').setAttribute('aria-pressed','false')
      color=value;swatch.setAttribute('aria-pressed','true')
    }
    options.append(swatch)
  }
  function fit(){
    const gap=mode==='crop'?24:0
    const scale=Math.min((area.clientWidth-gap)/canvas.width,(area.clientHeight-gap)/canvas.height)
    frame.style.width=canvas.width*scale+'px'
    frame.style.height=canvas.height*scale+'px'
  }
  function dirtyBox(){
    return box&&(box.x||box.y||box.w!==canvas.width||box.h!==canvas.height)
  }
  function controls(){
    control('undo').disabled=!history.length&&!dirtyBox()
    control('redo').disabled=!future.length||!!dirtyBox()
    if(box){
      crop.style.left=100*box.x/canvas.width+'%'
      crop.style.top=100*box.y/canvas.height+'%'
      crop.style.width=100*box.w/canvas.width+'%'
      crop.style.height=100*box.h/canvas.height+'%'
    }
  }
  function choose(next){
    mode=next
    for(const key of ['pen','crop','mosaic'])control(key).setAttribute('aria-pressed',String(key===mode))
    options.hidden=mode!=='pen'
    crop.hidden=mode!=='crop'
    box=mode==='crop'?{x:0,y:0,w:canvas.width,h:canvas.height}:null
    fit();controls()
  }
  function cut(rect){
    const temp=document.createElement('canvas')
    temp.width=rect.w;temp.height=rect.h
    temp.getContext('2d').drawImage(canvas,-rect.x,-rect.y)
    canvas.width=rect.w;canvas.height=rect.h
    ctx.drawImage(temp,0,0)
    temp.width=0
  }
  function pixelMap(step){
    const map=document.createElement('canvas')
    map.width=Math.ceil(canvas.width/step);map.height=Math.ceil(canvas.height/step)
    const small=map.getContext('2d')
    small.fillStyle='#222';small.fillRect(0,0,map.width,map.height)
    small.imageSmoothingQuality='high'
    small.drawImage(canvas,0,0,map.width,map.height)
    return map
  }
  function segment(action,a,b,map){
    if(map){
      const distance=Math.hypot(b.x-a.x,b.y-a.y)
      const count=Math.max(1,Math.ceil(distance/(action.step/2)))
      ctx.imageSmoothingEnabled=false
      for(let i=0;i<=count;i++){
        const x=Math.floor((a.x+(b.x-a.x)*i/count)*map.width/canvas.width)
        const y=Math.floor((a.y+(b.y-a.y)*i/count)*map.height/canvas.height)
        const left=Math.max(0,x-1),top=Math.max(0,y-1)
        const w=Math.min(map.width,x+2)-left,h=Math.min(map.height,y+2)-top
        const X=n=>Math.round(n*canvas.width/map.width),Y=n=>Math.round(n*canvas.height/map.height)
        ctx.drawImage(map,left,top,w,h,X(left),Y(top),X(left+w)-X(left),Y(top+h)-Y(top))
      }
      ctx.imageSmoothingEnabled=true
    }else{
      ctx.lineCap='round';ctx.lineWidth=action.width;ctx.strokeStyle=action.color
      ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x+.001,b.y);ctx.stroke()
    }
  }
  function replay(){
    canvas.width=source.width;canvas.height=source.height
    ctx.drawImage(source,0,0)
    for(const op of history){
      if(op.rect){cut(op.rect);continue}
      const map=op.step?pixelMap(op.step):null
      op.points.forEach((p,i)=>segment(op,op.points[i-1]||p,p,map))
    }
    choose(mode)
  }
  function record(op){history.push(op);future.length=0;controls()}
  function applyCrop(){
    if(dirtyBox()){record({rect:box});cut(box)}
    box=null
  }
  const clamp=(n,low,high)=>Math.max(low,Math.min(high,n))
  function point(e){
    const r=canvas.getBoundingClientRect()
    return {x:clamp(Math.round((e.clientX-r.left)*canvas.width/r.width),0,canvas.width),
            y:clamp(Math.round((e.clientY-r.top)*canvas.height/r.height),0,canvas.height)}
  }
  function adjust(p){
    const {start,rect,edgeX,edgeY,unit}=drag
    const axis=(pos,len,edge,delta,max)=>{
      const min=Math.min(max,Math.ceil(32*unit))
      if(edge===-1){
        const left=clamp(pos+delta,0,pos+len-min)
        return [left,pos+len-left]
      }
      if(edge===1)return [pos,clamp(len+delta,min,max-pos)]
      return [pos,len]
    }
    if(!edgeX&&!edgeY){
      box.x=clamp(rect.x+p.x-start.x,0,canvas.width-rect.w)
      box.y=clamp(rect.y+p.y-start.y,0,canvas.height-rect.h)
    }else{
      const [x,w]=axis(rect.x,rect.w,edgeX,p.x-start.x,canvas.width)
      const [y,h]=axis(rect.y,rect.h,edgeY,p.y-start.y,canvas.height)
      box={x,y,w,h}
    }
    controls()
  }
  canvas.onpointerdown=e=>{
    if(drag||saving||e.button!==0)return
    canvas.setPointerCapture(e.pointerId)
    const start=point(e),unit=canvas.width/canvas.getBoundingClientRect().width
    drag={id:e.pointerId,start,unit}
    if(box){
      const edge=(pos,len,n)=>n<pos+Math.min(len/3,26*unit)?-1:n>pos+len-Math.min(len/3,26*unit)?1:0
      drag.rect={...box}
      drag.edgeX=edge(box.x,box.w,start.x);drag.edgeY=edge(box.y,box.h,start.y)
    }else{
      const step=mode==='mosaic'?Math.max(2,Math.round(12*unit)):0
      drag.op={color,width:Math.max(1,4*unit),points:[start],step}
      drag.map=step?pixelMap(step):null
      segment(drag.op,start,start,drag.map)
    }
  }
  canvas.onpointermove=e=>{
    if(!drag||e.pointerId!==drag.id)return
    const p=point(e)
    if(box)return adjust(p)
    const points=drag.op.points,last=points[points.length-1]
    if(last.x===p.x&&last.y===p.y)return
    segment(drag.op,last,p,drag.map);points.push(p)
  }
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=e=>{
    if(!drag||e.pointerId!==drag.id)return
    if(e.type==='pointerup')canvas.onpointermove(e)
    if(drag.op)record(drag.op)
    drag=null
  }
  function encode(type,quality){
    return new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error()),type,quality))
  }
  async function save(){
    applyCrop()
    if(!history.length)return editor.close()
    crop.hidden=true;fit()
    saving=true;control('done').disabled=true;control('done').textContent='保存中'
    try{
      const blob=await encode(file.type,.94)
      if(!blob)throw Error()
      if(!editor.open)return
      const ext=blob.type==='image/jpeg'?'jpg':blob.type.split('/')[1]
      accept(new File([blob],file.name.replace(/\.[^.]+$/,'')+'.'+ext,{type:blob.type}))
      editor.close()
    }catch{
      if(!editor.open)return
      saving=false;control('done').disabled=false;control('done').textContent='完成'
      choose('pen');find('[role=status]').textContent='无法保存，请缩小裁剪范围后重试'
    }
  }
  editor.onclick=e=>{
    const key=e.target.closest('button')?.dataset.tool
    if(!key||drag)return
    if(key==='cancel')return editor.close()
    if(saving)return
    find('[role=status]').textContent=''
    if(key==='done')return save()
    if(key==='undo'||key==='redo'){
      if(dirtyBox())return choose('crop')
      if(key==='undo'&&history.length)future.push(history.pop())
      if(key==='redo'&&future.length)history.push(future.pop())
      return replay()
    }
    applyCrop()
    choose(key==='crop'&&mode==='crop'?'pen':key)
  }
  const resize=new ResizeObserver(fit)
  editor.onclose=()=>{resize.disconnect();canvas.width=0;editor.remove()}
  document.body.append(editor)
  editor.showModal();replay();resize.observe(area)
}
