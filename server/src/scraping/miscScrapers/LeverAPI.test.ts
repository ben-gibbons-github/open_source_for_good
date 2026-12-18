import { describe, expect, it } from 'vitest';
import { leverBoardHost, leverBoardNames } from './LeverAPI.js';

describe('Lever board names', () => {
  it('reads employer names from board|name lines, keeping the board name as written', () => {
    const names = leverBoardNames(['# comment|x', 'zerohomes|Zero Homes', 'The-Battery-Network|The Battery Network', 'aifund']);
    expect(names.get('zerohomes')).toBe('Zero Homes');
    expect(names.get('The-Battery-Network')).toBe('The Battery Network');
    expect(names.has('aifund')).toBe(false);
    expect(names.size).toBe(2);
  });
});

describe('Lever regions', () => {
  it('reads eu: boards from the EU API and links them on jobs.eu.lever.co', () => {
    expect(leverBoardHost('eu:ivcevidensia')).toEqual({ slug: 'ivcevidensia', api: 'https://api.eu.lever.co', jobs: 'https://jobs.eu.lever.co' });
    expect(leverBoardHost('palantir')).toEqual({ slug: 'palantir', api: 'https://api.lever.co', jobs: 'https://jobs.lever.co' });
    expect(leverBoardNames(['eu:seb|SEB']).get('eu:seb')).toBe('SEB');
  });
});
