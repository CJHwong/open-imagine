// Templates: pick one by its picture, and the box holds a finished sentence whose coloured parts are yours to change.
import {$, el, icon, state, write} from './base.js';
import {FILL} from './examples/fill.js';
import {tip} from './tips.js';

const SAME = /^(subject|subject name|主體|possessive pronoun)$/i;   // one thing named twice: changing one changes the other
export const PICTURED = new Set(['Portrait photo', 'Product shot', 'Landscape', 'Poster with text', 'Illustration', 'Deadpan absurdity', 'Banner', 'Change a color or material', 'Add text', 'Add an object']);   // each made with the words its template starts with
const GLYPH = {'Replace the background': 'image', 'Alternate reality': 'swap', 'Turn into a skeleton': 'layers', 'Turn into a pose figure': 'grip', 'Mark a region': 'brush', Dialogue: 'voice', 'Speak to camera': 'voice', Soundscape: 'loud', 'First frame': 'image', 'Last frame': 'film-next', 'Multi-shot': 'cut'};
const nameOf = template => template.own || template.name;
const pictureOf = name => new URL(`examples/templates/${name.replace(/ /g, '_')}.jpg`, import.meta.url).href;
const face = (template, kind) => PICTURED.has(nameOf(template)) ? el('img', {src: pictureOf(nameOf(template)), alt: '', loading: 'lazy'}) : el('i', {className: 'glyph'}, icon(GLYPH[nameOf(template)] || (kind === 'voice' ? 'voice' : kind === 'clip' ? 'video' : 'text')));

