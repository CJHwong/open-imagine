// The box, and how the parts of the page keep in step.
import {localize, listed} from './i18n.js';
import './settings.js';
import {tell, watch} from './status.js';
import {byHand, $, KIND_ICON, attempt, describe, el, icon, isSound, local, span, src, state, stripOf, toast, write} from './base.js';
import {about as weighs, begin} from './setup.js';
import {licenseOf} from './licenses.js';
import {SETUP, USUAL, firstUse, ACTIONS, actionNow, actions, changed, controlsFor, modeOf, modelNow, modelsFor, optionsOf, roleOf, rolesFor, valueOf, valuesOf, whyNot} from './models.js';
import {ACTION, factsOf, helpOf} from './help.js';
import {tip} from './tips.js';
import {deskActs} from './desk.js';
import './sheets.js';
import {compose, drawTemplate, packed, pickerOf, start, templateActs} from './templates.js';
import {draw as drawControl, drawInputs, drawPanel, whenSet, useVoice} from './inspector.js';
import {bringWords, drawSongHelp, showArt, songActs, songMissing, songWish, styleWords} from './song.js';
import {canMark, close, playKey, removeOpen, show, stageActs, toggleMark} from './stage.js';
import {pasted} from './import.js';
import {cutOf, settle, shares, withPart} from './limits.js';
import {drawTyped, setActed} from './typed.js';
import {acts as follows, cueCard, drawCueNote} from './cues.js';
import {anyMarks, drawRows, hold, holdsMarks, insertWith, lift, markWish, placeAreas, plain, remark, rowsMissing, takeMarks, wordsFor} from './marks.js';
import {mountRecorder} from './record.js';
import {drawWall, mark, shown, wallActs} from './wall.js';
import {exampleActs} from './examples/examples.js';
import {calm, gliding, move} from './motion.js';
import {modelSight} from './sights.js';
import {hasIdea, idea} from './examples/ideas.js';
import {eraseEarlier, fromBrowser, hasEarlier} from './earlier.js';
import {bringBack, drawFilter, drawPicked, libraryActs, save, select, star} from './library.js';
import {canHelp, openWords} from './words.js';
import {cannotKeep, isSample} from './store.js';

const current = () => { const action = actionNow($('text').value), model = action && modelNow(action), controls = action && action.modes ? controlsFor(action, model) : [], values = action ? valuesOf(action, model) : {}; return {action, model, controls, values}; };

// ---- The box ---------------------------------------------------------------------------
let seen = '';
/** While something is open the box is one slim row of what you can do with it. It opens when you press or type in it. */
/** On an unfolded phone or a tablet it is that row too while you scroll through the gallery, so the works get the screen. */
let engaged = false, looking;
const BROWSE = matchMedia('(min-width: 600px) and (pointer: coarse)');
const browsing = () => BROWSE.matches && !document.body.classList.contains('fresh') && !state.used.length && !state.mask && $('scroll').scrollTop > 120;
function dressBox(now) {
  if (looking !== state.open?.id) { looking = state.open?.id; engaged = false; if ($('box').contains(document.activeElement)) document.activeElement.blur(); }
  const slim = !engaged && (state.open ? state.used.length < 2 && !state.mask : browsing());
  document.body.classList.toggle('slim', slim);
  $('lyrics').hidden = slim || !now.action?.lyrics;
  if (slim) $('song-help').hidden = true;
}
function engage() { if (!engaged && (state.open || browsing())) { engaged = true; redraw(); } }
$('scroll').addEventListener('scroll', () => {
  if (state.open || !BROWSE.matches || $('box').contains(document.activeElement)) return;
  if (browsing() === document.body.classList.contains('slim')) return;
  engaged = false;
  redraw();
}, {passive: true});
$('box').addEventListener('click', engage);
$('box').addEventListener('focusin', event => { if (event.target.matches('textarea')) engage(); });
// After the press has done its work: the page moves when the box shrinks, and a press on a line or a bar would miss.
$('show').addEventListener('click', () => { if (engaged && state.open && !$('mark').matches('[aria-pressed=true]')) { engaged = false; document.activeElement?.blur?.(); redraw(); } });
/** The gallery and the viewer leave room for the box at their foot. The gallery keeps the room of the whole box while the box is one
    row: with less room it would scroll less far, and near its end that opens the box again. */
