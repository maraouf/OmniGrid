// The page's real Alpine component, built in Node with just enough of a browser
// around it. Used through `run_page` in support.py.
import {pathToFileURL} from 'node:url';
const nothing = () => {};
const el = () => new Proxy(function () {}, {
  get: (_t, k) => k === Symbol.toPrimitive ? () => '' : k === 'then' ? undefined : k === 'length' ? 0
    : k === Symbol.iterator ? function* () {} : ['value', 'textContent', 'innerHTML', 'className'].includes(k) ? '' : el(),
  apply: () => el(), construct: () => el(), set: () => true, has: () => true });
const store = new Map();
globalThis.localStorage = {getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => void store.set(k, String(v)), removeItem: k => void store.delete(k), key: () => null, length: 0};
globalThis.sessionStorage = globalThis.localStorage;
globalThis.window = globalThis;
globalThis.document = {documentElement: el(), body: el(), head: el(), cookie: '', hidden: false, visibilityState: 'visible', title: '',
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null, createElement: () => el(), addEventListener: nothing, removeEventListener: nothing, activeElement: null};
globalThis.location = new URL('http://localhost/');
globalThis.history = {pushState: nothing, replaceState: nothing, state: null};
globalThis.matchMedia = () => ({matches: false, addEventListener: nothing, addListener: nothing});
globalThis.addEventListener = nothing; globalThis.removeEventListener = nothing;
globalThis.requestAnimationFrame = f => setTimeout(f, 0); globalThis.cancelAnimationFrame = clearTimeout;
globalThis.getComputedStyle = () => ({getPropertyValue: () => '#123456'});
globalThis.Alpine = {data: nothing, raw: x => x, reactive: x => x};
globalThis.I18N = {locale: 'en', load: async () => {}, dict: {}, t: (k, v) => k + (v ? ' ' + JSON.stringify(v) : '')};
globalThis.t = (k, v) => k + (v ? ' ' + JSON.stringify(v) : '');
globalThis.Swal = {fire: async () => ({isConfirmed: true})};
globalThis.EventSource = class { addEventListener() {} close() {} };
await import(pathToFileURL(process.cwd() + '/static/js/app.js').href);
// `answer(url, options)` stands in for the server: it returns the JSON body, or a
// Response. Without it the settings requests go to `base`, with `headers`, and
// anything else gets {} so that no test reaches past this machine.
export function make({answer, base, headers} = {}) {
  const real = globalThis.realFetch || (globalThis.realFetch = fetch);
  const asked = [];
  globalThis.fetch = async (url, o = {}) => {
    const row = {url: String(url), method: o.method || 'GET', body: o.body ? JSON.parse(o.body) : null};
    asked.push(row);
    let r;
    if (answer) {
      const a = await answer(row.url, row);
      r = a instanceof Response ? a : new Response(JSON.stringify(a ?? {}), {status: 200});
    } else {
      const known = /^\/api\/(settings|me|admin\/tuning)\b/.test(row.url);
      r = !known ? new Response('{}', {status: 200}) : await real(base + url, {...o, headers: {...(o.headers || {}), ...headers}});
    }
    row.status = r.status;
    row.text = r.status >= 400 ? (await r.clone().text()).slice(0, 400) : '';
    return r;
  };
  const page = window.app();
  page.$nextTick = f => (f ? f() : Promise.resolve());
  page.$watch = nothing; page.$refs = {}; page.$el = el(); page.$dispatch = nothing;
  page.toasts = [];
  page.showToast = (msg, kind) => page.toasts.push([kind || 'success', msg]);
  page.me = {role: 'admin', username: 'admin1'};
  return {page, asked};
}
export function done(result) {
  console.log('RESULT ' + JSON.stringify(result));
  process.exit(0);
}
