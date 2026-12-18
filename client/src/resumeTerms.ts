const STOP_WORDS = new Set((
  'the and for with that this from have has had are was were will would can could should you your our their they them his her its not but all any '
  + 'into out over under more most other such than then also may per via etc using use used work working worked experience experienced years year months month '
  + 'team teams including include includes across within between while during new well based one two three first level high strong skills skill responsible '
  + 'responsibilities developed managed created built led lead senior junior company inc llc ltd resume curriculum vitae references available upon request '
  + 'email phone address linkedin github http https www com org net who what when where which how each both being been able make made help helped '
  + 'provide provided ensure ensured support supported various multiple across role roles position project projects'
).split(/\s+/));

const TOKEN_PATTERN = /[A-Za-z][A-Za-z0-9+#]*(?:[.-][A-Za-z0-9+#]+)*/g;

export interface ResumeTerm {
  term: string;
  count: number;
}

const isMeaningful = (token: string): boolean => token.length >= 3 && !STOP_WORDS.has(token.toLowerCase());

/**
 * Most frequent meaningful terms in a resume (single words plus repeated two-word phrases).
 * A lightweight client-side view of what the text contains, not the server's scoring model.
 */
export function extractTopTerms(resumeText: string, limit = 12): ResumeTerm[] {
  const counts = new Map<string, { term: string; count: number; weight: number }>();

  const bump = (key: string, display: string, weight: number) => {
    const entry = counts.get(key);
    if (entry) {
      entry.count += 1;
      // Prefer a capitalised spelling ("Kafka", "SQL") over an all-lowercase one.
      if (entry.term === entry.term.toLowerCase() && display !== display.toLowerCase()) {
        entry.term = display;
      }
    } else {
      counts.set(key, { term: display, count: 1, weight });
    }
  };

  for (const segment of String(resumeText ?? '').split(/[\n\r.;,•|·()]+/)) {
    const tokens = segment.match(TOKEN_PATTERN) ?? [];
    for (let index = 0; index < tokens.length; index += 1) {
      const token = tokens[index];
      if (!isMeaningful(token)) {
        continue;
      }
      bump(token.toLowerCase(), token, 1);
      const next = tokens[index + 1];
      if (next && isMeaningful(next)) {
        bump(`${token.toLowerCase()} ${next.toLowerCase()}`, `${token} ${next}`, 1.5);
      }
    }
  }

  const ranked = Array.from(counts.entries())
    .filter(([key, entry]) => entry.count >= (key.includes(' ') ? 2 : 1))
    .sort((a, b) => (b[1].count * b[1].weight) - (a[1].count * a[1].weight) || a[0].localeCompare(b[0]));

  const selected: Array<{ key: string; term: string; count: number }> = [];
  for (const [key, entry] of ranked) {
    // Skip a single word already covered by a chosen phrase with a similar count.
    const coveredByPhrase = !key.includes(' ')
      && selected.some((chosen) => chosen.key.includes(' ') && chosen.key.split(' ').includes(key) && chosen.count >= entry.count * 0.8);
    if (coveredByPhrase) {
      continue;
    }
    selected.push({ key, term: entry.term, count: entry.count });
    if (selected.length >= limit) {
      break;
    }
  }

  const titleCase = (text: string) => text.replace(/\b[a-z]/g, (letter) => letter.toUpperCase())
  return selected.map(({ term, count }) => ({
    // Show all-lowercase terms in title case; keep resume spellings such as "SQL" or "Kafka" untouched.
    term: term === term.toLowerCase() ? titleCase(term) : term,
    count,
  }));
}
