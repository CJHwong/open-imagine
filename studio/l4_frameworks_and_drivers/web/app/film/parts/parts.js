// The parts of the editor. A screen is built from these and from nothing else: no own buttons, sizes, spaces or styles.
// Each part takes one object. A word it does not know is an error, so a mistake shows at once and not in a picture later.
import {el, icon, said} from '../dom.js';
import {tip} from '../../tips.js';
import {NOTES} from '../notes.js';

/** Every part also takes "id", "data" and "note". The note says what it is for, when the pointer rests on it. */
const part = (name, allowed, needed, build) => (given = {}) => {
  const {id, data, ...options} = given, rest = 'note' in allowed ? undefined : options.note;
  if (!('note' in allowed)) delete options.note;
  for (const key of Object.keys(options)) {
    if (!(key in allowed)) throw new TypeError(`${name} does not know "${key}". It takes: ${Object.keys(allowed).join(', ')}.`);
    const list = allowed[key];
    if (Array.isArray(list) && options[key] !== undefined && !list.includes(options[key])) throw new TypeError(`${name}: "${key}" is one of ${list.join(', ')}, not "${options[key]}".`);
  }
  for (const key of needed) if (options[key] === undefined || options[key] === '') throw new TypeError(`${name} needs "${key}".`);
  const node = build(options);
  if (id) node.id = id;
  if (data) Object.assign(node.dataset, data);
  if (rest) { tip(node, NOTES[rest] || (typeof rest === 'string' ? {text: rest} : rest)); node.removeAttribute('title'); }
  return node;
};
// The ring round a control is for people who move with the Tab key. Chrome also draws it after a mouse press on a menu, so a press takes it away and Tab brings it back.
addEventListener('pointerdown', () => { document.documentElement.dataset.hand = ''; }, true);
addEventListener('keydown', event => { if (event.key === 'Tab') delete document.documentElement.dataset.hand; }, true);
const any = true, yes = [true, false], SMALL = ['small', 'normal'], TINY = ['tiny', 'small', 'normal'];
const present = list => [list].flat(2).filter(one => one !== null && one !== undefined && one !== false);
/** What a press does. When it fails, now or later, the page says why. */
const run = does => function (event) { try { Promise.resolve(does.call(this, event)).catch(said); } catch (error) { said(error); } };
const press = (does, props) => ({type: 'button', ...does && {onclick: run(does)}, ...props});
/** A picture is an address, or a picture or film that is drawn already. */
const seen = src => src instanceof Node ? src : el('img', {src, alt: ''});

/* ---- Containers: the only things that make space ---- */
export const stack = part('stack', {gap: ['close', 'normal', 'wide'], inside: any}, ['inside'], ({gap = 'wide', inside}) => el('div', {className: 'ui-stack', data: {gap}}, ...present(inside)));
/** Things side by side. What stands in `end` goes to the right and stays together. */
export const line = part('line', {inside: any, end: any}, ['inside'], ({inside, end = []}) => {
  const last = present(end);
  return el('div', {className: 'ui-line'}, ...present(inside), last.length ? el('div', {className: 'ui-line ui-end'}, ...last) : null);
});

/* ---- Words ---- */
const words = (name, tag) => (text, {own = false} = {}) => el(tag, {className: `ui-${name}`, ...own && {translate: false}}, text);
export const title = words('title', 'h2'), heading = words('heading', 'h3'), say = words('words', 'p'), note = words('note', 'p'), label = words('label', 'span');
/** Small buttons that belong together. A thin line stands between two groups. */
export const group = part('group', {label: any, inside: any}, ['label', 'inside'], ({label: text, inside}) => el('div', {className: 'ui-group', role: 'group', 'aria-label': text}, ...present(inside)));

/** What the user called something. The only text that may be cut, because resting on it shows all of it. A name the page gave is not `own`. */
export const named = (text, {own = true} = {}) => el('span', {className: 'ui-name', title: text, ...own && {translate: false}}, text);

