// Tests for the server-side usage metrics (functions/lib/metrics.js). Run: node --test tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clientClass, deviceClass, refHost, observe, record, isBot, mcpClient, MCP_CLIENTS } from '../functions/lib/metrics.js';

const FIREFOX = 'Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0';
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1';
const IPAD = 'Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1';
const ANDROID_TAB = 'Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 Chrome/126.0 Safari/537.36';
const ANDROID_PHONE = 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/126.0 Mobile Safari/537.36';

// A browser sends Accept-Language with every request; pass lang: null for a client that sends none.
function req(path, { ua = FIREFOX, method = 'GET', referer, country = 'IN', headers = {}, lang = 'en-IN,en;q=0.9', asn, org } = {}) {
  const h = new Headers(headers);
  if (lang) h.set('accept-language', lang);
  if (ua) h.set('user-agent', ua);
  if (referer) h.set('referer', referer);
  const r = new Request('https://yellide.com' + path, { method, headers: h });
  // request.cf is not settable on a Node Request; observe() reads it through this field
  const cf = { ...(country && { country }), ...(asn && { asn }), ...(org && { asOrganization: org }) };
  Object.defineProperty(r, 'cf', { value: Object.keys(cf).length ? cf : undefined });
  return r;
}
const html = (status = 200) => new Response('<!doctype html>', { status, headers: { 'content-type': 'text/html; charset=utf-8' } });
const json = (status = 200) => new Response(status === 304 ? null : '{}', { status, headers: { 'content-type': 'application/json' } });
// what our own pages send with each fetch
const SAME = { 'sec-fetch-site': 'same-origin' };
const has = (pairs, dim, key) => pairs.some(([d, k]) => d === dim && k === key);
const dims = pairs => pairs.map(([d]) => d);

test('clientClass: browsers are human, AI crawlers are llm, scripts are bot', () => {
  assert.equal(clientClass(FIREFOX), 'human');
  assert.equal(clientClass(IPHONE), 'human');
  assert.equal(clientClass('Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)'), 'llm');
  assert.equal(clientClass('Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0)'), 'llm');
  assert.equal(clientClass('Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'), 'bot');
  assert.equal(clientClass('curl/8.4.0'), 'bot');
  assert.equal(clientClass('python-requests/2.32'), 'bot');
  assert.equal(clientClass('Mozilla/5.0 HeadlessChrome/126.0'), 'bot');
  assert.equal(clientClass('Lightpanda/1.0'), 'bot');   // opened 12,414 species pages on 21 Nov, counted as people
  assert.equal(clientClass(''), 'bot');
  assert.equal(clientClass(null), 'bot');
});

test('a page asked for with no Sec-Fetch header and no Accept-Language is not a person, whatever browser it names', () => {
  const CHROME = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';
  const nav = { 'sec-fetch-site': 'none', 'sec-fetch-mode': 'navigate', 'sec-fetch-dest': 'document' };
  assert.ok(has(observe(req('/species/K1/aus-bus', { ua: CHROME, headers: nav }), html()), 'class', 'human'));      // a real Chrome
  assert.deepEqual(observe(req('/species/K1/aus-bus', { ua: CHROME, lang: null }), html()), [['class', 'bot']]);     // neither header
  assert.ok(has(observe(req('/species/K1/aus-bus', { ua: CHROME }), html()), 'class', 'human'));                     // Accept-Language only (Safari before 16.4)
  assert.ok(has(observe(req('/species/K1/aus-bus', { ua: CHROME, lang: null, headers: nav }), html()), 'class', 'human'));   // Sec-Fetch only
});

test('deviceClass: mobile, tablet or desktop from the user agent', () => {
  assert.equal(deviceClass(FIREFOX), 'desktop');
  assert.equal(deviceClass(IPHONE), 'mobile');
  assert.equal(deviceClass(ANDROID_PHONE), 'mobile');
  assert.equal(deviceClass(IPAD), 'tablet');
  assert.equal(deviceClass(ANDROID_TAB), 'tablet');
});

