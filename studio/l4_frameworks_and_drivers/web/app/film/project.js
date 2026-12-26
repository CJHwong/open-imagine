// The open production: project.json and 07-edit/edit.json stay the only truth. Fields this page does not know are kept as they are.
import {desk, sha256} from './folder.js';
import {Partner} from './partner.js';
import {cutLines, manifestLines} from './record.js';

export const FPS = 24;
export const snap = seconds => Math.round(seconds * FPS) / FPS;
const round = seconds => Math.round(seconds * 1e4) / 1e4;
const CUT = '07-edit/edit.json', MANIFEST = 'project.json', STEPS = 'work/editor/steps.json', KEEP = 100;
let keys = 0;
const keyed = list => (list || []).map(one => ({...one, _key: one._key || `k${++keys}`}));
export const newKey = () => `k${++keys}`;
/** Subtitles are titles with a place and a size of their own. In the file they stay apart. */
const SUBTITLE = {size: 'small', place: 'bottom'};
const asTitle = one => ({...SUBTITLE, ...one, subtitle: true});
const asSubtitle = ({subtitle, ...one}) => { for (const [name, usual] of Object.entries(SUBTITLE)) if (one[name] === usual) delete one[name]; return one; };
/** What a cut says, whatever order its parts were written in, to see whether two are the same film. */
const bareCut = ({shots, titles, sounds}) => JSON.stringify([shots, titles.filter(one => !one.subtitle), titles.filter(one => one.subtitle), sounds], (name, value) => name.startsWith('_') ? undefined : typeof value === 'number' ? round(value) : value && typeof value === 'object' && !Array.isArray(value) ? Object.fromEntries(Object.entries(value).sort(([one], [two]) => one < two ? -1 : 1)) : value);
const TURNS = 8, SETTLE = 150, TRUST = 5000;
export const selectedOf = owner => owner?.versions?.find(version => version.id === owner.selected);
/** The pictures one shot uses of a person, a place or a thing: `production_plan.looks` holds them, each for the whole shot, its start or its end. Without a choice it is the usual one. */
export function looksIn(looks, asset) {
  const order = ['start', '', 'end'], mine = (looks?.[asset?.id] || []).map(({version, when = ''}) => ({version: asset.versions?.find(one => one.id === version), when})).filter(one => one.version), usual = selectedOf(asset);
  return mine.length ? mine.sort((one, two) => order.indexOf(one.when) - order.indexOf(two.when)) : usual ? [{version: usual, when: ''}] : [];
}
export const linesOf = shot => Array.isArray(shot?.dialogue) ? shot.dialogue : [];
/** A shot with a finished take has been filmed: it only waits until someone puts the take in. */
export const waitsForYou = shot => !!shot?.versions?.some(take => take.video);
export const end = one => one.start + one.duration;
/** Where each line sits in the film. It hangs from the clip that shows its first moment, and is heard to its end. When a trim took that moment away, the clip that shows the rest carries it. */
export function placed(project, long) {
  const found = [], {shots} = project.edit;
  for (const segment of shots) for (const line of linesOf(project.shot(segment.id))) {
    const speed = segment.speed || 1, low = segment.clip_in || 0, high = low + segment.duration * speed, at = line.at || 0, seconds = long(line), holds = one => one.id === segment.id && at >= (one.clip_in || 0) - 1e-3 && at < (one.clip_in || 0) + one.duration * (one.speed || 1) - 1e-3;
    if (holds(segment)) found.push({segment, line, start: segment.start + (at - low) / speed, from: 0, duration: seconds});
    else if (at < low && at + seconds > low && at < high && !shots.some(holds)) found.push({segment, line, start: segment.start, from: low - at, duration: at + seconds - low});
  }
  return found;
}

/** Takes a person, place or thing out of the cast (side 1), or brings it back (side 0). One that was never made leaves no trace; a made one is only hidden. */
export function removed(manifest, {id, empty, copy, at, before, without}, side) {
  const {assets} = manifest, here = assets.find(one => one.id === id);
  if (side) { if (empty) manifest.assets = assets.filter(one => one.id !== id); else if (here) here.hidden = true; }
  else if (empty) { if (!here) assets.splice(at, 0, structuredClone(copy)); } else if (here) delete here.hidden;
  for (const shot of manifest.shots) if (shot.id in before) {
    if (side) (shot.production_plan ||= {}).references = without[shot.id]; else if (before[shot.id]) shot.production_plan = structuredClone(before[shot.id]); else delete shot.production_plan;
  }
}

