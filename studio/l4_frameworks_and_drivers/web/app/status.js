// What the server is doing, told outside the wall: the tab's title, the screen lock, spoken progress, other people's work,
// a model's first download, and saving inside the phone app.
import {byHand, state, toast} from './base.js';
import {tr} from './i18n.js';

const wait = time => new Promise(resolve => setTimeout(resolve, time));
async function json(path, body) {
  const reply = await fetch(`/api/v1/${path}`, body === undefined ? {cache: 'no-store'} : {method: 'POST', ...body && {headers: {'content-type': 'application/json'}, body: JSON.stringify(body)}});   // null posts nothing: an unread body spoils the next request on the line
  const said = reply.status === 204 ? {} : await reply.json().catch(() => ({}));
  if (reply.ok) return said;
  throw Object.assign(new Error(said.error || `The server answered ${reply.status}.`), {status: reply.status});
}
export {json as studioJson};

// ---- A model's first download -----------------------------------------------------------------------------
const WORKSPACE = {picture: 'image', clip: 'video', voice: 'voice', song: 'music'};
const STAGE = {rewriter: 'Loading the prompt rewriter', starting: 'Getting ready to download', engine: 'Downloading the model'};
const size = bytes => !bytes ? '' : bytes < 1e9 ? `${Math.max(1, Math.round(bytes / 1e6))} MB` : `${(bytes / 1e9).toFixed(1)} GB`;
/** Whether a job waits for its model's files. The server runs that download as a job of its own, and it is ours. */
export const fetching = job => Object.values(STAGE).includes(job.doing);
/** Fetch a model's files. `tell` hears each step and answers true once the person pressed Stop. It returns true when the model is ready. */
export async function prepare(backend, tell, own) {
  const model = (await json('models')).models.find(one => one.id === backend);
  if (!model) throw new Error('This server does not offer that model.');
  if (model.state === 'ready') return true;
  if (byHand(model)) throw new Error('This model has to be installed on the server by hand. Choose another one for now.');
  const operation = model.operation || (await json('operations', {kind: 'prepare', workspace: model.workspace, backend})).id;
  if (!model.operation) localStorage.download = operation;   // so Stop still ends it after a reload
  const shared = !own && (localStorage.setup || '').includes(`"${backend}"`);   // chosen in the setup too: a job only waits for it, and stopping the job leaves it alone
  const mine = !shared && localStorage.download === operation;   // somebody else's download is followed, never stopped
  for (;;) {
    let record, bytes = 0;
    try { record = await json(`operations/${operation}`); bytes = (await json('models')).models.find(one => one.id === backend)?.bytes; }
    catch (error) { if (error.status === 404) throw new Error('The download stopped when the server restarted. Make it again to go on.'); await tell({doing: 'Reconnecting to the server'}); await wait(4000); continue; }
    if (record.status === 'succeeded') { document.dispatchEvent(new Event('models-changed')); return true; }
    if (record.status === 'cancelled') throw new Error('The download was stopped. Make it again to go on from there.');
    if (record.status === 'failed') throw new Error(record.error || 'The download failed.');
    const queued = record.status === 'queued', stopped = await tell({doing: shared ? 'Starts when its model is here' : queued ? 'In line' : STAGE[record.progress?.stage] || 'Downloading the model', place: record.queue_position, name: model.name, size: size(bytes)});
    if (stopped) { if (mine) await json(`operations/${operation}/cancel`, {}).catch(error => console.warn('Already over:', error.message)); document.dispatchEvent(new Event('models-changed')); return false; }
    await wait(1500);
  }
}