test('refHost: external host only, never the path or query; own hosts are dropped', () => {
  assert.equal(refHost('https://www.google.com/search?q=private+words'), 'google.com');
  assert.equal(refHost('https://Twitter.com/someone/status/1'), 'twitter.com');
  assert.equal(refHost('https://yellide.com/ledger'), null);
  assert.equal(refHost('https://abc123.overlooked-india.pages.dev/'), null);   // previews, and links still on the old address
  assert.equal(refHost('https://overlooked-india.pages.dev/ledger'), null);
  assert.equal(refHost('http://localhost:8000/'), null);
  assert.equal(refHost('not a url'), null);
  assert.equal(refHost(''), null);
  assert.equal(refHost(null), null);
});

test('page view: path, country, device, class and referrer host', () => {
  const p = observe(req('/ledger', { referer: 'https://www.google.com/search?q=x' }), html());
  assert.ok(has(p, 'class', 'human'));
  assert.ok(has(p, 'page', '/ledger'));
  assert.ok(has(p, 'country', 'IN'));
  assert.ok(has(p, 'device', 'desktop'));
  assert.ok(has(p, 'ref', 'google.com'));
  assert.ok(!JSON.stringify(p).includes('search?q'));
});

test('page view: trailing slash and .html are folded into one path', () => {
  assert.ok(has(observe(req('/'), html()), 'page', '/'));
  assert.ok(has(observe(req('/method/'), html()), 'page', '/method'));
  assert.ok(has(observe(req('/method.html'), html()), 'page', '/method'));
});

test('page view: no referrer row for direct visits or internal navigation', () => {
  assert.ok(!dims(observe(req('/'), html())).includes('ref'));
  assert.ok(!dims(observe(req('/', { referer: 'https://yellide.com/ledger' }), html())).includes('ref'));
});

test('front page URL parameters record view, group and state selections', () => {
  const p = observe(req('/?view=iucn&group=birds&state=29'), html());
  assert.ok(has(p, 'view', 'iucn'));
  for (const v of ['observed', 'recent', 'waiting', 'identified']) assert.ok(has(observe(req(`/?view=${v}`), html()), 'view', v), v);
  assert.ok(has(p, 'group', 'birds'));
  assert.ok(has(p, 'state', '29'));
});

test('front page URL parameters: malformed values are dropped, not stored', () => {
  const p = observe(req('/?view=<script>&group=' + 'x'.repeat(200) + '&state=karnataka'), html());
  assert.deepEqual(dims(p).filter(d => ['view', 'group', 'state'].includes(d)), []);
});

test('species page open records the species key from the page URL', () => {
  assert.ok(has(observe(req('/species?key=2435099'), html()), 'species', '2435099'));
  assert.ok(has(observe(req('/species?key=6W3C4'), html()), 'species', '6W3C4'));
  assert.ok(!dims(observe(req('/species?key=a%20b%3Cc'), html())).includes('species'));
  assert.ok(!dims(observe(req('/species'), html())).includes('species'));
  // the page's own address since 11 Nov 2026: one page, /species, and the key from the path
  const p = observe(req('/species/6W3C4/ardeotis-nigriceps'), html());
  assert.ok(has(p, 'species', '6W3C4') && has(p, 'page', '/species'));
  assert.ok(!dims(observe(req('/species/a%20b%3Cc/x'), html())).includes('species'));
});

test('bots and AI crawlers bump only their class counter', () => {
  const p = observe(req('/species?key=1', { ua: 'Mozilla/5.0 (compatible; GPTBot/1.2)' }), html());
  assert.deepEqual(p, [['class', 'llm']]);
  assert.deepEqual(observe(req('/', { ua: 'curl/8' }), html()), [['class', 'bot']]);
});

test('a page from a hosting network is a bot whatever browser it names (24 Dec 2026: a crawler from cloud servers)', () => {
  const CHROME = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36';
  for (const net of [{ asn: 45102 }, { asn: 132203 }, { asn: 136907 }, { asn: 16509 }, { asn: 99999, org: 'Alibaba US Technology Co., Ltd.' },
    { asn: 99998, org: 'Huawei Cloud Service data center' }, { asn: 99997, org: 'DigitalOcean, LLC' }]) {
    assert.deepEqual(observe(req('/species/6W3C4/x', { ua: CHROME, country: 'SG', ...net }), html()), [['class', 'bot']], JSON.stringify(net));
  }
  // People: a home or mobile network, and Cloudflare WARP (people use it as a VPN), stay human.
  for (const net of [{ asn: 55836, org: 'Reliance Jio Infocomm Limited' }, { asn: 9829, org: 'National Internet Backbone' },
    { asn: 13335, org: 'Cloudflare, Inc.' }, {}]) {
    assert.ok(has(observe(req('/species/6W3C4/x', { ua: CHROME, ...net }), html()), 'species', '6W3C4'), JSON.stringify(net));
  }
  // Our own page's fetches from such a network count nothing; a script on a cloud server reading the API is use.
  assert.deepEqual(observe(req('/data/layers/master/2026-12/search/ab.json', { headers: SAME, asn: 45102 }), json()), []);
  assert.deepEqual(observe(req('/data/latest.json', { ua: 'python-requests/2.32', lang: null, asn: 16509 }), json()), [['mode', 'api']]);
});

