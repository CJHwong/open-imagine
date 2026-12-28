// How much of a long file a model takes. The person picks the part of a thing that is remade; a guide is used from its start.
import {state} from './base.js';
import {modeOf} from './models.js';

const FPS = 24, SHORTEST = .3;   // seconds between the handles
const count = seconds => Math.round(seconds * FPS), said = seconds => Number(seconds.toFixed(1));
const slot = (mode, kind) => (mode.references || []).find(one => one.kind === kind);

/** The thing in hand that is used in part: how short and how long the part may be, where the handles start, and what to say about it. */
export function cutOf({action, model}) {
  if (action?.part) {
    const item = state.used[0], most = action.do === 'redo' && model ? (model.can.max_frames - 1) / FPS : Infinity, from = item.seconds * .3;
    return {item, least: SHORTEST, most, from, to: Math.min(item.seconds * .7, from + most), says: item.seconds > most ? `This model can redo at most ${said(most)} s at a time.` : ''};
  }
  const mode = model && modeOf(model, action);
  if (!mode) return null;
  if (action.kind === 'voice') {
    const item = state.used[0], most = model.can.max_reference_seconds;
    if (!item || !(item.seconds > most)) return null;
    return {item, least: SHORTEST, most: most - .001, from: 0, to: most - .001, says: mode.id === 'edit' ? whole(most) : `This model listens to at most ${said(most)} s. Drag the handles to pick the part it hears.`};   // a sample less, so rounding never goes over
  }
  const item = state.used.find(one => one.kind === 'clip'), source = mode.id !== 'extend' && slot(mode, 'source'), most = source && source.max_seconds;   // an extend reads the end of the clip by itself
  if (!item || !most || count(item.seconds) <= count(most)) return null;
  return {item, least: source.min_seconds || SHORTEST, most, from: 0, to: most, says: whole(most)};
}
const whole = most => `This model takes at most ${said(most)} s. Drag the handles to pick the part. The result holds only that part.`;
/** The two handles after one of them moved: never closer than the shortest part, and the other follows when the part is full. */
export function settle({item, least, most}, [from, to], moved) {
  if (moved === 'from') { from = Math.max(0, Math.min(from, to - least)); return [from, Math.min(to, from + most)]; }
  to = Math.min(item.seconds, Math.max(to, from + least));
  return [Math.max(from, to - most), to];
}
/** The part on the wish. A clip is cut on whole frames, and what is made from it is no longer than it. */
export function withPart(wish, cut, part, can) {
  if (!cut) return wish;
  wish.part = cut.item.kind === 'clip' && cut.most < Infinity ? part.map(second => count(second) / FPS) : part;
  const {num_frames: frames} = wish.options, have = count(wish.part[1]) - count(wish.part[0]);
  if (!wish.do && frames > have) wish.options.num_frames = Math.max(can.min_frames, can.min_frames + Math.floor((have - can.min_frames) / can.frame_step) * can.frame_step);
  return wish;
}
/** Marks the clips and sounds that go on longer than they are used, and says so. */
export function shares(wish, {action, model}) {
  if (action.kind !== 'clip' || !model || action.do) return [];
  const mode = modeOf(model, action), long = (wish.options.num_frames || 0) / FPS, says = [];
  for (const one of wish.media) {
    const item = state.used.find(mine => mine.id === one.id), most = one.role === 'guide' ? slot(mode, 'video')?.max_seconds || long : ['drive', 'sounds'].includes(one.role) ? long : 0;
    if (!most || item.seconds - (one.from || 0) <= most + .1) continue;
    if (one.role === 'guide') one.upto = most;
    says.push(`Only ${said(most)} s of ${(item.title || item.text || item.name).slice(0, 40)} is used.`);
  }
  return says;
}
