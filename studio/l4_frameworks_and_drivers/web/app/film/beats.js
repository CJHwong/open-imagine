// Where the beats of a song are, measured from its sound. No model. A sound without a steady beat gives none.
const RATE = 100, SLOWEST = 60, FASTEST = 190, USUAL = 120, STEADY = 1, REPEATS = .12, TIGHT = 100;

/** How much louder each moment is than the one before, in low, middle and high sounds. */
function onsets(buffer) {
  const sound = buffer.getChannelData(0), hop = Math.round(buffer.sampleRate / RATE), count = Math.floor(sound.length / hop), rises = new Float32Array(count);
  const pull = hertz => 1 - Math.exp(-2 * Math.PI * hertz / buffer.sampleRate), slow = pull(160), fast = pull(2500), last = [0, 0, 0];
  let low = 0, middle = 0;
  for (let at = 0; at < count; at++) {
    const sums = [0, 0, 0];
    for (let index = at * hop; index < (at + 1) * hop; index++) { const now = sound[index]; low += slow * (now - low); middle += fast * (now - middle); sums[0] += low * low; sums[1] += (middle - low) ** 2; sums[2] += (now - middle) ** 2; }
    sums.forEach((sum, band) => { const level = Math.log1p(1000 * Math.sqrt(sum / hop)); rises[at] += Math.max(0, level - last[band]); last[band] = level; });
  }
  const mean = rises.reduce((sum, one) => sum + one, 0) / count, spread = Math.sqrt(rises.reduce((sum, one) => sum + (one - mean) ** 2, 0) / count) || 1;
  return rises.map(one => (one - mean) / spread);
}
/** The gap between beats that repeats best, near an everyday tempo when two fit as well. */
function gapOf(rises) {
  const score = gap => { let sum = 0; for (let at = gap; at < rises.length; at++) sum += rises[at] * rises[at - gap]; return sum / (rises.length - gap); };
  let best = [0, 0, 0];
  for (let gap = Math.floor(RATE * 60 / FASTEST); gap <= Math.ceil(RATE * 60 / SLOWEST); gap++) { const plain = score(gap), value = plain * Math.exp(-.5 * (Math.log2(gap / (RATE * 60 / USUAL)) / .9) ** 2); if (value > best[0]) best = [value, gap, plain]; }
  return best[2] > REPEATS ? best[1] : 0;
}
export function beatsOf(buffer) {
  const rises = onsets(buffer), gap = gapOf(rises);
  if (!gap || rises.length < gap * 8) return [];
  const total = new Float32Array(rises.length), from = new Int32Array(rises.length).fill(-1);
  for (let at = 0; at < rises.length; at++) {
    let best = 0;
    for (let back = Math.round(gap / 2); back <= gap * 2 && back <= at; back++) { const value = total[at - back] - TIGHT * Math.log(back / gap) ** 2; if (value > best) { best = value; from[at] = at - back; } }
    total[at] = rises[at] + best;
  }
  let at = total.length - gap;
  for (let index = at; index < total.length; index++) if (total[index] > total[at]) at = index;
  const found = [];
  for (; at >= 0; at = from[at]) found.unshift(at);
  const strong = found.reduce((sum, one) => sum + Math.max(rises[one], rises[one - 1] ?? 0, rises[one + 1] ?? 0), 0) / found.length;
  return strong < STEADY ? [] : found.map(one => one / RATE);
}