function boxed() { const high = `${$('box').offsetHeight}px`, row = document.body.classList.contains('slim'); for (const part of row ? ['main', 'stage'] : ['main', 'scroll', 'stage']) $(part).style.setProperty('--box', high); }
let shownFor = '';   // the job and model the panel was last drawn for
function redraw(quiet) { if (quiet) draw(true); else gliding(() => draw(false)); }
function draw(quiet) {
  const now = current();
  keepDraft(now);
  const mode = now.model && now.action?.modes && modeOf(now.model, now.action);
  takeMarks(!!(now.action?.id === 'change' && mode?.region_marking));
  if (`${now.action?.id}:${now.model?.id}` !== seen) { about = 0; refused = ''; labels = []; }   // an estimate belongs to one action and model
  drawMake(now);
  setActed(now.action?.kind === 'voice' && follows(now.model));
  drawTyped();
  drawCueNote(now, actor(now));
  price();
  if (quiet) return;
  shownFor = `${now.action?.id}:${now.model?.id}`;
  drawUsing(now);
  drawActions(now);
  drawWords(now);
  drawPart(now);
  drawFits(now);
  drawQuick(now);
  drawPanel(now.controls, now.values, now.action && drawInputs(now.model, now.action), now.action?.modes && modelCard(now));
  for (const id of ['panel', 'menu']) $(id).dataset.kind = now.action?.kind || 'picture';
  $('tab-settings').textContent = PANEL_NAME[now.action?.kind] || 'Settings';
  $('reset-all').hidden = !now.controls.some(control => changed(control, now.values));
  $('settings').hidden = !now.controls.length;
  $('no-settings').hidden = !!now.controls.length;
  const brought = state.used.some(item => item.id !== state.open?.id);
  $('empty').hidden = !$('text').value && !$('lyrics').value;
  drawBasis(brought);
  const count = now.controls.filter(control => changed(control, now.values)).length;
  $('panel-toggle').dataset.count = count || '';
  canMark(!!(state.open?.kind === 'picture' && now.action?.id === 'change' && state.used.length === 1 && mode?.region_marking));
  mark();
  const key = `${now.action?.id}:${now.model?.id}`;
  if (key !== seen) $('panel-body').scrollTop = 0;
  seen = key;
  boxed();
}
function drawUsing({action, model}) {
  // The open thing is already on the stage, so its chip shows only when it has a role to choose.
  const plain = state.open && state.used.length === 1 && state.used[0].id === state.open.id && !(model && action?.roles && rolesFor(state.open, model, action).length > 1);
  if (plain) { $('using').replaceChildren(); placeAreas(); return; }
  const marked = holdsMarks();
  $('using').replaceChildren(...state.used.map((item, index) => {
    const face = el('div', {className: 'face', data: {kind: item.kind}}, isSound(item) ? icon(KIND_ICON[item.kind]) : el('img', {src: src('thumb', item), alt: ''}),
      el('button', {type: 'button', title: 'Take it out', 'aria-label': `Take out ${describe(item).slice(0, 60)}`, onclick: () => use(item)}, icon('x')));
    if (index) face.append(el('button', {type: 'button', className: 'earlier', title: 'Move it earlier', 'aria-label': `Move ${describe(item).slice(0, 60)} earlier`, onclick() { state.used.splice(index - 1, 0, ...state.used.splice(index, 1)); redraw(); }}, icon('left')));
    const roles = model && action?.roles ? rolesFor(item, model, action) : [];
    const label = roles.length > 1 ? el('select', {'aria-label': 'What it is for', onchange() { state.roles[item.id] = {...state.roles[item.id], role: label.value}; redraw(); }}, ...roles.map(([value, text]) => el('option', {value, textContent: text}))) : el('span', {textContent: roles[0]?.[1] || (action?.roles ? 'Not used by this model' : describe(item).slice(0, 40))});
    if (roles.length > 1) label.value = roleOf(item, index, model, action);
    const names = namesOf(item, index, model, action).map(name => el('button', {type: 'button', className: 'name', textContent: name, title: 'Put this name in your words', onclick: () => insert(name)}));
    return el('div', {className: 'input', data: {item: item.id}}, face, el('div', {className: 'about'}, label, ...names, ...marked ? [el('button', {type: 'button', className: 'marked', title: 'Open the picture to change the marks', textContent: 'Edit the marks', onclick: () => show(item)})] : []));
  }));
  placeAreas();
}
// The name a prompt uses for each attached thing, from the server's own plan.
let labels = [];
const KIND_OF = {start: 'keyframe', end: 'keyframe', at: 'keyframe', who: 'picture', guide: 'video', sounds: 'audio', source: 'source'};
function namesOf(item, index, model, action) {
  if (!model || !action) return [];
  if (action.kind === 'picture') return state.used.length > 1 ? [`<image${index + 1}>`] : [];
  const kinds = state.used.map((one, at) => KIND_OF[roleOf(one, at, model, action)]), nth = kinds.slice(0, index).filter(kind => kind === kinds[index]).length;
  return labels.filter(one => one.kind === kinds[index])[nth]?.labels.filter(name => item.sound !== false || !name.startsWith('<Audio') || item.kind !== 'clip') || [];
}
function insert(words) {
  const box = $('text'), at = box.selectionStart ?? box.value.length, before = box.value.slice(0, at), after = box.value.slice(box.selectionEnd ?? at);
  const upTo = `${before}${before && !/\s$/.test(before) ? ' ' : ''}${words}${/^\s/.test(after) ? '' : ' '}`;
  box.value = upTo + after;
  box.setSelectionRange(upTo.length, upTo.length);
  box.focus();
  redraw();
}
// ---- The draft: what is in the box outlives a reload ---------------------------------------
let ready = false;
function keepDraft({action}) {
  if (!ready || document.documentElement.dataset.keep === 'no') return;
  localStorage.draft = JSON.stringify({text: $('text').value, template: packed(), lyrics: $('lyrics').value, used: state.used.map(item => item.id), pinned: action?.id || state.pinned, roles: Object.fromEntries(state.used.map(item => [item.id, state.roles[item.id]])), values: state.values});
}
function openDraft() {
  const draft = JSON.parse(localStorage.draft || 'null');
  ready = true;
  if (!draft) return;
  $('text').value = draft.text || '';
  if (draft.template && compose(draft.template) === draft.text) state.template = draft.template;
  $('lyrics').value = draft.lyrics || '';
  state.values = draft.values || {};
  state.used = draft.used.map(id => state.items.find(item => item.id === id)).filter(Boolean);
  Object.assign(state.roles, draft.roles);
  state.pinned = draft.used.length === state.used.length ? draft.pinned : null;
}
const BASIS = {picture: 'Working from this picture', clip: 'Working from this clip', voice: 'Working from this recording', song: 'Working from this song'};
/** With something attached the box does other jobs, so it looks different, says so, and shows the way back. */
function drawBasis(brought) {
  $('box').classList.toggle('based', state.used.length > 0);
  $('basis').hidden = !brought;
  if (!brought) return $('basis').replaceChildren();
  $('basis').replaceChildren(icon('image-in'), el('b', {textContent: state.used.length > 1 ? `Working from these ${state.used.length} things` : BASIS[state.used[0].kind]}),
    el('button', {type: 'button', id: 'leave', title: 'Takes out what you attached. Your words stay.', onclick: leave}, icon('x'), el('span', {textContent: 'Start from scratch'})));
}
/** Words that name an attached thing or a marked area mean nothing without it, so only then do they go too. */
function leave() {
  if (holdsMarks() || /<[^<>\n]+>/.test($('text').value)) return empty();
  state.used = state.open ? [state.open] : []; state.pinned = state.mask = null;
  redraw(); write($('text'));
}
/** Clear takes out the words only. The mode and what is attached stay; the strip above the box has its own way out. */
function empty() { state.pinned = current().action?.id || state.pinned; $('text').value = $('lyrics').value = ''; redraw(); write($('text')); }
function drawActions({action}) {
  $('actions').replaceChildren(...actions().map(one => el('button', {type: 'button', title: ACTION[one.id] || '', data: {kind: one.kind}, 'aria-pressed': String(one === action), onclick() { state.pinned = one.id; redraw(); if (!one.silent) write($('text')); }}, icon(one.icon || KIND_ICON[one.kind]), el('span', {textContent: state.used.length > 1 && one.many || one.label}))));
}
const taskOf = now => now.values.task;
function drawWords(now) {
  const {action} = now, silent = !action || action.silent || !!taskOf(now), effect = effectOf(now);
  $('text').hidden = !!action?.silent || !!taskOf(now);
  $('text').disabled = silent;
  $('text').placeholder = !action ? 'These do not go together. Take one out.' : taskOf(now) ? `${taskOf(now).name}: set it in Settings` : effect?.prompt || action.hint;
  state.kindNow = action?.kind;
  drawTemplate($('text').hidden);
  drawSongHelp(now);
  dressBox(now);
  drawRows(now);
  grow($('text')); grow($('lyrics'));
  drawTyped();
}
const effectOf = now => { const control = now.controls.find(one => one.type === 'effect'); return control && control.options.find(effect => effect.id === valueOf(control, now.values)); };
const wordsOf = now => $('text').value.trim() || effectOf(now)?.prompt || now.action?.fallback || (now.action?.lyrics ? styleWords(now.values) : '');
/** What still stops this from being made, in words, or nothing. */
const BLANK = 'Fill in the outlined parts.';
function missing(now) {
  if (document.body.classList.contains('asking')) return ' ';
  const {action, model, controls, values} = now;
  if (!action) return 'These do not go together.';
  if (action.modes && !model) return modelsFor(action).map(one => whyNot(one, action)).filter(Boolean).sort((a, b) => /at most/.test(b) - /at most/.test(a) || (parseInt(b.match(/\d+/)) || 0) - (parseInt(a.match(/\d+/)) || 0))[0] || 'No model here can do this.';
  if (/\{\{.*?\}\}/s.test($('text').value)) return BLANK;
  const needed = controls.find(control => control.required && !valueOf(control, values));
  if (needed) return `Fill in "${needed.label}".`;
  const lacking = songMissing(now);
  if (lacking) return lacking;
  const effect = effectOf(now), pictures = state.used.filter(item => item.kind === 'picture').length;
  if (effect && pictures < effect.min_references) return `${effect.label} needs a picture too.`;
  if (effect && pictures > effect.max_references) return `${effect.label} takes no picture.`;
  const rows = rowsMissing(now);   // words for each marked area, or for each picture
  if (rows !== undefined) return rows;
  return action.silent || taskOf(now) || wordsOf(now) ? '' : ' ';
}
let refused = '', about = 0;
function drawMake(now) {
  $('box').dataset.kind = now.action?.kind || 'picture';
  const why = missing(now), said = why.trim() || refused;
  $('make').disabled = !!why;
  $('help-words').disabled = !$('text').value.trim();
  $('lucky').hidden = !hasIdea(now.action) || !now.model;
  const first = now.model && !now.action?.do && firstUse(now.model);
  $('note').textContent = said || (first ? first === SETUP ? 'Sets itself up first' : 'Downloads the model first' : about ? `About ${span(about)}` : '');
  $('note').classList.toggle('bad', !!said && said !== BLANK);
}
const QUICK_ICON = {num_frames: 'time', duration: 'time', voice: 'voice', count: 'grid'};
function shapeOf(size) { const [width, height] = size.split('x').map(Number), node = el('i', {className: 'shape'}), side = 14 / Math.max(width, height); node.style.cssText = `width: ${Math.round(width * side)}px; height: ${Math.round(height * side)}px`; return node; }
/** Changes to the model that follows directions, when this machine offers it here. */
function actor({action, model}) {
  const to = action?.modes && modelsFor(action).find(one => follows(one) && !whyNot(one, action));
  return to && (() => { carry(action, model, to); state.model[action.id] = to.id; localStorage.model = JSON.stringify(state.model); redraw(); });
}
function drawQuick({action, model, controls, values}) {
  const parts = [];
  $('help-words').hidden = !canHelp({action, model, mode: action && model && modeOf(model, action)?.id}, redraw) || !!values.task;
  if (action?.modes) parts.push(el('button', {type: 'button', id: 'model', title: 'The model that makes it. Press to choose another one.', onclick: () => menu($('model'), modelMenu(action, model))}, icon('layers'), el('span', {textContent: model?.name || (document.body.classList.contains('asking') ? 'Finding the models' : 'No model')})));
  const quick = [['size', control => { const [width, height] = valueOf(control, values).split('x').map(Number); return control.sizes.find(size => size.width === width && size.height === height)?.ratio || `${width} × ${height}`; }], ['num_frames', control => control.unit(valueOf(control, values))], ['duration', control => valueOf(control, values) ? span(valueOf(control, values)) : 'Auto'], ['voice', control => control.presets.find(([, words]) => words === valueOf(control, values))?.[0] || 'Your voice'], ['count', control => valueOf(control, values) === 1 ? '1 result' : `${valueOf(control, values)} results`]];
  for (const [id, words] of quick) {
    const control = controls.find(one => one.id === id && !one.hide && one.type !== 'fixed');
    if (control) parts.push(el('button', {type: 'button', id: `q-${id}`, title: helpOf(control), onclick: () => menu($(`q-${id}`), [drawControl(control, values)], control)}, id === 'size' ? shapeOf(valueOf(control, values)) : icon(QUICK_ICON[id]), el('span', {textContent: words(control)})));
  }
  const look = controls.find(one => one.id === 'looks');
  if (look) { const names = Object.values(valueOf(look, values)); parts.push(el('button', {type: 'button', id: 'q-looks', title: helpOf(look), onclick: () => menu($('q-looks'), [drawControl(look, values)], look)}, icon('palette'), el('span', {textContent: names.length ? listed(names) : 'Look'}))); }
  if (action?.kind === 'voice' && follows(model)) parts.push(el('button', {type: 'button', id: 'q-cues', title: 'How the line is said, sounds, and words to stress', onclick: () => menu($('q-cues'), [cueCard(() => $('menu').hidePopover())])}, icon('voice'), el('span', {textContent: 'Directions'})));
  const templates = controls.find(one => one.type === 'templates');
  if (templates) parts.push(el('button', {type: 'button', id: 'q-template', title: helpOf(templates), onclick: () => templateMenu('q-template')}, icon('text'), el('span', {textContent: (templates.into === 'voice' ? values.voiceTemplate?.name : state.template?.name) || (templates.into === 'voice' ? 'Voice template' : 'Template')})));
  $('quick').replaceChildren(...parts);
  const owed = licenseOf(action?.modes && model?.id);   // ACE Music asks for its link where songs are made, and never only on hover
  $('credit').hidden = !owed?.beside;
  if (owed?.beside) Object.assign($('credit'), {textContent: owed.credit, href: owed.site});
}
async function helpWords() {
  if (anyMarks() || /<\w+ area>/.test(plain($('text').value))) { toast('The writer cannot see your marks and would guess the wrong place. Your own words work best here.'); return; }   // tried on the real one: it took the blue area for a blue street
  const {action, model, controls, values} = current(), frames = controls.find(control => control.id === 'num_frames');
  const now = {action, model, mode: modeOf(model, action).id, labels, seconds: frames && Math.round(valueOf(frames, values) / model.can.frame_rate * 100) / 100, media: state.used.map((item, index) => ({id: item.id, item, role: roleOf(item, index, model, action)}))};
  await openWords(now, box => box ? menu($('help-words'), [box]) : $('menu').hidePopover(), (words, before) => {
    $('menu').hidePopover();
    $('text').value = words;
    redraw();
    toast('The new words are in the box.', 'Undo', () => { $('text').value = before; redraw(); });
  });
}
const PANEL_NAME = {picture: 'Picture settings', clip: 'Clip settings', voice: 'Voice settings', song: 'Song settings'};
/** The model heads the panel: its name, and what it is good for. */
function modelCard({action, model}) {
  const card = el('button', {type: 'button', id: 'panel-model', onclick: () => menu($('panel-model'), modelMenu(action, model))}, modelSight(model, action?.kind), el('b', {textContent: model?.name || (document.body.classList.contains('asking') ? 'Finding the models' : 'No model'), translate: !model}), el('span', {}, ...model ? factsOf(model).map(fact => el('em', {textContent: fact})) : [document.body.classList.contains('asking') ? 'One moment' : 'Choose one to start']), icon('caret'));
  return tip(card, {name: 'Model', text: model?.can.description || 'What makes the result. Each one is good at something else.', usual: 'Press to choose another one'});
}
function modelMenu(action, now) {
  return [el('div', {className: 'models', role: 'listbox', 'aria-label': 'Models'}, ...modelsFor(action).flatMap((model, at, all) => {
    const absent = one => one.state !== 'ready' && !USUAL.includes(one.id), why = whyNot(model, action);
    return [absent(model) && !absent(all[at - 1] || {state: 'ready'}) ? el('h4', {}, el('span', {textContent: 'Not downloaded yet'}), el('small', {textContent: 'Downloads when you first use it'})) : null, el('button', {type: 'button', role: 'option', disabled: !!why, 'aria-selected': String(model === now), onclick() { carry(action, now, model); state.model[action.id] = model.id; localStorage.model = JSON.stringify(state.model); $('menu').hidePopover(); redraw(); }},
      el('b', {}, el('span', {textContent: model.name, translate: false}), USUAL.includes(model.id) ? el('em', {textContent: 'Default'}) : null), el('span', {className: 'end'}, firstUse(model) && firstUse(model) !== SETUP && !byHand(model) && weighs(model.id) ? el('small', {}, icon('download'), el('span', {textContent: weighs(model.id)})) : null, model === now ? icon('check') : null), el('span', {textContent: why || model.can.description}), !why && model.state !== 'ready' && (model.state === 'preparing' || firstUse(model) === SETUP) ? el('span', {textContent: firstUse(model)}) : null)].filter(Boolean);
  }))];
}
/** Settings both models understand go along to the new one, unless it has its own already. */
function carry(action, from, to) {
  if (!from) return;
  const old = valuesOf(action, from), into = valuesOf(action, to), fits = (control, value) => control.type === 'shape' ? control.sizes.some(size => `${size.width}x${size.height}` === value) : control.options && control.type !== 'loras' ? control.options.some(option => (option[0] ?? option.id) === value) : control.min === undefined || value >= control.min && value <= control.max;
  for (const control of controlsFor(action, to)) if (control.id in old && !(control.id in into) && !['effect', 'loras', 'looks', 'task'].includes(control.type) && fits(control, old[control.id])) into[control.id] = old[control.id];
}
/** The templates of this model, as pictures. The box and the panel open the same one. */
function templateMenu(from) {
  const {action, controls, values} = current(), control = controls.find(one => one.type === 'templates');
  const voice = control.into === 'voice', now = voice ? values.voiceTemplate?.name : state.template?.name;
  menu($(from), pickerOf(control, action.kind, now, template => { if (voice) useVoice(control, values, template); else start(template, action); }));
}
document.addEventListener('templates', () => templateMenu('panel-template'));
templateActs(() => redraw());
let menuOf = null;
function menu(from, content, control) {
  menuOf = control && from.id;
  const stays = $('menu').matches(':popover-open') && $('menu').dataset.from === from.id;
  $('menu').dataset.from = from.id;
  $('menu').replaceChildren(...content);
  if (!$('menu').matches(':popover-open')) $('menu').showPopover();
  if (!stays || $('menu').getBoundingClientRect().bottom > innerHeight - 8) beside($('menu'), from);   // a choice changes the button's width, and the card must not follow it
}
/** Opens a card right over the middle of what was pressed, or under it when there is no room. A phone puts it at the bottom instead. */
function beside(card, from) {
  const at = from.getBoundingClientRect(), width = card.offsetWidth, above = !document.body.classList.contains('fresh') && at.top - card.offsetHeight - 8 >= 12;   // its full size, although it is still growing into place
  card.style.left = `${Math.max(12, Math.min(at.left + at.width / 2 - width / 2, innerWidth - width - 12))}px`;
  card.style.top = above ? 'auto' : `${Math.max(12, Math.min(at.bottom + 8, innerHeight - card.offsetHeight - 12))}px`;
  card.style.bottom = above ? `${innerHeight - at.top + 8}px` : 'auto';   // held by its foot, so it grows upwards when its content changes
}
whenSet(quiet => {
  redraw(quiet);
  if (menuOf && $('menu').matches(':popover-open') && !quiet) $(menuOf)?.click();
});
$('menu').addEventListener('toggle', event => { if (event.newState === 'closed') menuOf = null; });