export class Project extends EventTarget {
  constructor(folder) { super(); this.folder = folder; this.done = []; this.undone = []; this.revision = 0; this.dirty = false; this.files = new Map(); this.asking = new Map(); this.queue = Promise.resolve(); this.waiting = []; this.partner = new Partner(this); }
  tell(what) { this.dispatchEvent(new CustomEvent('change', {detail: what})); }

  async open() {
    const text = await this.folder.text(MANIFEST);
    if (text === undefined) throw new Error('This folder has no project.json. Open a production folder, or make a new project.');
    this.take(MANIFEST, text);
    this.takeCut(await this.folder.text(CUT));
    try { this.seen = new Set(JSON.parse(localStorage[this.seenKey()])); } catch { this.seen = new Set(this.takes().map(take => take.key)); this.keepSeen(); }
    await this.openSteps();
    this.told = this.cutNow();
    await this.partner.open();
    this.watch();
    return this;
  }
  take(path, text) {
    try { this.manifest = JSON.parse(text); } catch { throw new Error(`${path} is not valid JSON.`); }
    this.manifestText = text;
    for (const list of ['shots', 'assets']) this.manifest[list] ||= [];
  }
  takeCut(text) {
    let raw = {shots: []};
    if (text) try { raw = JSON.parse(text); } catch { throw new Error(`${CUT} is not valid JSON.`); }
    this.cutText = text;
    if (!text) raw.shots = this.manifest.shots.filter(shot => shot.duration).map(shot => ({id: shot.id, ...selectedOf(shot)?.video ? {clip: selectedOf(shot).video, clip_in: 0} : {}, start: shot.start || 0, duration: shot.duration}));
    this.edit = {...raw, shots: keyed(raw.shots).sort((a, b) => a.start - b.start), titles: keyed([...raw.titles || [], ...(raw.subtitles || []).map(asTitle)]), sounds: keyed(raw.sounds ?? this.oldSounds())};
    this.dirty = this.saveFailed = false;
  }
  /** Projects made before the editor list their music on each shot. It is laid at the first shot that plays it. */
  oldSounds() {
    const found = new Map();
    for (const shot of this.manifest.shots) for (const path of shot.sound_files || []) if (!found.has(path)) found.set(path, {path, at: shot.start || 0, gain: 1});
    return [...found.values()];
  }
  shot(id) { return this.manifest.shots.find(shot => shot.id === id); }
  asset(id) { return this.manifest.assets.find(asset => asset.id === id); }
  versionOf(segment) { return this.shot(segment.id)?.versions?.find(version => version.video === segment.clip); }
  get length() { return Math.max(0, ...this.edit.shots.map(end), ...this.edit.titles.map(title => title.end)); }

  // ---- Changing the cut ------------------------------------------------------------------------------
  cutNow() { return structuredClone({shots: this.edit.shots, titles: this.edit.titles, sounds: this.edit.sounds}); }
  /** One change of the cut that Undo takes back whole. `gesture` joins the steps of one drag. */
  change(act, gesture) {
    const before = this.cutNow();
    act(this.edit);
    this.edit.shots.sort((a, b) => a.start - b.start);
    this.settle(before, gesture);
  }
  settle(before, gesture) {
    const after = this.cutNow();
    if (JSON.stringify(before) === JSON.stringify(after)) return;
    const last = this.done.at(-1);
    if (gesture && last?.gesture === gesture) { last.cut[1] = after; this.keepSteps(); }
    else this.remember({gesture, cut: [before, after]});
    this.touch();
  }
  put(cut) { Object.assign(this.edit, structuredClone(cut)); this.touch(); }
  touch() { this.revision++; this.dirty = true; this.tell('cut'); clearTimeout(this.saver); this.saver = setTimeout(() => this.save().catch(error => this.tell({error})), 500); }
  async undo() { const step = this.done.pop(); if (step) { this.undone.push(step); await this.go(step, 0); } }
  async redo() { const step = this.undone.pop(); if (step) { this.done.push(step); await this.go(step, 1); } }

