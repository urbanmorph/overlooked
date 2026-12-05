// Links to the sites where people can act on a species: GBIF records from India, found by GBIF's own species key.

import { HELD } from './species_model.js?v=e5da683147';

const GBIF_SEARCH = 'https://www.gbif.org/occurrence/search';

// The GBIF key from a reply of api.gbif.org/v1/species/match, only for an exact match (the accepted name for a synonym).
export function gbifKeyOf(match) {
  if (!match || match.matchType !== 'EXACT') return null;
  return (match.synonym ? match.acceptedUsageKey : match.usageKey) ?? null;
}

// GBIF filters for the location problems a species is labelled with. GBIF has none for coarse coordinates.
const PROBLEM_FILTER = [['lnc', 'has_coordinate=false', 'GBIF: records from India with no coordinates'],
  ['lfl', 'has_geospatial_issue=true', 'GBIF: records from India with coordinates marked as possibly wrong']];

// GBIF records of the species from India, then the ones with each location problem in codes (a Set of label codes).
export function gbifIndiaLinks(key, codes = new Set()) {
  if (key == null) return [];
  const all = `${GBIF_SEARCH}?country=IN&taxon_key=${encodeURIComponent(key)}`;
  return [{ href: all, text: 'GBIF: records from India' },
    ...PROBLEM_FILTER.filter(([c]) => codes.has(c)).map(([, f, text]) => ({ href: `${all}&${f}`, text }))];
}

// GBIF's site-wide search finds a name; its species search ignores q and lists every taxon.
export const gbifNameSearch = name => `https://www.gbif.org/search?q=${encodeURIComponent(name)}`;

const INAT_UPLOAD = 'https://www.inaturalist.org/observations/upload';
const GBIF_PUBLISH = 'https://www.gbif.org/become-a-publisher';
const IUCN_PROCESS = 'https://www.iucnredlist.org/assessment/process';

const INAT_INDIA = name => `https://www.inaturalist.org/observations?place_id=6681&taxon_name=${encodeURIComponent(name)}&verifiable=any`;
const FAR = 'GBIF has many records of it from far away and none from the countries near India.';

// The status words for a species the evidence rule holds back (status 2 with the label frc); null for any other.
export function statusWords(status, codes) {
  if (status !== 2 || !codes.has('frc')) return null;
  return { title: HELD,
    text: `Its only evidence from India is thin: one kind of record, and 2 records or fewer. Its other records are far from India. It is not in the India counts until someone confirms a record from India.` };
}

// What a person can do next for one species, from its status, IUCN category and labels.
// sp: {status (0 on the list, no open record; 1 an open record; 2 not on the list, named only in observations that
// wait), iucn, codes (Set of label codes), wait (iNaturalist
// observations that wait for a name), identify (Identify page), gbifKey, name, paper (link to the description)}.
// Returns [{text, links: [{href, text}]}], the first step first.
export function nextSteps(sp) {
  const out = [], c = sp.codes, q = encodeURIComponent(sp.name);
  const gbif = gbifIndiaLinks(sp.gbifKey, c);
  if (c.has('frc')) {
    const check = [...gbif.slice(0, 1), { href: INAT_INDIA(sp.name), text: 'iNaturalist: observations from India' }];
    out.push(sp.status === 2
      ? { text: `Held back from the India counts. Its only evidence from India is one kind of record, with 2 records or fewer. ${FAR} So a record may give the wrong species or the wrong country. Check the records from India: when someone confirms one, the species comes back.`, links: check }
      : { text: `Its records need a check, but it is still counted: a source gives it for India. Its records from India are few and of one kind, and ${FAR.charAt(0).toLowerCase()}${FAR.slice(1)}`, links: check });
  }
  if (sp.status === 0) {
    out.push({ text: c.has('nra') ? 'No open record is in the sources, and nobody has recorded it since it was described. Look for it where the description found it, and add what you find.'
      : 'No open record is in the sources. If you find it, add an observation, or publish the specimen records of your collection.',
    links: [...(c.has('nra') && sp.paper ? [{ href: sp.paper, text: 'The description' }] : []),
      { href: INAT_UPLOAD, text: 'Add an observation on iNaturalist' }, { href: GBIF_PUBLISH, text: 'Publish records on GBIF' }] });
  }
  if (sp.wait && sp.identify) {
    const first = sp.status === 2 ? ' It is not on the India list yet: a confirmed name adds it.' : '';
    out.push({ text: `${sp.wait.toLocaleString('en-IN')} ${sp.wait === 1 ? 'observation on iNaturalist waits for a name. If you know the group, identify it.' : 'observations on iNaturalist wait for a name. If you know the group, identify them.'}${first}`, links: [{ href: sp.identify, text: 'Identify on iNaturalist' }] });
  }
  if (c.has('lnc') || c.has('lco') || c.has('lfl') || c.has('lm')) {
    out.push({ text: `Some records from India have no exact location, so they are not on the map.${c.has('lfl') ? ' Some coordinates may be wrong: such a record may not be from India.' : ''} The publisher of each record can correct it on GBIF.`,
      links: gbif.length > 1 ? gbif.slice(1) : gbif });
  }
  if (c.has('nm')) out.push({ text: 'The name does not match the Catalogue of Life. A taxonomist can check the name.', links: [{ href: `https://www.catalogueoflife.org/data/search?q=${q}`, text: 'Search the Catalogue of Life' }] });
  const end = c.has('end') ? ' It is endemic to India, so records from India decide its assessment.' : '';
  if (!sp.iucn || sp.iucn === 'NE') out.push({ text: `The IUCN Red List has not assessed it.${end} Records with an exact place and date are the evidence for an assessment.`, links: [{ href: IUCN_PROCESS, text: 'How IUCN assesses a species' }] });
  else if (sp.iucn === 'DD') out.push({ text: `The IUCN Red List has too little data to give it a category.${end} More records from India help.`, links: [{ href: `https://www.iucnredlist.org/search?query=${q}`, text: 'IUCN Red List' }] });
  else if (sp.threatened) out.push({ text: 'It is threatened on the IUCN Red List. Send new records from India to the state forest department, and check its protection under the Wild Life (Protection) Act, 1972.', links: [{ href: `https://www.iucnredlist.org/search?query=${q}`, text: 'IUCN Red List' }] });
  return out;
}
