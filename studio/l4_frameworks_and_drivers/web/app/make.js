// Turning a wish into a private Studio job. The browser keeps the job's ID and key, so a reload picks it up again.
import {alone} from './alone.js';
import {FPS, cuts, fit as fitTo, join, label, nothing, splice, tail, trim} from './cut.js';
import {b64, bytes, frames, pictures64, read, shrink} from './media.js';
import {prepare} from './status.js';
import {markedPrompt} from './marked.js';
import * as store from './store.js';
import {notesOf, songJobs} from './songjobs.js';
import {cutSound, fitSound, fitVoice} from './sound.js';

const ROUTE = {picture: ['image', 'images'], clip: ['video', 'videos'], voice: ['voice', 'voice'], song: ['music', 'music']};
const TYPE = {picture: 'image/png', clip: 'video/mp4', voice: 'audio/wav', song: 'audio/wav'};
const END = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'video/mp4': 'mp4', 'audio/wav': 'wav', 'text/vnd.abc': 'abc', 'audio/x-wav': 'wav'};
const SPEAKING = 'One continuous close shot of this person speaking to the camera, natural blinking, lips following every word, then resting closed. The camera holds still.';
localStorage.studioKey ||= [...crypto.getRandomValues(new Uint8Array(32))].map(one => one.toString(16).padStart(2, '0')).join('');
// The phone app follows this page's jobs for its notices. A private job answers only to its key, and it leaves the
// studio as soon as this page has read how it ended, so the app hears both from here.
const tellPhone = words => window.PhoneBridge?.postMessage(words);
tellPhone(`key ${localStorage.studioKey}`);
const wait = time => new Promise(resolve => setTimeout(resolve, time));
export function newId() { return `${Date.now()}-${crypto.getRandomValues(new Uint32Array(1))[0].toString(36)}`; }

