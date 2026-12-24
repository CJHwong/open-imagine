// The names in the box ("<orange area>", "<image2>") look like tags and act as one piece, although the box is a plain text field.
// A copy of the words lies behind the field and is what you see; the field on top keeps the caret, the selection and the typing.
import {$, el} from './base.js';
import {tr} from './i18n.js';
import {COLOURS, markerOf} from './marked.js';
import {cueName, MARK, pairOf} from './cues.js';

const names = Object.keys(COLOURS), colourOf = found => names.find(name => found === markerOf(name) || found === tr(markerOf(name)));
const any = [...new Set(names.flatMap(name => [markerOf(name), tr(markerOf(name))])), '<(?:image|Picture |Audio |Video )\\d+>'].join('|');
let acted = false;   // the box is for a voice that follows directions, so those are tags too
export const setActed = on => { acted = on; };
const TAG = (cues = acted) => new RegExp(cues ? `${any}|${MARK}` : any, 'g');
export const dotOf = name => { const dot = el('i', {className: 'dot'}); dot.style.background = `rgb(${COLOURS[name]})`; return dot; };
/** Words as nodes, with each name as a tag. `exact` keeps every letter in its place, for the copy behind the field. */
export function tagged(text, exact, cues = exact && acted) {
  const nodes = [];
  let end = 0;
  for (const {0: found, index} of text.matchAll(TAG(cues))) {
    const cue = found[0] === '[' || !!cues && new RegExp(`^(?:${MARK})$`).test(found), open = found.startsWith('</') ? 2 : 1;
    if (cue && !exact) {   // to read: its name, and nothing where a pair ends
      nodes.push(text.slice(end, index), ...open === 2 ? [] : [el('span', {className: 'name-tag cue-tag', translate: false, textContent: cueName(found.slice(1, -1))})]);
      end = index + found.length;
      continue;
    }
    const colour = colourOf(found), tag = el('span', {className: `name-tag${cue ? ' cue-tag' : ''}${open === 2 ? ' ends' : ''}`, translate: false}), said = exact || !colour ? found : tr(markerOf(colour));
    const known = cue && cueName(found.slice(open, -1));   // a mark with a name of its own shows that name over its letters
    if (known && known !== found.slice(open, -1)) { tag.classList.add('named'); tag.dataset.name = open === 2 ? tr('end') : known; }
    if (colour) tag.style.setProperty('--of', `rgb(${COLOURS[colour]})`);
    tag.append(...exact ? [el('span', {className: 'edge', textContent: said.slice(0, open)}), el('span', {className: colour ? 'moved' : '', textContent: said.slice(open, -1)}), el('span', {className: 'edge', textContent: said.slice(-1)})] : [said.slice(1, -1)]);
    nodes.push(text.slice(end, index), tag);
    end = index + found.length;
  }
  return [...nodes, text.slice(end)].filter(node => node !== '');
}
const field = $('text'), behind = el('div', {className: 'behind', 'aria-hidden': 'true', translate: false}), holder = el('div', {id: 'typed'});
field.before(holder);
holder.append(behind, field);
const COPIED = ['font', 'letterSpacing', 'padding', 'whiteSpace', 'textAlign'];
/** Draws the copy again. Without a name in the words the field shows its own text, as any field does. */
export function drawTyped() {
  const on = !field.hidden && TAG().test(field.value);
  holder.classList.toggle('tags', on);
  if (!on) { if (behind.firstChild) behind.replaceChildren(); return; }
  const look = getComputedStyle(field);
  for (const one of COPIED) behind.style[one] = look[one];
  behind.style.width = `${field.clientWidth}px`;
  behind.style.height = `${field.clientHeight}px`;
  behind.replaceChildren(...tagged(field.value, true), '\u200b');   // a last empty line keeps its height
  behind.scrollTop = field.scrollTop;
}
new ResizeObserver(drawTyped).observe(field);
field.addEventListener('input', drawTyped);
field.addEventListener('scroll', () => { behind.scrollTop = field.scrollTop; });

// ---- One name is one piece: the caret steps over it, and one press of Backspace takes it out -------------------------
const spans = () => [...field.value.matchAll(TAG())].map(({0: found, index}) => [index, index + found.length]);
let last = 0;
document.addEventListener('selectionchange', () => {
  if (document.activeElement !== field || field.selectionStart !== field.selectionEnd) return;
  const at = field.selectionStart, inside = spans().find(([from, to]) => at > from && at < to);
  const [from, to] = inside || [];   // an arrow key goes on to the far side, a press goes to the nearest one
  last = !inside ? at : last === from ? to : last === to ? from : at - from > to - at ? to : from;
  if (inside) field.setSelectionRange(last, last);
});
field.addEventListener('keydown', event => {
  if (!['Backspace', 'Delete'].includes(event.key) || event.isComposing || field.selectionStart !== field.selectionEnd) return;
  const at = field.selectionStart, whole = spans().find(([from, to]) => at === (event.key === 'Backspace' ? to : from));
  const pair = whole && pairOf(field.value, ...whole);
  if (pair) {   // both halves go, and the words between them stay
    event.preventDefault();
    field.setSelectionRange(pair.from, pair.to);
    document.execCommand(pair.words ? 'insertText' : 'delete', false, pair.words);
    return;
  }
  if (whole) field.setSelectionRange(...whole);   // the key then takes out what is selected, so Undo still works
});