// ---- The sentence -------------------------------------------------------------------------------------------
const split = text => text.split(/(\{\{[\s\S]*?\}\})/).map(part => part.startsWith('{{') ? {blank: part.slice(2, -2)} : {said: part});
/** A template with its first words filled in. */
export function begin(template) {
  const parts = split(template.text), blanks = parts.filter(part => part.blank), fill = FILL[nameOf(template)]?.[template.own ? 1 : 0] || [];
  if (fill.length === blanks.length) blanks.forEach((part, at) => { part.value = fill[at].startsWith('?') ? '' : fill[at]; part.hint = fill[at].replace(/^\?/, ''); });
  return {name: template.name, own: nameOf(template), parts};
}
export const compose = held => held.parts.map(part => part.said ?? (part.value?.trim() || `{{${part.blank}}}`)).join('');
export const exampleOf = template => { const held = begin(template); for (const part of held.parts) if (part.blank) part.value ||= part.hint; return compose(held); };   // what the picture was made with
let drawn = null, redraw = () => {};
export const templateActs = given => { redraw = given; };
/** Puts a template in the box. What was there comes back when the template goes. */
export function start(template, action) {
  state.pinned = action.id;   // the words of a template must not make the page guess another kind
  const before = state.template ? state.template.before : $('text').value;
  state.template = {...begin(template), before};
  $('text').value = compose(state.template);
  redraw();
  const spans = [...$('sentence').querySelectorAll('.blank')];
  write(spans.find(span => !span.textContent) || spans[0]);
}
function leave(words) { state.template = null; $('text').value = words; redraw(); write($('text')); }
/** Shows the sentence while the box still holds exactly what it says. Any other words end the template. */
export function drawTemplate(hidden) {
  if (state.template && $('text').value !== compose(state.template)) state.template = null;
  const held = state.template, on = !!held && !hidden;
  $('template').hidden = !on;
  if (on) $('text').hidden = true;
  if (held === drawn) return;
  drawn = held;
  if (!held) { $('template').replaceChildren(); return; }
  const spans = held.parts.map(part => part.said !== undefined ? part.said : blankOf(held, part));
  $('template').replaceChildren(
    el('div', {className: 'template-top'}, face(held, state.kindNow), el('b', {textContent: held.name}), el('span', {textContent: 'Press a coloured part to change it'}),
      el('button', {type: 'button', className: 'ghost', title: 'Turns it into plain words, so you can change every word', onclick: () => leave($('text').value)}, icon('text'), el('span', {textContent: 'Edit all'})),
      el('button', {type: 'button', className: 'icon', title: 'Takes the template away and brings your own words back', 'aria-label': 'Remove the template', onclick: () => leave(held.before || '')}, icon('x'))),
    el('p', {id: 'sentence', translate: false}, ...spans));
}
function blankOf(held, part) {
  const span = el('span', {className: 'blank', role: 'textbox', tabIndex: 0, title: part.blank, 'aria-label': part.blank, data: {hint: part.hint || part.blank}, textContent: part.value || ''});
  span.contentEditable = 'plaintext-only';
  span.spellcheck = false;
  part.span = () => span;
  span.onfocus = () => { getSelection().selectAllChildren(span); };
  span.oninput = () => {
    if (!span.textContent.trim()) span.replaceChildren();   // a leftover line break would hide the example
    part.value = span.textContent.replace(/\s+/g, ' ');
    for (const twin of held.parts) if (twin !== part && twin.blank === part.blank && SAME.test(part.blank)) { twin.value = part.value; twin.span().textContent = part.value; }
    $('text').value = compose(held);
    redraw();
  };
  span.onkeydown = event => {
    if (event.key === 'Escape' && !event.isComposing) { event.preventDefault(); span.blur(); $('make').focus(); return; }   // the way out for the keyboard: from here Tab moves through the page again
    if (event.key !== 'Enter' || event.isComposing) return;
    event.preventDefault();
    if (!event.shiftKey) $('box').requestSubmit();
  };
  return span;
}
/** With a template in the box, Tab goes round its coloured parts and nowhere else. A person who moves through the page by keyboard, after Esc, is left alone. */
document.addEventListener('keydown', event => {
  if (event.key !== 'Tab' || event.isComposing || event.metaKey || event.ctrlKey || event.altKey || $('template').hidden || document.querySelector('dialog[open], :popover-open:not(#tip)')) return;
  const spans = [...$('sentence').querySelectorAll('.blank')], now = document.activeElement, at = spans.indexOf(now);
  if (!spans.length || at < 0 && now !== document.body && now.matches(':focus-visible')) return;
  event.preventDefault();
  spans[at < 0 ? event.shiftKey ? spans.length - 1 : 0 : (at + (event.shiftKey ? -1 : 1) + spans.length) % spans.length].focus();
});
/** What a draft keeps, and how it comes back. */
export const packed = () => state.template && {...state.template, parts: state.template.parts.map(({said, blank, value, hint}) => ({said, blank, value, hint}))};

// ---- Choosing -----------------------------------------------------------------------------------------------
export function pickerOf(control, kind, now, act) {
  return [el('div', {className: 'picker', role: 'listbox', 'aria-label': 'Templates', data: {kind}}, ...control.list.map(template =>
    el('button', {type: 'button', role: 'option', 'aria-selected': String(template.name === now), onclick() { $('menu').hidePopover(); act(template); }}, el('span', {className: 'sight'}, face(template, kind)), el('b', {textContent: template.name}), template.hint ? el('span', {textContent: template.hint}) : null)))];
}
/** The way in from the panel: a few of the pictures, or the one in use. */
export function cardOf(control, kind, now, act) {
  const own = control.list.find(template => template.name === now), pictured = control.list.filter(template => PICTURED.has(nameOf(template))), some = own ? [own] : pictured.length > 1 ? pictured.slice(0, 3) : control.list.slice(0, 1);
  const card = el('button', {type: 'button', id: 'panel-template', onclick: act}, el('span', {className: `fan n${some.length}`}, ...some.map(template => face(template, kind))), el('b', {textContent: own ? own.name : 'Start from a template'}), own?.hint ? el('span', {textContent: own.hint}) : null, icon('caret'));
  return tip(card, {name: 'Template', text: 'A ready-made description. Pick one by its picture, then change the coloured parts in the box.', usual: `${control.list.length} to choose from`});
}
