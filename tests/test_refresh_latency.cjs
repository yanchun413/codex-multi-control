const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
(async () => {
  let releaseList, detailStarted = false;
  const list = new Promise(resolve => { releaseList = resolve; });
  const elements = new Map();
  const context = vm.createContext({
    $: id => { if (!elements.has(id)) elements.set(id, {}); return elements.get(id); },
    activeDevice: 'office', busy: false, data: null, lastListCheck: 0, Date,
    get: () => list,
    render: () => {},
    loadDetail: async () => { detailStarted = true; },
  });
  vm.runInContext(source.slice(source.indexOf('async function performRefresh()'), source.indexOf('function setSettings(')), context);
  const request = vm.runInContext('performRefresh()', context);
  await Promise.resolve();
  assert.equal(detailStarted, true, 'current chat must refresh before the slow full list returns');
  releaseList({threads: []});
  await request;
  console.log('PASS: slow full list does not delay the current chat');
})().catch(error => { console.error(error); process.exitCode = 1; });
