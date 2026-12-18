// UTF-8 text read as Windows-1252 somewhere upstream ("Â£22 - Â£24 per hour", "Iâ€™m", "cafÃ©"), put back. RemoteOK's
// API sends most of its postings this way (about 3 in 4 of those sampled, 2026-10-05), so the salary parser read nothing
// from "Â£22" (the salaries yardstick, experiments/2026-10-05_salaries_baseline.ipynb). Only text showing the unmistakable
// signs is touched, each run of such characters is decoded on its own, and a run is kept only when it is valid UTF-8, so
// text around it (and genuine "Ã" or "â") stays as it is.

// Windows-1252's characters in 0x80-0x9F, by the byte they stand for.
const CP1252: Record<string, number> = {
  '€': 0x80, '‚': 0x82, 'ƒ': 0x83, '„': 0x84, '…': 0x85, '†': 0x86, '‡': 0x87, 'ˆ': 0x88,
  '‰': 0x89, 'Š': 0x8a, '‹': 0x8b, 'Œ': 0x8c, 'Ž': 0x8e, '‘': 0x91, '’': 0x92, '“': 0x93,
  '”': 0x94, '•': 0x95, '–': 0x96, '—': 0x97, '˜': 0x98, '™': 0x99, 'š': 0x9a, '›': 0x9b,
  'œ': 0x9c, 'ž': 0x9e, 'Ÿ': 0x9f,
};
const CONTINUATION = String.raw`[\u0080-¿€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ]`;
// A lead byte of a 2-, 3- or 4-byte sequence, then its continuation bytes.
const RUN = new RegExp(String.raw`[Â-ß]${CONTINUATION}|[à-ï]${CONTINUATION}{2}|[ð-ô]${CONTINUATION}{3}`, 'gu');
// "Ã©", "Â£", "â€", or a lead byte before a C1 control character (U+0080-U+009F never occurs in real text: RemoteOK's
// "Weâ\u0080\u0099re"). Other garbling (Mac Roman's "‚Ä¢" for "•") isn't this kind.
const SIGNATURE = /[ÂÃ][\u0080-¿]|â€|[Â-ô][\u0080-\u009F]/u;
const decoder = new TextDecoder('utf-8', { fatal: true });

function byteOf(char: string): number | undefined {
  const code = char.charCodeAt(0);
  return code <= 0xff ? code : CP1252[char];
}

/** The text with each run of UTF-8 bytes shown as Windows-1252 characters decoded back. */
export function repairMojibake(text: string): string {
  if (!text || !SIGNATURE.test(text)) return text;
  return text.replace(RUN, (run) => {
    const bytes = [...run].map(byteOf);
    if (bytes.some((byte) => byte === undefined)) return run;
    try {
      return decoder.decode(Uint8Array.from(bytes as number[]));
    } catch {
      return run;
    }
  });
}
