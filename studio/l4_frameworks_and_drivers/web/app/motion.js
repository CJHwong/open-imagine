// Motion answers a press and shows what changed. One curve, short, and nothing at all for people who ask for less of it.
const still = matchMedia('(prefers-reduced-motion: reduce)');
export const calm = () => still.matches;
const EASE = 'cubic-bezier(.2, .8, .2, 1)';
export const move = (node, frames, duration = 240, more) => still.matches || !node ? null : node.animate(frames, {duration, easing: EASE, ...more});

// ---- What is chosen, although the page draws its buttons anew ------------------------------------------------------
// In one row the highlight slides to its new place, always behind the words. Where choices wrap or turn dark, they light up in place.
const ROW = '.segments, #kinds, #actions, #panel-top [role=tablist]';
const GROUPS = '.segments, .ratios, .look-rows, #kinds, #actions, #panel-top [role=tablist]', CHOSEN = ':scope > :is([aria-pressed=true], [aria-selected=true])';
const keyOf = group => `${group.closest('#panel, #menu, #bar, #box')?.id}/${group.closest('.control')?.dataset.id || ''}/${group.className || group.id || 'tabs'}`;
const boxOf = node => { const {left, top, width, height} = node.getBoundingClientRect(); return {left, top, width, height}; };
const inside = selector => [...document.querySelectorAll(selector)];
function look() {
  const chosen = new Map(), switches = new Map(), values = new Map();
  for (const group of inside(GROUPS)) { const on = group.querySelector(CHOSEN); if (on) chosen.set(keyOf(group), {text: on.textContent, spot: spotOf(group, on.querySelector('.slider') || on)}); }
  for (const one of inside('[role=switch][id]')) switches.set(one.id, one.getAttribute('aria-checked'));
  for (const paper of inside('.framed img')) values.set(paper.closest('#panel, #menu')?.id, paper.style.cssText);
  return {chosen, switches, values, inputs: new Set(inside('#using .input').map(one => one.dataset.item)), controls: new Set(inside('#settings .control').map(one => one.dataset.id))};
}
const spotOf = (group, node) => { const box = node.getBoundingClientRect(), from = group.getBoundingClientRect(); return {left: box.left - from.left + group.scrollLeft, width: box.width, top: box.top - from.top, line: group.id === 'kinds' && node.className === 'slider'}; };
/** The slider is a child of the chosen button, but lies under every word of the group: the group is the layer, the button is not. */
function slide(group, on, was, {backgroundColor, boxShadow, borderRadius}) {
  const line = group.id === 'kinds', now = spotOf(group, on), inset = line ? 8 : 0, slider = document.createElement('i');
  slider.className = 'slider';
  if (!line) Object.assign(slider.style, {backgroundColor, boxShadow, borderRadius});
  group.classList.add('sliding'); on.classList.add('slid'); on.append(slider);
  const from = was.width - (was.line ? 0 : 2 * inset), run = move(slider, [{translate: `${was.left - now.left + (was.line ? -inset : 0)}px 0`, width: `${from}px`}, {translate: '0 0', width: `${now.width - 2 * inset}px`}], 260);
  run.onfinish = () => { if (!slider.isConnected) return; on.style.transition = 'none'; group.classList.remove('sliding'); on.classList.remove('slid'); getComputedStyle(on).color; slider.remove(); on.style.transition = ''; };
}
function light(group, was) {
  const on = group.querySelector(CHOSEN);
  if (!on || !was || was.text === on.textContent) return;
  for (const old of group.querySelectorAll('.slider')) { old.parentNode.classList.remove('slid'); old.remove(); }
  const paint = getComputedStyle(on), {backgroundColor, boxShadow, color} = paint, plain = getComputedStyle(group.querySelector(':scope > :is([aria-pressed=false], [aria-selected=false])') || on).color;
  if (group.matches(ROW) && Math.abs(was.spot.top - spotOf(group, on).top) < 48) { slide(group, on, was.spot, {backgroundColor, boxShadow, borderRadius: paint.borderRadius}); move(on, [{color: plain}, {color}], 200); return; }
  move(on, [{backgroundColor: 'transparent', boxShadow: 'none', color: plain}, {backgroundColor, boxShadow, color}], 160);
}
let busy = false;
/** Runs a piece of drawing, then moves what it changed from where it was. */
export function gliding(draw) {
  if (still.matches || busy) return draw();
  busy = true;
  const before = look();
  try { return draw(); } finally { busy = false; follow(before); }
}
function follow({chosen, switches, values, inputs, controls}) {
  // The buttons are drawn in English and translated right after. Before that, neither their words nor their widths are the real ones.
  queueMicrotask(() => { for (const group of inside(GROUPS)) light(group, chosen.get(keyOf(group))); });
  for (const one of inside('[role=switch][id]')) {
    const was = switches.get(one.id), now = one.getAttribute('aria-checked'), knob = one.firstElementChild;
    if (!was || was === now) continue;
    const end = getComputedStyle(knob).translate, back = getComputedStyle(one).backgroundColor;
    one.setAttribute('aria-checked', was);
    const start = getComputedStyle(knob).translate, old = getComputedStyle(one).backgroundColor;
    one.setAttribute('aria-checked', now);
    move(knob, [{translate: start}, {translate: end}], 200);
    move(one, [{backgroundColor: old}, {backgroundColor: back}], 200);
  }
  for (const paper of inside('.framed img')) {
    const was = values.get(paper.closest('#panel, #menu')?.id);
    if (!was || was === paper.style.cssText) continue;
    const old = document.createElement('i'); old.style.cssText = was;
    move(paper, [{width: old.style.width, height: old.style.height}, {width: paper.style.width, height: paper.style.height}], 280);
  }
  for (const one of inside('#using .input')) if (!inputs.has(one.dataset.item)) move(one, [{opacity: 0, scale: .9}, {opacity: 1, scale: 1}], 220);
  const now = inside('#settings .control'), kept = now.some(one => controls.has(one.dataset.id));
  if (!controls.size) return;
  if (!kept) move(document.getElementById('settings'), [{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}], 240);
  else for (const one of now) if (!controls.has(one.dataset.id)) move(one, [{opacity: 0, transform: 'translateY(-6px)'}, {opacity: 1, transform: 'none'}], 240);
}