// ---- A part of a clip --------------------------------------------------------------------
let cut = null;   // the thing that is used in part, and how long the part may be
function drawPart(now) {
  cut = cutOf(now);
  $('part').hidden = !cut;
  if (!cut) return;
  const {item, most, from, to} = cut, id = `${item.id} ${most}`;
  if ($('part').dataset.id === id) return;
  $('part').dataset.id = id;
  $('strip').removeAttribute('src');
  attempt(async () => { const drawn = await stripOf(item); if ($('part').dataset.id === id) $('strip').src = drawn; });
  for (const name of ['from', 'to']) $(name).max = item.seconds;
  setPart([from, to]);
}
const partNow = () => [Number($('from').value), Number($('to').value)];
function setPart([from, to]) {
  $('from').value = from; $('to').value = to;
  $('part').style.setProperty('--a', `${100 * from / cut.item.seconds}%`);
  $('part').style.setProperty('--b', `${100 * to / cut.item.seconds}%`);
  $('span').textContent = `${from.toFixed(1)} to ${to.toFixed(1)} s`;
}
for (const name of ['from', 'to']) Object.assign($(name), {
  oninput() {
    setPart(settle(cut, partNow(), name));
    const film = $('show').querySelector('video, audio');   // the stage shows the frame under the handle
    if (film) { film.pause(); film.currentTime = Number($(name).value); }
  },
  onchange: () => price(),   // a shorter part takes less time
});
/** What of the things in hand is used, when it is not all of it. */
function drawFits(now) {
  const says = [cut?.says, ...now.model && now.action.kind === 'clip' && state.used.length ? shares(wishNow().wish, now) : []].filter(Boolean);
  $('fits').hidden = !says.length;
  $('fits').replaceChildren(...says.flatMap(text => [el('span', {textContent: text}), ' ']));
}

