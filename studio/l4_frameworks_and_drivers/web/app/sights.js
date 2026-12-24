// The sign at the head of each section, all in one plain style. What a section is set to is told in words, beside its name.
import {EXAMPLES} from './examples/list.js';
import {el, icon} from './base.js';

const here = name => new URL(name, import.meta.url).href;
const picture = (file, more = '') => `<img src="${here(file)}" alt="" ${more}>`;
const drawn = (inner, size = 34) => `<svg viewBox="0 0 ${size} ${size}" aria-hidden="true">${inner}</svg>`;
const bar = (x, y, width, height, kind = 'a', round = Math.min(width, height) / 2) => `<rect class="${kind}" x="${x}" y="${y}" width="${width}" height="${height}" rx="${round}"/>`;
const wave = (highs, gap = 5.2) => highs.map((high, at) => bar(17 - highs.length * gap / 2 + at * gap + gap / 2 - 1.5, 17 - high / 2, 3, high, at % 2 ? 'b' : 'a')).join('');

const SIGN = {Template: 'text', Look: 'palette', Style: 'palette', Frame: 'layout', Voice: 'voice', Recording: 'voice', Music: 'music', Arrangement: 'sliders', Score: 'score', Effect: 'compare', Task: 'check', LoRAs: 'layers', Results: 'grid', Quality: 'aperture'};
export const sight = name => el('i', {className: 'gist'}, icon(SIGN[name] || 'sliders'));
/** A model is shown by something it really made. One without an example shows the kind of thing it makes. */
export function modelSight(model, kind) {
  const own = EXAMPLES.find(one => one.recipe.model === model?.id), file = own && (own.still || !own.bars && own.file), node = el('i', {className: 'model-sight', data: {kind}});
  node.innerHTML = file ? picture(`examples/${file}`) : kind === 'voice' || kind === 'song' ? drawn(wave(kind === 'voice' ? [8, 18, 28, 14, 22, 9] : [14, 26, 18, 30, 12, 20])) : drawn(bar(4, 8, 26, 18, 'b', 4) + '<circle class="a" cx="12" cy="14" r="2.500"/><path class="a" d="M6 24l8-7 5 4 4-3 5 6z"/>');
  return node;
}
