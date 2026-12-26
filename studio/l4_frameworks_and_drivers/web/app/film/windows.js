// Windows that stay true while they are open. `make` gives the parts of a window. It is asked again when the film changes, and the window stays where it is.
import * as ui from './parts/parts.js';

const PRESSED = 'button, input, select, textarea';
let shown = null, pressed = false;
document.addEventListener('pointerdown', event => { pressed = !!shown?.node.contains(event.target); }, true);
for (const name of ['pointerup', 'pointercancel']) document.addEventListener(name, () => setTimeout(() => { if (pressed) { pressed = false; if (shown?.stale) drawWindow(shown.id); } }), true);
export const isOpen = id => shown?.id === id;
export function showWindow(id, by, make) {
  const parts = make();
  if (!parts) return false;
  const node = ui.win({id, ...parts});
  if (!ui.open(node, by)) return false;
  const mine = shown = {id, node, make, by};
  by.setAttribute('aria-expanded', 'true');
  node.addEventListener('beforetoggle', event => { if (event.newState !== 'closed') return; if (shown === mine) shown = null; (by.id && document.getElementById(by.id) || by).removeAttribute('aria-expanded'); });
  return node;
}
/** Draws an open window again. One that somebody types in or drags in waits. */
export function drawWindow(id) {
  if (shown?.id !== id) return;
  const {node, make} = shown, active = node.contains(document.activeElement) ? document.activeElement : null;
  if (pressed || active?.matches('input:not([type=range]), textarea')) { shown.stale = true; return; }
  const parts = make();
  if (!parts) { closeWindow(); return; }
  const top = node.querySelector('.ui-body').scrollTop, place = active ? [...node.querySelectorAll(PRESSED)].indexOf(active) : -1;
  shown.stale = false;
  node.replaceChildren(...ui.win(parts).children);
  node.querySelector('.ui-body').scrollTop = top;
  const mate = [...node.querySelectorAll(PRESSED)][place];   // by its place: its name may be in another language by now
  if (mate && mate.tagName === active.tagName) mate.focus({preventScroll: true});
}
export function closeWindow(id = shown?.id) { if (shown && shown.id === id) shown.node.hidePopover(); }