  // ---- Steps: plain data, kept in the folder, so that a refresh forgets none -----------------------------
  /** A step holds both sides, before and after: of the cut, of one field of a shot, or of the cast when something was removed. */
  remember(step, forget = true) { this.done.push(step); if (forget) this.undone = []; this.keepSteps(); }
  async go(step, side) {
    if (step.cut) this.put(step.cut[side]);
    else if (step.field) await this.update(manifest => { const shot = manifest[step.list].find(one => one.id === step.id), value = step.values[side]; if (!shot) return; if (value === undefined || value === null) delete shot[step.field]; else shot[step.field] = structuredClone(value); });
    else if (step.gone) await this.update(manifest => removed(manifest, step.gone, side));
    this.keepSteps(); this.tell('cut');
  }
  keepSteps() { clearTimeout(this.stepper); this.stepper = setTimeout(() => this.serial(() => this.writeSteps()).catch(error => this.tell({error})), 150); }
  /** Two steps in a row share a cut, so each cut is written once and the steps point to it. */
  async writeSteps() {
    const cuts = [], found = new Map(), point = cut => { const text = JSON.stringify(cut); if (!found.has(text)) { found.set(text, cuts.length); cuts.push(cut); } return found.get(text); };
    const plain = ({gesture, ...step}) => step.cut ? {cut: step.cut.map(point)} : step, done = this.done.slice(-KEEP).map(plain), undone = this.undone.slice(-KEEP).map(plain);
    await this.folder.write(STEPS, `${JSON.stringify({film: this.manifest.id, now: point(this.cutNow()), done, undone, cuts})}\n`);
  }
  async openSteps() {
    let kept;
    try { kept = JSON.parse(await this.folder.text(STEPS) || 'null'); } catch (error) { console.warn('The saved steps cannot be read:', error.message); }
    if (!kept?.cuts || kept.film !== this.manifest.id) return;
    const whole = step => step.cut ? {cut: step.cut.map(at => structuredClone(kept.cuts[at]))} : step, was = kept.cuts[kept.now], here = this.cutNow();
    [this.done, this.undone] = [kept.done.map(whole), kept.undone.map(whole)];
    for (const cut of kept.cuts) for (const one of [...cut.shots, ...cut.titles, ...cut.sounds]) keys = Math.max(keys, Number(one._key?.slice(1)) || 0);
    if (bareCut(was) === bareCut(here)) return void Object.assign(this.edit, structuredClone(was));   // the same film, with the names the steps know it by
    for (const list of ['shots', 'titles', 'sounds']) for (const one of this.edit[list]) one._key = newKey();
    this.done.push({cut: [structuredClone(was), this.cutNow()]}); this.undone = [];   // someone changed it while this page was closed: that is a step too
  }

