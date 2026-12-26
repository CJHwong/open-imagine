// The cards that finish a shot or a sound: how it joins, its framing and colour, its fades, and music that steps back when someone speaks.
import * as ui from './parts/parts.js';
import {COLOURS, JOINS, match} from './finish.js';
import {frames} from '../media.js';
import {FPS, end, snap} from './project.js';

let app;
export const polish = given => { app = given; };
const percent = value => `${Math.round(value * 100)}%`, signed = value => `${value > 0 ? '+' : ''}${Math.round(value * 100)}`;
/** A slider that shows its change on the picture while it moves, and is one step for Undo. */
function dial(label, value, [min, max, step], say, put, note) {
  let gesture;
  const move = now => { gesture ??= `dial-${performance.now()}`; app.project.change(() => put(now), gesture); };
  return ui.slider({label, note, value, from: min, to: max, step, shows: say, moves: move, does() { gesture = undefined; app.redraw(); }});
}
/** Which part of the clip plays, while the cuts stay where they are. Nothing to choose when the whole clip plays. */
export function slipRow(segment) {
  const spare = app.room(segment) - segment.duration * (segment.speed || 1);
  return spare < 1.5 / FPS ? null : dial('Plays from', segment.clip_in || 0, [0, snap(spare), 1 / FPS], value => `${value.toFixed(2)} s`, value => { segment.clip_in = snap(value); }, 'slip');
}
const LENGTHS = [[.25, '0.25 s'], [.5, '0.5 s'], [1, '1 s'], [1.5, '1.5 s'], [2, '2 s'], [3, '3 s'], [4, '4 s']];
const FADES = [[0, 'None'], ...LENGTHS];
const change = act => app.project.change(act);
/** Write a value, or take the name away when it is the usual one, so the file only holds what was decided. */
const keep = (owner, name, value, usual) => { if (value === usual) delete owner[name]; else owner[name] = value; };

export function joinRows(segment) {
  const {shots} = app.project.edit, before = shots[shots.indexOf(segment) - 1], beside = before?.clip && Math.abs(end(before) - segment.start) < 1.5 / FPS, kind = segment.join?.kind || 'cut';
  const kinds = Object.entries(JOINS).filter(([name]) => name !== 'dissolve' || beside || kind === name);
  return [ui.pick({label: 'Comes in', note: 'join', value: kind, options: kinds, does: value => change(() => keep(segment, 'join', value === 'cut' ? undefined : {kind: value, seconds: segment.join?.seconds || .5}, undefined))}),
    kind !== 'cut' ? ui.pick({label: 'Over', note: 'over', value: segment.join.seconds, options: LENGTHS, does: value => change(() => { segment.join = {kind, seconds: Number(value)}; })}) : null,
    ui.pick({label: 'Fades to black', note: 'fadeout', value: segment.fade_out || 0, options: FADES, does: value => change(() => keep(segment, 'fade_out', Number(value), 0))})];
}
export const soundRows = one => [
  ui.pick({label: 'Fades in', note: 'fadein', value: one.fade_in || 0, options: FADES, does: value => change(() => keep(one, 'fade_in', Number(value), 0))}),
  ui.pick({label: 'Fades out', note: 'fadesound', value: one.fade_out || 0, options: FADES, does: value => change(() => keep(one, 'fade_out', Number(value), 0))}),
  ui.pick({label: 'Under speech', note: 'dips', value: one.dips ? 'yes' : 'no', options: [['no', 'Stays the same'], ['yes', 'Steps back']], does: value => change(() => keep(one, 'dips', value === 'yes', false))})];

const still = async (segment, last) => { const media = await app.project.media(segment.clip), at = (segment.clip_in || 0) + (last ? segment.duration * (segment.speed || 1) - 2 / FPS : 0); return (await frames(media.blob, [Math.max(0, Math.round(at * FPS))]))[0]; };
/** Bring this shot to the light and colour of the one before it, by measuring both at the cut. */
async function matchBefore(segment, before) {
  const look = await match(await still(before, true), await still(segment, false));
  change(() => { const mine = {...segment.look?.contrast && {contrast: segment.look.contrast}, ...look}; keep(segment, 'look', Object.keys(mine).length ? mine : undefined, undefined); });
}
/** Framing and colour of a shot, as the parts of a window. */
export function lookParts(segment) {
  if (!segment?.clip) return null;
  const set = segment.framing || segment.look;
  const {shots} = app.project.edit, before = shots[shots.indexOf(segment) - 1], framing = {zoom: 1, x: 0, y: 0, ...segment.framing}, look = segment.look || {};
  const frame = (name, value) => { const fresh = {...segment.framing, [name]: value}; for (const [one, usual] of [['x', 0], ['y', 0], ['end_zoom', fresh.zoom ?? 1], ['zoom', 1]]) if (fresh[one] === usual && (one !== 'zoom' || fresh.end_zoom === undefined)) delete fresh[one]; keep(segment, 'framing', Object.keys(fresh).length ? fresh : undefined, undefined); };
  const colour = (name, value) => { const fresh = {...segment.look}; keep(fresh, name, value, 0); keep(segment, 'look', Object.keys(fresh).length ? fresh : undefined, undefined); };
  const near = Math.max(framing.zoom, framing.end_zoom ?? 1) > 1;
  return {title: 'Framing and colour', inside: [ui.stack({gap: 'normal', inside: [
    dial('Closer', framing.zoom, [1, 2, .01], percent, value => frame('zoom', value), 'closer'),
    dial('Ends at', framing.end_zoom ?? framing.zoom, [1, 2, .01], percent, value => frame('end_zoom', value), 'endsat'),
    ...near ? [dial('Left and right', framing.x, [-1, 1, .02], signed, value => frame('x', value)), dial('Up and down', framing.y, [-1, 1, .02], signed, value => frame('y', value))] : [],
    ...COLOURS.map(([name, label]) => dial(label, look[name] || 0, [-1, 1, .02], signed, value => colour(name, value)))]})],
    ...before?.clip || set ? {actions: {inside: [before?.clip ? ui.button({label: 'Match the shot before', icon: 'swap', note: 'matching', does: () => matchBefore(segment, before)}) : null, set ? ui.button({label: 'Back to plain', icon: 'undo', does: () => change(() => { delete segment.framing; delete segment.look; })}) : null]}} : {}};
}
