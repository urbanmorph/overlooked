// Records to fix has its own page (/fix); the home page links to it. Run: node --test tests/fixpage.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { CATS } from '../site/assets/cats.js';

const page = name => readFileSync(new URL(`../site/${name}`, import.meta.url), 'utf8');

test('the records to fix are on their own page, with a state and a group to choose, not on the home page', () => {
  const fix = page('fix.html'), home = page('index.html');
  for (const id of ['fix-kpis', 'fix-holders', 'fix-only', 'fix-source', 'fstate', 'fgroup']) assert.ok(fix.includes(`id="${id}"`), id);
  assert.ok(!home.includes('id="fix-kpis"'));
  assert.ok(home.includes('href="/fix"'));
  assert.ok(page('sitemap-pages.xml').includes('/fix</loc>'));
  for (const p of ['index.html', 'fix.html', 'changes.html']) assert.ok(page(p).includes('<a href="/fix"'), p);
});

test('one list of group families for the home page and the fix page', () => {
  assert.equal(CATS.length, 10);
  const birds = CATS.find(c => c[0] === 'birds');
  assert.ok(birds[2]('Birds') && !birds[2]('Fish'));
});

test('species the evidence rule flags have their own section, a row each with its numbers', async () => {
  const fix = page('fix.html');
  for (const id of ['held', 'held-sub', 'held-list']) assert.ok(fix.includes(`id="${id}"`), id);
  const { heldRowHTML } = await import('../site/assets/fix.js');
  const row = heldRowHTML(['K9', 'Jus kus', 0, false, 1, 300, 'sp'], ['Spiders']);
  assert.match(row, /Jus kus/);
  assert.match(row, /1 specimen record from India/);
  assert.match(heldRowHTML(['K8', 'Kus lus', 0, false, 2, 90, 'obs'], ['Spiders']), /2 observations from India/);
  assert.match(heldRowHTML(['K7', 'Mus nus', 0, true, 0, 40, 'ZSI'], ['Spiders']), /Listed by ZSI/);
  assert.match(row, /300 records elsewhere/);
  assert.match(row, /Held back/);
  assert.match(heldRowHTML(['K5', 'Wus vus', 0, true, 0, 100, 'WCVP'], ['Orchids']), /Still counted/);
  assert.match(heldRowHTML(['K5', 'Wus vus', 0, true, 0, 100, 'WCVP'], ['Orchids']), /No record from India/);
});

test('a held row lists the AI suggestions for its photos, with links to the observations, names only', async () => {
  const { heldRowHTML } = await import('../site/assets/fix.js');
  const row = heldRowHTML(['K9', 'Jus kus', 0, false, 1, 300, 'obs'], ['Spiders'], [[384207015, ['Hersilia savignyi', 'Hersilia striata']]]);
  assert.match(row, /AI suggestions/);
  assert.match(row, /https:\/\/www\.inaturalist\.org\/observations\/384207015/);
  assert.match(row, /Hersilia savignyi/);
  assert.match(row, /not an identification/);
  assert.doesNotMatch(heldRowHTML(['K9', 'Jus kus', 0, false, 1, 300, 'obs'], ['Spiders']), /AI suggestions/);
});
