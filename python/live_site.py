"""What hides an employer on the live site, as server/src/searching/scorecard/RedFlagHiding.ts decides it from an answer's
red flags (RED_FLAG_RULES there; tests/test_live_site.py keeps the two in step). The batch runner uses it to spare the
checks of an answer that will hide its employer (the owner's ask, 2026-10-06: "once we realize we're going to be dropping
an employer, don't bother checking veracity of claims, except for the reason to drop"): only the claims that hide it are
checked; if none of them holds, the employer stays and the rest are checked as usual (ai_batch.Run.ready).

The score floor (LIVE_SCORE_FLOOR) and the death rule (read from the summaries) also hide employers there; they rest on
many answers or on prose, so they aren't reasons here, and such answers are checked in full."""
from __future__ import annotations

import json
import re

# (part, question, levels): an answer at one of these levels hides the employer. allegation_gravity is set from the
# checks themselves (claim_check.with_gravity), so it can't be a reason before them.
HIDE_RULES = [
    ('audit', 'legal_severity', {'serious', 'severe'}),
    ('audit', 'worker_protection', {'serious'}),
    ('qualityOfLife', 'physical_safety', {'serious_concerns'}),
    ('audit', 'regulatory_enforcement', {'severe'}),
    ('audit', 'public_controversies', {'major'}),
    # The owner's decision, 2026-10-06: defence, military or police business, crypto, gambling, harm to children... hide.
    ('impact', 'impact_area', {'harmful_industry', 'harmful_ties'}),
    ('impact', 'harm', {'severe'}),
    # Scorecard v11 (scorecard_v11.py): a harmful business; a fossil-fuel or coal-power business. No v10 answer has these keys.
    ('impact', 'harmful_business', {'core', 'ties'}),
    ('impact', 'environment', {'severe'}),
    # The owner's decision, 2026-10-07: "hide employers or postings that appear to be scams, not score them"; "if you find
    # pay to work or other shady practices, hide the employer or job". Only on a cited item (CITED_ONLY): an uncited
    # `likely_scam` was an unnamed employer ("LTd" on EURES), not a scam.
    ('audit', 'posting_legitimacy', {'likely_scam'}),
    ('audit', 'hiring_model', {'mlm_or_pay_to_work'}),
    # 9.14.0: the main call's organisation type, cited (scorecard_v11.HIDE_TYPES).
    ('impact', 'organisation_type', {'crypto', 'gambling', 'fossil_fuels', 'military_or_defence', 'high_cost_lending'}),
]
CITED_ONLY = {'posting_legitimacy', 'hiring_model', 'organisation_type'}
SKIPPED = 'skipped'

# 9.13.0 (the owner's goal, 2026-10-09: "get our evidence based pipeline to score as close as possible to the vibe pool";
# "feel free to adjust the hiding and the lawsuit / legal rules (especially for big companies)"): an employer of 100 or more
# staff (SIZED, by its organisation_size answer) is hidden for what its business is, not for the record its size brings.
# Only these rules hide it (SIZED_RULES): a harmful business, a fossil-fuel business, a scam or pay to work; lawsuits,
# enforcement, press, worker-protection and safety findings, a grave allegation and a death named in its record lower its
# scores instead (the floor still hides the worst). Measured on the vibe pool (experiments/2026-10-09_vibe_aligned_version):
# the vibes would hide 13% of these employers; the old rules hid 66% of large ones.
SIZED = {'large_1000_plus', 'medium_100_to_999'}
SIZED_RULES = {'harmful_business', 'environment', 'posting_legitimacy', 'hiring_model', 'impact_area', 'harm', 'organisation_type'}
# 9.14.0: nor does a `ties` harmful-business answer (a smaller part of its business); the organisation type hides one whose
# main work is military, fossil fuels, gambling, crypto or high-cost lending (RedFlagHiding.ts).


def sized(rubric) -> bool:
    """Whether an answer's employer is read for its size (100 or more staff)."""
    return ((rubric.get('audit') or {}).get('organisation_size')) in SIZED