/* ---- Things to press ---- */
/** `folds`: in a narrow strip only its icon stays, with the same name. */
export const button = part('button', {label: any, kind: ['make', 'main', 'plain', 'risky'], size: SMALL, icon: any, busy: yes, off: yes, on: yes, folds: yes, does: any}, ['label'], ({label: text, kind = 'plain', size = 'normal', icon: glyph, busy = false, off = false, on, folds = false, does}) =>
  el('button', press(does, {className: 'ui-button', disabled: off || busy, data: {kind, size, ...folds && {folds: ''}}, ...folds && {'aria-label': text}, ...on !== undefined && {'aria-pressed': String(on)}, ...busy && {'aria-busy': 'true'}}), busy ? icon('undo') : glyph ? icon(glyph) : null, el('span', {}, text)));
/** An icon alone always has a name, which shows when the pointer rests on it. */
export const iconButton = part('iconButton', {icon: any, label: any, kind: ['plain', 'main'], size: TINY, on: yes, off: yes, does: any}, ['icon', 'label'], ({icon: glyph, label: text, kind = 'plain', size = 'normal', on, off = false, does}) =>
  el('button', press(does, {className: 'ui-icon', 'aria-label': text, title: text, disabled: off, data: {size, kind}, ...on !== undefined && {'aria-pressed': String(on)}}), icon(glyph)));
export const choice = part('choice', {label: any, value: any, options: any, does: any}, ['label', 'options'], ({label: text, value, options, does}) =>
  el('select', {className: 'ui-choice', 'aria-label': text, onchange: run(function () { return does?.(this.value); })}, options.map(([id, name]) => el('option', {value: id, selected: String(id) === String(value)}, name))));
/** A setting whose answer is picked from a list: its name on the left, the answer on the right. */
export const pick = part('pick', {label: any, value: any, options: any, does: any}, ['label', 'options'], ({label: text, ...how}) => setting({label: text, control: choice({label: text, ...how})}));
export const segments = part('segments', {label: any, value: any, options: any, does: any}, ['label', 'options'], ({label: text, value, options, does}) => {
  if (options.length > 4) throw new TypeError('segments shows up to 4 options. Use choice for more.');
  const node = el('div', {className: 'ui-segments', role: 'group', 'aria-label': text}, options.map(([id, name]) => el('button', press(() => { for (const one of node.children) one.setAttribute('aria-pressed', String(one.dataset.id === String(id))); return does?.(id); }, {'aria-pressed': String(id === value), data: {id}}), name)));
  let whole = 0;   // side by side while they fit, under each other when they do not
  new ResizeObserver(() => { if (!node.hasAttribute('data-narrow')) whole = node.scrollWidth; node.toggleAttribute('data-narrow', whole > node.clientWidth + 1); }).observe(node);
  return node;
});
/** What can be done with the thing in hand. Every way is in sight. A sentence in plain words says what the chosen one does, and under it
    stands the technique by its real name, with an "i" that tells what the model gets and what to expect. A way without these is an error. */