// ---- Asking -------------------------------------------------------------------------------
function wishNow() {
  const now = current(), {action, model, controls, values} = now;
  const wish = {action: action.id, kind: action.kind, mode: model && modeOf(model, action).id, model: model?.id, text: taskOf(now) ? taskOf(now).name : wordsOf(now), options: optionsOf(controls, values), settings: structuredClone(values),
    media: state.used.map((item, index) => ({id: item.id, ...state.roles[item.id], role: model ? roleOf(item, index, model, action) : ''}))};
  if (action.do) wish.do = action.do;
  if (model?.can.frame_step) wish.lengths = [model.can.min_frames, model.can.max_frames, model.can.frame_step];
  if (action.lyrics) wish.lyrics = $('lyrics').value;
  if (action.do === 'talk') wish.voice = values.voice || controls.find(control => control.id === 'voice').standard;
  if (action.id === 'speak') { const spoken = state.used.find(isSound), need = (spoken.seconds - (state.roles[spoken.id]?.from || 0)) * model.can.frame_rate + 6, step = model.can.frame_step; wish.options.num_frames = Math.min(model.can.max_frames, model.can.min_frames + Math.max(0, Math.ceil((need - model.can.min_frames) / step)) * step); }
  withPart(wish, cut, partNow(), model?.can);
  if (model) shares(wish, now);
  const effect = effectOf(now);
  if (effect) Object.assign(wish, {do: 'effect', fit: {width: effect.width, height: effect.height, num_frames: effect.num_frames, doubles: effect.doubles_output}});
  Object.assign(wish, markWish(now, wish));
  if (values.seed !== undefined && values.seed !== '') wish.seed = values.seed;
  return {wish: songWish(wish, now), count: values.count || 1, each: values.each};
}
let priceTimer, asked = 0;
function price() {
  clearTimeout(priceTimer);
  const turn = ++asked;   // an older answer that arrives late is dropped
  priceTimer = setTimeout(async () => {
    const now = current();
    if (!now.model || missing(now).trim() || now.action.do) { about = 0; refused = ''; drawMake(now); return; }
    const {wish, count} = wishNow();
    const answer = await local.plan({...wish, text: wish.text || 'x', mask: undefined});
    if (turn !== asked) return;
    about = (answer.seconds || 0) * count;
    refused = answer.refused || '';
    if (JSON.stringify(labels) !== JSON.stringify(answer.labels || [])) { labels = answer.labels || []; drawUsing(current()); }
    drawMake(current());
  }, 350);
}
let making = false;
async function make(event) {
  event.preventDefault();
  if ($('make').disabled || making) return;   // a double press is one wish
  making = true;
  setTimeout(() => { making = false; }, 700);
  const now = current(), {wish, count, each} = wishNow(), marked = lift();
  wish.about = Math.round(about / count) || 0;
  const wishes = each ? wish.media.map(one => ({...wish, media: [one], text: wordsFor(one, wish.text)})) : [wish];
  await local.askAll(wishes.map(one => ({...one, count})));
  const used = [...state.used], pinned = now.action.id;   // words and inputs stay, so the next try is one change away
  Object.assign(state, {kind: '', project: '', find: '', model_find: '', mode_find: '', starred: false});
  $('find').value = '';   // so the new one is in sight
  close();
  Object.assign(state, {used, pinned});
  hold(marked);
  drawFilter(ACTIONS);
  redraw();
  go('wall');
  $('scroll').scrollTo({top: 0, behavior: 'smooth'});
  await refresh();
}
/** One press: an idea goes in the box and is made. Words that were there can come back. */
async function lucky(event) {
  const before = [$('text').value, $('lyrics').value], drawn = idea(current().action);
  $('text').value = drawn.text;
  $('lyrics').value = drawn.lyrics || '';
  redraw();
  if ($('make').disabled) return;
  await make(event);
  if (before.some(Boolean)) toast('Your own words are kept.', 'Put them back', () => { [$('text').value, $('lyrics').value] = before; redraw(); });
}
/** The latest things made or added here, so a reference is one press away. */
function drawRecent() {
  const latest = state.items.filter(item => !isSound(item)).slice(0, 8);
  $('recent').hidden = !latest.length;
  $('recent').replaceChildren(...latest.map(item => el('button', {type: 'button', 'aria-label': `Use: ${describe(item).slice(0, 80)}`, title: describe(item).slice(0, 80), onclick() { $('refs').hidePopover(); if (!state.used.some(one => one.id === item.id)) use(item); }}, el('img', {src: src('thumb', item), alt: ''}))));
}
/** Everything that made it goes back in the box: words, inputs, model and settings, seed included. */
function restore(recipe) {
  close();
  go('make');
  const action = ACTIONS.find(one => one.id === (recipe.action || recipe.kind));
  state.used = (recipe.media || []).map(one => state.items.find(item => item.id === one.id)).filter(Boolean);
  for (const one of recipe.media || []) state.roles[one.id] = {role: one.role, ...one.at !== undefined && {at: one.at}, ...one.strength !== undefined && {strength: one.strength}, ...one.sound && {sound: true}, ...one.from && {from: one.from}};
  const fits = action.fits(state.used) || !!action.more?.(state.used);
  state.pinned = fits ? action.id : null;
  if (!fits) toast('What this was made from is not here. Add it again to do the same.');
  if (recipe.model) state.model[action.id] = recipe.model;
  const model = action.modes && modelNow(action);
  state.values[model ? `${model.id}:${action.id}` : action.id] = {...recipe.settings, ...recipe.seed && {seed: recipe.seed}};
  $('text').value = recipe.settings?.task ? '' : recipe.text || '';
  $('lyrics').value = recipe.lyrics || '';
  redraw();
  if (recipe.part && cut) setPart(settle(cut, recipe.part, 'from'));
  if (recipe.marking && state.used.length) { show(state.used[0]); remark(recipe); }
  write($('text'));
}
function use(item) {
  const at = state.used.findIndex(one => one.id === item.id);
  if (at >= 0) state.used.splice(at, 1); else { state.used.push(item); go('make'); }
  state.pinned = null;
  redraw();
  if (at < 0) bringWords(item);
}
async function addFiles(files) {
  const making = state.used.length ? '' : current().action?.kind;   // once something is added the box follows that, and it says nothing about the next file
  for (const file of files) {
    const item = await local.upload(file, making);
    if (!item) continue;
    await load();
    use(state.items.find(one => one.id === item));
  }
}
function grow(area) {
  const part = area.closest('#style-part, #lyrics-part'), song = !$('lyrics').hidden;
  part?.classList.remove('long');
  area.style.height = 'auto';
  if (song && !area.value) return;   // a song's box starts as high as the others, and only words make it higher
  if (song && part) part.classList.toggle('long', area.scrollHeight > 44);
  area.style.height = `${area.scrollHeight}px`;
}   // a hint that wraps counts too
document.addEventListener('inputs', () => redraw());
document.addEventListener('inputs-quiet', () => redraw(true));
document.addEventListener('examples', () => drawWall());
document.addEventListener('kept', () => attempt(load));
document.addEventListener('open', event => { const item = state.items.find(one => one.id === event.detail); if (item) show(item); });

