import { describe, expect, it } from 'vitest';
import { mapAppliTrackPosting, parseAppliTrackOutput, parseAppliTrackSiteLine } from './AppliTrackAPI.js';

// The shape of Output.asp?all=1: HTML inside document.write strings, quotes escaped, a posting split across calls.
const script = [
  "document.write('<div id=\\'AppliTrackListContent\\'><ul class=\\'postingsList\\' id=\\'p1534_\\'><table class=\\'title\\'><tr><td id=\\'wrapword\\' style=\\'width: 950px;\\'>Brain Bowl Advisor; Ashland High School</td><td> JobID: 1534 </td></tr></table>",
  "<div><li><span class=\\'label\\'>Position Type:</span><br/>&nbsp;&nbsp;<span class=\\'normal\\'>Athletics &amp; Activities</span><br/><br/></li>",
  "<li><span class=\"label\" >Date Posted:</span><br/>&nbsp;&nbsp;<span class=\"normal\">9/9/2026</span><br/><br/></li>",
  "<li><span class=\"label\" >Location:</span><br/>&nbsp;&nbsp;<span class=\"normal\">Ashland High School</span><br/><br/></li>');",
  " document.write('<span id=\\'DescriptionText1534_\\' style=\\'display:none;\\'><p>Salary: $1,200 stipend</p></span></div></ul>",
  "<ul class=\\'postingsList\\' id=\\'p1529_\\'><table><tr><td id=\\'wrapword\\'>Substitute Teacher</td></tr></table><div><li><span class=\"label\" >Date Posted:</span><br/><span class=\"normal\">9/2/2026</span></li></div></ul>');",
].join('');

describe('AppliTrack', () => {
  it('reads every posting from the district\'s script, across document.write calls', () => {
    const postings = parseAppliTrackOutput(script);
    expect(postings.map((posting) => [posting.id, posting.title])).toEqual([['1534', 'Brain Bowl Advisor; Ashland High School'], ['1529', 'Substitute Teacher']]);
    expect(postings[0].fields).toEqual({ 'position type': 'Athletics & Activities', 'date posted': '9/9/2026', location: 'Ashland High School' });
    expect(postings[0].description).toContain('Salary: $1,200 stipend');
  });

  it('maps a posting to its page on the district\'s site, in the district\'s place', () => {
    const [advisor, substitute] = parseAppliTrackOutput(script);
    const site = { district: 'ashland5', name: 'Ashland School District', place: 'Ashland, Oregon' };
    const job = mapAppliTrackPosting(site, advisor);
    expect([job.company, job.location, job.posted, job.type, job.sourceUrl]).toEqual(['Ashland School District', 'Ashland, Oregon, US', '2026-09-09T00:00:00.000Z', 'Full-time',
      'https://www.applitrack.com/ashland5/onlineapp/default.aspx?AppliTrackJobId=1534&AppliTrackLayoutMode=detail&AppliTrackViewPosting=1']);
    expect(job.meta).toContainEqual(['facility', 'Ashland High School']);
    expect(mapAppliTrackPosting(site, substitute).type).toBe('Temporary');
  });

  it('files a consortium\'s postings under their member districts and leaves repeats of a district\'s own site to it', () => {
    const consortium = [
      "document.write('<ul class=\\'postingsList\\' id=\\'p37037_40213\\'><table><tr><td id=\\'wrapword\\'>Science Teacher</td>",
      "<td><input type=\\'button\\' onclick=\"applyFor(\\'37037\\',\\'High School\\',\\'Science\\')\" /></td></tr></table>",
      "<div><li><span class=\"label\" >Date Posted:</span>&nbsp;&nbsp;<span class=\"normal\">9/2/2026</span></li>",
      "<li><span class=\\'label\\'>District:</span>&nbsp&nbsp;<span class=\\'normal\\'><a href=\\'http://www.cs.example/\\'>Charter School of Wilmington</a></span></li>",
      "<span id=\\'DescriptionText37037_40213\\' style=\\'display:none;\\'><p>Teach chemistry.</p></span></div></ul>",
      "<ul class=\\'postingsList\\' id=\\'p17145_61\\'><table><tr><td id=\\'wrapword\\'>Interim Principal</td>",
      "<td><input type=\\'button\\' onclick=\"applyForOutsideDistrict(\\'D308\\',\\'17145\\')\" /></td></tr></table>",
      "<div><li><span class=\\'label\\'>District:</span>&nbsp;<span class=\\'normal\\'>Oswego CUSD 308</span></li></div></ul>');",
    ].join('');
    const [member, repeat] = parseAppliTrackOutput(consortium);
    expect([member.id, member.district, member.outsideDistrict, member.description]).toEqual(['37037_40213', 'Charter School of Wilmington', undefined, 'Teach chemistry.']);
    expect([repeat.id, repeat.outsideDistrict]).toEqual(['17145_61', 'D308']);
    const job = mapAppliTrackPosting({ district: 'joindelawareschools', name: 'Join Delaware Schools Consortium', place: 'Dover, Delaware' }, member);
    expect([job.company, job.location, job.sourceUrl]).toEqual(['Charter School of Wilmington', 'Dover, Delaware, US',
      'https://www.applitrack.com/joindelawareschools/onlineapp/default.aspx?AppliTrackJobId=37037_40213&AppliTrackLayoutMode=detail&AppliTrackViewPosting=1']);
    // West Virginia's statewide site names county school systems in a County field.
    const county = "<ul class='postingsList' id='p70607_47328'><table><tr><td id='wrapword'>Teacher</td></tr></table><div><li><span class='label'>County:</span>&nbsp;<span class='normal'>Berkeley County Schools</span></li></div></ul>";
    expect(parseAppliTrackOutput(county)[0].district).toBe('Berkeley County Schools');
    // A district's own site has no member districts: its name stands whatever a District field says.
    expect(parseAppliTrackOutput(script)[0].district).toBeUndefined();
  });

  it('reads district|name|place lines', () => {
    expect(parseAppliTrackSiteLine('Ashland5|Ashland School District|Ashland, Oregon')).toEqual({ district: 'ashland5', name: 'Ashland School District', place: 'Ashland, Oregon' });
    expect(parseAppliTrackSiteLine('ashland5')).toBeNull();
  });
});
