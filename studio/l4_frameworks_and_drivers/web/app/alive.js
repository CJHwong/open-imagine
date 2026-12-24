// Clips in the gallery move by themselves while they are in sight, without sound. A few at a time, so the page stays light.
import {calm} from './motion.js';
const small = matchMedia('(max-width: 760px), (pointer: coarse)'), most = () => small.matches ? 2 : 5, seen = new Map();   // tile: its film, or null while it waits for a turn
const wanted = () => localStorage.moving !== 'off' && !calm() && !navigator.connection?.saveData;
function start(tile) {
  const film = document.createElement('video');
  Object.assign(film, {src: tile.film(), muted: true, loop: true, playsInline: true});
  film.addEventListener('playing', () => film.classList.add('in'), {once: true});
  tile.querySelector('.open').append(film);
  seen.set(tile, film);
  film.play().catch(error => { if (error.name !== 'AbortError') console.warn('No preview:', error.message); });
}
function rest(tile) { const film = seen.get(tile); if (!film) return; film.pause(); film.removeAttribute('src'); film.load(); film.remove(); seen.set(tile, null); }
/** Gives the turns to the clips in sight, or to the one under the pointer when they do not move by themselves. */
export function wake() {
  const away = document.body.classList.contains('staged') || document.hidden || !!document.querySelector('dialog[open]') || small.matches && !!document.querySelector(':popover-open:not(#tip)'), turns = away ? [] : [...seen.keys()].filter(tile => tile.isConnected && (wanted() || tile.matches(':hover'))).slice(0, most());
  for (const tile of seen.keys()) { if (!turns.includes(tile)) rest(tile); else if (!seen.get(tile)) start(tile); }
}
let soon = 0;   // a film starts when the scroll rests, not while tiles rush past
const watch = new IntersectionObserver(all => { for (const {target, isIntersecting} of all) { if (isIntersecting) { if (!seen.has(target)) seen.set(target, null); } else { rest(target); seen.delete(target); } } clearTimeout(soon); soon = setTimeout(wake, small.matches ? 350 : 60); }, {threshold: .35});
export function living(tile, film) {
  tile.film = film;
  watch.observe(tile);
  tile.addEventListener('pointerenter', wake);
  tile.addEventListener('pointerleave', () => setTimeout(wake));
}
new MutationObserver(wake).observe(document.body, {attributes: true, attributeFilter: ['class']});
document.addEventListener('visibilitychange', wake);
for (const name of ['toggle', 'close']) document.addEventListener(name, event => { if (event.target.id !== 'tip') wake(); }, true);