// ---- Keeping up -----------------------------------------------------------------------------
async function load() {
  state.items = await local.library();
  drawKept();
  drawFilter(ACTIONS);
  drawPicked();
  const projects = [...new Set(state.items.map(item => item.project))].sort();
  $('project').replaceChildren(el('option', {value: '', textContent: 'All projects'}), ...projects.map(name => el('option', {value: name, textContent: name, translate: false})));
  $('project').value = state.project;
  $('project').hidden = projects.length < 2;
  drawWall();
  showArt();
  document.dispatchEvent(new Event('examples-ready'));
}
async function refresh() {
  const jobs = await local.jobs(), done = list => list.filter(job => job.state === 'done').length;
  const fresh = done(jobs) > done(state.jobs), busy = jobs.some(job => job.state === 'working'), different = JSON.stringify(jobs) !== JSON.stringify(state.jobs);
  state.jobs = jobs;
  tell(jobs);
  if (fresh) await load(); else if (busy || different) drawWall();
  if (different && !state.items.length && !busy) await drawKept();
}
async function follow() {
  if (!state.models.length) try { await readModels(); } catch (error) { console.warn('Still no model list:', error.message); }   // the server was away when the page opened
  await attempt(refresh); setTimeout(follow, 1500); }
const megabytes = size => size < 1e6 ? 'under 1 MB' : size < 1e9 ? `${Math.round(size / 1e6)} MB` : `${(size / 1e9).toFixed(1)} GB`;
async function drawKept() {
  $('kept-facts').textContent = `${state.items.length} item${state.items.length === 1 ? '' : 's'}, ${megabytes(await local.size())}. Clearing this browser's data erases them.`;
  $('kept-save').disabled = $('kept-zip').disabled = !state.items.length;
  $('kept-save').hidden = !window.showDirectoryPicker;
  $('kept-clear').disabled = !state.items.length && !$('text').value && !$('lyrics').value && !(await local.jobs()).length && !await hasEarlier();
}
$('prefs-open').addEventListener('click', () => attempt(drawKept));
$('kept-save').onclick = () => attempt(async () => { try { toast(`Saved ${await local.saveAll()} items with their settings.`); } catch (error) { if (error.name !== 'AbortError') throw error; } });
$('kept-zip').onclick = () => attempt(() => save(state.items, true));
$('kept-back').onchange = event => attempt(async () => { $('kept').hidePopover?.(); await bringBack([...event.target.files]); event.target.value = ''; });
$('kept-clear').onclick = () => { $('kept-sure').hidden = false; $('kept-yes').focus(); };
$('kept-no').onclick = () => { $('kept-sure').hidden = true; };
async function eraseAll() {
  if (!isSample()) await eraseEarlier();   // a sample gallery never touches what is really kept
  await local.clear();
  Object.assign(state, {used: [], roles: {}, values: {}, pinned: null, mask: null, template: null});
  $('text').value = $('lyrics').value = '';
  if (!isSample()) localStorage.removeItem('draft');
  await load();
  await refresh();
  redraw();   // the draft is written again, now without words
}
$('kept-yes').onclick = () => attempt(async () => { $('kept').hidePopover(); $('kept-sure').hidden = true; close(); await eraseAll(); toast('Everything is erased from this browser.'); });
function tab(name) { gliding(() => turn(name)); }
function turn(name) {
  for (const one of ['settings', 'details']) { $(`tab-${one}`).setAttribute('aria-selected', String(one === name)); const pane = $(`pane-${one}`), was = pane.hidden; pane.hidden = one !== name; if (was && one === name) move(pane, [{opacity: 0, transform: `translateX(${name === 'details' ? 14 : -14}px)`}, {opacity: 1, transform: 'none'}], 220); }
  marked();
}
const showing = name => document.body.classList.contains('paneled') && $(`tab-${name}`).getAttribute('aria-selected') === 'true';
function marked() { $('about').setAttribute('aria-pressed', String(showing('details'))); $('panel-toggle').setAttribute('aria-expanded', String(showing('settings'))); }
/** A button for each half of the panel: it opens that half, turns to it, or closes the panel when that half is there. */
function side(name) {
  if (showing(name)) { panel(false); return; }
  const open = document.body.classList.contains('paneled'), was = lent;
  if (open) tab(name); else turn(name);
  panel(true, name === 'settings');
  if (name === 'details') lent = was || !open;
}
/** The page makes room at once. The panel slides over it, and the box glides to its new middle. */
function slidePanel(open) {
  const body = document.body, panel = $('panel'), change = open !== body.classList.contains('paneled') && !body.classList.contains('booting'), from = $('box').getBoundingClientRect();
  body.classList.toggle('paneled', open);
  if (!change || calm()) return;
  const away = PHONE.matches ? 'translateY(100%)' : 'translateX(100%)', to = $('box').getBoundingClientRect();
  if (!PHONE.matches && from.width && to.width) move($('box'), [{transform: `translateX(${from.left + from.width / 2 - to.left - to.width / 2}px)`}, {transform: 'none'}], 300);
  if (open) { panel.classList.remove('leaving'); move(panel, [{transform: away}, {transform: 'none'}], 300); return; }
  panel.classList.add('leaving');
  move(panel, [{transform: 'none'}, {transform: away}], 240).finished.finally(() => panel.classList.remove('leaving'));
}
let lent = false;   // the panel was opened to show what made the thing on the stage
function panel(open = !document.body.classList.contains('paneled'), keep = true) {
  if (keep) lent = false;
  slidePanel(open);
  marked();
  if (keep && !PHONE.matches) localStorage.settingsPanel = open ? 'open' : 'closed';
}
/** A phone shows the gallery or the box, one at a time. Wider windows show both, so there this changes nothing you see. */
const PHONE = matchMedia('(max-width: 599px)');
/** On a phone what acts on the works stands in the gallery's own row, below the bar. Both stay while the gallery scrolls. */
function header() {
  const inside = PHONE.matches && document.body.dataset.place === 'wall' && !document.body.classList.contains('fresh');
  if (inside === $('mine').contains($('pick'))) return;
  if (inside) { $('scroll').prepend($('setup-strip')); $('mine').append($('filter-open'), $('pick')); } else { $('scroll').before($('setup-strip')); $('prefs-open').before($('filter-open'), $('pick')); }
}
PHONE.addEventListener('change', header);
new MutationObserver(header).observe(document.body, {attributes: true, attributeFilter: ['class', 'data-place']});
let depth = 0;   // how far the gallery was scrolled
function go(place) {
  if (document.body.dataset.place === 'wall') depth = $('scroll').scrollTop;
  document.body.dataset.place = place;
  for (const one of $('places').children) one.toggleAttribute('aria-current', one.dataset.place === place);
  if (!state.items.length) drawWall();
  header();
  if (place === 'wall') $('scroll').scrollTop = depth;
  else if (PHONE.matches) { scrollTo(0, 0); tab('settings'); redraw(); }
}
for (const one of $('places').children) one.onclick = () => { if (one.dataset.place === 'wall' && document.body.dataset.place === 'wall') $('scroll').scrollTo({top: 0, behavior: 'smooth'}); else if (one.dataset.place === document.body.dataset.place && scrollY > 0) scrollTo({top: 0, behavior: calm() ? 'auto' : 'smooth'}); else go(one.dataset.place); };
libraryActs({load, draw: drawWall, shown});
$('pick').onclick = () => { close(); select(!state.picked); };
$('empty').onclick = empty;
$('star').onclick = () => attempt(async () => { const item = state.open; await star([item]); state.open = state.items.find(one => one.id === item.id); $('star').setAttribute('aria-pressed', String(!!state.open.starred)); });
wallActs({show(item) { show(item); $('tab-details').hidden = false; if (innerWidth > 1000 && !document.body.classList.contains('paneled')) { tab('details'); panel(true, false); lent = true; } }, use, restore, refresh});
const startFrom = recipe => { state.used = []; restore({...recipe, seed: ''}); $('text').scrollTop = 0; };
exampleActs(startFrom);
// Help lets people press what it talks about. The words land in the box, and the button to press next asks for attention once.
document.addEventListener('start', ({detail}) => { startFrom(detail); move($('make'), [{scale: 1}, {scale: 1.12}, {scale: 1}], 500, {delay: 250, iterations: 2}); $('make').focus({preventScroll: true}); });
document.addEventListener('try', ({detail: {item, id}}) => { show(item); state.pinned = id; engaged = true; redraw(); write($('text')); });
songActs({restore, redraw, refresh, load});
stageActs({seed(seed) { const {action, model} = current(); valuesOf(action, model).seed = seed; redraw(); toast(`Seed ${seed} is set for the next one.`); }, redraw() { const back = () => { $('tab-details').hidden = !state.open; if (!state.open) tab('settings'); }; if (!state.open && lent) { panel(false, false); lent = false; setTimeout(back, calm() ? 0 : 450); } else back();   /* it turns back once it is out of sight and the work has landed */ redraw(); }, restore, load});
deskActs({show, use, restore, load, go, redraw, panel});
$('box').onsubmit = event => attempt(() => make(event));
new ResizeObserver(() => { boxed(); document.body.style.setProperty('--box-high', `${$('box').offsetHeight}px`); }).observe($('box'));   // the settings sheet of a narrow window leaves room for it
$('help-words').onclick = () => attempt(helpWords);
$('lucky').onclick = event => attempt(() => lucky(event));
$('refs').addEventListener('beforetoggle', event => { if (event.newState === 'open') drawRecent(); });
for (const [card, from] of [['refs', 'refer'], ['filter', 'filter-open']]) $(card).addEventListener('toggle', event => { if (event.newState === 'open') beside($(card), $(from)); });
/** A letter changes the words, the price and the buttons. The rest is drawn again only when the words now ask for another kind of thing. */
$('lyrics').addEventListener('input', () => { grow($('lyrics')); $('empty').hidden = !$('text').value && !$('lyrics').value; });
$('text').oninput = () => {
  const now = current();
  if (shownFor !== `${now.action?.id}:${now.model?.id}`) { redraw(); return; }
  draw(true);
  drawWords(now);
  $('empty').hidden = !$('text').value && !$('lyrics').value;
};
$('text').onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); $('box').requestSubmit(); }
};
$('file').onchange = event => attempt(async () => { $('refs').hidePopover(); await addFiles([...event.target.files]); event.target.value = ''; });
$('find').oninput = () => { state.find = $('find').value; drawWall(); };
$('project').onchange = () => { state.project = $('project').value; drawWall(); };
$('close').onclick = close;
$('remove').onclick = () => attempt(removeOpen);
$('mark').onclick = toggleMark;
insertWith(insert);
mountRecorder(addFiles);
const offerPaste = () => { if (!$('paste')) $('add').after(el('button', {type: 'button', id: 'paste', title: 'Paste a picture or a clip', 'aria-label': 'Paste a picture or a clip', onclick: () => attempt(async () => { const files = await pasted(); $('refs').hidePopover(); await addFiles(files); })}, icon('paste'), el('span', {textContent: 'Paste'}))); };
if (navigator.clipboard?.read) offerPaste();
addEventListener('studio-clipboard-changed', offerPaste);   // the phone app adds its clipboard after the page has loaded
$('brush-size').oninput = event => event.target.style.setProperty('--at', `${100 * (event.target.value - event.target.min) / (event.target.max - event.target.min)}%`);
$('brush-size').oninput({target: $('brush-size')});
$('panel-toggle').onclick = () => side('settings');
$('about').onclick = () => side('details');
$('panel-close').onclick = () => panel(false);
$('tab-settings').onclick = () => tab('settings');
$('tab-details').onclick = () => tab('details');
$('reset-all').onclick = () => {
  const {action, model} = current(), key = model ? `${model.id}:${action.id}` : action.id, before = state.values[key];
  state.values[key] = {};
  redraw();
  toast('Every setting is back to what the model suggests.', 'Undo', () => { state.values[key] = before; redraw(); });
};
addEventListener('keydown', event => {
  const typing = event.target.matches('textarea, input, select, .blank');
  if (event.key === 'Enter' && (event.metaKey || event.ctrlKey) && !$('make').disabled) { event.preventDefault(); $('box').requestSubmit(); return; }
  if (event.key === 'Escape' && state.picked) { select(false); return; }
  if (!state.open && !typing && ['Home', 'End'].includes(event.key)) { event.preventDefault(); $('scroll').scrollTo({top: event.key === 'Home' ? 0 : $('scroll').scrollHeight, behavior: 'smooth'}); }
  if (event.key === 'Escape' && !event.defaultPrevented) { if (PHONE.matches && document.body.classList.contains('paneled')) panel(false); else if (typing) event.target.blur(); else close(); }
  if (event.key === '/' && !typing) { event.preventDefault(); if (!state.open) go('make'); (state.template ? $('template').querySelector('.blank') : $('text')).focus(); }
  if (!state.open || typing) return;
  if ([' ', ',', '.'].includes(event.key) && !event.target.matches('button')) { event.preventDefault(); playKey(event.key); }
  if (event.key === 'ArrowLeft' && !$('previous').disabled) $('previous').click();
  if (event.key === 'ArrowRight' && !$('next').disabled) $('next').click();
});
addEventListener('dragover', event => { event.preventDefault(); $('box').classList.add('drop'); });
addEventListener('dragleave', () => $('box').classList.remove('drop'));
addEventListener('drop', event => { event.preventDefault(); $('box').classList.remove('drop'); attempt(() => addFiles([...event.dataTransfer.files])); });
addEventListener('paste', event => { const files = [...event.clipboardData.files]; if (files.length) { event.preventDefault(); attempt(() => addFiles(files)); } });

