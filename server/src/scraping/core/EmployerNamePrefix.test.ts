import { describe, expect, it } from 'vitest'
import { cleanedEmployerName, withCleanedEmployerName } from './EmployerNamePrefix.js'
import type { ScrapedJob } from './ScrapedJob.js'

describe('board artefacts before employer names', () => {
  it("cuts the feeds' Workday entity numbers that no real name has", () => {
    expect(cleanedEmployerName('JoobleV2', '0000050176 RBC Capital Markets, LLC')).toBe('RBC Capital Markets, LLC')
    expect(cleanedEmployerName('Jooble', '001 University of Rochester')).toBe('University of Rochester')
    expect(cleanedEmployerName('Jooble', '50018 Heidelberg Materials US Cement LLC')).toBe('Heidelberg Materials US Cement LLC')
    expect(cleanedEmployerName('JoobleV2', '34259 - Blitt and Gaines PC')).toBe('Blitt and Gaines PC')
    expect(cleanedEmployerName('Jooble', '6014-Janssen Biotech, Inc. Legal Entity')).toBe('Janssen Biotech, Inc.')
    expect(cleanedEmployerName('Adzuna', '0451 Villeroy & Boch Thailand')).toBe('Villeroy & Boch Thailand')
  })

  it('keeps numbers that are part of a name, and Canadian numbered companies', () => {
    for (const name of ['24 Hour Fitness', '1872 Consulting', '2020 Companies', '7-Eleven', '84 Lumber', '10X Genomics', '1-800-GOT-JUNK?',
      '0722767 B.C. Ltd.', '10059686 Manitoba Ltd.', '1004 Lehigh Valley Hospital']) {
      expect(cleanedEmployerName('JoobleV2', name)).toBe(name)
    }
    // Other sources keep a leading zero: a Swedish name with Stockholm's area code, a Dutch venue.
    expect(cleanedEmployerName('Platsbanken', '08 Construct Totalentreprenad AB')).toBe('08 Construct Totalentreprenad AB')
    expect(cleanedEmployerName('Homerun', '013 Poppodium')).toBe('013 Poppodium')
  })

  it("cuts Adzuna's '. ', Paylocity's company number, Himalayas' UEN and Personio's sort number", () => {
    expect(cleanedEmployerName('Adzuna', '. Suffolk County Council')).toBe('Suffolk County Council')
    expect(cleanedEmployerName('Adzuna', '. Apple  Limited')).toBe('Apple Limited')
    expect(cleanedEmployerName('Paylocity', "165673 - Kids' Food Basket")).toBe("Kids' Food Basket")
    expect(cleanedEmployerName('Paylocity', '332098 Cumberland River Behavioral Health')).toBe('Cumberland River Behavioral Health')
    expect(cleanedEmployerName('Paylocity', '13 Prime Steak')).toBe('13 Prime Steak')
    expect(cleanedEmployerName('Himalayas', '200510503Z Thermo Fisher Scientific Pte. Ltd.')).toBe('Thermo Fisher Scientific Pte. Ltd.')
    expect(cleanedEmployerName('Himalayas', '10000 Solutions LLC')).toBe('10000 Solutions LLC')
    expect(cleanedEmployerName('Personio', '01 Prinzing Elektrotechnik GmbH')).toBe('Prinzing Elektrotechnik GmbH')
    expect(cleanedEmployerName('Personio', '1. FC Köln GmbH & Co. KGaA')).toBe('1. FC Köln GmbH & Co. KGaA')
  })

  it('drops zero-width characters and quotes around the whole name, from any source', () => {
    expect(cleanedEmployerName('Greenhouse', '‎ConnectWise')).toBe('ConnectWise')
    expect(cleanedEmployerName('JoobleV2', "Bojangles'​ Restaurants, Inc.")).toBe("Bojangles' Restaurants, Inc.")
    expect(cleanedEmployerName('EURES', '"POCZTA POLSKA SPÓŁKA AKCYJNA"')).toBe('POCZTA POLSKA SPÓŁKA AKCYJNA')
    expect(cleanedEmployerName('EURES', '"FIRMA MADARA 89" SIA')).toBe('"FIRMA MADARA 89" SIA')
    expect(cleanedEmployerName('EURES', "'t Soetekint - De Levensboom vzw")).toBe("'t Soetekint - De Levensboom vzw")
  })

  it('returns the same job when there is nothing to clean', () => {
    const job = { name: 'Nurse', company_name: 'Elliot Health System' } as ScrapedJob
    expect(withCleanedEmployerName('Jooble', job)).toBe(job)
    expect(withCleanedEmployerName('Jooble', { ...job, company_name: '001 Elliot Health System' }).company_name).toBe('Elliot Health System')
  })
})
