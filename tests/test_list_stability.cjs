// Runs the real list renderer without dependencies or network requests.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
const context = vm.createContext({
  document: {getElementById: () => ({value: ''})},
  matchMedia: () => ({matches: false}),
});
vm.runInContext(source.slice(0, source.indexOf('function syncComposer()')) + '\nfunction deviceName(){return "test";}', context);
const now = Math.floor(Date.now() / 1000);
function thread(id, age, status = 'running') {
  return {id, title: id, updated_at: now - age, lastEventAt: now - age, status, label: status};
}
function render(threads, device = 'company', shown = threads) {
  context.snapshot = threads;
  context.shown = shown;
  context.device = device;
  return vm.runInContext('activeDevice=device;data={threads:snapshot};listHTML(shown)', context);
}
const ids = html => Array.from(html.matchAll(/data-id="([^"]+)"/g), m => m[1]);
let threads = [thread('a', 1), thread('b', 3), thread('c', 5)];
assert.deepEqual(ids(render(threads)), ['a', 'b', 'c']);
threads = [thread('c', 0), thread('b', 1), thread('a', 2)];
assert.deepEqual(ids(render(threads)), ['a', 'b', 'c'], 'a reply must not reorder existing chats');
const headings = html => Array.from(html.matchAll(/<h4 class="thread-group">(.*?)<\/h4>/g), m => m[1]);
const before = render(threads);
threads = [thread('c', 0, 'completed'), thread('b', 1), thread('a', 2)];
assert.deepEqual(ids(render(threads)), ['a', 'b', 'c'], 'completion must not move a chat');
assert.deepEqual(headings(render(threads)), headings(before), 'completion must not move chats between groups');
assert.deepEqual(ids(render(threads, 'company', [threads[0]])), ['c']);
assert.deepEqual(ids(render(threads)), ['a', 'b', 'c'], 'filtering must not reset order');
threads.push(thread('new', 0));
assert.deepEqual(ids(render(threads)), ['new', 'a', 'b', 'c'], 'a newly discovered chat appears first');
threads = threads.filter(t => t.id !== 'b');
assert.deepEqual(ids(render(threads)), ['new', 'a', 'c']);
assert.deepEqual(ids(render([thread('b', 0), thread('a', 3)], 'home')), ['b', 'a'], 'a different device starts its own list');
const dated = [thread('today', 1), thread('older', 3 * 86400, 'completed')];
const datedBefore = render(dated, 'dates');
dated[1] = thread('older', 0);
assert.deepEqual(ids(render(dated, 'dates')), ['today', 'older'], 'activity across date boundaries must not move a chat');
assert.deepEqual(headings(render(dated, 'dates')), headings(datedBefore));
render([dated[0]], 'dates');
assert.equal(vm.runInContext('listOrder.ids.length===1&&listOrder.groups.size===1', context), true, 'removed chats must be pruned');
console.log('PASS: reply/completion stability, filters, new/removed chats and device changes');
