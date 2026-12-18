import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'

export interface TagCloudEntry {
  word: string
  count: number
}

const ENGLISH_STOP_WORDS = [
  'the','a','an','and','or','in','to','of','for','with','as','is','are','was',
  'were','be','been','being','you','your','our','we','us','their','they','it',
  'its','this','that','these','those','will','can','may','must','should',
  'would','could','have','has','had','do','does','did','not','no','by','at',
  'on','up','out','if','so','all','also','any','new','one','two','more','other',
  'work','working','job','role','position','team','company','opportunity',
  'years','experience','ability','skills','strong','including','related',
  'within','across','provide','ensure','support','manage','develop','build',
  'using','from','into','about','such','well','both','each','than','then',
  'when','where','which','who','how','what','their','them','through','over',
  'under','between','during','while','after','before','based','required',
  'looking','join','help','make','take','use','get','set','go','per','etc',
  'our','ours','his','her','him','she','he','there','here','only','own','same',
  'very','just','some','most','many','much','every','via','please','apply','applicants',
  // scraper fallback values
  'unknown','none','na',
  // html entity artifacts
  'nbsp','amp','quot','apos','lt','gt','ndash','mdash','lsquo','rsquo',
]

// Employment-type words ("Full-time", "Part time", "Vollzeit"...): every posting has one.
const EMPLOYMENT_TYPE_WORDS = [
  'full','time','part','fulltime','parttime','permanent','temporary','hours','hour','week','weeks','month','months',
  'vollzeit','teilzeit','befristet','unbefristet','temps','plein','partiel','heltid','deltid','tiempo','completo','tempo',
  'pieno','integral','voltijd','deeltijd','fuldtid','deltid','heltid','kokoaikainen','osa','aikainen',
]

// Function words and posting filler (accent-folded) of the other languages the corpus is mostly in.
const OTHER_LANGUAGE_STOP_WORDS = `
  der die das und mit fur von zum zur den dem des ein eine einen einer eines ist sind wird werden wir sie ihr ihre ihren
  ihnen uns unser unsere unseren unserem dich dein deine deinen dir auf bei aus als auch oder nicht nach wie bis sich
  noch nur schon sehr uber unter vor zwischen durch gegen ohne um so wenn dass damit hat haben hast kann konnen soll
  bieten bietest suchen sucht erwartet erwarten aufgaben profil deine dein arbeit stelle bereich tatigkeit erfahrung
  kenntnisse sowie gerne gute guten gutes neue neuen alle allen jeden jede jeder mehr sein seine
  les des une pour avec dans sur est sont par pas plus nous vous votre vos nos notre leur leurs qui que quoi dont
  cette ces son ses aux du au ou mais comme tout tous toute toutes etre avoir fait faire sera seront entre chez
  afin ainsi aussi bien sans sous selon lors poste travail emploi equipe experience profil mission missions
  het een van voor met zijn bij naar ook dat die deze dit wat wie waar jij jouw jou wij onze ons zij hun wordt
  worden heeft hebben hebt kan kunnen moet moeten niet maar als aan om uit tot door over onder werk functie
  ervaring vacature binnen goed goede
  och att det som den ett till har var vara kan ska med inte eller men nar vid fran hos dig din ditt dina oss
  vara vart vilka vilket samt sig sin sina ocksa efter under mellan genom arbete tjanst erfarenhet
  arbejde stilling erfaring og til med ikke eller som vil kan skal har vores dig din dine
  jobb stilling erfaring og til med ikke eller som vil kan skal har vare deg din dine
  los las del para con una por que como mas sus este esta estos estas ser son esta trabajo puesto experiencia
  equipo empresa entre sobre sin desde hasta nuestro nuestra nuestros
  della delle dei degli per con una che sono alla alle nel nella nelle del questo questa lavoro esperienza
  azienda ruolo come anche piu tra
  dos das com uma que por para como mais seu sua seus suas este esta trabalho empresa experiencia equipe
  ja on ei se etta kanssa tai kun joka olla sinun meidan myos ovat seka tyo tehtava kokemus
`.split(/\s+/).filter((word) => word.length >= 3)

const TAG_CLOUD_STOP_WORDS = new Set([...ENGLISH_STOP_WORDS, ...EMPLOYMENT_TYPE_WORDS, ...OTHER_LANGUAGE_STOP_WORDS])

const HAS_NON_ASCII = /[^\x00-\x7f]/

/** Lower-case words of a-z and digits, accents folded first ("équipe" -> "equipe", not "quipe"). */
function tagCloudWords(text: string): string[] {
  let folded = text.toLowerCase()
  if (HAS_NON_ASCII.test(folded)) {
    folded = folded.replace(/ß/g, 'ss').normalize('NFKD').replace(/\p{M}+/gu, '')
  }
  return folded.replace(/[^a-z0-9\s]/g, ' ').split(/\s+/)
}

/** Drops stop words from counted entries and keeps the top N (stored clouds are filtered on load too). */
export function topTagCloudEntries(entries: Iterable<TagCloudEntry>, topN: number): TagCloudEntry[] {
  return Array.from(entries)
    .filter((entry) => !TAG_CLOUD_STOP_WORDS.has(entry.word))
    .sort((a, b) => b.count - a.count)
    .slice(0, topN)
}

/**
 * Word counts over job titles, descriptions and types, one job at a time. With maxDistinct, words
 * seen only a few times are dropped whenever the table outgrows it (the top words are unaffected).
 */
export class TagCloudCounter {
  private readonly counts = new Map<string, number>()

  constructor(private readonly maxDistinct = Number.POSITIVE_INFINITY) {}

  add(job: Pick<ScrapedJob, 'name' | 'description' | 'type'>): void {
    const rawText = `${job.name ?? ''} ${job.description ?? ''} ${job.type ?? ''}`
    // Strip HTML tags and decode/discard HTML entities before tokenizing
    const text = rawText
      .replace(/<[^>]*>/g, ' ')
      .replace(/&[a-z#][a-z0-9]{0,6};/gi, ' ')
    for (const token of tagCloudWords(text)) {
      if (token.length < 3 || token.length > 24) continue
      if (/^\d+$/.test(token)) continue
      this.counts.set(token, (this.counts.get(token) ?? 0) + 1)
    }

    if (this.counts.size > this.maxDistinct) {
      let floor = 2
      while (this.counts.size > this.maxDistinct / 2) {
        for (const [token, count] of this.counts) {
          if (count < floor) this.counts.delete(token)
        }
        floor *= 2
      }
    }
  }

  /** The most frequent words, stop words left out. */
  top(topN = 150): TagCloudEntry[] {
    return topTagCloudEntries(Array.from(this.counts.entries(), ([word, count]) => ({ word, count })), topN)
  }

  /** The most frequent words with stop words included (to store, so a later stop list can still filter). */
  topUnfiltered(topN: number): TagCloudEntry[] {
    return Array.from(this.counts.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, topN)
      .map(([word, count]) => ({ word, count }))
  }
}

export function buildTagCloud(jobs: ScrapedJob[], topN = 150): TagCloudEntry[] {
  const counter = new TagCloudCounter()
  for (const job of jobs) {
    counter.add(job)
  }
  return counter.top(topN)
}
