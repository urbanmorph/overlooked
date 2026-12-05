// Front page: India map, groups and search over the master species list (layers/master/<period>/).
// "How far does our knowledge go?" picks the view: an open record, recorded in the last 10 years, waiting for a
// name; and IUCN.
// Groups and states are wired both ways; the URL keeps the state.
// With no filter the figures come from summary.json; with filters (year described, sources, status, IUCN,
// labels) they are counted from the group files, so the map, cards and list always show the same species.

import { getJSON, snapshot, fmt, esc, $, bit, tags, showLoadError, sumGroups, nameMatches, setParams, speciesName, speciesInline, iucnBadge, model, slug, speciesPath } from './common.js?v=8b3f934bb5';
import { drawMap, legendHTML } from './map.js?v=72d13e04f8';
import { signed } from './trend.js?v=ed56c632a8';
import { knowledge, segmentChanges } from './funnel.js?v=819b11956e';
import { redlist } from './redlist.js?v=2a5fb79513';
import { gaps, gapAbsent } from './gaps.js?v=dc77bfd494';
import { groupShares, pyramidHTML, pyramidKey, shareState } from './web.js?v=d6024111a8';
import { CATS } from './cats.js?v=7d886060d4';

const VIEW_TEXT = {
  observed: { card: 'share with an open record', unit: 'species with an open record' },
  recent: { card: 'share recorded in the last 10 years', unit: 'species recorded in the last 10 years' },
  waiting: { card: 'species that wait for a name', unit: 'species that wait for a name' },
  iucn: { card: 'threatened species', unit: 'threatened species with an open record' },
};
const PAGE = 50;
const IDENTIFY = 'https://www.inaturalist.org/observations/identify';
// iNaturalist iconic groups for each card, for observations named only above genus.
const CARD_ICONIC = { insects: ['Insecta'], plants: ['Plantae'], fungi: ['Fungi'], mosses: ['Chromista', 'Protozoa'], fish: ['Actinopterygii'],
  inverts: ['Mollusca', 'Arachnida'], herps: ['Amphibia', 'Reptilia'], birds: ['Aves'], mammals: ['Mammalia'], other: ['Animalia'] };
const ICONIC_NAME = { Insecta: 'Insects', Plantae: 'Plants', Fungi: 'Fungi', Chromista: 'Algae, diatoms and kin', Protozoa: 'Protozoa',
  Actinopterygii: 'Ray-finned fish', Mollusca: 'Molluscs', Arachnida: 'Spiders and kin', Amphibia: 'Amphibians', Reptilia: 'Reptiles',
  Aves: 'Birds', Mammalia: 'Mammals', Animalia: 'Other animals' };

// "described=2007-" or "1900-1950" or "-1900" in the address: a range of years described.
function parseYears(v) {
  const m = /^(\d{4})?-(\d{4})?$/.exec(v || '');
  return m ? { from: m[1] ? +m[1] : null, to: m[2] ? +m[2] : null } : { from: null, to: null };
}

