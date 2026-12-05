// Tests for the action links on the species page (site/assets/links.js). Run: node --test tests/links.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { gbifKeyOf, gbifIndiaLinks, gbifNameSearch, nextSteps, statusWords } from '../site/assets/links.js';

test('GBIF key only for an exact match of the name', () => {
  assert.equal(gbifKeyOf({ matchType: 'EXACT', usageKey: 5 }), 5);
  assert.equal(gbifKeyOf({ matchType: 'EXACT', usageKey: 5, synonym: true, acceptedUsageKey: 7 }), 7);
  assert.equal(gbifKeyOf({ matchType: 'FUZZY', usageKey: 5 }), null);
  assert.equal(gbifKeyOf({ matchType: 'NONE' }), null);
  assert.equal(gbifKeyOf(null), null);
});

test('records from India, and a link for each location problem the species has', () => {
  const all = 'https://www.gbif.org/occurrence/search?country=IN&taxon_key=5';
  assert.deepEqual(gbifIndiaLinks(5).map(l => l.href), [all]);
  assert.deepEqual(gbifIndiaLinks(5, new Set(['lnc', 'lfl'])).map(l => l.href),
    [all, `${all}&has_coordinate=false`, `${all}&has_geospatial_issue=true`]);
  assert.deepEqual(gbifIndiaLinks(5, new Set(['lfl'])).map(l => l.href), [all, `${all}&has_geospatial_issue=true`]);
  assert.deepEqual(gbifIndiaLinks(null, new Set(['lnc'])), []);
});

const base = { status: 1, iucn: 'LC', codes: new Set(), wait: 0, identify: 'ID', gbifKey: 5, name: 'Aus bus', paper: null };
const steps = o => nextSteps({ ...base, ...o });
const texts = o => steps(o).map(s => s.text).join(' | ');

test('a species with no open record: look for it and add the record', () => {
  const s = steps({ status: 0, iucn: 'NE', codes: new Set(['chk']) });
  assert.match(s[0].text, /No open record/);
  assert.ok(s[0].links.some(l => l.href.includes('inaturalist.org/observations/upload')));
  assert.match(texts({ status: 0, codes: new Set(['chk', 'nra']), paper: 'https://p' }), /since it was described/);
});

test('named only in observations that wait: not on the India list until someone confirms the name', () => {
  const s = steps({ status: 2, wait: 3 });
  assert.match(s[0].text, /not on the India list/);
  assert.equal(s[0].links[0].href, 'ID');
  assert.equal(steps({ status: 1, wait: 3 })[0].links[0].href, 'ID');
});

test('records with no exact location: correct them on GBIF; flagged ones may not be from India', () => {
  const s = steps({ codes: new Set(['lnc', 'lfl']) }).find(x => /exact location/.test(x.text));
  assert.deepEqual(s.links.map(l => l.href.split('taxon_key=5')[1]), ['&has_coordinate=false', '&has_geospatial_issue=true']);
  // Coordinates too coarse: GBIF has no filter for that, so the step links all records from India.
  assert.ok(steps({ codes: new Set(['lco']) }).find(x => /exact location/.test(x.text)).links[0].href.endsWith('taxon_key=5'));
  assert.match(s.text, /may not be from India/);
  assert.ok(!texts({ codes: new Set() }).includes('exact location'));
});

test('IUCN: not assessed, too little data, threatened', () => {
  assert.match(texts({ iucn: 'NE' }), /not assessed/);
  assert.match(texts({ iucn: 'NE', codes: new Set(['end']) }), /endemic to India/);
  assert.match(texts({ iucn: 'DD' }), /too little data/);
  assert.match(texts({ iucn: 'EN', threatened: true }), /threatened/);   // species_model threatened, from the list
  assert.match(texts({ status: 0, iucn: 'NE' }), /not assessed/);
});

test('a name that does not match the Catalogue of Life: a taxonomist can check it', () => {
  assert.match(texts({ codes: new Set(['nm']) }), /Catalogue of Life/);
});

test('no step text uses words the site avoids', () => {
  const all = [0, 1, 2].flatMap(status => ['NE', 'DD', 'CR', 'LC'].map(iucn =>
    texts({ status, iucn, codes: new Set(['chk', 'nra', 'lnc', 'lco', 'lfl', 'end', 'nm']), paper: 'p' })));
  for (const t of all) assert.doesNotMatch(t, /missing|lost|extinct|quiet|—/i);
});

test('a species with an open record and observations still waiting: the identify step stays', () => {
  assert.ok(steps({ status: 1, wait: 3 }).some(s => s.links.some(l => l.href === 'ID')));
});

test('one observation waits, several wait', () => {
  assert.match(texts({ status: 1, wait: 1 }), /^1 observation on iNaturalist waits for a name\. If you know the group, identify it\./);
  assert.match(texts({ status: 1, wait: 1200 }), /^1,200 observations on iNaturalist wait/);
});

test('GBIF name search uses the site-wide search: species/search ignores q and lists every taxon', () => {
  assert.equal(gbifNameSearch('Tyto novaehollandiae'), 'https://www.gbif.org/search?q=Tyto%20novaehollandiae');
});

test('records need a check: held back until a record is confirmed, or still counted because a source lists it', () => {
  const held = steps({ status: 2, codes: new Set(['sp', 'frc']) });
  assert.match(held[0].text, /held back/i);
  assert.match(held[0].text, /comes back/);
  assert.ok(held[0].links.some(l => l.href === 'https://www.gbif.org/occurrence/search?country=IN&taxon_key=5'));
  assert.ok(held[0].links.some(l => l.href === 'https://www.inaturalist.org/observations?place_id=6681&taxon_name=Aus%20bus&verifiable=any'));
  const kept = steps({ status: 0, codes: new Set(['chk', 'frc']) });
  assert.ok(kept.some(s => /still counted/.test(s.text)));
  assert.ok(!texts({ status: 1 }).includes('records need a check'));
});

test('the status words for a held species are its own, not those of a name that waits', () => {
  assert.equal(statusWords(2, new Set(['frc'])).title, 'Held back: records need a check');
  assert.match(statusWords(2, new Set(['frc'])).text, /far from India/);
  assert.equal(statusWords(2, new Set()), null);
  assert.equal(statusWords(1, new Set(['frc'])), null);   // counted: the usual words, with the step
});