// ---- A thing opens out of its tile, and goes back into it --------------------------------------------------------
export const GROW = {duration: 380, easing: 'cubic-bezier(.36, .1, .1, 1)'};
let landing = null;
/** Ends a flight at once, for a press that comes before it has landed. Answers where the picture was. */
export function land() {
  const copy = document.querySelector('.flying'), at = copy && boxOf(copy), paper = copy?.querySelector('.paper-out');
  if (paper) {
    const all = boxOf(paper), [top, right = top, bottom = top, left = right] = getComputedStyle(paper).clipPath.split('round')[0].match(/[\d.]+(?=px)/g).map(Number);
    landing?.();
    return {left: all.left + left, top: all.top + top, width: all.width - left - right, height: all.height - top - bottom};
  }
  landing?.();
  return at;
}
/** Moves `face` from one box to another over the page. Only its transform and its crop change, so nothing is laid out again.
    `after` shows the real thing under it, and then the copy fades: the two are never both missing. */
export function fly(face, from, to, {round = [8, 4], after} = {}) {
  land();
  if (still.matches || !face || !from?.width || !to?.width) { after?.(); return; }
  const base = from.width > to.width ? from : to, copy = document.createElement('div');
  const pose = (box, corner) => {   // one scale for both sides, and the crop that the tile has: the picture is never squeezed
    const scale = Math.max(box.width / base.width, box.height / base.height), x = (base.width - box.width / scale) / 2, y = (base.height - box.height / scale) / 2;
    return {transform: `translate(${box.left - base.left - x * scale}px, ${box.top - base.top - y * scale}px) scale(${scale})`, clipPath: `inset(${y}px ${x}px round ${corner / scale}px)`};
  };
  copy.className = 'flying';
  Object.assign(copy.style, {left: `${base.left}px`, top: `${base.top}px`, width: `${base.width}px`, height: `${base.height}px`});
  copy.append(face);
  document.body.append(copy);
  let over = false;
  const end = () => { if (over) return; over = true; landing = null; after?.(); copy.remove(); };
  landing = end;
  copy.animate([pose(from, round[0]), pose(to, round[1])], {...GROW, fill: 'forwards'}).finished.then(async () => {
    if (over) return;
    await after?.();
    if (over) return;
    over = true; landing = null;
    copy.animate([{opacity: 1}, {opacity: 0}], {duration: 120, fill: 'forwards'}).finished.finally(() => copy.remove());
  }, end);
}
/** A card without a picture opens into its page, or the page folds into the card: one sheet of paper changes its size, and what is on it changes with it.
    `page` is the node that is large. Nothing on either is squeezed. */