panel(!PHONE.matches && localStorage.settingsPanel === 'open');
// The models of last time are shown at once, and the server's answer replaces them only when something changed.
let known = localStorage.models || '';
try { if (known) state.models = localize(JSON.parse(known)); } catch (error) { console.warn('The remembered models are unreadable:', error.message); known = ''; }
let listing = null;   // the start of the page and its first look at the queue ask together: one answer serves both
async function readModels() {
  const found = await (listing ||= local.models().finally(() => { listing = null; })), text = JSON.stringify(found);
  if (text === known && state.models.length) return;
  known = text;
  state.models = localize(found);
  try { localStorage.models = text; } catch (error) { console.warn('No room to remember the models:', error.message); }
  redraw();
}
document.addEventListener('models-changed', () => attempt(readModels));
document.body.classList.toggle('asking', !state.models.length);
const quietly = () => readModels().catch(error => console.warn('Kept the remembered models:', error.message));   // the header says when the server is away
const answer = (known ? quietly() : attempt(readModels)).finally(() => { document.body.classList.remove('asking'); if (!state.models.length) redraw(); });
await attempt(load);
await attempt(async () => openDraft());
go('wall');
state.jobs = await local.jobs();   // the line is in this browser, so it shows before the server has answered
redraw();
if (state.jobs.length) drawWall();   // a failed one changes nothing later, so it would never be drawn
document.body.classList.remove('booting');
follow();
if (cannotKeep()) toast('This private window cannot keep files. What you make stays in this tab, so save what you want to keep.');
await answer;
/** Works of the earlier page at this address come over by themselves, a few at a time, while the page is used. */
async function bringEarlier() {
  let shown = 0;
  const added = await fromBrowser((at, all, came) => {
    if (Date.now() - shown < 2000) return;
    if (shown || all > 3) toast(`Bringing over your earlier works: ${at} of ${all}`);
    if (came) attempt(load);
    shown = Date.now();
  });
  if (!added) return;
  await load();
  toast(added === 1 ? 'Brought over 1 earlier work.' : `Brought over ${added} earlier works.`);
}
attempt(bringEarlier);
attempt(begin);
watch();