# Class actions (the owner's decision, 2026-10-07): a `serious` legal answer resting on a class action hides only when the
# action was settled, ruled against or penalised, and is about harm to people or $1 million or more (RedFlagHiding.ts
# classActionSpared, on the cited item's title and its first 2,000 characters since 9.2.4, as the server keeps them).
# A complaint's caption names a class or collective action too (9.1.1: "individually and on behalf of all others similarly
# situated", The Judge Group's FLSA action).
# "Class suit" or "class lawsuit" for a class action (9.1.3: "Ex-Quanta Services Employees File Class Suit Over 401(k) Funds").
# California's Private Attorneys General Act spelled out, with a PDF's line numbers between its words ("PRIVATE ATTORNEYS 2
# GENERAL ACT", 9.1.2: Autodesk's settlement of its employees' class and PAGA claims). A PAGA claim is always about the
# Labor Code, so it is harm to people too.
# 9.2.2: a caption whose OCR joined its words is one ("individually andon behalf of others similarly situated", Accura), and
# a law firm's page furniture ("stay informed of new case launches and settlement deadlines", Ralliant's Levi & Korsinsky
# notice; classaction.org's title "Breaking Class Action Lawsuit & Settlement News", cut at 500 characters as "Settlement Ne")
# doesn't make a filed action a settled one.
# 9.2.4: the rule reads the cited item's title and first LEGAL_TEXT_CHARS (2,000), not the drawer's 500-character excerpt
# (the server keeps that text beside the scorecard, never serving it): Graybar's final approval of a wage class settlement
# named its hourly employees' wage claims past 500 characters, and The Judge Group's caption came after them. A sentence
# saying there is no settlement doesn't make one ("No settlement exists and no claim form is open", Coast Medical), and a
# sum in "million US dollars" is a sum (Sumitomo Electric's "50 million US dollars").
LEGAL_TEXT_CHARS = 2000
NOT_SETTLED = re.compile(r'\bno settlements?\s+(?:exists?|has been|have been|was|were|yet|is|so far)\b[^.;]*|\b(?:has|have|had|was|were)\s+not\s+(?:yet\s+)?(?:been\s+)?settled\b|'
                         r'\bnot\s+(?:yet\s+)?settled\b|\b(?:before|without)\s+(?:any|a)\s+settlement\b', re.I)
PRIVATE_ATTORNEYS_GENERAL = r'\bprivate attorneys\W+(?:\d+\W+)?general\W+(?:\d+\W+)?act\b'
# 9.3.2: a securities class action's "lead plaintiff(s)" (the PSLRA's term, used only for a class's representative; Huron's
# 2010 complaint names its "Co-Lead Counsel" and "Lead Plaintiffs" but never says "class action" in its opening). 9.3.4: an
# FLSA collective action's "opt-in plaintiff(s)" (workers who join it by written consent; Bunger v. Surge Staffing's notice
# order never says "collective action"). 9.3.5: a suit brought "on behalf of a class" (UND v. Whelan: "on behalf of a class of
# flight instructors").
CLASS_ACTION = re.compile(r'\bclass[- ]actions?\b|\bclass[- ](?:suits?|lawsuits?|claims)\b|\bcollective actions?\b|\brepresentative actions?\b|\bPAGA\b|'
                          r'\b(?:co-)?lead plaintiffs?\b|\bopt[- ]in plaintiffs?\b|'
                          r'\bon\s+behalf\s+of\s+(?:a|the)\s+(?:(?:proposed|putative|nationwide|certified|statewide)\s+)?class\b|' + PRIVATE_ATTORNEYS_GENERAL + '|'
                          # 9.3.6: "a certified class of shareholders' lawsuit" (DocuSign's, tossed in 2026).
                          r'\b(?:certified|proposed|putative)\s+class\s+of\b|'
                          # 9.3.1: "on behalf of himself (herself, itself) and all others", and a PDF caption's ')' between its
                          # words ("on behalf of ) himself and all others similarly situated", Pitell v. EvergreenHealth).
                          r'on\s+behalf\s+of\s+\)?\s*(?:(?:him|her|them|it)sel(?:f|ves)\s*\)?\s*(?:and|&)\s+\)?\s*)?(?:all\s+\)?\s*)?'
                          r'(?:others|those|(?:other\s+)?persons)\s+\)?\s*similarly\s+situated\b', re.I)
SETTLED_OR_PROVEN = re.compile(r'\bsettle(?:d|s|ment|ments)?\b(?!\s+(?:deadlines?|news|ne)\b)|\bagree[sd]? to pay\b|\bjudgments?\b|\bverdicts?\b|\bfound liable\b|\bruled against\b|'
                               r'\bpenalt(?:y|ies)\b|\bfined\b|\bconvicted\b|\bcourt[- ]approved\b|\bawarded\b', re.I)
