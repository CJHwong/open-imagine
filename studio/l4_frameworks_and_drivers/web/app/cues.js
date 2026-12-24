// Directions for a voice that acts (Drama-3): how a line is said, sounds, and a tag around a few words.
// The marks stay plain text in the box, because the model reads them there. typed.js draws them as tags.
import {$, el, icon, write} from './base.js';
import {tr} from './i18n.js';

const TONES = [   // the wording follows the examples in the model's own guide
  ['Whispered', 'whispers'], ['Excited', 'excited, out of breath'], ['Storyteller', 'calm, measured storyteller voice'], ['Tired', 'low, gravelly, tired but in control'],
  ['Nervous', 'fast, nervous, stumbling over words'], ['Threatening', 'slow, dangerously quiet'], ['Holding back tears', 'barely holding it together, forcing a smile'], ['In panic', 'voice breaking, close to panic'],
];
// No pause here: on the real model "[long pause]" ran on for 95 seconds of nonsense.
const SOUNDS = [['Laugh', 'laughs'], ['Small laugh', 'small laugh'], ['Sigh', 'sighs'], ['Shaky breath', 'shaky breath']];
const AROUND = [['Whisper', 'whisper'], ['Softly', 'soft'], ['Stress', 'emphasis'], ['Slowly', 'slow'], ['Quickly', 'fast'], ['With force', 'forceful']];
const EXAMPLES = [   // whole lines to start from, shown while the box is empty
  ['Whispered', '[whispers] Keep your voice down. Someone is listening.'], ['Excited', '[excited, out of breath] We finally made it! This is wonderful!'],
  ['Storyteller, with a sigh', '[calm, measured storyteller voice] The lighthouse had been dark for thirty years. [sighs] Then, one night, it was not.'],
  ['One word stressed', 'I said I would <emphasis>think</emphasis> about it. I never said yes.'],
];
const PAIR = '(whisper|emphasis|soft|fast|slow|stress|forceful)';
const LONG = 1000;   // characters. This length worked on the real model, and 4,000 failed at its limit.
export const MARK = `\\[[^\\[\\]\\n]{1,120}\\]|</?${PAIR.replace('(', '(?:')}>`;
export const acts = model => !!model?.id.startsWith('drama_3');
export const hasCues = text => new RegExp(MARK).test(text);
const NAMES = new Map([...TONES, ...SOUNDS, ...AROUND].map(([name, cue]) => [cue, name]));
/** The name a person knows a mark by; words of their own stay as they are. */
export const cueName = cue => NAMES.has(cue) ? tr(NAMES.get(cue)) : cue;

const field = $('text');
let lastAt = [0, 0];   // where the caret was: a press on a button takes it out of the field
document.addEventListener('selectionchange', () => { if (document.activeElement === field) lastAt = [field.selectionStart, field.selectionEnd]; });
/** Puts words in as if they were typed, so Undo takes them out again. */
function type(from, to, words, caret = from + words.length) {
  field.focus({preventScroll: true});
  field.setSelectionRange(from, to);
  if (!(words ? document.execCommand('insertText', false, words) : document.execCommand('delete'))) { field.setRangeText(words, from, to, 'end'); field.dispatchEvent(new Event('input', {bubbles: true})); }
  field.setSelectionRange(caret, caret);
  lastAt = [caret, caret];
}
const place = () => lastAt.map(at => Math.min(at, field.value.length));
function lineAt() {
  const [at] = place(), from = field.value.lastIndexOf('\n', at - 1) + 1, end = field.value.indexOf('\n', at), to = end < 0 ? field.value.length : end;
  const own = /^\s*\[([^\[\]\n]+)\]\s*/.exec(field.value.slice(from, to));
  return {from, to, own: own && !SOUNDS.some(([, cue]) => cue === own[1]) ? own : null};
}
/** One line has one direction, before its first word: in the middle of a line it made the model say words twice. */
function direct(cue) {
  const {from, own} = lineAt(), [at] = place(), old = own ? own[0].length : 0, words = cue ? `[${cue}] ` : '';
  type(from, from + old, words, Math.max(from + words.length, at - old + words.length));
}
function sound(cue) {
  const [, at] = place(), before = field.value.slice(0, at), after = field.value.slice(at);
  type(at, at, `${before && !/\s$/.test(before) ? ' ' : ''}[${cue}]${/^\s/.test(after) ? '' : ' '}`);
}
/** The chosen words, or else the sentence the caret is in. */
function target() {
  let [from, to] = place();
  const text = field.value;
  if (from === to) {
    const parts = [...text.matchAll(/[^.!?。！？\n]+[.!?。！？]*/g)].filter(part => part[0].replace(new RegExp(MARK, 'g'), '').trim());
    const own = parts.find(part => from <= part.index + part[0].length) || parts.at(-1);
    if (!own) return null;
    [from, to] = [own.index, own.index + own[0].length];
  }
  let shrunk = true;
  while (shrunk) {   // the marks and spaces at either end stay outside
    const inside = text.slice(from, to), lead = new RegExp(`^(?:\\s+|${MARK})`).exec(inside)?.[0].length || 0, tail = new RegExp(`(?:\\s+|${MARK})$`).exec(inside.slice(lead))?.[0].length || 0;
    from += lead; to -= tail; shrunk = !!(lead || tail) && from < to;
  }
  return from < to ? {from, to, words: text.slice(from, to)} : null;
}
function around(tag) {
  const spot = target();
  if (!spot) return;
  const plain = spot.words.replace(new RegExp(`</?${PAIR}>`, 'g'), ''), words = `<${tag}>${plain}</${tag}>`;
  type(spot.from, spot.to, words);
}
/** Taking out one mark of a pair takes out both. Gives the range and the words that stay. */
export function pairOf(text, from, to) {
  const mark = new RegExp(`^<(/?)${PAIR}>$`).exec(text.slice(from, to));
  if (!mark) return null;
  const other = mark[1] ? text.lastIndexOf(`<${mark[2]}>`, from) : text.indexOf(`</${mark[2]}>`, to);
  if (other < 0) return null;
  return mark[1] ? {from: other, to, words: text.slice(other + mark[2].length + 2, from)} : {from, to: other + mark[2].length + 3, words: text.slice(to, other)};
}
export function takeOut() { const words = field.value.replace(new RegExp(MARK, 'g'), ' ').replace(/[^\S\n]+/g, ' ').replace(/ ([,.!?，。！？])/g, '$1').replace(/^ | $/gm, ''); type(0, field.value.length, words); }

