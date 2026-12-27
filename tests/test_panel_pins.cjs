const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
const context = vm.createContext({document:{getElementById:()=>({value:''})},matchMedia:()=>({matches:false})});
vm.runInContext(source.slice(0,source.indexOf('function syncComposer()'))+'\nfunction deviceName(){return "test";}', context);
const now=Date.now()/1000;
const threads=[{id:'a',title:'a',lastEventAt:now,updated_at:now,status:'running'},
 {id:'b',title:'b',lastEventAt:now-1,updated_at:now-1,status:'completed',pinned:true},
 {id:'old',title:'old',lastEventAt:now-86400*5,updated_at:now-86400*5,status:'completed'}];
function render(pins){context.snapshot={threads,panelPins:pins};return vm.runInContext("activeDevice='office';data=snapshot;listHTML(visible())",context);}
const ids=html=>Array.from(html.matchAll(/data-id="([^"]+)"/g),m=>m[1]);
assert.deepEqual(ids(render([])),['a','b']);
assert.ok(!render([]).includes('>置顶</h4>'),'native Codex pin must not become a panel pin');
let html=render(['old','b']);
assert.deepEqual(ids(html),['old','b','a'],'panel pins appear first, including older pinned chats in Recent');
assert.equal((html.match(/data-id="b"/g)||[]).length,1,'pinned chat must not repeat in date groups');
threads[0].lastEventAt=now+20;
assert.deepEqual(ids(render(['old','b'])),['old','b','a'],'replies must not reorder pinned chats');
assert.deepEqual(ids(render([])),['a','b'],'unpin restores the stable normal position');
context.query='old';
vm.runInContext("document.getElementById=()=>({value:query})",context);
assert.deepEqual(ids(render(['old','b'])),['old'],'search applies to the pinned section');
console.log('PASS: independent native/panel pins, persistent pin order, no duplicate rows, older pins and search');
