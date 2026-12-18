import { useEffect, useState } from 'react'
import SlideOver from './SlideOver'
import { serverBaseUrl } from './socket'
import { EMPLOYER_PLATFORMS, SOURCE_CREDITS, type SourceCredit } from './sourceCredits'
import { CORRECTIONS_EMAIL, SCORING_DISCLAIMER, SCORING_DISCLAIMER_TITLE } from './scoringDisclaimer'
import type { SitePage } from './sitePageRoute'
import { openReport } from './ReportDialog'
import Icon from './Icon'
import './SitePages.css'

// The Sources, Contact, Privacy and Legal pages: where our jobs come from and how we credit them, how our crawler
// behaves, the sources we don't use and why, how to reach the people who run the site, and how scores are made. They open
// over the app at /sources and /contact (the address our crawler's User-Agent points to).

interface BlockedSourceInfo {
  component: string
  kind: 'terms' | 'robots' | 'api-terms' | 'no-permission' | 'conditions' | 'noindex'
  reason: string
  evidence?: string
}

interface PausedSourceInfo {
  component: string
  reason: string
  evidence: string
  question: string
}

interface SiteInfo {
  operator: { name: string; address: string; phone: string; email: string }
  hiddenSources: string[]
  crawler: { userAgent: string; robotsToken: string; pacing: Array<{ domain: string; minIntervalMs: number; why: string }> }
  policyCheckedOn: string
  blockedSources: BlockedSourceInfo[]
  pausedSources?: PausedSourceInfo[]
  /** The scorecard version the site scores with: the methodology describes v11's medals when it's 'v11'. */
  scorecardVersion?: string | null
}