/** The card behind the button in the box. */
export function cueCard(close) {
  const {own} = lineAt(), spot = target(), now = own?.[1];
  const act = work => () => { close(); work(); };
  const row = (list, work, on) => el('div', {className: 'cue-row'}, ...list.map(([name, cue]) => el('button', {type: 'button', className: 'cue', 'aria-pressed': String(on === cue), title: cue, onclick: act(() => work(on === cue ? '' : cue))}, name)));
  const box = el('input', {type: 'text', maxLength: 120, 'aria-label': 'In your own words', placeholder: 'For example: tired, but proud of her', value: now && !NAMES.has(now) ? now : ''});
  const use = act(() => direct(box.value.replace(/[\[\]\n]/g, ' ').trim()));
  box.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.isComposing) { event.preventDefault(); use(); } });
  const words = spot && ([...spot.words].length > 34 ? `${[...spot.words].slice(0, 34).join('')}…` : spot.words);
  const pairs = row(AROUND, around);
  if (!spot) for (const button of pairs.children) button.disabled = true;
  const starts = field.value.trim() ? [] : [el('section', {}, el('b', {textContent: 'Start from an example'}), el('div', {className: 'cue-starts'}, ...EXAMPLES.map(([name, line]) => {
    const words = tr(line);
    return el('button', {type: 'button', className: 'cue-start', onclick: act(() => type(0, field.value.length, words))}, el('b', {textContent: name}), el('span', {textContent: words.replace(new RegExp(`${MARK}`, 'g'), '').replace(/ {2,}/g, ' ').trim(), translate: false}));
  })))];
  return el('div', {className: 'cues'}, ...starts,
    el('section', {}, el('b', {textContent: 'How this line is said'}), row(TONES, direct, now), el('div', {className: 'cue-own'}, box, el('button', {type: 'button', className: 'ghost', textContent: 'Use', onclick: use}))),
    el('section', {}, el('b', {textContent: 'Add a sound where the cursor is'}), row(SOUNDS, sound)),
    el('section', {}, el('b', {textContent: 'Only these words'}), spot ? el('p', {className: 'cue-on', textContent: words, translate: false}) : el('p', {className: 'hint', textContent: 'Write something first, or select a few words.'}), pairs));
}

const note = el('div', {id: 'cue-note', role: 'status', hidden: true}, icon('alert'));
$('words').after(note);
/** What would go wrong with these words on this model, said before Make. */
export function drawCueNote({action, model, values}, change) {
  const text = field.value, talks = action?.kind === 'voice' && !!action.modes && !values.task && !!model, marks = talks && hasCues(text);
  const loose = marks && AROUND.concat([['', 'stress']]).some(([, tag]) => text.split(`<${tag}>`).length !== text.split(`</${tag}>`).length);
  const said = marks && !acts(model) ? 'Only Drama-3 follows these directions. This model may read them aloud.' : loose ? 'One of the tags has lost its other half. Take it out and add it again.'
    : talks && acts(model) && [...text].length > LONG ? 'A script this long can fail. Shorter parts work better.' : '';
  if (note.dataset.said === said && note.hidden === !said) return;
  note.dataset.said = said;
  note.hidden = !said;
  note.replaceChildren(icon('alert'), el('span', {textContent: said}), ...marks && !acts(model) ? [...change ? [el('button', {type: 'button', className: 'ghost', textContent: 'Use Drama-3', onclick: change})] : [], el('button', {type: 'button', className: 'ghost', textContent: 'Take them out', onclick: takeOut})] : []);
}
