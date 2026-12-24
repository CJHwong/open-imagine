// The words of a song, as one column to read. They stay still: no engine here says when a line is sung, and a guess from the
// score was taken out because a guessed time reads as a wrong one.
import {el} from './base.js';

export const sungOf = item => (item.recipe?.lyrics || item.plan?.lyrics || '').trim();
const SECTION = /^(?:[a-z]+[ -]){0,2}(?:intro|verse|chorus|hook|refrain|bridge|breakdown|interlude|instrumental|solo|outro|rap|coda)(?: ?\d+| [a-d])?$/i, HAN = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/g;
/** "[Verse 2]" names a part. "[Distant music box]" tells the model how to play: it is not sung, so it is only in the details. */
function partsOf(words) {
  const parts = [];
  let gap = false;
  for (const line of words.split(/\r?\n/).map(one => one.trim())) {
    const told = /^\[(.+)\]$/.exec(line)?.[1].split(/\s*[:|,(]|\s[-–]\s/)[0].trim();
    if (told && (SECTION.test(told) || HAN.test(told) && told.length < 8)) parts.push({name: told[0].toUpperCase() + told.slice(1).toLowerCase(), lines: []});
    HAN.lastIndex = 0;
    if (told) continue;
    if (!line) { gap = true; continue; }
    if (!parts.length) parts.push({name: '', lines: []});
    const {lines} = parts.at(-1);
    lines.push({text: line, gap: gap && lines.length > 0});
    gap = false;
  }
  return parts.filter(part => part.lines.length);
}
export function lyrics(item) {
  return el('div', {className: 'lyrics pickable', role: 'region', tabIndex: 0, 'aria-label': 'Words sung'}, el('div', {className: 'column'}, ...partsOf(sungOf(item)).map(part => el('section', {}, part.name ? el('h3', {textContent: part.name}) : null, ...part.lines.map(line => el('p', {className: line.gap ? 'gap' : '', textContent: line.text, translate: false}))))));
}
