import {uuid} from './uuid.js';
import {loadDraft, saveDraft, clearDrafts} from './drafts-store.js';
import {t} from './i18n.js';
import {stashCarry, takeCarry, dropCarry, carryFits, noteCarryFailure, sweepCarries} from './switch-carry.js';

export {loadDraft, saveDraft, clearDrafts};

function createDrafts(page) {
  const records = {};
  const loading = new Set();
  const finishing = new Set();
  let applying = false;
  let stateDepth = 0;
  let epoch = 0;
  const paused = new Set();
  const restores = new Map();
  let writes = Promise.resolve();
  const key = workspace => workspace + ':' + page.backend(workspace);
  const stamp = () => performance.timeOrigin + performance.now();
  const failure = error => {
    console.warn('Input settings were not saved:', error);
    page.notify('error', t('form.error.keepFailed'));
  };
  function queue(action) { writes = writes.then(action).catch(failure); return writes; }
  function record(inputs, submitted = null) {
    return {id: uuid(), updatedAt: stamp(), inputs: structuredClone(inputs), submitted};
  }
  function changed(workspace, force = false) {
    if (applying || stateDepth || !page.keeping()) return;
    if (!force && paused.has(workspace)) return;
    const name = key(workspace);
    // A run that started with Keep off left no record; Keep turned on during it saves the form
    // as it stands, so the words typed in that run survive a reload.
    if (!force && page.blocked() && records[name]?.submitted) return keepRunPrompt(workspace);
    const next = record(page.snapshot(workspace));
    records[name] = next;
    const version = epoch;
    queue(() => version === epoch && page.keeping() ? saveDraft(name, next) : undefined);
  }
  // During a run the record holds the submitted form, which a failed run gives back. The
  // prompt stays editable, so its live words go into that record, and a reload keeps them.
  // The id stays, so the run's finish still finds the record it submitted.
  function keepRunPrompt(workspace) {
    const name = key(workspace);
    const current = records[name];
    if (!current?.submitted) return;
    const prompt = page.snapshot(workspace).prompt;
    if (current.inputs.prompt === prompt) return;
    const next = {...current, updatedAt: stamp(), inputs: {...current.inputs, prompt}};
    records[name] = next;
    const version = epoch;
    queue(() => version === epoch && page.keeping() ? saveDraft(name, next, current.id) : undefined);
  }
  async function restore(workspace) {
    const name = key(workspace);
    const version = epoch;
    const token = Symbol();
    restores.set(workspace, token);
    paused.delete(workspace);
    loading.add(workspace);
    try {
      const stored = await loadDraft(name);
      if (page.ready) await page.ready(workspace);
      if (version !== epoch || name !== key(workspace) || restores.get(workspace) !== token || !page.keeping()) return;
      if (records[name]?.updatedAt > (stored?.updatedAt || 0)) return;
      records[name] = stored;
      if (!stored) return;
      applying = true;
      page.restore(workspace, structuredClone(stored.inputs));
    } catch (error) { failure(error); }
    finally {
      applying = false;
      if (restores.get(workspace) === token) loading.delete(workspace);
    }
  }
  function submit(workspace) {
    if (!page.keeping()) return;
    const name = key(workspace);
    const next = record(page.snapshot(workspace), {clientId: page.clientId});
    records[name] = next;
    const version = epoch;
    queue(() => version === epoch && page.keeping() ? saveDraft(name, next) : undefined);
    return next.id;
  }
  async function finish(workspace, submitted, operation) {
    finishing.add(operation.id);
    const name = key(workspace);
    const version = epoch;
    try {
      const next = record(page.afterRun(workspace, submitted.inputs, operation.status === 'succeeded'));
      const saved = await queue(() => version === epoch && page.keeping() ? saveDraft(name, next, submitted.id) : false);
      if (!saved || version !== epoch || name !== key(workspace) || records[name]?.id !== submitted.id) return;
      records[name] = next;
      applying = true;
      page.restore(workspace, structuredClone(next.inputs));
    } finally { applying = false; finishing.delete(operation.id); }
  }
  function observe(operations) {
    const ordered = operations.slice().sort((left, right) => right.started_at - left.started_at);
    for (const workspace of ['image', 'video']) {
      const name = key(workspace);
      const saved = records[name];
      if (!saved?.submitted || loading.has(workspace)) continue;
      const operation = ordered.find(one => one.workspace === workspace && one.client_id === saved.submitted.clientId
        && one.settings?.draft_id === saved.id);
      if (operation && !['queued', 'running', 'stopping'].includes(operation.status) && !page.blocked() && !finishing.has(operation.id)) {
        finish(workspace, saved, operation).catch(failure);
      }
    }
  }
  function keep(on) {
    epoch += 1;
    if (on) {
      changed('image');
      changed('video');
    } else {
      Object.keys(records).forEach(name => { delete records[name]; });
      queue(clearDrafts);
    }
  }
  document.addEventListener('draft-change', event => changed(event.detail));
  document.addEventListener('input', event => {
    if (event.target.closest('#video-controls')) changed('video');
  });
  document.addEventListener('change', event => {
    if (event.target.closest('#video-controls')) changed('video');
  });
  document.addEventListener('click', event => {
    if (event.target.closest('#video-controls')) queueMicrotask(() => changed('video'));
  });
  // A switch's carried inputs go on top of the restored draft, so they wait for it.
  const restoring = page.keeping() ? {image: restore('image'), video: restore('video')} : {};
  sweepCarries().catch(error => console.warn('Old switch records were not deleted:', error));
  return {changed, changedNow: workspace => changed(workspace, true), restore, submit, observe, keep,
    restored: workspace => restoring[workspace] || Promise.resolve(), stash: stashCarry, take: takeCarry, fits: carryFits, note: noteCarryFailure, drop: dropCarry,
    suspend: () => { stateDepth += 1; }, resume: () => { stateDepth -= 1; }, pause: workspace => paused.add(workspace), flushed: () => writes, loading: () => loading.size > 0};
}

document.dispatchEvent(new CustomEvent('drafts-ready', {detail: {configure: createDrafts}}));