/** The server's site details; `failed` when they couldn't be loaded. */
function useSiteInfo(enabled: boolean): { info: SiteInfo | null; failed: boolean } {
  const [info, setInfo] = useState<SiteInfo | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    if (!enabled || info) return
    let cancelled = false
    fetch(`${serverBaseUrl}/api/site-info`)
      .then((response) => (response.ok ? response.json() as Promise<SiteInfo> : Promise.reject(new Error(String(response.status)))))
      .then((data) => {
        if (!cancelled) {
          setInfo(data)
          setFailed(false)
        }
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [enabled, info])
  return { info, failed }
}

function LoadingNote({ failed }: { failed: boolean }) {
  return <p className="site-page__muted">{failed ? "These details couldn't be loaded right now." : 'Loading…'}</p>
}

const BLOCKED_KIND_LABELS: Record<BlockedSourceInfo['kind'], string> = {
  terms: 'Their terms forbid it',
  robots: 'Their robots.txt rules it out',
  'api-terms': "Our use wouldn't meet their API terms",
  'no-permission': "Job boards we haven't been given permission to use",
  conditions: 'They allow reuse on conditions we have chosen not to meet',
  noindex: 'Their pages ask search engines not to index them',
}

function uniqueCredits(): SourceCredit[] {
  const seen = new Set<string>()
  return Object.values(SOURCE_CREDITS).filter((credit) => {
    if (seen.has(credit.label)) return false
    seen.add(credit.label)
    return true
  })
}

function CreditList({ credits }: { credits: SourceCredit[] }) {
  return (
    <ul className="site-page__sources">
      {credits.map((credit) => (
        <li key={credit.label}>
          <a href={credit.homeUrl} target="_blank" rel="noopener">{credit.label}</a>
          <span>{credit.credit}</span>
          {credit.termsUrl && (
            <a className="site-page__terms" href={credit.termsUrl} target="_blank" rel="noopener noreferrer">Terms</a>
          )}
        </li>
      ))}
    </ul>
  )
}

function SourcesContent({ info, failed, onOpenContact }: { info: SiteInfo | null; failed: boolean; onOpenContact: () => void }) {
  const credits = uniqueCredits()
  const blockedByKind = (info?.blockedSources ?? []).reduce<Record<string, BlockedSourceInfo[]>>((groups, source) => {
    (groups[source.kind] ??= []).push(source)
    return groups
  }, {})
  return (
    <div className="site-page">
      <p className="site-page__lead">
        Every job here links to its original posting. We only list jobs from sources that allow it: employers' own
        career sites, public employment services and open government data, and job boards that offer their listings
        for reuse, credited the way each one asks.
      </p>

      <h2>Employers' career sites</h2>
      <p>
        Most jobs come straight from the careers pages employers publish to recruit, hosted on platforms such as{' '}
        {EMPLOYER_PLATFORMS.join(', ')}, and from employers' own sites where their job pages carry the job-posting
        data (schema.org JobPosting) that employers publish for search engines. These jobs are marked "Employer site"
        and link to the posting on the employer's site.
      </p>
      <p>
        We read each job's page the way a search engine does, and leave the job out if the page asks search engines not
        to index it (a <code>noindex</code> robots tag) or its site's robots.txt says <code>search=no</code>. If an
        employer's own terms, linked from its job pages, forbid bots or reusing the site's content, we leave that
        employer out. We show a posting's full description when its page offers it to job search engines (JobPosting
        structured data); otherwise a short excerpt, with the full posting a click away.
      </p>
      <p>
        Employers: if you'd rather we didn't list your jobs,{' '}
        <a href="/contact" onClick={(event) => { event.preventDefault(); onOpenContact() }}>tell us</a> and we'll remove
        them within 2 business days.
      </p>
      <h3>How we find employers</h3>
      <p>
        To find employers doing good work, and their careers pages, we use open data. We keep only each organisation's
        name, website and size, never the people named in these records:
      </p>
      <ul>
        <li>
          The Register of Charities for England and Wales (Charity Commission). Contains public sector information
          licensed under the Open Government Licence v3.0.
        </li>
        <li>
          The Scottish Charity Register. © Crown Copyright and database right 2026. Contains information from the
          Scottish Charity Register supplied by the Office of the Scottish Charity Regulator and licensed under the Open
          Government Licence v.3.0.
        </li>
        <li>
          The Canada Revenue Agency's list of charities. Contains information licensed under the Open Government
          Licence – Canada.
        </li>
        <li>US public records: nonprofits' Form 990 filings (IRS), colleges and school districts (IPEDS and the Common Core of Data, US Department of Education), community health centers (HRSA), federal research awards, credit unions (NCUA), banks (FDIC) and the .gov domain list (CISA).</li>
        <li>
          City and state open-data directories of certified businesses, contractors and service providers (New York
          City, New York State, Texas, Colorado, Washington, Pennsylvania, King County and others), and SAMHSA's
          treatment-provider directory (FindTreatment.gov).
        </li>
        <li>
          The Care Quality Commission's care directory (England) and the Care Inspectorate's datastore (Scotland).
          Contain public sector information licensed under the Open Government Licence v3.0.
        </li>
        <li>The Research Organization Registry (ROR), CC0.</li>
        <li>
          New Zealand's Charities Register (Charities Services, Department of Internal Affairs). Crown copyright,
          licensed under Creative Commons Attribution 3.0 New Zealand.
        </li>
        <li>The EU Transparency Register. © European Union; reuse authorised under Commission Decision 2011/833/EU.</li>
        <li>Wikidata (CC0) and Common Crawl's index of web addresses.</li>
      </ul>

      <h2>Public employment services and open data</h2>
      <CreditList credits={credits.filter((credit) => credit.kind === 'government')} />

      <h2>Job boards and APIs that invite reuse</h2>
      <CreditList credits={credits.filter((credit) => credit.kind === 'partner')} />

      <h2>Pay estimates</h2>
      <p>
        When a US job doesn't post its pay, we estimate it from public data: wages by occupation and state from the{' '}
        <a href="https://www.bls.gov/oes/" target="_blank" rel="noreferrer">U.S. Bureau of Labor Statistics, Occupational Employment and Wage Statistics</a>{' '}
        (May 2025; public domain), and job titles from the{' '}
        <a href="https://www.onetcenter.org/database.html" target="_blank" rel="noreferrer">O*NET 31.0 Database</a> by the U.S. Department
        of Labor, Employment and Training Administration (USDOL/ETA), used under the{' '}
        <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a> license. USDOL/ETA has not
        approved, endorsed or tested these estimates. Outside the US, from the{' '}
        <a href="https://ilostat.ilo.org/" target="_blank" rel="noreferrer">International Labour Organization's ILOSTAT</a> earnings by occupation
        group (<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>), job titles in other
        languages from the European Commission's{' '}
        <a href="https://esco.ec.europa.eu/" target="_blank" rel="noreferrer">ESCO classification</a>, BLS's occupation crosswalks,
        the European Central Bank's euro reference rates, and, for Taiwan, the Ministry of Labor's{' '}
        <a href="https://data.gov.tw/dataset/41685" target="_blank" rel="noreferrer">Occupational Wage Survey</a> (Open Government
        Data License, version 1), and for Hong Kong, the{' '}
        <a href="https://www.censtatd.gov.hk/en/scode210.html" target="_blank" rel="noreferrer">Census and Statistics Department</a>'s
        earnings statistics.
      </p>

      <h2>Summaries name no one</h2>
      <p>
        Employer summaries never name a person or give personal details about anyone: a named person is shown by their role
        ("its CEO"). Telling first names from company names uses the Names Corpus by Mark Kantrowitz (Carnegie Mellon
        University, 1991), used with credit.
      </p>

      <h2 id="crawler">Our crawler</h2>
      <ul className="site-page__facts">
        <li>
          It identifies itself as <code>{info?.crawler.userAgent ?? 'OpenSourceForGoodBot/1.0 (+https://opensourceforgood.example/sources)'}</code>{' '}
          and never as a browser.
        </li>
        <li>
          It follows each site's robots.txt rules for <code>{info?.crawler.robotsToken ?? 'OpenSourceForGoodBot'}</code> (or for all
          crawlers), including any Crawl-delay between requests and Content-Signal preferences (<code>search=no</code>{' '}
          keeps a site out; <code>ai-input=no</code> keeps its text out of our AI summaries).
        </li>
        <li>
          It honours robots meta tags and X-Robots-Tag headers: <code>noindex</code>, <code>nosnippet</code> and{' '}
          <code>max-snippet</code>.
        </li>
        {(info?.crawler.pacing ?? []).map((rule) => (
          <li key={rule.domain}>
            On {rule.domain} it waits at least {Math.round(rule.minIntervalMs / 1000)} seconds between requests ({rule.why}).
          </li>
        ))}
        <li>It doesn't log in, get past bot checks or rate limits, or collect anything but the postings.</li>
        <li>We remove recruiters' email addresses and phone numbers from descriptions; the original posting has them.</li>
        <li>
          To stop our crawler, block <code>OpenSourceForGoodBot</code> in your robots.txt, or{' '}
          <a href="/contact" onClick={(event) => { event.preventDefault(); onOpenContact() }}>contact us</a> and we'll
          remove your listings.
        </li>
      </ul>

      {(info?.pausedSources?.length ?? 0) > 0 && (
        <>
          <h2>Paused for now</h2>
          <p>We've stopped reading these sources and hidden their jobs for now:</p>
          <div className="site-page__blocked">
            <ul>
              {info!.pausedSources!.map((source) => (
                <li key={source.component}>
                  <strong>{source.component}</strong>: {source.reason} (<a href={source.evidence} target="_blank" rel="noopener noreferrer">terms</a>)
                </li>
              ))}
            </ul>
          </div>
        </>
      )}

      <h2>Sources we don't use</h2>
      <p>
        We checked each source's terms{info ? ` (last on ${info.policyCheckedOn})` : ''}. These stay off until the owner
        gives us permission or their rules change:
      </p>
      {!info && <LoadingNote failed={failed} />}
      {(['terms', 'robots', 'noindex', 'api-terms', 'conditions', 'no-permission'] as const).map((kind) => (blockedByKind[kind]?.length ? (
        <div key={kind} className="site-page__blocked">
          <h3>{BLOCKED_KIND_LABELS[kind]}</h3>
          <ul>
            {blockedByKind[kind].map((source) => (
              <li key={source.component}>
                <strong>{source.component}</strong>: {source.reason}
                {source.evidence && (
                  <> (<a href={source.evidence} target="_blank" rel="noopener noreferrer">source</a>)</>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null))}
    </div>
  )
}

function ContactContent({ info, failed }: { info: SiteInfo | null; failed: boolean }) {
  const operator = info?.operator
  const hasDetails = Boolean(operator && (operator.name || operator.address || operator.phone || operator.email))
  return (
    <div className="site-page">
      <h2>Who runs Open Source for Good</h2>
      {!info && <LoadingNote failed={failed} />}
      {info && !hasDetails && <p className="site-page__muted">Contact details are being added.</p>}
      {operator && hasDetails && (
        <dl className="site-page__contact">
          {operator.name && (<><dt>Operator</dt><dd>{operator.name}</dd></>)}
          {operator.address && (<><dt>Address</dt><dd>{operator.address}</dd></>)}
          {operator.phone && (<><dt>Phone</dt><dd>{operator.phone}</dd></>)}
          {operator.email && (<><dt>Email</dt><dd><a href={`mailto:${operator.email}`}>{operator.email}</a></dd></>)}
        </dl>
      )}

      <h2>Give feedback</h2>
      <p>
        Something wrong, broken or missing, or an idea for the site? Tell us here; every message is read.
      </p>
      <p>
        <button type="button" className="site-page__button" onClick={() => openReport({ kind: 'site' })}>Give feedback</button>
      </p>
      <p className="site-page__muted">
        To report a particular job or employer, use "Report an error" under its AI summary, or "Report a problem" in the
        job's menu: the form then says which one you mean.
      </p>

      <h2>Remove a listing</h2>
      <p>
        If you're an employer or a job board and want a listing taken down, or want us to stop listing your jobs, email
        us{operator?.email ? <> at <a href={`mailto:${operator.email}`}>{operator.email}</a></> : ''} with a link to the job
        or your site, and we'll remove it within 2 business days. To keep our crawler away from your site for good, block{' '}
        <code>OpenSourceForGoodBot</code> in your robots.txt.
      </p>

      <h2>Corrections</h2>
      <p>
        Postings come from the sources on the Sources page and link to the original. If something here is out of date or
        wrong, the original posting is the one to trust; tell us and we'll fix or remove our copy.
      </p>
      <p>
        If an employer's score or AI-written summary is wrong, use "Report an error" under it, or email{' '}
        <a href={`mailto:${CORRECTIONS_EMAIL}`}>{CORRECTIONS_EMAIL}</a> with the employer's name, a link to the page, and
        what's wrong. We'll review it and correct or remove it within 2 business days.
      </p>
    </div>
  )
}

/** The privacy page's first control (the owner, 2026-10-15): deletes everything this site keeps in the browser, then reloads. */
function ClearLocalDataButton() {
  const [failed, setFailed] = useState(false)
  const clear = () => {
    if (!window.confirm('Delete everything this site keeps in your browser: your résumé, searches, saved jobs and employers, notes, tags and settings? This cannot be undone.')) return
    try {
      window.localStorage.clear()
      window.sessionStorage.clear()
    } catch {
      setFailed(true)
      return
    }
    window.location.reload()
  }
  return (
    <div className="site-page__clear-data">
      <button type="button" className="site-page__clear-data-btn" onClick={clear}>
        <Icon name="delete" />
        Clear all local data
      </button>
      <p className="site-page__clear-data-note">
        {failed ? 'Your browser would not let this page clear its storage. Clear this site\'s data from your browser\'s settings.' : 'Deletes your résumé, searches, saved jobs and employers, notes, tags and settings from this browser.'}
      </p>
    </div>
  )
}

function PrivacyContent({ info, onOpenContact }: { info: SiteInfo | null; onOpenContact: () => void }) {
  const email = info?.operator.email
  const contact = email ? <a href={`mailto:${email}`}>{email}</a> : (
    <a href="/contact" onClick={(event) => { event.preventDefault(); onOpenContact() }}>contact us</a>
  )
  return (
    <div className="site-page">
      <ClearLocalDataButton />
      <p>
        Open Source for Good has no accounts, no cookies, no analytics, no ads and no tracking. Here is what happens to
        your information, and to the people named in job postings.
      </p>

      <h2>What stays in your browser</h2>
      <p>
        Your résumé, your last search (keywords and location), your saved jobs and employers, notes, job statuses and
        the hints you've dismissed are kept in your browser's local storage on your device, never in an account of
        ours. Clearing this site's data in your browser removes all of it.
      </p>

      <h2>What reaches our server</h2>
      <ul>
        <li>
          Your searches, so we can find and rank jobs. If you've loaded a résumé, its text is sent with each search and
          when you open a job, so jobs can be matched to your experience. It is held only in the server's memory until
          the next search replaces it, and is never written to disk, logged, shared or sent to an AI service. Recent
          search results are cached under a one-way fingerprint of the résumé, which holds nothing readable.
        </li>
        <li>
          Like any website, our hosting provider handles your IP address to deliver the pages. Our server holds it in memory
          for a few minutes at most, only to limit how fast any one visitor can search, and doesn't store or log it (a
          report you send keeps only a scrambled form of it, below).
        </li>
        <li>
          If you send a report or a message (the Report buttons on jobs and employers, or Report an issue and Contact in
          the menu), we keep what you write, the page you were on, your browser's name, your email if you give one, and a
          scrambled, one-way form of your IP address that can only tell whether reports come from the same place (to stop
          spam). They are kept on our server so each report can be checked and acted on, and are never shared. Ask us and
          we'll delete yours.
        </li>
        <li>The site's fonts are served from our own server, not Google's.</li>
        <li>
          Places you type in the location box go from our server to Open-Meteo's place search (and postcodes to
          Zippopotam.us) to suggest matching places, and the place you search in goes to a geocoding service
          (OpenStreetMap's Nominatim, or Open-Meteo when it doesn't answer) to find where it is. Only the place's name
          is sent, nothing about you.
        </li>
        <li>
          If you let your browser share your location, its coordinates go to OpenStreetMap's Nominatim service to find
          the name of your town, which becomes your search location. Nothing else is sent, and you can type a place
          instead.
        </li>
      </ul>

      <h2>People named in job postings</h2>
      <p>
        Job postings come from employers' career sites and public employment services (see Sources), and some name a
        recruiter or hiring manager. We take email addresses and phone numbers out of posting text before showing it.
        Posting text (never your résumé) may be sent to Google's Gemini to write summaries about employers, and an
        employer's name, one of its job titles and the start of how its ad describes it go to Parallel's search service
        to find public information about the employer.
      </p>
      <p>
        Ads from NAV, Norway's employment service, contain personal data NAV shares with us under its API terms. For
        that data we are a separate controller: we don't keep NAV's contact lists, and we delete an ad as soon as NAV
        closes it.
      </p>
      <p>
        If a posting here names you and you'd like it removed, or you want to know what we hold about you, email{' '}
        {contact}. We act on removal requests within 2 business days.
      </p>
    </div>
  )
}

function LegalContent({ onOpen, v11 }: { onOpen: (page: SitePage) => void; v11: boolean }) {
  const link = (page: SitePage, label: string) => (
    <a href={`/${page}`} onClick={(event) => { event.preventDefault(); onOpen(page) }}>{label}</a>
  )
  const email = <a href={`mailto:${CORRECTIONS_EMAIL}`}>{CORRECTIONS_EMAIL}</a>
  // A link into a section (/legal#estimated-pay, /legal#own-data: the scorecards' sources link there) opens at it.
  useEffect(() => {
    const id = window.location.hash.slice(1)
    if (!/^[a-z][a-z-]*$/.test(id)) return
    const frame = requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView({ block: 'start' }))
    return () => cancelAnimationFrame(frame)
  }, [])
  return (
    <div className="site-page">
      <h2>Methodology &amp; disclaimers</h2>
      <p>
        <strong>{SCORING_DISCLAIMER_TITLE}:</strong> {SCORING_DISCLAIMER}
      </p>

      <h2 id="estimated-pay">Estimated pay</h2>
      <p>
        Pay marked "est." isn't from the employer. For US jobs that post no pay, we match the job title to an occupation,
        take that occupation's wages in the job's state (or nationally) from U.S. Bureau of Labor Statistics data, and pick
        the range that fits the role's seniority. When the employer posts pay on its other jobs, the estimate is scaled to
        its pay level. Tested on US jobs that do post pay, the typical gap was about 22%, and half of the estimates were within
        25%: closer for hourly and frontline roles, less close for sales (commission isn't included) and senior leadership.
        Shorthand in titles is read as the words it stands for ("Asst Store Mgr"), and a store's place and number after the
        title are left out. Treat it as a guide, and check the posting or ask the employer. Each estimate carries the version
        of the method that made it (shown when you hover over it): version 2, from October 2026, for US jobs.
      </p>
      <p>
        Outside the US (version 11, October 2026), an ad from EURES, the European job network, takes the occupation the
        national employment service filed it under (in ESCO, the EU's occupation list, which gives its international occupation
        group). Otherwise we match the title, in the country's own languages too, to an occupation and its international
        occupation group. A title that matches nothing is tried again without what ads add around the
        occupation (gender endings such as “/in” or “(m/w/d)”, hours, and where or for whom), counting only an exact match, or by
        the occupation a compound word ends in (a “Fachverkäufer” is a “Verkäufer”). German ads that name the Federal
        Employment Agency's own occupation in brackets are matched by it first, and Taiwanese titles in Chinese are matched to the
        occupations of Taiwan's wage survey, whose own average pay they then get. An ad from Taiwan's public job bank, which files
        every ad under one of its own occupations, takes the occupation most of that category's ads match, unless its title
        names another kind of work that category's ads often do (a salon's “設計師” is a hairstylist, not a product
        designer). We then start from that country's average
        earnings for the group, from the International Labour Organization (Taiwan's from its Ministry of Labor's
        Occupational Wage Survey, Hong Kong's from its Census and Statistics Department; where none publishes them, the country's average for the skill level or for all
        employees), in the country's currency: where the ILO gives a figure in euros,
        it's converted at the European Central Bank's average rate for that year. Each occupation then gets its usual share of the group's pay, taken from US data, and the range for
        the role's seniority. In 19 countries whose figures we added in version 11 (Jordan, Ecuador, Panama, Bosnia and
        Herzegovina, Honduras, El Salvador and others), few ads post pay in the local currency to check against, and where
        they do the estimates are about 40-50% off the posted pay at the median, against about 20% in Europe: treat them as
        rough. Each country's level is then set by the pay its own job ads on this site post: national surveys
        and job ads differ (some countries' ads state the collective agreement's minimum, and surveys count bonuses). Tested
        on jobs in other countries that post pay, with each country's level set from a separate half of its ads, the typical
        gap was about 22%, and over half of the estimates were within 25%. Trades, service and office jobs were closest
        (about 15%) and professionals furthest (about 29%). It covers about 76% of those jobs; the rest have titles no
        classification matches well, or are in countries without published earnings.
      </p>
      <p>
        The same comparison sets an employer's Pay answer on its Quality of Life scorecard. Where at least five of its US
        job ads post pay and together show its level clearly, the answer is the middle of those ads' pay against the market
        pay for the same work (sales jobs aren't counted, since their posted pay leaves out commission). Otherwise the AI's
        answer stands only if the source it cites compares the employer's pay with what others pay for the same work:
        employee ratings of pay, or remarks that pay is low or good, don't count, and the answer is left as not covered.
      </p>

      <h2>How jobs are scored</h2>
      <p>
        A job's Overall Fit combines up to six scores, weighted by the sliders you set: Resume (how closely the posting
        matches the résumé you loaded), Location (how far it is from where you're searching), Fresh (how recently it was
        posted), and three scores about the employer: Impact, Quality of Life and Org Health.
      </p>
      <p>
        The Resume score is worked out on our server, from the words alone, with no AI model. It counts the job title first:
        how much of the title your résumé shares, with rarer words counting for more than common ones ("telemetry" more than
        "team"). For each word that appears in job titles, we keep the words its ads use far more often than ads in general
        ("software" ads mention C++, Python and APIs; "frontend" ads React and CSS), counted across many employers. A
        résumé holding many of a title's words fits that title even where an ad doesn't spell them out. If you search with
        a résumé and no keywords, half the jobs we rank come from the titles your résumé fits best.
      </p>

      <h2>How employer scores and summaries are made</h2>
      <p>
        The Impact, Quality of Life and Org Health scores and their summaries are written automatically by an AI model
        (Google's Gemini) from public information: web search results about the employer (found through{' '}
        <a href="https://parallel.ai/" target="_blank" rel="noreferrer">Parallel</a>'s search API, and only from sites that
        don't opt out of AI use), the job descriptions it publishes, and public records: company filings from{' '}
        <a href="https://www.sec.gov/edgar" target="_blank" rel="noreferrer">SEC EDGAR</a> and nonprofits' IRS Form 990
        figures from{' '}
        <a href="https://projects.propublica.org/nonprofits/" target="_blank" rel="noreferrer">ProPublica's Nonprofit Explorer</a>, and the
        Charity Commission for England and Wales's register of charities. Some answers come from this site's own data and
        those filings rather than from the model (see below). No person reviews each employer's scores before they appear.
        They can be incomplete, out of date or wrong, and several organisations can share a name. A dash (-) means an
        employer hasn't been scored yet.
      </p>
      <p>
        The model answers the same fixed questions about every employer, citing a source for each claim about its record,
        and the scores are worked out from those answers by the same rules for everyone. Every question starts at a
        baseline, and an employer earns points for each level above it: for what web search didn't find, and for the
        strengths it did. A score is the sum of those points, so nothing is ever taken away. An answer web search
        doesn't settle counts as the ordinary one, and when much is uncovered the score is drawn toward the middle and
        marked as based on limited information.
        Clicking a score shows its whole scorecard, with each answer linked to the source it cites (or, where an answer
        can't cite one, the source of the answer it builds on, named). Org Health
        (stability, legitimacy and compliance record) takes size into account: an employer with thousands of staff and
        millions of customers draws more legal, regulatory and press attention than a small one, whatever its conduct.
        So for employers with 1,000 or more staff those levels are weighed at 50%, and for 100 to 999 staff 87.5%.
        {v11 ? ' Org Health also counts governance (independent oversight, published reports and filings) and executive pay and pay equity; Quality of Life counts employee ownership and profit sharing. A posting that looks like a scam, or a job that makes you pay to start, hides the employer rather than lowering its score.'
          : ' A mission\'s impact counts in full only when the people it serves are safe: Impact gives full credit when web search finds no serious safety matters involving the customers, patients, children or clients it serves.'}{' '}
        Every level is described by what web search did or didn't find, as of the day it ran, never as our own conclusion about
        the employer.
      </p>
      {v11 && (
        <p>
          Impact is scored for measured results, not for what an employer says about itself. It earns medals, Bronze to
          Titanium, for the good it measurably does: essential needs and health, serving the most vulnerable, education and
          training, human rights and legal access, research and innovation, inclusive hiring and accessibility, tech safety and
          privacy, philanthropy (money it gives to others, and money it raises or helps others raise for causes), an ethical supply chain, and public infrastructure; for how many
          people that work reaches and how well its results are measured; and, for work whose results can't be counted yet,
          its investment in future impact (dated or budgeted plans, money raised or granted for them, the share of its
          resources they take, and milestones an outside party confirms), so a young company building a treatment or a
          climate technology earns medals before its results exist; and, for organisations whose work is advocacy, the
          change they won elsewhere (a law or rule passed, a court ruling, funding secured, a project stopped, companies or
          institutions changing a practice), counted by how many people it covers or how much money it moved, never by
          campaigns run or awareness raised; for conservation and animal organisations, what their own work protected or
          restored (acres, miles of river or coast, animals rescued, a species recovered); and for museums, libraries,
          archives and public media, what they preserve and open to the public, and how freely; for hospitals, clinics,
          care homes, schools and colleges, how well they do the work by an outside measure (Medicare's star ratings,
          inspectors' grades, graduation rates) and how far people who can't pay can still use them (care priced by
          income, charity care as a share of spending, the share of students from low-income families and what they pay);
          for climate companies, what their products have delivered (megawatts running, tonnes of emissions avoided or
          removed, homes retrofitted), and for other environmental work the harm its products or services prevent (waste
          diverted from landfill, plastic avoided, water saved, pollution kept out of the air and water, land kept from
          conversion); and for blood centres, organ and tissue organisations and transplant programmes,
          what donation made possible. Every medal has a counted
          threshold (Gold for
          essential care, for example, takes a top independent rating such as CMS 4 or 5 stars, or 100,000 or more people a
          year served) and needs a source that shows it: an outside source, or the employer's own figures about a concrete
          programme, product or decision, never its goals or slogans. Research and innovation also counts what public
          registries record, whatever the employer's size: the clinical trials it sponsors (ClinicalTrials.gov) and the research
          grants it won (NIH, NSF). An employer with nothing found and no harm scores 65,
          and each medal adds points (Bronze 0.5, Silver 1.5, Gold 3, Platinum 5, Titanium 8). Climate and environmental harm
          prevented, and nature and animals protected, are counted figures, so their medals go in half-steps (Silver 1, Silver
          2...) up to Diamond: a figure from the employer's own report sits one full level below an outside or audited one, and a
          small employer can earn its level by its figure for each of its staff. The part above 65 is then put
          on the same scale as the other two scores, so an employer at a given rank shows about the same number in each (the
          order never changes). Only two things take points
          away: harm to the people it serves, and its environmental record. A business in weapons, predatory lending,
          gambling, crypto or surveillance, with present-day military, defence or police income, or whose core business is
          fossil fuels isn't shown. Each score's scorecard shows every medal's threshold and the fact in its source that met
          it.
        </p>
      )}
      <p>
        Matters on an employer's record count whenever they happened; only changes of ownership are limited to the last
        three years. Employers whose records show the most serious matters aren't shown: a criminal conviction or plea,
        or a regulator's sanction beyond a fine; a death or abuse tied to the employer; major government enforcement or
        allegations of systemic wrongdoing; a settlement, judgment or penalty of $1 million or more, unless it settles a
        dispute with another business or a paperwork or procedural matter; a settled class action over harm to people;
        wilful or repeat safety violations, or repeated serious injuries; alleged misconduct reported by two or more
        national news outlets. A class action still pending lowers the score instead. Employee reviews count in
        proportion to how many reviews stand behind them, and a single review, or reviews filtered to one word, job or
        place, isn't used.
        {v11 ? ' A staffing agency or job board is judged by its own work, not its clients\'.'
          : ' A staffing agency or job board isn\'t credited with its clients\' missions, and a mission needs a source besides the employer\'s own description, except for registered charities and public bodies.'}
      </p>

      <h2 id="own-data">Our own measures and official filings</h2>
      <p>These scorecard answers come from data, and the model is given them as sources:</p>
      <ul>
        <li>
          <strong>Pay transparency</strong> is measured from the employer's job ads on this site: half or more of at least 3
          posting pay counts as publishing pay ranges, any as some, and none of at least 10 as hidden. Only ads we hold in
          full, or ads from sources that reliably record pay, are counted, and only when they make up a quarter or more of
          its ads; otherwise it isn't measured. When a source's job list gives only a stub (Workday's gives a requisition
          number), we read the ad's own public page the way a search engine does, naming our crawler, following robots.txt
          and leaving out pages marked noindex, and take the whole posting from the job data the page offers search
          engines. Each job links to that page as its source.
        </li>
        <li>
          <strong>Size and age</strong> come from official filings where there are any: the employee count in a company's
          latest annual report and the year of its first filing on SEC EDGAR; the year a US nonprofit's tax exemption was
          granted, and a rough headcount from the salaries on its Form 990; and a charity's registration and employee count
          from the Charity Commission's register. A filing shows that an organisation is at least that old, so it can raise
          an age but never lower it.
        </li>
        <li>
          <strong>Finances:</strong> a public company's profit or loss in its latest annual report (SEC financial data). A
          profit counts as strong finances and a loss as uncertain, unless web search found financial distress or a
          closure. Revenue or size alone counts as stable.
        </li>
        <li>
          <strong>Executive pay:</strong> a US-listed company's chief executive to median employee pay ratio, from the proxy
          statement it filed with the SEC in the last two years (the disclosure Item 402(u) of Regulation S-K requires).
          Under 200 to 1 earns Bronze, under 100 Silver, under 50 Gold and under 20 Platinum; other evidence, such as an
          independent pay equity audit, can earn a higher medal.
        </li>
        <li>
          <strong>Nonprofit status</strong> comes only from IRS or Charity Commission records, and only when one registered
          organisation is clearly the employer.
        </li>
      </ul>
      <p>
        Contains public sector information licensed under the{' '}
        <a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/" target="_blank" rel="noreferrer">Open Government Licence v3.0</a>{' '}
        (the Charity Commission for England and Wales's register of charities).
      </p>
      <p>
        Scores and summaries are analytical evaluations, not statements of fact, and they aren't financial, legal,
        career or investment advice. Check the employer's own postings and information before you rely on them.
      </p>

      <h2>Corrections</h2>
      <p>
        If a score or summary about your organisation is wrong, email {email} with a link to it and what's wrong, and
        we'll review it and correct or remove it within 2 business days. For listings and personal data, see{' '}
        {link('contact', 'Contact')} and {link('privacy', 'Privacy')}; for where jobs come from, see {link('sources', 'Sources')}.
      </p>

      <h2>Trademarks</h2>
      <p>
        Job postings and company descriptions are aggregated from public sources for informational and analytical
        purposes. All trademarks and company names belong to their respective owners.
      </p>
    </div>
  )
}

export function SitePageOverlay({ page, onClose, onOpen }: { page: SitePage | null; onClose: () => void; onOpen: (page: SitePage) => void }) {
  const { info, failed } = useSiteInfo(page !== null)
  const title = page === 'contact' ? 'Contact' : page === 'privacy' ? 'Privacy' : page === 'legal' ? 'Legal' : 'Sources'
  return (
    <SlideOver
      isOpen={page !== null}
      onClose={onClose}
      ariaLabel={title}
      className="site-page-panel"
      header={(close) => (
        <div className="site-page__topbar">
          <h1>{title}</h1>
          <button type="button" className="site-page__close" onClick={close} aria-label="Close">×</button>
        </div>
      )}
    >
      {page === 'contact' ? <ContactContent info={info} failed={failed} />
        : page === 'privacy' ? <PrivacyContent info={info} onOpenContact={() => onOpen('contact')} />
        : page === 'legal' ? <LegalContent onOpen={onOpen} v11={info?.scorecardVersion === 'v11'} />
        : <SourcesContent info={info} failed={failed} onOpenContact={() => onOpen('contact')} />}
    </SlideOver>
  )
}
