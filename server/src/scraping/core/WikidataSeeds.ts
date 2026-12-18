import { scraperFetch } from './httpCache/ScraperHttpCache.js';

// Seed websites for `boards -- find` from Wikidata (DISCOVERY_TERMS.WikidataQueryService, CC0): organisations of
// one kind in one country with an official website, most-linked first (Wikipedia sitelinks, a rough proxy for
// size). One SPARQL query through scraperFetch (HOST_PACING_RULES keeps queries 5 seconds apart); only names and
// websites are kept. Run it with
//   npm run boards -- seeds <kind> [--country US] [--limit 200]

const ENDPOINT = 'https://query.wikidata.org/sparql';

/** Kinds of employer for good, by Wikidata class (instances of the class or its subclasses). */
export const SEED_KINDS: Record<string, string> = {
  hospital: 'Q16917',
  university: 'Q3918',
  college: 'Q189004',
  'community-college': 'Q1336920',
  'school-district': 'Q15726209',
  nonprofit: 'Q163740',
};

/** Countries by ISO code. */
export const SEED_COUNTRIES: Record<string, string> = {
  US: 'Q30',
  GB: 'Q145',
  CA: 'Q16',
  AU: 'Q408',
  IE: 'Q27',
  NZ: 'Q664',
};

export interface Seed {
  website: string;
  name: string;
  sitelinks: number;
  /** "Ashland, Oregon": where it is (its "located in" and, in the US, its state), when asked for. */
  place?: string;
}

const US_STATE = 'Q35657';

export function seedQuery(kind: string, country: string, limit: number, withPlace = false): string {
  const kindId = SEED_KINDS[kind];
  const countryId = SEED_COUNTRIES[country];
  if (!kindId) throw new Error(`unknown kind ${kind} (${Object.keys(SEED_KINDS).join(', ')})`);
  if (!countryId) throw new Error(`unknown country ${country} (${Object.keys(SEED_COUNTRIES).join(', ')})`);
  // Closed or dissolved organisations (P576) are left out.
  const place = withPlace
    ? `\n  OPTIONAL { ?item wdt:P131 ?place. }${country === 'US' ? `\n  OPTIONAL { ?item wdt:P131+ ?state. ?state wdt:P31 wd:${US_STATE}. }` : ''}`
    : '';
  return `SELECT ?item ?itemLabel ?website ?links${withPlace ? ' ?placeLabel ?stateLabel' : ''} WHERE {
  ?item wdt:P31/wdt:P279* wd:${kindId}; wdt:P17 wd:${countryId}; wdt:P856 ?website; wikibase:sitelinks ?links.
  FILTER NOT EXISTS { ?item wdt:P576 ?ended }${place}
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
} ORDER BY DESC(?links) LIMIT ${Math.max(1, Math.floor(limit)) * 2}`;
}

interface Binding {
  item?: { value?: string };
  itemLabel?: { value?: string };
  website?: { value?: string };
  links?: { value?: string };
  placeLabel?: { value?: string };
  stateLabel?: { value?: string };
}

/** "Ashland, Oregon" from an item's place and state labels (a county or an unlabelled place is left out). */
function placeOf(row: Binding): string | undefined {
  const label = (value?: string) => (value && !/^Q\d+$/.test(value) ? value.trim() : '');
  const place = label(row.placeLabel?.value).replace(/\s+County$/i, '') === label(row.placeLabel?.value) ? label(row.placeLabel?.value) : '';
  const state = label(row.stateLabel?.value);
  const parts = [place, state].filter((part, index, all) => part && all.indexOf(part) === index);
  return parts.length ? parts.join(', ') : undefined;
}

/** One seed per website host (an organisation with several websites keeps its first), skipping unlabelled items. */
export function seedsFromResults(json: { results?: { bindings?: Binding[] } }, limit: number): Seed[] {
  const seen = new Set<string>();
  const seeds: Seed[] = [];
  for (const row of json.results?.bindings ?? []) {
    const website = row.website?.value?.trim();
    const name = row.itemLabel?.value?.trim();
    if (!website || !name || /^Q\d+$/.test(name)) continue;
    let host: string;
    try {
      host = new URL(website).hostname.replace(/^www\./, '').toLowerCase();
    } catch {
      continue;
    }
    const item = row.item?.value ?? host;
    if (seen.has(host) || seen.has(item)) continue;
    seen.add(host);
    seen.add(item);
    const place = placeOf(row);
    seeds.push({ website, name: name.replace(/\|/g, ' '), sitelinks: Number(row.links?.value ?? 0), ...(place ? { place } : {}) });
    if (seeds.length >= limit) break;
  }
  return seeds;
}

export async function wikidataSeeds(kind: string, country = 'US', limit = 200, withPlace = false): Promise<Seed[]> {
  const url = `${ENDPOINT}?${new URLSearchParams({ query: seedQuery(kind, country, limit, withPlace), format: 'json' })}`;
  const response = await scraperFetch(url, { headers: { Accept: 'application/sparql-results+json' } }, { quiet: true, cacheScope: new Date().toISOString().slice(0, 10) });
  if (!response.ok) throw new Error(`Wikidata: HTTP ${response.status}`);
  return seedsFromResults((await response.json()) as { results?: { bindings?: Binding[] } }, limit);
}
