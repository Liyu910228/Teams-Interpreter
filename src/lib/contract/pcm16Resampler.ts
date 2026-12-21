/**
 * 24 kHz → 16 kHz, streamed (ruling 12): every three input samples give
 * two — the first as it is, the second the mean of the next two, which is
 * linear interpolation at steps of 1.5. The old code did this arithmetic
 * per chunk, resetting the phase and flooring the count, so a 2 048-sample
 * chunk lost a sample every third chunk (survey §1.18.10); here what does
 * not fill a group of three waits for the next chunk.
 */
export class Resampler {
  private carry: number[] = [];

  push(pcm: Int16Array): Int16Array {
    const held = this.carry;
    const total = held.length + pcm.length;
    const at = (i: number) => (i < held.length ? held[i] : pcm[i - held.length]);
    const groups = Math.floor(total / 3);
    const out = new Int16Array(groups * 2);
    for (let g = 0; g < groups; g++) {
      out[2 * g] = at(3 * g);
      out[2 * g + 1] = Math.round((at(3 * g + 1) + at(3 * g + 2)) / 2);
    }
    const rest: number[] = [];
    for (let i = groups * 3; i < total; i++) rest.push(at(i));
    this.carry = rest;
    return out;
  }

  /** Drops what waits for a group (under three input samples, 125 µs): a turn's end. */
  reset(): void {
    this.carry = [];
  }
}
