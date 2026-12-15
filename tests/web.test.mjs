// The species web (site/assets/web.js): the seven gaps for one species, and the layout of its partners.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { KINDS, gapStates, tree, LAYERS, groupShares, pyramidHTML, glyphSVG, relatives, thumb, shareState, pyramidKey } from '../site/assets/web.js';
import { readFileSync } from 'node:fs';
// The row fields the pipeline publishes (tests/test_master.py keeps this fixture equal to them).
const fx = JSON.parse(readFileSync(new URL('./fixtures/summary_model.json', import.meta.url)));

const S = { recent_from: 2016, traits: [0], niche: [0], types: [0], trend_known: [null] };

test('each gap for one species: known, part known, open or not measured', () => {
  const g = gapStates({ year: 1825, latest: 2026, trend: null, dna: false, barcode: 1, traits: false, precise: 40,
    partners: 233, interactionsIndia: true }, S);
  assert.deepEqual(g.map(x => [x.term, x.state]), [['Linnean', 'known'], ['Wallacean', 'known'], ['Prestonian', 'na'],
    ['Darwinian', 'part'], ['Raunkiæran', 'gap'], ['Hutchinsonian', 'known'], ['Eltonian', 'known']]);
  const old = gapStates({ year: null, latest: 1990, trend: false, dna: false, barcode: 0, traits: true, precise: 3,
    partners: 4, interactionsIndia: false }, S);
  assert.deepEqual(old.map(x => x.state), ['gap', 'part', 'gap', 'gap', 'known', 'gap', 'part']);
  const none = gapStates({ year: 2001, latest: null, trend: undefined, dna: true, barcode: undefined, traits: undefined,
    precise: undefined, partners: null, interactionsIndia: false }, { ...fx, recent_from: 2016 });
  assert.deepEqual(none.map(x => x.state), ['known', 'gap', 'na', 'known', 'na', 'na', 'gap']);
  assert.ok(g.every(x => x.text.length > 0));
  const iu = t => gapStates({ trend: t === 'Unknown' ? false : true, iucnTrend: t }, S)[2];
  assert.deepEqual([iu('Decreasing').state, iu('Decreasing').text], ['known', 'Population decreasing (IUCN Red List).']);
  assert.deepEqual([iu('Unknown').state, iu('Unknown').text], ['gap', 'Assessed by IUCN, but the population trend is not known.']);
  assert.match(gapStates({ trend: true, iucnTrend: null }, S)[2].text, /State of India/);
});

test('the tree: a branch per kind of link in a fixed order, the partners with most records first, the rest counted', () => {
  const p = (name, n, india, key = null, english = null) => [name, key, n, india, ['eats'], english];
  const web = { n: { hosts: 1, eats: 40 }, p: { eats: Array.from({ length: 30 }, (_, i) => p(`E${i}`, 100 - i, i % 2)), hosts: [p('H', 2, 0, 'K9', 'Common H')] } };
  const T = tree(web, fx, { top: 8 });
  assert.deepEqual(T.map(b => b.kind), ['eats', 'hosts']);                       // KINDS order, not the data's
  assert.equal(T[0].rows.length, 30);
  assert.deepEqual(T[0].rows.slice(0, 8).map(r => r.shown), Array(8).fill(true));
  assert.equal(T[0].rows[8].shown, false);
  assert.equal(T[0].total, 40);
  assert.equal(T[0].rows[0].bar, 1);                                            // bars scale to the kind's largest
  assert.ok(Math.abs(T[0].rows[29].bar - 71 / 100) < 1e-9);
  assert.deepEqual(T[1].rows[0], { name: 'H', key: 'K9', english: 'Common H', n: 2, india: false, types: ['eats'], bar: 1, shown: true });
  assert.deepEqual(tree({ n: {}, p: {} }, fx), []);
  assert.deepEqual(KINDS.map(k => k.k), ['eats', 'eaten', 'flowers', 'lives', 'hosts', 'other']);
});

