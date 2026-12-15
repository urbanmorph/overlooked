// One species: its name and picture; the seven gaps as a pyramid, each block with the share of its group where the gap
// is known; where it is (district map) beside when (GBIF records by decade) and its numbers; who it interacts with
// (GloBI); its relatives in the family on a time axis; then the details: status, sources, labels, evidence, links.

import { snapshot, getJSON, fmt, esc, $, bit, tags, showDevBanner, sourceLine, showLoadError, safeHref, iucnBadge, model, speciesTitle, speciesText, shardOf, speciesPath } from './common.js?v=8b3f934bb5';
import { drawMap } from './map.js?v=72d13e04f8';
import { gbifKeyOf, gbifIndiaLinks, gbifNameSearch, nextSteps, statusWords } from './links.js?v=6117c06dcd';
import { barcodeText, countText, localNames, shortlistLink } from './evidence.js?v=ee5b89255d';
import { VERBS, gapStates, glyphSVG, groupShares, pyramidHTML, pyramidKey, rangeView, relatives, tree, whereFill, whereText } from './web.js?v=72e8fcc72b';

// What each status (summary.json status, species_model.js) means, in a sentence.
const STATUS_TEXT = [
  'A checklist or a paper lists this species for India. No open record of it is online yet: no specimen, photo or sighting that anyone can check.',
  'There is an open record of it from India: a specimen, photo or sighting that anyone can check online.',
  'Only iNaturalist observations that wait for a name give this species for India. When someone confirms the name, it goes on the list.',
];
const STATE = { known: 'Known', part: 'Part known', gap: 'Open gap', na: 'Not measured' };
const IDENTIFY = 'https://www.inaturalist.org/observations/identify';
const AFTER = { recorded: y => `Recorded again after ${y}`, later_papers: y => `After ${y}, only in papers`,
  none: y => `No GBIF record after ${y}` };
const BASIS = [
  ['PRESERVED_SPECIMEN', 'Specimen'], ['MATERIAL_SAMPLE', 'Specimen'], ['MATERIAL_CITATION', 'From a paper'],
  ['HUMAN_OBSERVATION', 'Observation'], ['MACHINE_OBSERVATION', 'Observation'], ['OBSERVATION', 'Observation'], ['OCCURRENCE', 'Other'],
];
const KIND = Object.fromEntries(BASIS);
const KIND_ORDER = [['Specimen', '#16201C'], ['From a paper', '#8A9690'], ['Observation', '#2F5DA8'], ['Other', '#C5CCC7']];

// The group in a few words, for "known for 43% of bats": the part after the colon, else the group; long names read "this group".
const groupWord = g => { const w = (g.split(': ')[1] || g).toLowerCase(); return w.length > 18 ? 'species of this group' : w; };

// Show every Nth decade label, counted back from the latest, so that labels never overlap at the measured column width.
function thinLabels(box) {
  const cols = box.querySelectorAll('.col');
  if (cols.length < 2) return;
  const spans = [...box.querySelectorAll('.col span')];
  const pitch = cols[1].offsetLeft - cols[0].offsetLeft;
  const widest = Math.max(...spans.map(s => s.offsetWidth)) + 8;
  const step = Math.max(1, Math.ceil(widest / pitch));
  spans.forEach((s, i) => { s.style.visibility = (spans.length - 1 - i) % step ? 'hidden' : ''; });
}

// GBIF records by decade, stacked by kind of record. False when there are none.
function history(s) {
  const decades = new Map();
  for (const [dec, basis, n] of s?.decades || []) {
    if (dec == null) continue;
    const k = KIND[basis] || 'Other';
    const m = decades.get(dec) || {}; m[k] = (m[k] || 0) + n; decades.set(dec, m);
  }
  if (!decades.size) return false;
  const lo = Math.min(...decades.keys()), hi = Math.max(...decades.keys(), 2020);
  const cols = []; for (let d = lo; d <= hi; d += 10) cols.push(d);
  const tot = d => Object.values(decades.get(d) || {}).reduce((a, b) => a + b, 0);
  const max = Math.max(...cols.map(tot), 1);
  $('#hist').innerHTML = cols.map(d => {
    const m = decades.get(d) || {};
    const segs = KIND_ORDER.filter(([l]) => m[l]).map(([l, c]) => `<i style="height:${(100 * m[l] / max).toFixed(2)}%;background:${c}" title="${d}s: ${fmt(m[l])} ${l.toLowerCase()}"></i>`).join('');
    return `<div class="col"><div class="stack">${segs}</div><span class="mono">${d}</span></div>`;
  }).join('');
  const hist = $('#hist');
  thinLabels(hist);
  new ResizeObserver(() => thinLabels(hist)).observe(hist);
  $('#hlegend').innerHTML = KIND_ORDER.map(([l, c]) => `<span class="lbl"><i class="sw" style="background:${c};border:0"></i>${l}</span>`).join('');
  $('#histnote').textContent = `${lo}s to ${hi}s. Each bar is one decade, on one scale; the tallest has ${fmt(max)} records.`;
  $('#gbif-hist').hidden = false;
  return true;
}

