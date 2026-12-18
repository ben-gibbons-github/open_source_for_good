// The places in a location string (LocationList.tsx). Postings separate places with ";" ("Boston, MA; Chicago, IL"); long
// country lists and an employer's joined label use "," alone, where a short code after a comma ("Santa Clara, CA") belongs to
// the place before it.
export interface Places { places: string[]; separator: string }

const CODE = /^[A-Z]{2,3}$/

function commaPlaces(text: string): string[] {
  const out: string[] = []
  for (const part of text.split(',').map((p) => p.trim()).filter(Boolean)) {
    if (out.length && CODE.test(part)) out[out.length - 1] += `, ${part}`
    else out.push(part)
  }
  return out
}

export function placesIn(text: string): Places {
  const chunks = text.split(/\s*[;|•\n]\s*/).map((c) => c.trim()).filter(Boolean)
  if (chunks.length < 2) return { places: commaPlaces(text), separator: ', ' }
  // A chunk with many commas is a comma list inside a longer one.
  return { places: chunks.flatMap((chunk) => (chunk.split(',').length > 4 ? commaPlaces(chunk) : [chunk])), separator: '; ' }
}
