// The location chooser's suggestions (round 14, 2026-12-11: "remove default suggestions and replace them with suggestions based on the selected
// location or the user's current location: if I'm in San Mateo, recommend San Francisco and California as a whole and the US as a whole and then
// global"). From one place (its coordinates, region and country): the nearest big cities, its region as a whole, its country as a whole, then Global.

export interface Anchor {
  /** The place's own name (the first part of its label): never suggested back as a neighbour. */
  city: string
  region?: string
  country?: string
  lat: number
  lng: number
}

export interface Suggestion {
  icon: string
  label: string
  qualifier?: string
  /** Text sent to the server; must be something the geocoder understands. */
  value: string
}

// [name, region, country, latitude, longitude]: the big cities of the world's job markets; a neighbour is picked from these.
const CITIES: ReadonlyArray<readonly [string, string, string, number, number]> = [
  ['New York', 'New York', 'United States', 40.71, -74.01], ['Los Angeles', 'California', 'United States', 34.05, -118.24],
  ['Chicago', 'Illinois', 'United States', 41.88, -87.63], ['Houston', 'Texas', 'United States', 29.76, -95.37],
  ['Phoenix', 'Arizona', 'United States', 33.45, -112.07], ['Philadelphia', 'Pennsylvania', 'United States', 39.95, -75.17],
  ['San Antonio', 'Texas', 'United States', 29.42, -98.49], ['San Diego', 'California', 'United States', 32.72, -117.16],
  ['Dallas', 'Texas', 'United States', 32.78, -96.8], ['San Jose', 'California', 'United States', 37.34, -121.89],
  ['San Francisco', 'California', 'United States', 37.77, -122.42], ['Oakland', 'California', 'United States', 37.8, -122.27],
  ['Sacramento', 'California', 'United States', 38.58, -121.49], ['Austin', 'Texas', 'United States', 30.27, -97.74],
  ['Seattle', 'Washington', 'United States', 47.61, -122.33], ['Portland', 'Oregon', 'United States', 45.52, -122.68],
  ['Denver', 'Colorado', 'United States', 39.74, -104.99], ['Boston', 'Massachusetts', 'United States', 42.36, -71.06],
  ['Washington', 'District of Columbia', 'United States', 38.91, -77.04], ['Baltimore', 'Maryland', 'United States', 39.29, -76.61],
  ['Atlanta', 'Georgia', 'United States', 33.75, -84.39], ['Miami', 'Florida', 'United States', 25.76, -80.19],
  ['Tampa', 'Florida', 'United States', 27.95, -82.46], ['Orlando', 'Florida', 'United States', 28.54, -81.38],
  ['Charlotte', 'North Carolina', 'United States', 35.23, -80.84], ['Raleigh', 'North Carolina', 'United States', 35.78, -78.64],
  ['Nashville', 'Tennessee', 'United States', 36.16, -86.78], ['Detroit', 'Michigan', 'United States', 42.33, -83.05],
  ['Minneapolis', 'Minnesota', 'United States', 44.98, -93.27], ['St. Louis', 'Missouri', 'United States', 38.63, -90.2],
  ['Kansas City', 'Missouri', 'United States', 39.1, -94.58], ['Pittsburgh', 'Pennsylvania', 'United States', 40.44, -79.99],
  ['Cleveland', 'Ohio', 'United States', 41.5, -81.69], ['Columbus', 'Ohio', 'United States', 39.96, -83.0],
  ['Indianapolis', 'Indiana', 'United States', 39.77, -86.16], ['Salt Lake City', 'Utah', 'United States', 40.76, -111.89],
  ['Las Vegas', 'Nevada', 'United States', 36.17, -115.14], ['New Orleans', 'Louisiana', 'United States', 29.95, -90.07],
  ['Honolulu', 'Hawaii', 'United States', 21.31, -157.86], ['Anchorage', 'Alaska', 'United States', 61.22, -149.9],
  ['Toronto', 'Ontario', 'Canada', 43.65, -79.38], ['Montreal', 'Quebec', 'Canada', 45.5, -73.57],
  ['Vancouver', 'British Columbia', 'Canada', 49.28, -123.12], ['Calgary', 'Alberta', 'Canada', 51.05, -114.07],
  ['Ottawa', 'Ontario', 'Canada', 45.42, -75.7], ['Edmonton', 'Alberta', 'Canada', 53.55, -113.49],
  ['Mexico City', 'Mexico City', 'Mexico', 19.43, -99.13], ['Guadalajara', 'Jalisco', 'Mexico', 20.67, -103.35],
  ['Monterrey', 'Nuevo Leon', 'Mexico', 25.69, -100.32], ['Sao Paulo', 'Sao Paulo', 'Brazil', -23.55, -46.63],
  ['Rio de Janeiro', 'Rio de Janeiro', 'Brazil', -22.91, -43.17], ['Buenos Aires', 'Buenos Aires', 'Argentina', -34.6, -58.38],
  ['Santiago', 'Santiago Metropolitan', 'Chile', -33.45, -70.67], ['Bogota', 'Bogota', 'Colombia', 4.71, -74.07],
  ['Lima', 'Lima', 'Peru', -12.05, -77.04], ['London', 'England', 'United Kingdom', 51.51, -0.13],
  ['Manchester', 'England', 'United Kingdom', 53.48, -2.24], ['Birmingham', 'England', 'United Kingdom', 52.49, -1.89],
  ['Edinburgh', 'Scotland', 'United Kingdom', 55.95, -3.19], ['Glasgow', 'Scotland', 'United Kingdom', 55.86, -4.25],
  ['Bristol', 'England', 'United Kingdom', 51.45, -2.59], ['Dublin', 'Leinster', 'Ireland', 53.35, -6.26],
  ['Paris', 'Ile-de-France', 'France', 48.86, 2.35], ['Lyon', 'Auvergne-Rhone-Alpes', 'France', 45.76, 4.84],
  ['Marseille', 'Provence-Alpes-Cote d\'Azur', 'France', 43.3, 5.37], ['Berlin', 'Berlin', 'Germany', 52.52, 13.4],
  ['Munich', 'Bavaria', 'Germany', 48.14, 11.58], ['Hamburg', 'Hamburg', 'Germany', 53.55, 9.99],
  ['Frankfurt', 'Hesse', 'Germany', 50.11, 8.68], ['Cologne', 'North Rhine-Westphalia', 'Germany', 50.94, 6.96],
  ['Amsterdam', 'North Holland', 'Netherlands', 52.37, 4.9], ['Rotterdam', 'South Holland', 'Netherlands', 51.92, 4.48],
  ['Brussels', 'Brussels', 'Belgium', 50.85, 4.35], ['Zurich', 'Zurich', 'Switzerland', 47.38, 8.54],
  ['Geneva', 'Geneva', 'Switzerland', 46.2, 6.14], ['Vienna', 'Vienna', 'Austria', 48.21, 16.37],
  ['Madrid', 'Madrid', 'Spain', 40.42, -3.7], ['Barcelona', 'Catalonia', 'Spain', 41.39, 2.17],
  ['Lisbon', 'Lisbon', 'Portugal', 38.72, -9.14], ['Rome', 'Lazio', 'Italy', 41.9, 12.5],
  ['Milan', 'Lombardy', 'Italy', 45.46, 9.19], ['Copenhagen', 'Capital Region', 'Denmark', 55.68, 12.57],
  ['Stockholm', 'Stockholm', 'Sweden', 59.33, 18.07], ['Oslo', 'Oslo', 'Norway', 59.91, 10.75],
  ['Helsinki', 'Uusimaa', 'Finland', 60.17, 24.94], ['Warsaw', 'Masovia', 'Poland', 52.23, 21.01],
  ['Prague', 'Prague', 'Czechia', 50.08, 14.44], ['Budapest', 'Budapest', 'Hungary', 47.5, 19.04],
  ['Athens', 'Attica', 'Greece', 37.98, 23.73], ['Istanbul', 'Istanbul', 'Turkey', 41.01, 28.98],
  ['Tel Aviv', 'Tel Aviv', 'Israel', 32.09, 34.78], ['Dubai', 'Dubai', 'United Arab Emirates', 25.2, 55.27],
  ['Cairo', 'Cairo', 'Egypt', 30.04, 31.24], ['Lagos', 'Lagos', 'Nigeria', 6.52, 3.38],
  ['Nairobi', 'Nairobi', 'Kenya', -1.29, 36.82], ['Johannesburg', 'Gauteng', 'South Africa', -26.2, 28.05],
  ['Cape Town', 'Western Cape', 'South Africa', -33.92, 18.42], ['Mumbai', 'Maharashtra', 'India', 19.08, 72.88],
  ['Delhi', 'Delhi', 'India', 28.61, 77.21], ['Bengaluru', 'Karnataka', 'India', 12.97, 77.59],
  ['Hyderabad', 'Telangana', 'India', 17.39, 78.49], ['Chennai', 'Tamil Nadu', 'India', 13.08, 80.27],
  ['Pune', 'Maharashtra', 'India', 18.52, 73.86], ['Karachi', 'Sindh', 'Pakistan', 24.86, 67.0],
  ['Dhaka', 'Dhaka', 'Bangladesh', 23.81, 90.41], ['Singapore', 'Singapore', 'Singapore', 1.35, 103.82],
  ['Kuala Lumpur', 'Kuala Lumpur', 'Malaysia', 3.14, 101.69], ['Bangkok', 'Bangkok', 'Thailand', 13.76, 100.5],
  ['Jakarta', 'Jakarta', 'Indonesia', -6.21, 106.85], ['Manila', 'Metro Manila', 'Philippines', 14.6, 120.98],
  ['Hanoi', 'Hanoi', 'Vietnam', 21.03, 105.85], ['Ho Chi Minh City', 'Ho Chi Minh', 'Vietnam', 10.82, 106.63],
  ['Hong Kong', 'Hong Kong', 'Hong Kong', 22.32, 114.17], ['Shanghai', 'Shanghai', 'China', 31.23, 121.47],
  ['Beijing', 'Beijing', 'China', 39.9, 116.41], ['Shenzhen', 'Guangdong', 'China', 22.54, 114.06],
  ['Taipei', 'Taipei', 'Taiwan', 25.03, 121.57], ['Seoul', 'Seoul', 'South Korea', 37.57, 126.98],
  ['Tokyo', 'Tokyo', 'Japan', 35.68, 139.69], ['Osaka', 'Osaka', 'Japan', 34.69, 135.5],
  ['Sydney', 'New South Wales', 'Australia', -33.87, 151.21], ['Melbourne', 'Victoria', 'Australia', -37.81, 144.96],
  ['Brisbane', 'Queensland', 'Australia', -27.47, 153.03], ['Perth', 'Western Australia', 'Australia', -31.95, 115.86],
  ['Auckland', 'Auckland', 'New Zealand', -36.85, 174.76], ['Wellington', 'Wellington', 'New Zealand', -41.29, 174.78],
]

