// Small helpers for drawing the page.
import {tip} from '../tips.js';
import {NOTES} from './notes.js';
import {button, flash} from './parts/parts.js';

export const $ = id => document.getElementById(id);
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  if (tag === 'img') node.decoding = 'sync';   // a picture that is drawn again is there in the same frame
  for (const [name, value] of Object.entries(props)) {
    if (name === 'note') tip(node, NOTES[value] || value);   // what it is for, shown on rest
    else if (name === 'data') Object.assign(node.dataset, value);
    else if (name === 'style') node.setAttribute('style', value);
    else if (name.startsWith('aria-') || name === 'role' || name === 'for' || name === 'list' || name === 'popovertarget') node.setAttribute(name, value);
    else node[name] = value;
  }
  node.append(...children.flat().filter(child => child !== null && child !== undefined && child !== false));
  return node;
}
export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'i'); svg.setAttribute('aria-hidden', 'true');
  svg.innerHTML = `<use href="#i-${name}"/>`;
  return svg;
}
let timer;
/** A short message over the page. `action` is one thing to do about it. */
export function toast(text, action, act) {
  const box = $('toast');
  if (!box) return console.warn(text);
  box.replaceChildren(flash({text, action: action ? button({label: action, size: 'small', does() { box.hidden = true; act(); }}) : null}));
  box.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => { box.hidden = true; }, 7000);
}
/** An error in words. Stopping something is not an error. */
export const said = error => { if (error.name === 'AbortError') return; console.error(error); toast(error.message); };
export const attempt = work => Promise.resolve().then(work).catch(said);
