/**
 * Shared limits for geocoding provider calls.
 *
 * Without a timeout, a request whose connection is never answered holds its
 * socket forever; with tens of thousands of lookups that exhausted the
 * machine's ephemeral ports and took all networking (DNS included) down.
 */
export const GEOCODE_REQUEST_TIMEOUT_MS = 10_000;

// OpenStreetMap's Nominatim usage policy allows at most one request per second.
const NOMINATIM_MIN_INTERVAL_MS = 1_100;
let nextNominatimSlotMs = 0;

/** Resolves when this caller may send its Nominatim request (callers are spaced ≥1.1s apart). */
export function waitForNominatimSlot(): Promise<void> {
  const now = Date.now();
  const slotMs = Math.max(now, nextNominatimSlotMs);
  nextNominatimSlotMs = slotMs + NOMINATIM_MIN_INTERVAL_MS;
  return new Promise((resolve) => setTimeout(resolve, slotMs - now));
}