test('the group share per gap: known species of the group over its documented species, null when not measured', () => {
  const S = { india: [[200], [0]], gaps_known: [[196, 86, null, 72, 0, null, 32], [0, 0, 0, 0, 0, 0, 0]] };
  assert.deepEqual(groupShares(S, 0), [98, 43, null, 36, 0, null, 16]);
  assert.deepEqual(groupShares(S, 1), Array(7).fill(null));                   // no documented species
  assert.deepEqual(groupShares({ india: [[5]] }, 0), Array(7).fill(null));    // an older summary
  const two = { india: [[200], [100]], gaps_known: [[196, 86, null, 72, 0, null, 32], [100, 14, 30, 0, 0, null, 1]] };
  assert.deepEqual(groupShares(two, [0, 1]), [99, 33, 30, 24, 0, null, 11]);   // several groups: the ones that measure it
});

test('the pyramid: three layers on the Linnean base, each block in its state with the group bar inside', () => {
  const gaps = ['Linnean', 'Wallacean', 'Prestonian', 'Darwinian', 'Raunkiæran', 'Hutchinsonian', 'Eltonian']
    .map((term, i) => ({ term, plain: `p${i}`, state: ['known', 'part', 'gap', 'na'][i % 4], text: 't' }));
  const html = pyramidHTML(gaps, [98, 43, null, 36, 0, null, 16], 'bats');
  assert.deepEqual(LAYERS, [[2, 4, 5, 6], [1, 3], [0]]);
  const order = [...html.matchAll(/data-i="(\d)"/g)].map(m => +m[1]);
  assert.deepEqual(order, [2, 4, 5, 6, 1, 3, 0]);
  assert.match(html, /class="blk known"[^>]*data-i="0"/);
  assert.match(html, /width:98%/);
  assert.match(html, /bats: not measured/);                                   // Prestonian, null share
  assert.equal((html.match(/<button/g) || []).length, 7);
  const all = pyramidHTML(gaps.map(g => ({ ...g, state: 'list' })), [98, 43, null, 36, 0, null, 16], '');
  assert.match(all, /class="blk list"/);
  assert.match(all, />not measured</);                                         // no group word on the home page
  assert.doesNotMatch(all, /<span><\/span>/);
});

test('on the home page a block takes the shade of its share: two thirds or more, a third or more, less, not measured', () => {
  assert.deepEqual([98, 67, 66, 33, 32, 0, null].map(shareState), ['known', 'known', 'part', 'part', 'gap', 'gap', 'na']);
});

test('one key for both pyramids: a swatch per shade in the same order, then the bar', () => {
  const k = pyramidKey(['Known', 'Part', 'Open', 'Not measured'], 'Bar: <share>');
  assert.deepEqual([...k.matchAll(/class="sw blk (\w+)"/g)].map(m => m[1]), ['known', 'part', 'gap', 'na']);
  assert.match(k, /Open<\/span>/);
  assert.match(k, /Bar: &lt;share&gt;<\/span>$/);
  assert.doesNotMatch(pyramidKey(['a', 'b', 'c', 'd'], ''), /Bar/);
});

test('the glyph: the same seven cells, small, in their states', () => {
  const svg = glyphSVG(['known', 'part', 'gap', 'na', 'known', 'known', 'gap']);
  assert.equal((svg.match(/<rect/g) || []).length, 7);
  assert.match(svg, /class="g-part"/);
  assert.match(svg, /class="g-na"/);
});

