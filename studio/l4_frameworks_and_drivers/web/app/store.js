// The library lives in this browser and nowhere else: results, uploads, words, thumbnails and the job list.
const opened = new Promise((resolve, reject) => {
  const request = indexedDB.open('open-imagine-library', 1);
  request.onupgradeneeded = () => { request.result.createObjectStore('items', {keyPath: 'id'}); request.result.createObjectStore('jobs', {keyPath: 'id'}); };
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});
// Only a completed transaction may publish a result. A synchronous exception after the
// first request must roll that request back too, even when it came from a success callback.
async function transaction(stores, mode, start) {
  const db = await opened;
  return new Promise((resolve, reject) => {
    const work = db.transaction(stores, mode), at = name => work.objectStore(name);
    let result, failure;
    const guard = act => {
      try { act(); }
      catch (error) {
        failure = error;
        try { work.abort(); } catch { /* the request already aborted the transaction */ }
      }
    };
    const read = (request, then) => { request.onsuccess = () => guard(() => then(request.result)); };
    work.oncomplete = () => resolve(result);
    work.onabort = () => {
      const error = failure || work.error;
      reject(error?.name === 'QuotaExceededError' ? new Error('This browser is out of room. Save and remove something, then try again.') : error || new Error('This browser refused to keep it.'));
    };
    guard(() => start(at, read, value => { result = value; }));
  });
}
const run = (store, mode, act) => transaction(store, mode, (at, read, done) => read(act(at(store)), done));
// A move between disk and memory must finish before this tab can use either copy.
let tail = Promise.resolve();
function serial(act) {
  const turn = tail.then(act);
  tail = turn.catch(() => {});
  return turn;
}

// "Forget everything when I close this page": the same calls, answered from this tab's memory. Nothing reaches the disk.
const STORES = ['items', 'jobs'];
let memory = localStorage.forget ? Object.fromEntries(STORES.map(store => [store, new Map()])) : null;
const sample = Number(new URLSearchParams(location.search).get('full'));
if (sample) memory = Object.fromEntries(STORES.map(store => [store, new Map()]));   // your own library is not opened at all
const filled = sample ? import('./examples/full.js').then(async ({fill}) => { for (const row of await fill(Math.min(sample, 5000))) memory.items.set(row.id, row); }) : null;
/** A private window of Safari opens a database and then refuses every file in it. Finding out here costs one write that is taken back. */
const takesFiles = () => run('items', 'readwrite', at => { at.put({id: 'probe', blob: new Blob(['x'])}); return at.delete('probe'); }).then(() => true, error => { console.warn('This window keeps no files:', error.message); return false; });
const refused = !memory && !await takesFiles();
if (refused) memory = Object.fromEntries(STORES.map(store => [store, new Map()]));
export const cannotKeep = () => refused;
export const isSample = () => !!sample;
export const forgetting = () => !!memory;
if (memory) document.documentElement.dataset.keep = 'no';
// Return snapshots like IndexedDB. In particular a worker may still hold its copy after Stop or Erase.
export const all = store => serial(async () => { await filled; return memory ? structuredClone([...memory[store].values()]) : run(store, 'readonly', at => at.getAll()); });
export const get = (store, id) => serial(() => memory ? structuredClone(memory[store].get(id)) : run(store, 'readonly', at => at.get(id)));
export const put = (store, row) => serial(async () => { if (memory) memory[store].set(row.id, structuredClone(row)); else await run(store, 'readwrite', at => at.put(row)); });
export const drop = (store, id) => serial(async () => { if (memory) memory[store].delete(id); else await run(store, 'readwrite', at => at.delete(id)); });
export const clear = store => serial(async () => { if (memory) memory[store].clear(); else await run(store, 'readwrite', at => at.clear()); });

export const enqueue = jobs => serial(async () => {
  if (memory) { for (const job of structuredClone(jobs)) memory.jobs.set(job.id, job); }
  else await transaction('jobs', 'readwrite', at => { for (const job of jobs) at('jobs').put(job); });
});

/** Check the job in the very transaction that updates it. If another tab stopped or erased
    it, a late result must never put it back. The gallery and its completion notice move together. */
export function changeJob(id, expected, change, item) {
  return serial(() => {
    const current = job => job?.state === expected;
    const song = item?.recipe?.do === 'art' && item.recipe.song;
    if (memory) {
      const before = memory.jobs.get(id);
      if (!current(before)) return;
      const after = structuredClone(change(before));
      if (item) memory.items.set(id, structuredClone(item));
      if (song && memory.items.has(song)) memory.items.get(song).art = id;
      if (after) memory.jobs.set(id, after); else memory.jobs.delete(id);
      return before;
    }
    return transaction(item ? STORES : 'jobs', 'readwrite', (at, read, done) => {
      const jobs = at('jobs');
      read(jobs.get(id), before => {
        if (!current(before)) return;
        const after = change(before);
        if (item) at('items').put(item);
        if (song) read(at('items').get(song), row => { if (row) at('items').put({...row, art: id}); });
        if (after) jobs.put(after); else jobs.delete(id);
        done(before);
      });
    });
  });
}

// Read and remove in one transaction, including the job list needed for cancellation.
function emptyDisk(moving) {
  return transaction(STORES, 'readwrite', (at, read, done) => {
    const rows = {};
    for (const store of STORES) {
      if (moving || store === 'jobs') read(at(store).getAll(), list => { rows[store] = list; });
      at(store).clear();
    }
    done(rows);
  });
}
export const erase = () => serial(async () => {
  await filled;
  if (!memory) return (await emptyDisk(false)).jobs;
  const jobs = [...memory.jobs.values()];
  for (const store of STORES) memory[store].clear();
  return jobs;
});

/** Keep the old copy and preference until both stores are committed. */
export const forget = on => serial(async () => {
  if (sample || refused || on === forgetting()) return;
  if (on) {
    const rows = await emptyDisk(true);
    memory = Object.fromEntries(STORES.map(store => [store, new Map(rows[store].map(row => [row.id, row]))]));
    document.documentElement.dataset.keep = 'no';
    localStorage.removeItem('draft');
    localStorage.forget = 'yes';
  } else {
    await transaction(STORES, 'readwrite', at => {
      for (const store of STORES) for (const row of memory[store].values()) at(store).put(row);
    });
    localStorage.removeItem('forget');
    memory = null;
    delete document.documentElement.dataset.keep;
  }
  document.dispatchEvent(new Event('keeping-changed'));
});
