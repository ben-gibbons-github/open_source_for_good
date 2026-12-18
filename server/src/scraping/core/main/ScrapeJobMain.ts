import ClimateBaseScraper from '../../aggregators/ClimateBase.js';
import ClimateBaseScraperV2 from '../../aggregators/ClimateBaseV2.js';
import GreenhouseScraper from '../../ats/Greenhouse.js';
import LeverScraper from '../../ats/Lever.js';
import AshbyScraper from '../../ats/Ashby.js';
import BreezyScraper from '../../ats/Breezy.js';
import BambooScraper from '../../ats/Bamboo.js';
import WorkableScraper from '../../ats/Workable.js';
import WorkableSearchScraper from '../../ats/WorkableSearch.js';
import TeamtailorScraper from '../../ats/Teamtailor.js';
import OracleRecruitingScraper from '../../ats/OracleRecruiting.js';
import PhenomScraper from '../../ats/Phenom.js';
import EightfoldScraper from '../../ats/Eightfold.js';
import SuccessFactorsScraper from '../../ats/SuccessFactors.js';
import TaleoScraper from '../../ats/Taleo.js';
import PaylocityScraper from '../../ats/Paylocity.js';
import UkgScraper from '../../ats/Ukg.js';
import JobRoomScraper from '../../aggregators/JobRoom.js';
import PlatsbankenScraper from '../../aggregators/Platsbanken.js';
import EuresScraper from '../../aggregators/Eures.js';
import WorkforceAustraliaScraper from '../../aggregators/WorkforceAustralia.js';
import JobBankScraper from '../../aggregators/JobBank.js';
import EdJoinScraper from '../../aggregators/EdJoin.js';
import SchoolSpringScraper from '../../aggregators/SchoolSpring.js';
import CalCareersScraper from '../../aggregators/CalCareers.js';
import NycCityJobsScraper from '../../aggregators/NycCityJobs.js';
import NysStateJobsScraper from '../../aggregators/NysStateJobs.js';
import NavFeedScraper from '../../aggregators/NavFeed.js';
import MyCareersFutureScraper from '../../aggregators/MyCareersFuture.js';
import NhsJobsScraper from '../../aggregators/NhsJobs.js';
import TeachingVacanciesScraper from '../../aggregators/TeachingVacancies.js';
import HelloWorkScraper from '../../aggregators/HelloWork.js';
import TaiwanJobsScraper from '../../aggregators/TaiwanJobs.js';
import CornerstoneScraper from '../../ats/Cornerstone.js';
import APECScraper from '../../aggregators/Apec.js';
import JazzHRScraper from '../../ats/JazzHR.js';
import CareerPlugScraper from '../../ats/CareerPlug.js';
import PinpointScraper from '../../ats/Pinpoint.js';
import GreetingHrScraper from '../../ats/GreetingHr.js';
import HrmDirectScraper from '../../ats/HrmDirect.js';
import FreshteamScraper from '../../ats/Freshteam.js';
import HomerunScraper from '../../ats/Homerun.js';
import RadancyScraper from '../../ats/Radancy.js';
import HiringThingScraper from '../../ats/HiringThing.js';
import SoftgardenScraper from '../../ats/Softgarden.js';
import EmployerSitesScraper from '../../ats/EmployerSites.js';
import GitHubIssuesScraper from '../../opensource/GitHubIssues.js';
import IdealistScraper from '../../aggregators/Idealist.js';
import ApplicantProScraper from '../../ats/ApplicantPro.js';
import SymplrScraper from '../../ats/Symplr.js';
import HealthcareSourceScraper from '../../ats/HealthcareSource.js';
import AppliTrackScraper from '../../ats/AppliTrack.js';
import BrassRingScraper from '../../ats/BrassRing.js';
import HireologyScraper from '../../ats/Hireology.js';
import PageUpScraper from '../../ats/PageUp.js';
import JobviteScraper from '../../ats/Jobvite.js';
import AdpMyJobsScraper from '../../ats/AdpMyJobs.js';
import { isDiskNearlyFull } from '../DiskSpace.js';
import CareerjetScraper from '../../aggregators/Careerjet.js';
import AdpWorkforceNowScraper from '../../ats/AdpWorkforceNow.js';
import AvatureScraper from '../../ats/Avature.js';
import K12JobSpotScraper from '../../aggregators/K12JobSpot.js';
import ChileBneScraper from '../../aggregators/ChileBne.js';
import FranceTravailScraper from '../../aggregators/FranceTravail.js';
import SmartRecruitersScraper from '../../ats/SmartRecruiters.js';
import BuiltInScraper from '../../builtin/BuiltIn.js';
import BuiltInGreenTechScraper from '../../builtin/BuiltInGreenTech.js';
import TerraScraper from '../../ats/Terra.js';
import EightyKHoursScraper from '../../miscScrapers/EightyKHours.js';
import RemoteOKScraper from '../../remoteok/RemoteOK.js';
import ArbeitNowScraper from '../../miscScrapers/ArbeitNow.js';
import RecruiteeScraper from '../../ats/Recruitee.js';
import RipplingScraper from '../../ats/Rippling.js';
import PersonioScraper from '../../ats/Personio.js';
import HimalayasScraper from '../../aggregators/Himalayas.js';
import WorkingNomadsScraper from '../../aggregators/WorkingNomads.js';
import MuseumScraper from '../../aggregators/Museum.js';
import HigherEdJobsScraper from '../../aggregators/HigherEdJobs.js';
import TeacherJobsScraper from '../../aggregators/TeacherJobs.js';
import WorkingAmericaJobsScraper from '../../aggregators/WorkingAmericaJobs.js';
import JobForGoodScraper from '../../impact/JobForGood.js';
import WorkForGoodScraper from '../../impact/WorkForGood.js';
import GlobalJobsScraper from '../../impact/GlobalJobs.js';
import CharityJobScraper from '../../charity/CharityJob.js';
import EnvironmentJobScraper from '../../impact/EnvironmentJob.js';
import ImpactPoolScraper from '../../impact/ImpactPool.js';
import TechJobsForGoodScraper from '../../impact/TechJobsForGood.js';
import TrellisScraper from '../../miscScrapers/Trellis.js';
import EthicalJobsScraper from '../../impact/EthicalJobs.js';
import ImpactOpportunityScraper from '../../impact/ImpactOpportunity.js';
import EscapeTheCityScraper from '../../nonprofit/EscapeTheCity.js';
import CharityPeopleScraper from '../../charity/CharityPeople.js';
import DevNetJobsStandardScraper from '../../nonprofit/DevNetJobsStandard.js';
import DevNetJobsHighlightedScraper from '../../nonprofit/DevNetJobsHighlighted.js';
import DevNetJobsHomeScraper from '../../nonprofit/DevNetJobsHome.js';
import GlobalJobsRssScraper from '../../impact/GlobalJobsRSS.js';
import RemoteCoRssScraper from '../../aggregators/RemoteCoRSS.js';
import JobicyRssScraper from '../../aggregators/JobicyRSS.js';
import DynamiteJobsRssScraper from '../../aggregators/DynamiteJobsRSS.js';
import CharityVolunteerJobsScraper from '../../charity/CharityVolunteerJobs.js';
import CharityVillageScraper from '../../charity/CharityVillage.js';
import IdealistNonprofitJobsScraper from '../../nonprofit/IdealistNonprofitJobs.js';
import IdealistVolunteerOpportunitiesScraper from '../../nonprofit/IdealistVolunteerOpportunities.js';
import ArtsJobsScraper from '../../aggregators/ArtsJobs.js';
import WeWorkRemotelyDesignScraper from '../../weworkremotely/WeWorkRemotelyDesign.js';
import CharityJobCreativeScraper from '../../charity/CharityJobCreative.js';
import WeWorkRemotelyProgrammingScraper from '../../weworkremotely/WeWorkRemotelyProgramming.js';
import WeWorkRemotelyCustomerSupportScraper from '../../weworkremotely/WeWorkRemotelyCustomerSupport.js';
import WeWorkRemotelyProductScraper from '../../weworkremotely/WeWorkRemotelyProduct.js';
import WeWorkRemotelySalesMarketingScraper from '../../weworkremotely/WeWorkRemotelySalesMarketing.js';
import WeWorkRemotelyBusinessManagementScraper from '../../weworkremotely/WeWorkRemotelyBusinessManagement.js';
import WeWorkRemotelyCopywritingScraper from '../../weworkremotely/WeWorkRemotelyCopywriting.js';
import WeWorkRemotelyAllOtherScraper from '../../weworkremotely/WeWorkRemotelyAllOther.js';
import RemoteOKDeveloperScraper from '../../remoteok/RemoteOKDeveloper.js';
import RemoteOKSupportScraper from '../../remoteok/RemoteOKSupport.js';
import RemoteOKMarketingScraper from '../../remoteok/RemoteOKMarketing.js';
import RemoteOKDesignScraper from '../../remoteok/RemoteOKDesign.js';
import RemoteOKProductScraper from '../../remoteok/RemoteOKProduct.js';
import RemoteOKDataScraper from '../../remoteok/RemoteOKData.js';
import RemoteOKSalesScraper from '../../remoteok/RemoteOKSales.js';
import RemoteOKFinanceScraper from '../../remoteok/RemoteOKFinance.js';
import RemoteOKHRScraper from '../../remoteok/RemoteOKHR.js';
import RemoteOKLegalScraper from '../../remoteok/RemoteOKLegal.js';
import RemoteOKOperationsScraper from '../../remoteok/RemoteOKOperations.js';
import RemoteOKWritingScraper from '../../remoteok/RemoteOKWriting.js';
import RemoteOKEducationScraper from '../../remoteok/RemoteOKEducation.js';
import HealthECareersScraper from '../../healthcare/HealthECareers.js';
import JMIRCareersScraper from '../../healthcare/JMIRCareers.js';
import APHACareersScraper from '../../healthcare/APHACareers.js';
import PhysicsTodayMedicalImagingScraper from '../../healthcare/PhysicsTodayMedicalImaging.js';
import RSNACareerConnectScraper from '../../healthcare/RSNACareerConnect.js';
import ASHPCareerPharmScraper from '../../healthcare/ASHPCareerPharm.js';
import ACCCareerCenterScraper from '../../healthcare/ACCCareerCenter.js';
import MedDeviceJobsScraper from '../../healthcare/MedDeviceJobs.js';
import BioTalentJobsScraper from '../../biospace/BioTalentJobs.js';
import BioSpaceRssScraper from '../../biospace/BioSpaceRSS.js';
import BioSpaceDataRssScraper from '../../biospace/BioSpaceDataRSS.js';
import BioSpaceEngineerRssScraper from '../../biospace/BioSpaceEngineerRSS.js';
import BioSpaceSoftwareRssScraper from '../../biospace/BioSpaceSoftwareRSS.js';
import PharmiwebRssScraper from '../../pharmiweb/PharmiwebRSS.js';
import APICCareersScraper from '../../healthcare/APICCareers.js';
import FACSSurgeryCareerConnectionScraper from '../../healthcare/FACSSurgeryCareerConnection.js';
import BuiltInHealthTechScraper from '../../builtin/BuiltInHealthTech.js';
import BuiltInSocialImpactScraper from '../../builtin/BuiltInSocialImpact.js';
import PharmiwebSoftwareRssScraper from '../../pharmiweb/PharmiwebSoftwareRSS.js';
import PharmiwebEngineerRssScraper from '../../pharmiweb/PharmiwebEngineerRSS.js';
import PharmiwebDataRssScraper from '../../pharmiweb/PharmiwebDataRSS.js';
import RemotiveScraper from '../../aggregators/Remotive.js';
import TheMuseScraper from '../../aggregators/TheMuse.js';
import GeneralistIndeedRssScraper from '../../miscScrapers/GeneralistIndeedRSS.js';
import GeneralistCraigslistRssScraper from '../../miscScrapers/GeneralistCraigslistRSS.js';
import UsaJobsScraper from '../../aggregators/USAJobs.js';
import AdzunaScraper from '../../aggregators/Adzuna.js';
import JoobleScraper from '../../aggregators/Jooble.js';
import JoobleV2Scraper from '../../aggregators/JoobleV2.js';
import ReedScraper from '../../aggregators/Reed.js';
import JSearchScraper from '../../aggregators/JSearch.js';
import LinkedInJobsScraper from '../../aggregators/LinkedInJobs.js';
import GetOnBoardScraper from '../../aggregators/GetOnBoard.js';
import ArtJobsScraper from '../../aggregators/ArtJobs.js';
import TradeJobsScraper from '../../miscScrapers/TradeJobs.js';
import MedicalJobsScraper from '../../healthcare/MedicalJobs.js';
import WorkdayScraper from '../../ats/Workday.js';
import ICimsScraper from '../../ats/ICims.js';
import TheirStackScraper from '../../aggregators/TheirStack.js';
import ArbeitsagenturScraper from '../../aggregators/Arbeitsagentur.js';
import HackerNewsWhoIsHiringScraper from '../../aggregators/HackerNewsWhoIsHiring.js';
import scrapedEmployerCache from '../ScrapedEmployerCache.js';
import { logScrapeQualityFlags } from '../ScrapeJobAudit.js';
import { startBackgroundAiEnrichmentJobs } from '../../../utils/BackgroundAiEnrichment.js';
import { startBackgroundGeocodeJobs } from '../../../utils/BackgroundGeocode.js';
import {
  loadComponentJobs,
  readCachesNeedUpdatingRequests,
  resolveCacheRefreshTargets,
  writeCachesNeedUpdatingRequests,
} from '../ScrapeJobCacheNeedUpdating.js';
import {
  DEFAULT_CACHE_TTL_MS,
  ensureCacheDir,
  getFreshCacheAge,
  readAnyCache,
} from '../../db/ScrapedJobsDb.js';
import { isRateLimitedScrapeError, startScraperHttpCacheRun } from '../httpCache/ScraperHttpCache.js';
import {
  buildScrapeLoadDebugStats,
  recordScraperCompletion,
  recordFreshCacheAge,
  recordScraperNewJobs,
  recordScraperRateLimit,
  resetScrapeDebugTelemetry,
  type ScrapeLoadDebugStats,
} from '../ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../ScrapeDescriptionUtils.js';
import type { ScrapedJob } from '../ScrapedJob.js';
import type { ScrapedEmployer } from '../ScrapedEmployer.js';
import type { ScraperComponent } from '../ScrapeJobCacheNeedUpdating.js';
import { dedupeJobsAcrossSources } from '../CrossSourceDedupe.js';
import { removeUnlistedJobs } from '../../db/SourcePurge.js';
import {
  canonicalEmployerName,
  employerHasAnyAiData,
  isBetterAliasEmployer,
  isEmployerNameAliasingEnabled,
} from '../EmployerNameAlias.js';
import {
  COMPONENT_OVERRIDES,
  DEFAULT_LANE_CONCURRENCY,
  SCRAPE_ONLY_COMPONENTS,
  getComponentLane,
  getDisabledReason,
} from './scrapeComponentConfig.js';
import { reportScraperHealth, type ComponentHealthEntry } from '../ScraperHealth.js';
import {
  logScraperEnvDiagnostics,
  normalizeEmployerName,
  shouldRunBackgroundAiInCurrentEnvironment as shouldRunBackgroundAiInCurrentEnv,
  shouldRunBackgroundGeocodeInCurrentEnv,
  shouldScrapeInCurrentEnv,
} from './scrapeRuntime.js';
import type { ScrapeJobsOptions, ScrapeJobsProgress } from './scrapeTypes.js';

