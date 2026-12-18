// Careerjet's markets (locale codes), one locale per country: some countries answer under two
// locales with the same postings (fr_BE/nl_BE, de_CH/fr_CH, en_CA/fr_CA, en_HK/zh_HK, en_AE/ar_AE).
// Counts are what each listed in September 2026.

export interface CareerjetMarket {
  country: string;
  /** Listed postings, for ordering and planning. */
  size: number;
}

export const CAREERJET_MARKETS: Record<string, CareerjetMarket> = {
  ja_JP: { country: 'Japan', size: 5_679_000 },
  en_US: { country: 'United States', size: 2_493_000 },
  de_DE: { country: 'Germany', size: 739_000 },
  fr_FR: { country: 'France', size: 477_000 },
  pt_BR: { country: 'Brazil', size: 361_000 },
  en_GB: { country: 'United Kingdom', size: 303_000 },
  es_PE: { country: 'Peru', size: 176_000 },
  it_IT: { country: 'Italy', size: 175_000 },
  es_MX: { country: 'Mexico', size: 159_000 },
  es_CO: { country: 'Colombia', size: 142_000 },
  pl_PL: { country: 'Poland', size: 133_000 },
  es_CL: { country: 'Chile', size: 128_000 },
  en_IN: { country: 'India', size: 117_000 },
  en_CA: { country: 'Canada', size: 117_000 },
  es_AR: { country: 'Argentina', size: 100_000 },
  fr_BE: { country: 'Belgium', size: 90_000 },
  nl_NL: { country: 'Netherlands', size: 88_000 },
  de_CH: { country: 'Switzerland', size: 83_000 },
  th_TH: { country: 'Thailand', size: 80_000 },
  cs_CZ: { country: 'Czechia', size: 77_000 },
  en_PH: { country: 'Philippines', size: 69_000 },
  en_AU: { country: 'Australia', size: 60_000 },
  sv_SE: { country: 'Sweden', size: 60_000 },
  es_ES: { country: 'Spain', size: 58_000 },
  en_ZA: { country: 'South Africa', size: 58_000 },
  pt_PT: { country: 'Portugal', size: 40_000 },
  zh_CN: { country: 'China', size: 39_000 },
  el_GR: { country: 'Greece', size: 38_000 },
  tr_TR: { country: 'Türkiye', size: 31_000 },
  de_AT: { country: 'Austria', size: 28_000 },
  en_AE: { country: 'United Arab Emirates', size: 25_000 },
  fi_FI: { country: 'Finland', size: 25_000 },
  no_NO: { country: 'Norway', size: 24_000 },
  en_MY: { country: 'Malaysia', size: 22_000 },
  en_HK: { country: 'Hong Kong', size: 22_000 },
  zh_TW: { country: 'Taiwan', size: 22_000 },
  en_IE: { country: 'Ireland', size: 20_000 },
  da_DK: { country: 'Denmark', size: 19_000 },
  hu_HU: { country: 'Hungary', size: 18_000 },
  ro_RO: { country: 'Romania', size: 15_000 },
  id_ID: { country: 'Indonesia', size: 15_000 },
  en_NZ: { country: 'New Zealand', size: 12_000 },
  en_SA: { country: 'Saudi Arabia', size: 13_000 },
  en_SG: { country: 'Singapore', size: 10_000 },
  vi_VN: { country: 'Vietnam', size: 10_000 },
  // Off by default (add it to CAREERJET_LOCALES to include it): the owner's call.
  ru_RU: { country: 'Russia', size: 661_000 },
};

export const DEFAULT_CAREERJET_LOCALES = Object.keys(CAREERJET_MARKETS).filter((locale) => locale !== 'ru_RU');

export const US_STATES = [
  'Alabama', 'Alaska', 'Arizona', 'Arkansas', 'California', 'Colorado', 'Connecticut', 'Delaware', 'District of Columbia', 'Florida',
  'Georgia', 'Hawaii', 'Idaho', 'Illinois', 'Indiana', 'Iowa', 'Kansas', 'Kentucky', 'Louisiana', 'Maine', 'Maryland', 'Massachusetts',
  'Michigan', 'Minnesota', 'Mississippi', 'Missouri', 'Montana', 'Nebraska', 'Nevada', 'New Hampshire', 'New Jersey', 'New Mexico',
  'New York', 'North Carolina', 'North Dakota', 'Ohio', 'Oklahoma', 'Oregon', 'Pennsylvania', 'Rhode Island', 'South Carolina',
  'South Dakota', 'Tennessee', 'Texas', 'Utah', 'Vermont', 'Virginia', 'Washington', 'West Virginia', 'Wisconsin', 'Wyoming',
];

