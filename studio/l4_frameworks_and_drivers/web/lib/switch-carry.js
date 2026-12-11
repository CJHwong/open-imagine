// A model switch reloads the page, and the inputs the next model shares cross that reload
// here. Each workspace says what it carries; this module only keeps it until the next page
// reads it, once. With Keep on the inputs wait in the drafts database, where this browser
// already keeps them. With Keep off they wait in this tab's sessionStorage, which the browser
// drops with the tab, so a Keep-off prompt never reaches storage that outlives the tab.
//
// sessionStorage holds text alone and only a few megabytes of it. Media goes in as a data URL
// when it fits. When it does not, the workspace's `withoutMedia` takes it out and names each
// item, and the next page says which items stayed behind rather than dropping them in silence.
import {loadDraft, saveDraft, deleteDraft} from './drafts-store.js';

const SESSION_PREFIX = 'studio-switch-carry:';
const DRAFT_PREFIX = 'carry:';
const TAB_KEY = 'studio-switch-tab';

function blobUrl(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error || new Error('A file could not be read.'));
    reader.readAsDataURL(blob);
  });
}

async function encode(value) {
  if (value instanceof Blob) {
    return {carriedBlob: await blobUrl(value), type: value.type,
      name: value instanceof File ? value.name : null, lastModified: value instanceof File ? value.lastModified : null};
  }
  if (Array.isArray(value)) return Promise.all(value.map(encode));
  if (!value || typeof value !== 'object') return value;
  const entries = await Promise.all(Object.entries(value).map(async ([key, item]) => [key, await encode(item)]));
  return Object.fromEntries(entries);
}

async function decode(value) {
  if (Array.isArray(value)) return Promise.all(value.map(decode));
  if (!value || typeof value !== 'object') return value;
  if (typeof value.carriedBlob === 'string') {
    const blob = await (await fetch(value.carriedBlob)).blob();
    const typed = new Blob([blob], {type: value.type});
    return value.name === null ? typed : new File([typed], value.name, {type: value.type, lastModified: value.lastModified});
  }
  const entries = await Promise.all(Object.entries(value).map(async ([key, item]) => [key, await decode(item)]));
  return Object.fromEntries(entries);
}

function writeSession(workspace, record) {
  try {
    sessionStorage.setItem(SESSION_PREFIX + workspace, JSON.stringify(record));
    return true;
  } catch (error) {
    if (error.name !== 'QuotaExceededError') throw error;
    return false;
  }
}

// The drafts database is shared by every tab on this address, so a Keep-on record is keyed by
// the tab that wrote it, and only that tab reads it. sessionStorage is the tab's own already.
function tabId() {
  let id = sessionStorage.getItem(TAB_KEY);
  if (!id) {
    id = globalThis.studioIdentity();
    sessionStorage.setItem(TAB_KEY, id);
  }
  return id;
}

function draftKey(workspace) {
  return DRAFT_PREFIX + workspace + ':' + tabId();
}

async function writeSessionRecord(workspace, backend, inputs, withoutMedia) {
  // A file that cannot be read fails the same way as one that does not fit: the words still go.
  const whole = await encode(inputs).catch(() => null);
  if (whole && writeSession(workspace, {backend, inputs: whole, dropped: []})) return;
  const {inputs: lighter, dropped} = withoutMedia(inputs);
  if (writeSession(workspace, {backend, inputs: await encode(lighter), dropped})) return;
  throw new Error('The inputs are too large to carry across the switch.');
}

// `backend` names the model the switch goes to. A page that opens on another model, because
// the switch failed, reads the record and drops it: its form never left. A record that cannot
// be written leaves a note in its place, so the next page says the inputs stayed behind.
export async function stashCarry({workspace, backend, inputs, keeping, withoutMedia}) {
  try {
    if (keeping) {
      await saveDraft(draftKey(workspace), {id: workspace, updatedAt: Date.now(), backend, inputs, dropped: []});
      return;
    }
    await writeSessionRecord(workspace, backend, inputs, withoutMedia);
  } catch (error) {
    sessionStorage.setItem(SESSION_PREFIX + workspace, JSON.stringify({backend, inputs: null, dropped: [], error: error.message}));
    throw error;
  }
}

// A null `backend` takes the record for any model: a component that reads it before it
// learns its model has only the reload's own record to go by.
export async function takeCarry(workspace, backend, keeping) {
  let record = null;
  if (keeping) {
    record = await loadDraft(draftKey(workspace));
    if (record) await deleteDraft(draftKey(workspace));
  }
  const text = sessionStorage.getItem(SESSION_PREFIX + workspace);
  sessionStorage.removeItem(SESSION_PREFIX + workspace);
  if (!record && text) {
    const stored = JSON.parse(text);
    record = {...stored, inputs: await decode(stored.inputs)};
  }
  if (!record || (backend !== null && record.backend !== backend)) return null;
  return {inputs: record.inputs, dropped: record.dropped || [], error: record.error || ''};
}

// A switch the server refused leaves the page where it was, so its record must not reach a
// later reload: with Keep off, that reload would bring back inputs Keep off promised to drop.
export async function dropCarry(workspace) {
  sessionStorage.removeItem(SESSION_PREFIX + workspace);
  await deleteDraft(draftKey(workspace));
}
