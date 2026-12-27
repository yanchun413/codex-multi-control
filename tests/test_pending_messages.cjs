const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
const pendingMessages = new Map();
const context = vm.createContext({pendingMessages, Date, URL, activeDevice:'office', selected:'chat', document:{baseURI:'https://example.test/'}});
vm.runInContext(source.slice(source.indexOf('function prunePending('), source.indexOf('function renderConversation(')), context);
function pending(key, extra = {}) {
  pendingMessages.set(key, {key,device:'office',threadId:'chat',text:'hello',images:[],timestamp:Date.now()/1000,expires:Date.now()+60000,knownIds:new Set(['old']),hadSnapshot:true,...extra});
}
function reconcile(events) {context.events=events;vm.runInContext('reconcilePending(events)',context);}
function message(id,text='hello',images=[]) {return {id,type:'userMessage',text,images,timestamp:Date.now()/1000};}
pending('a');reconcile([message('old')]);assert.equal(pendingMessages.size,1,'old identical message must not confirm a new send');
reconcile([message('old'),message('new')]);assert.equal(pendingMessages.size,0);
pending('a');pending('b');reconcile([message('old'),message('new')]);assert.equal(pendingMessages.size,1,'one actual message must confirm only one send');
reconcile([message('old'),message('new')]);assert.equal(pendingMessages.size,1,'refresh must not reuse the same confirmation');
reconcile([message('old'),message('new'),message('newer')]);assert.equal(pendingMessages.size,0);
pending('image',{text:'',images:[{id:'one'}]});reconcile([message('image','',[{url:'/api/uploads?id=other'}])]);assert.equal(pendingMessages.size,1);
reconcile([message('confirmed-image','',[{url:'/api/uploads?id=one&device=office'}])]);assert.equal(pendingMessages.size,0);
pending('different',{device:'home'});reconcile([message('new')]);assert.equal(pendingMessages.size,1,'receipts from another computer must not match');
pendingMessages.clear();for(let i=0;i<40;i++)pending(String(i));vm.runInContext('prunePending()',context);assert.equal(pendingMessages.size,32);
pendingMessages.clear();pending('expired',{expires:0});vm.runInContext('prunePending()',context);assert.equal(pendingMessages.size,0);
console.log('PASS: pending message reconciliation, repeated text, image identity, device isolation, expiration/count bounds');