// ---- One view of the queue ------------------------------------------------------------------------------------
/** What a waiting tile says. Only a run that has the machine is getting a model ready. */
export function waitingWords(job) {
  if (job.doing === 'In line') return job.place ? `Number ${job.place} in line` : 'In line';
  return job.size && job.doing === STAGE.engine ? `Downloading ${job.name}, ${job.size} so far` : job.doing;
}
/** The heading over the jobs that have not started, first one first. */
export function lineWords(jobs) {
  if (jobs.length === 1) return waitingWords(jobs[0]);
  return jobs[0].place > 1 ? `${jobs.length} waiting, the first is number ${jobs[0].place} in line` : `${jobs.length} waiting`;
}
const MADE = {image: 'picture', video: 'clip', voice: 'voice', music: 'song'};
/** Work that did not come from here. Only its kind and how far it is are kept: what it says is not this person's to read. */
function seeOther(work) { const was = state.other; state.other = work ? {...work, ...was?.id === work.id && {asked: was.asked, stopping: was.stopping}} : null; document.dispatchEvent(new Event('other-work')); }
/** One GPU serves everybody, so anyone at a page may stop what holds it. A private run has no name here, and the server stops it without one. */
async function stopOther(id) {
  if (state.other?.id !== id || mineRunning) return;   // it ended, and what runs now may be yours
  if (id) await json(`operations/${encodeURIComponent(id)}/cancel`, null);
  else {
    const reply = await fetch('/hidden/cancel', {method: 'POST'});
    if (!reply.ok && reply.status !== 409) throw new Error(`The server answered ${reply.status}.`);   // 409: it ended just before
  }
  clearTimeout(nextLook);
  await look();
}
/** The first press asks, because the work may be another person's. Both answers fade: private runs look alike, and the next one was not asked about. */
export function stopButton() {
  const id = state.other.id, asked = () => state.other?.asked > Date.now(), words = () => state.other?.stopping > Date.now() ? 'Stopping' : asked() ? 'Stop it for everyone?' : 'Stop';
  const button = Object.assign(document.createElement('button'), {type: 'button', className: 'ghost stop-other', textContent: words(), async onclick() {
    if (!asked()) { if (state.other) state.other.asked = Date.now() + 6000; button.textContent = words(); setTimeout(() => { button.textContent = words(); }, 6100); return; }
    button.disabled = true;
    state.other.stopping = Date.now() + 20000;
    button.textContent = words();
    try { await stopOther(id); } catch (error) { if (state.other) state.other.stopping = 0; button.disabled = false; toast(error.message); }
  }});
  button.disabled = state.other.stopping > Date.now();
  return button;
}
let nextLook = 0, started = false, mineRunning = false, busyElsewhere = '';
async function look() {
  if (document.visibilityState === 'visible') try {
    const {busy, queue, active} = await json('state');
    if (started && !state.models.length) document.dispatchEvent(new Event('models-changed'));   // the server was away when the page opened
    started = true;
    busyElsewhere = !busy || mineRunning || state.writing || state.fetching ? '' : 'Another job is running';   // who sent it is not known: it may be this person's other page
    if (busyElsewhere && queue?.queued) busyElsewhere += `, ${queue.queued} waiting`;
    seeOther(busyElsewhere && {kind: MADE[active?.kind] || '', id: active?.id || '', started: active?.started_at, step: active?.progress?.step, total: active?.progress?.total, stage: active?.progress?.phase, download: active?.kind === 'prepare', queued: queue?.queued || 0});
  } catch { busyElsewhere = 'The server does not answer'; seeOther(null); }
  note();
  clearTimeout(nextLook);
  nextLook = setTimeout(look, busyElsewhere || mineRunning ? 3000 : matchMedia('(pointer: coarse)').matches ? 15000 : 5000);   // the answer is large, so an idle phone asks seldom
}
function note() { const box = document.getElementById('studio-note'); if (box && box.dataset.said !== busyElsewhere) { box.dataset.said = busyElsewhere; box.replaceChildren(busyElsewhere, ...state.other ? [stopButton()] : []); box.title = busyElsewhere; } if (box) box.toggleAttribute('data-other', !!state.other); }

// ---- The screen stays on while something is being made ----------------------------------------------------------
let wanted = false, lock = null, asking = false;
async function awake() {
  if (!wanted || document.visibilityState !== 'visible') { const old = lock; lock = null; await old?.release().catch(() => {}); return; }
  if (lock || asking || !navigator.wakeLock) return;
  asking = true;
  try { lock = await navigator.wakeLock.request('screen'); lock.addEventListener('release', () => { lock = null; }, {once: true}); }
  catch (error) { console.info('The screen may sleep:', error.message); }   // a battery saver may refuse
  asking = false;
  if (!wanted) awake();
}
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') { clearTimeout(nextLook); look(); } awake(); if (document.visibilityState === 'visible' && finished) { finished = 0; title([]); } });