const ENDED = ['succeeded', 'failed', 'cancelled', 'interrupted'];
class Refused extends Error {}
class Lost extends TypeError {}   // no answer: the line dropped, or the page is closing. A caller can wait on a TypeError
const lost = error => error instanceof Lost;
async function studio(path, {body, method, open, signal} = {}) {
  const said = body && Object.keys(body).length ? JSON.stringify(body) : undefined;   // a stop reads no body, and an unread one spoils the next request on the line
  const headers = {...open ? {} : {'X-Studio-Private-Key': localStorage.studioKey}, ...said ? {'content-type': 'application/json'} : {}};
  const reply = await fetch(`/api/v1/${path}`, {method: method || (body ? 'POST' : 'GET'), headers, signal, body: said}).catch(error => { throw error.name === 'AbortError' && signal?.aborted ? error : new Lost('The server does not answer. Try again in a moment.'); });
  if (reply.ok) return reply;
  const answer = await reply.json().catch(() => ({}));
  if (reply.status >= 502) throw new Lost(answer.error || 'No answer from the server.');
  throw Object.assign(new Refused(reply.status === 404 ? 'The server no longer has this job. Make it again.' : answer.error || `The server answered ${reply.status}.`), {code: answer.code, backend: answer.backend, status: reply.status});
}
export async function models() {
  const kinds = Object.fromEntries(Object.entries(ROUTE).map(([kind, [workspace, path]]) => [workspace, [kind, path]]));
  const listed = (await (await studio('models', {open: true})).json()).models.filter(model => kinds[model.workspace]);
  return Promise.all(listed.map(async model => ({id: model.id, kind: kinds[model.workspace][0], name: model.name, state: model.state, missing: model.missing, setup: model.setup, rewrites: model.rewrite_modes || [], can: await (await studio(`${kinds[model.workspace][1]}/backends/${model.id}`, {open: true})).json()})));
}
// ---- Requests --------------------------------------------------------------------------------------------
const named = async (item, more = {}) => ({name: item.name, data: await b64(item.blob), ...more});
const MIB = 1024 * 1024, VOICE_BYTES = 32 * MIB;   // what the server takes as a voice sample
/** What one clip job may carry. A stand-in for the plan is always small. */
async function roomOf(wish, used) {
  if (wish.blank) return {each: Infinity, sound: Infinity};
  const can = await (await studio(`videos/backends/${wish.model}`, {open: true})).json(), all = can.max_media_megabytes * MIB, over = used.reduce((sum, {item}) => sum + item.blob.size, 0) > all;
  return {each: over ? all / used.length : all, sound: Math.min(can.max_audio_megabytes * MIB, over ? all / used.length : Infinity)};
}
async function videoMedia(wish, used, options) {
  const references = [], more = {}, last = (options.num_frames || 1) - 1, room = await roomOf(wish, used), long = (last + 1) / FPS;
  const still = async item => b64(await shrink(item.blob, room.each));
  const film = async (item, span) => ({...item, blob: !wish.blank && (span || item.blob.size > room.each) ? await trim(item.blob, span || [0, Infinity], room.each) : item.blob});
  const heard = async (item, from = 0) => from || item.blob.size > room.sound ? {...item, name: `${item.id || 'sound'}.wav`, blob: await cutSound(item.blob, [from, item.blob.size > room.sound ? from + long : undefined])} : item;   // no model listens past the end of its clip
  for (const {item, role, at, strength, sound, from, upto} of used) {
    if (['start', 'end', 'at'].includes(role)) references.push({kind: 'keyframe', name: item.name, image: await still(item), frame_index: role === 'start' ? 0 : role === 'end' ? last : Math.min(last, Math.round((at || 0) * FPS)), strength: strength ?? 1});
    else if (role === 'who') references.push({kind: 'picture', name: item.name, image: await still(item)});
    else if (role === 'guide') references.push({kind: 'video', with_sound: !!sound, ...await named(await film(item, upto && [0, upto]))});
    else if (role === 'sounds') references.push({kind: 'audio', ...await named(await heard(item))});
    else if (role === 'drive') more.audio = await named(await heard(item, Number(from) || 0), {role: 'drive'});
    else if (role === 'effect') more.clip = await named({...item, blob: wish.fitted || item.blob});
    else more.source = await named(wish.mode === 'extend' && !wish.blank ? {...item, blob: await tail(item.blob, room.each)} : await film(item, wish.part));
  }
  return {...more, ...references.length ? {references} : {}};
}
/** A voice sample, or the picked part of it. */
async function sampleOf(wish, {item}) {
  if (wish.blank) return b64(item.blob);
  return b64(await fitVoice(wish.part ? await cutSound(item.blob, wish.part) : item.blob, VOICE_BYTES));
}
const UNSUNG = 'Instrumental, no vocals.', SAYS_SO = /\binstrumental\b|\b(no|without) (any )?(vocals?|singing|voices?|lyrics)\b|純音樂|無人聲|沒有人聲|不要人聲/i;
/** Without lyrics nobody should sing. YuE2 is told so by the server; other models only get empty lyrics, and may sing anyway. */
export function unsung(style, model = '') {
  if (/^yue/.test(model) || SAYS_SO.test(style)) return style;
  return `${style.trim().replace(/[\s,;，、；]+$/, '').replace(/([^.!?。！？])$/, '$1.')} ${UNSUNG}`.trim();
}
/** The recording a song starts from. The server says how large it may be; a stand-in for the plan is always small. */
async function heardBy(wish, {item}) {
  if (wish.blank) return b64(item.blob);
  const {max_reference_bytes: limit} = await (await studio(`music/backends/${wish.model}`, {open: true})).json();
  return b64(await fitSound(item.blob, limit));
}
async function bodyOf(wish, used) {
  const {kind, options = {}} = wish, body = {kind: ROUTE[kind][0], backend: wish.model, mode: wish.mode, seed: wish.seed, ...options};
  if (kind === 'picture') {
    const pictures = await pictures64(used.map(({item}) => item.blob));
    Object.assign(body, {prompt: wish.text, count: 1});
    if (wish.mask) { pictures.push(wish.mask.split(',').pop()); Object.assign(body, {mask: true, prompt: markedPrompt(wish.marking, pictures.length)}); }
    return pictures.length ? {...body, references: pictures} : body;
  }
  if (kind === 'clip') return {...body, prompt: wish.text, ...await videoMedia(wish, used, options)};
  if (kind === 'voice') return {...body, ...'template' in body ? {} : {text: wish.text}, ...used.length ? {reference: {name: used[0].item.name, wav_base64: await sampleOf(wish, used[0])}} : {}};
  const lyrics = (wish.lyrics || '').trim();
  return {...body, style: lyrics || wish.mode === 'transcribe' ? wish.style || wish.text : unsung(wish.style || wish.text || '', wish.model), lyrics, instrumental: !lyrics, ...used.length ? {reference_audio: await heardBy(wish, used[0]), reference_name: used[0].item.name} : {}};
}
/** A call that cannot be private, such as the Prompt Assistant. `pictures` are read here, as base64. */
export async function studioOpen(path, body, signal) {
  if (!body) return (await studio(path, {open: true})).json();
  const {pictures, ...rest} = body;
  if (pictures?.length) rest.images = await pictures64(await Promise.all(pictures.map(async one => (await store.get('items', one.id)).blob)));
  return (await studio(path, {open: true, body: rest, signal})).json();
}
/** The model's own writer, as a private job. */
export async function rewrite(now, text, signal) {
  const pictures = now.action.kind === 'picture' ? await pictures64(await Promise.all(now.media.filter(one => one.item.kind === 'picture').map(async one => (await store.get('items', one.id)).blob))) : [];
  const taken = await (await studio('operations', {body: {kind: 'rewrite', workspace: ROUTE[now.action.kind][0], backend: now.model.id, mode: now.mode, prompt: text, ...pictures.length ? {references: pictures} : {}}})).json(), id = taken.id;
  try {
    for (;;) {
      if (signal.aborted) { await studio(`operations/${id}/cancel`, {body: {}}).catch(error => console.warn('Already over:', error.message)); throw new Stopped(); }
      const record = await (await studio(`operations/${id}`)).json();
      if (record.status === 'succeeded') return await (await studio(`operations/${id}/result`)).json();
      if (!['queued', 'running'].includes(record.status)) throw new Refused(record.error || 'This model has no writer of its own.');
      await wait(700);
    }
  } finally { await forget({operation: id}); }
}
// Blank stand-ins: the plan reads what kind of thing is attached and how long it is, and never the thing.
const blanks = new Map();
const blank = (key, build) => { if (!blanks.has(key)) blanks.set(key, build()); return blanks.get(key); };
async function standIn(item) {
  if (item.kind === 'picture') return blank('picture', async () => { const canvas = new OffscreenCanvas(64, 64), pen = canvas.getContext('2d'); pen.fillStyle = '#808080'; pen.fillRect(0, 0, 64, 64); return canvas.convertToBlob({type: 'image/png'}); });
  if (item.kind === 'clip') return blank(`clip ${Math.round(item.seconds * FPS)}`, () => nothing(Math.round(item.seconds * FPS)));
  const size = Math.round(item.seconds * 8000) * 2, view = new DataView(new ArrayBuffer(44 + size));
  [[0, 0x52494646], [8, 0x57415645], [12, 0x666d7420], [36, 0x64617461]].forEach(([at, word]) => view.setUint32(at, word));
  [[4, 36 + size], [16, 16], [24, 8000], [28, 16000], [40, size]].forEach(([at, value]) => view.setUint32(at, value, true));
  [[20, 1], [22, 1], [32, 2], [34, 16]].forEach(([at, value]) => view.setUint16(at, value, true));
  return new Blob([view], {type: 'audio/wav'});
}
// The estimate route cannot be private, so it gets the shape of the words and never the words.
const blur = text => text.replace(/\p{Script=Han}/gu, '字').replace(/[^\s字.,!?，。！？]/gu, 'a');
const WORDS = ['prompt', 'text', 'style', 'lyrics', 'negative', 'voice', 'plan_caption', 'ref_text'];
export async function plan(wish, used) {
  const lasts = ({item, role, upto}) => wish.part && !['guide', 'who', 'sounds'].includes(role) && item.kind !== 'picture' ? wish.part[1] - wish.part[0] : upto || item.seconds;   // as long as what will be sent
  used = used.map(one => ({...one, item: {...one.item, seconds: lasts(one)}}));
  const stand = wish.kind !== 'picture' ? await Promise.all(used.map(async one => ({...one, item: {...one.item, name: one.item.kind === 'picture' ? 'a.png' : one.item.kind === 'clip' ? 'a.mp4' : 'a.wav', blob: await standIn(one.item)}}))) : [];
  const body = await bodyOf({...wish, mask: null, seed: 1, blank: true}, stand);
  for (const name of WORDS) if (body[name]) body[name] = blur(body[name]);
  const source = stand.find(one => one.role === 'source');
  if (source) body.source_has_audio = !!source.item.sound;
  for (const name of ['kind', 'abc', 'template', 'template_values', 'template_locale', 'score_semitones', 'score_octaves']) delete body[name];
  if (wish.kind === 'picture' && used.length) body.reference_sizes = used.map(({item}) => [item.width, item.height]);
  try { const {estimate, reference_labels} = await (await studio(`${ROUTE[wish.kind][1]}/plan`, {open: true, body})).json(); return {seconds: estimate?.with_load_seconds || estimate?.total_seconds, labels: reference_labels}; }
  catch (error) { return used.length && wish.kind !== 'clip' || !(error instanceof Refused) ? {} : {refused: error.message}; }   // the plan never sees what is attached, so its refusal would be about another run
}
// ---- Running ----------------------------------------------------------------------------------------------
class Stopped extends Error {}
/** Hands a job in. A model whose files are not on the server yet is fetched first, and the job goes in after it. */
async function submit(body, save) {
  const send = async () => (await studio('operations', {body})).json();
  try { return await send(); }
  catch (error) {
    if (error.code !== 'model_not_ready') throw error;
    const ready = await prepare(error.backend, async news => { try { await save(news); return false; } catch (stop) { if (stop instanceof Stopped) return true; throw stop; } });
    if (!ready) throw new Stopped();
    return send();
  }
}
/** Gives the job to the server and returns its number there. When the answer is lost (a reload, a dropped line) it first asks
    whether the job arrived, so nothing is lost and nothing is made twice. */
