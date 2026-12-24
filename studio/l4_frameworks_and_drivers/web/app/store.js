// The library lives in this browser and nowhere else: results, uploads, words, thumbnails and the job list.
const opened = new Promise((resolve, reject) => {
  const request = indexedDB.open('open-imagine-library', 1);
  request.onupgradeneeded = () => { request.result.createObjectStore('items', {keyPath: 'id'}); request.result.createObjectStore('jobs', {keyPath: 'id'}); };
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});
async function run(store, mode, act) {
  const work = (await opened).transaction(store, mode), request = act(work.objectStore(store));
  return new Promise((resolve, reject) => {
    work.oncomplete = () => resolve(request.result);
    work.onerror = work.onabort = () => reject(work.error?.name === 'QuotaExceededError' ? new Error('This browser is out of room. Save and remove something, then try again.') : work.error || new Error('This browser refused to keep it.'));
  });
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
export const all = async store => { await filled; return memory ? [...memory[store].values()] : run(store, 'readonly', at => at.getAll()); };
export const get = async (store, id) => memory ? memory[store].get(id) : run(store, 'readonly', at => at.get(id));
export const put = async (store, row) => { if (memory) memory[store].set(row.id, row); else await run(store, 'readwrite', at => at.put(row)); };
export const drop = async (store, id) => { if (memory) memory[store].delete(id); else await run(store, 'readwrite', at => at.delete(id)); };
export const clear = async store => { if (memory) memory[store].clear(); else await run(store, 'readwrite', at => at.clear()); };
/** Moves what is here into this tab's memory and wipes the disk, or writes it back to the disk. */
export async function forget(on) {
  if (sample || refused || on === forgetting()) return;
  const rows = {};
  for (const store of STORES) rows[store] = await all(store);
  if (on) {
    memory = Object.fromEntries(STORES.map(store => [store, new Map(rows[store].map(row => [row.id, row]))]));
    localStorage.forget = 'yes';
    localStorage.removeItem('draft');
    document.documentElement.dataset.keep = 'no';
    for (const store of STORES) await run(store, 'readwrite', at => at.clear());
  } else {
    memory = null;
    localStorage.removeItem('forget');
    delete document.documentElement.dataset.keep;
    for (const store of STORES) for (const row of rows[store]) await put(store, row);
  }
  document.dispatchEvent(new Event('keeping-changed'));
}
