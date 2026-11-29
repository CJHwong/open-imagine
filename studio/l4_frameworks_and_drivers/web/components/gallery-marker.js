import {html} from '/page/vendor/lit.js';
import {t} from '../lib/i18n.js';

// The pencil loop, one hand-drawn stroke that overlaps where it closes. It is
// drawn once, on the redraw that picks a frame, and not on every redraw.
export function pencilLoop(draw = false) {
  return html`<svg class="mark${draw ? ' draw' : ''}" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path pathLength="1" d="M58 5 C80 5 97 16 98 44 C99 74 84 95 52 96 C20 97 3 80 2 52 C1 24 18 7 44 4 C52 3 62 4 70 7"></path></svg>`;
}

// A starred result keeps its place through Clear all. The mark is one glance,
// and the name carries it for assistive tech; the tile itself is the button.
export function starMark() {
  return html`<span class="gallery-star" role="img" aria-label=${t('gallery.starred')}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17.5l-5.4 2.9 1-6.1L3.2 10l6.1-.9z"></path></svg></span>`;
}

// The bars say it. A word in a narrow tile wraps, and in Chinese it wraps worst; the
// status role and its name carry the meaning for assistive tech.
export function playingMark() {
  return html`<span class="music-playing-mark" role="status" aria-label=${t('gallery.playing.aria')}><span class="music-playing-bars" aria-hidden="true"><i></i><i></i><i></i></span></span>`;
}
