import axios from 'axios';

import { GEOCODE_REQUEST_TIMEOUT_MS, waitForNominatimSlot } from './geocodeRequestLimits.js';

import type { LatLonPair } from '../NameToLonLatCache.js';
import { SITE_USER_AGENT } from '../../scraping/core/httpCache/ScraperIdentity.js';

/**
 * OpenStreetMap Nominatim - free, reliable, no API key required.
 */
export async function nominatimStrategy(placeName: string): Promise<LatLonPair> {
  await waitForNominatimSlot();
  const response = await axios.get('https://nominatim.openstreetmap.org/search', {
    timeout: GEOCODE_REQUEST_TIMEOUT_MS,
    params: {
      q: placeName,
      format: 'json',
      limit: 1,
    },
    headers: {
      'User-Agent': SITE_USER_AGENT,
    },
  });

  if (!response.data || response.data.length === 0) {
    throw new Error(`No results found for location: ${placeName}`);
  }

  const result = response.data[0];
  return {
    lat: parseFloat(result.lat),
    lon: parseFloat(result.lon),
  };
}