/** The name of the thing in hand, where there is nothing to choose. */
const lead = (glyph, text, own = false) => el('div', {className: 'ui-lead'}, icon(glyph), heading(text, {own}));
export const about = part('about', {icon: any, label: any, own: yes, says: any, action: any}, ['icon', 'label'], ({icon: glyph, label: text, own = false, says, action}) => el('div', {className: 'ui-modes'}, action ? line({inside: [lead(glyph, text, own)], end: action}) : lead(glyph, text, own), says ? el('div', {className: 'ui-told'}, note(says)) : null));
export const modes = part('modes', {label: any, value: any, options: any, does: any}, ['label', 'options'], ({label: text, value, options, does}) => {
  for (const one of options) if (!one.says || !one.icon || !one.how?.name || !one.how.gets || !one.how.expect) throw new TypeError(`modes: "${one.label}" needs icon, says, and how with name, gets and expect.`);
  const told = el('div', {className: 'ui-told'}), tell = one => one && told.replaceChildren(note(one.says), button({icon: 'info', label: /\(([^)]+)\)$/.exec(one.how.name)?.[1] || one.how.name, size: 'small', note: {name: one.how.name, text: 'Press for what the model gets, and what to expect.'}, does: event => open(win({title: one.label, note: one.says, inside: [
    stack({gap: 'close', inside: [label('Technique'), say(one.how.name)]}), stack({gap: 'close', inside: [label('What the model gets'), say(one.how.gets)]}), stack({gap: 'close', inside: [label('What to expect'), say(one.how.expect)]})]}), event.currentTarget)}));
  const row = el('div', {role: 'group', 'aria-label': text}, options.map(one => el('button', press(() => { for (const other of row.children) other.setAttribute('aria-pressed', String(other.dataset.id === one.id)); tell(one); return does?.(one.id); }, {'aria-pressed': String(one.id === value), data: {id: one.id}}), icon(one.icon), el('span', {}, one.label))));
  tell(options.find(one => one.id === value));
  return el('div', {className: 'ui-modes'}, options.length > 1 ? row : lead(options[0].icon, options[0].label), told);
});
export const toggle = part('toggle', {label: any, on: yes, does: any}, ['label'], ({label: text, on = false, does}) => el('button', press(function () { const now = this.getAttribute('aria-checked') !== 'true'; this.setAttribute('aria-checked', String(now)); does?.(now); }, {className: 'ui-switch', role: 'switch', 'aria-checked': String(on)}), el('span', {}, text), el('i')));
const RANGE = {label: any, value: any, from: any, to: any, step: any, moves: any, does: any};
/** A handle on a line. `moves` hears every step of a drag, `does` hears where it ended. */
export const range = part('range', RANGE, ['label', 'value', 'from', 'to'], ({label: text, value, from, to, step = 1, moves, does}) => {
  const node = el('input', {className: 'ui-range', type: 'range', min: from, max: to, step, value, 'aria-label': text}), at = () => node.style.setProperty('--at', `${(node.value - from) / (to - from) * 100}%`);
  node.oninput = () => { at(); moves?.(Number(node.value)); }; node.onchange = run(() => does?.(Number(node.value))); node.moved = at; at();
  return node;
});
export const slider = part('slider', {...RANGE, shows: any}, ['label', 'value', 'from', 'to'], ({shows = String, moves, ...how}) => {
  const out = el('output', {}, shows(how.value));
  return el('div', {className: 'ui-slider'}, el('span', {}, how.label), out, range({...how, moves: value => { out.textContent = shows(value); return moves?.(value); }}));
});

