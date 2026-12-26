// How a shot is finished: its framing, its colour, and how it joins the shot before it. The player and the export share these numbers, so the export looks like the screen.
import {FPS, end} from './project.js';

const WARM = '255, 138, 20', COOL = '20, 120, 255', MOST_WARMTH = .5;
export const COLOURS = [['light', 'Light'], ['contrast', 'Contrast'], ['colour', 'Colour'], ['warmth', 'Warmth']];
export const JOINS = {cut: 'Cut', dissolve: 'Dissolve', black: 'From black'};
const near = (one, two) => Math.abs(one - two) < 1.5 / FPS;

export const filterOf = ({light = 0, contrast = 0, colour = 0} = {}) => light || contrast || colour ? `brightness(${1 + light / 2}) contrast(${1 + contrast / 2}) saturate(${1 + colour})` : 'none';
export const tintOf = ({warmth = 0} = {}) => warmth ? `rgba(${warmth > 0 ? WARM : COOL}, ${Math.abs(warmth) * MOST_WARMTH})` : '';
/** The part of the picture on show at `share` of the shot: how large, and how far aside, in shares of the frame. */
export function frameAt({zoom = 1, end_zoom = zoom, x = 0, y = 0} = {}, share = 0) {
  const now = zoom + (end_zoom - zoom) * share, spare = (now - 1) / 2;
  return {zoom: now, across: -x * spare, down: -y * spare};
}
export const transformOf = (framing, share) => { const {zoom, across, down} = frameAt(framing, share); return zoom === 1 ? 'none' : `translate(${across * 100}%, ${down * 100}%) scale(${zoom})`; };

/** The shot a dissolve comes out of. Only a neighbour without a gap can be one. */
export function joinOf(shots, segment) {
  const {kind, seconds = .5} = segment.join || {}, before = shots[shots.indexOf(segment) - 1];
  if (!kind || kind === 'cut') return null;
  if (kind === 'dissolve' && !(before?.clip && near(end(before), segment.start))) return null;
  return {kind, seconds: Math.min(seconds, segment.duration), before: kind === 'dissolve' ? before : null};
}
/** How much of a shot shows at a time, between 0 and 1. */
export function strengthAt(shots, segment, time) {
  const join = joinOf(shots, segment), rise = join ? (time - segment.start + 1 / FPS) / join.seconds : 1, fall = segment.fade_out ? (end(segment) - time) / segment.fade_out : 1;
  return Math.max(0, Math.min(1, rise, fall));
}
/** Draw one picture of a clip as its shot is finished. */
export function paint(pen, segment, share, [wide, tall], source, draw) {
  const cover = Math.max(wide / source[0], tall / source[1]), {zoom, across, down} = frameAt(segment.framing, share), [breadth, height] = source.map(side => side * cover * zoom), tint = tintOf(segment.look);
  pen.globalCompositeOperation = 'source-over'; pen.globalAlpha = 1; pen.filter = 'none';
  pen.fillStyle = '#000'; pen.fillRect(0, 0, wide, tall);
  pen.filter = filterOf(segment.look);
  draw(pen, (wide - breadth) / 2 + across * wide, (tall - height) / 2 + down * tall, breadth, height);
  pen.filter = 'none';
  if (!tint) return;
  pen.globalCompositeOperation = 'soft-light'; pen.fillStyle = tint; pen.fillRect(0, 0, wide, tall);
  pen.globalCompositeOperation = 'source-over';
}

// ---- Matching two shots ------------------------------------------------------------------------------------
const SMALL = [96, 54], ROUNDS = 14, GENTLE = {light: .35, colour: .5, warmth: .6};   // past these a picture loses its highlights, and the eye should decide
function measure(pen) {
  const {data} = pen.getImageData(0, 0, ...SMALL), sum = [0, 0, 0, 0], count = data.length / 4;
  for (let at = 0; at < data.length; at += 4) { const [red, green, blue] = [data[at], data[at + 1], data[at + 2]]; sum[0] += .2126 * red + .7152 * green + .0722 * blue; sum[1] += red - blue; sum[2] += Math.max(red, green, blue) - Math.min(red, green, blue); }
  return {light: sum[0] / count / 255, warm: sum[1] / count / 255, colour: sum[2] / count / 255};
}
const within = (name, value) => Math.max(-GENTLE[name], Math.min(GENTLE[name], value));
/** Light, colour and warmth that bring `still` to the level of `target`. Contrast is left to the eye. */
export async function match(target, still) {
  const pen = new OffscreenCanvas(...SMALL).getContext('2d', {willReadFrequently: true}), [goal, mine] = await Promise.all([target, still].map(blob => createImageBitmap(blob)));
  const read = (picture, look) => { paint(pen, {look}, 0, SMALL, [picture.width, picture.height], (into, ...box) => into.drawImage(picture, ...box)); return measure(pen); };
  const wish = read(goal, {}), look = {light: 0, colour: 0, warmth: 0};
  for (let round = 0; round < ROUNDS; round++) {
    const now = read(mine, look);
    look.light = within('light', look.light + (wish.light / Math.max(.02, now.light) - 1) * 1.2);
    look.warmth = within('warmth', look.warmth + (wish.warm - now.warm) * 2);
    look.colour = within('colour', look.colour + (wish.colour / Math.max(.02, now.colour) - 1) * .5);
  }
  return Object.fromEntries(Object.entries(look).map(([name, value]) => [name, Number(value.toFixed(2))]).filter(([, value]) => Math.abs(value) >= .02));
}
