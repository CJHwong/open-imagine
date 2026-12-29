// How long a lyric is for the model in use, and the most that model takes. Both song pages read it.

// What Python's east_asian_width calls wide, so the page and the YuE2 gateway count alike.
const DENSE = /[\u1100-\u115F\u2329\u232A\u2E80-\u303E\u3041-\u3247\u3250-\u4DBF\u4E00-\uA4C6\uA960-\uA97C\uAC00-\uD7A3\uF900-\uFAD9\uFE10-\uFE19\uFE30-\uFE6B\uFF01-\uFF60\uFFE0-\uFFE6\u{16FE0}-\u{1B2FB}\u{1F300}-\u{1FAF8}\u{20000}-\u{323AF}]/gu;
const whole = figure => Math.ceil(figure - 1e-9);   // a sum of fractions can land a hair above the limit it equals

/** The count and the limit to show, in Unicode characters as the API counts them. A model that
    sings less of a script with a syllable per character has a second limit. Whichever script
    costs more sets the limit shown, and the other script counts at its own weight. */
export function lyricLength(text, can) {
  const total = [...text].length, most = can?.max_lyrics_characters || 0, fewer = can?.max_dense_lyrics_characters;
  if (!fewer) return {count: total, limit: most};
  const dense = (text.match(DENSE) || []).length, plain = total - dense;
  return dense * most > plain * fewer ? {count: whole(dense + plain * fewer / most), limit: fewer} : {count: whole(plain + dense * most / fewer), limit: most};
}