HARM_TO_PEOPLE = re.compile(r'\bwages?\b|\bovertime\b|\bunpaid\b|\bFLSA\b|\bfair (?:labor )?standards\b|\bnon-exempt\b|\bhourly\b|\bcollective action\b|\bwheelchair\b|\baccessib\w*|'
                            r'\bmeal (?:and|&) rest\b|\brest breaks?\b|\bwage theft\b|\bpaga\b|\bdiscriminat\w*|'
                            r'\bharass\w*|\bretaliat\w*|\bhostile work\w*|\bsexual\b|\brac(?:e|ial)\b|\bdisabilit\w*|\bADA\b|\bsafety\b|\binjur\w*|'
                            r'\bwrongful death\b|\bnegligen\w*|\btoxic\b|\bexposure\b|\bcontaminat\w*|\bconsumer\b|\bfraud\w*|\bdeceptive\b|\bmisled\b|\bmislead\w*|'
                            # 9.4.4: customers' money, products and homes (Auto-Owners' policyholders' payments "wrongfully deducted",
                            # CooperCompanies' product liability, AHF's tenants' habitability, mold and pests).
                            r'\bpolicyholders?\b|\bunderpa(?:id|y\w*)\b|\bovercharg\w*|\b(?:wrongful|improper|unlawful)ly\s+(?:deduct|withh[eo]ld|charg|den(?:y|ie))\w*|'
                            r'\bproduct liability\b|\bdefective\b|\bhabitab\w*|\buninhabitable\b|\bmold\b|\bpests?\b|'
                            + PRIVATE_ATTORNEYS_GENERAL, re.I)
MILLION_OR_MORE = re.compile(r'(?:[$€£]\s?\d[\d,.]*\s?(?:million|billion|mn|bn|m)\b)|(?:[$€£]\s?\d{1,3}(?:,\d{3}){2,})|'
                             r'\b\d[\d,.]*\s?(?:million|billion)\s+(?:(?:US|U\.S\.|American|Canadian|Australian|Singapore|Hong Kong)\s+)?(?:dollars|euros|pounds)\b|'
                             r'\b(?:USD|EUR|GBP|CAD|AUD)\s?\d[\d,.]*\s?(?:million|billion|mn|bn|m)\b|\b\d[\d,.]*\s?(?:million|billion)\s+(?:USD|EUR|GBP|CAD|AUD)\b', re.I)
PROVEN_STATUSES = {'settled', 'ruled_against_or_penalised', 'criminal_conviction'}
# 9.3.5: a settlement the court declined to approve isn't one (Little v. Unilever's $3.6M dry-shampoo settlement, denied
# preliminary approval in 2026), unless the item also says approval was granted.
APPROVAL_DENIED = re.compile(r'\b(?:declin\w*|den(?:y|ies|ied)|refus\w*|reject\w*)\s+(?:to\s+(?:grant|give)\s+)?(?:(?:preliminary|final)\s+)?approv\w*', re.I)
APPROVED = re.compile(r'\b(?:grant\w*|gave|giv\w*)\s+(?:(?:preliminary|final)\s+)?approval\b|\b(?:preliminar\w*|finally)\s+approved\b|'
                      r'\bfinal\s+approval\b(?!\s+hearing)|\bcourt[- ]approved\b', re.I)
# A privacy matter (a data breach, data shared or recorded without consent) is about harm to people by its words only at
# $1M+, as the weekly file's question 12 describes (9.2.4): its complaints' "injuries", "negligence" and identity "fraud"
# are the data's, and the 2,000-character read would have hidden Nebraska Medicine's 2021 breach settlement on them.
PRIVACY_MATTER = re.compile(r'\bdata breach\w*|\bdata security incident|\bcyber[- ]?(?:attack|security incident)|\bransomware\b|'
                            r'\bunauthori[sz]ed (?:access|disclosure|acquisition)|\b(?:personal(?:ly identifiable)?|protected health|health|private) information\b|'
                            r'\bPHI\b|\bPII\b|\btracking (?:pixel|technolog)\w*|\bMeta Pixel\b|\bVideo Privacy Protection Act\b|\bVPPA\b|\bBIPA\b|\bbiometric\w*|'
                            # 9.3.6: unwanted calls and texts are a privacy matter too (the TCPA's own name has "Consumer" in it:
                            # Integrity Marketing Group's TCPA class actions, settled on undisclosed terms).
                            r'\bTelephone Consumer Protection Act\b|\bTCPA\b|\brobo-?calls?\b|\btelemarketing\b|\bauto-?dial\w*|'
                            r'\bunsolicited\s+(?:(?:phone|telephone|text|fax)\s+)?(?:calls?|texts?|messages?|faxes)\b', re.I)
