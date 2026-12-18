import { ScrapedEmployer } from "./ScrapedEmployer.js";

export interface JobLocationCoordinate {
  label: string;
  lat: number;
  lon: number;
}

export interface ScrapedJob {
  name: string;
  company_name: string;
  location: string;
  remote: string;
  location_lon: number;
  location_lat: number;
  location_coordinates?: JobLocationCoordinate[];
  description: string;
  type: string;
  source: string;
  source_url: string;
  posted: string | Date;
  impact_number: number;
  audit_number: number;
  audit_text: string;
  tags: string[];
  
  scrapedEmployer?: ScrapedEmployer;
}