async function handIn(mine, mark, build, save) {
  for (;;) {
    try {
      const there = mine.sent && (await (await studio('state')).json()).operations.find(one => one.client_id === mark);
      if (there) return there.id;
      const body = {...await build(), client_id: mark};
      mine.sent = true;
      await save({});
      const taken = await submit(body, save);
      return taken.id || taken.operation.id;
    } catch (error) {
      if (!lost(error)) throw error;
      await save({doing: 'Reconnecting to the server'});
      await wait(4000);
    }
  }
}
/** One Studio operation of a job. A step that finished is not run again after a reload. */
async function step(job, name, doing, build) {
  const steps = job.steps ??= {}, mine = steps[name] ??= {};
  const save = async more => {
    Object.assign(job, more);
    if (!await store.changeJob(job.id, 'working', () => job)) throw new Stopped();
  };
  if (mine.blob) return mine.blob;
  if (!mine.operation) {
    mine.operation = await handIn(mine, `${job.id}-${name}`, build, save);
    try { await save({doing: 'In line', size: '', operation: mine.operation}); }
    catch (error) { if (error instanceof Stopped) discard(job); throw error; }   // erased during submission
  }
  for (;;) {
    let record;
    try { record = await (await studio(`operations/${mine.operation}`)).json(); }
    catch (error) { if (error instanceof Refused) throw error; await save({doing: 'Reconnecting to the server'}); await wait(4000); continue; }   // the server still works on it
    if (record.lora_skips?.length) mine.notes = {loraSkips: record.lora_skips};   // sent with the finished job
    if (ENDED.includes(record.status)) tellPhone(`ended ${mine.operation} ${record.status}`);
    if (record.status === 'succeeded') break;
    if (['failed', 'cancelled', 'canceled', 'interrupted'].includes(record.status)) { throw record.status === 'failed' ? new Refused(record.error || 'The engine stopped.') : new Stopped(); }
    const running = record.status === 'running';
    if (record.memory_check) job.memory = record.memory_check;
    if (record.progress?.total) mine.moving = true;   // finishing work after the last step reports no steps either
    await save({doing: !running ? 'In line' : mine.moving ? doing : 'Getting the model ready', place: record.queue_position, progress: record.progress, ...running && !job.started ? {started: Date.now() / 1000} : {}});
    await wait(1500);
  }
  let made;
  while (!made) {   // it is finished over there, so a dropped line only means asking again
    try { made = await (await studio(`operations/${mine.operation}/result`)).blob(); }
    catch (error) { if (error instanceof Refused) throw error; await save({doing: 'Reconnecting to the server'}); await wait(4000); }
  }
  mine.blob = made.type.startsWith('video/') ? await label(made) : made;
  if (job.wish.kind === 'song') mine.notes = await notesOf(mine.operation, studio, job.wish.options?.abc);
  await save({});   // keep the server copy until the gallery transaction commits
  return mine.blob;
}
/** Take the job and its result off the server. It also expires there within the hour. */
const forget = mine => mine.operation ? studio(`operations/${mine.operation}`, {method: 'DELETE'}).catch(error => console.warn('The server keeps it for up to an hour:', error.message)) : null;
const gridOf = ([least, most, by]) => Array.from({length: Math.floor((most - least) / by) + 1}, (_, index) => least + index * by);
const DO = {
  async run(job, wish, used) {
    const found = await step(job, 'main', 'Making it', () => bodyOf(wish, used));
    if (wish.kind !== 'picture') return found;
    const first = JSON.parse(await found.text()).images[0];
    return bytes(typeof first === 'string' ? first : first.png_base64 || first.image || first.data, 'image/png');
  },
  async talk(job, wish, used) {
    const line = await step(job, 'line', 'Recording the line', () => ({kind: 'voice', backend: 'auk_flash', mode: 'design', text: wish.text, voice: wish.voice, seconds: 0, convert: 'off', seed: wish.seed}));
    const {seconds} = await read(line, 'voice'), length = gridOf(wish.lengths).find(count => count >= seconds * FPS + 6);
    if (!length) throw new Refused(`That is ${Math.round(seconds)} seconds of speech, longer than one clip. Split it in two.`);
    const media = [{...used[0], role: 'start'}, {item: {name: 'line.wav', blob: line}, role: 'drive'}];
    return step(job, 'main', 'Filming them', () => bodyOf({...wish, text: SPEAKING, options: {...wish.options, num_frames: length}}, media));
  },
  /** New action inside one part of a clip. The frames at both ends are the clip's own, so it joins up. */
  async redo(job, wish, used) {
    const clip = used[0].item, found = await cuts(clip.blob), edges = [0, ...found.cuts, found.frames];
    const [from, to] = wish.part.map(second => Math.round(second * FPS)), middle = (from + to) >> 1, at = edges.findIndex((edge, index) => edge <= middle && middle < edges[index + 1]);
    const [start, stop] = [edges[at], edges[at + 1]], first = Math.max(from, start), last = Math.min(to, stop - 1), land = last < stop - 1;   // at a cut nothing follows, so the action may end anywhere
    if (last - first < 6) throw new Refused('That part is too short. Pick at least a quarter of a second inside one shot.');
    const length = gridOf(wish.lengths).find(count => count > last - first);
    if (!length) throw new Refused('That part is longer than this model can make. Pick a shorter one.');
    const fresh = await step(job, 'main', 'Filming that part again', async () => {
      const ends = land ? [first, last] : [first], stills = await frames(clip.blob, ends);
      return {kind: 'video', backend: wish.model, mode: 'generate', seed: wish.seed, prompt: `One continuous shot, no cut. ${wish.text} Keep the same people, clothes, place, light and framing.`, ...wish.options, num_frames: length, include_audio: false,
        references: await Promise.all(stills.map(async (still, index) => ({kind: 'keyframe', name: `${index}.png`, image: await b64(still), frame_index: ends[index] - first, strength: 1})))};
    });
    return splice(clip.blob, fresh, first, land ? last : stop);
  },
  /** An effect runs at its own size and length when it has one, or else at the clip's, on the engine's grid. */
  async effect(job, wish, used) {
    const {item} = used.find(one => one.role === 'effect'), {fit} = wish, have = Math.round(item.seconds * FPS);
    if (fit.num_frames && have < fit.num_frames) throw new Refused(`This effect needs a clip of ${(fit.num_frames / FPS).toFixed(1)} seconds or longer. This one is ${item.seconds.toFixed(1)}.`);
    const scale = Math.min(1, (fit.doubles ? 960 : 1280) / Math.max(item.width, item.height)), grid = side => Math.max(256, Math.floor(item[side] * scale / 64) * 64);
    const size = fit.width ? item.width >= item.height ? [fit.width, fit.height] : [fit.height, fit.width] : [grid('width'), grid('height')], length = fit.num_frames || Math.min(361, Math.max(9, Math.floor((have - 1) / 8) * 8 + 1)), times = fit.doubles ? 2 : 1;
    return step(job, 'main', 'Making it', async () => bodyOf({...wish, fitted: await fitTo(item.blob, size, length), options: {...wish.options, width: size[0] * times, height: size[1] * times, num_frames: length, frame_rate: FPS}}, used));
  },
  trim: (job, wish, used) => trim(used[0].item.blob, wish.part),
  join: (job, wish, used) => join(used.map(({item}) => item.blob), [used[0].item.width, used[0].item.height]),
};
Object.assign(DO, songJobs({step, bodyOf, bytes, Refused}));
async function describe(blob, kind, more) {
  const type = END[blob.type] ? blob.type : TYPE[kind], id = more.id || newId();
  return {id, kind, at: Date.now() / 1000, made: true, project: 'Library', name: `${id}.${END[type]}`, stack: id, blob: blob.type === type ? blob : new Blob([blob], {type}), ...more, ...await read(blob, kind)};
}
export async function keep(blob, kind, more) {
  const row = await describe(blob, kind, more);
  await store.put('items', row);
  return row;
}
// If even the failure notice will not fit, leave the last checkpoint on disk and
// pause it in this tab. Reload can still resume from the same private operation.
const paused = new Map();
export function visibleJob({steps, ...job}) { return {...job, ...paused.get(job.id)}; }
export async function retry(id) {
  if (paused.delete(id)) return;
  await store.changeJob(id, 'failed', ({error, resumable, ...job}) => ({...job, state: 'working', doing: 'Saving it'}));
}
const stepsOf = job => Object.values(job.steps || {});
async function release(job) {
  await Promise.all(stepsOf(job).map(forget));
}
/** The library has already let this job go. A disconnected server cannot block Erase. */
export async function discard(job) {
  paused.delete(job.id);
  if (job.state === 'working' && job.operation) tellPhone(`ended ${job.operation} cancelled`);
  if (job.state === 'working' && job.operation) await studio(`operations/${job.operation}/cancel`, {body: {}}).catch(error => console.warn('Already over:', error.message));
  await release(job);
}
async function finish(job) {
  const {wish} = job;
  try {
    // A submitted operation needs no inputs to fetch its result. The user may have
    // removed them to make room. Redo still needs the original clip for the splice.
    const main = job.steps?.main, submitted = main?.operation || main?.blob;
    const action = submitted && ['talk', 'effect', 'art'].includes(wish.do) ? 'run' : wish.do || 'run';
    const inputs = submitted && ['run', 'compose', 'render', 'mash', 'retake'].includes(action) ? [] : wish.media || [];
    const rows = await Promise.all(inputs.map(async one => ({...one, item: await store.get('items', one.id)})));
    if (rows.some(one => !one.item)) throw new Error('Something this was made from has been removed.');
    const blob = await DO[action](job, wish, rows), {mask, ...recipe} = wish;
    const item = await describe(blob, wish.kind, {id: job.id, text: wish.text, recipe, stack: wish.batch || wish.takeOf || job.id, ...job.steps?.main?.notes, ...job.started && {took: Date.now() / 1000 - job.started}, ...job.memory && {memory: job.memory}});
    const completed = {id: job.id, at: job.at, state: 'done', wish: {kind: wish.kind}, item: item.id};
    if (await store.changeJob(job.id, 'working', () => completed, item)) await release(job);
  } catch (error) {
    if (error instanceof Stopped) {
      if (await store.changeJob(job.id, 'working', () => null)) await release(job);
      return;
    }
    console.error(error);
    const resumable = stepsOf(job).some(step => step.operation || step.blob) && !(error instanceof Refused);
    const notice = {state: 'failed', error: error.message, resumable};
    try {
      // Reuse the last durable checkpoint. If the blob itself did not fit, that
      // checkpoint has its operation ID and Retry fetches it without a new POST.
      const failed = saved => ({...(resumable ? saved : {id: job.id, at: job.at, wish}), ...notice});
      const before = await store.changeJob(job.id, 'working', failed);
      if (before && !resumable) await release(job);
    } catch (failure) {
      console.warn('The job is paused:', failure.message);
      paused.set(job.id, notice);
    }
  }
}
/** One tab does the work, whichever holds the lock. The others read the same job list. */
let working = false;
export function work(name = 'open-imagine-work') {
  alone(name, async () => {
    if (working) return;
    working = true;
    for (;;) {
      if (name !== 'open-imagine-work' && !store.forgetting()) { working = false; work(); return; }   // the list is shared with other tabs again
      const next = (await store.all('jobs')).filter(job => job.state === 'working' && !paused.has(job.id)).sort((a, b) => a.at - b.at)[0];
      if (next) await finish(next); else await wait(500);
    }
  });
}
export function ask(wish) { return askAll([wish]); }
export function askAll(wishes) {
  let at = Date.now();
  return store.enqueue(wishes.flatMap(({count = 1, ...wish}) => {
    const batch = count > 1 ? newId() : undefined, seed = wish.seed ?? crypto.getRandomValues(new Uint32Array(1))[0] >>> 1;
    return Array.from({length: count}, (_, index) => ({id: newId(), at: at++ / 1000, state: 'working', doing: 'In line', wish: {...wish, batch, seed: seed + index}}));
  }));
}
export async function stop(id, state = 'working') {
  const job = await store.changeJob(id, paused.has(id) ? 'working' : state, () => null);
  if (job) discard(job);
}
export {studio, bodyOf, gridOf, forget};