export function unfold(card, page, small, big, {closing, after} = {}) {
  land();
  if (still.matches || !small?.width || !big?.width) { after?.(); return; }
  const copy = document.createElement('div'), paper = document.createElement('i'), left = small.left - big.left, top = small.top - big.top;
  const x = left + small.width / 2 - big.width / 2, y = top + small.height / 2 - big.height / 2, grown = Math.min(1.5, big.width / small.width), shrunk = Math.min(small.width / big.width, small.height / big.height);
  copy.className = `flying unfolding${closing ? ' folding' : ''}`; paper.className = 'paper-out';
  Object.assign(copy.style, {left: `${big.left}px`, top: `${big.top}px`, width: `${big.width}px`, height: `${big.height}px`});
  card.removeAttribute('data-id'); card.classList.remove('used', 'chosen');
  Object.assign(card.style, {left: `${left}px`, top: `${top}px`, width: `${small.width}px`, height: `${small.height}px`, transform: 'none', opacity: '', transition: 'none'});
  // The paper covers both places, since a card can be taller than its page; its crop is what is seen of it.
  const edge = {left: Math.min(0, left), top: Math.min(0, top), right: Math.max(big.width, left + small.width), bottom: Math.max(big.height, top + small.height)};
  const crop = (x0, y0, width, height, round) => `inset(${y0 - edge.top}px ${edge.right - x0 - width}px ${edge.bottom - y0 - height}px ${x0 - edge.left}px round ${round}px)`;
  Object.assign(paper.style, {left: `${edge.left}px`, top: `${edge.top}px`, width: `${edge.right - edge.left}px`, height: `${edge.bottom - edge.top}px`});
  copy.append(paper, ...closing && page ? [page] : [], card);
  document.body.append(copy);
  // Written as opening; closing plays the same steps from the last to the first.
  const play = (node, steps) => node.animate(closing ? steps.map(step => ({...step, offset: 1 - step.offset})).reverse() : steps, {...GROW, fill: 'both'});
  const run = play(paper, [{offset: 0, opacity: 1, clipPath: crop(left, top, small.width, small.height, 8)}, {offset: closing ? .92 : .45, opacity: 1}, {offset: closing ? .995 : .9, opacity: 0}, {offset: 1, opacity: 0, clipPath: crop(0, 0, big.width, big.height, 14)}]);
  play(card, [{offset: 0, opacity: 1, translate: '0 0', scale: 1}, {offset: .4, opacity: 0}, {offset: 1, opacity: 0, translate: `${-x}px ${-y}px`, scale: grown}]);
  const turned = !page ? null : play(page, [{offset: 0, opacity: 0, translate: `${x}px ${y}px`, scale: shrunk}, {offset: .12, opacity: 0}, {offset: .5, opacity: 1}, {offset: 1, opacity: 1, translate: '0 0', scale: 1}]);
  const end = () => { if (landing !== end) return; landing = null; after?.(); turned?.cancel(); copy.remove(); };
  landing = end;
  run.finished.then(end, end);
}
/** What a tile or the viewer shows at this moment, as something that can fly. A film gives the frame it is on. */
export function stillOf(node) {
  if (node?.tagName === 'VIDEO') {
    if (node.readyState < 2) return null;
    const canvas = document.createElement('canvas'), size = Math.min(1, 1600 / node.videoWidth);
    canvas.width = node.videoWidth * size; canvas.height = node.videoHeight * size;
    canvas.getContext('2d').drawImage(node, 0, 0, canvas.width, canvas.height);
    return canvas;
  }
  if (!node?.naturalWidth) return null;
  const copy = node.cloneNode();
  copy.decoding = 'sync'; copy.loading = 'eager'; copy.className = '';
  return copy;
}
export {boxOf};