const NEIGHBOUR_KM = 300
const MAX_NEIGHBOURS = 2

const toRad = (degrees: number) => (degrees * Math.PI) / 180
function distanceKm(aLat: number, aLng: number, bLat: number, bLng: number): number {
  const dLat = toRad(bLat - aLat)
  const dLng = toRad(bLng - aLng)
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(aLat)) * Math.cos(toRad(bLat)) * Math.sin(dLng / 2) ** 2
  return 6371 * 2 * Math.asin(Math.sqrt(h))
}

const GLOBAL: Suggestion = { icon: 'public', label: 'Global Remote', qualifier: '(Worldwide)', value: '' }

/** The suggestions for one place: the nearest big cities, its region as a whole, its country as a whole, then Global. With no place, Global alone. */
export function suggestionsFor(anchor: Anchor | null): Suggestion[] {
  if (!anchor) return [GLOBAL]
  const own = anchor.city.trim().toLowerCase()
  const out: Suggestion[] = []
  CITIES
    .filter(([name]) => name.toLowerCase() !== own)
    .map((city) => ({ city, km: distanceKm(anchor.lat, anchor.lng, city[3], city[4]) }))
    .filter(({ km }) => km <= NEIGHBOUR_KM)
    .sort((a, b) => a.km - b.km)
    .slice(0, MAX_NEIGHBOURS)
    .forEach(({ city: [name, region, country] }) => {
      out.push({ icon: 'location_city', label: `${name}, ${region}`, value: `${name}, ${region}, ${country}` })
    })
  const regionIsOwn = anchor.region && anchor.region.trim().toLowerCase() === own
  if (anchor.region && !regionIsOwn && anchor.country) {
    out.push({ icon: 'location_on', label: anchor.region, qualifier: '(whole region)', value: `${anchor.region}, ${anchor.country}` })
  }
  if (anchor.country && anchor.country.trim().toLowerCase() !== own) {
    out.push({ icon: 'flag', label: anchor.country, qualifier: '(whole country)', value: anchor.country })
  }
  out.push(GLOBAL)
  return out
}
