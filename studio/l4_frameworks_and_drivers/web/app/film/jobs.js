// Making things into the project. A job claims its take folder first, is written down in project.json, and survives a reload.
import {bare, sent} from './names.js';
import {alone} from '../alone.js';
import {models as listModels, plan, studio, bodyOf, gridOf, forget, newId} from '../make.js';
import {cuts, join, label, soundOf, splice, tail, trim} from '../cut.js';
import {wav} from '../import.js';
import {bytes, frames, read} from '../media.js';
import {desk, sha256} from './folder.js';
import {FPS, linesOf, looksIn, selectedOf} from './project.js';
import {partOnly, readsWords, sampleFor} from './sample.js';

let all = [];
export const models = async () => (all = await listModels());
const modeOf = (model, id) => (model.can.modes || []).map(mode => typeof mode === 'string' ? {id: mode} : mode).find(mode => mode.id === id);
const FIRST = ['minimax_h3_flash', 'qwen_image_2_1_turbo', 'drama_3', 'ace_music_v1_flash'];
/** The models that are ready and can do this, the everyday one first. */
export const able = (kind, mode) => all.filter(model => model.kind === kind && model.state === 'ready' && modeOf(model, mode)).sort((a, b) => FIRST.includes(b.id) - FIRST.includes(a.id));
/** A model speaks a new line either in a voice it is told about, or in one it finds by itself. */
export const speakers = () => all.filter(model => model.kind === 'voice' && model.state === 'ready' && speaks(model)).sort((a, b) => FIRST.includes(b.id) - FIRST.includes(a.id));
const speaks = model => ['design', 'generate'].find(mode => modeOf(model, mode));
export const canEnd = model => (slot(modeOf(model, 'generate'), 'keyframe')?.maximum || 0) > 1;
export const canLast = model => !!model?.can.duration_range;
const pick = (kind, mode, id) => { const list = able(kind, mode), found = list.find(model => model.id === id) || list[0]; if (!found) throw new Error('No model on the server can do this yet. Set one up on the simple page first.'); return found; };
const slot = (mode, kind, role) => (mode.references || []).find(one => one.kind === kind && (role === undefined || one.role === role));
export const canCast = model => !!slot(modeOf(model, 'generate'), 'picture');
export const canDrive = model => !!slot(modeOf(model, 'generate'), 'audio', 'drive');
const lengths = model => gridOf([model.can.min_frames, model.can.max_frames, model.can.frame_step]);
export const canPass = model => (slot(modeOf(model, 'generate'), 'keyframe')?.maximum || 0) > 2;
export const canFollow = model => !!slot(modeOf(model, 'generate'), 'video');
export const canSoundLike = model => !!slot(modeOf(model, 'generate'), 'audio', 'reference');
export const canHush = model => !!modeOf(model, 'generate')?.can_skip_audio;
/** A model that changes a clip by reading it. Some only run a named effect, and those need more than words. */
export const changers = () => able('clip', 'edit').filter(model => slot(modeOf(model, 'edit'), 'source'));
export const longest = model => model.can.max_frames / FPS;
/** The sizes a model makes in the shape of the film, the quickest first. */
export const sizesFor = (model, [wide, tall]) => {
  const near = model.can.shapes.filter(shape => Math.abs(Math.log(shape.width / shape.height / (wide / tall))) < .06).map(({width, height}) => [width, height]);
  return (near.length ? near : model.can.shapes.map(({width, height}) => [width, height])).sort((one, two) => one[0] * one[1] - two[0] * two[1]);
};
const guessed = new Map();
/** How long the server expects a take to run. It gets the shape of the job and never the words. */
export function secondsFor(model, mode, {size, seconds, silent, fast, pictures = 0, frames: held = 0, clips = [], source = 0, words = ''}) {
  const options = mode === 'video_to_audio' ? {} : {...mode === 'extend' ? {} : shapeFor(model, size), num_frames: lengthFor(model, seconds), ...silent ? {include_audio: false} : {}, ...fast ? {fast_mode: true} : {}};
  const used = [...Array.from({length: held}, (_, at) => ({role: ['start', 'end', 'at'][at], at: seconds / 2, item: {kind: 'picture'}})), ...Array.from({length: pictures}, () => ({role: 'who', item: {kind: 'picture'}})), ...clips.map(long => ({role: 'guide', item: {kind: 'clip', seconds: long}})), ...source ? [{role: 'source', item: {kind: 'clip', seconds: source, sound: true}}] : []];
  const key = JSON.stringify([model.id, mode, options, used, Math.ceil(words.length / 200)]);
  if (!guessed.has(key)) guessed.set(key, plan({kind: 'clip', model: model.id, mode, text: words || 'a', options}, used).then(answer => answer.seconds));
  return guessed.get(key);
}
function shapeFor(model, [wide, tall]) {
  const off = shape => Math.abs(Math.log(shape.width / shape.height / (wide / tall))) * 10 + Math.abs(Math.log(shape.width * shape.height / (wide * tall)));
  const best = model.can.shapes.reduce((found, shape) => off(shape) < off(found) ? shape : found);
  return {width: best.width, height: best.height, frame_rate: FPS};
}
const lengthFor = (model, seconds) => { const need = Math.round(seconds * FPS), grid = lengths(model); return grid.find(count => count >= need) || grid.at(-1); };

