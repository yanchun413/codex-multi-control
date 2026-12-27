// Run from repo root with playwright-core and Chrome or Edge. Uses synthetic conversations only.
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict')
const {chromium}=require(process.argv[2]?path.resolve(process.argv[2],'node_modules/playwright-core'):'playwright-core')
;(async()=>{
 const browser=await chromium.launch({ignoreDefaultArgs:['--hide-scrollbars'],executablePath:['C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(f=>fs.existsSync(f))})
 try{
  for(const desktop of [true,false]){
   const page=await browser.newPage({viewport:{width:desktop?1220:390,height:790},hasTouch:!desktop,isMobile:!desktop,userAgent:desktop?undefined:'Mozilla/5.0 (Linux; Android 14) Mobile CodexDeskAndroid/3'})
   page.setDefaultTimeout(5000)
   const errors=[]
   page.on('pageerror',e=>errors.push(e.message))
   if(desktop)await page.addInitScript(()=>{window.codexClient={onStatus(){},async update(kind){if(kind==='check')window.checkCount=(window.checkCount||0)+1;return {phase:'idle'}}}})
   const threads=Array.from({length:50},(_,i)=>({id:String(i),title:['HTML 总管 设计','评估 DSH 流水线插件','AIService DocParse 优化','HTML 创作'][i]||'日常项目对话 '+i,status:'completed'}))
   const devices=[{id:'office',name:'公司电脑',online:true}]
   await page.route('**/*',r=>{
    const url=new URL(r.request().url()),u=url.pathname
    if(!u.startsWith('/api/'))return r.fulfill({path:path.resolve('web',u==='/'?'index.html':u.slice(1))})
    const json=u==='/api/session'?{username:desktop?'tester':'alexander1234',token:'test'}:u==='/api/devices'?{default:'office',devices}:u==='/api/threads'?{threads,panelPins:['0','1','2','3']}:{turns:[],manifest:[],threadId:url.searchParams.get('threadId')}
    return r.fulfill({json})
   })
   await page.goto('https://codex.example.com/')
   const nav=page.locator('nav'),rows=nav.locator('.row button:first-child')
   await rows.first().waitFor({state:'attached'})
   if(desktop){
    for(const width of [1220,760,480,920]){
     await page.setViewportSize({width,height:790})
     await rows.nth(1).click()
     await rows.nth(1).click()
     await page.keyboard.press('Escape')
     await rows.nth(2).click()
     if(process.argv[3])await page.locator('aside').screenshot({path:path.join(process.argv[3],width+'.png')})
     assert.equal(await page.locator('#title').textContent(),threads[2].title)
     assert(await page.locator('#sync').isVisible())
     assert.equal(await page.locator('footer > *').count(),2)
     assert(await page.locator('footer').evaluate(n=>n.offsetHeight<=56&&n.scrollWidth<=n.clientWidth))
     await page.click('#computer')
     assert(!await page.locator('#computers').isVisible()) // only one device
     await page.click('#settings')
     assert.equal(await page.locator('#accountName').textContent(),'tester')
     assert(await page.locator('#accountPage #out').isVisible())
     if(process.argv[3]&&width===1220)await page.locator('#accountPage').screenshot({path:path.join(process.argv[3],'settings.png')})
     await page.click('#openUpdates')
     await page.click('#updatePage .cancel')
     assert.equal(await page.evaluate(()=>window.checkCount),1)
     await page.click('#fresh')
     assert.equal(await page.locator('#close,#open').filter({visible:true}).count(),0)
     assert(await page.evaluate(()=>{
       const rail=document.querySelector('aside').getBoundingClientRect(),room=document.querySelector('#room').getBoundingClientRect()
       return rail.left===0&&rail.width>170&&room.left===rail.right&&room.right<=innerWidth+1
     }))
     assert(await nav.evaluate(n=>{n.scrollTop=160;const scrolled=n.scrollTop>0;n.scrollTop=0;return scrolled&&n.scrollWidth<=n.clientWidth}))
     console.log('fixed sidebar',width)
    }
   }else{
    const touch=await page.context().newCDPSession(page)
    async function swipe(from,to){
     for(let i=0;i<=8;i++){
      await touch.send('Input.dispatchTouchEvent',{type:i?'touchMove':'touchStart',touchPoints:[{x:from+(to-from)*i/8,y:245}]})
     }
     await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]})
    }
    for(const width of [320,390,920]){
     await page.setViewportSize({width,height:width===390?790:420})
     await nav.waitFor({state:'hidden'})
     assert.equal(await page.locator('#room').evaluate(n=>n.offsetWidth),width)
     await page.click('#open');await rows.nth(1).click()
     await nav.waitFor({state:'hidden'})
     await swipe(45,295)
     await page.waitForFunction(()=>document.querySelector('aside').getBoundingClientRect().left===0)
     assert(await page.locator('footer #settings').isVisible())
     const host=page.locator('footer #computer'), menu=page.locator('#computers')
     assert.equal(await host.textContent(),'公司')
     const [accountBox,hostBox]=await Promise.all([page.locator('footer #settings').boundingBox(),host.boundingBox()])
     assert(Math.abs(accountBox.y-hostBox.y)<1 && accountBox.x+accountBox.width<=hostBox.x)
     assert(await page.locator('footer').evaluate(f=>f.scrollWidth<=f.clientWidth))
     await host.tap()
     await menu.waitFor()
     await page.waitForTimeout(220)
     const box=await menu.boundingBox()
     assert(Math.abs(box.x+box.width-hostBox.x-hostBox.width)<2&&box.y+box.height<hostBox.y&&box.y>0)
     assert.equal(await menu.locator('[aria-current=true]').textContent(),'公司')
     if(process.argv[3])await page.screenshot({path:path.join(process.argv[3],'picker-'+width+'.png')})
     if(width===320){
       await page.touchscreen.tap(14,46)
       devices.push({id:'home',name:'家里电脑',online:false})
     }else{
       await menu.locator('[data-device=home][data-online=false]').waitFor()
       assert.equal(await menu.locator('[data-device=home]').textContent(),'家里')
       await page.evaluate(()=>window.goBack())
     }
     await menu.waitFor({state:'hidden'})
     await swipe(260,20)
     await nav.waitFor({state:'hidden'})
    }
    await page.click('#open')
    await page.tap('#computer')
    await Promise.all([page.waitForEvent('load'),page.tap('#computers [data-device=home]')])
    await page.click('#open')
    assert.equal(await page.locator('footer #computer').textContent(),'家里')
    await page.click('#settings')
    assert(await page.locator('#accountPage #out').isVisible())
    console.log('phone drawer OK')
   }
   assert.deepEqual(errors,[])
   await page.close()
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})