  // ---- Saving -----------------------------------------------------------------------------------------
  serial(work) { const turn = this.queue.then(work); this.queue = turn.catch(() => {}); return turn; }
  cutFile() {
    const bare = ({_key, _row, ...rest}) => { for (const name of ['start', 'duration', 'clip_in', 'at', 'end']) if (typeof rest[name] === 'number') rest[name] = round(rest[name]); return rest; };
    const {titles: all, sounds, subtitles: old, ...rest} = this.edit, titles = all.filter(one => !one.subtitle), subtitles = all.filter(one => one.subtitle).map(asSubtitle);
    return {...rest, shots: this.edit.shots.map(bare), ...titles.length || 'titles' in JSON.parse(this.cutText || '{}') ? {titles: titles.map(bare)} : {}, ...subtitles.length || old ? {subtitles: subtitles.map(bare)} : {}, sounds: sounds.map(bare)};
  }
  // A removed or empty file is a conflict too.
  changedOutside() { this.conflict = true; this.tell('conflict'); return false; }
  /** True only when the current edit is safely on disk. Navigation and export need that guarantee. */
  save({force = false} = {}) {
    clearTimeout(this.saver);
    return this.serial(async () => {
      if (this.conflict && !force) return false;
      if (!this.dirty) return true;
      const disk = await this.folder.text(CUT);
      if (disk !== this.cutText && !force) return this.changedOutside();
      if (disk !== undefined && disk !== this.mine) await this.folder.write(`work/editor/cuts/${(await sha256(disk)).slice(0, 16)}.json`, disk);
      const stamp = crypto.randomUUID();
      this.edit.last_write = {...this.edit.last_write, editor: stamp};
      const text = `${JSON.stringify(this.cutFile(), null, 2)}\n`, now = this.cutNow();
      const revision = this.revision;
      await this.folder.write(CUT, text);
      this.cutText = this.mine = text;
      if (!await this.kept(CUT, stamp)) return this.changedOutside();
      this.conflict = false;
      await this.partner.say(cutLines(this.told, now));
      this.told = now;
      if (revision === this.revision) await this.follow();
      this.saveFailed = false;
      this.dirty = revision !== this.revision;
      this.tell('saved');
      return !this.dirty;
    }).catch(error => {
      this.saveFailed = true;
      this.tell('save-failed');
      throw error;
    });
  }
  /** `selected` in project.json is the take the cut plays, so a switch on the timeline is a switch there too. */
  async follow() {
    const moved = this.edit.shots.map(segment => [segment, this.versionOf(segment)]).filter(([segment, version], index, all) => version && this.shot(segment.id).selected !== version.id && all.findIndex(([one]) => one.id === segment.id) === index);
    if (moved.length) await this.writeManifest(manifest => moved.forEach(([segment, version]) => { manifest.shots.find(shot => shot.id === segment.id).selected = version.id; }));
  }
  /** Take the cut that is on disk, or keep mine. Theirs is backed up either way. */
  async resolve(theirs) {
    if (!theirs) return this.save({force: true});
    return this.serial(async () => {
      if (!this.conflict) return;
      const text = await this.folder.text(CUT), mine = this.cutNow();
      this.takeCut(text);
      this.conflict = false;
      const after = this.told = this.cutNow();
      this.remember({cut: [mine, after]}, false);
      this.tell('cut');
    });
  }
  /** Read, change and write project.json in one step, so an agent's edits a moment ago are kept. */
  update(act) { return this.serial(() => this.writeManifest(act)); }
  async writeManifest(act) {
    for (let turn = 0; turn < TURNS; turn++) {
      const before = await this.folder.text(MANIFEST), stamp = crypto.randomUUID();
      this.take(MANIFEST, before);
      const answer = await act(this.manifest);
      this.manifest.revision = (Number(this.manifest.revision) || 0) + 1;
      this.manifest.last_write = {...this.manifest.last_write, editor: stamp};
      const mine = this.manifest, text = `${JSON.stringify(mine, null, 2)}\n`;
      if (await this.folder.text(MANIFEST) !== before) continue;
      await this.folder.write(MANIFEST, text);
      this.manifestText = text;
      this.manifest = JSON.parse(text);
      this.showWaiting();
      this.tell('manifest');
      if (!await this.kept(MANIFEST, stamp)) continue;
      await this.partner.say(manifestLines(JSON.parse(before), mine));
      return answer;
    }
    throw new Error('Something else keeps writing project.json. Your last change is not saved.');
  }
  /** An agent that read the file before this save can still put its own copy over it. Everyone who keeps to the contract carries the stamp along. */
  async kept(path, stamp) {
    await new Promise(resolve => setTimeout(resolve, SETTLE));
    try { return JSON.parse(await this.folder.text(path)).last_write?.editor === stamp; } catch { return false; }
  }
  /** What you changed shows at once. The file follows when the saves before it are done. */
  showWaiting(acts = this.waiting) {
    for (const act of acts) try { act(this.manifest); } catch (error) { console.warn('This change shows after its save:', error.message); }
  }
  /** The same, with Undo: `field` of a shot goes back to what it was. */
  updateShot(id, field, act) { return this.updateOne('shots', id, field, act); }
  async updateOne(list, id, field, act) {
    const find = manifest => manifest[list].find(one => one.id === id), before = structuredClone(find(this.manifest)[field]), mine = manifest => act(find(manifest));
    this.waiting.push(mine);
    this.showWaiting([mine]);
    this.tell('manifest');   // the page answers the press now, the disk later
    try { await this.serial(() => { this.waiting.splice(this.waiting.indexOf(mine), 1); return this.writeManifest(mine); }); }
    finally { const left = this.waiting.indexOf(mine); if (left >= 0) this.waiting.splice(left, 1); }
    this.remember({list, id, field, values: [before, structuredClone(find(this.manifest)[field])]});
    this.tell('manifest');
  }

