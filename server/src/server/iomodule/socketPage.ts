// One message asks for one page of results (2026-10-06 security audit). Without start and end, or with end <= start, the
// searches return their whole ranked set: for an empty Companies search that was every employer (about 300,000, each
// with its AI summary), built and sent for one small message. The client asks for 100 at a time.
export const MAX_SOCKET_PAGE = 200;

/** The payload with a page of at most MAX_SOCKET_PAGE results from its start (the first page when it names none). */
export function withBoundedPage<T extends { start?: number; end?: number }>(payload: T): T {
  const start = Number.isInteger(payload?.start) && Number(payload.start) >= 0 ? Number(payload.start) : 0;
  const end = Number.isInteger(payload?.end) && Number(payload.end) > start ? Math.min(Number(payload.end), start + MAX_SOCKET_PAGE) : start + MAX_SOCKET_PAGE;
  return { ...payload, start, end };
}

// A page of results as the client gets it (2026-10-06, first search time): without each job's `scrapedEmployer`, a copy of
// its employer's summaries the client never reads (16% of a page) and that `aiPayload` already carries; and each employer's
// `aiPayload` once, in `aiPayloads`, which a job names by `aiPayloadRef` (a page of 100 jobs came from 20 employers, and the
// payloads were 73% of its 2.4 MB). The client puts each back on its jobs as the page arrives (App.tsx onSearchResults).
// 2026-10-17 (the server optimizer; the owner approved it: "5: yes"): an employer's cited sources were half of each page
// (500 KB of a 1 MB, 100-job page), and only a citation popover or a summary's sources list shows them. The page now names
// the numbers of the sources cited (`sourceNumbers`, so every marker and "Sources · N" line is drawn as before) and the
// employer they're from (`sourcesOf`); the client asks for them ('employer:sources', ioOnEmployerSources.ts) when one
// opens, and keeps them for the session. Payloads elsewhere (job pages, the companies tab, the HTTP API) keep them inline,
// as does this page with INLINE_CITATION_SOURCES=true.
function withSourcesByReference(payload: Record<string, unknown>, employerName: unknown): Record<string, unknown> {
  const sources = payload.sources;
  const name = typeof employerName === 'string' ? employerName.trim() : '';
  if (!Array.isArray(sources) || sources.length === 0 || !name || process.env.INLINE_CITATION_SOURCES === 'true') return payload;
  const { sources: _inline, ...rest } = payload;
  return { ...rest, sourceNumbers: sources.map((source: { n: number }) => source.n), sourcesOf: name };
}

export function forClient<T extends { results: Array<{ job?: unknown; aiPayload?: unknown }> }>(response: T): T & { aiPayloads?: Record<string, unknown> } {
  const aiPayloads: Record<string, unknown> = {};
  const refByObject = new Map<unknown, string>();
  const refByText = new Map<string, string>();
  const results = response.results.map((wrapper) => {
    let out: Record<string, unknown> = wrapper as Record<string, unknown>;
    const job = wrapper.job as { scrapedEmployer?: { name?: unknown } } | undefined;
    if (job && job.scrapedEmployer !== undefined) {
      const { scrapedEmployer: _copy, ...rest } = job;
      out = { ...out, job: rest };
    }
    const payload = wrapper.aiPayload;
    if (payload && typeof payload === 'object') {
      let ref = refByObject.get(payload);
      if (!ref) {
        const sent = withSourcesByReference(payload as Record<string, unknown>, job?.scrapedEmployer?.name);
        const text = JSON.stringify(sent);
        ref = refByText.get(text);
        if (!ref) {
          ref = `p${refByText.size}`;
          refByText.set(text, ref);
          aiPayloads[ref] = sent;
        }
        refByObject.set(payload, ref);
      }
      const { aiPayload: _payload, ...rest } = out;
      out = { ...rest, aiPayloadRef: ref };
    }
    return out;
  });
  return { ...response, results: results as T['results'], ...(refByText.size ? { aiPayloads } : {}) };
}
