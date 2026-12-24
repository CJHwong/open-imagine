// Works kept by the earlier page of this Studio, as rows of this library. It reads the four databases that page keeps in this browser
// (served from the same address), or the backup file it saves. Bringing over only reads. `eraseEarlier` is the one thing here that takes something away.
import {alone} from './alone.js';
import {keep} from './make.js';
import {SHEET} from './score.js';
import * as store from './store.js';

const DOES = {
  image: {generate: 'picture', edit: 'change'},
  video: {generate: 'clip', extend: 'extend', edit: 'change-clip', video_to_audio: 'soundtrack'},
  voice: {design: 'voice', generate: 'voice', clone: 'clone', edit: 'fix-voice'},
  music: {generate: 'song', plan: 'song', cover: 'cover', transcribe: 'transcribe'},
};
const idOf = (workspace, id) => `earlier-${workspace}-${String(id).replace(/[^\w-]/g, '_')}`;
const some = facts => Object.fromEntries(Object.entries(facts).filter(([, value]) => value !== undefined && value !== null && value !== ''));
const recipeOf = (workspace, kind, mode, facts) => some({action: DOES[workspace][mode] || kind, kind, ...facts});
const NAMELESS = new Set(['Untitled', '未命名']);
// Words, sound and files travel on their own, so they are not settings.
const APART = new Set(['style', 'lyrics', 'mode', 'backend', 'kind', 'seed', 'reference', 'reference_name', 'client_id', 'abc']);

/** Each takes a record of the earlier page with its files, and gives [blob, kind, facts] for each work in it. */
const TURN = {
  image(record, {png}) {
    const text = record.prompt || record.typed || '';
    return [[png, 'picture', {text, took: record.elapsed, recipe: recipeOf('image', 'picture', record.mode, {text, model: record.backendId || record.backend, seed: record.seed,
      options: some({width: record.width, height: record.height}), settings: some({steps: record.steps, negative: record.negative})})}]];
  },
  video(record, {mp4}) {
    const made = record.metadata || {}, text = made.prompt || record.name || '';
    return [[mp4, 'clip', {text, took: made.elapsedSeconds, recipe: recipeOf('video', 'clip', made.mode, {text, model: made.backend || made.modelName, seed: made.seed,
      options: some({width: made.width, height: made.height, num_frames: made.numFrames, frame_rate: made.frameRate})})}]];
  },
  voice(record, {audio}) {
    const text = record.segmentText || '';
    return [[audio, 'voice', {text, took: record.elapsed, recipe: recipeOf('voice', 'voice', record.mode, {text, model: record.backend || record.model, seed: record.seed, settings: some({voice: record.voice})})}]];
  },
  music(record, {audio, cover, source}) {
    const asked = record.settings || {}, score = record.score || '', id = idOf('music', record.id), title = NAMELESS.has(record.title) ? '' : record.title, rows = [];
    const settings = Object.fromEntries(Object.entries(asked).filter(([name, value]) => !APART.has(name) && ['string', 'number', 'boolean'].includes(typeof value)));
    if (cover) rows.push([cover, 'picture', {id: `${id}-cover`, text: title || asked.style || ''}]);
    if (source) rows.push([source, 'song', {id: idOf('source', record.sourceId), text: asked.reference_name || 'Recording'}]);
    const blob = audio || score && new Blob([score], {type: SHEET});
    if (blob) rows.push([blob, 'song', {...some({title, score, session: record.session_id, plan: record.plan}), text: asked.style || title || '', took: record.generationSeconds, ...cover && {art: `${id}-cover`},
      recipe: recipeOf('music', 'song', asked.mode, {text: asked.style, lyrics: asked.lyrics, model: asked.backend, seed: record.seed ?? asked.seed, settings, ...source && {media: [{id: idOf('source', record.sourceId)}]}})}]);
    return rows;
  },
};
const AS = {png: 'image/png', mp4: 'video/mp4', audio: 'audio/wav', source: 'audio/wav', cover: 'image/png'};
/** Puts one work of the earlier page in this library. False when it was here already. */
async function bring({workspace, id, at, record, media}) {
  const known = idOf(workspace, id);
  if (await store.get('items', known)) return false;
  const files = Object.fromEntries(media.filter(one => one.blob instanceof Blob).map(({role, blob}) => [role, blob.type ? blob : new Blob([blob], {type: AS[role]})]));
  const rows = TURN[workspace](record, files);
  if (!rows.length || rows.some(([blob]) => !blob)) throw new Error('Its file is missing.');
  for (const [blob, kind, facts] of rows) {
    const row = {id: known, stack: known, ...facts};
    if (row.id !== known) { if (await store.get('items', row.id)) continue; row.stack = row.id; }
    await keep(blob, kind, {...row, at: (at || Date.now()) / 1000, ...record.starred && row.id === known && {starred: true}});
  }
  return true;
}