test("Meta's web indexer is a crawler", () => {
  const META = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 (compatible; meta-webindexer/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/crawler))';
  assert.equal(clientClass(META), 'bot');
  assert.ok(isBot(META));
});

test('prefetches, HEAD requests, errors and non-HTML responses are not page views', () => {
  assert.deepEqual(observe(req('/', { headers: { 'sec-purpose': 'prefetch' } }), html()), []);
  assert.deepEqual(observe(req('/', { method: 'HEAD' }), html()), []);
  assert.deepEqual(observe(req('/nope'), html(404)), []);
  assert.deepEqual(observe(req('/robots.txt'), new Response('x', { headers: { 'content-type': 'text/plain' } })), []);
});

test('search shard fetch records the two-letter prefix only', () => {
  const p = observe(req('/data/layers/master/2026-10/search/pa.json', { headers: SAME }), json());
  assert.deepEqual(p, [['search', 'pa']]);
  assert.deepEqual(observe(req('/data/layers/master/2026-10/search/a_.json', { headers: SAME }), json(304)), [['search', 'a_']]);
  // places.json loads with every front page, so it says nothing about a search
  assert.deepEqual(observe(req('/data/layers/master/2026-10/search/places.json', { headers: SAME }), json()), []);
});

test('group file fetch records the group index', () => {
  assert.deepEqual(observe(req('/data/layers/master/2026-10/g/12.json', { headers: SAME }), json()), [['group_open', '12']]);
});

test('other data files, failed fetches and bot fetches record nothing', () => {
  assert.deepEqual(observe(req('/data/latest.json', { headers: SAME }), json()), []);
  assert.deepEqual(observe(req('/data/layers/master/2026-10/summary.json', { headers: SAME }), json()), []);
  assert.deepEqual(observe(req('/data/layers/master/2026-10/search/pa.json', { headers: SAME }), json(404)), []);
  assert.deepEqual(observe(req('/data/layers/master/2026-10/g/1.json', { ua: 'curl/8', headers: SAME }), json()), []);
});

test('link out to iNaturalist from the shortlist page records the group key only', () => {
  const go = (path, status = 302, ua) => observe(req(path, { ua }), new Response(null, { status, headers: { location: 'https://www.inaturalist.org/observations/1' } }));
  assert.deepEqual(go('/go/inat/123456789?g=true-bugs'), [['inat_out', 'true-bugs']]);
  assert.deepEqual(go('/go/inat/1?g=birds'), [['inat_out', 'birds']]);
  assert.deepEqual(go('/go/inat/1?g=Birds'), []);
  assert.deepEqual(go('/go/inat/1?g=a--b'), []);
  assert.deepEqual(go('/go/inat/1'), []);
  assert.deepEqual(go('/go/inat/1?g=birds', 404), []);
  assert.deepEqual(go('/go/inat/1?g=birds', 302, 'curl/8'), []);
});

test('no IP, cookie or user agent string is ever part of the output', () => {
  const r = req('/?group=birds', { headers: { 'cf-connecting-ip': '203.0.113.9', cookie: 'id=abc' } });
  const out = JSON.stringify(observe(r, html()));
  assert.ok(!out.includes('203.0.113.9'));
  assert.ok(!out.includes('abc'));
  assert.ok(!out.includes('Firefox'));
});