const BASE_SCRAPER_COMPONENTS: ScraperComponent[] = [
  {
    name: 'ClimateBase',
    scrapeJobs: () => new ClimateBaseScraperV2().scrapeJobs(),
  },
  {
    name: 'TheirStack',
    scrapeJobs: () => new TheirStackScraper().scrapeJobs(),
  },
  {
    name: 'Greenhouse',
    scrapeJobs: () => new GreenhouseScraper().scrapeJobs(),
  },
  {
    name: 'Lever',
    scrapeJobs: () => new LeverScraper().scrapeJobs(),
  },
  {
    name: 'Ashby',
    scrapeJobs: () => new AshbyScraper().scrapeJobs(),
  },
  {
    name: 'Breezy',
    scrapeJobs: () => new BreezyScraper().scrapeJobs(),
  },
  {
    name: 'Bamboo',
    scrapeJobs: () => new BambooScraper().scrapeJobs(),
  },
  {
    name: 'Workable',
    scrapeJobs: () => new WorkableScraper().scrapeJobs(),
  },
  {
    name: 'WorkableSearch',
    scrapeJobs: () => new WorkableSearchScraper().scrapeJobs(),
  },
  {
    name: 'Teamtailor',
    scrapeJobs: () => new TeamtailorScraper().scrapeJobs(),
  },
  {
    name: 'OracleRecruiting',
    scrapeJobs: () => new OracleRecruitingScraper().scrapeJobs(),
  },
  {
    name: 'Phenom',
    scrapeJobs: () => new PhenomScraper().scrapeJobs(),
  },
  {
    name: 'Eightfold',
    scrapeJobs: () => new EightfoldScraper().scrapeJobs(),
  },
  {
    name: 'SuccessFactors',
    scrapeJobs: () => new SuccessFactorsScraper().scrapeJobs(),
  },
  {
    name: 'Taleo',
    scrapeJobs: () => new TaleoScraper().scrapeJobs(),
  },
  {
    name: 'Paylocity',
    scrapeJobs: () => new PaylocityScraper().scrapeJobs(),
  },
  {
    name: 'UKG',
    scrapeJobs: () => new UkgScraper().scrapeJobs(),
  },
  {
    name: 'JobRoom',
    scrapeJobs: () => new JobRoomScraper().scrapeJobs(),
  },
  {
    name: 'Platsbanken',
    scrapeJobs: () => new PlatsbankenScraper().scrapeJobs(),
  },
  {
    name: 'EURES',
    scrapeJobs: () => new EuresScraper().scrapeJobs(),
  },
  {
    name: 'WorkforceAustralia',
    scrapeJobs: () => new WorkforceAustraliaScraper().scrapeJobs(),
  },
  {
    name: 'JobBank',
    scrapeJobs: () => new JobBankScraper().scrapeJobs(),
  },
  {
    name: 'EdJoin',
    scrapeJobs: () => new EdJoinScraper().scrapeJobs(),
  },
  {
    name: 'SchoolSpring',
    scrapeJobs: () => new SchoolSpringScraper().scrapeJobs(),
  },
  {
    name: 'NYCCityJobs',
    scrapeJobs: () => new NycCityJobsScraper().scrapeJobs(),
    // About 1,800 job pages a second apart the first time; after that only new or changed ones.
    timeoutMs: 60 * 60 * 1000,
    refreshIntervalMs: 2 * 24 * 60 * 60 * 1000,
  },
  {
    name: 'NYSStateJobs',
    scrapeJobs: () => new NysStateJobsScraper().scrapeJobs(),
    // About 1,800 vacancy pages a second apart the first time; after that only new vacancies (the table is read hourly).
    timeoutMs: 60 * 60 * 1000,
  },
  {
    name: 'NAV',
    scrapeJobs: () => new NavFeedScraper().scrapeJobs(),
    // The background sync keeps the ads current (NavFeedSync.ts); a daily run marks the ads we hold as seen.
    timeoutMs: 10 * 60 * 1000,
    refreshIntervalMs: 24 * 60 * 60 * 1000,
  },
  {
    name: 'CalCareers',
    scrapeJobs: () => new CalCareersScraper().scrapeJobs(),
  },
  {
    name: 'MyCareersFuture',
    scrapeJobs: () => new MyCareersFutureScraper().scrapeJobs(),
  },
  {
    name: 'NHSJobs',
    scrapeJobs: () => new NhsJobsScraper().scrapeJobs(),
  },
  {
    name: 'TeachingVacancies',
    scrapeJobs: () => new TeachingVacanciesScraper().scrapeJobs(),
  },
  {
    name: 'HelloWork',
    scrapeJobs: () => new HelloWorkScraper().scrapeJobs(),
  },
  {
    name: 'TaiwanJobs',
    scrapeJobs: () => new TaiwanJobsScraper().scrapeJobs(),
  },
  {
    name: 'Cornerstone',
    scrapeJobs: () => new CornerstoneScraper().scrapeJobs(),
  },
  {
    name: 'APEC',
    scrapeJobs: () => new APECScraper().scrapeJobs(),
  },
  {
    name: 'JazzHR',
    scrapeJobs: () => new JazzHRScraper().scrapeJobs(),
  },
  {
    name: 'CareerPlug',
    scrapeJobs: () => new CareerPlugScraper().scrapeJobs(),
  },
  {
    name: 'Pinpoint',
    scrapeJobs: () => new PinpointScraper().scrapeJobs(),
  },
  {
    name: 'GreetingHR',
    scrapeJobs: () => new GreetingHrScraper().scrapeJobs(),
    // One page per site, then each new posting's own page (cached 30 days), one site at a time per worker.
    timeoutMs: 2 * 60 * 60 * 1000,
  },
  {
    name: 'HRMDirect',
    scrapeJobs: () => new HrmDirectScraper().scrapeJobs(),
    // ~900 sites' lists, then up to 10,000 postings' own pages a run (cached 30 days).
    timeoutMs: 3 * 60 * 60 * 1000,
  },
  {
    name: 'Freshteam',
    scrapeJobs: () => new FreshteamScraper().scrapeJobs(),
    // ~270 sites' lists, then up to 5,000 postings' own pages a run (cached 30 days).
    timeoutMs: 2 * 60 * 60 * 1000,
  },
  {
    name: 'Radancy',
    scrapeJobs: () => new RadancyScraper().scrapeJobs(),
    // Each site's sitemap, then up to 3,000 new job pages a site, one a second per site (pages skip the cache).
    timeoutMs: 3 * 60 * 60 * 1000,
  },
  {
    name: 'HiringThing',
    scrapeJobs: () => new HiringThingScraper().scrapeJobs(),
    // ~2,800 customer sitemaps (once a day), then up to 12,000 new job pages a run, one a second across the platform.
    timeoutMs: 3 * 60 * 60 * 1000,
  },
  {
    name: 'Softgarden',
    scrapeJobs: () => new SoftgardenScraper().scrapeJobs(),
    // ~1,700 site sitemaps (once a day), then up to 10,000 new job pages a run, one a second across the platform.
    timeoutMs: 3 * 60 * 60 * 1000,
  },
  {
    name: 'Homerun',
    scrapeJobs: () => new HomerunScraper().scrapeJobs(),
    // One feed per site on one host, a second apart (HOST_PACING_RULES).
    timeoutMs: 60 * 60 * 1000,
  },
  {
    name: 'GitHubIssues',
    scrapeJobs: () => new GitHubIssuesScraper().scrapeJobs(),
    // Open issues marked good-first-issue / help-wanted, read through GitHub's REST search API at its rate limit (10 requests a minute without a token).
    timeoutMs: 90 * 60 * 1000,
  },
  {
    name: 'EmployerSites',
    scrapeJobs: () => new EmployerSitesScraper().scrapeJobs(),
    // ~780 sites (511 of them ApplicantStack's since 2026-10-10), up to 150 job pages each, one a second per site.
    timeoutMs: 2 * 60 * 60 * 1000,
  },
  {
    name: 'Idealist',
    scrapeJobs: () => new IdealistScraper().scrapeJobs(),
  },
  {
    name: 'ApplicantPro',
    scrapeJobs: () => new ApplicantProScraper().scrapeJobs(),
  },
  {
    name: 'Symplr',
    scrapeJobs: () => new SymplrScraper().scrapeJobs(),
  },
  {
    name: 'HealthcareSource',
    scrapeJobs: () => new HealthcareSourceScraper().scrapeJobs(),
  },
  {
    name: 'AppliTrack',
    scrapeJobs: () => new AppliTrackScraper().scrapeJobs(),
  },
  {
    name: 'BrassRing',
    scrapeJobs: () => new BrassRingScraper().scrapeJobs(),
  },
  {
    name: 'Hireology',
    scrapeJobs: () => new HireologyScraper().scrapeJobs(),
  },
  {
    name: 'PageUp',
    scrapeJobs: () => new PageUpScraper().scrapeJobs(),
  },
  {
    name: 'Jobvite',
    scrapeJobs: () => new JobviteScraper().scrapeJobs(),
  },
  {
    name: 'AdpMyJobs',
    scrapeJobs: () => new AdpMyJobsScraper().scrapeJobs(),
  },
  {
    name: 'Careerjet',
    scrapeJobs: () => new CareerjetScraper().scrapeJobs(),
  },
  {
    name: 'AdpWorkforceNow',
    scrapeJobs: () => new AdpWorkforceNowScraper().scrapeJobs(),
  },
  {
    name: 'Avature',
    scrapeJobs: () => new AvatureScraper().scrapeJobs(),
  },
  {
    name: 'K12JobSpot',
    scrapeJobs: () => new K12JobSpotScraper().scrapeJobs(),
  },
  {
    name: 'ChileBNE',
    scrapeJobs: () => new ChileBneScraper().scrapeJobs(),
  },
  {
    name: 'FranceTravail',
    scrapeJobs: () => new FranceTravailScraper().scrapeJobs(),
  },
  {
    name: 'SmartRecruiters',
    scrapeJobs: () => new SmartRecruitersScraper().scrapeJobs(),
  },
  {
    name: 'BuiltIn',
    scrapeJobs: () => new BuiltInScraper().scrapeJobs(),
  },
  {
    name: 'BuiltInGreenTech',
    scrapeJobs: () => new BuiltInGreenTechScraper().scrapeJobs(),
  },
  {
    name: 'Terra',
    scrapeJobs: () => new TerraScraper().scrapeJobs(),
  },
  {
    name: '80kHours',
    scrapeJobs: () => new EightyKHoursScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOK',
    scrapeJobs: () => new RemoteOKScraper().scrapeJobs(),
  },
  {
    name: 'ArbeitNow',
    scrapeJobs: () => new ArbeitNowScraper().scrapeJobs(),
  },
  {
    name: 'Recruitee',
    scrapeJobs: () => new RecruiteeScraper().scrapeJobs(),
  },
  {
    name: 'Rippling',
    scrapeJobs: () => new RipplingScraper().scrapeJobs(),
  },
  {
    name: 'Personio',
    scrapeJobs: () => new PersonioScraper().scrapeJobs(),
  },
  {
    name: 'Himalayas',
    scrapeJobs: () => new HimalayasScraper().scrapeJobs(),
  },
  {
    name: 'WorkingNomads',
    scrapeJobs: () => new WorkingNomadsScraper().scrapeJobs(),
  },
  {
    name: 'Museum',
    scrapeJobs: () => new MuseumScraper().scrapeJobs(),
  },
  {
    name: 'HigherEdJobs',
    scrapeJobs: () => new HigherEdJobsScraper().scrapeJobs(),
  },
  {
    name: 'TeacherJobs',
    scrapeJobs: () => new TeacherJobsScraper().scrapeJobs(),
  },
  {
    name: 'WorkingAmericaJobs',
    scrapeJobs: () => new WorkingAmericaJobsScraper().scrapeJobs(),
  },
  {
    name: 'JobForGood',
    scrapeJobs: () => new JobForGoodScraper().scrapeJobs(),
  },
  {
    name: 'WorkForGood',
    scrapeJobs: () => new WorkForGoodScraper().scrapeJobs(),
  },
  {
    name: 'GlobalJobs',
    scrapeJobs: () => new GlobalJobsScraper().scrapeJobs(),
  },
  {
    name: 'CharityJob',
    scrapeJobs: () => new CharityJobScraper().scrapeJobs(),
  },
  {
    name: 'EnvironmentJob',
    scrapeJobs: () => new EnvironmentJobScraper().scrapeJobs(),
  },
  {
    name: 'ImpactPool',
    scrapeJobs: () => new ImpactPoolScraper().scrapeJobs(),
  },
  {
    name: 'TechJobsForGood',
    scrapeJobs: () => new TechJobsForGoodScraper().scrapeJobs(),
  },
  {
    name: 'Trellis',
    scrapeJobs: () => new TrellisScraper().scrapeJobs(),
  },
  {
    name: 'EthicalJobs',
    scrapeJobs: () => new EthicalJobsScraper().scrapeJobs(),
  },
  {
    name: 'ImpactOpportunity',
    scrapeJobs: () => new ImpactOpportunityScraper().scrapeJobs(),
  },
  {
    name: 'EscapeTheCity',
    scrapeJobs: () => new EscapeTheCityScraper().scrapeJobs(),
  },
  {
    name: 'CharityPeople',
    scrapeJobs: () => new CharityPeopleScraper().scrapeJobs(),
  },
  {
    name: 'DevNetJobsStandard',
    scrapeJobs: () => new DevNetJobsStandardScraper().scrapeJobs(),
  },
  {
    name: 'DevNetJobsHighlighted',
    scrapeJobs: () => new DevNetJobsHighlightedScraper().scrapeJobs(),
  },
  {
    name: 'DevNetJobsHome',
    scrapeJobs: () => new DevNetJobsHomeScraper().scrapeJobs(),
  },
  {
    name: 'GlobalJobsRSS',
    scrapeJobs: () => new GlobalJobsRssScraper().scrapeJobs(),
  },
  {
    name: 'RemoteCoRSS',
    scrapeJobs: () => new RemoteCoRssScraper().scrapeJobs(),
  },
  {
    name: 'JobicyRSS',
    scrapeJobs: () => new JobicyRssScraper().scrapeJobs(),
  },
  {
    name: 'DynamiteJobsRSS',
    scrapeJobs: () => new DynamiteJobsRssScraper().scrapeJobs(),
  },
  {
    name: 'CharityVolunteerJobs',
    scrapeJobs: () => new CharityVolunteerJobsScraper().scrapeJobs(),
  },
  {
    name: 'CharityVillage',
    scrapeJobs: () => new CharityVillageScraper().scrapeJobs(),
  },
  {
    name: 'IdealistNonprofitJobs',
    scrapeJobs: () => new IdealistNonprofitJobsScraper().scrapeJobs(),
  },
  {
    name: 'IdealistVolunteerOpportunities',
    scrapeJobs: () => new IdealistVolunteerOpportunitiesScraper().scrapeJobs(),
  },
  {
    name: 'ArtsJobs',
    scrapeJobs: () => new ArtsJobsScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyDesign',
    scrapeJobs: () => new WeWorkRemotelyDesignScraper().scrapeJobs(),
  },
  {
    name: 'CharityJobCreative',
    scrapeJobs: () => new CharityJobCreativeScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyProgramming',
    scrapeJobs: () => new WeWorkRemotelyProgrammingScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyCustomerSupport',
    scrapeJobs: () => new WeWorkRemotelyCustomerSupportScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyProduct',
    scrapeJobs: () => new WeWorkRemotelyProductScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelySalesMarketing',
    scrapeJobs: () => new WeWorkRemotelySalesMarketingScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyBusinessManagement',
    scrapeJobs: () => new WeWorkRemotelyBusinessManagementScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyCopywriting',
    scrapeJobs: () => new WeWorkRemotelyCopywritingScraper().scrapeJobs(),
  },
  {
    name: 'WeWorkRemotelyAllOther',
    scrapeJobs: () => new WeWorkRemotelyAllOtherScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKDeveloper',
    scrapeJobs: () => new RemoteOKDeveloperScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKSupport',
    scrapeJobs: () => new RemoteOKSupportScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKMarketing',
    scrapeJobs: () => new RemoteOKMarketingScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKDesign',
    scrapeJobs: () => new RemoteOKDesignScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKProduct',
    scrapeJobs: () => new RemoteOKProductScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKData',
    scrapeJobs: () => new RemoteOKDataScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKSales',
    scrapeJobs: () => new RemoteOKSalesScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKFinance',
    scrapeJobs: () => new RemoteOKFinanceScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKHR',
    scrapeJobs: () => new RemoteOKHRScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKLegal',
    scrapeJobs: () => new RemoteOKLegalScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKOperations',
    scrapeJobs: () => new RemoteOKOperationsScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKWriting',
    scrapeJobs: () => new RemoteOKWritingScraper().scrapeJobs(),
  },
  {
    name: 'RemoteOKEducation',
    scrapeJobs: () => new RemoteOKEducationScraper().scrapeJobs(),
  },
  {
    name: 'HealthECareers',
    scrapeJobs: () => new HealthECareersScraper().scrapeJobs(),
  },
  {
    name: 'JMIRCareers',
    scrapeJobs: () => new JMIRCareersScraper().scrapeJobs(),
  },
  {
    name: 'APHACareers',
    scrapeJobs: () => new APHACareersScraper().scrapeJobs(),
  },
  {
    name: 'PhysicsTodayMedicalImaging',
    scrapeJobs: () => new PhysicsTodayMedicalImagingScraper().scrapeJobs(),
  },
  {
    name: 'RSNACareerConnect',
    scrapeJobs: () => new RSNACareerConnectScraper().scrapeJobs(),
  },
  {
    name: 'ASHPCareerPharm',
    scrapeJobs: () => new ASHPCareerPharmScraper().scrapeJobs(),
  },
  {
    name: 'ACCCareerCenter',
    scrapeJobs: () => new ACCCareerCenterScraper().scrapeJobs(),
  },
  {
    name: 'MedDeviceJobs',
    scrapeJobs: () => new MedDeviceJobsScraper().scrapeJobs(),
  },
  {
    name: 'BioTalentJobs',
    scrapeJobs: () => new BioTalentJobsScraper().scrapeJobs(),
  },
  {
    name: 'BioSpaceRSS',
    scrapeJobs: () => new BioSpaceRssScraper().scrapeJobs(),
  },
  {
    name: 'BioSpaceDataRSS',
    scrapeJobs: () => new BioSpaceDataRssScraper().scrapeJobs(),
  },
  {
    name: 'BioSpaceEngineerRSS',
    scrapeJobs: () => new BioSpaceEngineerRssScraper().scrapeJobs(),
  },
  {
    name: 'BioSpaceSoftwareRSS',
    scrapeJobs: () => new BioSpaceSoftwareRssScraper().scrapeJobs(),
  },
  {
    name: 'PharmiwebRSS',
    scrapeJobs: () => new PharmiwebRssScraper().scrapeJobs(),
  },
  {
    name: 'APICCareers',
    scrapeJobs: () => new APICCareersScraper().scrapeJobs(),
  },
  {
    name: 'FACSSurgeryCareerConnection',
    scrapeJobs: () => new FACSSurgeryCareerConnectionScraper().scrapeJobs(),
  },
  {
    name: 'BuiltInHealthTech',
    scrapeJobs: () => new BuiltInHealthTechScraper().scrapeJobs(),
  },
  {
    name: 'BuiltInSocialImpact',
    scrapeJobs: () => new BuiltInSocialImpactScraper().scrapeJobs(),
  },
  {
    name: 'PharmiwebSoftwareRSS',
    scrapeJobs: () => new PharmiwebSoftwareRssScraper().scrapeJobs(),
  },
  {
    name: 'PharmiwebEngineerRSS',
    scrapeJobs: () => new PharmiwebEngineerRssScraper().scrapeJobs(),
  },
  {
    name: 'PharmiwebDataRSS',
    scrapeJobs: () => new PharmiwebDataRssScraper().scrapeJobs(),
  },
  {
    name: 'Remotive',
    scrapeJobs: () => new RemotiveScraper().scrapeJobs(),
  },
  {
    name: 'TheMuse',
    scrapeJobs: () => new TheMuseScraper().scrapeJobs(),
  },
  {
    name: 'GeneralistIndeedRSS',
    scrapeJobs: () => new GeneralistIndeedRssScraper().scrapeJobs(),
  },
  {
    name: 'GeneralistCraigslistRSS',
    scrapeJobs: () => new GeneralistCraigslistRssScraper().scrapeJobs(),
  },
  {
    name: 'USAJobs',
    scrapeJobs: () => new UsaJobsScraper().scrapeJobs(),
  },
  {
    name: 'Adzuna',
    scrapeJobs: () => new AdzunaScraper().scrapeJobs(),
  },
  {
    name: 'Jooble',
    scrapeJobs: () => new JoobleScraper().scrapeJobs(),
  },
  {
    name: 'JoobleV2',
    scrapeJobs: () => new JoobleV2Scraper().scrapeJobs(),
  },
  {
    name: 'Reed',
    scrapeJobs: () => new ReedScraper().scrapeJobs(),
  },
  {
    name: 'JSearch',
    scrapeJobs: () => new JSearchScraper().scrapeJobs(),
  },
  {
    name: 'LinkedInJobs',
    scrapeJobs: () => new LinkedInJobsScraper().scrapeJobs(),
  },
  {
    name: 'GetOnBoard',
    scrapeJobs: () => new GetOnBoardScraper().scrapeJobs(),
  },
  {
    name: 'ArtJobs',
    scrapeJobs: () => new ArtJobsScraper().scrapeJobs(),
  },
  {
    name: 'TradeJobs',
    scrapeJobs: () => new TradeJobsScraper().scrapeJobs(),
  },
  {
    name: 'MedicalJobs',
    scrapeJobs: () => new MedicalJobsScraper().scrapeJobs(),
  },
  {
    name: 'Workday',
    scrapeJobs: () => new WorkdayScraper().scrapeJobs(),
  },
  {
    name: 'iCIMS',
    scrapeJobs: () => new ICimsScraper().scrapeJobs(),
  },
  {
    name: 'Arbeitsagentur',
    scrapeJobs: () => new ArbeitsagenturScraper().scrapeJobs(),
  },
  {
    name: 'HackerNewsWhoIsHiring',
    scrapeJobs: () => new HackerNewsWhoIsHiringScraper().scrapeJobs(),
  },
];

