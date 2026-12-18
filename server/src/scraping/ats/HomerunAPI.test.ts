import { describe, expect, it } from 'vitest';
import { parseHomerunFeed, parseHomerunSiteLine } from './HomerunAPI.js';

const FEED = `<?xml version="1.0" encoding="UTF-8" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title type="text">Hotel Casa Amsterdam</title>
  <entry>
    <author><name>Hotel Casa Amsterdam</name></author>
    <title type="text">Senior Barista</title>
    <link rel="alternate" type="text/html" href="https://hotel-casa-amsterdam1.homerun.co/barista-2"></link>
    <id>job_HFrsOrIDhufIqPlcvKFc</id>
    <summary type="html"><![CDATA[Ben jij een koffieliefhebber …]]></summary>
    <description type="html"><![CDATA[<p><em>Ben jij een koffieliefhebber met een passie voor gastvrijheid?</em></p>]]></description>
    <department><name>Restaurant EAST &amp; Rooftop GAPP</name></department>
    <location><name>Amsterdam</name></location>
    <type><name>Part-time</name></type>
    <salary_indication>N/A</salary_indication>
    <updated>2026-09-25 14:28:18</updated>
  </entry>
  <entry>
    <title type="text">No link</title>
  </entry>
</feed>`;

describe('Homerun', () => {
  it('reads site lines', () => {
    expect(parseHomerunSiteLine('hotel-casa-amsterdam1|Hotel Casa Amsterdam')).toEqual({ slug: 'hotel-casa-amsterdam1', name: 'Hotel Casa Amsterdam' });
    expect(parseHomerunSiteLine('not a slug|X')).toBeNull();
  });

  it('reads a feed entry into a job, skipping entries without a link', () => {
    const jobs = parseHomerunFeed({ slug: 'hotel-casa-amsterdam1', name: '' }, FEED);
    expect(jobs).toHaveLength(1);
    expect(jobs[0]).toMatchObject({
      title: 'Senior Barista',
      company: 'Hotel Casa Amsterdam',
      location: 'Amsterdam',
      type: 'Part-time',
      sourceUrl: 'https://hotel-casa-amsterdam1.homerun.co/barista-2',
      posted: '2026-09-25T14:28:18.000Z',
      meta: [['department', 'Restaurant EAST & Rooftop GAPP']],
    });
    expect(jobs[0].description).toContain('koffieliefhebber');
  });
});
