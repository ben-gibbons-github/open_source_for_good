import { describe, expect, it } from 'vitest';

import { buildTagCloud, topTagCloudEntries } from './TagCloud.js';

const job = (name: string, description: string, type = 'Full-time') => ({ name, description, type }) as never;

describe('tag cloud', () => {
  it('leaves out employment types and function words of the corpus languages, folding accents', () => {
    const words = buildTagCloud([
      job('Pflegefachkraft (m/w/d)', 'Wir suchen für unser Team eine Pflegefachkraft und bieten Ihnen eine Stelle in Vollzeit.', 'Vollzeit'),
      job('Infirmière de nuit', "Nous recherchons une infirmière pour notre équipe dans le service des urgences."),
      job('Verpleegkundige', 'Wij zoeken een verpleegkundige voor het team van de afdeling.'),
      job('Sjuksköterska', 'Vi söker en sjuksköterska till vår avdelning och ditt team.'),
      job('Registered Nurse', 'Registered nurse for the emergency department, full time.'),
    ], 100).map((entry) => entry.word);

    expect(words).toEqual(expect.arrayContaining(['pflegefachkraft', 'infirmiere', 'verpleegkundige', 'sjukskoterska', 'nurse']));
    for (const filler of ['des', 'und', 'een', 'och', 'full', 'time', 'vollzeit', 'nous', 'quipe', 'equipe', 'wir', 'unser']) {
      expect(words).not.toContain(filler);
    }
  });

  it('filters stored clouds with the current stop words', () => {
    expect(topTagCloudEntries([{ word: 'nurse', count: 5 }, { word: 'des', count: 9 }, { word: 'engineer', count: 7 }], 2))
      .toEqual([{ word: 'engineer', count: 7 }, { word: 'nurse', count: 5 }]);
  });
});
