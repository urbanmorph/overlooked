// The Records to fix page (/fix): GBIF records from India that the site cannot use in full, for data publishers.
// unlocated.json (records that cannot go in a district) and unresolved.json (records not named to species) are in the GBIF
// snapshot. The section follows the chosen state and group.

import { getJSON, fmt, esc, $, speciesName, speciesInline, fillEnglish } from './common.js?v=8b3f934bb5';

const HOLDERS = 10, ONLY = 20;
const PROBLEM = { none: 'have no coordinates', coarse: 'have coordinates uncertain by more than 25 km', issue: 'have coordinates that GBIF marks as possibly wrong' };
const sumBy = (arr, groups, keep, offset = 0) =>
  (keep ? groups.reduce((a, g, i) => a + (keep(g) ? arr[i + offset] || 0 : 0), 0) : arr[0] ?? 0);

export async function fixSection(snap) {
  const [u, un, manifest] = await Promise.all([
    getJSON(snap.file('unlocated.json')).catch(() => null),
    getJSON(snap.file('unresolved.json')).catch(() => null),
    getJSON(snap.latest.manifest).catch(() => null),
  ]);
  if (!u && !un) return { paint() {} };
  // The English names come from the master list (en/ by key), read only when the table has species.
  const master = () => getJSON('layers/master/latest.json').then(l => getJSON(l.base + 'summary.json').then(S => ({ base: l.base, S })));
  const dois = [u?.download?.doi, (manifest?.downloads || []).find(d => d.query === 'unresolved_cube' && un)?.doi].filter(Boolean);
  $('#fix-source').innerHTML = !dois.length ? '' : `Source: GBIF.org, ${dois.map(d => `<a class="mono" href="https://doi.org/${esc(d)}">doi:${esc(d)}</a>`).join(', ')}.`;
  $('#fix').hidden = false;

  // state: an LGD state code (string) or null for India; keep: a test on a group name, or null for all groups.
  function paint(state, keep, place, groupName) {
    $('#fix-sub').textContent = `${place} · ${groupName}`;
    const tiles = [];
    if (u) {
      const a = (state ? u.states[state] : u.india) || { r: [], s: [] };
      const recs = sumBy(a.r, u.groups, keep, 1), none = state ? 0 : sumBy(u.states.none?.r || [], u.groups, keep, 1);
      // Per problem: known for all groups only.
      const kinds = keep ? [] : Object.entries(a.p || {}).filter(([k]) => PROBLEM[k]);
      const parts = kinds.length === 1 ? `All ${PROBLEM[kinds[0][0]]}.` : kinds.map(([k, n]) => `${fmt(n)} ${PROBLEM[k]}`).join(', ') + (kinds.length ? '.' : '');
      tiles.push([recs, `records that cannot go on the map. ${parts}${none ? ` ${fmt(none)} do not name one state.` : ''}`]);
    }
    if (un) {
      const a = (state ? un.states[state] : un.india) || { n: 0, g: [] };
      tiles.push([keep ? sumBy(a.g, un.groups, keep) : a.n, 'records named only to a genus or a higher level, not to species.']);
    }
    const only = u ? u.only_unlocated.rows.filter(r => !keep || keep(u.groups[r[2]])) : [];
    const onlyN = u ? sumBy(u.only_unlocated.g, u.groups, keep, 1) : 0;
    if (u) tiles.push([onlyN, 'species that GBIF has from India only in records that cannot go on the map (all of India).']);
    $('#fix-kpis').innerHTML = tiles.map(([n, t]) => `<div class="card kpi"><b>${fmt(n)}</b><span>${esc(t)}</span></div>`).join('');

    if (!u) { $('#fix-holders').innerHTML = $('#fix-only').innerHTML = ''; return; }
    const holders = state ? (u.state_holders[state] || []).map(([k, r]) => [k, u.titles[k], r, null]) : u.holders.slice(0, HOLDERS);
    $('#fix-holders').innerHTML = holders.length ? `<h3 class="pad fix-h">Datasets with the most records that cannot go on the map${state ? ` in ${esc(place)}` : ''}</h3>
      <div class="tablebox"><table class="sp-table"><thead><tr><th>Dataset</th><th>Records</th>${state ? '' : '<th>Species</th>'}</tr></thead><tbody>
      ${holders.map(([k, title, r, s]) => `<tr><td><a href="https://www.gbif.org/dataset/${encodeURIComponent(k)}">${esc(title || k)}</a></td>
        <td class="mono">${fmt(r)}</td>${state ? '' : `<td class="mono">${fmt(s)}</td>`}</tr>`).join('')}</tbody></table></div>
      <p class="pad muted note" style="padding-top:8px">All groups. Each dataset page on GBIF names the publisher and gives a contact.</p>` : '';
    $('#fix-only').innerHTML = only.length ? `<h3 class="pad fix-h">Species known from India only in records that cannot go on the map</h3>
      <div class="tablebox"><table class="sp-table"><thead><tr><th>Species</th><th>Group</th><th>Records</th><th>Years</th><th>States named</th></tr></thead><tbody>
      ${only.slice(0, ONLY).map(([k, name, gi, n, first, last, states]) => `<tr>
        <td>${speciesName(k, name)}</td><td>${esc(u.groups[gi])}</td>
        <td class="mono">${fmt(n)}</td><td class="mono">${first == null ? '–' : first === last ? first : `${first}–${last}`}</td><td class="mono">${fmt(states)}</td></tr>`).join('')}
      </tbody></table></div>
      <p class="pad muted note" style="padding-top:8px">Most records first. Exact coordinates on these records put the species on the map. Some of these records can give the wrong country: correct that too.${onlyN > ONLY ? ` The first ${ONLY} of ${fmt(onlyN)}.` : ''}</p>` : '';
    if (only.length) master().then(m => fillEnglish($('#fix-only'), getJSON, m.base, m.S)).catch(() => {});
  }
  return { paint };
}

