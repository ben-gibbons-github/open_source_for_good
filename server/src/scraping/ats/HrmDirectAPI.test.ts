import { describe, expect, it } from 'vitest';
import { cellText, hrmDirectPagePlace, hrmDirectSiteName, mapHrmDirectRow, parseHrmDirectRows, parseHrmDirectSiteLine } from './HrmDirectAPI.js';

const PAGE = `<html><head><title>
		Careers At 3LS Inc	</title></head><body><div class="careersTitle">Careers At 3LS Inc</div>
<div class="reqResult"><table class="reqResultTable">
 <tr><td class="leftBorderReqhead">&nbsp;</td><td class="reqhead"><a href="?sort=da">Department</a></td></tr>
 <tr class="reqitem ReqRowClick ReqRowClick" data-req-id="3823349" data-custom-req-id="266" onClick='window.location="job-opening.php?req=3823349&req_loc=1484413&#job ";'>
<td class="leftBorder">&nbsp;</td><td id='departments0' class="departments reqitem ReqRowClick">3LS External</td>
<td id='posTitle0' class="posTitle reqitem ReqRowClick"><a href="job-opening.php?req=3823349&req_loc=1484413&&amp;#job">Human Resources Manager</td>
<td id='cities0' class="cities reqitem ReqRowClick">Goodlettsville</td>
<td id='state0' class="state reqitem ReqRowClick">TN</td>
<td class="rightBorder">&nbsp;</td></tr>
<tr class="reqitem1 ReqRowClick ReqRowClick" data-req-id="3802898" data-custom-req-id="36281" onClick='window.location="job-opening.php?req=3802898&req_loc=1453940&#job ";'>
<td class="leftBorder">&nbsp;</td><td id='posTitle1' class="posTitle reqitem1 ReqRowClick"><a href="job-opening.php?req=3802898&req_loc=1453940&&amp;#job">Hospice CNA (PRN) &amp; Aide</td>
<td id='offices1' class="offices reqitem1 ReqRowClick">Hospice - MI</td>
<td class="rightBorder">&nbsp;</td></tr>
</table></div></body></html>`;

describe('HRMDirect', () => {
  it('reads site lines', () => {
    expect(parseHrmDirectSiteLine('storypoint.hrmdirect.com|StoryPoint')).toEqual({ host: 'storypoint.hrmdirect.com', name: 'StoryPoint' });
    expect(parseHrmDirectSiteLine('storypoint.example.com|StoryPoint')).toBeNull();
  });

  it('reads the site name and the openings table', () => {
    expect(hrmDirectSiteName(PAGE)).toBe('3LS Inc');
    expect(hrmDirectSiteName('<div class="careersTitle">Career Opportunities with Now Optics</div>')).toBe('Now Optics');
    expect(hrmDirectSiteName('<div class="careersTitle">Careers @ American Family Care</div>')).toBe('American Family Care');
    expect(hrmDirectSiteName('<div class="careersTitle">Current Openings</div><p class="footer-copyright" align="right">&copy; 2026 Victory Millwork</p>')).toBe('Victory Millwork');
    expect(hrmDirectSiteName('<div class="careersTitle">Non-Providers Careers</div><p class="footer-copyright">&copy; 2026 </p>')).toBe('');
    expect(parseHrmDirectRows(PAGE)).toEqual([
      { req: '3823349', reqLoc: '1484413', title: 'Human Resources Manager', cells: { departments: '3LS External', cities: 'Goodlettsville', state: 'TN' } },
      { req: '3802898', reqLoc: '1453940', title: 'Hospice CNA (PRN) & Aide', cells: { offices: 'Hospice - MI' } },
    ]);
  });

  it('maps a row, the site list naming the employer, and falls back to the office for the place', () => {
    const [first, second] = parseHrmDirectRows(PAGE);
    expect(mapHrmDirectRow({ host: '3ls.hrmdirect.com', name: '' }, '3LS Inc', first)).toMatchObject({
      title: 'Human Resources Manager',
      company: '3LS Inc',
      location: 'Goodlettsville, TN',
      type: 'Full-time',
      sourceUrl: 'https://3ls.hrmdirect.com/employment/job-opening.php?req=3823349&req_loc=1484413',
      meta: [['department', '3LS External']],
    });
    expect(mapHrmDirectRow({ host: 'storypoint.hrmdirect.com', name: 'StoryPoint' }, 'x', second)).toMatchObject({
      company: 'StoryPoint',
      location: 'Hospice - MI',
      type: 'Part-time',
    });
  });

  it("reads a posting page's place", () => {
    const page = '<table class="viewFields"> <tr> <td class="viewFieldName" ><b>Department:</b></td> <td class="viewFieldValue">IAN Case Mgmt</td></tr> <tr> <td class="viewFieldName"><b>Location:</b></td> <td class="viewFieldValue">Nashville, TN<br></td></tr> </table>';
    expect(hrmDirectPagePlace(page)).toBe('Nashville, TN');
    expect(hrmDirectPagePlace('<html></html>')).toBe('');
  });

  it('mends characters the page encoding lost', () => {
    expect(cellText('Case Manager � Support')).toBe('Case Manager - Support');
    expect(cellText('don�t')).toBe("don't");
  });
});