test('record: one upsert per pair in a single batch, keyed by day', async () => {
  const calls = [];
  const db = {
    prepare: sql => ({ bind: (...a) => ({ sql, a }) }),
    batch: async stmts => { calls.push(stmts); },
  };
  await record(db, '2026-10-17', [['page', '/'], ['country', 'IN']]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].length, 2);
  assert.match(calls[0][0].sql, /ON CONFLICT\(day, dim, key\) DO UPDATE SET n = n \+ 1/);
  assert.deepEqual(calls[0][0].a, ['2026-10-17', 'page', '/']);
});

test('record: does nothing without a binding or pairs, and never throws', async () => {
  await record(undefined, '2026-10-17', [['page', '/']]);
  await record({ prepare: () => { throw new Error('x'); } }, '2026-10-17', [['page', '/']]);
  let called = false;
  await record({ prepare: () => ({ bind: () => ({}) }), batch: async () => { called = true; } }, '2026-10-17', []);
  assert.equal(called, false);
});

test('record: a refused write leaves one warning line with the error only, never the counts or the request', async () => {
  const seen = [], warn = console.warn;
  console.warn = (...a) => seen.push(a.join(' '));
  try {
    await record({ prepare: () => ({ bind: () => ({}) }), batch: async () => { throw new Error('D1_ERROR: D1 DB is overloaded.'); } },
      '2026-12-24', [['species', '6W3C4'], ['country', 'SG']]);
  } finally { console.warn = warn; }
  assert.equal(seen.length, 1);
  assert.match(seen[0], /^metrics: D1 write failed: D1_ERROR: D1 DB is overloaded\.$/);
  assert.ok(!/6W3C4|SG/.test(seen[0]));
});

test('middleware: response passes through; nothing is scheduled without the binding', async () => {
  const { onRequest } = await import('../functions/_middleware.js');
  const res = html();
  const waits = [];
  const out = await onRequest({ request: req('/'), env: {}, next: async () => res, waitUntil: p => waits.push(p) });
  assert.equal(out, res);
  assert.equal(waits.length, 0);
});

test('middleware: with the binding, counts go to waitUntil and a failing D1 changes nothing', async () => {
  const { onRequest } = await import('../functions/_middleware.js');
  const res = json();
  const waits = [];
  const METRICS = { prepare: () => ({ bind: () => ({}) }), batch: async () => { throw new Error('D1 down'); } };
  const out = await onRequest({ request: req('/data/layers/master/m/g/3.json'), env: { DB: METRICS }, next: async () => res, waitUntil: p => waits.push(p) });
  assert.equal(out, res);
  assert.equal(waits.length, 1);
  await waits[0];
});

// ---------------------------------------------------------------- use by mode (decision 18 Nov 2026)

test('isBot: crawlers and empty agents are bots; browsers, scripts and AI clients acting for a person are not', () => {
  for (const ua of ['Mozilla/5.0 (compatible; Googlebot/2.1)', 'Mozilla/5.0 (compatible; GPTBot/1.2)', 'ClaudeBot/1.0',
    'Mozilla/5.0 HeadlessChrome/126.0', 'Lightpanda/1.0', 'facebookexternalhit/1.1', 'UptimeRobot/2.0', '', null]) assert.equal(isBot(ua), true, ua);
  for (const ua of [FIREFOX, 'curl/8.4.0', 'python-requests/2.32', 'node', 'DuckDB', 'Claude-User/1.0', 'ChatGPT-User/1.0'])
    assert.equal(isBot(ua), false, ua);
});

test('mode website: one count per human page view, none for bots', () => {
  assert.ok(has(observe(req('/ledger'), html()), 'mode', 'website'));
  assert.ok(!dims(observe(req('/', { ua: 'curl/8' }), html())).includes('mode'));
  assert.ok(!dims(observe(req('/', { ua: 'Mozilla/5.0 (compatible; GPTBot/1.2)' }), html())).includes('mode'));
});