// Type specimens, photos, DNA barcode and local names; nothing when this list does not measure them.
function evidenceRows(S, name, types, photos, barcode, names) {
  if (S.types == null) return '';
  const none = text => `<span class="muted">${text}</span>`;
  const t = countText(types, true, 'record'), p = countText(photos, true, 'record'), b = barcodeText(barcode);
  const local = localNames(names);
  return `<dt>Type specimen</dt><dd>${t ? `${t} from India with a type status <span class="muted">· GBIF</span>` : none('None from India on GBIF')}</dd>
      <dt>Photo</dt><dd>${p ? `${p} from India with a photo <span class="muted">· GBIF</span>` : none('None from India on GBIF')}</dd>
      <dt>DNA barcode</dt><dd>${b ? `${b} <span class="muted">· <a href="https://portal.boldsystems.org/result?query=${encodeURIComponent(name)}[tax]">BOLD</a></span>` : none('None on BOLD')}</dd>
      <dt>Local names</dt><dd>${local.length ? local.map(l => `${esc(l.names.join(', '))} <span class="muted">(${esc(l.lang)})</span>`).join('; ')
        : none('None in Wikidata yet')}</dd>`;
}

// The picture beside the name: a photo with its credit; null, a box that asks for one on iNaturalist (where others
// confirm the name before it shows here); undefined (a list with no pictures yet), nothing.
function picture(pic, name) {
  if (pic === undefined) return '';
  if (!/^https:\/\//.test(pic?.url || '')) {
    return `<div class="ph none"><b>No open photo yet</b><span>Seen it in India? Add your photo to iNaturalist. Once others there confirm the name, it shows here.</span>
      <a href="https://www.inaturalist.org/observations/upload" target="_blank" rel="noopener">Add a photo on iNaturalist</a></div>`;
  }
  const { url, page, by, licence, source } = pic;
  const from = /^https:\/\//.test(page || '') ? `<a href="${esc(page)}" target="_blank" rel="noopener">${esc(source)}</a>` : esc(source);
  return `<div class="ph"><img src="${esc(url)}" alt="${esc(name)}" decoding="async"></div>
    <figcaption>Photo: ${by ? `${esc(by)}, ` : ''}${esc(licence)} · ${from}</figcaption>`;
}

// Where a relative is recorded against this species' WII provinces (web.js relatives), for its tooltip.
const PLACE_TIP = { same: '; recorded in a biogeographic province of this species', elsewhere: '; recorded only in other provinces',
  none: '; no place on record' };

