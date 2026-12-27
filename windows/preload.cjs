const {contextBridge,ipcRenderer}=require("electron")
contextBridge.exposeInMainWorld("codexClient",{
 photoMenu:()=>ipcRenderer.invoke('photo-menu'),
 copyPhoto:data=>ipcRenderer.invoke('copy-photo',data),
 copyText:text=>ipcRenderer.invoke('copy-text',text),
 update:action=>ipcRenderer.invoke("check-update",action),
 onStatus:fn=>ipcRenderer.on("progress",(_,text)=>fn(text))
})