// Regional fallback for the pay estimate of a country that has no figures of its own (2026-11-25): its neighbours in
// the United Nations' geographic subregions, then its continent, then every country that has figures. Country names are
// lower case, as the job's country is named (locationParts.detectJobCountry); only countries with ILOSTAT-based figures
// are used as peers (SalaryEstimator.worldCountryNames).

const SUBREGIONS: string[][] = [
  // Europe
  ['kosovo', 'albania', 'bosnia and herzegovina', 'north macedonia', 'macedonia', 'serbia', 'montenegro', 'croatia', 'slovenia', 'greece', 'bulgaria', 'romania'],
  ['moldova', 'ukraine', 'belarus', 'russia', 'poland', 'czechia', 'czech republic', 'slovakia', 'hungary', 'romania', 'bulgaria'],
  ['estonia', 'latvia', 'lithuania', 'finland', 'sweden', 'norway', 'denmark', 'iceland', 'ireland', 'united kingdom'],
  ['portugal', 'spain', 'italy', 'malta', 'andorra', 'san marino', 'gibraltar', 'cyprus', 'greece'],
  ['germany', 'france', 'austria', 'belgium', 'netherlands', 'luxembourg', 'switzerland', 'liechtenstein', 'monaco'],
  // Caucasus, Central and Western Asia
  ['georgia', 'armenia', 'azerbaijan', 'turkey', 'turkiye', 'türkiye'],
  ['kazakhstan', 'kyrgyzstan', 'tajikistan', 'turkmenistan', 'uzbekistan', 'mongolia', 'azerbaijan'],
  ['jordan', 'lebanon', 'syria', 'iraq', 'israel', 'palestine', 'egypt', 'saudi arabia', 'qatar', 'kuwait', 'bahrain', 'oman', 'united arab emirates', 'yemen'],
  // Asia
  ['india', 'pakistan', 'bangladesh', 'sri lanka', 'nepal', 'bhutan', 'maldives', 'afghanistan', 'iran'],
  ['thailand', 'vietnam', 'viet nam', 'cambodia', 'laos', 'myanmar', 'malaysia', 'singapore', 'indonesia', 'philippines', 'brunei', 'timor-leste', 'east timor'],
  ['china', 'japan', 'south korea', 'north korea', 'taiwan', 'hong kong', 'macau', 'mongolia'],
  // Africa
  ['gabon', 'angola', 'cameroon', 'chad', 'central african republic', 'congo', 'democratic republic of the congo', 'equatorial guinea', 'sao tome and principe'],
  ['malawi', 'tanzania', 'kenya', 'uganda', 'rwanda', 'burundi', 'zambia', 'zimbabwe', 'mozambique', 'madagascar', 'mauritius', 'ethiopia', 'somalia', 'south sudan', 'djibouti', 'eritrea', 'comoros', 'seychelles'],
  ['south africa', 'botswana', 'namibia', 'eswatini', 'swaziland', 'lesotho'],
  ['nigeria', 'ghana', 'ivory coast', "côte d'ivoire", 'senegal', 'mali', 'burkina faso', 'niger', 'guinea', 'guinea-bissau', 'sierra leone', 'liberia', 'togo', 'benin', 'gambia', 'mauritania', 'cape verde', 'cabo verde'],
  ['egypt', 'libya', 'tunisia', 'algeria', 'morocco', 'sudan', 'western sahara'],
  // Americas
  ['mexico', 'guatemala', 'belize', 'honduras', 'el salvador', 'nicaragua', 'costa rica', 'panama'],
  ['dominican republic', 'cuba', 'haiti', 'jamaica', 'bahamas', 'barbados', 'trinidad and tobago', 'puerto rico', 'saint lucia', 'grenada', 'antigua and barbuda', 'saint kitts and nevis', 'saint vincent and the grenadines', 'dominica'],
  ['colombia', 'venezuela', 'ecuador', 'peru', 'bolivia', 'brazil', 'chile', 'argentina', 'uruguay', 'paraguay', 'guyana', 'suriname'],
  ['canada', 'united states', 'greenland', 'bermuda'],
  // Oceania
  ['australia', 'new zealand', 'papua new guinea', 'fiji', 'samoa', 'tonga', 'vanuatu', 'solomon islands', 'new caledonia', 'french polynesia', 'guam'],
]

const CONTINENTS: string[][] = [
  SUBREGIONS.slice(0, 5).flat(),
  SUBREGIONS.slice(5, 11).flat(),
  SUBREGIONS.slice(11, 16).flat(),
  SUBREGIONS.slice(16, 20).flat(),
  SUBREGIONS.slice(20).flat(),
]

/** The candidate peer groups for a country, nearest first: its subregions, its continents, then (the caller's) everyone. */
export function peerGroups(country: string | null): string[][] {
  const name = String(country ?? '').trim().toLowerCase()
  if (!name) return []
  const sub = SUBREGIONS.filter((group) => group.includes(name)).map((group) => group.filter((member) => member !== name))
  const continent = CONTINENTS.filter((group) => group.includes(name)).map((group) => group.filter((member) => member !== name))
  return [...sub, ...continent]
}

// Rough US dollars per unit for the currencies of the countries with figures that the salary parser's table lacks
// (that table is the parser's and is not widened here: it would change which posted pay it accepts).
export const EXTRA_USD_PER_UNIT: Record<string, number> = {
  AOA: 0.0011, ALL: 0.0105, AZN: 0.59, BDT: 0.0082, BSD: 1, BAM: 0.56, BOB: 0.145, XOF: 0.00178, CRC: 0.00198, DOP: 0.0165,
  GHS: 0.085, GTQ: 0.13, HNL: 0.039, JOD: 1.41, KHR: 0.00025, LKR: 0.0033, MDL: 0.057, MUR: 0.022, PKR: 0.0036, PYG: 0.00013,
  QAR: 0.275, RWF: 0.0007, TZS: 0.00038, UAH: 0.024, UYU: 0.025, UZS: 0.000078,
}
