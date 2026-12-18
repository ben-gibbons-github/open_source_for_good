import { describe, expect, it } from 'vitest';
import { employerQueryTerms, lowerWords, withFoldedWords, employerMatchExpression } from './searchText.js';

describe('lowerWords', () => {
  it('writes out tech names made of symbols', () => {
    expect(lowerWords('C++ and C# developer, .NET Core')).toEqual(['cplusplus', 'and', 'csharp', 'developer', 'dotnet', 'core']);
    expect(lowerWords('ASP.NET, F# (C++17)')).toEqual(['asp', 'dotnet', 'fsharp', 'cplusplus', '17']);
  });

  it('leaves look-alikes alone', () => {
    expect(lowerWords('abc++ music#1 example.net')).toEqual(['abc', 'music', '1', 'example', 'net']);
  });
});

describe('employerQueryTerms', () => {
  it('folds accents instead of dropping the letters', () => {
    expect(employerQueryTerms('Jönköpings kommun')).toEqual(['jonkopings', 'kommun'])
    expect(employerQueryTerms('  Århus  Universitet ')).toEqual(['arhus', 'universitet'])
    expect(employerQueryTerms('Straße & Co.')).toEqual(['strasse', 'co'])
    expect(employerQueryTerms('')).toEqual([])
    // punctuation separates words, as the names index's tokenizer does
    expect(employerQueryTerms('i-mens')).toEqual(['i', 'mens'])
    expect(employerQueryTerms('Gutenberg-Universität Mainz')).toEqual(['gutenberg', 'universitat', 'mainz'])
    expect(employerQueryTerms("Alzheimer's Association")).toEqual(['alzheimer', 's', 'association'])
  })
})

describe('names with letters that are not accented ones (ø, æ, ß)', () => {
  it('indexes the folded spelling beside the word', () => {
    expect(withFoldedWords('Østre Toten kommune')).toBe('Østre Toten kommune ostre');
    expect(withFoldedWords('Plain name')).toBe('Plain name');
  });
  it('looks for either spelling of a typed word', () => {
    expect(employerMatchExpression('Østre toten', 6)).toBe('(ostre* OR "østre"*) AND toten*');
    expect(employerMatchExpression('ostre', 6)).toBe('ostre*');
    expect(employerMatchExpression('Jönköpings kommun', 6)).toBe('jonkopings* AND kommun*');
  });
});