PRIVACY_WORDS = re.compile(r'\binjur\w*|\bnegligen\w*|\bexposure\b|\bconsumer\b|\bfraud\w*|\bdeceptive\b|\bmisled\b|\bmislead\w*|\bpolicyholders?\b', re.I)   # 9.4.4: an insurer's breach names its policyholders
# A suit many people bring together rather than as a class action ("Over 200 workers sue...", "the lawsuit, filed by 510
# women", "604 plaintiffs") is read as one (9.1.0): spared while it's pending, as a class action is.
_GROUP = r'(?:current and former\s+|former\s+)?(?:workers|employees|nurses|staff|women|men|patients|residents|families|homeowners|tenants|customers)'
_MANY = r'(?:\d{2,}(?:,\d{3})*|hundreds of|dozens of|thousands of)'
GROUP_SUIT = re.compile(rf'\b{_MANY}\s+{_GROUP}\b[^.;]{{0,40}}\b(?:sue|sues|sued|suing)\b|'
                        rf'\b(?:lawsuits?|suits?|complaints?)\b[^.;]{{0,40}}\b(?:by|from|of)\s+(?:more than\s+|over\s+)?{_MANY}\s+{_GROUP}\b|'
                        r'\b\d{2,}(?:,\d{3})*\s+plaintiffs\b|'
                        # 9.3.6: "181 employees, believing they were not receiving fair working conditions, ..., filed a lawsuit
                        # against Elior" (Wikipedia).
                        rf'\b{_MANY}\s+{_GROUP}\b[^.;]{{0,140}}\b(?:filed|brought)\s+(?:an?\s+)?(?:(?:class|civil|federal)\s+)?(?:lawsuits?|suits?|claims?|complaints?)\b', re.I)
# Matters that aren't harm don't hide (9.1.0, the weekly file's question 9a, decided under the owner's standing go-ahead of
# 2026-10-07 "make as many automated decisions as you can"): a `serious` legal answer whose matter the Seriousness meter
# calls a dispute with a business partner or a technical one (paperwork, notices, filings) lowers Org Health and stays on
# the page, as a class action still pending does (RedFlagHiding.ts SPARED_KINDS).
SPARED_KINDS = {'business_dispute', 'technical'}


def cited_legal_text(audit, prompt, chars=LEGAL_TEXT_CHARS) -> str:
    """The title and first `chars` of the evidence item a legal answer cites (as the server keeps it), or ''."""
    import claim_check
    item = claim_check.evidence_items(prompt or '').get(audit.get('legal_severity_source')) if isinstance(audit.get('legal_severity_source'), int) else None
    if not item:
        return ''
    title, _, body = item['text'].partition(' — ')
    return f"{title if body else ''} {' '.join((body or title).split())[:chars]}"


# Sites given over to class actions (9.1.5): their pages are class actions however their snippet reads (Transformco's
# refrigerator complaint on classaction.org, whose 923 characters never say "class action").
CLASS_ACTION_SITES = ('classaction.org', 'topclassactions.com')


def cited_legal_domain(audit, prompt) -> str:
    """The domain of the evidence item a legal answer cites, or ''."""
    import claim_check
    item = claim_check.evidence_items(prompt or '').get(audit.get('legal_severity_source')) if isinstance(audit.get('legal_severity_source'), int) else None
    return ((item or {}).get('domain') or '').lower().removeprefix('www.')


def class_action_spared(audit, prompt) -> bool:
    """Whether a `serious` legal answer rests on a class action that doesn't hide its employer."""
    if audit.get('legal_severity') != 'serious':
        return False
    text = cited_legal_text(audit, prompt)
    if not (CLASS_ACTION.search(text) or GROUP_SUIT.search(text) or cited_legal_domain(audit, prompt).endswith(CLASS_ACTION_SITES)):
        return False
    declined = bool(APPROVAL_DENIED.search(text)) and not APPROVED.search(APPROVAL_DENIED.sub(' ', text))
    proven = audit.get('legal_status') in PROVEN_STATUSES or (bool(SETTLED_OR_PROVEN.search(NOT_SETTLED.sub(' ', text))) and not declined)
    harm = HARM_TO_PEOPLE.search(PRIVACY_WORDS.sub(' ', text) if PRIVACY_MATTER.search(text) else text)
    return not (proven and (harm or MILLION_OR_MORE.search(text)))


