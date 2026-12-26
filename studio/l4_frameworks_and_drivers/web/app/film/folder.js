// A production folder on this machine, through the browser. Paths are relative to the folder, with forward slashes.
export async function sha256(data) {
  const bytes = data instanceof Blob ? await data.arrayBuffer() : new TextEncoder().encode(data);
  return [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(byte => byte.toString(16).padStart(2, '0')).join('');
}
const parts = path => {
  const found = path.split('/').filter(Boolean);
  if (found.some(part => part === '..' || part === '.')) throw new Error(`${path} is outside the project.`);
  return found;
};
export class Folder {
  constructor(handle) { this.handle = handle; this.name = handle.name; }
  async home(path, create = false) {
    let at = this.handle;
    for (const part of parts(path)) at = await at.getDirectoryHandle(part, {create});
    return at;
  }
  /** The file, or null when it is not there. */
  async file(path) {
    const steps = parts(path), name = steps.pop();
    try { return await (await (await this.home(steps.join('/'))).getFileHandle(name)).getFile(); }
    catch (error) { if (['NotFoundError', 'TypeMismatchError'].includes(error.name)) return null; throw error; }
  }
  /** Someone can put a new file in place between finding it and reading it. Then the new one is read. */
  async text(path, turns = 5) {
    try { return await (await this.file(path))?.text(); }
    catch (error) { if (error.name !== 'NotReadableError' || !turns) throw error; await new Promise(resolve => setTimeout(resolve, 40)); return this.text(path, turns - 1); }
  }
  /** The browser writes to a side file and swaps it in on close, so a reader never sees half of it. */
  async write(path, data) {
    const steps = parts(path), name = steps.pop(), out = await (await (await this.home(steps.join('/'), true)).getFileHandle(name, {create: true})).createWritable();
    try { await out.write(data); await out.close(); } catch (error) { await out.abort().catch(() => {}); throw error; }
  }
  async names(path) {
    try { const found = []; for await (const [name, entry] of (await this.home(path)).entries()) found.push([name, entry.kind]); return found; }
    catch (error) { if (error.name === 'NotFoundError') return []; throw error; }
  }
  /** The next vNNN folder. A take is never written over. */
  async nextVersion(path, known = []) {
    const taken = [...(await this.names(path)).map(([name]) => name), ...known].map(name => /^v(\d{3,})$/.exec(name)?.[1]).filter(Boolean).map(Number), id = `v${String(Math.max(0, ...taken) + 1).padStart(3, '0')}`;
    await this.home(`${path}/${id}`, true);
    return id;
  }
}
// ---- The folder opened last, and the jobs in flight -------------------------------------------------
const opened = new Promise((resolve, reject) => {
  const request = indexedDB.open('open-imagine-editor', 1);
  request.onupgradeneeded = () => { request.result.createObjectStore('recent', {keyPath: 'name'}); request.result.createObjectStore('jobs', {keyPath: 'id'}); };
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});
export async function desk(store, mode, act) {
  const work = (await opened).transaction(store, mode), request = act(work.objectStore(store));
  return new Promise((resolve, reject) => { work.oncomplete = () => resolve(request.result); work.onerror = work.onabort = () => reject(work.error); });
}
