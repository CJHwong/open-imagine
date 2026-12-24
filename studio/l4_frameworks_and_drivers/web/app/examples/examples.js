// What a newcomer sees first: real results of this server, each with the words that made it. A click puts those words in the box.
import {$, KIND_ICON, el, icon, state, toast} from '../base.js';
import {hearButton, heard} from '../listen.js';
import {calm} from '../motion.js';
import {EXAMPLES} from './list.js';
const PHONE = matchMedia('(max-width: 599px)');

let use = () => {};
export const exampleActs = act => { use = act; };
const home = new URL('.', import.meta.url), file = name => new URL(name, home).href;
// A clip is fetched when it comes into sight, and rests when it leaves.
const inView = new IntersectionObserver(seen => { for (const {target, isIntersecting} of seen) if (isIntersecting) target.play().catch(error => { if (error.name !== 'AbortError') console.warn('No preview:', error.message); }); else target.pause(); });
const NAME = {picture: 'Picture', clip: 'Clip', voice: 'Voice', song: 'Song'};
function faceOf(one) {
  const {kind} = one.recipe;
  if (one.bars) return el('i', {className: 'bars'}, ...one.bars.map(high => { const bar = el('i'); bar.style.height = `${high}%`; return bar; }));
  return kind === 'clip' ? el('video', {src: file(one.file), poster: file(one.still), muted: true, loop: true, playsInline: true, preload: 'none'}) : el('img', {src: file(one.file), alt: '', loading: 'lazy'});
}
/** A card: what came out, and under it the words that made it. Your own things are bare pictures, so the two never look alike. */
function card(one) {
  const {kind, text} = one.recipe, face = faceOf(one);
  const node = el('div', {className: `example${one.bars ? ' sounds' : ''}`, data: {kind}}, el('button', {type: 'button', className: 'open', title: text, 'aria-label': `Start from: ${one.says}`, onclick: () => use(one.recipe)},
    el('span', {className: 'sample'}, face), el('span', {className: 'words'}, icon(KIND_ICON[kind]), el('span', {textContent: one.says}))));
  if (one.bars) node.append(hearButton(one.says, () => file(one.file), heard(() => [...face.children])));
  if (kind === 'clip' && !calm() && !navigator.connection?.saveData) inView.observe(face);
  node.ratio = one.ratio;
  node.style.setProperty('--ratio', one.ratio);
  return node;
}
const shelf = () => $('ideas').querySelector(':scope > div');
/** A first visit shows them all as a wall. Once you have things of your own they are one row to scroll, below yours. */
export function layoutExamples(layout) {
  const root = shelf(), cards = [...root.children];
  if (!cards.length || $('ideas').hidden) return;
  if (document.body.classList.contains('fresh')) { layout(cards, root); return; }
  root.style.height = '';
  for (const one of cards) one.style.transform = one.style.width = one.style.height = '';
}
let made;
/** Below your own things. Folded, one row stays, so they are never gone. */
export function drawExamples(layout, pending) {
  const wanted = !state.find && !state.starred && !state.project && !state.picked, fresh = !state.items.length && !pending && !(PHONE.matches && document.body.dataset.place === 'make');   // a phone has a page of its own for making
  document.body.classList.toggle('fresh', fresh);
  $('hello').hidden = !fresh;
  const folded = !fresh && localStorage.examples === 'off';
  $('ideas').hidden = !wanted;
  $('ideas').classList.toggle('folded', folded);
  $('ideas-away').querySelector('span').textContent = folded ? 'Show' : 'Fold';
  $('ideas-away').setAttribute('aria-expanded', String(!folded));
  $('ideas-away').hidden = fresh;
  if ($('ideas').hidden || folded) return;
  made ||= EXAMPLES.map(card);
  const mine = made.filter(node => !state.kind || node.dataset.kind === state.kind), root = shelf();
  if (root.children.length !== mine.length || mine.some((node, at) => root.children[at] !== node)) { root.replaceChildren(...mine); root.scrollLeft = 0; }
  layoutExamples(layout);
}
$('ideas-away').onclick = () => {
  if (localStorage.examples === 'off') delete localStorage.examples; else localStorage.examples = 'off';
  document.dispatchEvent(new Event('examples'));
};