// ---- The title and the spoken progress -----------------------------------------------------------------------------
const NAME = 'Open Imagine';
const KIND = {picture: 'picture', clip: 'clip', voice: 'voice', song: 'song'};
let finished = 0, known = new Map(), quarter = new Map();
const share = job => job.progress?.total > 0 ? job.progress.step / job.progress.total : job.started && job.wish.about ? Math.min(.96, (Date.now() / 1000 - job.started) / job.wish.about) : null;
function title(working) {
  const running = working.find(job => job.started), part = running && share(running);
  document.title = running ? `${part ? `(${Math.round(part * 100)}%)` : `(${tr('Making')})`} ${NAME}` : working.length ? `(${tr('In line')}) ${NAME}` : finished ? `(${tr('Done')}) ${NAME}` : NAME;
}
function say(text) { const box = document.getElementById('live'); if (box) box.textContent = tr(text); }
/** Called with this browser's jobs at every look. */
export function tell(jobs) {
  const working = jobs.filter(job => job.state === 'working').sort((a, b) => a.at - b.at);
  for (const job of jobs) {
    const before = known.get(job.id), kind = KIND[job.wish.kind] || 'result', part = job.state === 'working' && share(job);
    if (before === 'working' && job.state === 'done') { say(`Your ${kind} is ready.`); if (document.visibilityState !== 'visible') finished++; }
    if (before === 'working' && job.state === 'failed') say(`Your ${kind} did not work.`);
    if (part) { const now = Math.floor(part * 4); if (now > (quarter.get(job.id) || 0)) { quarter.set(job.id, now); say(`Your ${kind} is ${now * 25} percent done.`); } }
    known.set(job.id, job.state);
  }
  wanted = working.length > 0;
  mineRunning = working.some(job => job.started || fetching(job));
  awake();
  title(working);
  if (mineRunning && busyElsewhere) { busyElsewhere = ''; seeOther(null); note(); }
}

// ---- Saving inside the phone app, which cannot fetch a page's own file address ----------------------------------------
/** share: the app opens Android's list of apps instead of keeping the file in the downloads. */
export async function handOver(blob, name, share = false) {
  const id = crypto.randomUUID?.() || `${Date.now()}${Math.random()}`, bytes = new Uint8Array(await blob.arrayBuffer()), post = part => window.StudioBridge.postMessage(JSON.stringify({id, ...part})), STEP = 512 * 1024;
  post({kind: 'begin', name, share, bytes: bytes.length, mime: blob.type || 'application/octet-stream'});
  for (let from = 0; from < bytes.length; from += STEP) {
    let text = '';
    const part = bytes.subarray(from, from + STEP);
    for (let at = 0; at < part.length; at += 0x8000) text += String.fromCharCode(...part.subarray(at, at + 0x8000));
    post({kind: 'chunk', data: btoa(text)});
  }
  post({kind: 'end'});
}
const handOverLink = async link => handOver(await (await fetch(link.href)).blob(), link.download);
const handed = link => window.StudioBridge && link?.download && /^(blob|data):/.test(link.href);
addEventListener('click', event => { const link = event.target.closest?.('a[download]'); if (handed(link)) { event.preventDefault(); handOverLink(link).catch(error => console.error('Not saved:', error)); } }, true);
const press = HTMLAnchorElement.prototype.click;
HTMLAnchorElement.prototype.click = function () { if (!this.isConnected && handed(this)) handOverLink(this).catch(error => console.error('Not saved:', error)); else press.call(this); };

// ---- Arrow keys in the pop-up menu -----------------------------------------------------------------------------------
const menu = document.getElementById('menu');
const choices = () => [...menu.querySelectorAll('.models button:enabled, [role=menuitem]:enabled')];
menu?.addEventListener('toggle', event => { if (event.newState === 'open') (choices().find(one => one.getAttribute('aria-selected') === 'true') || choices()[0])?.focus(); });
menu?.addEventListener('keydown', event => {
  const list = choices(), at = list.indexOf(document.activeElement), to = {ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: list.length - 1}[event.key];
  if (to === undefined || at < 0) return;
  event.preventDefault();
  list[(to + list.length) % list.length].focus();
});
/** The page starts this once all its parts exist: a quick answer would otherwise find some of them missing. */
export const watch = look;
