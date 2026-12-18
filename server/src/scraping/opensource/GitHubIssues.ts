import { fetchAllGitHubIssues } from './GitHubIssuesAPI.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { scrapeLog } from '../core/ScrapeLog.js';

export default class GitHubIssuesScraper {
  async scrapeJobs(): Promise<ScrapedJob[]> {
    try {
      return await fetchAllGitHubIssues();
    } catch (error) {
      scrapeLog.error('Error reading GitHub issues:', error);
      return [];
    }
  }
}
