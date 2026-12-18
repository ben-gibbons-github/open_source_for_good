import { describe, expect, it } from 'vitest'
import { remoteFromText } from './remoteFromText.js'

describe('a feed job is remote only when it says so (2026-10-19)', () => {
  it('takes a stated "no" over any other mention', () => {
    expect(remoteFromText('Porter', 'Schedule Full Time Located Remotely? N Position Type Non-Management', 'Sydney')).toBe('Unknown')
    expect(remoteFromText('Nurse', 'Remote: No. Our team works remotely on Fridays.', 'Austin, TX')).toBe('Unknown')
    expect(remoteFromText('Analyst', 'This is not a remote role.', 'Remote, US')).toBe('Unknown')
  })
  it('does not read other uses of "remote" as remote work', () => {
    expect(remoteFromText('Cardiac Nurse', 'Experience with remote patient monitoring preferred.', 'Boston, MA')).toBe('Unknown')
    expect(remoteFromText('GIS Analyst', 'Remote sensing and mapping.', 'Denver, CO')).toBe('Unknown')
  })
  it('keeps hybrid hybrid', () => {
    expect(remoteFromText('Accountant', 'This is a hybrid role, three days in the office.', 'Chicago, IL')).toBe('Hybrid')
    expect(remoteFromText('Accountant (Hybrid)', '', 'Chicago, IL')).toBe('Hybrid')
  })
  it('finds real remote jobs', () => {
    expect(remoteFromText('Remote Customer Service Rep', '', 'United States')).toBe('Remote')
    expect(remoteFromText('Writer', 'This is a fully remote position.', 'New York, NY')).toBe('Remote')
    expect(remoteFromText('Support', 'Located Remotely? Y', 'Sydney')).toBe('Remote')
    expect(remoteFromText('Engineer', '', 'Remote')).toBe('Remote')
  })
  it('says nothing when the job says nothing', () => {
    expect(remoteFromText('Cook', 'Join our kitchen team.', 'Portland, OR')).toBe('Unknown')
  })
})

describe('the forms ads state remote work in (2026-10-19 dry run)', () => {
  it('labels and place pairs', () => {
    for (const text of ['Location: Remote, United States', 'Work type: Remote', 'Location: India - Remote', 'Remote (within South Africa)', 'UK, Remote', 'Workstyle: Remote Eligible up to 20%', 'Build trading tools (Remote Possible)!', 'the full-time remote Product Director'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Remote')
  })
  it('remote days are hybrid', () => {
    for (const text of ['Jersey City ( 3 days onsite 2 days remote)', 'WFH 2 days a week', 'Richmond, Virginia (Partial Remote)', 'Workforce Classification: Hybrid'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Hybrid')
  })
  it('a perk line or a team description is not remote', () => {
    for (const text of ['Flexible hours and working from home', 'virtual recruiting and remote work', 'an additional remote office', 'No Remote- In-Office Position'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Unknown')
  })
})

describe('more stated forms (2026-10-19 second dry run)', () => {
  it('remote', () => {
    for (const text of ['Location - NYC, NY 100 % Remote.', 'Remote (with a meeting once a month in London)', 'Mechanicsburg, PA (Open to Remote)', 'Role can be based remotely', 'San Diego, CA - REMOTE - Must be located in PST', 'US (Remote — North America)'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Remote')
  })
  it('hybrid', () => {
    for (const text of ['Location: Swindon / Hybrid Salary', 'London-based | Hybrid | Up to 75k', 'Reigate, Surrey (hybrid) | 30,000'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Hybrid')
  })
  it('neither', () => {
    for (const text of ['UiPath Automation Cloud and hybrid/on-prem', 'expertise across Hybrid Cloud, AWS/Azure'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Unknown')
  })
})

describe('third dry run forms', () => {
  it('remote', () => {
    for (const text of ['Boomi Engineer UK Remote 50-55k', 'Location: Hartford CT or Remote', 'Technical Writer Washington, DC - Remote About Virtru', 'Blackbird Health is hiring a remote Provider Capacity Specialist', 'SAP Architect Remote with ad hoc travel'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Remote')
  })
  it('hybrid', () => {
    for (const text of ['Location: Albany, New York Position: Hybrid Duration', 'HR Advisor Location: Peterborough Reporting to: Head of HR Hybrid Help Shape', 'Irving, TX-Hybrid Duration'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Hybrid')
  })
  it('neither', () => {
    for (const text of ['Defined Benefit and Hybrid pension schemes', 'Android (native and hybrid) using React Native', 'Basic knowledge of Hybrid prompting technique', 'travel to remote locations', 'laptops, and remote endpoints'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Unknown')
  })
})

describe('fourth dry run forms', () => {
  it('remote', () => {
    for (const text of ['Anticipated Start Date July 6, 2026 Location Remote Type of Employment', 'Chattanooga, TN (work is remote)', 'Cloud Native Architect Remote, Germany', 'Specialist (Contract, Remote) A global team', 'Working Pattern: Predominantly remote', 'Location: Slough, Berkshire / Remote Project start'])
      expect(remoteFromText('Engineer', text, 'Austin, TX'), text).toBe('Remote')
  })
  it('hybrid, not "hybrid training"', () => {
    expect(remoteFromText('Engineer', 'Work Flexibility: Hybrid or Onsite', 'Irvine, CA')).toBe('Hybrid')
    expect(remoteFromText('Technician', 'access to hybrid training plus the MOT qualifications', 'Taunton')).toBe('Unknown')
    expect(remoteFromText('QA Analyst', 'Longmont, Colorado (On-Site Only – No Remote or Hybrid Option)', 'Longmont, CO')).toBe('Unknown')
  })
})