/**
 * Regions to split the big markets by (Careerjet matches `location` against each posting's place).
 * Smaller markets use regions learned from their own postings instead (see CareerjetAPI).
 */
export const CAREERJET_REGIONS: Record<string, string[]> = {
  en_US: US_STATES,
  ja_JP: [
    '北海道', '青森県', '岩手県', '宮城県', '秋田県', '山形県', '福島県', '茨城県', '栃木県', '群馬県', '埼玉県', '千葉県', '東京都', '神奈川県',
    '新潟県', '富山県', '石川県', '福井県', '山梨県', '長野県', '岐阜県', '静岡県', '愛知県', '三重県', '滋賀県', '京都府', '大阪府', '兵庫県',
    '奈良県', '和歌山県', '鳥取県', '島根県', '岡山県', '広島県', '山口県', '徳島県', '香川県', '愛媛県', '高知県', '福岡県', '佐賀県', '長崎県',
    '熊本県', '大分県', '宮崎県', '鹿児島県', '沖縄県',
  ],
  fr_FR: [
    'Ain', 'Aisne', 'Allier', 'Alpes-de-Haute-Provence', 'Hautes-Alpes', 'Alpes-Maritimes', 'Ardèche', 'Ardennes', 'Ariège', 'Aube', 'Aude',
    'Aveyron', 'Bouches-du-Rhône', 'Calvados', 'Cantal', 'Charente', 'Charente-Maritime', 'Cher', 'Corrèze', 'Corse-du-Sud', 'Haute-Corse',
    "Côte-d'Or", "Côtes-d'Armor", 'Creuse', 'Dordogne', 'Doubs', 'Drôme', 'Eure', 'Eure-et-Loir', 'Finistère', 'Gard', 'Haute-Garonne', 'Gers',
    'Gironde', 'Hérault', 'Ille-et-Vilaine', 'Indre', 'Indre-et-Loire', 'Isère', 'Jura', 'Landes', 'Loir-et-Cher', 'Loire', 'Haute-Loire',
    'Loire-Atlantique', 'Loiret', 'Lot', 'Lot-et-Garonne', 'Lozère', 'Maine-et-Loire', 'Manche', 'Marne', 'Haute-Marne', 'Mayenne',
    'Meurthe-et-Moselle', 'Meuse', 'Morbihan', 'Moselle', 'Nièvre', 'Nord', 'Oise', 'Orne', 'Pas-de-Calais', 'Puy-de-Dôme',
    'Pyrénées-Atlantiques', 'Hautes-Pyrénées', 'Pyrénées-Orientales', 'Bas-Rhin', 'Haut-Rhin', 'Rhône', 'Haute-Saône', 'Saône-et-Loire',
    'Sarthe', 'Savoie', 'Haute-Savoie', 'Paris', 'Seine-Maritime', 'Seine-et-Marne', 'Yvelines', 'Deux-Sèvres', 'Somme', 'Tarn',
    'Tarn-et-Garonne', 'Var', 'Vaucluse', 'Vendée', 'Vienne', 'Haute-Vienne', 'Vosges', 'Yonne', 'Territoire de Belfort', 'Essonne',
    'Hauts-de-Seine', 'Seine-Saint-Denis', 'Val-de-Marne', "Val-d'Oise", 'Guadeloupe', 'Martinique', 'Guyane', 'La Réunion', 'Mayotte',
  ],
  de_DE: [
    'Baden-Württemberg', 'Bayern', 'Berlin', 'Brandenburg', 'Bremen', 'Hamburg', 'Hessen', 'Mecklenburg-Vorpommern', 'Niedersachsen',
    'Nordrhein-Westfalen', 'Rheinland-Pfalz', 'Saarland', 'Sachsen', 'Sachsen-Anhalt', 'Schleswig-Holstein', 'Thüringen',
  ],
  pt_BR: [
    'Acre', 'Alagoas', 'Amapá', 'Amazonas', 'Bahia', 'Ceará', 'Distrito Federal', 'Espírito Santo', 'Goiás', 'Maranhão', 'Mato Grosso',
    'Mato Grosso do Sul', 'Minas Gerais', 'Pará', 'Paraíba', 'Paraná', 'Pernambuco', 'Piauí', 'Rio de Janeiro', 'Rio Grande do Norte',
    'Rio Grande do Sul', 'Rondônia', 'Roraima', 'Santa Catarina', 'São Paulo', 'Sergipe', 'Tocantins',
  ],
  it_IT: [
    'Abruzzo', 'Basilicata', 'Calabria', 'Campania', 'Emilia-Romagna', 'Friuli-Venezia Giulia', 'Lazio', 'Liguria', 'Lombardia', 'Marche',
    'Molise', 'Piemonte', 'Puglia', 'Sardegna', 'Sicilia', 'Toscana', 'Trentino-Alto Adige', 'Umbria', "Valle d'Aosta", 'Veneto',
  ],
  es_MX: [
    'Aguascalientes', 'Baja California', 'Baja California Sur', 'Campeche', 'Chiapas', 'Chihuahua', 'Ciudad de México', 'Coahuila', 'Colima',
    'Durango', 'Estado de México', 'Guanajuato', 'Guerrero', 'Hidalgo', 'Jalisco', 'Michoacán', 'Morelos', 'Nayarit', 'Nuevo León', 'Oaxaca',
    'Puebla', 'Querétaro', 'Quintana Roo', 'San Luis Potosí', 'Sinaloa', 'Sonora', 'Tabasco', 'Tamaulipas', 'Tlaxcala', 'Veracruz', 'Yucatán',
    'Zacatecas',
  ],
  es_ES: [
    'Andalucía', 'Aragón', 'Asturias', 'Islas Baleares', 'Canarias', 'Cantabria', 'Castilla y León', 'Castilla-La Mancha', 'Cataluña',
    'Comunidad Valenciana', 'Extremadura', 'Galicia', 'Madrid', 'Murcia', 'Navarra', 'País Vasco', 'La Rioja',
  ],
  nl_NL: [
    'Drenthe', 'Flevoland', 'Friesland', 'Gelderland', 'Groningen', 'Limburg', 'Noord-Brabant', 'Noord-Holland', 'Overijssel', 'Utrecht',
    'Zeeland', 'Zuid-Holland',
  ],
  en_CA: [
    'Alberta', 'British Columbia', 'Manitoba', 'New Brunswick', 'Newfoundland and Labrador', 'Nova Scotia', 'Ontario', 'Prince Edward Island',
    'Quebec', 'Saskatchewan', 'Northwest Territories', 'Nunavut', 'Yukon',
  ],
  en_AU: [
    'New South Wales', 'Victoria', 'Queensland', 'Western Australia', 'South Australia', 'Tasmania', 'Australian Capital Territory',
    'Northern Territory',
  ],
  en_IN: [
    'Maharashtra', 'Karnataka', 'Tamil Nadu', 'Delhi', 'Telangana', 'Uttar Pradesh', 'Gujarat', 'West Bengal', 'Haryana', 'Kerala',
    'Rajasthan', 'Andhra Pradesh', 'Madhya Pradesh', 'Punjab', 'Odisha', 'Bihar', 'Assam', 'Jharkhand', 'Chhattisgarh', 'Uttarakhand', 'Goa',
    'Chandigarh', 'Himachal Pradesh', 'Jammu and Kashmir',
  ],
  en_ZA: ['Gauteng', 'Western Cape', 'KwaZulu-Natal', 'Eastern Cape', 'Free State', 'Limpopo', 'Mpumalanga', 'North West', 'Northern Cape'],
};

/** Careerjet's contract filters: contracttype p(ermanent), c(ontract), t(emporary); contractperiod p(art-time). */
export const CAREERJET_CONTRACT_VARIANTS: Array<{ contracttype?: string; contractperiod?: string }> = [
  {}, { contracttype: 'p' }, { contracttype: 'c' }, { contracttype: 't' }, { contractperiod: 'p' },
];
