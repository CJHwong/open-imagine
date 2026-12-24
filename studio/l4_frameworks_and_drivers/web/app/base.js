// Small helpers and the one state every part of the page reads.
export {local, peaks, src, stripOf} from './local.js';
export const $ = id => document.getElementById(id);
export const KINDS = {picture: 'Pictures', clip: 'Clips', voice: 'Voices', song: 'Songs'};
export const KIND_ICON = {picture: 'image', clip: 'video', voice: 'voice', song: 'music'};
export const state = {
  items: [], jobs: [], other: null, models: [], kind: '', project: '', find: '', open: null,
  used: [], pinned: null, roles: {}, part: null, mask: null,
  model: JSON.parse(localStorage.model || '{}'),   // the model picked for each action
  values: {},                                      // settings for each model and mode
};
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name === 'data') Object.assign(node.dataset, value);
    else if (name.startsWith('aria-') || name === 'popovertarget' || name === 'for') node.setAttribute(name, value);
    else node[name] = value;
  }
  node.append(...children.filter(child => child !== null && child !== undefined && child !== false));
  return node;
}
export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'i');
  svg.setAttribute('aria-hidden', 'true');
  svg.innerHTML = `<use href="#i-${name}"/>`;
  return svg;
}
let toastTimer;
export function toast(text, action, act) {
  $('toast').replaceChildren(text, ...action ? [el('button', {textContent: action, onclick() { $('toast').hidden = true; act(); }})] : []);
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 7000);
}
export const attempt = work => work().catch(error => { if (error.name === 'AbortError') return;   // stopped on purpose: nothing went wrong
  console.error(error); toast(error.message); });
export const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
export const span = seconds => seconds < 60 ? `${Math.max(1, Math.round(seconds))} s` : `${Math.floor(seconds / 60)} min${Math.round(seconds % 60) ? ` ${Math.round(seconds % 60)} s` : ''}`;
export const isSound = item => item.kind === 'voice' || item.kind === 'song';
export const describe = item => item.title || (item.kind === 'voice' && item.text?.replace(/\[[^\[\]\n]{1,120}\]\s*|<\/?[a-z]{4,9}>/g, '').trim()) || item.text?.replace(/<([^<>\n]{1,20})>/g, '$1') || item.name.replace(/\.\w+$/, '').replace(/[_-]/g, ' ');
const TOUCH = matchMedia('(hover: none) and (pointer: coarse)');
/** Puts the cursor in a field the person did not press. By touch that would bring up the keyboard, so there it only stays if it was already up. */
export const write = node => { if (node && (!TOUCH.matches || document.activeElement?.matches('textarea, input:not([type=range]), [contenteditable]'))) node.focus(); };

// ---- Models that are not here yet ----
export const BY_HAND = 'Has to be installed on the server by hand';
/** Its weights are not there, and no download from the page fetches them. The server says so in `setup`. */
export const byHand = model => !!model.setup && model.state === 'missing' && !onlySetup(model);
/** Its files are there and only an engine is left to build: the server writes that as "Engine (not built)". */
export const onlySetup = model => !!model.missing?.length && model.missing.every(label => label.endsWith(')') || label === 'Pack for this build');