test('mode api: a JSON file under /data/ fetched by anything but our own pages and bots', () => {
  assert.deepEqual(observe(req('/data/latest.json', { ua: 'python-requests/2.32' }), json()), [['mode', 'api']]);
  assert.deepEqual(observe(req('/data/layers/master/m/summary.json', { ua: 'curl/8', headers: { 'sec-fetch-site': 'none' } }), json(304)), [['mode', 'api']]);
  // another site's page, by CORS
  assert.deepEqual(observe(req('/data/latest.json', { referer: 'https://example.org/', headers: { 'sec-fetch-site': 'cross-site' } }), json()), [['mode', 'api']]);
  // our own pages: the website, already counted by its page view
  assert.deepEqual(observe(req('/data/latest.json', { headers: { 'sec-fetch-site': 'same-origin' } }), json()), []);
  assert.deepEqual(observe(req('/data/latest.json', { referer: 'https://yellide.com/' }), json()), []);
  assert.deepEqual(observe(req('/data/layers/master/m/search/pa.json', { headers: { 'sec-fetch-site': 'same-origin' } }), json()), [['search', 'pa']]);
  // bots, failures and HEAD
  assert.deepEqual(observe(req('/data/latest.json', { ua: 'Mozilla/5.0 (compatible; Googlebot/2.1)' }), json()), []);
  assert.deepEqual(observe(req('/data/latest.json', { ua: '' }), json()), []);
  assert.deepEqual(observe(req('/data/latest.json', { ua: 'curl/8' }), json(404)), []);
  assert.deepEqual(observe(req('/data/latest.json', { ua: 'curl/8', method: 'HEAD' }), json()), []);
});

test('mode download: a whole non-JSON file under /data/; range reads are not downloads', () => {
  const file = (status = 200) => new Response(status === 304 ? null : 'PAR1', { status, headers: { 'content-type': 'application/octet-stream' } });
  assert.deepEqual(observe(req('/data/layers/master/m/species.parquet', { ua: 'curl/8' }), file()), [['mode', 'download']]);
  assert.deepEqual(observe(req('/data/layers/master/m/species.parquet', { ua: 'DuckDB' }), file(206)), []);
  assert.deepEqual(observe(req('/data/layers/master/m/species.parquet', { headers: { 'sec-fetch-site': 'same-origin' } }), file()), []);
  assert.deepEqual(observe(req('/data/layers/master/m/species.parquet', { ua: 'Mozilla/5.0 (compatible; bingbot/2.0)' }), file()), []);
  // a person following a link to a file from our method page: a navigation, not the page's own fetch
  const click = { 'sec-fetch-site': 'same-origin', 'sec-fetch-mode': 'navigate' };
  assert.deepEqual(observe(req('/data/layers/master/m/species.parquet', { headers: click, referer: 'https://yellide.com/method' }), file()), [['mode', 'download']]);
  assert.deepEqual(observe(req('/data/layers/master/latest.json', { headers: click, referer: 'https://yellide.com/method' }), json()), [['mode', 'api']]);
});

// The one list shared by ops, yellide (overlooked) and mugilu, agreed 23 Nov 2026: these cases are word for word
// those of ops-dashboard/worker/test/mcp-clients.test.js.
test('mcpClient: MCP client names land in the shared products', () => {
  const cases = [
    ['claude-code', 'claude-code'], ['Claude Code', 'claude-code'], ['claude.ai', 'claude-ai'], ['Claude Desktop', 'claude-ai'],
    ['Cursor-VSCode', 'cursor'], ['codex-mcp-client', 'codex'], ['openai-mcp', 'chatgpt'], ['codeium', 'windsurf'],
    ['Visual Studio Code', 'vscode'], ['cline-vscode', 'vscode'], ['cline', 'cline'], ['gemini-cli', 'gemini'],
    ['zed', 'zed'], ['mcp-inspector', 'inspector'],
    // uptime checks, probes and directories are monitors, whatever product word they carry
    ['mcpbeat', 'monitor'], ['glimind-probe', 'monitor'], ['mcptry-health-check', 'monitor'], ['hostedmcp-liveness', 'monitor'],
    ['posthog-mcp-registry-probe', 'monitor'], ['glama', 'monitor'], ['glama-mcp-inspector', 'monitor'],
    ['ziwei-seat', 'other'], ['', 'other'], [null, 'other'],
  ];
  for (const [name, want] of cases) assert.equal(mcpClient(name), want, String(name));
  assert.equal(mcpClient(42), 'other');
});

test('mcpClient: every product maps to itself, so grouping twice changes nothing', () => {
  assert.deepEqual(MCP_CLIENTS, ['monitor', 'claude-code', 'claude-ai', 'cursor', 'codex', 'chatgpt', 'windsurf', 'vscode',
    'gemini', 'cline', 'zed', 'inspector', 'other']);
  for (const p of MCP_CLIENTS) assert.equal(mcpClient(p), p);
});
