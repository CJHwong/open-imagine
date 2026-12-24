// What each attached thing may be for, and where pictures sit in time. The server's plan says what cannot go together.
import {$, el, icon, src, state} from './base.js';
import {controlsFor, modeOf, roleOf, valueOf, valuesOf} from './models.js';

const FPS = 24;
const slot = (mode, kind, role) => (mode?.references || []).find(one => one.kind === kind && (role === undefined || one.role === role));
/** The mode as the picked LoRAs leave it: one may bring its own keyframes and take no plain pictures. */
export function inForce(model, action) {
  const mode = modeOf(model, action), picks = valuesOf(action, model).loras || [], chosen = (mode?.loras || model.can.loras || []).filter(lora => picks.some(pick => pick.id === lora.id));
  const bring = chosen.filter(lora => lora.keyframes?.[1]), plain = chosen.every(lora => lora.pictures !== false);
  if (!mode || !bring.length && plain) return mode;
  const references = (mode.references || []).filter(one => !(one.kind === 'keyframe' && bring.length) && !(one.kind === 'picture' && !plain));
  if (bring.length) references.push({kind: 'keyframe', minimum: Math.max(...bring.map(lora => lora.keyframes[0])), maximum: Math.min(...bring.map(lora => lora.keyframes[1])), positions: null, from: bring[0].label || bring[0].name});
  return {...mode, references};
}
export const isSource = (item, action) => ['extend', 'change-clip'].includes(action.id) && item === state.used.find(one => one.kind === 'clip');
export function offered(item, model, action) {
  const mode = inForce(model, action), effects = action.id === 'change-clip' && model.can.adapters?.length;
  if (isSource(item, action)) return [effects ? ['effect', 'The clip to change'] : ['source', action.id === 'extend' ? 'Goes on from here' : 'The clip to change']];
  if (effects) return item.kind === 'picture' ? [['start', 'How it should look']] : [];
  if (item.kind === 'clip') return slot(mode, 'video') ? [['guide', 'Follow its motion']] : [];
  if (item.kind !== 'picture') return [slot(mode, 'audio', 'drive') && ['drive', 'Is the soundtrack'], (slot(mode, 'audio', 'reference') || slot(mode, 'audio', '')) && ['sounds', 'Sounds like this']].filter(Boolean);
  const key = slot(mode, 'keyframe'), only = key?.positions, ends = mode?.keyframes_at_ends;
  const may = place => key && (!only || only.includes(place));
  return [may(0) && ['start', 'First frame'], may(-1) && ['end', 'Last frame'], key && !only && !ends && ['at', 'At a moment'], slot(mode, 'picture') && ['who', 'Who or what is in it']].filter(Boolean);
}
/** The role a thing takes until the person picks one. */
export function usualRole(item, index, model, action, roles) {
  if (item.kind !== 'picture') return roles[0] || '';
  if (action.id === 'change-clip' && roles.includes('who')) return 'who';
  const mode = inForce(model, action), before = state.used.slice(0, index).filter(one => one.kind === 'picture').length;
  if (!before) return roles[0] || '';
  if (roles.includes('who') && mode.pictures_with_keyframes) return 'who';
  return before === 1 && roles.includes('end') ? 'end' : roles.includes('at') ? 'at' : roles[0] || '';
}
const TIMED = ['start', 'end', 'at'];
const used = (model, action) => state.used.map((item, index) => ({item, role: roleOf(item, index, model, action)}));
function framesOf(model, action) {
  if (action.followsVoice) { const voice = state.used.find(item => item.kind === 'voice'); return voice ? Math.round((voice.seconds - (state.roles[voice.id]?.from || 0)) * FPS) + 6 : model.can.default_frames; }
  const control = controlsFor(action, model).find(one => one.id === 'num_frames');
  return control ? Number(valueOf(control, valuesOf(action, model))) : model.can.default_frames;
}
const frameOf = ({item, role}, last) => role === 'start' ? 0 : role === 'end' ? last : Math.min(last, Math.round((state.roles[item.id]?.at || 0) * FPS));

