import { fetchAllGitHubProjects } from './GitHubProjectsAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class GitHubProjectsScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllGitHubProjects();
    } catch (error) {
      scrapeLog.error('Error reading GitHub projects:', error);
      return [];
    }
  }
}
