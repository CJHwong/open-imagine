// What can be done with the things in hand, which model can do it, and every control that model publishes.
import {BY_HAND, byHand, onlySetup, state} from './base.js';
import {styleRow} from './song.js';
import {offered as rolesOffered, usualRole} from './keyframes.js';

const one = kind => used => used.length === 1 && used[0].kind === kind;
const all = kind => used => used.length > 0 && used.every(item => item.kind === kind);
const has = (used, kind) => used.some(item => item.kind === kind);
const sound = item => item.kind === 'voice' || item.kind === 'song';
const none = used => !used.length;

export const ACTIONS = [
  {id: 'picture', kind: 'picture', modes: ['generate'], label: 'Picture', icon: 'image', fits: none, hint: 'A cat asleep on a scooter, rain outside'},
  {id: 'clip', kind: 'clip', modes: ['generate'], label: 'Clip', icon: 'video', fits: none, hint: 'A paper boat races down a rain gutter, camera low and close'},
  {id: 'voice', kind: 'voice', modes: ['design', 'generate'], label: 'Voice', icon: 'voice', fits: none, hint: 'Write the words to say'},
  {id: 'song', kind: 'song', modes: ['generate'], label: 'Song', icon: 'music', fits: none, hint: 'Slow piano and brushed drums, late at night', lyrics: true},
  {id: 'change', kind: 'picture', modes: ['edit'], label: 'Change it', many: 'Combine them', icon: 'brush', fits: all('picture'), hint: 'Make it night, with the lights on'},
  {id: 'move', kind: 'clip', modes: ['generate'], label: 'Make it move', icon: 'video', fits: all('picture'), hint: 'She turns to the window and smiles', roles: true},
  {id: 'talk', kind: 'clip', modes: ['generate'], do: 'talk', label: 'Make it talk', icon: 'voice', fits: one('picture'), hint: 'Write what they say', followsVoice: true},
  {id: 'variation', kind: 'picture', modes: ['generate'], label: 'Variation', icon: 'swap', fits: one('picture'), hint: 'Describe the new version'},
  {id: 'speak', kind: 'clip', modes: ['generate'], label: 'Say this line', icon: 'voice', fits: used => used.length === 2 && has(used, 'picture') && has(used, 'voice'), followsVoice: true, roles: true,
    hint: 'They will speak the recording. Add a direction if you like.', fallback: 'One continuous close shot of this person speaking to the camera, natural blinking, lips following every word, then resting closed. The camera holds still.'},
  {id: 'extend', kind: 'clip', modes: ['extend'], label: 'Keep going', icon: 'film-next', fits: one('clip'), more: used => used.length === 2 && has(used, 'clip') && has(used, 'picture'), roles: true, hint: 'What happens next?'},
  {id: 'change-clip', kind: 'clip', modes: ['edit'], label: 'Change it', icon: 'brush', fits: used => used.filter(item => item.kind === 'clip').length === 1 && used.every(item => item.kind === 'clip' || item.kind === 'picture'), more: used => used.length > 1 && has(used, 'clip'), roles: true, hint: 'Turn the rain into snow'},
  {id: 'redo', kind: 'clip', modes: ['generate'], do: 'redo', part: true, label: 'Redo a part', icon: 'undo', fits: one('clip'), hint: 'What should happen in this part instead?'},
  {id: 'trim', kind: 'clip', do: 'trim', part: true, silent: true, label: 'Trim', icon: 'cut', fits: one('clip'), hint: 'Keeps the part between the handles'},
  {id: 'soundtrack', kind: 'clip', modes: ['video_to_audio'], label: 'Give it sound', icon: 'music', fits: one('clip'), hint: 'Rain on a tin roof, distant thunder'},
  {id: 'join', kind: 'clip', do: 'join', silent: true, label: 'Join them', icon: 'layout', fits: used => used.length > 1 && all('clip')(used), hint: 'They play one after another, in this order'},
  {id: 'clone', kind: 'voice', modes: ['clone'], label: 'Same voice, new words', icon: 'voice', fits: one('voice'), hint: 'Write the words to say'},
  {id: 'fix-voice', kind: 'voice', modes: ['edit'], label: 'Edit the recording', icon: 'brush', fits: used => used.length === 1 && sound(used[0]), hint: 'Pick a task in Settings, or write what to change'},
  {id: 'cover', kind: 'song', modes: ['cover'], label: 'Cover it', icon: 'music', fits: used => used.length === 1 && sound(used[0]), hint: 'Turn it into a slow jazz ballad', lyrics: true},
  {id: 'transcribe', kind: 'song', modes: ['transcribe'], do: 'compose', silent: true, label: 'Write out the notes', icon: 'score', fits: used => used.length === 1 && sound(used[0]), hint: 'Turns the recording into a score you can edit'},
  {id: 'render', kind: 'song', modes: ['generate'], do: 'render', notes: true, label: 'New song from its notes', icon: 'score', fits: used => used.length === 1 && !!used[0].score, hint: 'How should these notes sound?', lyrics: true},
  {id: 'mash', kind: 'song', modes: ['generate'], do: 'mash', notes: true, label: 'Mash them up', icon: 'swap', fits: used => used.length === 2 && used.every(item => item.score), hint: 'The first one gives the melody, the second the accompaniment', lyrics: true},
  ...['voice', 'song'].map(kind => ({id: `trim-${kind}`, kind, do: 'trimSound', part: true, silent: true, label: 'Trim', icon: 'cut', fits: one(kind), hint: 'Keeps the part between the handles'})),
  ...['voice', 'song'].map(kind => ({id: `join-${kind}`, kind, do: 'joinSound', silent: true, label: 'Join them', icon: 'layout', fits: used => used.length > 1 && used.every(sound) && used.some(item => item.kind === 'voice') === (kind === 'voice'), hint: 'They play one after another, in this order'})),
  {id: 'film', kind: 'clip', modes: ['generate'], label: 'New clip with this', many: 'New clip with these', icon: 'video', fits: used => used.length > 0 && !all('picture')(used), hint: 'Describe the clip', roles: true},
];
// A guess from the words themselves, in English and Chinese. A press on an action always wins.
const CLUES = [
  ['voice', /^\s*["“「]|^(say|speak|read|narrate)\b|\b(voice ?over|narrator)\b|^(說|念|朗讀)|旁白/i],
  ['song', /\b(song|music|melody|lyrics|beat|ballad|jazz|lo-?fi|instrumental|soundtrack|bpm)\b|歌|音樂|旋律/i],
  ['clip', /\b(clip|video|film|movie|camera|animate[ds]?|slow motion|timelapse|walks?|runs?|races?|dances?|flies|jumps?|drifts?|turns)\b|影片|短片|鏡頭|跑|跳舞/i],
];
/** What fits the things in hand. `more` is a rarer use, listed last and only when a model here can do it. */
const played = action => action.notes || !state.used.some(item => item.sheet);   // a score with no recording has only its notes to give
/** A song offers its music jobs first. Speech offers them last: they are there for a hummed tune. */
const inOrder = list => {
  const first = state.used[0]?.kind, music = list.filter(action => action.kind === 'song'), rest = list.filter(action => action.kind !== 'song');
  return first === 'song' ? [...music, ...rest] : first === 'voice' ? [...rest, ...music] : list;
};
export const actions = () => [...inOrder(ACTIONS.filter(action => action.fits(state.used) && played(action))), ...ACTIONS.filter(action => !action.fits(state.used) && action.more?.(state.used) && modelsFor(action).some(model => !whyNot(model, action)))];
export function actionNow(words) {
  const offered = actions();
  const pinned = offered.find(action => action.id === state.pinned);
  if (pinned) return pinned;
  if (state.used.length) return state.used[0].kind === 'song' && offered.find(action => action.id === 'cover' && modelsFor(action).some(model => !whyNot(model, action))) || offered[0];
  const clue = CLUES.find(([, pattern]) => pattern.test(words));
  return offered.find(action => action.id === (clue ? clue[0] : 'picture'));
}

// ---- Models -----------------------------------------------------------------------
export const USUAL = ['qwen_image_2_1_turbo', 'minimax_h3_flash', 'auk_flash', 'ace_music_v1_flash'];   // the everyday choice of each kind
export function modeOf(model, action) {
  const found = (model.can.modes || []).map(mode => typeof mode === 'string' ? {id: mode} : mode);
  return (action.modes || []).map(id => found.find(mode => mode.id === id)).find(Boolean);
}
const takes = (mode, kind, role) => (mode.references || []).find(slot => slot.kind === kind && (role === undefined || slot.role === role));
/** Why a model cannot do this, or an empty string when it can. */
export function whyNot(model, action) {
  if (byHand(model)) return BY_HAND;
  const mode = modeOf(model, action);
  if (!mode) return `Cannot do "${action.label}"`;
  if ((action.followsVoice) && !takes(mode, 'audio', 'drive')) return 'Cannot follow a voice';
  if (action.roles) {
    const stray = state.used.find(item => !rolesFor(item, model, action).length);
    if (stray) return `Cannot use a ${stray.kind} here`;
  }
  const most = mode.max_references;
  if (action.kind === 'picture' && most !== undefined && state.used.length > most) return `Takes ${most} picture${most === 1 ? '' : 's'} at most`;
  return '';
}
const rank = model => USUAL.includes(model.id) ? 0 : model.state === 'ready' ? 1 : 2;   // the usual one, then what is here, then what needs a download
export const modelsFor = action => action.modes ? state.models.filter(model => model.kind === action.kind).sort((a, b) => rank(a) - rank(b)) : [];
export function modelNow(action) {
  const able = modelsFor(action).filter(model => !whyNot(model, action));
  const here = able.filter(model => model.state === 'ready'), usual = list => list.find(model => USUAL.includes(model.id)) || list[0];
  return able.find(model => model.id === state.model[action.id]) || usual(here) || usual(able);   // one that needs a download is never picked for you while another is ready
}

// ---- Roles: what each attached thing is for ---------------------------------------------
export const rolesFor = (item, model, action) => rolesOffered(item, model, action);
export function roleOf(item, index, model, action) {
  if (!action.roles) return '';
  const offered = rolesFor(item, model, action).map(([role]) => role), chosen = state.roles[item.id]?.role;
  return offered.includes(chosen) ? chosen : usualRole(item, index, model, action, offered);
}

// ---- Controls ----------------------------------------------------------------------------
export const WORDS = {   // the engine's id, as a person reads it
  steps: ['Steps', 'More steps take longer and can add detail.'], guidance: ['Guidance', 'Higher follows your words more strictly.'], cfg: ['Guidance', 'Higher follows your words more strictly.'],
  strength: ['Change amount', 'Low stays close to the picture. High keeps little of it.'], negative: ['Keep out', 'Things you do not want to see. This doubles the time.'], resolution: ['Size'],
  seconds: ['Seconds', 'Auto lets the words set the length.'], convert: ['Chinese'], temperature: ['Variation', 'Higher varies the performance more.'], top_p: ['Top P'], top_k: ['Top K'],
  max_tokens: ['Token limit'], ref_text: ['Words in the recording', 'Exactly what is said in it.'], voice: ['The voice'],
};
const FINE = new Set(['temperature', 'top_p', 'top_k', 'max_tokens', 'convert']);
const VOICES = [
  ['Warm woman', 'A warm woman in her thirties, close and natural, at an easy pace, with clear diction.', 'Close and natural'], ['Calm man', 'A calm man in his forties with a low, steady voice, unhurried and reassuring.', 'Low and steady'],
  ['Old storyteller', 'An old storyteller with a rich, slightly rough voice, slow pace, full of quiet drama.', 'Rough, slow, dramatic'], ['Bright young woman', 'A bright young woman, lively and quick, smiling as she speaks.', 'Quick and lively'],
];
const ratioOf = size => size.width / size.height;
const simple = (width, height) => {
  const names = [[1, '1:1'], [16 / 9, '16:9'], [9 / 16, '9:16'], [4 / 3, '4:3'], [3 / 4, '3:4'], [3 / 2, '3:2'], [2 / 3, '2:3'], [21 / 9, '21:9'], [9 / 21, '9:21']];
  return names.reduce((best, name) => Math.abs(Math.log(name[0] / (width / height))) < Math.abs(Math.log(best[0] / (width / height))) ? name : best)[1];
};
/** The offered size closest in shape to what is in hand, then closest to an everyday number of pixels. */
function usual(sizes) {
  const seen = state.used.find(item => item.width), want = seen ? ratioOf(seen) : 16 / 9;
  const off = size => Math.round(Math.abs(Math.log(ratioOf(size) / want)) * 20) * 1e7 + Math.abs(size.width * size.height - 590000);
  return sizes.reduce((best, size) => off(size) < off(best) ? size : best);
}
const shape = sizes => { const pick = usual(sizes); return {id: 'size', type: 'shape', group: 'Frame', label: 'Shape', sizes, standard: `${pick.width}x${pick.height}`, always: true}; };
function param(entry) {
  const [label, help] = WORDS[entry.id] || [entry.id.replace(/_/g, ' ')];
  const base = {id: entry.id, label, zero: entry.id === 'seconds' && entry.minimum === 0 ? 'Auto' : '', help: entry.hint || help, standard: entry.default, required: entry.required, group: FINE.has(entry.id) ? 'Fine tuning' : 'Quality'};
  if (entry.id === 'resolution') base.group = 'Frame';
  if (entry.id === 'seconds') base.group = 'Voice';
  if (entry.kind === 'choice') return {...base, type: 'select', options: entry.choices.map(choice => [choice.value, choice.label])};
  if (entry.kind === 'text') return {...base, type: 'text', group: base.required ? 'Recording' : base.group};
  if (entry.minimum === entry.maximum) return {...base, type: 'fixed', help: 'Set by this model.'};
  return {...base, type: 'range', min: entry.minimum, max: entry.maximum, step: entry.step || (entry.integer ? 1 : .05)};
}
const looks = mode => mode.looks?.length ? [{id: 'looks', type: 'looks', group: 'Look', label: 'Look', rows: mode.looks, standard: {}}] : [];
const loras = (model, mode) => {
  const offered = (mode.loras || model.can.loras || []).filter(lora => !lora.modes || lora.modes.includes(mode.id)), most = mode.max_loras || model.can.max_loras;
  return offered.length && most ? [{id: 'loras', type: 'loras', group: 'LoRAs', label: 'LoRAs', options: offered, most, standard: []}] : [];
};
const templates = (list, into) => list?.length ? [{id: `template-${into}`, type: 'templates', group: into === 'voice' ? 'Voice' : 'Template', label: 'Template', list, into}] : [];
const VOICE = {id: 'voice', type: 'text', group: 'Voice', label: 'Description', help: 'Age, tone, pace, accent. As much or as little as you like.', presets: VOICES, standard: VOICES[0][1], always: true, rows: 3};

function pictureControls(model, mode, action) {
  const size = mode.params.find(entry => entry.id === 'size');
  const sizes = size?.choices.map(choice => { const [width, height] = choice.value.split('x').map(Number); return {width, height, ratio: simple(width, height)}; });
  const rest = mode.params.filter(entry => entry.id !== 'size' && (entry.id !== 'strength' || state.used.length)).map(param);
  const each = action.id === 'change' && state.used.length > 1 ? [{id: 'each', type: 'switch', group: 'Frame', label: 'One by one', help: 'Makes one result for every picture.', standard: false, local: true}] : [];
  return [...sizes ? [{...shape(sizes), whole: true}] : [], ...each, ...looks(mode), ...rest, ...loras(model, mode), ...templates(mode.templates, 'text')];
}
function clipControls(model, mode, action) {
  const can = model.can, effects = mode.id === 'edit' && can.adapters?.length, driven = action.followsVoice || state.used.some((item, index) => roleOf(item, index, model, action) === 'drive');
  const list = [];
  if (action.do === 'talk') list.push({...VOICE, local: true});
  if (effects) list.push({id: 'adapter', type: 'effect', group: 'Effect', label: 'Effect', options: can.adapters, standard: can.adapters.find(one => !one.min_references)?.id, always: true});
  if (mode.id === 'generate' || mode.sized_source) list.push({...shape(can.shapes), rate: can.frame_rate, hide: action.part});
  const last = Math.min(can.max_frames, mode.max_frames || Infinity), source = mode.sized_source && state.used.find(item => item.kind === 'clip');
  const grid = Array.from({length: Math.floor((last - can.min_frames) / can.frame_step) + 1}, (_, index) => can.min_frames + index * can.frame_step);
  const standard = source ? grid.filter(count => count <= source.seconds * can.frame_rate + 1).pop() || grid[0] : can.default_frames;
  if (action.followsVoice) list.push({id: 'length', type: 'fixed', group: 'Frame', label: 'Length', standard: 'As long as the line', local: true});
  else if (!action.part && !effects && mode.id !== 'video_to_audio') list.push({id: 'num_frames', type: 'range', group: 'Frame', label: mode.adds_frames ? 'Add' : 'Length', min: grid[0], max: grid.at(-1), step: can.frame_step, unit: value => `${(value / can.frame_rate).toFixed(1)} s`, standard, always: true, quick: [3, 5, 8, 10, 15].map(seconds => [grid.find(count => count / can.frame_rate >= seconds - .02), `${seconds} s`]).filter(([count]) => count)});
  if (mode.id === 'generate' && mode.can_skip_audio && !driven && !action.part) list.push({id: 'include_audio', type: 'switch', group: 'Frame', label: 'Sound', standard: true});
  if (can.fast_mode && mode.id === 'generate' && !action.part) list.push({id: 'fast_mode', type: 'switch', group: 'Quality', label: 'Fast mode', help: can.fast_mode_note || 'Takes half the steps. Quicker, but details and motion can differ.', standard: false});
  if (can.backend_id.startsWith('ltx') && mode.id === 'generate') list.push({id: 'enhance', type: 'switch', group: 'Quality', label: 'Expand my words', help: 'The model adds detail to your description. Turn off to use it word for word.', standard: true});
  return [...list, ...action.part ? [] : looks(mode), ...loras(model, mode), ...action.do ? [] : templates(mode.templates?.length ? mode.templates : mode.id === 'generate' ? can.templates : [], 'text')];
}
function voiceControls(model, mode) {
  const tasks = mode.id === 'edit' && mode.templates?.length;
  const list = mode.params.map(entry => entry.id === 'voice' ? {...VOICE} : param(entry));
  if (tasks) return [{id: 'task', type: 'task', group: 'Task', label: 'What to do', list: mode.templates, standard: null}, ...list];
  if (model.id.startsWith('drama_3')) return list;   // its two templates are a direction with a sample line: the Directions card (cues.js) does that and more
  return [...list, ...templates(mode.templates, mode.templates?.[0]?.target === 'voice' ? 'voice' : 'text')];
}
/** A score with no recording is played for as long as its notes last. */
const scoreSeconds = (action, [least, most]) => action.id === 'render' && state.used[0]?.sheet ? Math.round(Math.min(most, Math.max(least, state.used[0].seconds))) : 0;
const KEYS = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'].flatMap(note => [`${note} major`, `${note} minor`]);
const SAMPLING = {temperature: ['Variation', 0, 2, .05], top_p: ['Top P', .01, 1, .01], top_k: ['Top K', 1, 1000, 1], repetition_penalty: ['Avoid repeats', 1, 2, .05], penalty_window: ['Repeat window', 1, 100, 1], max_tokens: ['Token limit', 1, 16000, 1]};
function songControls(model, mode, action) {
  const can = model.can, fine = 'Fine tuning', cover = mode.id === 'cover';
  const number = (id, label, min, max, step, more = {}) => ({id, type: 'number', group: id === 'bpm' ? 'Arrangement' : 'Music', label, min, max, step, standard: '', empty: 'Auto', ...more});
  const listen = {id: 'transcription_task', type: 'select', group: 'Music', label: 'Listen for', standard: 'melody-full', options: [['melody-full', 'Melody and chords'], ['melody-vocal', 'The sung melody'], ['full', 'Everything']]};
  if (mode.id === 'transcribe') return [listen];
  return [
    action.id === 'song' && can.modes.includes('plan') && {id: 'result', type: 'segments', group: 'Music', label: 'Make', help: 'A score is quick. Read it, change it, then play it as a song.', options: [['song', 'Song'], ['score', 'Score only']], standard: 'song', local: true},
    styleRow,
    can.duration_range && number('duration', 'Seconds', Math.ceil(can.duration_range[0]), can.duration_range[1], 1, {standard: cover ? '' : scoreSeconds(action, can.duration_range) || 30, always: !cover}),
    can.duration_range && number('max_duration', 'At most', Math.ceil(can.duration_range[0]), can.duration_range[1], 1, {empty: 'No limit'}),
    can.plan_controls && number('bpm', 'Tempo', 30, 300, 1),
    can.plan_controls && {id: 'keyscale', type: 'select', group: 'Arrangement', label: 'Key', standard: '', options: [['', 'Auto'], ...KEYS.map(key => [key, key])]},
    can.plan_controls && {id: 'timesignature', type: 'select', group: 'Arrangement', label: 'Beats', standard: '', options: [['', 'Auto'], ...['2', '3', '4', '6'].map(beats => [beats, beats])]},
    can.plan_controls && {id: 'language', type: 'text', short: true, group: 'Arrangement', label: 'Language', standard: '', empty: 'Auto'},
    can.plan_controls && {id: 'plan_caption', type: 'text', group: 'Arrangement', label: 'How it builds', standard: '', empty: 'How the song builds, section by section'},
    cover && listen,
    {id: 'steps', type: 'segments', group: 'Quality', label: 'Steps', help: 'More steps take longer.', options: can.synthesis_steps.map(step => [step, String(step)]), standard: can.default_steps},
    {id: 'cfg_scale', type: 'range', group: 'Quality', label: 'Guidance', help: 'Higher follows the style more strictly.', min: can.cfg_scale_range[0], max: can.cfg_scale_range[1], step: .5, standard: 1},
    {id: 'cot', type: 'select', group: 'Quality', label: 'Plan first', standard: can.default_planning, options: can.planning_modes.map(mode => [mode, {full: 'Melody and chords', melody: 'Melody only', off: 'No plan'}[mode] || mode])},
    can.loop_depths.length && {id: 'loop_depth', type: 'segments', group: 'Quality', label: 'Loop depth', options: can.loop_depths.map(depth => [depth, String(depth)]), standard: can.default_loop_depth},
    can.score_tools && {id: 'score_semitones', type: 'range', group: 'Score', label: 'Transpose', min: -12, max: 12, step: 1, standard: 0},
    can.score_tools && {id: 'score_octaves', type: 'range', group: 'Score', label: 'Octaves', min: -2, max: 2, step: 1, standard: 0},
    action.id === 'song' && {id: 'abc', type: 'text', code: true, group: 'Score', label: 'Your own score (ABC)', standard: '', rows: 5, empty: 'X:1\nM:4/4\nK:C\n...'},
    ...can.sampling_fields.map(id => { const [label, min, max, step] = SAMPLING[id], bound = can.sampling_bounds.find(([name]) => name === id); return {id: `sampling.${id}`, type: 'number', group: fine, label, min: bound ? bound[1] : min, max: bound ? bound[2] : max, step, standard: '', empty: 'Auto'}; }),
  ].filter(Boolean);
}
const MAKERS = {picture: pictureControls, clip: clipControls, voice: voiceControls, song: songControls};
export function controlsFor(action, model) {
  if (!model) return [];
  const list = MAKERS[action.kind](model, modeOf(model, action), action);
  return [...list,
    {id: 'count', type: 'segments', group: 'Results', label: 'How many', options: [1, 2, 3, 4, 8, 16].map(count => [count, String(count)]), standard: 1, local: true},
    {id: 'seed', type: 'seed', group: 'Results', label: 'Seed', help: 'The same seed and settings make the same result.', standard: '', local: true}];
}
export const valuesOf = (action, model) => state.values[model ? `${model.id}:${action.id}` : action.id] ??= {};
export const valueOf = (control, values) => values[control.id] ?? control.standard;
export const changed = (control, values) => control.id in values && JSON.stringify(values[control.id]) !== JSON.stringify(control.standard);
/** The engine's own fields for these settings. Defaults stay out, so the engine keeps its own. */
export function optionsOf(controls, values) {
  const out = {};
  for (const control of controls) {
    const value = valueOf(control, values);
    if (control.local || ['fixed', 'templates'].includes(control.type) || value === '' || value === null || value === undefined || !(control.always || changed(control, values))) continue;
    if (control.type === 'task') Object.assign(out, {template: value.name, template_values: value.fields, ...control.list.find(task => task.name === value.name)?.own && {template_locale: document.documentElement.lang}});
    else if (control.type === 'shape') { const [width, height] = value.split('x').map(Number); Object.assign(out, control.whole ? {size: value} : {width, height, frame_rate: control.rate}); }
    else if (control.type === 'effect') Object.assign(out, {adapter: value, adapter_strength: values.adapter_strength ?? control.options.find(effect => effect.id === value).strength});
    else if (control.id.startsWith('sampling.')) (out.sampling ??= {})[control.id.slice(9)] = value;
    else out[control.id] = value;
  }
  return out;
}
/** What has to happen before a model's first run: nothing, a download, or only a setup (its files are there). */
export const SETUP = 'Sets itself up the first time you use it';
export function firstUse(model) {
  if (!model || model.state === 'ready' || !model.state) return '';
  if (model.state === 'preparing') return 'Its download is running now';
  return onlySetup(model) ? SETUP : 'Downloads the first time you use it. That can take a while';
}
