'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.join(__dirname, '../resource/client/ui-web');
const source = fs.readFileSync(path.join(web, 'js/apple-direct.js'), 'utf8');

function fixture(enabled = false) {
  const elements = new Map();
  for (const id of ['buttonOnAPPLE', 'buttonOffAPPLE', 'buttonOnAPPLEloading', 'buttonOffAPPLEloading', 'appleDirectStatus']) {
    elements.set(id, {attrs: {}, disabled: false, label: ''});
  }
  const on = elements.get('buttonOnAPPLE');
  const off = elements.get('buttonOffAPPLE');
  on.attrs['aria-pressed'] = String(enabled);
  const requests = [];
  function $(value) {
    if (typeof value === 'function') { value(); return; }
    const list = value.split(',').map(s => elements.get(s.trim().slice(1)));
    assert(list.every(Boolean), 'unexpected selector: ' + value);
    return {
      attr(key, val) { if (val === undefined) return list[0].attrs[key]; list.forEach(e => e.attrs[key] = val); return this; },
      prop(key, val) { list.forEach(e => e[key] = val); return this; },
      text(val) { list.forEach(e => e.label = val); return this; },
      click(fn) { list.forEach(e => e.click = fn); return this; },
      removeClass(names) { list.forEach(e => e.attrs.class = (e.attrs.class || '').split(' ').filter(c => !names.split(' ').includes(c)).join(' ')); return this; }
    };
  }
  $.post = (url, params, callback, dataType) => {
    const request = {url, dataType}; requests.push(request);
    return {done(fn) { request.success = fn; return this; }, fail(fn) { request.failure = fn; return this; },
      always(fn) { request.complete = fn; return this; }};
  };
  vm.runInNewContext(source, {jQuery: $});
  return {on, off, requests, status: elements.get('appleDirectStatus'),
    finish(result) { const request = requests.at(-1); request.success(result); request.complete(); }};
}

const toggle = fixture();
toggle.on.click();
assert.equal(toggle.requests[0].url, './act/onAPPLE.php');
assert.equal(toggle.requests[0].dataType, 'json');
assert(toggle.on.disabled && toggle.off.disabled);
assert.equal(toggle.on.attrs['aria-pressed'], 'false'); // No optimistic success.
toggle.on.click(); toggle.off.click();
assert.equal(toggle.requests.length, 1);
toggle.finish({appleDirect: true});
assert.equal(toggle.on.attrs['aria-pressed'], 'true');
assert(!toggle.on.disabled && !toggle.off.disabled);
toggle.on.click(); // Clicking the same active button must disable Apple direct.
assert.equal(toggle.requests[1].url, './act/offAPPLE.php');
toggle.finish({appleDirect: false});
assert.equal(toggle.on.attrs['aria-pressed'], 'false');
assert.equal(toggle.off.attrs['aria-pressed'], 'true');

const close = fixture(true);
close.off.click();
assert.equal(close.requests[0].url, './act/offAPPLE.php');
close.finish({appleDirect: false});
assert.equal(close.on.attrs['aria-pressed'], 'false');

const fail = fixture(true);
fail.off.click(); fail.requests[0].failure(); fail.requests[0].complete();
assert.equal(fail.on.attrs['aria-pressed'], 'true');
assert(!fail.on.disabled && !fail.off.disabled);
assert(fail.status.label.includes('失败'));
fail.on.click(); // Failure releases the guard and permits retry.
assert.equal(fail.requests.length, 2);

const invalid = fixture();
invalid.on.click(); invalid.finish({});
assert.equal(invalid.on.attrs['aria-pressed'], 'false');
assert(invalid.status.label.includes('未确认'));

const confirmed = fixture();
confirmed.on.click(); confirmed.finish({appleDirect: false});
assert.equal(confirmed.on.attrs['aria-pressed'], 'false'); // Respect confirmed state.

const page = fs.readFileSync(path.join(web, 'index.php'), 'utf8');
assert(page.includes('src="js/apple-direct.js"'));
assert(!page.includes("$('#buttonOnAPPLE').click"));
assert(!page.includes("$('#buttonOffAPPLE').click"));
assert(!page.includes('strpos("$apple"'));
console.log('Apple direct UI: same-button toggle, explicit close, pending guard, failure, retry and confirmed state passed.');