// The one line of evidence of a flagged species (review/held.json): a kind of record, or a listing source.
const LINE = { obs: ['observation', 'observations'], sp: ['specimen record', 'specimen records'], dna: ['DNA record', 'DNA records'],
  pap: ['record from a paper', 'records from papers'], mo: ['machine observation', 'machine observations'],
  oc: ['record of a kind not given', 'records of a kind not given'] };

// AI suggestions for a held species' photos (layers/shortlist/<run>/held.json: [[observation id, [names]]]): the
// names in order, each with a link to its observation, where a person decides.
function suggestHTML(ai) {
  if (!ai?.length) return '';
  return `<details class="held-ai"><summary>AI suggestions for ${fmt(ai.length)} ${ai.length === 1 ? 'photo' : 'photos'}</summary>
    <p class="note">A model's guesses from Indian species, not an identification. Check the photo and identify it on iNaturalist.</p>
    <ul>${ai.map(([id, names]) => `<li><a href="https://www.inaturalist.org/observations/${encodeURIComponent(id)}" target="_blank" rel="noopener">Observation ${esc(String(id))}</a>: ${names.map(n => speciesInline(n)).join(', ')}</li>`).join('')}</ul></details>`;
}

// A species the evidence rule flags (review/held.json row: key, name, group index, still counted, records from India,
// records outside India, its one line of evidence), as a table row of the "Species held back" section; ai: its AI
// suggestions, when there are some.
export function heldRowHTML([key, name, gi, counted, india, outside, line], groups, ai) {
  const [one, many] = LINE[line] || ['record', 'records'];
  const listed = line && !LINE[line] ? `Listed by ${esc(line)}. ` : '';
  const from = listed + (india === 0 ? 'No record from India' : `${fmt(india)} ${india === 1 ? one : many} from India`);
  return `<tr><td>${speciesName(key, name)}</td><td>${esc(groups[gi] || '')}</td>
    <td>${from}. ${fmt(outside)} records elsewhere, none near India.${suggestHTML(ai)}</td>
    <td>${counted ? 'Still counted: a source gives it for India' : '<b>Held back</b>'}</td></tr>`;
}
