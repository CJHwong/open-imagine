// The drafts database alone, with no page wiring, so a module can read and write a draft
// without starting the draft keeper that lib/drafts.js announces when it loads.
let opening;
function database() {
  if (!opening) {
    opening = new Promise((resolve, reject) => {
      const request = indexedDB.open('studio-drafts', 1);
      request.onupgradeneeded = () => {
        if (!request.result.objectStoreNames.contains('inputs')) request.result.createObjectStore('inputs');
      };
      request.onsuccess = () => {
        // Another tab upgraded the database: close, and open again on the next call.
        request.result.onversionchange = () => { request.result.close(); opening = undefined; };
        resolve(request.result);
      };
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error('Reload other Studio tabs to update saved inputs.'));
    });
    // A rejected open must not stall every later read and write.
    opening.catch(() => { opening = undefined; });
  }
  return opening;
}

export async function loadDraft(key) {
  const db = await database();
  return new Promise((resolve, reject) => {
    const request = db.transaction('inputs').objectStore('inputs').get(key);
    request.onsuccess = () => resolve(request.result || null);
    request.onerror = () => reject(request.error);
  });
}

export async function saveDraft(key, record, expectedId = undefined) {
  const db = await database();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('inputs', 'readwrite');
    const store = transaction.objectStore('inputs');
    const current = store.get(key);
    let saved = false;
    current.onsuccess = () => {
      if (expectedId !== undefined && current.result?.id !== expectedId) return;
      if (current.result?.updatedAt > record.updatedAt) return;
      store.put(record, key);
      saved = true;
    };
    transaction.oncomplete = () => resolve(saved);
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error || new Error('Draft storage was interrupted.'));
  });
}

export async function clearDrafts() {
  const db = await database();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('inputs', 'readwrite');
    transaction.objectStore('inputs').clear();
    transaction.oncomplete = resolve;
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error || new Error('Draft storage was interrupted.'));
  });
}

// Deletes each record whose key starts with `prefix` and that `stale` picks, in one pass.
export async function deleteDrafts(prefix, stale) {
  const db = await database();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('inputs', 'readwrite');
    const request = transaction.objectStore('inputs').openCursor(IDBKeyRange.bound(prefix, prefix + '\uffff'));
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      if (stale(cursor.value)) cursor.delete();
      cursor.continue();
    };
    transaction.oncomplete = resolve;
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error || new Error('Draft storage was interrupted.'));
  });
}

export async function deleteDraft(key) {
  const db = await database();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('inputs', 'readwrite');
    transaction.objectStore('inputs').delete(key);
    transaction.oncomplete = resolve;
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error || new Error('Draft storage was interrupted.'));
  });
}
