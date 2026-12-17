// Run the browser keyboard handlers with a delayed HTTP transport.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(`${__dirname}/../ui/index.html`, 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const listeners = {}, sent = [], replies = [];
let typing = false;
vm.runInNewContext(script.slice(script.indexOf('const KEYMAP'), script.indexOf('let audio,')), {
  window: {addEventListener: (key, fn) => { listeners[key] = fn; }},
  document: {
    activeElement: {closest: () => typing},
    getElementById: () => ({addEventListener() {}}),
  },
  fetch(path, options) {
    assert.equal(path, '/api/input');
    sent.push(JSON.parse(options.body));
    return new Promise(resolve => replies.push(resolve));
  },
});
const key = (event, code) => listeners[event]({code, preventDefault() {}});
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  key('keydown', 'ArrowRight');
  key('keyup', 'ArrowRight');
  await tick();
  assert.deepEqual(sent, [{input: 'right', pressed: true}]);
  replies.shift()({ok: true});
  await tick();
  assert.deepEqual(sent.pop(), {input: 'right', pressed: false});
  replies.shift()({ok: true});
  sent.length = 0;
  key('keydown', 'KeyX');
  typing = true;
  key('keyup', 'KeyX');
  key('keydown', 'ArrowUp');
  key('keyup', 'ArrowUp');
  await tick();
  replies.shift()({ok: true});
  await tick();
  assert.deepEqual(sent, [{input: 'a', pressed: true}, {input: 'a', pressed: false}]);
  replies.shift()({ok: true});
  typing = false;
  key('keydown', 'ArrowLeft');
  await tick();
  listeners.blur();
  replies.shift()({ok: true});
  await tick();
  assert.deepEqual(sent.at(-1), {input: 'left', pressed: false});
})();
