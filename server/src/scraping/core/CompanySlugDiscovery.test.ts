import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { getDiscoveredBoardNames, getDiscoveredCompanySlugs } from './CompanySlugDiscovery.js';

describe('getDiscoveredCompanySlugs', () => {
  const original = process.env.ATS_DISCOVERY_SLUGS;
  afterEach(() => {
    if (original === undefined) delete process.env.ATS_DISCOVERY_SLUGS;
    else process.env.ATS_DISCOVERY_SLUGS = original;
  });

  it('takes the slug before a bar that names the employer', () => {
    process.env.ATS_DISCOVERY_SLUGS = 'jobs-mb2dental|MB2 Dental,careers-ovg.icims.com';
    const slugs = getDiscoveredCompanySlugs('no-such-platform-file');
    expect(slugs).toContain('jobs-mb2dental');
    expect(slugs).toContain('careers-ovg');
    expect(slugs.some((slug) => slug.includes('mb2-dental'))).toBe(false);
  });

  it('keeps Lever and Ashby board names exactly as written', () => {
    process.env.ATS_DISCOVERY_SLUGS = 'The-Battery-Network|The Battery Network,far.ai,Gray%20Swan';
    expect(getDiscoveredCompanySlugs('lever')).toEqual(expect.arrayContaining(['The-Battery-Network', 'far.ai']));
    // The scrapers encode names into URLs themselves, so an already-encoded one is left out.
    expect(getDiscoveredCompanySlugs('lever')).not.toContain('Gray%20Swan');
    expect(getDiscoveredCompanySlugs('ashby')).toContain('far.ai');
    // Other platforms' slugs are still normalised.
    expect(getDiscoveredCompanySlugs('greenhouse')).toContain('the-battery-network');
  });

  it("keeps Teamtailor's North America boards (slug.na) whole", () => {
    process.env.ATS_DISCOVERY_SLUGS = 'saluddigna.na,helpinghands';
    expect(getDiscoveredCompanySlugs('teamtailor')).toEqual(expect.arrayContaining(['saluddigna.na', 'helpinghands']));
    expect(getDiscoveredCompanySlugs('teamtailor')).not.toContain('saluddigna');
  });
});

describe('getDiscoveredBoardNames', () => {
  const original = process.env.ATS_DISCOVERY_DIR;
  let dir = '';
  afterEach(() => {
    if (original === undefined) delete process.env.ATS_DISCOVERY_DIR;
    else process.env.ATS_DISCOVERY_DIR = original;
    if (dir) rmSync(dir, { recursive: true, force: true });
  });

  it('names boards by their slug as the scraper reads it', () => {
    dir = mkdtempSync(path.join(os.tmpdir(), 'ats-discovery-'));
    process.env.ATS_DISCOVERY_DIR = dir;
    writeFileSync(path.join(dir, 'ashby.txt'), '# boards\nalpacahealth|Alpaca Health\nfar.ai|FAR.AI\nharvey\n');
    writeFileSync(path.join(dir, 'greenhouse.txt'), 'Ouihelp|Ouihelp SAS\nflexport\n');
    expect(getDiscoveredBoardNames('ashby')).toEqual(new Map([['alpacahealth', 'Alpaca Health'], ['far.ai', 'FAR.AI']]));
    // Greenhouse slugs are normalised, so the name is found under the lowercased slug.
    expect(getDiscoveredBoardNames('greenhouse').get('ouihelp')).toBe('Ouihelp SAS');
    expect(getDiscoveredBoardNames('lever').size).toBe(0);
  });
});