// ---- The rail: pictures on the clip's own length ----------------------------------------------
let dropped = null;   // where a picture was let go, until it arrives in the box
const tell = () => document.dispatchEvent(new Event('inputs'));
export function inputsPanel(model, action, {range, line}) {
  if (!model || !action.roles) return null;
  const mode = inForce(model, action), list = used(model, action), last = framesOf(model, action) - 1, key = slot(mode, 'keyframe'), strict = [model.can.min_reference_strength, model.can.max_reference_strength];
  const effect = action.id === 'change-clip' && model.can.adapters?.length, timed = effect ? [] : list.filter(one => TIMED.includes(one.role));
  const free = key && !key.positions && action.kind === 'clip' && !effect, taken = timed.map(one => frameOf(one, last));
  if (dropped !== null && free) {
    const fresh = list.find(({item}) => item.kind === 'picture' && !dropped.had.has(item.id));   // on the rail means in time, whatever it would be otherwise
    if (fresh) { place(fresh.item, dropped.frame, last, mode); dropped = null; queueMicrotask(tell); }
  }
  for (const {item, role} of timed) if (role === 'at' && state.roles[item.id]?.at === undefined) {   // halfway through the widest gap
    const stops = [0, ...taken.filter(frame => frame).sort((a, b) => a - b), last], gap = stops.slice(1).map((stop, index) => [stop - stops[index], (stop + stops[index]) >> 1]).sort((a, b) => b[0] - a[0])[0];
    state.roles[item.id] = {...state.roles[item.id], role, at: gap[1] / FPS};
    taken.push(gap[1]);
  }
  const rows = [];
  if (free && timed.length) rows.push(rail(timed, last, mode));
  const face = item => el('img', {className: 'shot', src: src('thumb', item), alt: ''});
  if (strict[0] < strict[1]) for (const {item, role} of effect ? list.filter(one => one.role === 'start') : timed) {
    const mine = state.roles[item.id] ??= {role}, row = line('Strength', range({id: 'strength', label: 'Strength', min: strict[0], max: strict[1], step: model.can.reference_strength_step, standard: model.can.default_reference_strength ?? strict[1]}, mine)[0], false, 'How closely the clip keeps to this picture.');
    row.firstChild.prepend(face(item));
    rows.push(row);
  }
  if (slot(mode, 'video')?.with_sound) for (const {item} of list.filter(one => one.role === 'guide' && one.item.sound)) {
    const on = !!state.roles[item.id]?.sound, row = line('Its sound', el('button', {type: 'button', role: 'switch', id: `sound-${item.id}`, className: 'switch', 'aria-checked': String(on), 'aria-label': 'Use the sound of this clip', onclick: () => { state.roles[item.id] = {role: 'guide', ...state.roles[item.id], sound: !on}; tell(); }}, el('i')), false, 'Uses the sound of this clip as well as its motion.');
    row.firstChild.prepend(face(item));
    rows.push(row);
  }
  for (const {item} of list.filter(one => one.role === 'drive' && one.item.seconds > 1)) {   // a soundtrack may start later than its own beginning
    const mine = state.roles[item.id] ??= {role: 'drive'}, row = line('Starts at', range({id: 'from', label: 'Soundtrack starts at (seconds)', min: 0, max: Math.floor((item.seconds - .5) * 10) / 10, step: .1, standard: 0}, mine)[0], false, 'Skips the beginning of the soundtrack.');
    row.firstChild.prepend(icon('voice'), ' ');
    rows.push(row);
  }
  return rows.length ? el('details', {open: true}, el('summary', {}, free && timed.length ? 'Pictures in time' : 'Inputs', icon('caret')), ...rows) : null;
}
function place(item, frame, last, mode) {
  let at = Math.max(0, Math.min(last, Math.round(frame)));
  if (mode.keyframes_at_ends) at = at < last / 2 ? 0 : last;
  state.roles[item.id] = {...state.roles[item.id], role: at === 0 ? 'start' : at === last ? 'end' : 'at', at: at / FPS};
  return at;
}
const said = (frame, last) => frame === 0 ? 'First frame' : frame === last ? 'Last frame' : `${(frame / FPS).toFixed(1)} s`;
function rail(timed, last, mode) {
  const track = el('div', {className: 'track'}), frameAt = event => { const box = track.getBoundingClientRect(); return last * (event.clientX - box.left) / box.width; };
  track.append(...timed.map(one => {
    const {item} = one, label = el('span'), pin = el('button', {type: 'button', id: `pin-${item.id}`, role: 'slider', 'aria-label': 'Moment of this picture', 'aria-valuemin': '0', 'aria-valuemax': String(last)}, el('img', {src: src('thumb', item), alt: ''}), label);
    let now = frameOf(one, last), moved = false;
    const show = () => { pin.style.setProperty('--at', now / last); label.textContent = said(now, last); pin.setAttribute('aria-valuenow', String(now)); pin.setAttribute('aria-valuetext', said(now, last)); };
    const go = frame => { now = place(item, frame, last, mode); show(); };
    pin.onpointerdown = event => { pin.setPointerCapture(event.pointerId); moved = false; };
    pin.onpointermove = event => { if (pin.hasPointerCapture(event.pointerId)) { moved = true; go(frameAt(event)); } };
    pin.onpointerup = pin.onpointercancel = () => { if (moved) tell(); };
    pin.onkeydown = event => {
      const step = {ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1}[event.key], to = event.key === 'Home' ? 0 : event.key === 'End' ? last : step && now + step * (event.shiftKey ? FPS : 1);
      if (to === undefined || Number.isNaN(to)) return;
      event.preventDefault();
      go(to);
      tell();
    };
    show();
    return pin;
  }));
  return el('div', {className: 'rail', role: 'group', 'aria-label': 'Pictures in time', ondrop: event => { dropped = {frame: frameAt(event), had: new Set(state.used.map(item => item.id))}; }}, track, el('div', {className: 'ends'}, el('span', {textContent: '0 s'}), el('span', {textContent: `${((last + 1) / FPS).toFixed(1)} s`})));
}
