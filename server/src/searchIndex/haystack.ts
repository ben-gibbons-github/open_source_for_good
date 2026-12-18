// Per-job haystack records stored in the DB. Decoded, they are one Uint32Array:
//   [H, search ids...,  job segment,  title segment,  E, exact title ids...]
// where each segment is [count, docLength, ids..., freqs...] (the JobTokenRecord layout) and the
// exact title ids are the title's words before stemming (so "accountant" can outrank "account").
// On disk ids are sorted, so they're stored as varint gaps and frequencies as varints: ~2.5x smaller
// than raw 4-byte ids.

export interface TokenSegment { ids: number[]; freqs: number[]; docLength: number }

class VarintWriter {
  private bytes = new Uint8Array(256);
  private length = 0;

  write(value: number): void {
    if (this.length + 5 > this.bytes.length) {
      const grown = new Uint8Array(this.bytes.length * 2);
      grown.set(this.bytes);
      this.bytes = grown;
    }
    let remaining = value >>> 0;
    while (remaining >= 0x80) {
      this.bytes[this.length++] = (remaining & 0x7f) | 0x80;
      remaining >>>= 7;
    }
    this.bytes[this.length++] = remaining;
  }

  writeGaps(sortedIds: readonly number[]): void {
    let previous = 0;
    for (const id of sortedIds) {
      this.write(id - previous);
      previous = id;
    }
  }

  toBuffer(): Buffer {
    return Buffer.from(this.bytes.buffer, this.bytes.byteOffset, this.length);
  }
}

export function encodeHaystack(
  searchIds: readonly number[],
  jobSegment: TokenSegment,
  titleSegment: TokenSegment,
  exactTitleIds: readonly number[],
): Buffer {
  const writer = new VarintWriter();
  writer.write(searchIds.length);
  writer.writeGaps(searchIds);
  for (const segment of [jobSegment, titleSegment]) {
    writer.write(segment.ids.length);
    writer.write(segment.docLength);
    writer.writeGaps(segment.ids);
    for (const freq of segment.freqs) writer.write(freq);
  }
  writer.write(exactTitleIds.length);
  writer.writeGaps(exactTitleIds);
  return writer.toBuffer();
}

/**
 * Back to the in-memory JobTokenRecord layout. Searches decode thousands of these, so it writes
 * straight into one typed array (every value takes at least a byte, so byte length bounds the count).
 */
export function decodeHaystack(bytes: Uint8Array): Uint32Array {
  const out = new Uint32Array(bytes.length);
  let position = 0;
  let length = 0;
  // Varints are at most 5 bytes for 32-bit values; ids stay far below 2^32.
  const read = (): number => {
    let byte = bytes[position++];
    if (byte < 0x80) return byte;
    let value = byte & 0x7f;
    let shift = 7;
    for (;;) {
      byte = bytes[position++];
      value += (byte & 0x7f) * 2 ** shift;
      if (byte < 0x80) return value;
      shift += 7;
    }
  };
  const readGaps = (count: number): void => {
    let previous = 0;
    for (let index = 0; index < count; index += 1) {
      previous += read();
      out[length++] = previous;
    }
  };
  const searchCount = read();
  out[length++] = searchCount;
  readGaps(searchCount);
  for (let segment = 0; segment < 2; segment += 1) {
    const count = read();
    out[length++] = count;
    out[length++] = read();
    readGaps(count);
    for (let index = 0; index < count; index += 1) out[length++] = read();
  }
  const exactCount = read();
  out[length++] = exactCount;
  readGaps(exactCount);
  // Records stay alive in cached search results: keep an exact-size copy, not a view of the bigger buffer.
  return out.slice(0, length);
}

/** Offsets into a decoded record. */
export function haystackOffsets(record: Uint32Array): { searchCount: number; job: number; title: number; exactTitle: number } {
  const searchCount = record[0];
  const job = 1 + searchCount;
  const title = job + 2 + record[job] * 2;
  const exactTitle = title + 2 + record[title] * 2;
  return { searchCount, job, title, exactTitle };
}
