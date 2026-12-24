// Hearing a sound where it lies, in the gallery or among the examples. One at a time.
import {icon, el, state, toast} from './base.js';
let now = null;
const starters = new WeakMap();   // what a play button plays, for a sound that is carried on in its card
const removed = id => id && !state.items.some(item => item.id === id);
function stop() { if (!now) return; const {sound, button, draw, away} = now; now = null; sound.pause(); sound.remove(); button.replaceChildren(icon('play')); button.classList.remove('on'); button.title = 'Listen'; away?.(false); draw(-1); }
export {stop as quiet};
/** The card of a carried sound may leave the page (another result covers it, or a filter hides it). It plays on, and `away` says so. */
function follow(mine) {
  if (now !== mine) return;
  const {sound, button, draw, away} = mine, gone = !button.isConnected;
  if (gone && (!away || removed(mine.id))) { stop(); return; }
  if (gone !== !!mine.gone) { mine.gone = gone; away(gone); }
  if (sound.duration) draw(sound.currentTime / sound.duration);
  requestAnimationFrame(() => follow(mine));
}
function begin(button, draw, sound, away, id = button.closest('[data-id]')?.dataset.id) {
  stop();
  const mine = now = {sound, button, draw, away, id};
  button.replaceChildren(icon('pause')); button.classList.add('on'); button.title = 'Pause';
  sound.onended = () => { if (now === mine) stop(); };
  return mine;
}
/** A round play button. draw(part) gets how much was heard, 0 to 1, and -1 when it stops. */
export function hearButton(label, source, draw) {
  const button = el('button', {type: 'button', className: 'hear', title: 'Listen', 'aria-label': `Listen: ${label}`, onclick() {
    if (now?.button === button) { stop(); return; }
    const mine = begin(button, draw, new Audio(source()));
    mine.sound.play().then(() => follow(mine), error => { if (now !== mine) return; stop(); toast(error.message); });
  }}, icon('play'));
  starters.set(button, {source, draw});
  return button;
}
/** The viewer closes and its sound goes on in the card. It is the same player, so nothing is heard of it. A card that is not in the page gets `away`. */
export function playOn(id, button, sound, away) {
  const mine = begin(button || el('button'), starters.get(button)?.draw || (() => {}), sound, away, id);
  follow(mine);
}
/** Its card is opened: the viewer takes the player back and the sound never stops. Null when something else, or nothing, plays. */
export function takeBack(id) {
  if (!now || now.id !== id) return null;
  const {sound, button, draw, away} = now;
  now = null;
  sound.onended = null;
  button.replaceChildren(icon('play')); button.classList.remove('on'); button.title = 'Listen';
  away?.(false); draw(-1);
  return sound;
}
const once = (node, name) => new Promise((good, bad) => { node.addEventListener(name, good, {once: true}); node.addEventListener('error', () => bad(node.error), {once: true}); });
/**
 * Goes on in a card with a sound that is already heard from somewhere else. `at` tells where that one is, in seconds, or null once it was stopped.
 * The new one starts without sound, is brought level, and only then takes over. True when it did.
 */
export async function carryOn(button, at, away) {
  const {source, draw} = starters.get(button), sound = new Audio(source());
  sound.volume = 0;
  if (sound.readyState < 1) await once(sound, 'loadedmetadata');
  if (at() === null || at() > sound.duration - .5) return false;
  sound.currentTime = at();
  await sound.play();
  let late = .05;   // how long a jump takes here, learned from the first one
  for (let turn = 0; turn < 4 && at() !== null && Math.abs(at() - sound.currentTime) > .04; turn++) {
    const ready = once(sound, 'seeked');
    sound.currentTime = Math.min(sound.duration, at() + late);
    await ready;
    await new Promise(good => setTimeout(good, 120));   // the clock is only true once it runs again
    late = Math.max(0, late + at() - sound.currentTime);
  }
  if (at() === null) { sound.pause(); return false; }
  const mine = begin(button, draw, sound, away);
  sound.volume = 1;
  follow(mine);
  return true;
}
/** Colours the bars that were heard. */
export const heard = bars => part => bars().forEach((bar, at, all) => bar.classList.toggle('played', part >= 0 && at / all.length < part));