  // ---- What an agent changes outside this page ----------------------------------------------------------
  async watch() {
    const look = seen => { for (const {relativePathComponents: steps} of seen || []) { const held = this.files.get((steps || []).join('/')); if (held) held.asked = -TRUST; } clearTimeout(this.looker); this.looker = setTimeout(() => this.look().catch(error => this.tell({error})), 120); };
    this.poll = setInterval(() => look(), 2000);   // the observer misses some network and sync folders
    if (!window.FileSystemObserver) return;
    try { this.observer = new FileSystemObserver(look); await this.observer.observe(this.folder.handle, {recursive: true}); }
    catch (error) { console.warn('Watching by polling only:', error.message); }
  }
  close() { clearInterval(this.poll); clearTimeout(this.looker); this.observer?.disconnect(); }
  async look() {
    await this.lookAtFiles();
    await this.partner.look();
  }
  lookAtFiles() {
    return this.serial(async () => {
      const [manifest, cut] = [await this.folder.text(MANIFEST), await this.folder.text(CUT)];
      if (manifest !== undefined && manifest !== this.manifestText) {
        try { this.take(MANIFEST, manifest); this.showWaiting(); this.tell('outside'); } catch { return; }   // half written: the next look gets the rest
      }
      if (cut === undefined || cut === this.cutText || this.conflict) return;
      if (this.dirty) return this.changedOutside();
      const before = this.cutNow(), keysNow = new Map(this.edit.shots.map(segment => [`${segment.id}:${segment.start}`, segment._key]));
      try { this.takeCut(cut); } catch { return; }
      for (const segment of this.edit.shots) segment._key = keysNow.get(`${segment.id}:${segment.start}`) || segment._key;
      const after = this.told = this.cutNow();
      this.remember({cut: [before, after]}, false);
      this.tell('outside');
    });
  }

  // ---- Takes -------------------------------------------------------------------------------------------
  takes() {
    return ['shots', 'assets'].flatMap(list => this.manifest[list].filter(owner => !owner.hidden).flatMap(owner => (owner.versions || []).map(version => ({owner, version, list, key: `${owner.id}/${version.id}`}))));
  }
  finished({version}) { return !!(version.video || version.image || version.audio) && (version.render_status || 'complete') === 'complete'; }
  seenKey() { return `editor-seen-${this.manifest.id}`; }
  isNew(owner, version) { return !this.seen.has(`${owner.id}/${version.id}`); }
  see(owner, version) { const key = `${owner.id}/${version.id}`; if (!this.seen.has(key)) { this.seen.add(key); this.keepSeen(); } }
  keepSeen() { localStorage[this.seenKey()] = JSON.stringify([...this.seen]); }
  /** What this take was made with that has changed since. */
  /** Takes a person chose to keep although someone in them looks different now. */
  accepted() { return this.agreed ||= new Set(JSON.parse(localStorage[`editor-kept-${this.manifest.id}`] || '[]')); }
  acceptKey(version, owner) { return `${version.video || version.image}|${owner.id}|${owner.selected}`; }
  accept(version) { for (const {owner} of this.changed(version)) this.accepted().add(this.acceptKey(version, owner)); localStorage[`editor-kept-${this.manifest.id}`] = JSON.stringify([...this.accepted()]); }
  changed(version) {
    const looks = version?.inputs?.length && this.manifest.shots.find(shot => shot.versions?.some(one => one.id === version.id && one.video === version.video && one.image === version.image))?.production_plan?.looks;
    return (version?.inputs || []).flatMap(input => {
      const owner = input.asset_id ? this.asset(input.asset_id) : this.shot(input.shot_id), wanted = input.asset_id && looks?.[input.asset_id]?.length ? looksIn(looks, owner).map(one => one.version.id) : [owner?.selected];
      return owner?.selected && !owner.hidden && input.version && !wanted.includes(input.version) && !this.accepted().has(this.acceptKey(version, owner)) ? [{owner, from: input.version, to: wanted[0]}] : [];
    });
  }
  async review(list, ownerId, versionId, status) {
    const version = this.manifest[list].find(owner => owner.id === ownerId).versions.find(one => one.id === versionId), path = version.video || version.image || version.audio, file = path && await this.folder.file(path), hash = file && await sha256(file);
    await this.update(manifest => {
      const mine = manifest[list].find(owner => owner.id === ownerId).versions.find(one => one.id === versionId);
      mine.review_status = status;
      if (status === 'approved' && hash) mine.approved_sha256 = hash; else delete mine.approved_sha256;
      (manifest.history ||= []).push({at: new Date().toISOString(), kind: 'editor_review', [list === 'shots' ? 'shot_id' : 'asset_id']: ownerId, version: versionId, review_status: status});
    });
  }