const SCRAPER_COMPONENTS: ScraperComponent[] = BASE_SCRAPER_COMPONENTS.map((component) => ({
  lane: getComponentLane(component.name),
  ...component,
  ...COMPONENT_OVERRIDES[component.name],
  disabledReason: getDisabledReason(component.name),
}));

const PROGRESS_EMIT_INTERVAL_MS = 15_000;

/** Scraper components in declaration order (the order the pool was built in, which settles ties). */
export function getScraperComponentNames(): string[] {
  return SCRAPER_COMPONENTS.map((component) => component.name);
}

function groupComponentsByLane(components: ScraperComponent[]): ScraperComponent[][] {
  const lanes = new Map<string, ScraperComponent[]>();
  for (const component of components) {
    const lane = component.lane ?? component.name;
    const members = lanes.get(lane) ?? [];
    members.push(component);
    lanes.set(lane, members);
  }
  return Array.from(lanes.values());
}

export async function scrapeJobsMain(options: ScrapeJobsOptions = {}): Promise<{ jobs: ScrapedJob[]; scrapeLoadDebugStats: ScrapeLoadDebugStats }> {
  resetScrapeDebugTelemetry();
  startScraperHttpCacheRun();
  const retainJobs = options.retainJobs !== false;
  const jobs: ScrapedJob[] = [];
  const scrapingEnabled = shouldScrapeInCurrentEnv();
  const jobsByComponent = new Map<string, ScrapedJob[]>();
  const healthEntries: ComponentHealthEntry[] = [];

  // Listeners (live job pool, debug coverage stats) do work proportional to the whole
  // pool; calling them after every one of ~110 sources froze startup once the pool
  // passed a million jobs. Emit the first result right away, then at most every 15s.
  // Each update walks the whole pool (several seconds at 4M+ jobs), so the gap between
  // updates grows with their cost: they never take more than ~10% of the load.
  let nextProgressEmitMs = 0;
  const emitProgress = (force: boolean): void => {
    if (!options.onProgress || (!force && Date.now() < nextProgressEmitMs)) {
      return;
    }
    const startedAtMs = Date.now();
    options.onProgress({
      jobs: jobs.slice(),
      scrapeLoadDebugStats: buildScrapeLoadDebugStats(jobs),
    });
    const tookMs = Date.now() - startedAtMs;
    nextProgressEmitMs = Date.now() + Math.max(PROGRESS_EMIT_INTERVAL_MS, tookMs * 10);
  };

  // Rebuilt in declaration order so the pool is deterministic even though lanes finish in any order.
  const rebuildMainJobPool = (): void => {
    jobs.length = 0;
    for (const component of SCRAPER_COMPONENTS) {
      for (const job of jobsByComponent.get(component.name) ?? []) {
        jobs.push(job);
      }
    }
  };

  console.log('Starting job scraping...');
  logScraperEnvDiagnostics();

  await ensureCacheDir();

  const requestedUpdates = await readCachesNeedUpdatingRequests();
  const { refreshTargets, unknownTargets } = resolveCacheRefreshTargets(requestedUpdates, SCRAPER_COMPONENTS);
  const refreshedTargets = new Set<string>();
  let newJobsScrapedCount = 0;
  // Each finished refresh leaves cachesNeedUpdating.json as soon as it's done, so a run stopped
  // partway resumes with only what's left (npm run reloadCache -- --resume).
  let refreshListWrite: Promise<void> = Promise.resolve();
  const remainingRefreshes = () => Array.from(new Set([
    ...Array.from(refreshTargets).filter((name) => !refreshedTargets.has(name)),
    ...unknownTargets,
  ]));
  const saveRemainingRefreshes = (): Promise<void> => {
    refreshListWrite = refreshListWrite
      .then(() => writeCachesNeedUpdatingRequests(remainingRefreshes()))
      .catch((error) => console.warn('[Scraper] Could not update cachesNeedUpdating.json:', error));
    return refreshListWrite;
  };

  if (refreshTargets.size > 0) {
    console.log(`Force-refresh requested for ${refreshTargets.size} cache(s): ${Array.from(refreshTargets).join(', ')}`);
  }

  if (unknownTargets.length > 0) {
    console.warn(
      `Ignoring unknown entries in cachesNeedUpdating.json: ${unknownTargets.join(', ')}`
    );
  }

  const loadComponent = async (component: ScraperComponent): Promise<void> => {
    const shouldForceRefresh = refreshTargets.has(component.name);
    const startedAtMs = Date.now();
    console.log(`[Scraper] Enter ${component.name}`);
    let componentJobs: ScrapedJob[] = [];
    let health: Omit<ComponentHealthEntry, 'component' | 'jobs' | 'durationMs'> = { status: 'error', newJobs: 0 };

    try {
      const result = await loadComponentJobs(component, {
        // A nearly full disk stops new scrapes (DiskSpace.ts); forced refreshes stay queued for --resume.
        scrapingEnabled: scrapingEnabled && !isDiskNearlyFull(),
        forceRefreshFromSource: shouldForceRefresh,
        retainJobs,
      });
      componentJobs = result.jobs;
      health = { status: result.status ?? 'scraped', detail: result.detail, newJobs: result.newJobsCount };

      if (!result.refreshedFromSource && !shouldForceRefresh) {
        const cacheAge = getFreshCacheAge(component.name, component.refreshIntervalMs ?? DEFAULT_CACHE_TTL_MS);
        if (cacheAge) {
          recordFreshCacheAge(component.name, cacheAge.ageMs, cacheAge.refreshInMs);
        }
      }

      newJobsScrapedCount += result.newJobsCount;
      recordScraperNewJobs(component.name, result.newJobsCount);
      // Sources whose terms require current listings drop what they stopped listing (SourceCompliance.ts).
      if (result.refreshedFromSource) await removeUnlistedJobs(component.name);

      if (shouldForceRefresh && result.refreshedFromSource) {
        refreshedTargets.add(component.name);
        await saveRemainingRefreshes();
      }
    } catch (error) {
      if (isRateLimitedScrapeError(error)) {
        recordScraperRateLimit(component.name);
        console.warn(
          `[Scraper] Rate limited while scraping ${component.name} (${error.status}) on ${error.method} ${error.url}. Using cached jobs.`,
        );
      } else {
        // One broken source must not abort the whole startup load.
        console.error(`[Scraper] ${component.name} failed; using cached jobs instead:`, error);
      }
      health = { status: 'error', detail: String((error as Error)?.message ?? error).slice(0, 300), newJobs: 0 };
      componentJobs = retainJobs ? (await readAnyCache(component.name).catch(() => null)) ?? [] : [];
    } finally {
      recordScraperCompletion(component.name);
      const durationMs = Date.now() - startedAtMs;
      healthEntries.push({ component: component.name, jobs: componentJobs.length, durationMs, ...health });
      console.log(`[Scraper] Exit ${component.name} (${durationMs}ms)`);
    }

    for (const componentJob of componentJobs) {
      componentJob.name = sanitizeJobDescription(componentJob.name);
      componentJob.description = sanitizeJobDescription(componentJob.description);
    }
    jobsByComponent.set(component.name, componentJobs);
    rebuildMainJobPool();
    emitProgress(false);
  };

  // Lanes (one per host) run in parallel; components within a lane run in order.
  const lanes = groupComponentsByLane(SCRAPER_COMPONENTS);
  const laneConcurrency = Math.max(1, Number(process.env.SCRAPE_LANE_CONCURRENCY || DEFAULT_LANE_CONCURRENCY));
  let nextLaneIndex = 0;
  await Promise.all(Array.from({ length: Math.min(laneConcurrency, lanes.length) }, async () => {
    while (nextLaneIndex < lanes.length) {
      const lane = lanes[nextLaneIndex++];
      for (const component of lane) {
        await loadComponent(component);
      }
    }
  }));
  emitProgress(true);

  if (requestedUpdates.length > 0) {
    await saveRemainingRefreshes();
    const remaining = remainingRefreshes();

    if (remaining.length === 0) {
      console.log('All requested cache refreshes completed. Cleared cachesNeedUpdating.json.');
    } else {
      console.warn(
        `Some requested cache refreshes were not completed. Remaining in cachesNeedUpdating.json: ${remaining.join(', ')}`
      );
    }
  }

  if (scrapingEnabled) {
    // Components skipped only because of SCRAPE_ONLY_COMPONENTS say nothing about source health.
    await reportScraperHealth(healthEntries.filter((entry) =>
      SCRAPE_ONLY_COMPONENTS.size === 0 || SCRAPE_ONLY_COMPONENTS.has(entry.component)));
  }

  if (!retainJobs) {
    // The jobs DB and search index hold everything; duplicates, employers, geocoding and AI are
    // handled by the index maintenance pass (src/searchIndex/indexServer.ts).
    if (scrapingEnabled) {
      console.log(`[ScrapeSummary] New jobs scraped from sources: ${newJobsScrapedCount}`);
    }
    return { jobs: [], scrapeLoadDebugStats: buildScrapeLoadDebugStats([]) };
  }

  const seenSourceUrls = new Set<string>();
  let removedUrlDuplicates = 0;
  const componentJobLists: Array<[string, ScrapedJob[]]> = SCRAPER_COMPONENTS.map((component) => {
    const componentJobs = (jobsByComponent.get(component.name) ?? []).filter((job) => {
      const sourceUrl = job.source_url?.trim();
      if (!sourceUrl) {
        return true;
      }
      if (seenSourceUrls.has(sourceUrl)) {
        removedUrlDuplicates += 1;
        return false;
      }
      seenSourceUrls.add(sourceUrl);
      return true;
    });
    return [component.name, componentJobs];
  });

  if (removedUrlDuplicates > 0) {
    console.log(`Removed ${removedUrlDuplicates} duplicate jobs by source_url`);
  }

  const crossSource = dedupeJobsAcrossSources(componentJobLists);
  if (crossSource.removedCount > 0) {
    const breakdown = Array.from(crossSource.removedByComponent.entries())
      .sort((left, right) => right[1] - left[1])
      .slice(0, 12)
      .map(([name, count]) => `${name}=${count}`)
      .join(', ');
    console.log(`Removed ${crossSource.removedCount} cross-source re-listings (kept the employer/primary copy): ${breakdown}`);
  }
  const dedupedJobs = crossSource.jobs;

  logScrapeQualityFlags(dedupedJobs);

  if (shouldRunBackgroundGeocodeInCurrentEnv()) {
    startBackgroundGeocodeJobs(dedupedJobs);
  } else {
    console.log('[BackgroundGeocode] Skipped startup geocoding in production.');
  }

  const employerDatastore = new Map<string, ScrapedEmployer>();
  // Spellings of one company share a single employer object (the one with AI data
  // when there is one), so they show the same AI stats and one AI call covers all
  // of them. See EmployerNameAlias.
  const aliasing = isEmployerNameAliasingEnabled();
  const sharedByCanonicalName = new Map<string, ScrapedEmployer>();
  const shareEmployer = (employer: ScrapedEmployer): void => {
    const canonical = aliasing ? canonicalEmployerName(employer.name) : '';
    if (!canonical) return;
    const current = sharedByCanonicalName.get(canonical);
    if (!current || isBetterAliasEmployer(employer, current)) {
      sharedByCanonicalName.set(canonical, employer);
    }
  };
  for (const cachedEmployer of scrapedEmployerCache.getAllCachedEmployers()) {
    const key = normalizeEmployerName(cachedEmployer.name);
    if (!key) {
      continue;
    }
    employerDatastore.set(key, cachedEmployer);
    shareEmployer(cachedEmployer);
  }

  let aliasedJobCount = 0;
  for (const job of dedupedJobs) {
    const employerName = String(job.company_name ?? '').trim() || 'Unknown Employer';
    const employerKey = normalizeEmployerName(employerName);
    if (!employerKey) {
      continue;
    }

    let employer = employerDatastore.get(employerKey);
    if (aliasing && !employerHasAnyAiData(employer)) {
      const shared = sharedByCanonicalName.get(canonicalEmployerName(employerName));
      if (shared && shared !== employer) {
        employer = shared;
        aliasedJobCount += 1;
      }
    }
    if (!employer) {
      employer = {
        name: employerName,
        ai_summary: '',
        ai_red_flag_summary: '',
        ai_score: 0,
        ai_red_flag_score: 0,
        ai_impact_summary: '',
        ai_impact_score: 0,
        employeeQualityOfLifeScore: 0,
        employeeQualityOfLifeSummary: '',
      };
      employerDatastore.set(employerKey, employer);
      shareEmployer(employer);
    }

    job.scrapedEmployer = employer;
  }
  if (aliasedJobCount > 0) {
    console.log(`[EmployerAlias] ${aliasedJobCount} job(s) share an employer record with another spelling of their company name.`);
  }

  scrapedEmployerCache.setCachedEmployers(Array.from(employerDatastore.values()));

  const employers = Array.from(employerDatastore.values());
  const totalEmployers = employers.length;

  const hasAuditData = (employer: ScrapedEmployer): boolean =>
    employer.ai_score > 0 ||
    employer.ai_red_flag_score > 0 ||
    String(employer.ai_summary ?? '').trim().length > 0 ||
    String(employer.ai_red_flag_summary ?? '').trim().length > 0;

  const hasImpactData = (employer: ScrapedEmployer): boolean =>
    employer.ai_impact_score > 0 || String(employer.ai_impact_summary ?? '').trim().length > 0;

  const hasQualityOfLifeData = (employer: ScrapedEmployer): boolean =>
    employer.employeeQualityOfLifeScore > 0 ||
    String(employer.employeeQualityOfLifeSummary ?? '').trim().length > 0;

  let auditEmployerCount = 0;
  let impactEmployerCount = 0;
  let qualityOfLifeEmployerCount = 0;
  for (const employer of employers) {
    if (hasAuditData(employer)) {
      auditEmployerCount += 1;
    }
    if (hasImpactData(employer)) {
      impactEmployerCount += 1;
    }
    if (hasQualityOfLifeData(employer)) {
      qualityOfLifeEmployerCount += 1;
    }
  }

  const toPercent = (count: number): string => {
    if (totalEmployers === 0) {
      return '0.0';
    }
    return ((count / totalEmployers) * 100).toFixed(1);
  };

  console.log(
    [
      'Employer AI data coverage after load:',
      `audit ${auditEmployerCount}/${totalEmployers} (${toPercent(auditEmployerCount)}%)`,
      `impact ${impactEmployerCount}/${totalEmployers} (${toPercent(impactEmployerCount)}%)`,
      `qualityOfLife ${qualityOfLifeEmployerCount}/${totalEmployers} (${toPercent(qualityOfLifeEmployerCount)}%)`,
    ].join(' ')
  );

  if (shouldRunBackgroundAiInCurrentEnv()) {
    startBackgroundAiEnrichmentJobs(dedupedJobs);
  } else {
    console.log('[BackgroundAI] Skipped startup AI enrichment in current environment.');
  }

  const uniqueEmployers = new Set<string>();
  for (const job of dedupedJobs) {
    const normalizedEmployer = String(job.company_name ?? '').trim().toLowerCase();
    if (normalizedEmployer.length > 0) {
      uniqueEmployers.add(normalizedEmployer);
    }
  }

  const scrapeLoadDebugStats = buildScrapeLoadDebugStats(dedupedJobs);

  for (const summary of scrapeLoadDebugStats.scraperSummaries ?? []) {
    console.log(
      `[ScrapeSourceSummary] source=${summary.label} stopReason=${JSON.stringify(summary.stopReason)} rateLimited=${summary.rateLimited} newJobs=${summary.newJobs} newPages=${summary.newPages} cachedPages=${summary.cachedPages} alreadyInDatabase=${summary.alreadyInDatabase}${summary.cacheAgeMs === undefined ? '' : ` cacheAgeMs=${summary.cacheAgeMs} refreshInMs=${summary.cacheRefreshInMs}`}`,
    );
  }

  if (scrapingEnabled) {
    console.log(`[ScrapeSummary] New jobs scraped from sources: ${newJobsScrapedCount}`);
  }

  console.log(
    [
      '[ScrapeDebug]',
      `jobs cache=${scrapeLoadDebugStats.jobsFromCacheCount} (${scrapeLoadDebugStats.jobsFromCachePct.toFixed(1)}%)`,
      `source=${scrapeLoadDebugStats.jobsFromSourceCount} (${scrapeLoadDebugStats.jobsFromSourcePct.toFixed(1)}%)`,
      `url-cache hit=${scrapeLoadDebugStats.urlCache.hits} (${scrapeLoadDebugStats.urlCache.hitPct.toFixed(1)}%)`,
      `miss=${scrapeLoadDebugStats.urlCache.misses} (${scrapeLoadDebugStats.urlCache.missPct.toFixed(1)}%)`,
    ].join(' '),
  );

  console.log(`Total jobs collected: ${dedupedJobs.length} from ${uniqueEmployers.size} unique employers`)
  return { jobs: dedupedJobs, scrapeLoadDebugStats };
}
