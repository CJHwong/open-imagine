// Limit active video decoders, but let each visible tile start as soon as it is ready.
const waiting = [];
let running = 0;
const concurrency = 2;

function drain() {
  while (waiting.length && running < concurrency) {
    const entry = waiting.shift();
    running++;
    Promise.resolve().then(entry.prepare).then(entry.resolve, entry.reject)
      .finally(() => { running--; drain(); });
  }
}

export function queueVideoPreview(prepare) {
  const result = new Promise((resolve, reject) => waiting.push({prepare, resolve, reject}));
  drain();
  return result;
}