// ---- The backup file of the earlier page ----
export const isEarlier = files => files.has('gallery.json');
export async function fromBackup(files, tell = () => {}) {
  const fileOf = ({file, mime, role}) => { const blob = files.get(file) || files.get(file.split('/').pop()); return blob && new Blob([blob], {type: mime || AS[role]}); };
  const found = JSON.parse(await files.get('gallery.json').text());
  if (found.format !== 'studio-gallery' || !Array.isArray(found.items)) throw new Error('That is not a backup from this page. Pick the ZIP file, or every file in the folder.');
  const items = found.items.filter(item => TURN[item.workspace]);
  let added = 0, bad = 0;
  for (const [index, item] of items.entries()) {
    tell(index + 1, items.length);
    try { added += await bring({...item, media: item.media.map(one => ({role: one.role, blob: fileOf(one)}))}); }
    catch (error) { bad++; console.error('Not brought over:', item.id, error); }
  }
  return {added, bad, all: items.length};
}

// ---- The databases of the earlier page, in this browser ----
/** Opens one that is there, at the version it has, so nothing in it is ever changed. */
const open = name => new Promise((good, bad) => {
  const request = indexedDB.open(name);
  let none = false;
  request.onupgradeneeded = () => { none = true; request.transaction.abort(); };   // it was not there: leave no empty one behind
  request.onsuccess = () => { request.result.onversionchange = () => request.result.close(); good(request.result); };
  request.onerror = () => none ? good(null) : bad(request.error);
});
const ask = request => new Promise((good, bad) => { request.onsuccess = () => good(request.result); request.onerror = () => bad(request.error); });
const read = (db, name) => db.transaction(name, 'readonly').objectStore(name);
const plain = (name, storeName, workspace, take) => ({name, workspace, async list(db) {
  if (!db.objectStoreNames.contains(storeName)) return [];
  return (await ask(read(db, storeName).getAllKeys())).map(id => ({id, load: async () => take(await ask(read(db, storeName).get(id)), db)}));
}});
const SHELVES = [
  plain('studio', 'images', 'image', ({png, before: _, ...record}) => ({at: record.at, record, media: [{role: 'png', blob: png}]})),
  plain('studio-video-gallery', 'clips', 'video', ({mp4, thumbnail: _, ...record}) => ({at: record.createdAt, record, media: [{role: 'mp4', blob: mp4}]})),
  plain('studio-music', 'songs', 'music', async ({blob, coverBlob, ...record}, db) => {
    const source = record.sourceId && db.objectStoreNames.contains('sources') ? await ask(read(db, 'sources').get(record.sourceId)) : null;
    return {at: record.createdAt, record, media: [{role: 'audio', blob}, {role: 'cover', blob: coverBlob}, {role: 'source', blob: source?.blob}]};
  }),
  {name: 'studio-voice', workspace: 'voice', async list(db) {
    if (!db.objectStoreNames.contains('state')) return [];
    const project = await ask(read(db, 'state').get('project'));
    return (project?.segments || []).flatMap(segment => (segment.takes || []).map(take => ({id: take.id, load: async () => ({at: take.createdAt, record: {...take, segmentText: segment.text || ''}, media: [{role: 'audio', blob: take.blob || await ask(read(db, 'media').get(take.id))}]})})));
  }},
];
const DRAFTS = 'studio-drafts';
/** Runs `act` on each database the earlier page left here. */
async function each(names, act) {
  for (const name of names) {
    const db = await open(name);
    if (!db) continue;
    try { await act(db); } finally { db.close(); }
  }
}
/** Whether the earlier page still keeps works in this browser. */
export async function hasEarlier() {
  let found = false;
  for (const shelf of SHELVES) await each([shelf.name], async db => { found ||= (await shelf.list(db)).length > 0; });
  return found;
}
/** Empties what the earlier page keeps: works, projects and drafts. The databases stay, since that page may be open in another tab and would block their removal. */
export async function eraseEarlier() {
  await each([...SHELVES.map(shelf => shelf.name), DRAFTS], db => new Promise((good, bad) => {
    const names = [...db.objectStoreNames];
    if (!names.length) { good(); return; }
    const work = db.transaction(names, 'readwrite');
    work.oncomplete = good;
    work.onerror = work.onabort = () => bad(work.error || new Error('The old page\'s works could not be erased.'));
    for (const name of names) work.objectStore(name).clear();
  }));
  for (const key of Object.keys(sessionStorage)) if (key.startsWith('studio-switch-carry:')) sessionStorage.removeItem(key);   // words on their way from one model to another
}
// What was brought once stays noted, so a work removed here does not come back.
const noted = () => new Set(JSON.parse(localStorage.brought || '[]'));
const note = done => { localStorage.brought = JSON.stringify([...done]); };
/** Brings over what is new in the earlier page. tell(done, all) says how far it is. Gives how many came. */
export function fromBrowser(tell = () => {}) {
  if (store.forgetting() || store.isSample()) return Promise.resolve(0);
  return alone('open-imagine-earlier', async () => {
    const done = noted(), waiting = [], open_ = [];
    for (const shelf of SHELVES) {
      const db = await open(shelf.name);
      if (!db) continue;
      open_.push(db);
      for (const one of await shelf.list(db)) if (!done.has(idOf(shelf.workspace, one.id))) waiting.push({...one, workspace: shelf.workspace});
    }
    let added = 0;
    try {
      for (const [index, one] of waiting.entries()) {
        tell(index, waiting.length, added);
        try { added += await bring({...one, ...await one.load()}); }
        catch (error) { if (/out of room/.test(error.message)) throw error; console.error('Not brought over:', one.id, error); continue; }
        done.add(idOf(one.workspace, one.id));
        note(done);
      }
    } finally { open_.forEach(db => db.close()); }
    return added;
  });
}