test('relatives: the same genus first, then the latest recorded; this species always in; capped', () => {
  // [key, name, year, latest, states, trend, dna, barcode, traits, precise, partners, interaction in India, picture, English]
  const r = (key, name, year, last) => [key, name, year, last, 1, null, false, 0, false, 0, null, false, key === 'C' ? 'https://p/c.jpg' : null,
    key === 'C' ? 'Gamma aus' : null];
  const rows = [r('A', 'Bus alpha', 1800, 1990), r('B', 'Cus beta', 1850, 2024), r('C', 'Aus gamma', 1900, 2020),
    r('D', 'Aus delta', 1820, null), r('E', 'Cus eps', 1700, 2025)];
  const R = relatives(rows, 'C', 'Aus gamma', { ...fx, recent_from: 2016 }, 3);
  assert.deepEqual(R.rows.map(x => x.key), ['C', 'D', 'E']);                  // Aus first (latest first), then the latest other
  assert.equal(R.total, 5);
  assert.equal(R.rows[0].gaps.length, 7);
  assert.equal(R.rows[0].pic, 'https://p/c.jpg');
  assert.equal(R.rows[0].english, 'Gamma aus');                               // from the row: no en/ file to read
  assert.equal(R.rows[1].english, null);
  assert.equal(R.rows[0].gaps[1], 'known');                                   // Wallacean: latest 2020 >= 2016
  assert.deepEqual(relatives(rows, 'A', 'Bus alpha', { ...fx, recent_from: 2016 }, 2).rows.map(x => x.key), ['A', 'E']);
  assert.deepEqual(relatives(rows, 'Z', 'Aus zeta', { ...fx, recent_from: 2016 }, 2).rows.map(x => x.key), ['C', 'D']);   // waits: genus still first
});

test('relatives (issue #29): in each part, those recorded in a province of this species first, then elsewhere, then no place', () => {
  const r = (key, name, last, provinces) => [key, name, 1900, last, 1, null, false, 0, false, 0, null, false, null, null, provinces];
  const rows = [r('A', 'Aus alpha', 2025, ['2A']), r('B', 'Aus beta', 2010, ['10A', '2A']), r('C', 'Aus gamma', 2020, []),
    r('K', 'Aus kapuri', 2024, ['10A']), r('D', 'Bus delta', 2026, ['6E']), r('E', 'Bus eps', 1990, ['10A'])];
  const S = { ...fx, recent_from: 2016 };
  const R = relatives(rows, 'K', 'Aus kapuri', S, 10, ['10A']);
  assert.deepEqual(R.rows.map(x => x.key), ['K', 'B', 'A', 'C', 'E', 'D']);   // genus first; in each part same, elsewhere, none
  assert.deepEqual(R.rows.map(x => x.place), ['same', 'same', 'elsewhere', 'none', 'same', 'elsewhere']);
  // No province for this species, or a list without provinces: the order is as before, and no place is given.
  assert.deepEqual(relatives(rows, 'K', 'Aus kapuri', S, 10, []).rows.map(x => [x.key, x.place]),
    [['A', null], ['K', null], ['C', null], ['B', null], ['D', null], ['E', null]]);
  assert.deepEqual(relatives(rows.map(x => x.slice(0, 14)), 'K', 'Aus kapuri', S, 10, ['10A']).rows.map(x => x.key),
    ['A', 'K', 'C', 'B', 'D', 'E']);
});

test('the map: a district by its latest GBIF record, else its state by an open record', async () => {
  const { whereFill } = await import('../site/assets/web.js');
  const districts = [{ id: 1, state_lgd: 32 }, { id: 2, state_lgd: 32 }, { id: 3, state_lgd: 29 }, { id: 4, state_lgd: 9 }];
  const states = new Map([[32, { obs: true, wait: 6 }], [29, { obs: true, wait: 0 }], [9, { obs: false, wait: 2 }]]);
  const v = whereFill(districts, [[1, 2012, 2026, 28], [2, 1890, 1950, 3]], states, 2016);
  assert.deepEqual([1, 2, 3, 4].map(id => v.get(id).cls), ['recent', 'old', 'state', 'none']);
  assert.deepEqual(v.get(1), { cls: 'recent', first: 2012, latest: 2026, n: 28, obs: true, wait: 6 });
  assert.equal(v.get(4).wait, 2);
});