/* ---- Things to type in ---- */
/** `types` hears every key, `does` hears the words when the field is left, `sends` hears Return with Command. Escape puts back what stood there. */
export const field = part('field', {label: any, value: any, hint: any, lines: ['one', 'many'], rows: any, list: any, short: any, wide: any, types: any, sends: any, does: any}, ['label'], ({label: text, value = '', hint = '', lines = 'one', rows = 2, list, short, wide, types, sends, does}) => {
  const many = lines === 'many', node = el(many ? 'textarea' : 'input', {className: many ? 'ui-area' : 'ui-input', 'aria-label': text, value, placeholder: hint, autocomplete: 'off', ...many && {rows}, ...list && {list}, ...(short || wide) && {data: {[short ? 'short' : 'wide']: ''}}, onchange: run(function () { return does?.(this.value); })});
  if (many && rows > 2) node.style.setProperty('--rows', rows);
  if (types) node.oninput = () => types(node.value);
  node.onkeydown = event => {
    event.stopPropagation();
    if (event.key === 'Escape') { if (does && !types) node.value = value; node.blur(); }
    if (event.key === 'Enter' && !many) node.blur();
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) sends?.();
  };
  return node;
});
/** A number with its unit. */
/** The words of the box. Names in `tags` are written <Mina> and look like one piece. A copy of the words lies behind the field and is what you see. */
export const prose = part('prose', {name: any, label: any, value: any, hint: any, tags: any, types: any, sends: any}, ['name', 'label'], ({name, tags = [], types, ...how}) => {
  const behind = el('div', {className: 'ui-behind', 'aria-hidden': 'true', translate: false}), list = [...tags].sort((one, two) => two.length - one.length).map(one => one.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')), tag = new RegExp(`(<(?:${[...list, '(?:Picture|Video|Audio) \\d+'].join('|')})>)`, 'g');
  const draw = text => behind.replaceChildren(...text.split(tag).map((one, at) => at % 2 ? el('span', {className: 'ui-tag'}, el('i', {}, '<'), one.slice(1, -1), el('i', {}, '>')) : one), '\u200b');
  const node = field({...how, lines: 'many', types: text => { draw(text); types?.(text); }}), keys = node.onkeydown;
  node.id = name;
  node.onscroll = () => { behind.scrollTop = node.scrollTop; };
  node.onkeydown = event => {   // a tag goes in one press
    const {selectionStart: at, selectionEnd: last, value} = node, end = event.key === 'Backspace' && at === last && [...value.slice(0, at).matchAll(tag)].at(-1);
    if (end && end.index + end[0].length === at) node.setSelectionRange(end.index, at);
    return keys(event);
  };
  draw(node.value);
  return el('div', {className: 'ui-said'}, behind, node);
});
/** Puts a name into the words where the caret is, or at the end when nobody wrote yet. */
export function putTag(node, name) {
  const at = node.dataset.used ? node.selectionStart : node.value.length, before = node.value.slice(0, at), after = node.value.slice(node.dataset.used ? node.selectionEnd : at);
  node.focus();
  if (!node.dataset.used) node.setSelectionRange(at, at);
  document.execCommand('insertText', false, `${before && !/\s$/.test(before) ? ' ' : ''}<${name}>${/^[\s.,;:!?，。、；：！？]/.test(after) ? '' : ' '}`);   // so Undo in the field takes it out again
}
document.addEventListener('focusin', event => { if (event.target.matches('.ui-said > textarea')) event.target.dataset.used = ''; });
export const number = part('number', {label: any, value: any, unit: any, from: any, step: any, does: any}, ['label', 'value'], ({label: text, value, unit = '', from, step = 1, does}) => {
  const node = el('input', {className: 'ui-input', type: 'number', 'aria-label': text, value, step, ...from !== undefined && {min: from}, onchange: run(() => { const read = Number(node.value); return node.value !== '' && Number.isFinite(read) ? does?.(read) : undefined; })});
  node.onkeydown = event => { event.stopPropagation(); if (event.key === 'Enter') node.blur(); if (event.key === 'Escape') { node.value = value; node.blur(); } };
  return el('span', {className: 'ui-number'}, node, unit ? note(unit) : null);
});

/* ---- Pictures ---- */
export const face = part('face', {src: any, size: ['tiny', 'small', 'large'], kind: ['person', 'place', 'thing', 'music', 'voice', 'video', 'plus']}, [], ({src, size = 'small', kind = 'person'}) => el('span', {className: 'ui-face', data: {size, kind}}, src ? seen(src) : icon(kind)));
/** `fresh` puts a dot on it: something new was made for it. */
export const person = part('person', {name: any, own: yes, src: any, kind: any, on: yes, fresh: yes, does: any}, ['name'], ({name, own = true, src, kind, on, fresh = false, does}) => el('button', press(does, {className: 'ui-person', ...on !== undefined && {'aria-pressed': String(on)}}), face({src, size: 'large', kind}), named(name, {own}), fresh ? el('i', {className: 'ui-dot', 'aria-label': 'New'}) : null));
/** Someone or something a shot uses. A press on the name puts it in the words, the arrow opens the rest. */
export const chip = part('chip', {name: any, own: yes, pictures: any, kind: any, does: any, opens: any}, ['name'], ({name, own = true, pictures = [], kind, does, opens}) => el('span', {className: 'ui-chip'},
  el(does ? 'button' : 'span', does ? press(does, {'aria-label': `Put ${name} in the words`}) : {}, el('span', {className: 'ui-faces'}, ...(pictures.length ? pictures.slice(0, 3) : [undefined]).map(src => face({src, kind}))), named(name, {own})),
  opens ? el('button', press(opens, {'aria-label': `Pictures of ${name}`, title: `Pictures of ${name}`}), icon('caret')) : null));
/** The two pictures a new part runs between, and when. Without a last picture it ends freely. */
export const between = part('between', {first: any, last: any, shape: any, words: any}, ['first', 'words'], ({first, last, shape = [16, 9], words: text}) => {
  const node = el('div', {className: 'ui-between'}, el('span', {}, first), icon('arrow'), el('span', {data: last ? {} : {state: 'open'}}, last || null), text);
  node.style.setProperty('--shape', shape[0] / shape[1]);
  return node;
});
const TILE = {id: any, name: any, own: yes, icon: any, more: any, faces: any, note: any, src: any, label: any, tag: any, badge: any, on: yes, state: ['ready', 'making', 'failed', 'add', 'words'], share: any, words: any, control: any, does: any};
const picture = ({name, src, badge, icon: glyph, note: more, on, state = 'ready', share, words: text, does}, shape = 'wide') => {
  const inside = state === 'making' ? [el('span', {}, text || 'Making'), bar(share)] : state === 'failed' ? [icon('alert'), el('span', {}, text || 'It did not work')] : state === 'add' ? [icon('plus'), el('span', {}, text || name)] : state === 'words' ? [text] : glyph && !src ? [icon(glyph)] : null;
  const node = el('button', press(does, {className: 'ui-picture', 'aria-label': typeof text === 'string' && text || name, data: {shape, state}, ...on !== undefined && {'aria-pressed': String(on)}}), src ? seen(src) : null, inside ? el('span', {className: 'ui-inside'}, ...inside) : null, badge ? el('span', {className: 'ui-badge'}, badge) : null, on ? el('i', {className: 'ui-tick'}, icon('check')) : null);
  if (more) tip(node, NOTES[more] || (typeof more === 'string' ? {text: more} : more));
  return node;
};
const known = one => { for (const key of Object.keys(one)) if (!(key in TILE)) throw new TypeError(`a tile does not know "${key}". It takes: ${Object.keys(TILE).join(', ')}.`); };
/** One picture with nothing under it. */
export const still = (one, shape) => { known(one); return picture(one, shape); };
/** Pictures in a grid. When one of them has a tag or a control, all keep the room for it, so the rows stay level. `more` opens what can be done with one. */
export const tiles = part('tiles', {list: any, size: ['small', 'normal', 'large', 'pair'], shape: ['wide', 'square']}, ['list'], ({list, size = 'normal', shape = 'wide'}) => {
  list.forEach(known);
  const tags = list.some(one => one.tag), controls = list.some(one => one.control);
  const node = el('div', {className: 'ui-tiles', data: {size}}, list.map(one => one.state === 'add' ? el('div', {className: 'ui-tile', data: one.id ? {id: one.id} : {}}, picture(one, shape)) : el('div', {className: 'ui-tile', data: one.id ? {id: one.id} : {}}, picture(one, shape),
    el('div', {className: 'ui-stack', data: {gap: 'close'}}, el('div', {className: 'ui-caption'}, named(one.name, {own: one.own}), one.faces?.length ? el('span', {className: 'ui-faces'}, ...one.faces.map(src => face({src, size: 'tiny'}))) : null, one.more ? iconButton({icon: 'more', label: `What you can do with ${one.name}`, size: 'tiny', does: one.more}) : null), tags ? el('span', {className: 'ui-label'}, one.tag || '\u00a0') : null), controls ? el('div', {className: 'ui-slot'}, one.control || null) : null)));
  if (controls) new ResizeObserver((_, watch) => {   // a tile is never narrower than the longest answer under it
    const pen = document.createElement('canvas').getContext('2d'), widths = [...node.querySelectorAll('.ui-choice')].flatMap(one => { const style = getComputedStyle(one); pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`; return [...one.options].map(option => pen.measureText(option.text).width + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)); });
    const least = Math.ceil(Math.max({small: 88, normal: 144, large: 208}[size], ...widths) + 2);
    if (node.style.getPropertyValue('--least') !== `${least}px`) node.style.setProperty('--least', `${least}px`);
  }).observe(node);
  return node;
});

/** The box where things are asked for. Its order and its height are fixed, so it is the same everywhere and nothing moves when the mode changes. */
/** `takes` and `more` stand at both ends of the helping buttons, the same place for everything. */
/** The box keeps its size. `shelf` opens between the names and the words, and takes the room of the words when there is not enough for both. */
export const box = part('box', {modes: any, uses: any, takes: any, more: any, news: any, shelf: any, words: any, settings: any, helps: any, time: any, make: any}, ['words'], ({modes: ways, uses = [], takes, more, news, shelf, words: text, settings = [], helps = [], time, make}) => el('div', {className: 'ui-boxed'}, el('section', {className: 'ui-box', data: shelf ? {open: ''} : {}},
  ...present([ways, present(uses).length ? line({data: {row: 'uses'}, inside: uses}) : null, news, shelf ? el('div', {className: 'ui-shelf'}, shelf) : null, text, present(settings).length ? line({data: {row: 'settings'}, inside: settings}) : null, line({data: {row: 'go'}, inside: [takes, ...present(helps), more], end: [time instanceof Node ? time : time ? note(time) : null, make]})]))));

/* ---- Rows and messages ---- */
export const setting = part('setting', {label: any, control: any}, ['label', 'control'], ({label: text, control}) => el('div', {className: 'ui-setting'}, say(text), control));
export const entry = part('entry', {name: any, own: yes, note: any, start: any, end: any, on: yes, does: any}, ['name'], ({name, own = true, note: more, start, end = [], on = false, does}) => el(does ? 'button' : 'div', {...does && press(does), className: 'ui-entry', ...on && {'aria-current': 'true'}}, start || null, stack({gap: 'close', inside: [named(name, {own}), more ? label(more) : null]}), ...present([end])));
/** One of a list that can be changed: what it is on the left, its fields, and what can be done with it on the right. */
export const item = part('item', {mark: any, inside: any, end: any}, ['mark', 'inside'], ({mark, inside, end = []}) => el('div', {className: 'ui-item'}, el('span', {className: 'ui-mark'}, mark), stack({gap: 'close', inside}), line({inside: end})));
/** Small facts in one line, each an icon and a name. Resting on one says what it means. */
export const facts = part('facts', {list: any}, ['list'], ({list}) => el('div', {className: 'ui-facts'}, list.map(one => { const node = el('span', {}, icon(one.icon), el('span', {className: 'ui-label', translate: false}, one.name)); if (one.says) tip(node, {text: one.says}); return node; })));
/** Keys and what they do. */
export const keys = part('keys', {list: any}, ['list'], ({list}) => el('div', {className: 'ui-keys'}, list.flatMap(([key, does]) => [el('kbd', {className: 'ui-label', translate: false}, key), say(does)])));
export const notice = part('notice', {text: any, kind: ['ready', 'quiet', 'wrong'], action: any}, ['text'], ({text, kind = 'ready', action}) => el('div', {className: 'ui-notice', role: kind === 'wrong' ? 'alert' : 'status', data: {kind}}, kind === 'wrong' ? icon('alert') : null, text instanceof Node ? text : say(text), ...present([action])));
/** A short message over the page, on one line, with one thing to do about it. */
export const flash = part('flash', {text: any, action: any}, ['text'], ({text, action}) => el('div', {className: 'ui-flash', role: 'status'}, say(text), ...present([action])));
export function bar(share) {
  const node = el('i', {className: 'ui-bar'});
  if (share === undefined) node.dataset.unknown = ''; else node.style.setProperty('--at', `${Math.round(share * 100)}%`);
  return node;
}
/** How far something is. `node.now({...})` moves it on without drawing it again. */
export const progress = part('progress', {text: any, share: any, left: any}, ['text'], ({text, share, left = ''}) => {
  const words = say(text), time = note(left), line = bar(share);
  time.translate = false;
  const node = el('div', {className: 'ui-progress', role: 'status'}, words, time, line);
  node.now = now => {
    if (words.dataset.said !== now.text) { words.dataset.said = now.text; words.textContent = now.text; }
    if (time.textContent !== (now.left || '')) time.textContent = now.left || '';
    if (now.share === undefined) line.dataset.unknown = ''; else { delete line.dataset.unknown; line.style.setProperty('--at', `${Math.round(now.share * 100)}%`); }
  };
  words.dataset.said = text;
  return node;
});

/* ---- Surfaces ---- */
export const card = part('card', {inside: any}, ['inside'], ({inside}) => el('section', {className: 'ui-card'}, stack({inside})));
const framed = (node, {title: name, own = false, note: text, inside, actions}, close) => {
  node.append(el('div', {className: 'ui-head'}, el('div', {className: 'ui-stack', data: {gap: 'close'}}, ...present([heading(name, {own}), text ? note(text) : null])), ...close ? [iconButton({icon: 'x', label: 'Close', size: 'small', does: close})] : []), el('div', {className: 'ui-body'}, stack({inside})));
  if (actions) node.append(el('div', {className: 'ui-feet'}, line(actions)));
  return node;
};
const FRAME = {title: any, own: yes, note: any, inside: any, actions: any};
/** A small window over the page. The words and the buttons stay in sight; only what is between them scrolls. */
export const win = part('win', {...FRAME, size: ['small', 'normal', 'large', 'wide']}, ['title', 'inside'], options => { const node = el('section', {className: 'ui-window', popover: 'auto', 'aria-label': options.title, data: {size: options.size || 'normal'}}); return framed(node, options, event => event.currentTarget.closest('[popover]').hidePopover()); });
/** Takes the place of the box, at the same size: a list that stays open while the rest of the page is used. */
export const pane = part('pane', {...FRAME, close: any}, ['title', 'inside'], ({close, ...options}) => el('div', {className: 'ui-boxed'}, framed(el('section', {className: 'ui-box ui-pane'}), options, close)));
/** A large window that waits for an answer. */
export const sheet = part('sheet', {...FRAME, size: ['normal', 'large']}, ['title', 'inside'], options => { const node = el('dialog', {className: 'ui-sheet', 'aria-label': options.title, data: {size: options.size || 'normal'}}); return framed(node, options, event => event.currentTarget.closest('dialog').close()); });
export const menu = part('menu', {label: any, items: any}, ['label', 'items'], ({label: text, items}) => { const node = el('div', {className: 'ui-menu', popover: 'auto', 'aria-label': text}, items.map(one => el('button', press(() => { node.hidePopover(); one.does?.(); }, {data: {kind: one.kind || 'plain'}}), icon(one.icon), el('span', {}, one.label), one.key ? el('kbd', {}, one.key) : null))); return node; });
let shut = null, up = null;   // the button whose window is open, and the one whose window its own press is closing
document.addEventListener('pointerdown', event => { const by = event.target.closest?.('button'); shut = up && by && keyOf(by) === up.key ? up.key : null; }, true);
const keyOf = by => by.id || by;
/** Opens a window or a menu beside what was pressed: above or below it, never over it, never past the edge of the page. A second press on the same button closes it. */
export function open(node, by) {
  const key = keyOf(by), again = shut === key || up?.key === key;
  shut = null;
  if (again) { if (up?.node.matches(':popover-open')) up.node.hidePopover(); return false; }
  const at = by.getBoundingClientRect();
  if (!node.isConnected) document.body.append(node);
  const inner = by.closest('[popover]');   // a window opened from a window leaves the first one open
  node.addEventListener('beforetoggle', event => { if (event.newState === 'closed' && up?.node === node) up = null; });
  node.addEventListener('toggle', event => { if (event.newState === 'closed') node.remove(); });
  node.showPopover({source: by});
  if (!inner) up = {key, node};
  const above = at.top - 16, below = innerHeight - at.bottom - 16, over = above > below;   // on the side with more room, so it never lies on the buttons under the one that was pressed
  node.style.maxHeight = `${Math.max(160, over ? above : below)}px`;
  node.style.left = `${Math.max(8, Math.min(at.left, innerWidth - node.offsetWidth - 8))}px`;
  // It hangs on the edge near its button, so it grows away from the button when it gets more to show.
  node.style.top = over ? 'auto' : `${at.bottom + 8}px`;
  node.style.bottom = over ? `${innerHeight - at.top + 8}px` : 'auto';
  return true;
}

/* ---- The frame of the screen ---- */
/** A strip of buttons across the page: what stands left, in the middle and right. When it gets narrow, buttons that fold keep only their icon. */
export const strip = part('strip', {start: any, middle: any, end: any}, ['start'], ({start, middle = [], end = []}) => el('div', {className: 'ui-strip'}, el('div', {}, line({inside: start}), present(middle).length ? line({inside: middle}) : null, line({inside: end}))));
/** Things beside each other that need room, such as two lists. They go under each other when there is none. */
export const columns = part('columns', {inside: any}, ['inside'], ({inside}) => el('div', {className: 'ui-columns'}, ...present(inside)));

/* ---- The film ---- */
export const track = part('track', {kind: ['shot', 'line', 'sound', 'title'], name: any, clips: any}, ['kind', 'name', 'clips'], ({kind, name, clips}) => el('div', {className: 'ui-track', data: {kind}}, label(name), el('div', {}, clips.map(one => {
  const node = el('button', press(one.does, {className: 'ui-clip', 'aria-pressed': String(!!one.on), data: {state: one.state || 'ready'}}), one.src ? el('img', {src: one.src, alt: ''}) : null, named(one.name));
  node.style.setProperty('--from', one.from); node.style.setProperty('--long', one.long);
  return node;
}))));
