// A model switch reloads the page, and the inputs the next model shares cross that reload
// here. Each workspace says what it carries; this module only keeps it until the next page
// reads it, once. With Keep on the inputs wait in the drafts database, where this browser
// already keeps them. With Keep off they wait in this tab's sessionStorage, which the browser
// drops with the tab, so a Keep-off prompt never reaches storage that outlives the tab.
//
// sessionStorage holds text alone and only a few megabytes of it. Media goes in as a data URL
// when it fits. When it does not, the workspace's `withoutMedia` takes it out and names each
// item, and the next page says which items stayed behind rather than dropping them in silence.
import {loadDraft, saveDraft, deleteDraft, deleteDrafts} from './drafts-store.js';
import {t} from './i18n.js';

const SESSION_PREFIX = 'studio-switch-carry:';
const DRAFT_PREFIX = 'carry:';
const TAB_KEY = 'studio-switch-tab';
const CARRY_LIFETIME_MS = 24 * 60 * 60 * 1000;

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
    noteCarryFailure(workspace, backend, 'page.switch.stashFailed', error.message);
    throw error;
  }
}

// The note goes where the next page looks, because the switch reloads this one. Storage that
// refused the record may refuse the note as well, and that second error must not replace the
// first, which is the one that says why. The note holds a message key, so the next page says
// it in its own language; the raw error is kept only for a key that page does not know.
export function noteCarryFailure(workspace, backend, reason, detail) {
  try {
    sessionStorage.setItem(SESSION_PREFIX + workspace, JSON.stringify({backend, inputs: null, dropped: [], reason, error: detail}));
  } catch (error) {
    console.warn('The note that the inputs stayed behind was not written:', error);
  }
}

// The record goes on the first read. Its `backend` names the model it was written for, and
// each caller compares it with its own: Voice reads before it learns its model, so it passes
// no `backend` here.
export async function takeCarry(workspace, keeping, backend = '') {
  const text = sessionStorage.getItem(SESSION_PREFIX + workspace);
  sessionStorage.removeItem(SESSION_PREFIX + workspace);
  let stored = text ? JSON.parse(text) : null;
  // A note names the model its switch went to. A note for another model comes from a switch
  // that never happened, so it goes, and the record below is judged on its own model.
  if (stored && !stored.inputs && backend && stored.backend !== backend) stored = null;
  // A note says the record was never written. The store that failed to write it may still
  // hang, so the note is the answer and the store is not waited on. A record a late stash
  // wrote after the note goes too: the user was told the inputs stayed behind.
  if (stored && !stored.inputs && keeping) {
    deleteDraft(draftKey(workspace)).catch(error => console.warn('A late carry record stayed:', error));
  }
  let record = stored && !stored.inputs ? stored : null;
  if (!record && keeping) {
    record = await loadDraft(draftKey(workspace));
    if (record) await deleteDraft(draftKey(workspace));
  }
  if (!record && stored) record = {...stored, inputs: await decode(stored.inputs)};
  if (!record) return null;
  return {backend: record.backend || '', inputs: record.inputs, dropped: record.dropped || [], error: noteText(record)};
}

function noteText(record) {
  const text = record.reason ? t(record.reason) : '';
  return text && text !== record.reason ? text : record.error || '';
}

// A record from a switch that failed names a model the page is not on, so the page drops it,
// notes and all: its form never left.
export function carryFits(carried, backend) {
  return Boolean(carried && backend && carried.backend === backend);
}

// A Keep-on record waits in the database every tab shares, and only the tab that wrote it reads
// it. A tab that closed before its next page loaded leaves the record with no reader. A switch
// reads its record within seconds, so a record a day old is one of those.
export function sweepCarries(now = Date.now()) {
  return deleteDrafts(DRAFT_PREFIX, record => !(record?.updatedAt > now - CARRY_LIFETIME_MS));
}

// A switch the server refused leaves the page where it was, so its record must not reach a
// later reload: with Keep off, that reload would bring back inputs Keep off promised to drop.
export async function dropCarry(workspace) {
  sessionStorage.removeItem(SESSION_PREFIX + workspace);
  await deleteDraft(draftKey(workspace));
}
