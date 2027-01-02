'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const dir = __dirname + '/../resource/client/ui-web/';
const markup = fs.readFileSync(dir + 'index.php', 'utf8');
assert.match(markup, /src="js\/proxy-switch.js"/);
assert.doesNotMatch(markup, /fa-toggle-on|act\/proxyStop.php/);
assert.match(markup, /data-selected="\$selected"/);
const elements = new Map(), posts = [], probes = [];
function $(name) {
  if (typeof name === 'function') return name();
  if (!elements.has(name)) elements.set(name, {
    on(key, fn) { this[key] = fn; return this; },
    prop(key, value) { this[key] = value; return this; },
    attr(key, value) { this[key] = value; return this; },
    text(value) { this.label = value; return this; },
    removeClass() { this.class = ''; return this; },
    toggleClass(key, value) { this[key] = value; return this; }
  });
  return elements.get(name);
}
$.post = (url, params, cb, type) => {
  assert.equal(type, 'json');
  const req = {url, done(fn) { this.resolve = fn; return this; }, fail(fn) { this.reject = fn; return this; }};
  posts.push(req);
  return req;
};
$.get = (url, fn) => probes.push({url, fn});
$.trim = value => value.trim();
$.when = () => ({always() {}});
vm.runInNewContext(fs.readFileSync(dir + 'js/proxy-switch.js', 'utf8'), {window:{}, jQuery:$, clearTimeout});
const stop = $('#buttonProxyStop'), restart = $('#buttonProxyRestart');
const node = $('#nodeTable [data-selected="true"]');
assert.equal(posts[0].url, './act/proxyStatus.php');
posts.shift().resolve({state:'on', udp:true});
assert.equal(node['btn-success'], true);
assert.equal($('#buttonOnUDP')['btn-success'], true);
const old = probes.find(p => p.url.endsWith('testGoogle.php'));
probes.length = 0;
stop.click();
stop.click();
assert.equal(posts.length, 1);
assert.equal(posts[0].url, './act/proxyStop.php');
assert.equal(restart.disabled, true);
posts.shift().resolve({state:'off', udp:false});
old.fn('ONLINE');
assert.equal($('#testYoutue').label, '直连模式');
assert.equal(probes.length, 1);
assert.equal(stop.disabled, true);
assert.equal(node['btn-success'], false);
assert.equal($('#buttonOnUDP')['btn-success'], false);
assert.equal(restart.label, '开启代理');
assert.match($('#proxyIcon').class, /toggle-off/);
restart.click();
assert.equal(posts[0].url, './act/proxyRestart.php');
posts.shift().resolve({state:'on', udp:true});
assert.equal(stop.disabled, false);
assert.equal(restart.label, '重启代理');
stop.click();
posts.shift().reject();
assert.equal(posts[0].url, './act/proxyStatus.php');
posts.shift().resolve({state:'partial'});
assert.match($('#proxyStatus').label, /异常/);
restart.click();
posts.shift().reject();
posts.shift().reject();
assert.match($('#proxyStatus').label, /未知/);
assert.equal(restart.disabled, false);
assert.equal($('#buttonProxyLoading').class, '');
console.log('Proxy switch UI tests passed');
