import { describe, expect, it } from 'vitest';
import { CONTACT_PLACEHOLDER as X, stripContactDetails } from './ContactDetails.js';

describe('stripContactDetails', () => {
  it('replaces email addresses, plain and obfuscated', () => {
    expect(stripContactDetails('Send your CV to jane.doe@example.co.uk by Friday.')).toBe(`Send your CV to ${X} by Friday.`);
    expect(stripContactDetails('Kontakt: max.mustermann(at)firma.de')).toBe(`Kontakt: ${X}`);
    expect(stripContactDetails('Questions? hr [at] charity [dot] org')).toBe(`Questions? ${X}`);
  });

  it('replaces phone numbers in common national and international formats', () => {
    expect(stripContactDetails('Call Sarah on +44 20 7946 0958 today')).toBe(`Call Sarah on ${X} today`);
    expect(stripContactDetails('Questions: (555) 010-4477.')).toBe(`Questions: ${X}.`);
    expect(stripContactDetails('Telefon 030 1234567 oder Mail')).toBe(`Telefon ${X} oder Mail`);
    expect(stripContactDetails('連絡先 03-1234-5678')).toBe(`連絡先 ${X}`);
    expect(stripContactDetails('Tél. : 06 12 34 56 78')).toBe(`Tél. : ${X}`);
    expect(stripContactDetails('phone 555-0199 after 5pm')).toBe(`phone ${X} after 5pm`);
    // Toll-free with the country code, and a number whose line break was lost before the next word.
    expect(stripContactDetails('People First Service Center (1-866-663-4735). Not')).toBe(`People First Service Center (${X}). Not`);
    expect(stripContactDetails('contact: Phone: +1 (888) 680-5916Email: jobs')).toBe(`contact: Phone: ${X}Email: jobs`);
  });

  it('leaves pay, dates, years, times, postcodes and job ids alone', () => {
    const kept = [
      'Salary 45.000 - 55.000 EUR per year',
      '£30,000 - £35,000 plus benefits',
      'Closing date 2026-09-28, interviews 03/10/2026',
      'Experience 2019 - 2024 preferred',
      'Shifts 9:00-17:00, Monday to Friday',
      '10115 Berlin, Germany',
      'Job ID 2026-114922',
      'Reference: REQ-0012345',
      'https://careers.example.com/jobs/12345678',
    ];
    for (const text of kept) expect(stripContactDetails(text)).toBe(text);
  });

  it('keeps a call to apply by date even with a phone word nearby', () => {
    expect(stripContactDetails('Call for applications closes 28.09.2026')).toBe('Call for applications closes 28.09.2026');
  });
});