// Relatives on a time axis: a line from the year described to the latest record placed in a state, with each
// species' glyph and picture (a dashed circle when it has none); this species in colour. A row links to its page.
function relativesSVG(R, key, since) {
  const rowH = 36, top = 26, left = 320, W = 1000, right = 20, H = top + R.length * rowH + 8, th = 30, tx = 34;
  const years = R.map(r => r.year).filter(Boolean);
  const y0 = Math.floor((Math.min(...years, 1900) - 10) / 25) * 25, y1 = 2030;
  const x = y => left + (W - left - right) * (y - y0) / (y1 - y0);
  let s = `<rect x="${x(since)}" y="${top - 6}" width="${x(y1) - x(since)}" height="${H - top}" fill="var(--line-2)"/>`;
  for (let y = y0; y <= 2025; y += 25) s += `<line x1="${x(y)}" x2="${x(y)}" y1="${top - 6}" y2="${H - 6}" stroke="var(--line)"/><text class="ax" x="${x(y)}" y="14" text-anchor="middle">${y}</text>`;
  R.forEach((r, i) => {
    const y = top + i * rowH + rowH / 2, me = r.key === key, c = me ? 'var(--accent)' : 'var(--field)';
    const tip = `${speciesTitle(r.name, r.english)}: ${r.year ?? 'year not known'} to ${r.last ?? 'no placed record'}; ${fmt(r.states)} state${r.states === 1 ? '' : 's'} with an open record${PLACE_TIP[r.place] ?? ''}`;
    s += `<a href="${speciesPath(r.key, r.name)}" class="${me ? 'me' : ''}"><title>${esc(tip)}</title>`
      + `<rect x="0" y="${y - rowH / 2}" width="${W}" height="${rowH}" fill="transparent"/>`
      + glyphSVG(r.gaps, 26).replace('<svg ', `<svg x="0" y="${y - 10}" `)
      + (/^https:\/\//.test(r.pic || '') ? `<clipPath id="rc${i}"><circle cx="${tx + th / 2}" cy="${y}" r="${th / 2}"/></clipPath><image href="${esc(r.pic)}" x="${tx}" y="${y - th / 2}" width="${th}" height="${th}" preserveAspectRatio="xMidYMid slice" clip-path="url(#rc${i})"/>`
        : `<circle cx="${tx + th / 2}" cy="${y}" r="${th / 2 - 1}" fill="var(--line-2)" stroke="var(--field)" stroke-dasharray="3 2"/>`)
      + (r.english ? `<text x="${tx + th + 10}" y="${y - 2}" font-style="italic">${esc(r.name)}</text><text class="en" x="${tx + th + 10}" y="${y + 13}">${esc(r.english)}</text>`
        : `<text x="${tx + th + 10}" y="${y + 4}" font-style="italic">${esc(r.name)}</text>`)
      + (r.year && r.last ? `<line x1="${x(r.year)}" x2="${x(r.last)}" y1="${y}" y2="${y}" stroke="${c}" stroke-width="${me ? 4 : 2.5}" stroke-linecap="round"/>` : '')
      + (r.year ? `<circle cx="${x(r.year)}" cy="${y}" r="4.5" fill="var(--surface)" stroke="${c}" stroke-width="2"/>` : '')
      + (r.last ? `<circle cx="${x(r.last)}" cy="${y}" r="5" fill="${c}"/>` : '') + '</a>';
  });
  return { svg: s, viewBox: `0 0 ${W} ${H}` };
}

