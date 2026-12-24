// Draws any control a model publishes. The same control serves the side panel and the quick menus.
import {listed} from './i18n.js';
import {LOOKS} from './examples/list.js';
import {inputsPanel} from './keyframes.js';
import {$, attempt, el, icon, src, state} from './base.js';
import {CHOICE, GROUP, helpOf, RATIO, SECTION} from './help.js';
import {changed, valueOf} from './models.js';
import {cardOf} from './templates.js';
import {gliding} from './motion.js';
import {sight} from './sights.js';
import {tip} from './tips.js';

let told = () => {};
export const whenSet = act => { told = act; };
function put(control, values, value, quiet) {
  if (value === undefined || JSON.stringify(value) === JSON.stringify(control.standard)) delete values[control.id];
  else values[control.id] = value;
  told(quiet);
}
const press = (label, on, act, more = {}) => el('button', {type: 'button', 'aria-pressed': String(on), onclick: act, ...more}, label);
function ratioMark(ratio) {
  const [wide, tall] = ratio.split(':').map(Number), scale = 18 / Math.max(wide, tall);
  const mark = el('i', {className: 'ratio'});
  mark.style.cssText = `width:${wide * scale}px;height:${tall * scale}px`;
  return mark;
}
/** The small "i" beside a name: the way to a note on a touch screen, and the sign that there is one. */
const why = name => el('button', {type: 'button', className: 'why', 'aria-label': `What is this: ${name}`}, icon('info'));
/** What a setting is for, and what the model suggests. */
function usual(control) {
  const {standard, options, unit, zero} = control;
  if (typeof standard === 'object' || standard === undefined || standard === '' || ['fixed', 'text', 'looks', 'templates', 'effect', 'task'].includes(control.type)) return '';
  if (typeof standard === 'boolean') return standard ? 'Usually on' : 'Usually off';
  const said = options?.find(option => option[0] === standard)?.[1] ?? (unit ? unit(standard) : zero && !standard ? zero : standard);
  return `Usually ${String(said).replace('x', ' × ')}`;
}
/** One row of the panel: a name on the left, its value on the right. */
function line(name, value, on, help) { const row = plain(name, value, on); if (help) { row.firstChild.append(why(name)); tip(row, {name, text: help}); } return row; }
function plain(name, value, on) { return el('div', {className: `row${on ? ' changed' : ''}`}, el('span', {className: 'name', textContent: name}), el('div', {className: 'value'}, value)); }
function choose(name, options, now, act) {
  const select = el('select', {'aria-label': name, onchange: () => act(select.value)}, ...options.map(option => el('option', {value: option, textContent: option})));
  select.value = now ?? options[0];
  return select;
}
/** Puts one setting back to what the model suggests. */
const undo = (control, values) => el('button', {type: 'button', className: 'reset', title: 'Set it back', 'aria-label': `Set ${control.label} back`, onclick: event => { event.preventDefault(); put(control, values, undefined); }}, icon('undo'));
const choice = (control, value, node) => { const text = CHOICE[`${control.id}:${value}`]; return text ? tip(node, {name: node.textContent, text}) : node; };
const FEW = 14, unfolded = new Set();   // long lists of words start short
let lookRow = '';
const voices = (control, values) => el('div', {className: 'voices', role: 'group', 'aria-label': 'Ready-made voices'}, ...control.presets.map(([name, words]) => tip(press('', words === valueOf(control, values), () => put(control, values, words), {'aria-label': name}), {name, text: 'Describes the voice as:', words})).map((button, at) => { button.append(el('b', {textContent: control.presets[at][0]}), el('span', {textContent: control.presets[at][2]})); return button; }));
/** The result's shape as it will be, filled with what is in hand or with an example of the look. */
function framed({width, height}, values) {
  const held = state.used.find(item => item.width), look = Object.entries(values.looks || {}).map(([row, name]) => `${row}-${name}`.replace(/ /g, '_')).find(name => LOOKS.has(name));
  const file = look ? `examples/looks/${look}.jpg` : $('box').dataset.kind === 'clip' ? 'examples/potter.jpg' : 'examples/looks/Medium-Documentary.jpg';
  const paper = el('img', {src: held && !look ? src('thumb', held) : new URL(file, import.meta.url).href, alt: ''});
  const longest = Math.max(width, height);
  paper.style.cssText = `width: ${100 * width / longest}%; height: ${100 * height / longest}%`;
  return el('div', {className: 'framed'}, el('div', {}, paper));
}
const spoken = (template, fields) => template.text.replace(/\{(\w+)\}/g, (_, id) => fields[id] ?? template.fields.find(field => field.id === id)?.default ?? id);
/** A voice template writes the description of the voice, and its details stay as fields below. */
export function useVoice(control, values, template) { values.voiceTemplate = {name: template.name, fields: {}}; values.voice = spoken(template, {}); told(); }
const DRAW = {
  shape(control, values) {
    const [width, height] = valueOf(control, values).split('x').map(Number);
    const now = control.sizes.find(size => size.width === width && size.height === height) || control.sizes[0];
    const ratios = [...new Set(control.sizes.map(size => size.ratio))];
    const near = ratio => control.sizes.filter(size => size.ratio === ratio).reduce((best, size) => Math.abs(size.width * size.height - width * height) < Math.abs(best.width * best.height - width * height) ? size : best);
    const set = size => put(control, values, `${size.width}x${size.height}`);
    const sizes = control.sizes.filter(size => size.ratio === now.ratio).sort((a, b) => a.width - b.width);
    const exact = el('select', {'aria-label': 'Size', onchange: () => set(sizes[exact.selectedIndex])}, ...sizes.map(size => el('option', {textContent: `${size.width} × ${size.height}`})));
    exact.selectedIndex = sizes.indexOf(now);
    const sizeRow = line('Size', exact, changed(control, values), helpOf({id: 'pixels'})), few = ratios.length < 5;
    if (changed(control, values)) sizeRow.firstChild.append(undo(control, values));
    const buttons = ratios.map(ratio => tip(press(ratioMark(ratio), ratio === now.ratio, () => set(near(ratio)), {'aria-label': ratio}), {name: RATIO[ratio] ? `${ratio} ${RATIO[ratio][0]}` : ratio, text: RATIO[ratio]?.[1]}));
    buttons.forEach((button, index) => button.append(el('span', {textContent: ratios[index]}), ...few && RATIO[ratios[index]] ? [el('small', {textContent: RATIO[ratios[index]][0]})] : []));
    return [el('div', {className: 'framing'}, tip(framed(now, values), {name: 'Shape', text: helpOf(control)}), el('div', {className: `ratios${few ? ' few' : ''}`}, ...buttons)), sizeRow];
  },
  segments: (control, values) => [el('div', {className: 'segments'}, ...control.options.map(([value, label]) => choice(control, value, press(label, value === valueOf(control, values), () => put(control, values, value)))))],
  select(control, values) {
    const select = el('select', {id: `c-${control.id}`, onchange: () => put(control, values, control.options[select.selectedIndex][0])}, ...control.options.map(([value, label]) => el('option', {value, textContent: label})));
    select.value = valueOf(control, values);
    return [select];
  },
  range(control, values) {
    const now = valueOf(control, values), written = value => control.unit ? control.unit(value) : control.zero && !Number(value) ? '' : String(Number(Number(value).toFixed(2)));
    const slide = el('input', {type: 'range', id: `c-${control.id}`, min: control.min, max: control.max, step: control.step});
    slide.value = now;
    const fill = () => slide.style.setProperty('--at', `${100 * (slide.value - control.min) / (control.max - control.min)}%`);
    const box = control.unit ? el('output', {className: 'reading', textContent: written(now)}) : el('input', {type: 'number', className: 'reading', min: control.min, max: control.max, step: control.step, value: written(now), placeholder: control.zero || '', 'aria-label': control.label});
    slide.oninput = () => { fill(); control.unit ? box.textContent = written(slide.value) : box.value = written(slide.value); put(control, values, Number(slide.value), true); };
    slide.onchange = () => told();
    if (!control.unit) box.onchange = () => put(control, values, Math.min(control.max, Math.max(control.min, Number(box.value))));
    fill();
    return [el('div', {className: 'slide'}, slide, box), ...control.quick?.length ? [el('div', {className: 'jumps'}, ...control.quick.map(([value, label]) => { const jump = press(label, Number(now) === value, () => put(control, values, value)); jump.style.setProperty('--at', (value - control.min) / (control.max - control.min)); return jump; }))] : []];
  },
  number(control, values) {
    const box = el('input', {type: 'number', id: `c-${control.id}`, min: control.min, max: control.max, step: control.step, placeholder: control.empty, value: valueOf(control, values)});
    box.onchange = () => put(control, values, box.value === '' ? '' : Math.min(control.max, Math.max(control.min, Number(box.value))));
    return [box];
  },
  text(control, values) {
    const box = el(control.short ? 'input' : 'textarea', {id: `c-${control.id}`, placeholder: control.empty || '', value: valueOf(control, values) ?? '', className: control.code ? 'code' : ''});
    if (!control.short) box.rows = control.rows || 2;
    box.oninput = () => put(control, values, box.value, true);
    return [...control.presets ? [voices(control, values)] : [], box, ...control.code ? [el('button', {type: 'button', className: 'ghost', textContent: 'Open the score window', onclick: () => document.dispatchEvent(new CustomEvent('score', {detail: {abc: valueOf(control, values) || '', use: abc => put(control, values, abc)}}))})] : []];
  },
  fixed: control => [el('span', {className: 'fixed', textContent: control.standard})],
  switch(control, values) {
    return [el('button', {type: 'button', role: 'switch', id: `c-${control.id}`, className: 'switch', 'aria-checked': String(valueOf(control, values)), 'aria-label': control.label, onclick: () => put(control, values, !valueOf(control, values))}, el('i'))];
  },
  seed(control, values) {
    const box = el('input', {type: 'number', id: `c-${control.id}`, min: 0, max: 4294967295, placeholder: 'New every time', value: valueOf(control, values)});
    box.onchange = () => put(control, values, box.value === '' ? '' : Number(box.value));
    return [el('div', {className: 'joined'}, box, el('button', {type: 'button', className: 'icon', title: 'Roll a new seed', 'aria-label': 'Roll a new seed', onclick: () => put(control, values, Math.floor(Math.random() * 2 ** 31))}, icon('dice')))];
  },
  looks(control, values) {
    const picks = valueOf(control, values), open = control.rows.find(row => row.name === lookRow) || control.rows[0], adds = control.rows.flatMap(row => row.options.filter(([name]) => name === picks[row.name]).map(([, words]) => words)), avoids = control.rows.flatMap(row => (row.avoids || []).filter(([name]) => name === picks[row.name]).map(([, words]) => words));
    const box = el('div', {className: 'looks'}), pick = name => { const next = {...picks}; if (next[open.name] === name) delete next[open.name]; else next[open.name] = name; put(control, values, next); };
    const file = name => `${open.name}-${name}`.replace(/ /g, '_'), seen = open.options.every(([name]) => LOOKS.has(file(name))), picture = name => seen ? el('img', {src: new URL(`examples/looks/${file(name)}.jpg`, import.meta.url).href, alt: '', loading: 'lazy', decoding: 'async'}) : '';
    const short = !seen && open.options.length > FEW + 4 && !unfolded.has(open.name), offered = open.options.filter(([name], at) => !short || at < FEW || picks[open.name] === name);
    box.append(el('div', {className: 'look-rows', role: 'group', 'aria-label': 'Look'}, ...control.rows.map(row => press(row.name, row === open, () => { lookRow = row.name; gliding(() => box.replaceWith(DRAW.looks(control, values)[0])); }, {className: picks[row.name] ? 'set' : ''}))),
      el('div', {className: seen ? 'look-tiles' : 'look-words'}, ...offered.map(([name]) => press(picture(name), picks[open.name] === name, () => pick(name), {'aria-label': name}))));
    box.querySelectorAll(':is(.look-tiles, .look-words) button').forEach((button, at) => button.append(el('span', {textContent: offered[at][0]})));
    // What one does is told in a fixed place below them: it hides nothing, and it works without a mouse.
    const said = el('div', {className: 'look-said'}), taken = offered.findIndex(([name]) => picks[open.name] === name), tell = at => {
      const [name, words] = offered[at] || [];
      said.replaceChildren(...name ? [el('b', {textContent: name}), el('small', {textContent: at === taken ? 'Press again to take it out' : 'Adds to your words:'}), el('q', {textContent: words, translate: false})] : [el('b', {textContent: open.name}), el('p', {textContent: GROUP[open.name] || ''})]);
    };
    const choices = [...box.querySelectorAll(':is(.look-tiles, .look-words) button')];
    for (const name of ['pointerover', 'focusin']) box.addEventListener(name, event => { const at = choices.indexOf(event.target.closest('button')); if (at >= 0 && event.pointerType !== 'touch') tell(at); });
    box.addEventListener('pointerleave', () => tell(taken));
    tell(taken);
    if (offered.length < open.options.length) box.append(el('button', {type: 'button', className: 'all', onclick() { unfolded.add(open.name); box.replaceWith(DRAW.looks(control, values)[0]); }}, `Show all ${open.options.length}`, icon('caret')));
    box.append(said);
    return [box, ...adds.length && Object.keys(picks).some(name => name !== open.name) ? [el('p', {className: 'hint', textContent: `Adds: ${adds.join(' ')}`})] : [], ...avoids.length ? [el('p', {className: 'hint', textContent: `Keeps out: ${avoids.join(', ')}. This doubles the time.`})] : [],
      ...(control.notes?.(picks) || []).map(note => el('p', {className: 'hint', textContent: note}))];
  },
  loras(control, values) {
    const picks = valueOf(control, values);
    return control.options.map(lora => {
      const at = picks.find(pick => pick.id === lora.id), others = picks.filter(pick => pick.id !== lora.id);
      const row = [press(lora.label || lora.name || lora.id, !!at, () => put(control, values, at ? others : [...others, {id: lora.id, strength: lora.strength ?? 1}].slice(-control.most)))];
      if (at) row.push(...DRAW.range({id: `lora-${lora.id}`, label: lora.label, min: lora.min_strength ?? 0, max: lora.max_strength ?? 2, step: .05, standard: at.strength}, new Proxy({}, {get: () => at.strength, set: (_, name, strength) => { at.strength = strength; put(control, values, [...others, at], true); return true; }, deleteProperty: () => true})));
      const best = lora.recommended, note = [lora.hint, best && best[0] !== best[1] && `Best from ${best[0]} to ${best[1]}.`, lora.credit].filter(Boolean).join(' ');
      if (note) row.push(el('p', {className: 'hint', textContent: note}));
      return el('div', {className: 'lora'}, ...row);
    });
  },
  effect(control, values) {
    const now = control.options.find(effect => effect.id === valueOf(control, values));
    const strength = {id: 'adapter_strength', type: 'range', label: 'Strength', min: now.min_strength, max: now.max_strength, step: now.strength_step, standard: now.strength};
    return [line('Effect', choose('Effect', control.options.map(effect => effect.label), now.label, label => { delete values.adapter_strength; put(control, values, control.options.find(effect => effect.label === label).id); }), false, helpOf(control)), el('p', {className: 'hint', textContent: now.hint}), line('Strength', DRAW.range(strength, values)[0], false, helpOf(strength))];
  },
  task(control, values) {
    const now = valueOf(control, values), groups = [...new Set(control.list.map(task => task.group))];
    const blank = task => Object.fromEntries(task.fields.map(field => [field.id, field.default]));
    const select = el('select', {id: 'c-task', onchange() { const task = control.list.find(entry => entry.name === select.value); put(control, values, task ? {name: task.name, fields: blank(task)} : null); }}, el('option', {value: '', textContent: 'I will describe it'}),
      ...groups.map(group => el('optgroup', {label: group}, ...control.list.filter(task => task.group === group).map(task => el('option', {value: task.name, textContent: task.name})))));
    select.value = now?.name || '';
    const task = control.list.find(entry => entry.name === now?.name);
    tip(select, {name: control.label, text: helpOf(control)});
    if (!task) return [select];
    const set = (field, value) => put(control, values, {...now, fields: {...now.fields, [field.id]: value}}, field.kind !== 'choice');
    return [select, el('p', {className: 'hint', textContent: task.hint}), ...task.fields.map(field => {
      const label = field.id[0].toUpperCase() + field.id.slice(1);
      const box = field.kind === 'choice' ? el('select', {onchange: () => set(field, box.value)}, ...field.choices.map(choice => el('option', {value: choice.value, textContent: choice.label})))
        : el('input', {type: field.kind === 'number' ? 'number' : 'text', min: field.minimum ?? '', max: field.maximum ?? '', step: field.step ?? 'any', oninput: () => set(field, field.kind === 'number' ? Number(box.value) : box.value)});
      box.value = now.fields[field.id];
      return line(label, box);
    })];
  },
  templates(control, values) {
    const kind = $('box').dataset.kind, open = () => document.dispatchEvent(new Event('templates'));
    if (control.into !== 'voice') return [cardOf(control, kind, state.template?.name, open)];
    const held = values.voiceTemplate, own = held && control.list.find(template => template.name === held.name);
    const fields = own ? (own.fields || []).map(field => {
      const set = value => { held.fields[field.id] = value; values.voice = spoken(own, held.fields); told(true); };
      const box = field.choices?.length ? el('select', {onchange: () => set(box.value)}, ...field.choices.map(choice => el('option', {value: choice.value, textContent: choice.label}))) : el('input', {type: field.kind === 'number' ? 'number' : 'text', min: field.minimum ?? '', max: field.maximum ?? '', step: field.step ?? 'any', oninput: () => set(box.value)});
      box.value = held.fields[field.id] ?? field.default;
      return line(field.label || field.id[0].toUpperCase() + field.id.slice(1), box);
    }) : [];
    return [cardOf(control, kind, own?.name, open), ...fields];
  },
};
const WHOLE = new Set(['shape', 'templates', 'looks', 'effect', 'task', 'loras']);   // these draw their own rows
const TALL = new Set(['text']);
export function draw(control, values) {
  const parts = DRAW[control.type](control, values);
  if (WHOLE.has(control.type)) return el('div', {className: 'control', data: {id: control.id, type: control.type}}, ...parts);
  const on = changed(control, values), tall = TALL.has(control.type) && !control.short, text = helpOf(control);
  const row = el('div', {className: `control row${tall ? ' tall' : ''}${control.type === 'range' ? ' ranged' : ''}${on ? ' changed' : ''}`, data: {id: control.id, type: control.type}},
    el('label', {for: `c-${control.id}`}, control.label, text ? why(control.label) : null, on ? undo(control, values) : null),
    el('div', {className: 'value'}, ...parts));
  return tip(row, {name: control.label, text, usual: usual(control)});
}
const CLOSED = new Set(['Fine tuning', 'Score', 'Quality', 'Arrangement']);
/** What a section is set to, in a few words, so it can stay folded. */
function summed(name, list, values) {
  const looks = list.find(control => control.type === 'looks'), steps = list.find(control => control.id === 'steps'), count = list.filter(control => changed(control, values)).length, shape = list.find(control => control.type === 'shape'), many = list.find(control => control.id === 'count');
  if (looks) return listed(Object.values(valueOf(looks, values)));
  if (shape) return valueOf(shape, values).replace('x', ' × ');
  if (many) { const now = Number(valueOf(many, values)); return now === 1 ? '1 result' : `${now} results`; }
  if (count) return `${count} changed`;
  return steps ? `${valueOf(steps, values)} steps` : name === 'Arrangement' ? 'Auto' : '';
}
const folded = JSON.parse(localStorage.folded || '{}');
/** The whole panel: controls in their groups, the rarely used ones folded. */
export function drawPanel(controls, values, inputs, model) {
  const groups = new Map();
  for (const control of controls.filter(control => !control.hide)) groups.has(control.group) ? groups.get(control.group).push(control) : groups.set(control.group, [control]);
  const order = ['Task', 'Effect', 'Recording', 'Voice', 'Frame', 'Music', 'Style', 'Template', 'Look', 'Results', 'Arrangement', 'Quality'];
  const rank = name => (order.indexOf(name) + 1) || 99;
  const active = document.activeElement?.closest('#settings') && document.activeElement.id, top = $('panel-body').scrollTop;
  $('settings').replaceChildren(...model ? [model] : [], ...inputs ? [inputs] : [], ...[...groups].sort((a, b) => rank(a[0]) - rank(b[0])).map(([name, list]) => {
    const now = summed(name, list, values);
    const box = el('details', {open: folded[name] ?? !CLOSED.has(name), ontoggle() { folded[name] = box.open; localStorage.folded = JSON.stringify(folded); }}, tip(el('summary', {}, sight(name), el('span', {textContent: name}), now ? el('em', {className: ['Look', 'Style'].includes(name) ? 'always' : '', textContent: now}) : null, icon('caret')), {name, text: SECTION[name], usual: now ? `Now: ${now}` : ''}), ...list.map(control => draw(control, values)));
    return box;
  }));
  if (active) $(active)?.focus();
  $('panel-body').scrollTop = top;
}
/** Moments and strengths of the attached pictures, when the model reads them. */
export const drawInputs = (model, action) => inputsPanel(model, action, {range: DRAW.range, line});