test('thumbnails ask iNaturalist and Commons for a small picture', () => {
  assert.equal(thumb('https://inaturalist-open-data.s3.amazonaws.com/photos/12/medium.jpeg'),
    'https://inaturalist-open-data.s3.amazonaws.com/photos/12/square.jpeg');
  assert.equal(thumb('https://upload.wikimedia.org/wikipedia/commons/thumb/d/d1/A_b.jpg/960px-A_b.jpg'),
    'https://upload.wikimedia.org/wikipedia/commons/thumb/d/d1/A_b.jpg/120px-A_b.jpg');
  assert.equal(thumb('https://example.org/x.jpg'), 'https://example.org/x.jpg');
  assert.equal(thumb(null), null);
  const S = { ...fx, groups: [{ gaps_known: [1, 1, 1, 1, 1, 1, 1], n: 1 }] };
  const { rows } = relatives([['K', 'Aus bus', 1900, 2020, 1, 0, 0, 0, 0, 0, 0, 0, 'https://x/photos/1/medium.jpg', null]], 'K', 'Aus bus', S);
  assert.equal(rows[0].pic, 'https://x/photos/1/square.jpg');
});

// Where a species is (issue #28, point 1): the map opens on a small range, and the page names the places.
import { pathBox, rangeView, whereText } from '../site/assets/web.js';

test('pathBox: the bounds of a district path (a start point and relative steps; a tiny island is a 1-unit square)', () => {
  assert.deepEqual(pathBox('M10 20l5 0 0-8-5 0zM40 40h1v1h-1z'), [10, 12, 41, 41]);
});

test('rangeView: a small range opens zoomed on its districts, with room around them; a wide one is not zoomed', () => {
  const full = [0, 0, 1000, 1000];
  const ds = [
    { id: 1, state_lgd: 35, d: 'M900 800l10 0 0 30-10 0z' },   // two island districts
    { id: 2, state_lgd: 35, d: 'M905 850l8 0 0 20-8 0z' },
    { id: 3, state_lgd: 32, d: 'M100 100l50 0 0 50-50 0z' },
    { id: 4, state_lgd: 9, d: 'M600 200l50 0 0 50-50 0z' },
  ];
  const on = ids => new Map(ds.map(d => [d.id, { cls: ids.includes(d.id) ? 'recent' : 'none' }]));
  const v = rangeView(ds, on([1, 2]), full);
  assert.ok(v, 'the islands are a small range');
  const [x, y, w, h] = v;
  assert.ok(x < 900 && y < 800 && x + w > 913 && y + h > 870, 'every recorded district is in view');
  assert.ok(w >= 120 && h >= 120, 'never zoomed closer than about an eighth of India');
  assert.equal(rangeView(ds, on([1, 3]), full), null, 'records far apart: India');
  assert.equal(rangeView(ds, on([]), full), null, 'no record: India');
  const state = new Map(ds.map(d => [d.id, { cls: d.state_lgd === 35 ? 'state' : 'none' }]));
  assert.ok(rangeView(ds, state, full), 'a state with an open record but no district counts as its districts');
});

test('whereText: the places in words, by full name; a long list is counted', () => {
  assert.equal(whereText(['Andaman & Nicobar'], ['South Andaman']),
    'Recorded in India only in Andaman & Nicobar (GBIF records in 1 district: South Andaman).');
  assert.equal(whereText(['Kerala', 'Karnataka', 'Goa'], []), 'Recorded in India in Goa, Karnataka and Kerala.');
  const many = ['Assam', 'Bihar', 'Goa', 'Gujarat', 'Kerala', 'Punjab'];
  assert.equal(whereText(many, Array.from({ length: 40 }, (_, i) => `D${i}`)),
    'Recorded in 6 states and union territories of India (GBIF records in 40 districts). The list is under the map.');
  assert.equal(whereText([], []), 'No open record with a state yet.');
});