try {
  // the address is /species/<key>/<slug>; the old one put the key in the query, still read if a redirect was missed
  const key = decodeURIComponent(location.pathname.split('/')[2] || '') || new URLSearchParams(location.search).get('key');
  if (!key) throw new Error('no species key in the address');
  const [latest, snap] = await Promise.all([getJSON('layers/master/latest.json'), snapshot()]);
  const shard = shardOf(key);   // 512 shards, as pipeline/site_data.py SHARDS
  const [S, part, snapSummary, boundaries, gbif, web, pics] = await Promise.all([
    getJSON(latest.base + 'summary.json'), getJSON(`${latest.base}sp/${shard}.json`),
    snap.summary(), snap.boundaries(), getJSON(snap.file(`species/${shard}.json`)).then(p => p[key]).catch(() => null),
    getJSON(`${latest.base}web/${shard}.json`).then(p => p[key] || null).catch(() => undefined),   // undefined: a list with no web yet
    getJSON(`${latest.base}pic/${shard}.json`).catch(() => undefined)]);                           // undefined: a list with no pictures yet
  showDevBanner(snapSummary);
  if (!part[key]) throw new Error('species not on the master list');
  const M = model(S);
  const { name, group: gi, sources, status, iucn, labels, states: obsMask, taxon, waiting_india: waitIndia, waiting_states: waitStates,
    year, authority, paper, iucn_year: iucnYear, iucn_doi: iucnDoi, partners, interactions_india: interactionsIndia, cells, types,
    photos, barcode, local_names: localPairs, trend, traits, precise, papers, papers_latest: papersLatest, iucn_trend: iucnTrend,
    family, provinces } = M.read('sp', part[key]);
  const group = S.groups[gi] || '', word = groupWord(group);
  const states = S.states.map((st, i) => ({ ...st, i, obs: bit(obsMask, i), wait: (waitStates.find(x => x[0] === i) || [0, 0])[1] }));
  const nObs = states.filter(s => s.obs).length;
  const cat = S.iucn[iucn];
  const codes = new Set(S.labels.filter((l, i) => bit(labels, i)).map(l => l.code));
  const latestYear = gbif?.districts?.length ? Math.max(...gbif.districts.map(d => d[2] ?? 0)) || null : null;
  const gaps = gapStates({ year, latest: latestYear, trend, iucnTrend, dna: codes.has('dna'), barcode, traits, precise, partners,
    interactionsIndia }, S);
  const nKnown = gaps.filter(g => g.state === 'known').length, nNa = gaps.filter(g => g.state === 'na').length;

  // Name, picture and the few facts that tell what this species is on the list.
  $('#name').textContent = name;
  const fam = family || gbif?.family;
  $('#crumb').textContent = `/ ${group}${fam ? ` / ${fam}` : ''}`;
  const pic = pics === undefined ? undefined : pics[key] ? M.read('pic', pics[key]) : null;
  // the same title the server gave the page (functions/lib/species_page.js)
  document.title = `${speciesTitle(name, pic?.english)} · yellide`;
  $('#common').textContent = pic?.english || '';
  $('#common').hidden = !pic?.english;
  $('#photo').innerHTML = picture(pic, name);
  $('#photo').hidden = pic === undefined;   // a list with no pictures yet: give up the held slot
  const author = (authority || '').replace(/,?\s*\d{4}\)?\s*$/, m => (m.endsWith(')') ? ')' : ''));
  const trendWord = ['Increasing', 'Stable', 'Decreasing'].includes(iucnTrend) ? `population ${iucnTrend.toLowerCase()} · ` : '';
  const held = statusWords(status, codes);   // held back by the evidence rule: its own words
  const statusTitle = M.statusName(status, labels);
  $('#pills').innerHTML = [
    `<span class="sp-pill">${glyphSVG(gaps.map(g => g.state), 26)} ${nKnown} of 7 known</span>`,
    `<span class="sp-pill"><b>${esc(statusTitle)}</b></span>`,
    cat && cat !== 'NE' ? `<span class="sp-pill"><b>IUCN ${esc(cat)}</b> <span>${esc(trendWord)}${iucnYear ? `assessed ${iucnYear}` : ''}</span></span>`
      : '<span class="sp-pill">Not assessed by IUCN</span>',
    year ? `<span class="sp-pill"><b>Described</b> <a href="/?described=${year}-${year}">${year}</a>${author ? ` by ${esc(author)}` : ''}</span>` : '',
  ].join('');

  // The seven gaps: the pyramid, each block this species' state with the group's share as a bar.
  const shares = groupShares(S, gi), documented = S.india?.[gi]?.[0];
  $('#pyr').innerHTML = pyramidHTML(gaps, shares, word);
  $('#pyrkey').innerHTML = pyramidKey(['Known', 'Part known', 'Open gap', 'Not measured'].map(l => `${l} for this species`),
    shares.some(v => v != null) ? `Bar: the share of the ${fmt(documented)} ${word} on the India list where it is known`
      : `Bar: not measured for ${word} yet`);   // the line stays, so the map under it does not move
  const intro = `${nKnown} of 7 known for this species${nNa ? `, ${nNa} not measured yet` : ''}. Pick a block for what we measured.`;
  $('#gapnote').textContent = intro;
  $('#pyr').addEventListener('click', e => {
    const b = e.target.closest('.blk');
    if (!b) return;
    const i = +b.dataset.i, g = gaps[i], pct = shares[i], was = b.getAttribute('aria-pressed') === 'true';
    for (const x of document.querySelectorAll('#pyr .blk')) x.setAttribute('aria-pressed', 'false');
    if (was) { $('#gapnote').textContent = intro; return; }
    b.setAttribute('aria-pressed', 'true');
    $('#gapnote').innerHTML = `<b>${esc(g.plain)} (${esc(g.term)} gap): ${esc(STATE[g.state].toLowerCase())}.</b> ${esc(g.text)}`
      + (pct == null ? '' : ` Known for ${pct}% of the ${fmt(documented)} ${esc(word)} on the India list.`);
  });

  // Map: each district by its latest GBIF record; else its state by an open record. Waiting observations in the tip.
  const identify = place => `${IDENTIFY}?quality_grade=needs_id&taxon_id=${encodeURIComponent(taxon)}&place_id=${encodeURIComponent(place)}`;
  const byState = new Map(states.map(s => [Number(s.code), s]));
  const map = drawMap($('#map'), boundaries, {
    label: `Map of India: where ${name} has a record`, pickLabel: 'Explore this state',
    onPick: d => { location.href = `/?state=${d.state_lgd}`; },
  });
  const since = S.recent_from;
  const fill = whereFill(boundaries.districts, gbif?.districts, byState, since);
  map.fill(fill,
    v => ({ recent: '--q3', old: '--q1', state: '--q0', none: '--none' }[v.cls]),
    (id, v) => [v.cls === 'recent' || v.cls === 'old' ? `${fmt(v.n)} GBIF record${v.n === 1 ? '' : 's'}, ${v.first ?? '?'} to ${v.latest ?? '?'}`
      : v.cls === 'state' ? 'Recorded in this state, but no record gives the district' : 'No open record in the state',
    v.wait ? `${fmt(v.wait)} observations in the state wait for a name` : ''].filter(Boolean).join('<br>'));
  $('#legend').innerHTML = `<span class="lbl"><i class="sw" style="background:var(--q3);border:0"></i>Record since ${since}</span>
    <span class="lbl"><i class="sw" style="background:var(--q1);border:0"></i>Older record</span>
    <span class="lbl"><i class="sw" style="background:var(--q0);border:0"></i>Recorded in the state, district not given</span>
    <span class="lbl"><i class="sw" style="background:var(--zero);border:0"></i>No open record</span>`;
  // A small range opens zoomed on its districts (issue #28); a button goes to all of India and back.
  const view = rangeView(boundaries.districts, fill, boundaries.viewBox);
  if (view) {
    map.mark((gbif?.districts || []).map(d => d[0]));
    map.zoom(view);
    const zb = $('#mapzoom');
    let zoomed = true;
    const label = () => { zb.textContent = zoomed ? 'Show all of India' : 'Zoom to the records'; };
    zb.onclick = () => { zoomed = !zoomed; map.zoom(zoomed ? view : null); label(); };
    label();
    zb.hidden = false;
  }
  const nDist = gbif?.districts?.length || 0;
  const where = states.filter(s => s.obs), districtName = new Map(boundaries.districts.map(d => [d.id, d.name]));
  $('#where').textContent = whereText(where.map(s => s.name), (gbif?.districts || []).map(d => districtName.get(d[0])).filter(Boolean));
  if (where.length > 5) {
    const n = new Map();
    for (const [id, , , r] of gbif?.districts || []) { const st = map.info.get(id)?.state_lgd; n.set(st, (n.get(st) || 0) + r); }
    $('#instates').innerHTML = `<b>States and union territories with an open record:</b> ${[...where].sort((a, b) => a.name.localeCompare(b.name))
      .map(s => `${esc(s.name)}${n.get(Number(s.code)) ? ` <span class="muted">(${fmt(n.get(Number(s.code)))} GBIF record${n.get(Number(s.code)) === 1 ? '' : 's'})</span>` : ''}`).join(', ')}.`;
    $('#instates').hidden = false;
  }
  const waitList = states.filter(s => s.wait).sort((a, b) => b.wait - a.wait).slice(0, 8);
  $('#waiting').innerHTML = waitList.length && taxon ? `Observations that wait for a name: ${waitList.map(s => `<a href="${identify(S.waiting?.places?.[s.code] ?? S.waiting?.places?.india)}" target="_blank" rel="noopener">${esc(s.name)} (${fmt(s.wait)})</a>`).join(', ')}. Help name them on iNaturalist.` : '';

  // The experimental shortlist (/shortlist): observations that wait for a name where a model suggests this species.
  const short = getJSON('layers/shortlist/latest.json')
    .then(l => (l.names != null ? getJSON(`layers/shortlist/${encodeURIComponent(l.run)}/names.json`) : null))
    .then(index => {
      const sl = shortlistLink(index, name);
      if (!sl) return;
      $('#shortlisted').innerHTML = `A model suggests this species for ${fmt(sl.n)} observation${sl.n === 1 ? '' : 's'} that wait for a name. `
        + `A suggestion is not a record: <a href="${esc(sl.href)}">check ${sl.n === 1 ? 'it' : 'them'} on the shortlist</a>.`;
      $('#shortlisted').hidden = false;
    }).catch(() => {});

  // When: GBIF records by decade, then the numbers under it.
  $('#nohist').hidden = history(gbif);
  const placed = gbif?.districts?.reduce((a, d) => a + d[3], 0) || 0;
  const firstYear = gbif?.districts?.length ? Math.min(...gbif.districts.map(d => d[1]).filter(y => y > 0)) : null;
  $('#tiles').innerHTML = [
    [fmt(nObs), `state${nObs === 1 ? '' : 's'} with an open record`, nDist ? `${fmt(nDist)} district${nDist === 1 ? '' : 's'}` : ''],
    latestYear ? [String(latestYear), 'latest placed record', Number.isFinite(firstYear) ? `first ${firstYear}` : ''] : null,
    placed ? [fmt(placed), 'GBIF records placed', 'in a district'] : null,
    [fmt(partners ?? 0), 'partner species', 'GloBI'],
    photos != null ? [fmt(photos), 'records with a photo', 'from India'] : null,
    [fmt(waitIndia), 'observations waiting', 'for a name on iNaturalist'],
  ].filter(Boolean).map(([v, l, s]) => `<div><b>${esc(v)}</b><span>${esc(l)}${s ? `<br><small>${esc(s)}</small>` : ''}</span></div>`).join('');

  // Who it interacts with: a bar of kinds (pick to show or hide), a search, India only, then a branch per kind.
  const T = tree(web || { n: {}, p: {} }, S), shownAll = new Set(), on = new Set(T.map(b => b.kind));
  const allN = T.reduce((a, b) => a + b.total, 0);
  $('#webnote').innerHTML = web
    ? `${fmt(partners)} partner species in GloBI (Global Biotic Interactions), by kind of link, the most records first; a filled dot has a record from India. <a href="https://www.globalbioticinteractions.org/?interactionType=interactsWith&amp;sourceTaxon=${encodeURIComponent(name)}">All links on GloBI</a>.`
    : web === undefined ? 'The partner species show here from the next weekly list.' : 'No interaction recorded in GloBI.';
  $('#webcontrols').hidden = !T.length;
  $('#kindsbar').innerHTML = T.map(b => `<button type="button" aria-pressed="true" data-k="${b.kind}" style="flex:${b.total} 1 0;background:${b.color}"
    title="${esc(b.label)}: ${fmt(b.total)} species, ${Math.round(100 * b.total / allN)}% of links">${esc(b.label)} ${fmt(b.total)}</button>`).join('');
  const drawTree = () => {
    const q = $('#q').value.trim().toLowerCase(), india = $('#indiaonly').checked;
    const html = T.filter(br => on.has(br.kind)).map(br => {
      const rows = br.rows.filter(r => (!q || `${r.name} ${r.english || ''}`.toLowerCase().includes(q)) && (!india || r.india));
      if (!rows.length) return '';
      const limit = shownAll.has(br.kind) || q ? rows.length : 8;
      const microbes = br.kind === 'hosts' && rows.slice(0, limit).some(r => /virus|bacter|plasm/i.test(r.name));
      return `<section class="wb" style="--c:${br.color}"><h3><i></i>${esc(br.label)} <span class="note">${fmt(rows.length)} shown of ${fmt(br.total)}</span></h3>
        ${microbes ? '<p class="note why">Viruses and microbes here come from screening studies: they were found in the animal, which does not mean they make it ill.</p>' : ''}
        <ul>${rows.slice(0, limit).map(r => {
          const inner = `<i class="dot${r.india ? ' in' : ''}"></i><span class="nm">${speciesText(r.name, r.english)}</span><span class="bar"><i style="width:${(100 * r.bar).toFixed(1)}%"></i></span><span class="ct">${fmt(r.n)}</span>`;
          const tip = `${r.types.map(t => VERBS[t] || t).join(', ')} · ${fmt(r.n)} record${r.n === 1 ? '' : 's'}${r.india ? ', some from India' : ', none from India'}`;
          return `<li>${r.key ? `<a class="wp" href="${speciesPath(r.key, r.name)}" title="${esc(tip)}">${inner}</a>` : `<span class="wp" title="${esc(tip)}">${inner}</span>`}</li>`;
        }).join('')}</ul>
        ${rows.length > limit ? `<button type="button" class="linkish wmore" data-k="${br.kind}">Show all ${fmt(rows.length)}</button>` : ''}</section>`;
    }).join('');
    $('#web').innerHTML = html || (T.length ? '<p class="note">No partner matches. Clear the search or show more kinds of link.</p>' : '');
  };
  $('#kindsbar').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    const k = b.dataset.k;
    if (on.has(k) && on.size > 1) on.delete(k); else on.add(k);
    b.setAttribute('aria-pressed', String(on.has(k)));
    drawTree();
  });
  $('#web').addEventListener('click', e => {
    const b = e.target.closest('.wmore');
    if (b) { shownAll.add(b.dataset.k); drawTree(); }
  });
  $('#q').addEventListener('input', drawTree);
  $('#indiaonly').addEventListener('change', drawTree);
  drawTree();
  $('#weblegend').innerHTML = web ? `<span class="lbl"><i class="dot in" style="--c:var(--ink-2)"></i>A record of the link from India</span>
    <span class="lbl"><i class="dot" style="--c:var(--ink-2)"></i>None from India</span><span class="lbl">Bar and number: records of the link</span>
    <span class="lbl">A name in colour links to its page</span>` : '';

  // Relatives: the species of the family on the list, on a time axis.
  const rel = !family ? null : getJSON(`${latest.base}fam/${shardOf(family)}.json`).then(p => {
    const rows = p[family] || [];
    if (rows.length < 2) return;
    const R = relatives(rows, key, name, S, 40, provinces);
    const byPlace = R.rows.some(r => r.place);
    const { svg, viewBox } = relativesSVG(R.rows, key, since);
    const genus = name.split(' ')[0];
    $('#rel').setAttribute('viewBox', viewBox);
    $('#rel').innerHTML = svg;
    const order = byPlace ? `${genus} first; in each part, those with an open record in a biogeographic province of ${name} come first, then those recorded elsewhere in India, then those with no place on record, each by its latest record`
      : `${genus} first, then those recorded most recently`;
    $('#relnote').textContent = `${fmt(R.total)} species of ${family} on the India list${R.total > R.rows.length ? `; the ${R.rows.length} here are` : '. In order:'} ${order}. Each line runs from the year a species was described to its latest record placed in a state; ${name} in colour. The small pyramid shows each one's seven gaps. Pick a name for its page.`;
    $('#relcard').hidden = false;
  }).catch(() => {});

  // Details: status, the evidence behind it, sources and labels, and the next step a person can take.
  const chips = (mask, names) => tags(mask, names) || '<span class="muted">–</span>';
  $('#status').innerHTML = `<h2 style="font-size:18px">${esc(statusTitle)}</h2><p class="note" style="margin:4px 0 12px">${held ? esc(held.text) : STATUS_TEXT[status]}</p>
    <dl class="stats">
      <dt>Area of occupancy</dt><dd>${cells == null ? '<span class="muted">Not counted yet</span>'
        : `${fmt(4 * cells)} km² <span class="muted">· ${fmt(cells)} ${cells === 1 ? 'cell' : 'cells'} of 2 × 2 km with an open record placed in India</span>`}</dd>
${evidenceRows(S, name, types, photos, barcode, localPairs)}${S.papers?.[gi] != null ? `
      <dt>Papers</dt><dd>${papers ? `${fmt(papers)} in the Bibliography of South Asian Ornithology${papersLatest ? `, latest ${papersLatest}` : ''}` : '<span class="muted">None in the Bibliography of South Asian Ornithology</span>'} <span class="muted">· <a href="https://southasiaornith.in">A. Pittie</a></span></dd>` : ''}
      <dt>IUCN Red List</dt><dd>${iucnBadge(cat)}${iucnTrend ? ` <span class="muted">· population ${esc(iucnTrend.toLowerCase())}</span>` : ''}${iucnYear
        ? ` <span class="muted">· assessed in ${esc(iucnYear)}${safeHref(iucnDoi) ? ` (<a href="${esc(iucnDoi)}">the assessment</a>)` : ''}</span>` : ''}</dd>
    </dl>
    ${paper ? `<p class="note" style="margin:12px 0 0">${paper[5] === year ? 'Description' : `Listed in ${esc(paper[5])}`}: ${safeHref(paper[2]) ? `<a href="${esc(paper[2])}">${esc(paper[0].join(', '))}</a>` : esc(paper[0].join(', '))}${paper[1] ? ` (${esc(paper[1])})` : ''}.
      ${AFTER[paper[3]] ? `${esc(AFTER[paper[3]](paper[5]))}${paper[3] === 'recorded' && paper[4] ? ` (latest ${esc(paper[4])})` : ''}.` : ''}</p>` : ''}
    <div class="note" style="margin:12px 0 4px">Sources</div><div>${chips(sources, S.sources)}</div>
    <div class="note" style="margin:12px 0 4px">Labels</div><div>${chips(labels, S.labels.map(l => l.name))}</div>
    <div class="sp-wait" id="next"></div>`;
  // Next step: what a person can do for this species, and where. GBIF links fill in when GBIF gives its key.
  const showNext = gbifKey => {
    const steps = nextSteps({ status, iucn: cat, threatened: M.threatened(cat), codes, wait: waitIndia, identify: taxon ? identify(S.waiting?.places?.india) : null,
      gbifKey, name, paper: paper?.[2] });
    $('#next').hidden = !steps.length;
    $('#next').innerHTML = `<div class="note" style="margin:0 0 4px">Next step</div><ol class="next-steps">${steps.map(s => `<li>${esc(s.text)}${s.links.length ? `<br>${s.links.map(l =>
      `<a class="idlink" href="${esc(l.href)}" target="_blank" rel="noopener">${esc(l.text)}</a>`).join(' · ')}` : ''}</li>`).join('')}</ol>`;
  };
  showNext(null);

  if (gbif?.districts?.length) {
    const dist = new Map(boundaries.districts.map(d => [d.id, d]));
    $('#dh').textContent = `Districts with GBIF records (${fmt(gbif.districts.length)})`;
    $('#districts').innerHTML = gbif.districts.map(([id, f, l, n]) => {
      const d = dist.get(id);
      return `<tr><td>${esc(d ? d.name : id)}</td><td>${d ? `<a href="/?state=${d.state_lgd}">${esc(d.state)}</a>` : ''}</td>
        <td class="n mono">${f ?? 'unknown'}</td><td class="n mono">${l ?? 'unknown'}</td><td class="n mono">${fmt(n)}</td></tr>`;
    }).join('');
    $('#gbif-districts').hidden = false;
  }

  const q = encodeURIComponent(name);
  $('#links').innerHTML = [
    `<a href="https://www.catalogueoflife.org/data/taxon/${encodeURIComponent(key)}">Catalogue of Life</a>`,
    `<span id="gbif-links"><a href="${esc(gbifNameSearch(name))}">GBIF: search this name</a></span>`,
    taxon ? `<a href="https://www.inaturalist.org/taxa/${encodeURIComponent(taxon)}">iNaturalist</a>` : `<a href="https://www.inaturalist.org/taxa/search?q=${q}">iNaturalist: search this name</a>`,
    `<a href="https://www.iucnredlist.org/search?query=${q}">IUCN Red List</a>`,
    `<a href="https://indiabiodiversity.org/species/list?query=${q}">India Biodiversity Portal</a>`,
  ].map(x => `<li>${x}</li>`).join('');
  // GBIF's own key gives direct links to the records from India. If GBIF does not answer, the name search stays.
  fetch(`https://api.gbif.org/v1/species/match?strict=true&name=${q}`).then(r => (r.ok ? r.json() : null)).then(m => {
    const k = gbifKeyOf(m), links = gbifIndiaLinks(k, codes);
    if (k != null) showNext(k);
    if (links.length) $('#gbif-links').innerHTML = links.map(l => `<a href="${esc(l.href)}">${esc(l.text)}</a>`).join('<br>');
  }).catch(() => {});
  $('#source').innerHTML = `${esc(S.disclaimer || '')} ${sourceLine(snapSummary)}`;
  await Promise.all([rel, short]);   // drawn before the part under the map shows, so they do not push it down on screen
} catch (err) {
  showLoadError(err);
} finally {
  document.documentElement.classList.remove('sp-loading');
}
