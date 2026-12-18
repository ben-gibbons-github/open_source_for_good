"""Word rules over an evidence item's text, shared by the hand `add` checks (hand_score.py) and the model's legal matters
(scorecard.py), the owner's rulings of 2026-10-27 (scoringGuide 10.80):

- a deferred or non-prosecution agreement is `ruled_against_or_penalised`, never `criminal_conviction`, unless the same
  item names a plea or a conviction (dpa_only);
- a ranking, an accreditation or a certification earns no medal in any category (accolade_item). The check reads the item's
  head (its title and first lines), where the thing it reports is named, so a page that mentions an accreditation in passing
  does not refuse a medal its outcome figures support. 9.128.1: an award the title names (not a grant, aid or verb), a singular
  Top/Best Hospital or top employer, and a Healthgrades award count too (scoringGuide 10.81);
- a non-default programme medal (Essential Needs, Affordable Access, Customers Empowered, Quality of Outcomes) states a count
  (states_count, scoringGuide 10.81).

    python3 python/item_rules.py "text"     # prints the dpa, accolade and count verdicts for a text (the check's own reading)
"""
from __future__ import annotations

import re
import sys

# A deferred prosecution agreement or a non-prosecution agreement, with the Justice Department's usual abbreviations.
DPA_WORDS = re.compile(r'deferred prosecution|non-prosecution|\bDPAs?\b|\bNPAs?\b', re.I)
# A plea or a conviction: an item naming one of these may also name a DPA, and then the status is the plea's or conviction's.
PLEA_WORDS = re.compile(r'\bpleaded\b|\bpleads?\b|\bplea\b|\bguilty\b|\bconvicted\b|\bconviction\b|\bsentenced\b|\bfound guilty\b', re.I)

# Rankings, accreditations and certifications (the list the 10.80 ruling names, and the ones this pipeline has met): Magnet,
# U.S. News, JCI and the Joint Commission, NCQA, the Haute Autorité de Santé, ISO certificates, LEED, B Corp, Pathway to
# Excellence, Investors in People, Living Wage accreditation, "best places to work" lists and the general magazine rankings.
ACCOLADE_WORDS = re.compile(
    r'\baccredit\w*|\bmagnet\b|\bJCI\b|joint commission|\bNCQA\b|\bCLIA\b|\bCARF\b|College of American Pathologists|Haute Autorit|'
    r'\bcertif(?:ied|ication|ications|icates?|y)\b(?!\s+(?:beds?|staff|nurses?|physicians?|providers?|teachers?|employees?|instructors?|workers?|users?|operators?)\b)|'
    r'\brank(?:ed|ing|ings|s)?\b|\bU\.?S\.? News\b|\bNewsweek\b|\bForbes\b|\bFortune\b|'
    r'\bbest (?:places|companies|workplaces|hospitals|employers|colleges|universities|children\'s hospitals|patient)\b|'
    r'\btop (?:\w+ )?(?:hospitals|employers|companies|colleges|universities|schools|workplaces)\b|'
    r'\bISO[ /-]?(?:IEC )?\d{4,5}\b|\bLEED\b|\bB[ -]?Corp\b|Pathway to Excellence|Investors in People|Living Wage|'
    r'\bdesignations?\b|\bSeal\b|'
    # 10.80 (9.128.1, the owner's rulings of 2026-10-27): a singular "Top Hospital" or "best hospital" (Leapfrog's Top Hospital
    # listing, a "Best Hospital" ranking), "top employer" or "top workplace" in the item's own words, and a Healthgrades award
    r'\b(?:top|best) (?:\w+ )?(?:hospital|employer|workplace|company|college|university|school|place|nursing home)s?\b|'
    r'\bHealthgrades\b.{0,60}\baward|\baward\b.{0,60}\bHealthgrades\b', re.I)
# 9.128.1: an award the item IS (its title names "award" or "awards" as the thing reported: "R&D 100 Awards", "Quality Award",
# "...sustainability award"). A grant, aid or payment named an award is not one: "awards $4.6 million", "Student Awards and
# Financial Aid", "Percent awarded aid". Read in the title, and in the lead with an announcing word ("honored with the X award").
AWARD_WORDS = re.compile(r'\bawards?\b(?![-\s]+winning)', re.I)
NOT_AN_AWARD = re.compile(r'\$|\d[\d,.]*\s*(?:million|billion|thousand|%)|financial aid|scholarship|\bgrants?\b|\bfunding\b|\bfinancial\b|'
                          r'\baid\b|\baward (?:information|number|amount|notice|letter)\b|\bnotice of award\b', re.I)
# A verb, not a prize: "Taos County awards Holy Cross ...", "NIA awards $4.6 million", "American Heart Association awards Carle Health":
# a capitalised name, then a lower-case "awards", then a capital, a figure or an article (written in the item's own case).
VERB_AWARDS = re.compile(r'\b[A-Z][\w&.\'-]*\s+(?:[A-Z][\w&.\'-]*\s+){0,4}awards\s+(?:[A-Z$\d]|the\b|a\b|an\b|its\b|their\b)')
# An item whose title names a report (an annual, impact or President's report) is read by its title only: a report's lead that
# mentions a ranking is not the ranking.
REPORT_TITLE = re.compile(r'\breports?\b', re.I)
# The words an item's announcement uses for the award it reports ("U.S. News ranks", "earned", "was named").
ANNOUNCES = re.compile(r'\b(?:named|ranked|ranks|ranking|earned|earns|receives|received|awarded|designated|achieved|achieves|tops?|'
                       r'honou?red|honou?rs)\b', re.I)
