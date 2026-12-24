// What "Feeling lucky" draws. Each idea is put together from parts, so there are millions, and no model is asked.
import {language} from '../i18n.js';
import * as luck from './luck.js';
import * as chinese from './luck-zh.js';

const spoken = {...luck, ...language === 'zh-TW' && chinese};   // what is said and sung follows the page; what is drawn stays in English
// Each list is dealt like a deck: no part comes back before the whole list was used, also after a reload.
const KEPT = 'luck3', decks = (() => { try { return JSON.parse(localStorage[KEPT] || '{}'); } catch { return {}; } })();   // a damaged deck is only shuffled again
delete localStorage.luck; delete localStorage.luck2;   // the decks of the shorter lists
function shuffled(size) {
  const order = [...Array(size).keys()];
  for (let at = size - 1; at > 0; at--) { const other = Math.floor(Math.random() * (at + 1)); [order[at], order[other]] = [order[other], order[at]]; }
  return order;
}
function deal(name, list) {
  let deck = decks[name];
  if (!Array.isArray(deck) || !deck.length || deck.some(at => !(at in list))) deck = shuffled(list.length);
  decks[name] = deck;
  return list[deck.pop()];
}
const part = name => deal(name, luck[name]);
const chance = share => Math.random() < share;
const place = () => chance(.6) ? `${part('OUTSIDE')} ${part('SKY')}` : `${part('INSIDE')}, ${part('LAMP')}`;
const being = () => `${part('WHO')} ${part('DOING')} ${place()}.`;
const object = () => `${part('THING')} ${part('MADE')}, ${place()}.`;
const say = () => { const at = deal(`${language}-line`, spoken.LINES.map((_, index) => index)), [frame, ...blanks] = spoken.LINES[at]; return frame.replace(/\{(\d)\}/g, (_, blank) => deal(`${language}-line-${at}-${blank}`, blanks[blank])); };
function song() {
  const [name, ...players] = part('GENRE'), band = shuffled(players.length).slice(0, 3).map(at => players[at]).join(', '), sound = `${part('MOOD')} ${name}, ${band}`, speed = `${64 + 2 * Math.floor(Math.random() * 38)} bpm`;
  const text = sung => `${sound[0].toUpperCase()}${sound.slice(1)}, ${sung}, ${speed}`;
  if (chance(.25)) return {text: text('instrumental'), lyrics: ''};
  const at = deal(`${language}-verse`, spoken.VERSES.map((_, index) => index)), [verse, chorus] = spoken.VERSES[at], line = (kind, list) => deal(`${language}-verse-${at}-${kind}`, list);
  return {text: text(deal(`${language}-singer`, spoken.SINGER)), lyrics: `[verse]\n${line(0, verse)}\n${line(0, verse)}\n[chorus]\n${line(1, chorus)}\n${line(1, chorus)}`};
}
const DRAWN = {
  picture: () => ({text: `${chance(.7) ? being() : object()} ${chance(.5) ? `${part('TWIST')} ` : ''}${part('LOOK')}`}),
  clip: () => ({text: `${being()} ${part('HAPPENS')} ${part('MOVE')} ${part('SOUND')}`}),
  voice: () => ({text: say()}), song,
  change: () => ({text: `Turn it into ${part('STYLE')}. ${part('WEATHER')} ${part('EXTRA')}${chance(.5) ? ` ${part('EXTRA')}` : ''}`}),
  move: () => ({text: `${part('WORLD')} ${part('TURNS')} ${part('MOVE')} ${part('SOUND')}`}),
};
export const hasIdea = action => !!action && action.id in DRAWN;
export function idea(action) {
  const drawn = DRAWN[action.id]();
  if (document.documentElement.dataset.keep !== 'no') localStorage[KEPT] = JSON.stringify(decks);
  return drawn;
}