def kind_spared(audit) -> bool:
    """Whether a `serious` legal answer's matter is a business dispute or a technical one, which doesn't hide (9.1.0)."""
    return audit.get('legal_severity') == 'serious' and audit.get('allegation_gravity') in SPARED_KINDS


def hide_reasons(answer_text, prompt=None) -> set:
    """{(part, question)} whose answers would hide the employer on the live site; empty when none would. `prompt`: the
    answer's prompt, whose cited item decides a class action (without it a `serious` legal answer hides as before)."""
    try:
        rubric = (json.loads(answer_text) or {}).get('rubric') or {}
    except (TypeError, ValueError):
        return set()
    audit = rubric.get('audit') or {}
    big = sized(rubric)
    return {(part, key) for part, key, levels in HIDE_RULES if (rubric.get(part) or {}).get(key) in levels
            and not (big and key not in SIZED_RULES)
            and not (big and key == 'harmful_business' and (rubric.get('impact') or {}).get(key) == 'ties')
            and not (key == 'legal_severity' and (class_action_spared(audit, prompt) or kind_spared(audit)))
            and (key not in CITED_ONLY or isinstance((rubric.get(part) or {}).get(f'{key}_source'), int))}


# What else hides an employer on the server, beyond HIDE_RULES (RedFlagHiding.ts): a matter alleging deaths or abuse
# (allegation_gravity `grave`, which the checks themselves set) and a summary sentence tying a death to it (deathSentences,
# the owner's decision of 2026-10-04). Mirrored here so a reviewer's tools see every red flag (2026-10-08: `ai_batch.py
# unhidden`); the claim checks' skipping still reads HIDE_RULES alone.
DEATH_WORD = re.compile(r'\bwrongful[- ]death\b|\bfatal(?:ly|ity|ities)?\b|\b(?:died|dies|killed|deaths?|homicide|manslaughter|drowned|passed away)\b|\bloss of life\b', re.I)
DEATH_OF_ITS_OWN = re.compile(r'\bwrongful[- ]death\b|\b(?:killed|homicide|manslaughter)\b', re.I)
MATTER_CUE = re.compile(r'\b(?:lawsuits?|suits?|claims?|alleg\w*|settle\w*|verdict|judgment|jury|court|citations?|cited|inspection\w*|investigat\w*|osha|'
                        r'regulators?|negligen\w*|accidents?|incidents?|explosion|crash\w*|collapse\w*|recall\w*|lapse|neglect\w*|charged|charges|plea|'
                        r'convict\w*|fined|fines|penalt\w*|coroner|inquest|concerns?|failures?|violations?|blamed|linked|caused|jeopardy)\b', re.I)
# 9.2.8: nor a summary's line saying what web search didn't find, nor an animal's death (RedFlagHiding.ts). 9.3.4: nor what
# a record didn't report ("safety announcements did not report any consumer injuries or deaths", Miele).
NO_DEATH = re.compile(r'\b(?:no|zero|without|never|nor|free of)\b[^.;]{0,50}\b(?:fatalit\w*|deaths?)\b|\b(?:reduc|prevent|mitigat|avoid|lower|cut|sav|combat|fight|address)\w*\b'
                      r'[^.;]{0,70}\b(?:deaths?|fatalit\w*|lives)\b|\bdeath benefits?\b|\bdeath in service\b|'
                      r'\b(?:did|does|do|has|have|had|was|were)\s+not\s+(?:be(?:en)?\s+)?(?:report|record|find|found|show|mention|identif|disclos|document|reveal|cite|note|list)\w*\b'
                      r'[^.;]{0,60}\b(?:fatalit\w*|deaths?)\b|'
                      r'^\s*(?:a\s+)?(?:web search|public records?(?:\s+search)?)\s+(?:also\s+)?found no\b|'
                      r'\b(?:a|an|the|her|his|their|its|one|two|three|\d+)\s+(?:dogs?|cats?|pets?|animals?|horses?|puppy|puppies|kittens?)\s+(?:\w+\s+){0,3}?(?:died|dies|was killed|were killed)\b', re.I)
