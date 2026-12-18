import { describe, expect, it } from 'vitest';
import { mapNysVacancy, nysEmployer, parseNysVacancyFields, parseNysVacancyTable } from './NysStateJobsAPI.js';

const table = `<table><thead><tr><th>Item&nbsp;#</th><th>Title</th><th>Grade</th><th>Posted</th><th>Deadline</th><th>Agency</th><th>County</th></tr></thead><tbody>
  <tr class="odd"> <td>226791</td> <td><a title="x" href="vacancyDetailsView.cfm?id=226791">Code Compliance Specialist 2, SG-23 &#x28;NY HELPS&#x29; - Vacancy ID&#x23; 226791</a></td>
    <td>23</td> <td>10&#x2f;09&#x2f;26</td> <td>10&#x2f;23&#x2f;26</td> <td>State, Department of </td> <td>Albany</td> </tr>
  <tr class="even"> <td>226800</td> <td><a href="vacancyDetailsView.cfm?id=226800">Direct Support Assistant</a></td>
    <td>NS</td> <td>10&#x2f;09&#x2f;26</td> <td>10&#x2f;28&#x2f;26</td> <td>People With Developmental Disabilities, Office for</td> <td>Broome</td> </tr>
</tbody></table>`;

const row = (label: string, value: string) => `<p class="row"><span class="leftCol"><a href="/assets/help/x.cfm" class="help"></a>${label}</span><span class="rightCol">${value}</span></p>\n`;
const page = [
  row('Agency', 'State, Department of '),
  row('Title', 'Code Compliance Specialist 2, SG-23 (NY HELPS) - Vacancy ID# 226791'),
  row('Occupational Category', 'Other Professional Careers'),
  row('Salary Grade', '23'),
  row('Salary Range', 'From $90582 to $114585 Annually'),
  row('Employment Type', 'Full-Time'),
  row('Telecommuting allowed?', 'Yes'),
  row('County', 'Albany'),
  row('City', 'Albany'),
  row('Duties Description', 'Review plans for <b>code compliance</b>.'),
  row('Minimum Qualifications', 'A bachelor&#39;s degree.'),
  row('Additional Comments', 'Equal opportunity employer.'),
  row('Name', 'A. Recruiter'),
  row('Telephone', '518-555-0100'),
  row('Email Address', 'recruiter@example.ny.gov'),
  row('City', 'Troy'),
  row('Notes on Applying', 'Email your resume to recruiter@example.ny.gov'),
].join('');

describe('StateJobsNY', () => {
  it('reads the vacancy table', () => {
    expect(parseNysVacancyTable(table)).toEqual([
      { id: '226791', title: 'Code Compliance Specialist 2, SG-23 (NY HELPS) - Vacancy ID# 226791', posted: '10/09/26', deadline: '10/23/26', agency: 'State, Department of', county: 'Albany' },
      { id: '226800', title: 'Direct Support Assistant', posted: '10/09/26', deadline: '10/28/26', agency: 'People With Developmental Disabilities, Office for', county: 'Broome' },
    ]);
  });

  it("keeps a field's first value: the job's city, not the contact's", () => {
    const fields = parseNysVacancyFields(page);
    expect(fields.get('City')).toBe('Albany');
    expect(fields.get('Salary Range')).toBe('From $90582 to $114585 Annually');
  });

  it('names agencies the way they name themselves', () => {
    expect(nysEmployer('Mental Health, Office of')).toEqual({ name: 'New York State Office of Mental Health', facility: undefined });
    expect(nysEmployer('People With Developmental Disabilities, Office for').name).toBe('New York State Office for People With Developmental Disabilities');
    expect(nysEmployer('Attorney General, Office of the').name).toBe('New York State Office of the Attorney General');
    expect(nysEmployer('Domestic Violence, Office for the Prevention of').name).toBe('New York State Office for the Prevention of Domestic Violence');
    expect(nysEmployer('Health, Department of - Veterans Home at Oxford')).toEqual({ name: 'New York State Department of Health', facility: 'Veterans Home at Oxford' });
    expect(nysEmployer('Taxation & Finance, State').name).toBe('New York State Department of Taxation and Finance');
    expect(nysEmployer('University at Buffalo').name).toBe('University at Buffalo');
    expect(nysEmployer('Thruway Authority').name).toBe('New York State Thruway Authority');
  });

  it('maps a vacancy with its pay, place and duties, and none of its contacts', () => {
    const [first] = parseNysVacancyTable(table);
    const job = mapNysVacancy(first, page, Date.parse('2026-10-10'));
    expect(job).toMatchObject({
      title: 'Code Compliance Specialist 2, SG-23 (NY HELPS)',
      company: 'New York State Department of State',
      location: 'Albany, NY, United States',
      remote: 'Hybrid',
      type: 'Full-time',
      sourceUrl: 'https://statejobs.ny.gov/public/vacancyDetailsView.cfm?id=226791',
      salaryMin: 90582,
      salaryMax: 114585,
      salaryPeriod: 'year',
    });
    expect(job?.posted).toBe('2026-10-09T00:00:00.000Z');
    expect(job?.description).toContain('code compliance');
    expect(job?.description).toContain("bachelor's degree");
    expect(job?.description).not.toMatch(/recruiter|518-555/i);
    expect(job?.meta).toContainEqual(['Salary grade', '23']);
  });

  it('falls back to the county when the city is "TBD"', () => {
    const [first] = parseNysVacancyTable(table);
    const job = mapNysVacancy(first, page.replace(row('City', 'Albany'), row('City', 'TBD')), Date.parse('2026-10-10'));
    expect(job?.location).toBe('Albany, NY, United States');
  });

  it('leaves out vacancies past their deadline', () => {
    const [first] = parseNysVacancyTable(table);
    expect(mapNysVacancy(first, page, Date.parse('2026-10-30'))).toBeNull();
  });
});