TITLE_CHARS = 160
ITEM_SEPARATOR = ' — '   # an evidence item reads "title — what the page says" (claim_check.evidence_items)


def _title_and_lead(text):
    """(the item's title, its first sentence of what the page says): an item's title is the text before its em dash, and what
    the page says is the rest. An item with no em dash is its own title and lead, cut at its first full stop."""
    text = (text or '').strip()
    if ITEM_SEPARATOR in text:
        title, lead = text.split(ITEM_SEPARATOR, 1)
    else:
        title, lead = text, ''
    title = title[:TITLE_CHARS]
    lead = re.split(r'(?<=[.!?])\s', lead, maxsplit=1)[0][:TITLE_CHARS * 2] if lead else ''
    return title, lead


def dpa_only(text):
    """True when the item names a deferred or non-prosecution agreement and names no plea or conviction."""
    text = text or ''
    return bool(DPA_WORDS.search(text)) and not PLEA_WORDS.search(text)


def accolade_item(text):
    """True when the item IS a ranking, an accreditation or a certification (its only support then earns no medal). Its title
    names the award or the listing ("Magnet designation", "U.S. News Rankings", "Haute Autorité de Santé", "Certified B Corp"),
    or its page says it was ranked, named, awarded or designated for one ("U.S. News ranks the hospital ..."). A page that
    mentions accreditation or a certificate in passing (a quality page, an annual report, a customers' list) is not one."""
    title, lead = _title_and_lead(text)
    if ACCOLADE_WORDS.search(title) or award_title(title):
        return True
    if REPORT_TITLE.search(title):
        return False
    return bool(lead and ANNOUNCES.search(lead) and (ACCOLADE_WORDS.search(lead) or award_title(lead)))


def award_title(text):
    """True when the text names an award the item reports ("R&D 100 Awards", "a sustainability award"), not a grant, aid or a
    payment called an award (NOT_AN_AWARD)."""
    text = text or ''
    return bool(AWARD_WORDS.search(text)) and not NOT_AN_AWARD.search(text) and not VERB_AWARDS.search(text)


# 9.128.1 (the coordinator's ruling, 2026-10-27; scoringGuide 10.81): a non-default level of a programme medal (Essential Needs,
# Affordable Access, Customers Empowered, Quality of Outcomes) needs an item that states a count, an amount or a measured
# outcome: a number with a unit word ("1.2 million visits", "334,000 patients", "94% of", "$2 million"). A bare listing (a CMS
# provider page, "4 of 5 stars") or a programme described with no figure does not. A year, a date or a bare figure is no count.
COUNT_UNITS = (r'%|per ?cent|percent|million|billion|thousand|trillion|k|people|persons|individuals|patients|students|pupils|learners|'
               r'clients|residents|participants|meals|families|households|children|youth|veterans|visits|beds|nights|days|hours|sessions|'
               r'classes|courses|lessons|members|volunteers|employees|staff|workers|jobs|hires|customers|users|tons?|tonnes|kg|'
               r'kilograms|miles|acres|units|doses|cases|discharges|admissions|deliveries|scholarships|grants|dollars|usd|euros?|pounds|'
               r'rides|trips|calls|donations|packages|kwh|mwh|gwh|megawatts|tco2e|co2e|emissions|graduates|awards|hectares|homes|'
               r'animals|tests|screenings|vaccinations|appointments|procedures|surgeries|hospitals|clinics|schools|colleges|universities|'
               r'locations|sites|branches|libraries|programs|programmes|facilities|centers|centres|counties|districts|communities|'
               r'employers|companies|facilities|shelters|camps|meals|pasienter|plasser|plass|mitarbeiter|patienten|bewohner|kinder|'
               r'schüler|studierende|personen|menschen|plätze|betten|pacientes|personas|estudiantes|empleados|étudiants|élèves|personnes|'
               r'habitants|lits|enfants|ansatte|beboere|brukere|seniorinnen|senioren|klienten|kunden|familien|jugendliche|teilnehmende|'
               r'teilnehmer|schülerinnen|patientinnen|bewohnerinnen|pazienti|persone|studenti|familias|jóvenes|alumnos|usuarios|familles|'
               r'jeunes|usagers|bénéficiaires|clientes|inwoners|leerlingen|cliënten|deelnemers|kinderen|medewerkers|patiënten|gebruikers|'
               r'vrijwilligers|elever|barn|pacientes|estudiantes|alumnes')
# A number (not a year on its own) then up to three words then a unit word: "1.2 million visits", "334,000 patients",
# "42,431 currently enrolled students", "11 Aurora hospitals", "$2 million", "94% of", "**42,431** ... students".
STATES_COUNT = re.compile(r'[$€£]\s?\d[\d,.]*|(?<![\d,.])(?!(?:19|20)\d\d\b)\d[\d,.]*\+?\*{0,2}\s*(?:%|percent\b|per ?cent\b)|'
                          r'(?<![\d,.])(?!(?:19|20)\d\d\b)\d[\d,.]*\+?\*{0,2}\s+(?:[\w\-\u00C0-\u024F]+\s+){0,3}?(?:' + COUNT_UNITS + r')\b', re.I)


def states_count(text):
    """True when the item's text states a count, an amount or a measured outcome: a number with a unit word or a percentage, or a
    dollar amount (STATES_COUNT). Used by hand_score.build for a non-default programme medal (scoringGuide 10.81)."""
    return bool(STATES_COUNT.search(text or ''))


if __name__ == '__main__':
    t = ' '.join(sys.argv[1:])
    print('dpa_only:', dpa_only(t), '| accolade_item:', accolade_item(t), '| states_count:', states_count(t))