export class Works extends EventTarget {
  constructor(project) { super(); this.project = project; this.jobs = []; }
  tell(job) { this.dispatchEvent(new CustomEvent('change', {detail: job})); }
  async resume() {
    const mine = (await desk('jobs', 'readonly', at => at.getAll())).filter(job => job.project === this.project.manifest.id);
    this.jobs.push(...mine.filter(job => job.state === 'working'));
    this.run();
  }
  async keep(job) { if (this.jobs.includes(job)) { await desk('jobs', 'readwrite', at => at.put(job)); this.tell(job); } }
  /** Only the step moved on. The page changes those words and nothing else. */
  async step(job, facts) { Object.assign(job, facts); await desk('jobs', 'readwrite', at => at.put(job)); this.dispatchEvent(new CustomEvent('step', {detail: job})); }
  async drop(job) { this.jobs = this.jobs.filter(one => one !== job); await desk('jobs', 'readwrite', at => at.delete(job.id)); this.tell(job); }
  async add(job) { Object.assign(job, {id: newId(), project: this.project.manifest.id, state: 'working', doing: 'In line', seed: job.seed ?? crypto.getRandomValues(new Uint32Array(1))[0] >>> 1}); this.jobs.push(job); await this.keep(job); this.run(); return job; }
  async stop(job) {
    job.state = 'stopped';
    if (job.operation) await studio(`operations/${job.operation}/cancel`, {body: {}}).catch(error => console.warn('Already over:', error.message));
    if (job.state === 'stopped' && this.now !== job) await this.takeBack(job);
  }
  /** One at a time: the server has one GPU. */
  async run() {
    if (this.busy) return;
    this.busy = true;
    try { await alone(`editor-${this.project.manifest.id}`, () => this.line()); } finally { this.busy = false; }
    if (this.jobs.some(job => job.state === 'working')) this.run();   // one came in as the line closed
  }
  /** Only one tab holds the line. A job another tab finished is gone from the desk, so it is not made twice. */
  async line() {
    for (let job; (job = this.jobs.find(one => one.state === 'working'));) {
      if (!await desk('jobs', 'readonly', at => at.get(job.id))) { this.jobs = this.jobs.filter(one => one !== job); continue; }
      this.now = job;
      try { const made = await DO[job.type](this, job); await this.drop(job); this.dispatchEvent(new CustomEvent('made', {detail: {job, made}})); }
      catch (error) { await this.failed(job, error); }
      this.now = null;
    }
  }
  /** A job you stopped leaves no empty take behind. Its request stays in the folder. */
  async takeBack(job) {
    if (job.version) await this.project.update(manifest => { const owner = manifest[job.list].find(one => one.id === job.owner); if (owner) owner.versions = owner.versions.filter(one => one.id !== job.version || one.video || one.image || one.audio); });
    await this.drop(job);
  }
  async failed(job, error) {
    if (job.state === 'stopped') { await this.takeBack(job); return; }
    console.error(error);
    await this.mark(job, {render_status: 'failed', error: error.message});
    Object.assign(job, {state: 'failed', error: error.message});
    await this.keep(job);
  }
  async mark(job, facts) {
    if (!job.version) return;
    await this.project.update(manifest => { const version = manifest[job.list].find(owner => owner.id === job.owner)?.versions.find(one => one.id === job.version); if (version) Object.assign(version, facts); });
  }
  /** Claim the take: its folder, then its line in project.json, before anything is sent. */
  async claim(job, facts) {
    if (job.version) return;
    const known = (this.project[job.list === 'shots' ? 'shot' : 'asset'](job.owner).versions || []).map(version => version.id);
    job.version = await this.project.folder.nextVersion(job.home, known);
    await this.project.update(manifest => { (manifest.settings ||= {}).api_base ??= location.origin; const owner = manifest[job.list].find(one => one.id === job.owner); (owner.versions ||= []).push({id: job.version, render_status: 'planned', review_status: 'unreviewed', ...facts, provenance: {backend: job.model, seed: job.seed, made_in: 'editor'}}); });
    this.project.see({id: job.owner}, {id: job.version});
    await this.keep(job);
  }
  /** One Studio run. The request is saved beside the take with paths and hashes in place of the media. */
  async operate(job, doing, output, build, from = []) {
    if (!job.operation) {
      const body = await build(), saved = await plainRequest(body, from);
      await this.project.folder.write(`${output}.run/request.json`, `${JSON.stringify(saved, null, 2)}\n`);
      if (job.state !== 'working') throw new Error('Stopped');
      const taken = await (await studio('operations', {body})).json();
      job.operation = taken.id || taken.operation.id;
      await this.mark(job, {render_status: 'rendering', provenance: {backend: job.model, seed: job.seed, made_in: 'editor', operation_id: job.operation, request: `${output}.run/request.json`}});
      await this.keep(job);
    }
    for (;;) {
      let record;
      try { record = await (await studio(`operations/${job.operation}`)).json(); }
      catch (error) { if (!(error instanceof TypeError)) throw error; job.doing = 'Reconnecting to the server'; await this.keep(job); await new Promise(resolve => setTimeout(resolve, 4000)); continue; }
      if (record.status === 'succeeded') break;
      if (record.status === 'failed') throw new Error(record.error || 'The engine stopped.');
      if (['cancelled', 'canceled', 'interrupted'].includes(record.status)) { if (job.state === 'working') throw new Error('The server stopped this job.'); throw new Error('Stopped'); }
      const running = record.status === 'running', place = record.queue_position;
      if (this.jobs.includes(job)) await this.step(job, {doing: !running ? place ? `In line, number ${place}` : 'In line' : record.progress?.total ? doing : 'Getting ready', progress: running ? record.progress : null, began: running ? job.began || Date.now() : undefined});
      await new Promise(resolve => setTimeout(resolve, 700));
    }
    const blob = await (await studio(`operations/${job.operation}/result`)).blob();
    return {blob: blob.type.startsWith('video/') ? await label(blob) : blob, done: () => forget({operation: job.operation})};
  }
  async file(path) { const media = await this.project.media(path, true); if (!media) throw new Error(`${path} is missing from the folder.`); return {name: path.split('/').pop(), blob: media.blob, path}; }
}
/** A picture at exactly the size of the film, so the first frame of a clip and the clip line up. */
async function fit(blob, [wide, tall]) {
  const picture = await createImageBitmap(blob), canvas = new OffscreenCanvas(wide, tall), scale = Math.max(wide / picture.width, tall / picture.height), [across, down] = [picture.width * scale, picture.height * scale];
  canvas.getContext('2d').drawImage(picture, (wide - across) / 2, (tall - down) / 2, across, down);
  return canvas.convertToBlob({type: 'image/png'});
}
const pictureIn = async blob => { const first = JSON.parse(await blob.text()).images[0]; return bytes(typeof first === 'string' ? first : first.png_base64 || first.image || first.data, 'image/png'); };
async function plainRequest(body, from) {
  const files = [...from];
  const walk = async value => {
    if (typeof value === 'string' && value.length > 4000 && !/\s/.test(value.slice(0, 400))) { const blob = bytes(value, ''), hash = await sha256(blob), known = files.find(one => one.hash === hash); return {...known ? {path: known.path} : {}, sha256: hash, bytes: blob.size}; }
    if (Array.isArray(value)) return Promise.all(value.map(walk));
    if (value && typeof value === 'object') return Object.fromEntries(await Promise.all(Object.entries(value).map(async ([name, one]) => [name, await walk(one)])));
    return value;
  };
  for (const file of files) file.hash = await sha256(file.blob);
  return walk(body);
}
/** Save a finished clip as the take: the clip, its first frame, and its line in project.json. */
async function landClip(works, job, blob, facts = {}) {
  const home = `${job.home}/${job.version}`, still = (await frames(blob, [0]))[0], {seconds} = await read(blob, 'clip');
  await works.project.folder.write(`${home}/clip.mp4`, blob);
  await works.project.folder.write(`${home}/frame.png`, still);
  await works.mark(job, {video: `${home}/clip.mp4`, image: `${home}/frame.png`, render_status: 'complete', source_duration: seconds, ...facts});
  return {video: `${home}/clip.mp4`, seconds};
}
/** The spoken lines on one silent track as long as the clip, each at its own second. The mouth follows this track from its start. */
async function placed(lines, seconds) {
  const RATE = 48000, room = new OfflineAudioContext(1, Math.round(seconds * RATE), RATE);
  for (const {blob, at} of lines) { const heard = await soundOf(blob, 1); if (!heard) throw new Error('A spoken line has no sound. Record it again.'); const voice = new AudioBufferSourceNode(room, {buffer: heard}); voice.connect(room.destination); voice.start(at); }
  return wav(await room.startRendering());
}
/** What the same take can be asked for again with, at another size. */
/** The pictures of everyone in a job, as the shot chose them when the job was asked for. */
function castOf(project, job, most = Infinity) {
  const seen = (job.references || []).flatMap(id => { const asset = project.asset(id); return looksIn(job.looks, asset).filter(one => one.version.image).map(one => ({...one, asset})); });
  if (seen.length > most) throw new Error(`This model looks at ${most} pictures at most, and this shot has ${seen.length}. Take one out.`);
  return seen;
}
/** Tells the model which picture is who, and when. `ahead` pictures come before these in its own numbering. */
function sayCast(seen, ahead) {
  const at = {start: ' at the start of the shot', end: ' at the end of the shot', '': ''}, said = seen.map(({asset, version, when}, index) => `${asset.label || asset.id}${version.look ? ` (${version.look})` : ''}${at[when]} is shown in <Picture ${ahead + index + 1}>${asset.description ? `: ${asset.description}` : ''}.`);
  for (const asset of new Set(seen.map(one => one.asset))) {
    const mine = seen.flatMap((one, index) => one.asset === asset ? [{...one, name: `<Picture ${ahead + index + 1}>`}] : []);
    if (mine.length < 2) continue;
    said.push(`${mine.map(one => one.name).join(' and ')} show the same ${asset.kind === 'character' ? 'person' : asset.kind === 'setting' ? 'place' : 'thing'}, ${asset.label || asset.id}.`);
    const first = mine.find(one => one.when === 'start'), last = mine.find(one => one.when === 'end');
    if (first && last) said.push(`During the shot ${asset.label || asset.id} changes from ${first.name} to ${last.name}.`);
  }
  return said;
}
/** Said first, because a model that has to guess puts people on either side of a door. */
const placing = job => job.positions ? [`Where everyone is when the shot starts: ${job.positions}`] : [];
const recipeOf = ({text, references, positions, looks, start, finish, passes, guide, like, drive, sound, fast, seconds, model}) => ({text, references, ...positions && {positions}, looks, start, finish, passes, guide, like, drive, sound, fast, seconds, model});
const clipModel = (job, mode) => pick('clip', mode, job.model);
const DO = {
  /** Fill a shot from words, the shot's people and places, the frame it starts from, and its spoken line. */
  async shot(works, job) {
    const {project} = works, model = clipModel(job, 'generate'), shot = project.shot(job.owner), mode = modeOf(model, 'generate');
    job.model = model.id;
    let who = [];
    const uses = [], from = [], inputs = [], cast = [];   // cast: which picture is who, in the server's own numbering
    const use = async (path, role, input) => { const item = await works.file(path); uses.push({item, role}); from.push(item); if (input) inputs.push(input); };
    if (job.start && slot(mode, 'keyframe')) {
      if (job.start.shot) { const before = project.shot(job.start.shot), media = await works.file(job.start.clip), still = (await frames(media.blob, [job.start.frame]))[0]; uses.push({item: {name: 'start.png', blob: still, path: job.start.clip}, role: 'start'}); inputs.push({shot_id: before.id, version: job.start.version, use: 'preceding_cut_frame', frame_index: job.start.frame}); }
      else await use(job.start.path, 'start');
    }
    if (job.finish && canEnd(model)) await use(job.finish.path, 'end');
    if (job.passes && canPass(model)) { const item = await works.file(job.passes); uses.push({item, role: 'at', at: lengthFor(model, job.seconds) / FPS / 2}); from.push(item); }
    const ahead = mode.numbered_keyframes && mode.numbered_keyframes_beside_pictures !== false ? uses.length : 0;   // some engines count the first and last frame as pictures too
    if (canCast(model)) {
      const seen = who = castOf(project, job, slot(mode, 'picture').maximum);
      for (const {asset, version} of seen) await use(version.image, 'who', {asset_id: asset.id, version: version.id, use: 'image_reference'});
      cast.push(...sayCast(seen, ahead));
    }
    if (job.guide && canFollow(model)) {
      const item = await works.file(job.guide.path), blob = await trim(item.blob, job.guide.part);
      from.push(item); uses.push({item: {...item, blob}, role: 'guide'});
      cast.push('Follow the movement and the camera of <Video 1>, and nothing else of it.');
    }
    if (job.like && canSoundLike(model) && uses.some(one => ['who', 'guide'].includes(one.role))) { const voice = project.asset(job.like), version = selectedOf(voice), path = version?.reference_audio || version?.audio; if (path) { const item = await works.file(path); from.push(item); uses.push({item: await partOnly(version, item), role: 'sounds'}); inputs.push({asset_id: voice.id, version: version.id, use: 'voice_reference'}); cast.push('The voice sounds like <Audio 1>.'); } }
    const lines = job.drive && canDrive(model) ? linesOf(shot).filter(one => one.audio) : [], count = lengthFor(model, job.seconds);
    const said = await Promise.all(lines.map(one => works.file(one.audio))), track = lines.length && {name: 'line.wav', blob: await placed(said.map((item, index) => ({blob: item.blob, at: lines[index].at || 0})), count / FPS)};
    if (track) uses.push({item: track, role: 'drive'});
    else if (job.sound && /[「『“"][^」』”"]*\p{Script=Han}/u.test(job.text) && !/腔|口音|accent/i.test(job.text)) cast.push('All Mandarin is spoken with a Taiwanese accent (台灣腔國語).');   // unless the words name another accent
    const text = sent(project, job.text, who, ahead);
    await works.claim(job, {prompt: text, notes: job.notes || '', inputs, plays: 'start', recipe: {...recipeOf(job), text: bare(project, job.text)}, ...job.draft ? {draft: true} : {}});
    if (track) { track.path = `${job.home}/${job.version}/clip.mp4.run/line.wav`; await project.folder.write(track.path, track.blob); from.push(track); }   // kept, so the same take can be asked for again
    const output = `${job.home}/${job.version}/clip.mp4`, options = {...shapeFor(model, job.size), num_frames: count, ...!lines.length && mode.can_skip_audio && !job.sound ? {include_audio: false} : {}, ...job.fast && model.can.fast_mode ? {fast_mode: true} : {}};
    for (const one of uses) if (['start', 'end', 'at'].includes(one.role)) one.item = {...one.item, blob: await fit(one.item.blob, [options.width, options.height])};
    const {blob, done} = await works.operate(job, 'Making it', output, () => bodyOf({kind: 'clip', model: model.id, mode: 'generate', seed: job.seed, text: [...placing(job), text, ...cast].join('\n'), options}, uses), from);
    const made = await landClip(works, job, blob, job.start?.path ? {storyboard_image: job.start.path} : {});
    if (lines.length) await project.update(manifest => { for (const mine of linesOf(manifest.shots.find(one => one.id === job.owner))) if (lines.some(one => one.audio === mine.audio)) mine.in_clip = true; });
    await done();
    return made;
  },
  /** New action in one part of a clip. The frames at both ends are the clip's own. */
  async redo(works, job) {
    const model = clipModel(job, 'generate'), parent = await works.file(job.clip), found = await cuts(parent.blob), edges = [0, ...found.cuts, found.frames];
    job.model = model.id;
    const [from, to] = job.part.map(second => Math.round(second * FPS)), middle = (from + to) >> 1, at = edges.findIndex((edge, index) => edge <= middle && middle < edges[index + 1]);
    const [start, stop] = [edges[at], edges[at + 1]], first = Math.max(from, start), last = Math.min(to, stop - 1), land = !job.open && (last < stop - 1 || !!job.land);
    if (last - first < 6) throw new Error('That part is too short. Mark at least a quarter of a second inside one shot.');
    const count = lengths(model).find(one => one > last - first);
    if (!count) throw new Error(`That part is longer than ${model.name} can make. Mark a shorter one.`);
    await works.claim(job, {prompt: bare(works.project, job.text), notes: `Redid ${job.part.map(second => second.toFixed(1)).join(' to ')} s of ${job.parent || 'the clip'}.`, inputs: job.inputs || [], plays: 'same'});
    const output = `${job.home}/${job.version}/clip.mp4`;
    const {blob, done} = await works.operate(job, 'Filming that part again', output, async () => {
      const ends = land ? [first, last] : [first], stills = await frames(parent.blob, ends);
      const uses = stills.map((still, index) => ({item: {name: `${index}.png`, blob: still}, role: 'at', at: (ends[index] - first) / FPS}));
      return bodyOf({kind: 'clip', model: model.id, mode: 'generate', seed: job.seed, text: `One continuous shot, no cut. ${bare(works.project, job.text)} Keep the same people, clothes, place, light and framing.`, options: {...shapeFor(model, job.size), num_frames: count, include_audio: false}}, uses);
    }, [parent]);
    const made = await landClip(works, job, await splice(parent.blob, blob, first, land ? last : stop));
    await done();
    return made;
  },
  /** More of the same clip. The take holds the clip and what follows it. */
  async extend(works, job) {
    const model = clipModel(job, 'extend'), whole = await works.file(job.clip), long = (await read(whole.blob, 'clip')).seconds, cut = job.until && job.until < long - 1.5 / FPS, parent = cut ? {...whole, blob: await trim(whole.blob, [0, job.until])} : whole;
    const frames = Math.round((cut ? job.until : long) * FPS), READ = 145;   // an extend reads the last 145 frames and gives them back with what follows
    job.model = model.id;
    await works.claim(job, {prompt: bare(works.project, job.text), notes: `Continues ${job.parent || 'the clip'}.`, inputs: job.inputs || [], plays: 'longer'});
    const {blob, done} = await works.operate(job, 'Making what follows', `${job.home}/${job.version}/clip.mp4`, async () => bodyOf({kind: 'clip', model: model.id, mode: 'extend', seed: job.seed, text: bare(works.project, job.text), options: {num_frames: lengthFor(model, job.seconds)}}, [{item: {...parent, blob: await tail(parent.blob)}, role: 'source'}, ...job.finish ? [{item: await works.file(job.finish.path), role: 'end'}] : []]), [parent]);
    const made = await landClip(works, job, frames > READ ? await join([await trim(parent.blob, [0, (frames - READ) / FPS]), blob], job.size) : blob);
    await done();
    return made;
  },
  /** The same film with something changed in it: the clip is read, and only what the words name is different. */
  async change(works, job) {
    const {project} = works, list = changers(), model = list.find(one => one.id === job.model) || list[0];
    if (!model) throw new Error('No model on the server can change a clip yet.');
    job.model = model.id;
    const parent = await works.file(job.clip), {seconds} = await read(parent.blob, 'clip'), whole = Math.round(seconds * FPS), [first, last] = job.part.map(second => Math.round(second * FPS));
    const all = lengths(model), grid = all.filter(count => count <= whole + 1), count = grid.find(one => one >= last - first) || grid.at(-1) || all[0];   // a very short clip comes back a little longer
    const begin = Math.max(0, Math.min(first, whole - count)), uses = [{item: {...parent, blob: await trim(parent.blob, [begin / FPS, (begin + count) / FPS])}, role: 'source'}], from = [parent], inputs = [...job.inputs || []], cast = [];
    const seen = castOf(project, job, slot(modeOf(model, 'edit'), 'picture')?.maximum || 0);
    for (const {asset, version} of seen) { const item = await works.file(version.image); uses.push({item, role: 'who'}); from.push(item); inputs.push({asset_id: asset.id, version: version.id, use: 'image_reference'}); }
    cast.push(...sayCast(seen, 0));
    const text = sent(project, job.text, seen);
    await works.claim(job, {prompt: text, notes: `Changes ${job.parent || 'the clip'}.`, inputs, plays: 'start', plays_from: (first - begin) / FPS});
    const {blob, done} = await works.operate(job, 'Changing it', `${job.home}/${job.version}/clip.mp4`, () => bodyOf({kind: 'clip', model: model.id, mode: 'edit', seed: job.seed, text: [`The target video is an edited version of <Video 1>. ${text} Everything else stays as it is.`, ...cast].join('\n'), options: {...shapeFor(model, job.size), num_frames: count}}, uses), from);
    const made = await landClip(works, job, blob);
    await done();
    return made;
  },
  /** New sound for the film that is there. The picture stays. */
  async sound(works, job) {
    const model = clipModel(job, 'video_to_audio'), parent = await works.file(job.clip);
    job.model = model.id;
    await works.claim(job, {prompt: bare(works.project, job.text), notes: `New sound for ${job.parent || 'the clip'}.`, inputs: job.inputs || [], plays: 'start'});
    const {blob, done} = await works.operate(job, 'Making the sound', `${job.home}/${job.version}/clip.mp4`, async () => bodyOf({kind: 'clip', model: model.id, mode: 'video_to_audio', seed: job.seed, text: bare(works.project, job.text), options: {}}, [{item: {...parent, blob: await trim(parent.blob, job.part)}, role: 'source'}]), [parent]);
    const made = await landClip(works, job, blob);
    await done();
    return made;
  },
  /** A picture of a person, a place or a thing: from words, or a change to the one in use. */
  async picture(works, job) {
    const mode = job.from ? 'edit' : 'generate', model = pick('picture', mode, job.model), asset = works.project.asset(job.owner), source = job.from && await works.file(job.from);
    job.model = model.id;
    await works.claim(job, {prompt: bare(works.project, job.text), notes: job.from ? 'Changed from the take before it.' : '', inputs: [], ...job.extra && job.from ? {look: bare(works.project, job.text).replace(/\s+/g, ' ').replace(/[.,。，].*$/, '').slice(0, 24).trim()} : {}});
    const name = {character: 'portrait', setting: 'plate'}[asset.kind] || 'reference', output = `${job.home}/${job.version}/${name}.png`, sizes = modeOf(model, mode).params?.find(entry => entry.id === 'size');
    const [wide, tall] = job.size, shape = sizes?.choices.filter(choice => /^\d+x\d+$/.test(choice.value)).reduce((best, choice) => { const off = value => { const [across, down] = value.split('x').map(Number); return Math.abs(Math.log(across / down / (wide / tall))) * 10 + Math.abs(Math.log(across * down / Math.max(600000, wide * tall))); }; return !best || off(choice.value) < off(best) ? choice.value : best; }, '');
    const {blob, done} = await works.operate(job, 'Making it', output, () => bodyOf({kind: 'picture', model: model.id, mode, seed: job.seed, text: bare(works.project, job.text), options: {size: source && sizes?.choices.some(choice => choice.value === 'match') ? 'match' : shape}}, source ? [{item: source}] : []), source ? [source] : []);
    await works.project.folder.write(output, await pictureIn(blob));
    await works.mark(job, {image: output, render_status: 'complete'});
    if (!job.extra || !asset.selected) await works.project.updateOne('assets', job.owner, 'selected', one => { one.selected = job.version; });   // another look waits for a shot that asks for it
    await done();
    return {image: output};
  },
  /** The first picture of a shot: the place or an earlier picture, with the shot's people and things put in. The clip starts from it. */
  async frame(works, job) {
    const {project} = works, model = pick('picture', 'edit', job.model), files = [], says = [], inputs = [], who = [];
    job.model = model.id;
    for (const {asset, version, when} of castOf(project, job)) {
      if (when === 'end') continue;   // this picture is the moment the shot begins
      const id = asset.id;
      who.push({asset});
      files.push(await works.file(version.image)); inputs.push({asset_id: id, version: version.id, use: 'image_reference'});
      says.push(`Image ${files.length} shows ${asset.label || id}${asset.description ? `: ${asset.description}` : ''}. ${asset.kind === 'character' ? 'Keep the face, the hair and the clothes exactly.' : 'Keep its shape and its colours exactly.'}`);
    }
    if (job.base) {   // it comes last, because an edit takes its size and its room from the last picture
      const base = await works.file(job.base.path);
      files.push({...base, blob: await fit(base.blob, job.size)});
      const drawn = job.base.shot && project.shot(job.base.shot).versions.find(take => [take.image, take.storyboard_image].includes(job.base.path));
      if (job.base.asset) inputs.push({asset_id: job.base.asset, version: job.base.version, use: 'image_reference'});
      else if (drawn) inputs.push({shot_id: job.base.shot, version: drawn.id, use: 'first_picture'});
      says.push(`Image ${files.length} is the scene. Keep its room, furniture, light and colours.`);
    }
    if (!files.length) throw new Error('Put a person, a place or a thing in this shot first.');
    const text = sent(project, job.text, who, 0, number => `Image ${number}`);
    await works.claim(job, {prompt: text, inputs});
    const output = `${job.home}/${job.version}/frame.png`;
    const {blob, done} = await works.operate(job, 'Drawing it', output, () => bodyOf({kind: 'picture', model: model.id, mode: 'edit', seed: job.seed, text: [...placing(job), text, ...says].join('\n'), options: {}}, files.map(item => ({item}))), files);
    await project.folder.write(output, await fit(await pictureIn(blob), job.size));
    await works.mark(job, {image: output, reference: output, storyboard_image: output, render_status: 'complete'});
    await project.update(manifest => { const shot = manifest.shots.find(one => one.id === job.owner); shot.start_picture ??= output; shot.selected ??= job.version; });
    await done();
    return {image: output};
  },
  /** Music for the film, from a description. */
  async song(works, job) {
    const model = pick('song', 'generate', job.model);
    job.model = model.id;
    await works.claim(job, {prompt: job.text, transcript: job.lyrics || '', inputs: []});
    const output = `${job.home}/${job.version}/take.wav`;
    const {blob, done} = await works.operate(job, 'Playing it', output, () => bodyOf({kind: 'song', model: model.id, mode: 'generate', seed: job.seed, text: job.text, lyrics: job.lyrics, options: canLast(model) ? {duration: job.seconds} : {}}, []));
    await works.project.folder.write(output, blob);
    await works.mark(job, {audio: output, render_status: 'complete'});
    await works.project.update(manifest => { const asset = manifest.assets.find(one => one.id === job.owner); asset.selected ??= job.version; });
    await done();
    return {audio: output};
  },
  /** A spoken line. It copies the character's voice when one is in the project. */
  async line(works, job) {
    const {project} = works, voice = job.voice && selectedOf(project.asset(job.voice)), sample = voice?.reference_audio || voice?.audio, model = sample ? pick('voice', 'clone', job.model) : speakers().find(one => one.id === job.model) || speakers()[0];
    if (!model) throw new Error('No model on the server can speak yet. Set one up on the simple page first.');
    const mode = sample ? 'clone' : speaks(model), own = mode === 'generate' || readsWords(model);   // such a model reads how to say it inside the words, also when it copies a voice
    job.model = model.id;
    const whole = sample && await works.file(sample), heard = whole && await sampleFor(model, voice, whole, (await read(whole.blob, 'voice')).seconds);
    await works.claim(job, {transcript: job.text, description: job.direction, inputs: voice ? [{asset_id: job.voice, version: voice.id, use: 'audio'}] : []});
    const output = `${job.home}/${job.version}/take.wav`, source = heard?.item;
    if (heard?.cut) { source.path = `${output}.run/sample.wav`; await project.folder.write(source.path, source.blob); }   // kept, so the same line can be asked for again
    const options = !source ? own ? {} : {voice: job.direction || voice?.description || 'A natural voice at an easy pace, with clear diction.', seconds: 0, convert: 'off'} : readsWords(model) ? {ref_text: heard.words} : {};
    const {blob, done} = await works.operate(job, 'Recording the line', output, () => bodyOf({kind: 'voice', model: model.id, mode, seed: job.seed, text: own && job.direction ? `[${job.direction}] ${job.text}` : job.text, options}, source ? [{item: source}] : []), source ? [source] : []);
    await project.folder.write(output, blob);
    await works.mark(job, {audio: output, render_status: 'complete'});
    await project.update(manifest => {
      manifest.assets.find(one => one.id === job.owner).selected = job.version;
      const line = linesOf(manifest.shots.find(shot => shot.id === job.shot)).find(one => one.asset_id === job.owner);
      if (line) { line.audio = output; delete line.in_clip; }
    });
    await done();
    return {audio: output};
  },
};