try {
  const [latest, snap] = await Promise.all([getJSON('layers/master/latest.json'), snapshot()]);
  const base = latest.base;
  let H = null;   // history.json: the change of each part of the knowledge bar since the last list
  const history_ = getJSON(base + 'history.json').then(h => { H = h; }).catch(() => {});
  const [S, boundaries] = await Promise.all([getJSON(base + 'summary.json'), snap.boundaries()]);
  const stIndex = new Map(S.states.map((s, i) => [String(s.code), i]));
  const stName = new Map(S.states.map(s => [String(s.code), s.name]));
  const cats = CATS.map(([key, name, test]) => ({ key, name, gis: S.groups.map((g, i) => (test(g) ? i : -1)).filter(i => i >= 0) }))
    .filter(c => c.gis.length);
  const allGis = S.groups.map((_, i) => i);
  // The fields of the list's rows by name (species_model.js, from summary.json fields), its status words and rules.
  const M = model(S);
  const { key: KEY, name: NAME, sources: SRC, status: STATUS_AT, iucn: IUCN, labels: LABELS, states: STATES, year: YEAR,
    last_year: LAST, english: EN } = M.g;
  const G = S.fields.g.length;   // the group index, added after the fields of a g row
  const threatIdx = S.iucn.map((_, i) => (M.threatenedAt(i) ? i : -1)).filter(i => i >= 0);

  // State held in the URL so a view can be shared.
  const url = new URL(location.href);
  const asked = url.searchParams.get('view') === 'identified' ? 'waiting' : url.searchParams.get('view');  // old links
  const st = {
    view: ['observed', 'recent', 'waiting', 'iucn'].includes(asked) ? asked : 'observed',
    list: ['genus', 'coarse'].includes(url.searchParams.get('list')) ? url.searchParams.get('list') : 'wait',
    cat: cats.some(c => c.key === url.searchParams.get('group')) ? url.searchParams.get('group') : null,
    state: stIndex.has(url.searchParams.get('state') || '') ? url.searchParams.get('state') : null,
    filters: { sources: new Set(), status: new Set(), iucn: new Set(), labels: new Set() },
    years: parseYears(url.searchParams.get('described')),
    district: null,   // a district chosen in search: outlined on the map; the figures stay those of its state
    pick: null,       // a name chosen in search that has no species page: listed first in its group
  };
  const saveURL = () => {
    const described = st.years.from || st.years.to ? `${st.years.from ?? ''}-${st.years.to ?? ''}` : null;
    setParams([['view', st.view === 'observed' ? null : st.view], ['list', st.view === 'waiting' && st.list !== 'wait' ? st.list : null],
      ['group', st.cat], ['state', st.state], ['described', described]]);
  };

  // Figures for a set of groups at India level or in one state, from A (summary.json, or counted for the filters).
  function fig(gis, state) {
    let doc = 0, obs = 0, thr = 0, assessed = 0, thrObs = 0, recent = 0;
    for (const gi of gis) {
      const [d, o, iu, to, , rec] = A.india[gi];
      if (state == null) {
        doc += d; obs += o; thrObs += to; recent += rec ?? 0;
        thr += threatIdx.reduce((a, k) => a + iu[k], 0);
        assessed += iu.reduce((a, n, k) => a + (S.iucn[k] === 'NE' ? 0 : n), 0);
      } else {
        const v = A.by_state[state]?.[gi] || [0, 0, 0];
        obs += v[0]; thrObs += v[1];
        recent = recent == null || v[2] == null ? null : recent + v[2];   // null: not counted with filters
      }
    }
    return { doc, obs, thr, assessed, thrObs, recent, wait: waitFig(gis, state) };
  }
  // iNaturalist observations that wait for a name: [species, observations, species with no open record here].
  const W = S.waiting || { india: [], by_state: {}, places: {} };
  // Sum per-group figures [a, b, ...] over groups, for India or one state.
  const sumOver = (india, byState, width) => (gis, state) => {
    const src = (state == null ? india : byState?.[state]) || [];
    return gis.reduce((a, gi) => a.map((x, k) => x + ((src[gi] || [])[k] || 0)), Array(width).fill(0));
  };
  const waitFig = (gis, state) => sumOver(A.wait.india, A.wait.by_state, 3)(gis, state);
  // Observations named only to genus [genera, observations], and only above genus (per iNaturalist iconic group).
  const genusFig = sumOver(W.genus?.india, W.genus?.by_state, 2);
  const coarseRows = (key, state) => {
    const counts = (state == null ? W.coarse?.india : W.coarse?.by_state[state]) || {};
    return (key ? CARD_ICONIC[key] || [] : Object.keys(counts)).map(g => [g, counts[g] || 0]).filter(([, n]) => n);
  };
  // Figures for no filter come from summary.json; with filters, counted() builds the same shape from the group files.
  const BASE = { india: S.india, by_state: S.by_state, unlisted: S.unlisted, wait: { india: W.india, by_state: W.by_state } };
  let A = BASE;
  const filtered = () => !!(st.years.from || st.years.to) || Object.values(st.filters).some(s => s.size);
  function filterText() {
    const y = st.years, n = Object.values(st.filters).reduce((a, s) => a + s.size, 0);
    const years = y.from && y.to ? `described ${y.from} to ${y.to}` : y.from ? `described ${y.from} or later` : y.to ? `described up to ${y.to}` : '';
    return [years, n ? `${n} filter${n === 1 ? '' : 's'}` : ''].filter(Boolean).map(t => ` · ${t}`).join('');
  }
  async function counted() {
    const nIucn = S.iucn.length, codes = S.states.map(s => String(s.code));
    const india = S.groups.map(() => [0, 0, Array(nIucn).fill(0), 0, 0, 0]), byState = {}, wIndia = S.groups.map(() => [0, 0, 0]), wState = {};
    const unlisted = S.groups.map(() => 0);
    const cell = (o, code, w) => (o[code] ||= S.groups.map(() => Array(w).fill(0)));
    const [g, w] = await Promise.all([Promise.all(allGis.map(groupRows)), Promise.all(allGis.map(waitRows))]);
    for (const r of g.flat()) {
      if (!passes(r)) continue;
      const gi = r[G], row = india[gi], threat = M.threatenedAt(r[IUCN]), open = r[STATUS_AT] === 1;
      const placed = open && r[STATES] !== 0;
      row[0]++; row[1] += open; row[2][r[IUCN]]++; row[3] += threat && open;
      row[4] += placed; row[5] += placed && r[LAST] >= S.recent_from;
      for (let i = 0; i < codes.length; i++) {
        if (!bit(r[STATES], i)) continue;
        const v = cell(byState, codes[i], 3)[gi];
        v[0]++; v[1] += threat; v[2] = null;   // the year of a record per state is not in the group files
      }
    }
    for (const [r, , nIndia, states] of w.flat()) {
      if (!passes(r)) continue;
      const gi = r[G];
      if (nIndia) { const v = wIndia[gi]; v[0]++; v[1] += nIndia; v[2] += r[STATUS_AT] !== 1; }
      if (r[STATUS_AT] === 2) unlisted[gi]++;
      for (const [i, k] of states) { const v = cell(wState, codes[i], 3)[gi]; v[0]++; v[1] += k; v[2] += !bit(r[STATES], i); }
    }
    return { india, by_state: byState, unlisted, wait: { india: wIndia, by_state: wState } };
  }
  const pct = (a, b) => (b ? `${((100 * a) / b).toFixed(a && a / b < 0.1 ? 1 : 0)}%` : '–');
  const catOf = key => cats.find(c => c.key === key);
  const catOfGi = gi => cats.find(c => c.gis.includes(gi));
  const gisNow = () => (st.cat ? catOf(st.cat).gis : allGis);
  const placeName = () => (st.state ? stName.get(st.state) : 'India');
  const groupName = () => (st.cat ? catOf(st.cat).name : 'All groups');

  // Value shown on the map and in the cards, by view.
  function value(f, india) {
    if (st.view === 'observed') return india ? { big: pct(f.obs, f.doc), line: `${fmt(f.obs)} of ${fmt(f.doc)} species have an open record`, n: f.obs } : { big: fmt(f.obs), line: 'species with an open record', n: f.obs };
    if (st.view === 'recent') return india ? { big: pct(f.recent, f.doc), line: `${fmt(f.recent)} of ${fmt(f.doc)} species recorded in a state since ${S.recent_from}`, n: f.recent }
      : f.recent == null ? { big: '–', line: 'records by year and state are not counted when filters are on', n: null }
      : { big: fmt(f.recent), line: `species recorded here since ${S.recent_from}`, n: f.recent };
    if (st.view === 'waiting') return { big: fmt(f.wait[0]), line: `species wait for a name · ${fmt(f.wait[1])} observations`, n: f.wait[0] };
    return india ? { big: fmt(f.thr), line: `threatened (${S.threatened.join(', ')}) · ${fmt(f.assessed)} of ${fmt(f.doc)} assessed`, n: f.thr } : { big: fmt(f.thrObs), line: 'threatened species with an open record here', n: f.thrObs };
  }

  // Map: districts shaded by their state's figure.
  const map = drawMap($('#map'), boundaries, {
    label: 'Map of India by state', pickLabel: 'Choose this state',
    onPick: d => setState(String(d.state_lgd) === st.state ? null : String(d.state_lgd)),
  });
  function paintMap() {
    const gis = gisNow(), vals = new Map(), byState = new Map();
    for (const code of stIndex.keys()) byState.set(code, value(fig(gis, code), false).n);
    for (const d of boundaries.districts) vals.set(d.id, byState.has(String(d.state_lgd)) ? byState.get(String(d.state_lgd)) : null);
    document.querySelector('.ex-map').dataset.view = st.view;
    const breaks = map.paint(vals, id => {
      const s = String(map.info.get(id).state_lgd);
      return byState.has(s) ? `${fmt(byState.get(s))} ${VIEW_TEXT[st.view].unit} in the state` : 'No data';
    });
    $('#legend').innerHTML = legendHTML(breaks, `${VIEW_TEXT[st.view].unit[0].toUpperCase()}${VIEW_TEXT[st.view].unit.slice(1)}, by state`);
    map.focusState(st.state == null ? null : +st.state);
    map.select(st.district);
  }

  // The summary with the figures of the current filters, for knowledge().
  const kData = () => ({ ...S, india: A.india, by_state: A.by_state, unlisted: A.unlisted });

  function paintCards() {
    const place = placeName(), D = kData();
    // In the open record and recent views each group shows the Wallacean bar (its four parts hold both shares).
    const wallacean = st.view === 'observed' || st.view === 'recent';
    $('#cards-title').textContent = `Groups in ${place}`;
    $('#cards-sub').textContent = st.state ? VIEW_TEXT[st.view].unit : VIEW_TEXT[st.view].card;
    const rows = [{ key: null, name: 'All groups', gis: allGis }, ...cats];
    $('#cards').innerHTML = rows.map(c => {
      const here = fig(c.gis, st.state), v = value(here, !st.state), f = fig(c.gis, null);
      // Else the share threatened, or the share of waiting species for which one confirmation gives the first open record here.
      const share = st.view === 'iucn' ? (f.doc ? f.thr / f.doc : 0) : (here.wait[0] ? here.wait[2] / here.wait[0] : 0);
      const k = wallacean && knowledge(D, c.gis, st.state);
      const bar = k ? `<span class="kbar kmini" aria-hidden="true">${k.segments.map(s => segHTML(k, s, { mini: true })).join('')}</span>`
        : `<span class="gbar" aria-hidden="true"><i style="width:${Math.min(100, 100 * share).toFixed(1)}%"></i></span>`;
      return `<button type="button" class="gcard" data-cat="${c.key ?? ''}" aria-pressed="${(c.key ?? null) === st.cat}">
        <span class="gtop"><b>${esc(c.name)}</b><span class="mono">${v.big}</span></span>
        <span class="gline">${esc(v.line)}</span>
        ${bar}
      </button>`;
    }).join('');
  }

  function paintHead() {
    const c = st.cat ? catOf(st.cat) : null, gis = gisNow(), f = fig(gis, st.state), india = !st.state;
    const v = value(f, india);
    const district = st.district && map.info.get(st.district)?.name;
    $('#crumb').textContent = `${st.state ? `India / ${stName.get(st.state)}${district ? ` / ${district}` : ''}` : 'India'} · ${groupName()}${filterText()}`;
    $('#pq').textContent = india ? fmt({ observed: f.obs, recent: f.recent, waiting: f.wait[0] }[st.view] ?? f.thr) : v.big;
    const districtNote = district ? ` The figures are for all of ${stName.get(st.state)}. The species of the district are on its own page.` : '';
    const page = $('#district-page');
    page.hidden = !district;
    if (district) {
      page.href = `/in/${slug(district)}-${slug(stName.get(st.state))}`;   // functions/lib/places.js: the district's slug, then its state's
      page.textContent = `Species of ${district}`;
    }
    $('#psub').textContent = st.view === 'waiting' ? `species named in observations that wait for a name on iNaturalist.${districtNote}`
      : india
      ? (st.view === 'iucn' ? `threatened species (${S.threatened.join(', ')}) of ${fmt(f.doc)} documented. ${fmt(f.assessed)} ${f.assessed === 1 ? "is" : "are"} assessed by IUCN.`
        : st.view === 'recent' ? `of ${fmt(f.doc)} documented species have a record placed in a state since ${S.recent_from} (${pct(f.recent, f.doc)}).`
        : `of ${fmt(f.doc)} documented species have an open record you can check online (${pct(f.obs, f.doc)}). The rest are known from checklists and papers.`)
      : `${v.line}.${districtNote}`;
    const w = f.wait, place = placeName();
    const genus = genusFig(gis, st.state)[1], coarse = coarseRows(st.cat, st.state).reduce((a, [, n]) => a + n, 0);
    $('#pwait').hidden = st.view !== 'waiting' || !w[0];
    $('#pwait').innerHTML = `<b>${fmt(w[1])}</b> observations of <b>${fmt(w[0])}</b> species wait for a name on iNaturalist. `
      + `For <b>${fmt(w[2])}</b> of these species, one confirmation gives the first open record in ${esc(place)}.`
      + ((genus || coarse) && !filtered()
        ? ` A further <b>${fmt(genus)}</b> are named only to genus, and <b>${fmt(coarse)}</b> only to a family or a higher level.` : '')
      + (c ? '' : ' Choose a group to see them.');
    $('#sel-actions').hidden = !st.state;
  }

  // "How far does our knowledge go?": one bar for the chosen groups, in India or the chosen state, then the same bar
  // for each group family. A part that has a map view is a button; the part only in checklists has no states.
  const tipK = document.body.appendChild(Object.assign(document.createElement('div'), { className: 'tip ktip', hidden: true }));
  // label: the number inside a wide part. mini: a part of a group's bar, inside the group's button (no button of its own).
  function segHTML(k, s, { label, changes, mini } = {}) {
    const ch = changes?.[s.key];
    const tip = `<b>${esc(s.name)}</b><br>${fmt(s.value)} species · ${pct(s.value, k.base)}${ch == null ? '' : ` · ${signed(ch)} since the last list`}<br>${esc(s.long)}`;
    const inner = label && s.share > 0.09 ? `<span class="in"><b>${fmt(s.value)}</b><span>${pct(s.value, k.base)}</span></span>` : '';
    const attrs = `class="seg ${s.key}" style="flex:${s.value} 0 0" data-tip="${esc(tip)}" aria-label="${esc(`${s.name}: ${fmt(s.value)} species, ${pct(s.value, k.base)}`)}"`;
    if (mini) return `<span ${attrs}></span>`;
    return s.view ? `<button type="button" ${attrs} data-view="${s.view}" aria-pressed="${st.view === s.view}">${inner}</button>`
      : `<span ${attrs} tabindex="0" role="img">${inner}</span>`;
  }
  // A number inside a part shows only where it fits; else the legend and the tooltip carry it.
  function fitLabels() {
    for (const el of document.querySelectorAll('#kbar .in')) {
      el.hidden = false;
      el.hidden = el.scrollWidth > el.parentElement.clientWidth - 16;
    }
  }
  addEventListener('resize', fitLabels);
  // The seven gaps in what we know, for the chosen groups, for India: the species page's pyramid, with the share of the
  // groups' documented species where each gap is known. The counts are per group, so filters do not change them.
  let gapPick = null;
  function paintGaps() {
    $('#gaps-sub').textContent = `${groupName()} · India${st.state || filtered() ? ' (these counts are for all of India, without filters)' : ''}`;
    const G = gaps(S, gisNow());
    const shares = groupShares(S, gisNow());
    $('#gaps').innerHTML = pyramidHTML(G.map((g, i) => ({ ...g, state: shareState(shares[i]) })), shares, '');
    const of = sumGroups(S.india, gisNow(), 0);
    $('#gapskey').innerHTML = pyramidKey(['Known for two thirds or more', 'For a third or more', 'For less than a third', 'Not measured yet'],
      `Bar: the share of the ${fmt(of)} documented species${st.cat ? ` of ${groupName().toLowerCase()}` : ''} where it is known`);
    const g = G[gapPick];
    for (const b of document.querySelectorAll('#gaps .blk')) b.setAttribute('aria-pressed', String(+b.dataset.i === gapPick));
    $('#gapnote').innerHTML = !g ? 'Pick a block for what we count.'
      : `<b>${esc(g.plain)} (${esc(g.term)} gap).</b> ${esc(g.question)} `
        + (g.value == null ? esc(gapAbsent(g)) : `<b class="mono">${fmt(g.value)}</b> (${pct(g.value, g.of)}) ${esc(g.note)}.`)
        + (g.term === 'Wallacean' ? ' <a href="#wallacean">See the gaps below</a>.' : '');
  }
  $('#gaps').addEventListener('click', e => {
    const b = e.target.closest('.blk');
    if (!b) return;
    gapPick = gapPick === +b.dataset.i ? null : +b.dataset.i;
    paintGaps();
  });
  // Red List assessments for the chosen groups, for India: IUCN categories and assessment years with our records.
  function paintRedlist() {
    $('#rl-sub').textContent = `${groupName()} · India${st.state ? ' (these counts are for all of India)' : ''}${filterText()}`;
    const rows = filtered() ? [] : redlist(S, gisNow());
    for (const li of document.querySelectorAll('#rl li[data-rl]')) {
      const r = rows.find(x => x.key === li.dataset.rl);
      if (r) li.querySelector('.g-name b').textContent = r.label;
      li.querySelector('.g-q').textContent = r ? r.note : '';
      li.querySelector('.g-v').innerHTML = !r ? '<span class="g-not">Not counted when filters are on.</span>'
        : `<b class="mono">${fmt(r.value)}</b>${r.of ? ` <span class="g-share">${pct(r.value, r.of)} of documented species</span>
           <span class="meter" aria-hidden="true"><i style="width:${(100 * r.value / r.of).toFixed(1)}%"></i></span>` : ''}`;
    }
  }
  function paintKnowledge() {
    const place = placeName();
    const k = knowledge(kData(), gisNow(), st.state);
    $('#funnel-sub').textContent = `${groupName()} · ${place}${filterText()}`;
    $('#kbase').textContent = fmt(k.base);
    $('#kbase-l').textContent = st.state ? `species with an open record in ${place}` : 'species documented in India';
    $('#knote').textContent = st.state
      ? 'Checklists do not give states yet, so in a state the bar starts at the open record. Choose a part to show it on the map.'
      : 'Each species of the India list counted once, at the furthest step we know about it. Each part of the bar is a gap in what we know. Choose a part to show it on the map. Each group has the same bar in the list of groups beside the map.';
    const changes = filtered() || st.state ? {} : segmentChanges(H, gisNow());
    $('#kbar').innerHTML = k.segments.map(s => segHTML(k, s, { label: true, changes })).join('');
    fitLabels();
    // The legend carries every part's number, so none depends on hover or on fitting inside the bar.
    $('#klegend').innerHTML = k.segments.map(s => `<span data-k="${s.key}"><i class="${s.key}"></i>${esc(s.name)} <b class="mono">${fmt(s.value)}</b> <span class="muted">${pct(s.value, k.base)}</span></span>`).join('');
    $('#kunl-p').hidden = k.unlisted == null;
    if (k.unlisted != null) {
      $('#kunl').textContent = fmt(k.unlisted);
      $('#kunl-p button').setAttribute('aria-pressed', String(st.view === 'waiting'));
    }
    $('.funnel-also [data-view="iucn"]').setAttribute('aria-pressed', String(st.view === 'iucn'));
  }

  // Species list for the chosen group, filtered by state, view and the filter chips.
  let shown = PAGE;
  // A g row (fields in M.g) with its group index added at G. A w row: the g row, then its own fields (M.w): the
  // iNaturalist taxon, observations in India, [[state index, n]].
  const withGroup = (r, gi) => { const x = r.slice(0, G); x[G] = gi; return x; };
  const groupRows = gi => getJSON(`${base}g/${gi}.json`).then(d => d.rows.map(r => withGroup(r, gi)));
  const passes = (r, f, y) => passesWith(r[SRC], r[STATUS_AT], r[IUCN], r[LABELS], r[YEAR], f, y);
  function passesWith(src, status, iucn, labels, year, f = st.filters, y = st.years) {
    if ((y.from || y.to) && (year == null || year < (y.from || 0) || year > (y.to || 9999))) return false;
    if (f.sources.size && ![...f.sources].some(i => bit(src, i))) return false;
    if (f.status.size && !f.status.has(status)) return false;
    if (f.iucn.size && !f.iucn.has(iucn)) return false;
    if (f.labels.size && ![...f.labels].every(i => bit(labels, i))) return false;
    return true;
  }
  const HEAD_ALL = '<tr><th>Species</th><th>Group</th><th>Described</th><th>Latest record</th><th>Status</th><th>IUCN</th><th>Sources</th><th>Labels</th></tr>';
  const HEAD_WAIT = '<tr><th>Species</th><th>Group</th><th>Why it matters</th><th>IUCN</th><th>Waiting</th><th>Help</th></tr>';
  const HEAD_GENUS = '<tr><th>Genus</th><th>Group</th><th>Why it matters</th><th>Species in India</th><th>Waiting</th><th>Help</th></tr>';
  const HEAD_COARSE = '<tr><th>Group</th><th></th><th></th><th></th><th>Waiting</th><th>Help</th></tr>';
  const { taxon: TAXON, waiting_india: W_INDIA, waiting_states: W_STATES } = M.w;
  const waitRows = gi => getJSON(`${base}w/${gi}.json`).catch(() => ({ rows: [] }))
    .then(d => d.rows.map(x => [withGroup(x, gi), x[TAXON], x[W_INDIA], x[W_STATES]]));

  // Species with observations that wait for a name, most useful first.
  let listSeq = 0;
  async function paintWait(c, my) {
    const si = st.state ? stIndex.get(st.state) : null, place = placeName();
    const w = await Promise.all(c.gis.map(gi => waitRows(gi)));
    if (my !== listSeq) return;
    const pid = placeId(), rows = [];
    for (const [r, taxon, nIndia, states] of w.flat()) {
      if (!passes(r)) continue;
      const n = waitingIn(nIndia, states, si);
      if (!n) continue;
      // never: no open record in India (not on the list at all, or known from checklists only); first: none here.
      const first = si == null ? r[STATUS_AT] !== 1 : !bit(r[STATES], si), never = r[STATUS_AT] !== 1, unlisted = r[STATUS_AT] === 2;
      const threat = M.threatenedAt(r[IUCN]), endemic = M.endemic(r[LABELS]);
      rows.push({ r, n, taxon, first, never, unlisted, threat, endemic, score: unlisted * 16 + never * 8 + first * 4 + threat * 2 + endemic });
    }
    rows.sort((a, b) => b.score - a.score || b.n - a.n || a.r[NAME].localeCompare(b.r[NAME]));
    $('#list-sub').textContent = `${fmt(rows.length)} species wait for a name · ${c.name}${st.state ? ` · ${place}` : ''}`;
    $('#list').innerHTML = rows.slice(0, shown).map(({ r, n, taxon, first, never, unlisted, threat, endemic }) => {
      const why = [unlisted ? '<span class="why first">Not on the India list yet</span>'
        : never ? '<span class="why first">No open record in India yet</span>'
        : first ? `<span class="why first">First open record in ${esc(place)}</span>` : '',
        threat ? '<span class="why">Threatened</span>' : '', endemic ? '<span class="why">Endemic to India</span>' : ''].join('');
      const link = idLink(identifyURL(pid, `taxon_id=${encodeURIComponent(taxon)}`));
      return `<tr><td>${speciesName(r[KEY], r[NAME], r[EN])}<div class="wm">${why}${iucnBadge(S.iucn[r[IUCN]])}<br><span class="mono">${fmt(n)}</span> waiting · ${link}</div></td>
        <td>${esc(S.groups[r[G]])}</td><td>${why || '<span class="muted">–</span>'}</td>
        <td>${iucnBadge(S.iucn[r[IUCN]])}</td><td class="mono">${fmt(n)}</td><td>${link}</td></tr>`;
    }).join('') || '<tr><td colspan="6" class="muted">No species wait for a name here.</td></tr>';
    $('#more').hidden = rows.length <= shown;
  }

  const waitingIn = (nIndia, states, si) => (si == null ? nIndia : (states.find(x => x[0] === si) || [0, 0])[1]);
  const identifyURL = (pid, extra) => `${IDENTIFY}?quality_grade=needs_id&place_id=${encodeURIComponent(pid)}&${extra}`;
  const idLink = href => `<a class="idlink" href="${href}" target="_blank" rel="noopener">Identify on iNaturalist</a>`;
  const placeId = () => W.places[st.state ?? 'india'] ?? W.places.india;

  // Genera with observations named only to genus, most useful first.
  async function paintGenus(c, my) {
    const si = st.state ? stIndex.get(st.state) : null, pid = placeId();
    const w = await Promise.all(c.gis.map(gi => getJSON(`${base}wg/${gi}.json`).catch(() => ({ rows: [] })).then(d => d.rows.map(r => [...r, gi]))));
    if (my !== listSeq) return;
    const rows = [];
    for (const [genus, taxon, nIndia, states, docs, unid, threat, endemic, gi] of w.flat()) {
      const n = waitingIn(nIndia, states, si);
      if (n) rows.push({ genus, taxon, n, docs, unid, threat, endemic, gi, score: (docs === 0) * 8 + (unid > 0) * 4 + (threat > 0) * 2 + (endemic > 0) });
    }
    rows.sort((a, b) => b.score - a.score || b.n - a.n || a.genus.localeCompare(b.genus));
    $('#list-sub').textContent = `${fmt(rows.length)} genera wait for a name · ${c.name}${st.state ? ` · ${stName.get(st.state)}` : ''}`;
    $('#list').innerHTML = rows.slice(0, shown).map(r => {
      const why = [r.docs === 0 ? '<span class="why first">Genus not on the India list</span>' : '',
        r.unid ? `<span class="why${r.unid === r.docs ? ' first' : ''}">${fmt(r.unid)} of ${fmt(r.docs)} species with no open record in India</span>` : '',
        r.threat ? `<span class="why">${fmt(r.threat)} threatened</span>` : '', r.endemic ? `<span class="why">${fmt(r.endemic)} endemic</span>` : ''].join('');
      const link = idLink(identifyURL(pid, `taxon_id=${encodeURIComponent(r.taxon)}&rank=genus`));
      return `<tr><td><i>${esc(r.genus)}</i><div class="wm">${why}<br><span class="mono">${fmt(r.n)}</span> waiting · ${link}</div></td>
        <td>${esc(S.groups[r.gi])}</td><td>${why || '<span class="muted">–</span>'}</td><td class="mono">${fmt(r.docs)}</td>
        <td class="mono">${fmt(r.n)}</td><td>${link}</td></tr>`;
    }).join('') || '<tr><td colspan="6" class="muted">No genera wait for a name here.</td></tr>';
    $('#more').hidden = rows.length <= shown;
  }

  // Observations named only above genus, per iNaturalist group.
  function paintCoarse(c) {
    const pid = placeId(), rows = coarseRows(c.key, st.state);
    $('#list-sub').textContent = `${c.name}${st.state ? ` · ${stName.get(st.state)}` : ''}`;
    $('#list').innerHTML = rows.map(([g, n]) => {
      const link = idLink(identifyURL(pid, `iconic_taxa=${encodeURIComponent(g)}&lrank=subtribe`));
      return `<tr><td>${esc(ICONIC_NAME[g] || g)}<div class="wm"><span class="mono">${fmt(n)}</span> waiting · ${link}</div></td><td></td><td></td><td></td>
        <td class="mono">${fmt(n)}</td><td>${link}</td></tr>`;
    }).join('') || '<tr><td colspan="6" class="muted">None here.</td></tr>';
    $('#more').hidden = true;
  }

  async function paintList() {
    const c = st.cat ? catOf(st.cat) : null;
    const mode = st.view === 'waiting' ? st.list : 'done', wait = mode !== 'done', my = ++listSeq;
    $('#list-mode').hidden = st.view !== 'waiting';
    document.querySelectorAll('#list-mode [data-list]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.list === st.list)));
    document.querySelectorAll('.wait-help').forEach(p => { p.hidden = !c || p.dataset.for !== mode; });
    $('#list-h').textContent = mode === 'genus' ? 'Genera' : mode === 'coarse' ? 'Groups' : 'Species';
    $('#list-head').innerHTML = { wait: HEAD_WAIT, genus: HEAD_GENUS, coarse: HEAD_COARSE }[mode] || HEAD_ALL;
    $('#list').closest('table').classList.toggle('waitlist', wait);
    if (!c) { $('#list').innerHTML = `<tr><td colspan="${cols()}" class="muted">Choose a group to list its species.</td></tr>`; $('#list-sub').textContent = ''; $('#more').hidden = true; return; }
    $('#list').innerHTML = `<tr><td colspan="${cols()}" class="muted">Loading…</td></tr>`;
    if (mode === 'wait') return paintWait(c, my);
    if (mode === 'genus') return paintGenus(c, my);
    if (mode === 'coarse') return paintCoarse(c);
    const parts = await Promise.all(c.gis.map(gi => groupRows(gi)));
    if (my !== listSeq) return;
    const si = st.state ? stIndex.get(st.state) : null;
    const rows = parts.flat().filter(r => {
      if (si != null) {
        if (!bit(r[STATES], si)) return false;
      } else if (st.view === 'observed' && r[STATUS_AT] !== 1) return false;
      // Recent: the latest record placed in any state; the files give no year per state.
      if (st.view === 'recent' && !(r[STATUS_AT] === 1 && r[LAST] >= S.recent_from)) return false;
      if (st.view === 'iucn' && !M.threatenedAt(r[IUCN])) return false;
      return passes(r);
    }).sort((a, b) => a[NAME].localeCompare(b[NAME]));
    $('#list-sub').textContent = `${fmt(rows.length)} species · ${c.name}${st.state ? ` · ${stName.get(st.state)}` : ''}`;
    // A name chosen in search with no species page goes first, whatever the view and the state.
    const picked = st.pick && parts.flat().find(r => !r[KEY] && r[NAME] === st.pick);
    if (picked) rows.splice(0, rows.length, picked, ...rows.filter(r => r !== picked));
    $('#list').innerHTML = rows.slice(0, shown).map(r => `<tr${r === picked ? ' class="picked"' : ''}>
        <td>${speciesName(r[KEY], r[NAME], r[EN])}${r === picked ? '<div class="muted">This name does not match the Catalogue of Life yet, so it has no species page.</div>' : ''}</td><td>${esc(S.groups[r[G]])}</td><td class="mono">${r[YEAR] ?? '<span class="muted">–</span>'}</td><td class="mono">${r[LAST] ?? '<span class="muted">–</span>'}</td><td>${esc(M.status(r[STATUS_AT]))}</td>
        <td>${iucnBadge(S.iucn[r[IUCN]])}</td><td>${tags(r[SRC], S.sources)}</td><td>${tags(r[LABELS], S.labels.map(l => l.name))}</td></tr>`).join('')
      || `<tr><td colspan="${cols()}" class="muted">No species match.</td></tr>`;
    $('#more').hidden = rows.length <= shown;
  }

  const cols = () => $('#list-head').querySelectorAll('th').length;   // a message row spans the list's columns
  // A group file that cannot load says so in the list, and the next choice asks for it again (getJSON).
  const paint = () => draw().catch(err => {
    console.error(err);
    $('#psub').textContent = '';
    $('#list').innerHTML = `<tr><td colspan="${cols()}" class="muted">Some data could not load. Check the connection and choose again.</td></tr>`;
  });
  let paintSeq = 0;
  async function draw() {
    saveURL();
    const my = ++paintSeq;
    if (filtered()) {
      $('#psub').textContent = 'Counting the species for these filters…';
      const a = await counted();
      if (my !== paintSeq) return;
      A = a;
    } else A = BASE;
    paintGaps(); paintKnowledge(); paintRedlist(); paintCards(); paintHead(); paintMap(); await paintList();
  }
  function setState(code, district = null) { st.state = code; st.district = district; shown = PAGE; return paint(); }
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const bringIntoView = (el, block = 'center') => el?.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block });

  // Events.
  document.querySelector('.rl-card').addEventListener('click', e => {
    if (e.target.closest('[data-view="iucn"]')) { st.view = 'iucn'; shown = PAGE; paint(); }
  });
  const card = document.querySelector('.funnel-card');
  card.addEventListener('click', e => {
    const b = e.target.closest('[data-view], [data-stage="unlisted"]'); if (!b) return;
    st.view = b.dataset.view || 'waiting'; shown = PAGE; paint();
  });
  // A part's numbers on hover and on focus, under the part.
  const showTip = (el, x) => {
    tipK.innerHTML = el.dataset.tip; tipK.hidden = false;
    const r = el.getBoundingClientRect();
    tipK.style.left = `${Math.max(8, Math.min(innerWidth - tipK.offsetWidth - 8, (x ?? r.left + r.width / 2) - tipK.offsetWidth / 2))}px`;
    tipK.style.top = `${r.bottom + 8}px`;
  };
  card.addEventListener('pointermove', e => { const el = e.target.closest('[data-tip]'); if (el) showTip(el, e.clientX); else tipK.hidden = true; });
  card.addEventListener('pointerleave', () => { tipK.hidden = true; });
  card.addEventListener('focusin', e => { const el = e.target.closest('[data-tip]'); if (el) showTip(el); });
  card.addEventListener('focusout', () => { tipK.hidden = true; });
  history_.then(() => paintKnowledge());
  $('#cards').addEventListener('click', e => {
    const b = e.target.closest('.gcard'); if (!b) return;
    st.cat = b.dataset.cat || null; st.pick = null; shown = PAGE; paint();
  });
  $('#list-mode').addEventListener('click', e => {
    const b = e.target.closest('[data-list]'); if (!b) return;
    st.list = b.dataset.list; shown = PAGE; saveURL(); paintList();
  });
  $('#clear-state').addEventListener('click', () => setState(null));
  $('#more').addEventListener('click', () => { shown += PAGE * 4; paintList(); });

  // Filters: sources, status, IUCN category and labels.
  const fdefs = [
    ['sources', 'Sources', S.sources.map((n, i) => [i, n])],
    ['status', 'Status', S.status.map((n, i) => [i, n])],
    ['iucn', 'IUCN', S.iucn.map((n, i) => [i, n === 'NE' ? 'Not assessed' : n])],
    ['labels', 'Identification', S.labels.map((l, i) => [i, l.name, l.kind]).filter(x => x[2] === 'id')],
    ['labels', 'Other labels', S.labels.map((l, i) => [i, l.name, l.kind]).filter(x => x[2] !== 'id')],
  ];
  const D = S.described || {};
  $('#fgroups').innerHTML = `<fieldset id="fyears"><legend>Described</legend>
    <label class="yr">From <input id="y-from" type="number" inputmode="numeric" min="${D.from ?? 1753}" max="${D.to ?? ''}" placeholder="${D.from ?? 1753}"></label>
    <label class="yr">to <input id="y-to" type="number" inputmode="numeric" min="${D.from ?? 1753}" max="${D.to ?? ''}" placeholder="${D.to ?? ''}"></label>
    <span class="note">The year the species was first described.${D.unknown ? ` ${fmt(D.unknown)} species have no year in the sources and are left out when you give years.` : ''}</span>
    <span class="yr-quick">${[[2007, null, 'Since 2007'], [2000, null, 'Since 2000'], [null, 1900, 'Before 1900']].map(([f, t, l]) =>
      `<button type="button" class="b" data-from="${f ?? ''}" data-to="${t ?? ''}">${l}</button>`).join('')}</span></fieldset>`
    + fdefs.map(([k, title, opts]) => `<fieldset><legend>${esc(title)}</legend>${opts.map(([i, n]) =>
    `<label class="fchip"><input type="checkbox" data-f="${k}" value="${i}"><span>${esc(n)}</span></label>`).join('')}</fieldset>`).join('');
  $('#fgroups').addEventListener('change', e => {
    const x = e.target; if (!x.dataset.f) return;
    const set = st.filters[x.dataset.f]; x.checked ? set.add(+x.value) : set.delete(+x.value);
    shown = PAGE; filtersChanged();
  });
  $('#fyears').addEventListener('change', () => {
    const from = parseInt($('#y-from').value, 10) || null, to = parseInt($('#y-to').value, 10) || null;
    st.years = from && to && from > to ? { from: to, to: from } : { from, to };
    shown = PAGE; filtersChanged();
  });
  $('#fclear').addEventListener('click', () => {
    for (const s of Object.values(st.filters)) s.clear();
    for (const x of document.querySelectorAll('#fgroups input[type=checkbox]')) x.checked = false;
    st.years = { from: null, to: null };
    filtersChanged();
  });
  function filtersChanged() {
    $('#y-from').value = st.years.from ?? ''; $('#y-to').value = st.years.to ?? '';
    const n = Object.values(st.filters).reduce((a, s) => a + s.size, 0) + (st.years.from || st.years.to ? 1 : 0);
    $('#fcount').textContent = n ? `(${n})` : '';
    paint(); runSearch();
  }
  $('#fyears').addEventListener('click', e => {
    const b = e.target.closest('[data-from]'); if (!b) return;
    st.years = { from: +b.dataset.from || null, to: +b.dataset.to || null };
    shown = PAGE; filtersChanged();
  });
  $('#fbtn').addEventListener('click', () => {
    const p = $('#filters'); p.hidden = !p.hidden; $('#fbtn').setAttribute('aria-expanded', String(!p.hidden));
  });

  // Search: groups and places from memory, species from a small file per first two letters (of a Latin name, or of a
  // word of a common name).
  const prefix = s => { const p = s.toLowerCase().normalize('NFD').replace(/[^a-z]/g, '_').slice(0, 2); return p.length === 2 ? p : null; };
  const places = getJSON(base + 'search/places.json').catch(() => ({ rows: [] }));
  let seq = 0;
  async function runSearch() {
    const q = $('#q').value.trim().toLowerCase(), box = $('#hits'), my = ++seq;
    if (q.length < 2) { box.hidden = true; return; }
    const p = prefix(q);
    const [pl, sp] = await Promise.all([places, p ? getJSON(`${base}search/${p}.json`).catch(() => ({ rows: [] })) : { rows: [] }]);
    if (my !== seq) return;
    const hits = [];
    for (const c of cats) if (c.name.toLowerCase().includes(q)) hits.push({ html: esc(c.name), kind: 'Group', go: async () => { st.cat = c.key; st.pick = null; shown = PAGE; await paint(); bringIntoView($('#list-h'), 'start'); } });
    for (const r of pl.rows) {
      if (hits.length > 6) break;
      if (r[0].toLowerCase().startsWith(q)) hits.push({ html: esc(r[0]), kind: r[1] === 'state' ? 'State' : `District, ${esc(stName.get(String(r[3])) || '')}`, go: () => (r[1] === 'state' ? setState(String(r[2])) : setState(String(r[3]), r[2])) });
    }
    const seen = new Set();          // a species found by its Latin and its common name is one hit
    const f = M.search;
    for (const r of sp.rows) {
      if (hits.length > 12) break;
      const english = r.length > f.latin, latin = english ? r[f.latin] : r[f.name];
      if (nameMatches(r[f.name], q, english) && !seen.has(latin) && passesWith(r[f.sources], r[f.status], r[f.iucn], r[f.labels], r[f.year])) {
        seen.add(latin);
        const key = r[f.key], gi = r[f.group], status = r[f.status];
        const word = M.statusName(status, r[f.labels]);   // a held species has its own words
        hits.push({ html: `${speciesInline(latin, english ? r[f.name] : null)} ${iucnBadge(S.iucn[r[f.iucn]])}`, kind: `${esc(word)} · ${esc(S.groups[gi])}`,
          go: () => (key ? location.assign(speciesPath(key, latin)) : showName(latin, gi, status)) });
      }
    }
    box.innerHTML = hits.map((h, i) => `<button type="button" role="option" data-i="${i}"><span>${h.html}</span><span class="muted">${h.kind}</span></button>`).join('')
      || '<div class="muted none">No match. Check the spelling, or clear the filters.</div>';
    box.hidden = false;
    box.onclick = e => { const b = e.target.closest('[data-i]'); if (!b) return; box.hidden = true; $('#q').value = ''; hits[+b.dataset.i].go(); };
  }
  // A name with no species page: open its group, list it first and bring it into view. A name not on the list
  // (status 2) is only in the lists of observations that wait.
  async function showName(name, gi, status) {
    st.cat = catOfGi(gi)?.key ?? null; st.pick = name; shown = PAGE;
    if (status === 2) { st.view = 'waiting'; st.list = 'wait'; } else if (st.view === 'waiting') st.view = 'observed';
    await paint();
    bringIntoView(document.querySelector('#list tr.picked'));
  }
  $('#q').addEventListener('input', runSearch);
  $('#q').addEventListener('keydown', e => { if (e.key === 'Escape') $('#hits').hidden = true; });
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.search')) $('#hits').hidden = true; });

  if (S.notes?.length) $('footer .sources').insertAdjacentHTML('beforeend', `<div class="muted" style="margin-top:6px">${S.notes.map(esc).join(' ')}</div>`);
  filtersChanged();
} catch (err) {
  showLoadError(err);
}
