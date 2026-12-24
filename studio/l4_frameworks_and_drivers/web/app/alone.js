// One tab does a piece of work at a time. Browsers have a lock for this, but not on a plain http address in the network, so there a note in localStorage stands in.
const ME = `${Date.now()}-${Math.random()}`, BEAT = 1500, STALE = 6000;
const holder = key => { try { return JSON.parse(localStorage[key] || 'null'); } catch { return null; } };
const sleep = time => new Promise(done => setTimeout(done, time));
const taken = key => { const held = holder(key); return held && held.by !== ME && Date.now() - held.at < STALE; };
export async function alone(name, run) {
  if (navigator.locks) return navigator.locks.request(name, run);
  const key = `alone-${name}`, sign = () => { localStorage[key] = JSON.stringify({by: ME, at: Date.now()}); };
  for (;;) {
    while (taken(key)) await sleep(BEAT);
    sign();
    await sleep(60 + Math.random() * 120);   // two tabs may sign together: the last one to sign has it
    if (holder(key)?.by === ME) break;
  }
  const beat = setInterval(() => { if (!taken(key)) sign(); }, BEAT), leave = () => { if (holder(key)?.by === ME) localStorage.removeItem(key); };
  addEventListener('pagehide', leave);
  try { return await run(); } finally { clearInterval(beat); removeEventListener('pagehide', leave); leave(); }
}
