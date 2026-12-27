const {app,BrowserWindow,session,ipcMain,Menu,clipboard,nativeImage}=require('electron')
const fs=require('node:fs'), path=require('node:path'), crypto=require('node:crypto'), {spawn}=require('node:child_process')
const root=path.dirname(process.execPath),origin='https://codex.example.com',home=origin+'/'
for(const key of ['data','cache','logs','updates'])fs.mkdirSync(path.join(root,key),{recursive:true})
app.setPath('userData',path.join(root,'data'))
app.setPath('sessionData',path.join(root,'data'))
app.setAppLogsPath(path.join(root,'logs'))
app.commandLine.appendSwitch('disk-cache-dir',path.join(root,'cache'))
app.setAppUserModelId('space.example.CodexSuiXing')
const {installTray,showWindow}=require('./tray.cjs')
let win,checking=false
if(!app.requestSingleInstanceLock()){app.quit()}else{
 app.on('second-instance',()=>showWindow(win))
 app.on('window-all-closed',()=>app.quit())
 app.whenReady().then(()=>{
   const ses=session.defaultSession
   // Requests forwarded by Electron lose their renderer origin. Only the bundled
   // main frame can run here; never add this header to a foreign origin.
   ses.webRequest.onBeforeSendHeaders({urls:[origin+'/api/*']},(d,done)=>{
     if(d.method==='POST' && new URL(d.url).origin===origin){
       const h=d.requestHeaders
       const source=h.Origin||h.origin
       if(source&&source!==origin)return done({cancel:true})
       delete h.origin;h.Origin=origin
     }
     done({requestHeaders:d.requestHeaders})
   })
   ses.setPermissionRequestHandler((wc,permission,callback)=>callback(false))
   const files={'/':'index.html','/app.js':'app.js','/replies.js':'replies.js','/style.css':'style.css','/mark.svg':'mark.svg','/markdown-it.min.js':'markdown-it.min.js'}
   ses.protocol.handle('https',req=>{
     const url=new URL(req.url)
     if(url.origin!==origin)return new Response('Forbidden',{status:403})
     if(url.pathname.startsWith('/api/')&&!url.pathname.startsWith('/api/manage/')){
       return ses.fetch(req,{bypassCustomProtocolHandlers:true})
     }
     const f=files[url.pathname]
     if(!f)return new Response('Not found',{status:404})
     const type=f.endsWith('.html')?'text/html':f.endsWith('.css')?'text/css':f.endsWith('.svg')?'image/svg+xml':'application/javascript'
     return new Response(fs.readFileSync(path.join(__dirname,'ui',f)),{headers:{'Content-Type':type+'; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; object-src 'none'; base-uri 'none'; frame-src 'none'"}})
   })
   win=new BrowserWindow({width:1220,height:850,minWidth:480,minHeight:540,title:'Codex 随行',icon:path.join(__dirname,'icon.png'),autoHideMenuBar:true,backgroundColor:'#ffffff',webPreferences:{preload:path.join(__dirname,'preload.cjs'),sandbox:true,contextIsolation:true,nodeIntegration:false}})
   // Only the bundled chat frame may request a clipboard write. No clipboard reads.
   function isChat(e) {
     return win && !win.isDestroyed() && e.sender === win.webContents &&
       e.senderFrame === win.webContents.mainFrame && e.senderFrame.url === home
   }
   ipcMain.handle('photo-menu', e => {
     if (!isChat(e)) return false
     return new Promise(resolve => {
       const menu = Menu.buildFromTemplate([{label:'复制图片', click:()=>resolve(true)}])
       menu.popup({window:win, callback:()=>setImmediate(()=>resolve(false))})
     })
   })
   ipcMain.handle('copy-photo', (e,bytes) => {
     if (!isChat(e) || !(bytes instanceof Uint8Array) || bytes.length > 64*1024*1024) return false
     const image = nativeImage.createFromBuffer(Buffer.from(bytes))
     if (image.isEmpty()) return false
     clipboard.writeImage(image)
     return true
   })
   ipcMain.handle('copy-text', (e,text) => {
     if (!isChat(e) || typeof text !== 'string') return false
     clipboard.writeText(text)
     return true
   })
   win.webContents.setWindowOpenHandler(()=>({action:'deny'}))
   win.webContents.on('will-navigate',(e,url)=>{if(url!==home)e.preventDefault()})
   installTray(win,'Codex 随行')
   win.loadURL(home)
 })
}
let release=null
let updateState={phase:'idle',current:app.getVersion()}
function report(phase,received=0){
 updateState={phase,current:app.getVersion(),version:release?.version,total:release?.bytes,received}
 if(win&&!win.isDestroyed()){
  win.setProgressBar(phase==='downloading'?received/release.bytes:-1)
  win.webContents.send('progress',updateState)
 }
}
ipcMain.handle('check-update',async(e,action='check')=>{
 if(!win||e.sender!==win.webContents||e.senderFrame!==win.webContents.mainFrame||e.senderFrame.url!==home)return
 if(action==='state')return updateState
 if(checking)return
 checking=true
 const ready=action==='check'&&updateState.phase==='ready'&&release&&
   fs.existsSync(path.join(root,'updates',release.file)) ? release : null
 try{
  if(action==='check'){
   release=null
   report('checking')
   const res=await fetch(origin+'/releases/windows.json',{redirect:'error',cache:'no-store',signal:AbortSignal.timeout(20000)})
   if(!res.ok)throw Error()
   const info=await res.json()
   if(!/^\d+\.\d+\.\d+$/.test(info.version)||info.file!=='CodexSuiXing-'+info.version+'.exe'||!/^[a-f0-9]{64}$/.test(info.sha256)||!Number.isSafeInteger(info.bytes)||info.bytes<1||info.bytes>1e9)throw Error()
   release=info
   if(ready&&ready.file===info.file&&ready.sha256===info.sha256&&ready.bytes===info.bytes){
    report('ready',info.bytes)
    return
   }
   report(info.version.localeCompare(app.getVersion(),undefined,{numeric:true})>0?'available':'latest')
   return
  }
  if(!release)return
  const target=path.join(root,'updates',release.file),partial=target+'.part'
  if(action==='install'&&updateState.phase==='ready'){
   const hash=crypto.createHash('sha256')
   for await(const buf of fs.createReadStream(target))hash.update(buf)
   if(hash.digest('hex')!==release.sha256)throw Error()
   const proc=spawn(target,['/SILENT','/NORESTART','/DIR='+root,'/LAUNCH=1'],{detached:true,windowsHide:true,stdio:'ignore'})
   await new Promise((resolve,reject)=>{proc.once('spawn',resolve);proc.once('error',reject)})
   proc.unref();app.quit()
   return
  }
  if(action!=='download'||updateState.phase!=='available')return
  report('downloading')
  const r=await fetch(origin+'/releases/'+release.file,{redirect:'error',signal:AbortSignal.timeout(1800000)})
  if(!r.ok)throw Error()
  const fd=await fs.promises.open(partial,'w'),hash=crypto.createHash('sha256')
  let count=0,pct=-1
  try{for await(const buf of r.body){
    count+=buf.length
    if(count>release.bytes)throw Error()
    await fd.writeFile(buf);hash.update(buf)
    const progress=Math.floor(count*100/release.bytes)
    if(progress!==pct){pct=progress;report('downloading',count)}
  }}finally{await fd.close()}
  if(count!==release.bytes||hash.digest('hex')!==release.sha256)throw Error()
  await fs.promises.rename(partial,target)
  report('ready',count)
 }catch{
  if(release&&action==='download')await fs.promises.unlink(path.join(root,'updates',release.file+'.part')).catch(()=>{})
  if(ready){release=ready;report('ready',ready.bytes)}
  else report('error')
 }finally{checking=false}
})