DEATHS_AS_ITS_WORK = re.compile(r'\b(?:represent\w*|on behalf of|secured \w+ for|recovered \w+ for|wins? \w+ for|for (?:its |their )?(?:clients|families|victims|plaintiffs)|'
                                r'its (?:attorneys|lawyers)|practice areas?)\b[^.;]{0,80}\bwrongful[- ]death\b|\b(?:investigates|certifies|examines|determines|reviews|records)'
                                r'\s+(?:the\s+cause\s+of\s+)?(?:(?:sudden|unexpected|unattended|violent|suspicious|unexplained|reportable)\s+(?:and\s+)?)*deaths\b', re.I)
SUMMARY_FIELDS = (('audit', 'summary'), ('impact', 'impactSummary'), ('qualityOfLife', 'employeeQualityOfLifeSummary'))


def death_sentences(summaries) -> list:
    """The summary sentences that tie a death to the employer, alleged or found (RedFlagHiding.ts deathSentences)."""
    out = []
    for summary in summaries:
        for sentence in re.split(r'(?<=[.!?])\s+', summary or ''):
            if not DEATH_WORD.search(sentence) or NO_DEATH.search(sentence) or DEATHS_AS_ITS_WORK.search(sentence):
                continue
            if DEATH_OF_ITS_OWN.search(sentence) or MATTER_CUE.search(sentence):
                out.append(sentence.strip())
    return out


def server_red_flags(answer_text, prompt=None) -> list:
    """Every red flag the server hides an employer on (the score floor aside): hide_reasons, `grave` and death sentences."""
    try:
        answer = json.loads(answer_text) or {}
    except (TypeError, ValueError):
        return []
    flags = sorted(key for _, key in hide_reasons(answer_text, prompt))
    rubric = answer.get('rubric') or {}
    if sized(rubric):
        return flags   # 9.13.0: a grave allegation and a death in its record lower an employer of 100+ staff's scores instead
    if ((rubric.get('audit')) or {}).get('allegation_gravity') == 'grave':
        flags.append('allegation_gravity')
    if death_sentences([(answer.get(part) or {}).get(field) for part, field in SUMMARY_FIELDS]):
        flags.append('death sentence')
    return flags


# The score floor (RedFlagHiding.ts scoreFloorReasons; the owner's decision, 2026-10-06, re-shaped by 9.13.0): an employer
# whose three scores' mean is under LIVE_SCORE_FLOOR (50), or any one score under LIVE_SCORE_FLOOR_ANY (25 since 9.15.0; 30 in
# 9.14.0, 40 in 9.13.0), is hidden. Under 9.12 any one score under 50 hid it; the vibe grades hide by the whole (their overall
# grade under ~48), and 50 in any one score hid 473 employers of the vibe pool they'd list
# (experiments/2026-10-09_vibe_aligned_version.ipynb). 9.15.0's scores against the informed grades' hide calls, shown half: 30
# hid 15 they'd list for 53 of 69 they'd hide, 25 hides 8 for 52 (F1 0.77 -> 0.79; experiments/2026-10-09_vibe_085.ipynb).
MEAN_FLOOR = 50
ANY_FLOOR = 25
# 9.18.0 (RedFlagHiding.ts DEFAULT_LIVE_OVERALL_FLOOR): scores on the readers' scale carry their overall, which the floor reads
# in place of the three scores' mean (experiments/2026-10-10_vibe_server_port.ipynb).
OVERALL_FLOOR = 40


def under_floor(scores, mean_floor=MEAN_FLOOR, any_floor=ANY_FLOOR, overall_floor=OVERALL_FLOOR) -> bool:
    """Whether scores {'audit', 'qualityOfLife', 'impact'[, 'overall']} put an employer under the live site's floor."""
    values = [scores.get(k) for k in ('audit', 'qualityOfLife', 'impact') if isinstance(scores.get(k), (int, float))]
    if not values:
        return False
    if isinstance(scores.get('overall'), (int, float)):
        whole = bool(overall_floor and scores['overall'] < overall_floor)
    else:
        whole = bool(len(values) == 3 and mean_floor and sum(values) / 3 < mean_floor)
    return whole or bool(any_floor and min(values) < any_floor)


def skipped_verdict(reasons) -> dict:
    words = ', '.join(f'{key} {part}' for part, key in sorted(reasons))
    return {'verdict': SKIPPED, 'reason': f'not checked: the answer hides the employer on the live site ({words}), so only that was checked', 'quote': ''}
