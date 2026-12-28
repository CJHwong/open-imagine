// Answers the page's questions from this browser.
import {ask, askAll, discard, keep, models, plan, retry, stop, visibleJob, work, newId} from './make.js';
import {strip} from './media.js';
import {prepare} from './import.js';
import {SHEET} from './score.js';
import {waveStrip} from './sound.js';
import * as store from './store.js';

const MUSIC = 60;   // seconds
/** Until 2026-12-24 every sound that came as a file was kept as a voice. The music behind an earlier cover, or a long file, is a song, unless a person sorted it or spoke it here. */
const isMusic = row => row.kind === 'voice' && !row.sorted && !row.recipe && (row.id.startsWith('earlier-source-') || row.seconds > MUSIC && !/^Recording \d/.test(row.text || ''));
const KINDS = ['picture', 'clip', 'voice', 'song'];
const rows = new Map(), links = new Map();
function link(id, name, blob) {   // one address per file, made when first shown
  const key = `${id}:${name}`;
  if (!links.has(key)) links.set(key, URL.createObjectURL(blob));
  return links.get(key);
}
const KIND = {'image/png': 'picture', 'image/jpeg': 'picture', 'image/webp': 'picture', 'video/mp4': 'clip', 'audio/wav': 'voice', 'audio/x-wav': 'voice'};
export const src = (route, item) => link(item.id, route, rows.get(item.id)[route === 'thumb' ? 'thumb' : 'blob']);
export const peaks = item => rows.get(item.id).peaks;
export async function stripOf(item) { const row = rows.get(item.id); row.strip ??= await (row.peaks ? waveStrip(row.peaks) : strip(row.blob)); return link(item.id, 'strip', row.strip); }
export const local = {
  async library() {
    const found = await store.all('items');   // read first: a redraw in between still finds every row
    rows.clear();
    for (const row of found) if (!row.removed) rows.set(row.id, row);
    return [...rows.values()].sort((a, b) => b.at - a.at).map(({blob, thumb, peaks: _, ...facts}) => facts);
  },
  jobs: async () => (await store.all('jobs')).filter(job => job.state !== 'cancelled').sort((a, b) => b.at - a.at).map(visibleJob),
  models, ask, askAll, retry, stop,
  plan: wish => plan(wish, (wish.media || []).map(one => ({...one, item: rows.get(one.id)}))),
  dismiss: id => stop(id, 'failed'),
  /** `making` is what the box is set to make. Without that hint a long sound is taken for music, and the person can say otherwise. */
  async upload(given, making) {
    const file = await prepare(given);
    if (!file) return null;   // they chose Cancel
    if (file.type === SHEET) {
      const score = await file.text(), title = /^T:\s*(.+)$/m.exec(score)?.[1].trim() || file.name.replace(/\.\w+$/, '');
      return (await keep(file, 'song', {text: title, title, score, recipe: null})).id;
    }
    const kind = KIND[file.type];
    if (!kind) throw new Error('Use a picture (PNG, JPEG, WebP), a clip (MP4) or a sound (WAV).');
    const row = await keep(file, kind, {text: file.name.replace(/\.\w+$/, ''), recipe: null});
    if (kind === 'voice' && (making === 'song' || making === 'voice')) await store.put('items', {...row, kind: making, sorted: true});
    else if (isMusic(row)) await store.put('items', {...row, kind: 'song'});
    return row.id;
  },
  async remove(id, removed) { const row = await store.get('items', id); await store.put('items', {...row, removed}); },
  async edit(id, facts) { await store.put('items', {...await store.get('items', id), ...facts}); },
  file: async id => { const row = rows.get(id); return {blob: row.blob, name: row.name}; },
  /** The two files that stand for one item in a backup. */
  async backup(id) { const {blob, thumb, strip: _, ...facts} = await store.get('items', id); return [[facts.name, blob], [`${facts.name}.json`, new Blob([JSON.stringify(facts)], {type: 'application/json'})]]; },
  async restore(facts, blob) {
    if (!facts.id || !KINDS.includes(facts.kind)) throw new Error('Not an item of this page.');
    if (await store.get('items', facts.id)) return 0;
    const type = {png: 'image/png', jpg: 'image/jpeg', webp: 'image/webp', mp4: 'video/mp4', wav: 'audio/wav', abc: SHEET}[facts.name.split('.').pop()] || blob.type;
    const row = await keep(new Blob([blob], {type}), facts.kind, facts);
    if (isMusic(row)) await store.put('items', {...row, kind: 'song'});
    return 1;
  },
  async size() { return [...rows.values()].reduce((sum, row) => sum + row.blob.size, 0); },
  async saveAll() {
    const folder = await showDirectoryPicker({mode: 'readwrite'});
    for (const row of rows.values()) {
      const {blob, thumb, peaks: _, strip: __, ...facts} = row;
      for (const [name, data] of [[row.name, blob], [`${row.name}.json`, JSON.stringify(facts, null, 1)]]) { const out = await (await folder.getFileHandle(name, {create: true})).createWritable(); await out.write(data); await out.close(); }
    }
    return rows.size;
  },
  async clear() {
    const jobs = await store.erase();
    for (const job of jobs) discard(job);
    rows.clear();
    for (const url of links.values()) URL.revokeObjectURL(url);
    links.clear();
  },
};
for (const row of await store.all('items')) if (isMusic(row)) await store.put('items', {...row, kind: 'song'});
// What was removed last time is erased now, once its Undo is long gone.
for (const row of await store.all('items')) if (row.removed) await store.drop('items', row.id);
for (const job of await store.all('jobs')) if (job.state === 'done' || job.state === 'cancelled') await store.drop('jobs', job.id);
navigator.storage?.persist?.();
work();
// A tab that forgets has its own job list, so it does its own work.
const workAlone = () => { if (store.forgetting()) work(`open-imagine-${newId()}`); };
document.addEventListener('keeping-changed', workAlone);
workAlone();