  // ---- Media ---------------------------------------------------------------------------------------------
  /** A file with one address, made again only when the file itself changed. A press draws a hundred pictures, so the disk is not asked again
      for a file it was asked about a moment ago. `now` asks it anyway: for what is sent or saved. */
  async media(path, now = false) {
    const known = path && this.files.get(path);
    if (known && !now && performance.now() - known.asked < TRUST) return known;
    if (path && !this.asking.has(path)) this.asking.set(path, this.find(path).finally(() => this.asking.delete(path)));
    return path ? this.asking.get(path) : null;
  }
  async find(path) {
    const file = await this.folder.file(path);
    if (!file) return null;
    const held = this.files.get(path);
    if (held?.stamp === `${file.lastModified}:${file.size}`) { held.asked = performance.now(); return held; }
    for (const url of new Set([held?.url, held?.small])) if (url) URL.revokeObjectURL(url);
    const fresh = {path, blob: file, stamp: `${file.lastModified}:${file.size}`, url: URL.createObjectURL(file), asked: performance.now()};
    this.files.set(path, fresh);
    return fresh;
  }
  /** Length and size of a clip or sound, read once per file. */
  async facts(path) {
    const media = await this.media(path);
    if (!media) return null;
    media.facts ??= new Promise((resolve, reject) => {
      const node = Object.assign(document.createElement('video'), {preload: 'metadata', muted: true, src: media.url});
      node.onloadedmetadata = () => { resolve({seconds: node.duration, wide: node.videoWidth, tall: node.videoHeight}); node.removeAttribute('src'); node.load(); };
      node.onerror = () => { media.facts = undefined; reject(new Error(`This browser cannot read ${path}.`)); };
    });
    return Object.assign(media, await media.facts);
  }
}
export function create(folder, facts) {
  const start = () => createEmpty(folder, facts);
  return navigator.locks ? navigator.locks.request('open-imagine-create-film', start) : start();
}
async function createEmpty(folder, {title, size}) {
  if (await folder.file(MANIFEST)) throw new Error('This folder already holds a project. Open it instead.');
  if ((await folder.names('')).length) throw new Error('This folder is not empty. Choose another title or folder.');
  const [width, height, ratio] = size, date = new Date().toLocaleDateString('sv'), slug = title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'film';
  await folder.write(MANIFEST, `${JSON.stringify({schema_version: 1, id: `${slug}-${date}`, revision: 1, title, brief: '', settings: {aspect_ratio: ratio, preview_render: {width, height, num_frames: 124, frame_rate: FPS}}, status: 'new', blockers: [], assets: [], shots: [], history: []}, null, 2)}\n`);
  await folder.write(CUT, `${JSON.stringify({shots: [], titles: [], sounds: []}, null, 2)}\n`);
}
export const recent = {all: () => desk('recent', 'readonly', at => at.getAll()), async keep(handle, facts = {}) { const was = await desk('recent', 'readonly', at => at.get(handle.name)); return desk('recent', 'readwrite', at => at.put({at: Date.now(), ...was, ...facts, name: handle.name, handle})); }, drop: name => desk('recent', 'readwrite', at => at.delete(name))};
