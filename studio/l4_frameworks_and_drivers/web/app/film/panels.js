// What is around the picture: the cast on the left, and the box that is always about the thing in hand. Its takes open inside the box.
// Everything on show is made of the parts (parts/parts.js). This file only says which parts, and what they do.
import {facesOf, madeCard, madeWith} from './uses.js';
import {$, attempt, el, icon} from './dom.js';
import * as ui from './parts/parts.js';
import {FRAME, LINE, PERSON, SHOT, SONG} from './parts/ways.js';
import {closeWindow, drawWindow, showWindow} from './windows.js';
import {able, canCast, canDrive, canEnd, canFollow, canHush, canLast, canPass, canSoundLike, changers, longest, secondsFor, sizesFor, speakers} from './jobs.js';
import {levelButton, levelRow, levels, partOf} from './level.js';
import {joinRows, lookParts, slipRow, soundRows} from './polish.js';
import {sound} from './play.js';
import {movePart, partOfSample, readsWords, wordsOfSample, writeWords} from './sample.js';
import {bare, tagsOf, written} from './names.js';
import {FPS, end, linesOf, looksIn, selectedOf, waitsForYou} from './project.js';
import {frames} from '../media.js';

const GLYPH = {character: 'person', setting: 'place', prop: 'thing', voice: 'voice', music: 'music'};
const {stack, line, heading, say, note, label, pick, choice: choose, button, field} = ui;
let app, mode = 'new', held = false, details = null, dropped = null;
const words = new Map(), starts = new Map(), gapUses = new Map(), gapLooks = new Map(), changeLooks = new Map(), choice = () => JSON.parse(localStorage.editorModels || '{}');
/** What was typed about a thing stays with it when it gets its real name. */
export const carryWords = (old, fresh) => { for (const map of [words, starts]) for (const [key, value] of [...map]) if (key === old || key.startsWith(`${old}-`)) { map.delete(key); map.set(fresh + key.slice(old.length), value); } };
export const panels = given => { app = given; levels(given); app.adjust = want => { app.side = want ? 'adjust' : ''; held = false; app.redraw(); }; };
export const modeNow = () => mode;
/** A picture of the project. One that was read before is there at once, so a redraw does not blink. */
/** `whole` is for a picture that fills the stage. A tile gets a small copy. */
export function picture(path, {alt = '', whole = false} = {}) {
  const node = el('img', {alt, draggable: false}), show = url => { if (url && node.src !== url) node.src = url; };
  if (!path) return node;
  show(app.project.files.get(path)?.[whole ? 'url' : 'small']);
  app.project.media(path).then(async media => { if (media) show(whole ? media.url : media.small ||= await (media.shrinking ||= smaller(media))); }).catch(console.error);
  return node;
}
const TILE = 360;   // the short side, sharp enough for the largest tile on a fine screen
/** A tile a finger wide does not need a picture of two million dots, and twelve of them take a while to paint. */
async function smaller(media) {
  try {
    const whole = await createImageBitmap(media.blob), scale = TILE / Math.min(whole.width, whole.height);
    if (scale >= 1) return media.url;
    const canvas = new OffscreenCanvas(Math.round(whole.width * scale), Math.round(whole.height * scale)), pen = canvas.getContext('2d');
    pen.imageSmoothingQuality = 'high'; pen.drawImage(whole, 0, 0, canvas.width, canvas.height); whole.close();
    return URL.createObjectURL(await canvas.convertToBlob({type: 'image/webp', quality: .9}));
  } catch (error) { console.warn(`${media.path} is shown at its full size:`, error.message); return media.url; }
}
/** The first frame of a clip that came without a picture beside it, which is how an agent's take arrives. */
const clipFace = path => {
  const film = el('video', {muted: true, playsInline: true, preload: 'metadata'});
  app.project.media(path).then(media => { if (media) film.src = media.url; }).catch(console.error);
  return film;
};
export const poster = version => version?.image || version?.reference || version?.storyboard_image;
export const nameOf = asset => asset.label || asset.id;
export const wordsOf = (shot, version) => bare(app.project, shot?.purpose || version?.prompt || '');
/** A tag follows its name when that changes. */
export const renameTags = (old, fresh) => { for (const [key, text] of [...words]) if (typeof text === 'string') words.set(key, text.replaceAll(`<${old}>`, `<${fresh}>`)); };
export const takeName = id => `Take ${Number(/\d+/.exec(id)?.[0]) || id}`;
export const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;

// ---- Left: who and what stays the same -------------------------------------------------------------------------
const heard = asset => ['music', 'voice'].includes(asset?.kind);
export function drawProject() {
  const {project} = app, {assets} = project.manifest, picked = app.picked(), body = $('cast'), top = body.scrollTop, rank = asset => { const at = Object.keys(GLYPH).filter(kind => kind !== 'voice').concat('voice').indexOf(asset.kind); return at < 0 ? 2 : at; };
  const tile = asset => {
    const version = selectedOf(asset), seen = !heard(asset), on = picked?.type === 'asset' && picked.id === asset.id;
    const node = ui.person({name: nameOf(asset), src: poster(version) ? picture(poster(version)) : undefined, kind: GLYPH[asset.kind] || 'thing', on, data: {id: asset.id}, fresh: (asset.versions || []).some(take => project.finished({version: take}) && project.isNew(asset, take)),
      note: {words: nameOf(asset), text: seen ? 'Press to see and change it. Drag it onto a shot to put it in.' : asset.kind === 'music' ? 'Press to hear its takes, or to make another.' : 'A voice that spoken lines can copy.'}, does: () => app.select(on ? null : {type: 'asset', id: asset.id})});
    node.draggable = seen;
    node.ondragstart = event => { event.dataTransfer.setData('text/asset', asset.id); event.dataTransfer.effectAllowed = 'copy'; document.body.classList.add('casting'); };
    node.ondragend = () => document.body.classList.remove('casting');
    return node;
  };
  const loose = path => ui.person({name: titleOf(path), kind: 'music', note: {words: titleOf(path), text: 'Press to add it at the playhead.'}, does: () => app.addSound(path)});
  const film = project.edit.shots.length ? ui.person({id: 'to-film', name: 'Film', own: false, kind: 'video', on: picked?.type !== 'asset', note: {name: 'Film', text: 'Back to the film, at the shot you left.'}, does: () => { if (app.picked()?.type === 'asset') { app.select(null); app.redraw(); } }}) : null;
  body.replaceChildren(stack({gap: 'normal', inside: [film, assets.filter(asset => asset.kind !== 'dialogue' && !asset.hidden).sort((one, two) => rank(one) - rank(two)).map(tile), sounds().map(loose),
    ui.person({id: 'add', name: 'Add', own: false, kind: 'plus', note: {name: 'Add', text: 'A person, a place, a thing, music, a voice or your own clip.'}, does(event) { event.stopPropagation(); const at = this.getBoundingClientRect(); app.addMenu(at.right + 6, at.top); }})]}));
  body.scrollTop = top;
  $('people').replaceChildren(...assets.filter(asset => asset.kind === 'character' && !asset.hidden).map(asset => el('option', {value: nameOf(asset)})));
}
const sounds = () => [...new Set([...app.project.edit.sounds.map(one => one.path), ...app.project.manifest.shots.flatMap(shot => shot.sound_files || []), ])].filter(path => !app.project.manifest.assets.some(asset => asset.kind === 'music' && (asset.versions || []).some(version => version.audio === path)));
export const titleOf = path => app.project.manifest.assets.find(asset => (asset.versions || []).some(version => version.audio === path))?.label || path.split('/').slice(-3)[0].replace(/[-_]/g, ' ');

// ---- What opens inside the box: every take, or everyone who can be in the shot -------------------------------------
let shelf = '', shelfOf = '';   // it stays open from shot to shot, and closes when another kind of thing is in hand
const takesNode = el('div', {id: 'takes', className: 'ui-stack'}), jobNode = el('div', {id: 'job', className: 'ui-stack', hidden: true});
const takesButton = button({id: 'open-takes', label: 'Takes', icon: 'layers', on: false, note: {name: 'Takes', text: 'Everything made for this. Press one to watch it.'}, does: () => openShelf(shelf === 'takes' ? '' : 'takes')});
const moreButton = ui.iconButton({id: 'more-of-it', icon: 'more', label: 'What you can do with it', does(event) { const at = this.getBoundingClientRect(); event.stopPropagation(); app.menu(app.picked(), at.right - 236, at.bottom + 4); }});
export function openShelf(name) { if (app.side !== 'fix') app.side = ''; shelf = name; shelfOf = app.picked()?.type; drawPaper(); }
/** The box, with what is the same for everything: its takes, what can be done with it, and what is being made. */
function paper({cast, news, ...options}) {
  const open = shelf === 'takes' && !takesButton.hidden ? takesNode : shelf === 'cast' ? cast?.() : null;
  return ui.box({...options, takes: takesButton, more: moreButton, news: [jobNode, news].filter(Boolean), shelf: open});
}
/** The thing on show and its takes, for a shot and for a picture alike. */
function subject() {
  const {project} = app, picked = app.picked();
  if (picked?.type === 'shot') { const segment = project.edit.shots.find(one => one._key === picked.key), shot = segment && project.shot(segment.id); return shot && {list: 'shots', owner: shot, now: project.versionOf(segment), job: app.jobFor(segment), use: take => app.useTake(segment, take)}; }
  if (picked?.type === 'asset') { const asset = project.asset(picked.id); return asset && !['voice', 'music'].includes(asset.kind) && {list: 'assets', owner: asset, now: selectedOf(asset), job: app.jobOf(asset.id), use: take => project.updateOne('assets', asset.id, 'selected', one => { one.selected = take.id; })}; }
  return null;
}
/** The button that opens the takes says how many there are, and how many nobody has seen. */
function count(many, fresh, pictures, job) {
  takesButton.hidden = !many;
  takesButton.lastElementChild.textContent = fresh ? `${fresh} new of ${many}` : pictures ? `${many} ${many === 1 ? 'picture' : 'pictures'}` : `${many} ${many === 1 ? 'take' : 'takes'}`;
  takesButton.setAttribute('aria-pressed', String(shelf === 'takes'));
  jobNode.hidden = !job;
  jobNode.replaceChildren(...job ? [making(job)] : []);
}
const STATUS = {approved: 'Approved', revise: 'Needs work'};
export function drawTakes() {
  const {project} = app, sound = heardIn(app.picked());
  if (sound) return drawHeard(sound);
  const now = subject() || null, all = (now?.owner.versions || []).filter(take => take.video || poster(take)).reverse(), pictures = now?.list === 'assets';
  if (now?.now) project.see(now.owner, now.now);
  const filmed = all.filter(take => take.video), takes = filmed.length ? filmed : all, drawn = filmed.length ? all.filter(take => !take.video) : [], show = now && (app.tried(now) || now.now);
  const tile = (take, small) => {
    const used = take === now.now, starts = !take.video && !pictures && now.owner.start_picture === poster(take), tags = [project.isNew(now.owner, take) && 'New', take.draft && 'Draft', STATUS[take.review_status]].filter(Boolean);
    return {id: take.id, name: pictures ? lookName(take) : takeName(take.id), own: !!(pictures && take.look), src: poster(take) || !take.video ? picture(poster(take)) : clipFace(take.video), on: take === show, badge: used ? pictures ? 'Usual' : 'In the film' : starts ? 'It starts here' : undefined,
      does: () => app.tryTake(now, take),
      ...small ? {} : {tag: tags.join(', '), faces: facesOf(madeWith(project, take, () => app.usesRead())).slice(0, 3).map(path => picture(path)), more(event) { const at = this.getBoundingClientRect(); event.stopPropagation(); app.menu({type: 'take', id: take.id}, at.right - 236, at.bottom + 4); }}};
  };
  count(all.length, all.filter(take => project.isNew(now.owner, take)).length, !filmed.length, now?.job);
  takesNode.replaceChildren(...takes.length ? [ui.tiles({shape: pictures ? 'square' : 'wide', list: takes.map(take => tile(take))})] : [],
    ...show ? [madeCard(app, show)].filter(Boolean) : [], ...drawn.length ? [stack({gap: 'normal', data: {drawn: ''}, inside: [heading('First pictures'), ui.tiles({size: 'small', list: drawn.map(take => tile(take, true))})]})] : []);
}
/** Gives a picture a name of its own, such as Angry or From the side. */
export function renameTake(id, by) {
  const found = takeAt(id), {now, take} = found;
  const save = look => app.project.update(manifest => { const mine = manifest.assets.find(one => one.id === now.owner.id).versions.find(one => one.id === take.id); if (look.trim()) mine.look = look.trim(); else delete mine.look; });
  const node = showWindow('naming', by, () => ({title: 'Name this picture', note: 'Such as Angry or From the side. The model reads this name too.', inside: [field({label: 'Name of the picture', value: take.look || '', hint: takeName(take.id), does: async look => { await save(look); closeWindow('naming'); }})]}));
  if (node) node.querySelector('input').focus();
}
/** A person, a place, a thing, a song or a voice gets another name, everywhere at once. */
export function renameAsset(id, by = document.querySelector(`#cast [data-id="${CSS.escape(id)}"]`)) {
  const asset = app.project.asset(id), save = async name => { if (name.trim() && name.trim() !== asset.label) await app.nameAsset(id, name.trim()); closeWindow('naming'); };
  const node = asset && by && showWindow('naming', by, () => ({title: 'Rename', note: 'The new name shows in every shot.', size: 'small', inside: [field({label: 'Name', value: asset.label || '', hint: 'Name', does: save})]}));
  if (node) node.querySelector('input').select();
}
/** What can only be heard: the recordings of a spoken line, the takes of a song, a voice to copy. */
function heardIn(picked) {
  const {project} = app;
  if (picked?.type === 'line') { const line = linesOf(project.shot(picked.shot)).find(one => one.at === picked.at), owner = line && project.asset(line.asset_id); return line && {owner, title: line.speaker ? `${line.speaker} says` : 'Spoken line', now: line.audio, job: app.works.jobs.find(one => one.type === 'line' && one.owner === line.asset_id), use: take => project.updateShot(picked.shot, 'dialogue', shot => { const mine = linesOf(shot).find(one => one.at === picked.at); mine.audio = take.audio; delete mine.in_clip; })}; }
  const owner = picked?.type === 'asset' ? project.asset(picked.id) : picked?.type === 'sound' ? songOf(picked.key) : null;
  return owner && ['music', 'voice'].includes(owner.kind) ? {owner, title: nameOf(owner), now: selectedOf(owner)?.audio || selectedOf(owner)?.reference_audio, job: app.jobOf(owner.id), use: take => owner.kind === 'music' ? app.useSound(owner, take) : project.updateOne('assets', owner.id, 'selected', one => { one.selected = take.id; })} : null;
}
const songOf = key => { const one = app.project.edit.sounds.find(sound => sound._key === key); return one && app.project.manifest.assets.find(asset => asset.kind === 'music' && (asset.versions || []).some(version => version.audio === one.path)); };
const ear = new Audio();
let playing = '';
ear.onended = ear.onpause = () => { playing = ''; if (app?.project) drawTakes(); };
export async function listen(path) {
  if (playing === path) { ear.pause(); return; }
  const media = await app.project.media(path);
  if (!media) throw new Error(`${path} is missing from the folder.`);
  ear.src = media.url; await ear.play(); playing = path; drawTakes();
}
export const hush = () => ear.pause();
/** Plays one part of a recording, once. */
async function listenTo(path, from, to) {
  ear.pause();
  const media = await app.project.media(path);
  if (!media) throw new Error(`${path} is missing from the folder.`);
  ear.src = media.url; ear.currentTime = from;
  ear.ontimeupdate = () => { if (ear.src === media.url && ear.currentTime >= to) ear.pause(); };
  ear.addEventListener('pause', () => { ear.ontimeupdate = null; }, {once: true});
  await ear.play();
}
function drawHeard({owner, now, job, use}) {
  const takes = (owner?.versions || []).filter(take => take.audio || take.reference_audio).reverse(), pathOf = take => take.audio || take.reference_audio;
  count(takes.length, 0, false, job);
  takesNode.replaceChildren(...takes.length ? [stack({gap: 'normal', inside: takes.map(take => { const path = pathOf(take), used = path === now;
    return ui.entry({name: takeName(take.id), own: false, data: {heard: take.id}, on: used, start: ui.iconButton({icon: playing === path ? 'pause' : 'play', label: playing === path ? 'Pause' : `Hear ${takeName(take.id).toLowerCase()}`, size: 'small', does: () => listen(path)}), end: used ? label('In use') : button({label: 'Use', size: 'small', does: () => use(take)})}); })})] : []);
}
/** The name of what is in hand, as a person says it. */
export function titleNow() {
  const picked = app.picked(), {project} = app;
  if (picked?.type === 'shot') return `Shot ${project.edit.shots.findIndex(one => one._key === picked.key) + 1}`;
  if (picked?.type === 'asset') return nameOf(project.asset(picked.id) || {id: ''});
  return {gap: 'Empty spot', title: 'Title', sound: 'Sound', line: 'Spoken line'}[picked?.type] || 'Your film';
}
/** The take under a menu, for the shot or the picture in hand. */
export const takeAt = id => { const now = subject() || null, take = now?.owner.versions.find(one => one.id === id); return take && {now, take}; };
/** Stopping or clearing a job puts its words back on the paper. */
const over = job => { const how = job.type === 'picture' ? job.from ? 'change' : 'over' : {redo: 'redo', extend: 'extend', change: 'change', sound: 'sound', frame: 'frame'}[job.type] || 'new'; words.set(`${job.owner}-${how}`, job.text); return job.state === 'failed' ? app.works.drop(job) : app.works.stop(job); };
const doingNow = job => job.progress?.total ? `${job.doing}, step ${job.progress.step} of ${job.progress.total}` : job.doing;
const shareOf = job => job.progress?.total ? job.progress.step / job.progress.total : 0;
const newest = job => job.outside ? app.project.partner.jobs.get(job.owner) || job : job;
/** A node that shows how far a job is. `showSteps` moves it on without drawing anything again. */
export function stepping(node, job, words, text = doingNow) {
  const show = () => {
    const now = newest(job), said = text(now), time = node.querySelector('.clock');
    if (words.textContent !== said && words.dataset.said !== said) { words.dataset.said = said; words.textContent = said; }
    node.style.setProperty('--share', `${shareOf(now) * 100}%`);
    node.classList.toggle('unmeasured', now.state === 'working' && !!now.began && !now.progress?.total);
    if (time) time.textContent = now.began ? clock((Date.now() - now.began) / 1000) : '';
  };
  node.steps = show;
  node.classList.add('stepping');
  show();
  return node;
}
export const showSteps = () => document.querySelectorAll('.stepping').forEach(node => node.steps());
function making(job) {
  if (job.state === 'failed') return ui.notice({kind: 'wrong', data: {job: 'failed'}, text: stack({gap: 'close', inside: [say('This one did not work'), el('span', {className: 'ui-label pickable'}, job.error)]}), action: button({label: 'Clear', size: 'small', does: () => over(job)})});
  const read = () => { const now = newest(job); return {text: doingNow(now), share: now.progress?.total ? shareOf(now) : now.began ? undefined : 0, left: now.began ? clock((Date.now() - now.began) / 1000) : ''}; };
  const bar = ui.progress(read());
  bar.classList.add('stepping'); bar.steps = () => bar.now(read());
  return line({data: {job: 'working'}, inside: [bar], end: job.outside ? null : button({label: 'Stop', icon: 'stop', size: 'small', does: () => over(job)})});
}

// ---- The box: what the thing in hand is made of --------------------------------------------------------------
/** The server answered while someone was writing. The words are kept apart, so the box can be drawn again around the caret. */
export function drawAroundPrompt() {
  const box = document.activeElement;
  if (!box.matches('#words')) return;
  const {selectionStart, selectionEnd} = box;
  box.blur();
  drawInspector();
  $('words')?.focus({preventScroll: true});
  $('words')?.setSelectionRange(selectionStart, selectionEnd);
}
export const holding = value => { held = value; if (!value && app?.stale) setTimeout(() => { if (app.project) drawInspector(); }); };   // a press is never lost to a redraw under it
/** You pressed something in the box or its settings: it answers at once, even with the caret in one of its fields. */
function drawPaper() {
  const active = document.activeElement;
  held = false;
  if ($('box').contains(active)) active.blur();
  drawInspector();
}
export const writeHere = () => { if (shelf || app.side && app.side !== 'fix') openShelf(''); $('words')?.focus(); };
/** Everything that can be set about the thing in hand, in the place of the box, so the picture it changes stays in sight. A clip has two sides. */
let half = 'time';
function adjustPane() {
  const {picked} = app, now = picked(), segment = now?.type === 'shot' && app.project.edit.shots.find(one => one._key === now.key), look = lookParts(segment), {inside, ...rest} = half === 'look' && look || factsParts();
  return ui.pane({...rest, id: 'adjust', title: 'Adjust', close: () => app.adjust(false), inside: [look && ui.segments({label: 'What to adjust', value: half, options: [['time', 'Time and sound'], ['look', 'Framing and colour']], does: value => { half = value; drawPaper(); }}), ...inside].filter(Boolean)});
}
export function drawInspector() {
  if (app.side === 'adjust' && !hasFacts()) app.side = '';
  const picked = app.picked(), paper = $('box'), active = document.activeElement, keyNow = () => app.notes.open ? 'notes' : app.side === 'adjust' ? `adjust:${keyOf(picked)}` : `${keyOf(picked)}:${picked?.type === 'shot' ? mode : ''}`, same = paper.dataset.key === keyNow();
  if (same && (held || paper.contains(active) && active.matches('textarea, input:not([type=range])'))) { app.stale = true; drawTakes(); return; }
  app.stale = false;
  if (!same && picked?.type !== 'shot') mode = 'new';
  if (shelf && picked?.type !== shelfOf) shelf = '';
  const controls = () => [...paper.querySelectorAll('button, input, select, textarea')], place = same && (app.side === 'adjust' || active?.matches('input[type=range]')) ? controls().indexOf(active) : -1;
  details = dropped = null;
  drawTakes();   // the box asks whether there are any
  const top = same && paper.querySelector('.ui-body')?.scrollTop;
  const made = app.notes.open ? app.notes.pane() : app.side === 'adjust' ? adjustPane() : ({shot: shotPaper, gap: gapPaper, line: linePaper, title: titlePaper, sound: soundPaper, asset: assetPaper}[picked?.type] || (() => null))(picked);
  paper.dataset.key = keyNow();
  paper.setAttribute('aria-label', app.notes.open ? 'Notes for your agent' : app.side === 'adjust' ? 'Adjust' : titleNow());
  paper.replaceChildren(...made ? [made] : []);
  if (top) paper.querySelector('.ui-body').scrollTop = top;
  if (place >= 0) controls()[place]?.focus({preventScroll: true});   // a handle keeps listening to the arrow keys
  $('panel').hidden = !made;
  drawNews();
  drawSpot();
  drawWindow('settings');
}
const keyOf = picked => picked ? `${picked.type}:${picked.key || picked.id || picked.start || ''}:${picked.at ?? ''}` : 'film';
const inside = (kind, does) => does === 'edit' && kind === 'clip' ? changers() : able(kind, does);
/** What most takes never need stands in a window of its own. `rows` is asked each time it is drawn. */
const settingsButton = (rows, {name = 'Settings', text = 'For the next take. Most takes need none of these.', actions} = {}) => {
  details = () => ({title: name, note: text, inside: [stack({gap: 'normal', inside: rows().filter(Boolean)})], ...actions ? {actions: {inside: [actions]}} : {}});
  return button({id: 'more', label: name, icon: 'gear', note: {name, text: 'Where it begins and ends, whose movement it follows, how many, and the model.'}, does: event => showWindow('settings', event.currentTarget, () => details?.())});
};
const spoken = seconds => seconds < 100 ? `about ${Math.max(5, Math.round(seconds / 5) * 5)} s` : `about ${Math.round(seconds / 60)} min`;
/** The time stands beside the button when the server can tell it. */
function timeNode(ask) {
  const node = note('');
  Promise.resolve(ask()).then(seconds => { node.textContent = seconds ? spoken(seconds) : ''; }).catch(error => { console.warn('No estimate:', error.message); });
  return node;
}
const modelPick = (list, now, id) => list.length ? pick({label: 'Model', note: 'model', value: now, options: list.map(one => [one.id, one.name]), does: value => { localStorage.editorModels = JSON.stringify({...choice(), [id]: value}); drawPaper(); }}) : null;
/** One question, one place to answer it, and one button. `inline` stands in the box, `extra` waits in the settings. */
function writer({id, ways, start = '', hint, news, uses = [], extra = () => [], inline = [], helps = [], name, button: go, kind, does, kept, keeps, time}) {
  const list = inside(kind, does), mine = list.find(model => model.id === choice()[`${kind}-${does}`]) || list[0], build = rows => rows.map(one => typeof one === 'function' ? mine && one(mine) : one).filter(Boolean);
  const prose = ui.prose({name: 'words', tags: tagsOf(app.project), label: hint, hint, value: words.get(id) ?? start, sends: () => { if (!make.disabled) make.click(); }, types(text) { words.set(id, text); make.disabled = !ready(); echo(text); offers?.heard(text); if (kept) { clearTimeout(kept.timer); kept.timer = setTimeout(() => attempt(() => kept(bare(app.project, text))), 500); } }}), box = prose.querySelector('textarea');
  const ready = () => mine && box.value.trim(), offers = uses.find(one => one?.heard);
  const make = button({id: 'make', kind: 'make', label: go.label, note: {text: 'Runs on the server, one at a time. You can keep editing.', usual: 'Keys: ⌘ and Return'}, async does() { clearTimeout(kept?.timer); make.disabled = true; closeWindow('settings'); await go.does(box.value.trim(), mine); if (!keeps) words.delete(id); drawPaper(); }});
  make.disabled = !ready();
  const silent = mine ? null : note(!app.asked ? 'Looking for the models.' : app.offline ? 'The server does not answer. You can still cut the film.' : 'No model is set up for this. Set one up on the simple page.');
  return paper({modes: ways, uses: uses.filter(Boolean), cast: uses.cast, news, words: prose, settings: [silent, ...build(inline), settingsButton(() => [...build(extra()), modelPick(list, mine?.id, `${kind}-${does}`)], name && {name, text: name === 'Settings' ? undefined : 'What stays the same every time.'})].filter(Boolean), helps: [...helps].filter(Boolean), time: mine && time ? timeNode(() => time(mine)) : undefined, make});
}
export const usesOf = shot => shot.production_plan?.references || [...new Set((selectedOf(shot)?.inputs || []).filter(input => input.asset_id && app.project.asset(input.asset_id)?.kind !== 'voice').map(input => input.asset_id))];
/** People, places and things this shot is made with: a chip for each, an offer for those the words name, and a list with the rest. */
function bindings(mine, set, model, id, start = '', drawn = false, chosen = null) {
  const {project} = app, free = project.manifest.assets.filter(asset => !asset.hidden && poster(selectedOf(asset)) && !mine.includes(asset.id)), offers = line({inside: []});
  dropped = one => { if (!mine.includes(one)) return set([...mine, one]); };
  // Someone the words mention but the shot is not tied to would come out as a stranger.
  offers.heard = text => offers.replaceChildren(...(!model || canCast(model) ? free.filter(asset => mentions(text, asset)) : []).map(asset => button({label: `Use ${nameOf(asset)}`, icon: 'plus', data: {offer: asset.id}, note: 'So they look the same as in the other shots', does: () => set([...mine, asset.id])})));
  offers.heard(words.get(id) ?? start);
  const chips = mine.map(one => project.asset(one)).filter(Boolean).map(asset => ui.chip({name: nameOf(asset), data: {chip: asset.id}, kind: GLYPH[asset.kind] || 'thing', pictures: looksIn(chosen?.get(), asset).map(look => picture(poster(look.version))), note: {words: nameOf(asset), text: 'Press to put the name in your words.'}, does: () => putName(nameOf(asset)), opens: event => openLooks(asset.id, chosen, event.currentTarget, () => set(mine.filter(other => other !== asset.id)))}));
  const everyone = [...mine.map(one => project.asset(one)).filter(Boolean), ...free];
  const row = [...chips, offers, everyone.length ? button({id: 'add-cast', label: mine.length ? 'Add' : 'Who and where', icon: 'plus', on: shelf === 'cast', note: 'uses', does: () => openShelf(shelf === 'cast' ? '' : 'cast')}) : null];
  row.cast = () => stack({gap: 'normal', data: {everyone: ''}, inside: [note(mine.length && model && !canCast(model) && !drawn ? `${model.name} does not take these pictures itself. Draw the first picture with them, then film from it.` : 'Press everyone and everything this shot shows.'),
    ui.tiles({size: 'small', shape: 'square', list: everyone.map(asset => ({id: asset.id, name: nameOf(asset), src: picture(poster(selectedOf(asset))), on: mine.includes(asset.id), does: () => set(mine.includes(asset.id) ? mine.filter(other => other !== asset.id) : [...mine, asset.id])}))})]});
  return row;
}
/** Two figures and a door: the model puts them on any side of it unless the words say which. One line for the whole shot, sent with every take. */
export const crowd = assets => assets.filter(one => one.kind !== 'setting').length > 1 && assets.some(one => one.kind === 'character');
function whereRow(shot) {
  const said = shot.production_plan?.positions || '';
  if (!said && !crowd(usesOf(shot).map(id => app.project.asset(id)).filter(Boolean))) return null;
  return field({label: 'Where everyone is', wide: true, hint: WHERE, value: said, does: text => app.setPositions(shot.id, text.trim())});
}
export const WHERE = 'Where everyone is: Mina inside at the door, the cat outside';
const withWhere = (row, shot) => { const where = whereRow(shot); if (where) row.push(where); return row; };
const putName = name => { if (shelf) openShelf(''); ui.putTag($('words'), name); };
/** The last word of a name is enough: "beekeeper" means The keeper. */
export const mentions = (text, asset) => { const name = nameOf(asset).toLowerCase().split(/\s+/).at(-1); if (/\p{Script=Han}/u.test(name)) return name.length > 1 && text.includes(name); return name.length > 2 && new RegExp(`${name.replace(/[^\p{L}\p{N}]/gu, '\\$&')}(s|['’]s)?(?![\\p{L}])`, 'u').test(text.toLowerCase()); };
const bindShot = shot => list => app.bind(shot.id, list);
const looksOfShot = id => ({get: () => app.project.shot(id)?.production_plan?.looks || {}, set: (asset, list) => app.setLooks(id, asset, list)});
/** Looks for something that is not a shot yet, or for one change only: kept in the page. */
const looksHeld = (map, key) => ({get: () => map.get(key) || {}, set: (asset, list) => { const {[asset]: old, ...rest} = map.get(key) || {}; map.set(key, list.length ? {...rest, [asset]: list} : rest); drawPaper(); }});
const WHEN = [['', 'Whole shot'], ['start', 'At the start'], ['end', 'At the end']];
/** Every picture of one person, to choose which of them this shot uses, and when. */
function openLooks(id, chosen, by, leave) {
  showWindow('looks', by, () => {
    const asset = app.project.asset(id), all = chosen ? (asset?.versions || []).filter(poster).reverse() : [], list = chosen?.get()[id] || [], now = looksIn(chosen?.get(), asset), mine = list.length ? list : now.map(one => ({version: one.version.id, when: ''}));
    const save = async fresh => { await chosen.set(id, fresh); drawWindow('looks'); };
    const press = take => { const left = mine.filter(one => one.version !== take.id); return left.length < mine.length ? left.length ? save(left) : null : save([...mine, {version: take.id, when: ''}]); };
    return {title: `${nameOf(asset)} in this shot`, note: 'Pick one picture or several: another side, another mood.', size: 'large', inside: [ui.tiles({shape: 'square', list: [...all.map(take => {
      const used = now.find(one => one.version === take), called = lookName(take);
      return {id: take.id, name: called, own: !!take.look, src: picture(poster(take)), tag: take.id === asset.selected ? 'Usual' : '', on: !!used, does: () => press(take), control: used ? choose({label: `When ${called} is seen`, value: used.when, options: WHEN, does: when => save(mine.map(one => one.version === take.id ? {...one, when} : one))}) : undefined};
    }), {name: 'Another look', state: 'add', does: () => { closeWindow('looks'); starts.set(`${id}-how`, 'change'); app.select({type: 'asset', id}); setTimeout(writeHere, 80); }}]})], actions: {inside: [button({label: 'Take out of this shot', icon: 'x', does: () => { closeWindow('looks'); return leave(); }}), list.length ? button({label: 'Back to the usual', icon: 'undo', does: () => save([])}) : null].filter(Boolean)}};
  });
}
export const lookName = take => take.look || takeName(take.id);
/** An empty spot begins with the people and places of the shot before it. */
const usesOfGap = gap => { const before = app.project.edit.shots.filter(one => one.clip && end(one) <= gap.start + .02).at(-1), shot = before && app.project.shot(before.id); return gapUses.get(gap.start) || (shot ? usesOf(shot) : []); };
export const casting = () => able('clip', 'generate').find(model => model.id === choice()['clip-generate']) || able('clip', 'generate')[0];
const near = (list, [wide, tall]) => list.reduce((best, one) => Math.abs(Math.log(one[0] * one[1] / (wide * tall))) < Math.abs(Math.log(best[0] * best[1] / (wide * tall))) ? one : best);
/** The size of the next take: the film's own, or a small one that is there sooner. */
export const sizeOf = model => { const list = sizesFor(model, app.size()); return list.find(size => size.join('x') === starts.get('size')) || near(list, app.size()); };
export const filmSize = model => near(sizesFor(model, app.size()), app.size());
function sizePick(model) {
  const list = sizesFor(model, app.size()), film = near(list, app.size());
  if (list.length < 2) return null;
  const name = size => size === film ? 'Film size' : size === list[0] ? 'Quick draft' : `${size[0]} × ${size[1]}`;
  return choose({label: 'Size', note: 'takesize', value: sizeOf(model).join('x'), options: list.map(size => [size.join('x'), name(size)]), does: value => { starts.set('size', value); drawPaper(); }});
}
const soundOf = shot => starts.get(`${shot?.id || 'gap'}-sound`) || (shot && linesOf(shot).some(line => line.audio) ? 'line' : 'yes');
const soundPick = shot => model => {
  const options = [...shot && linesOf(shot).some(line => line.audio) && canDrive(model) ? [['line', 'Lips follow the line']] : [], ['yes', 'With sound'], ...canHush(model) ? [['no', 'Silent']] : []];
  return options.length > 1 ? choose({label: 'Sound', note: 'takesound', value: soundOf(shot), options, does: value => { starts.set(`${shot?.id || 'gap'}-sound`, value); drawPaper(); }}) : null;
};
const lengthNote = seconds => model => seconds > longest(model) + .05 ? note(`${model.name} makes up to ${longest(model).toFixed(1)} s.`) : null;
/** One setting of the next take: kept in the page, under a name. */
const keep = (label, about, key, value, options) => pick({label, note: about, value, options, does: fresh => { starts.set(key, fresh); drawPaper(); }});
/** What the new shot begins from: nothing, the last frame of the shot before it, or its board picture. */
const beforeOf = segment => app.project.edit.shots.filter(one => one.clip && end(one) <= segment.start + .02).at(-1);
/** The picture a clip of this shot starts from, when it has one. */
export const boardOf = shot => shot && [shot.start_picture, selectedOf(shot)?.storyboard_image, selectedOf(shot)?.reference].find(Boolean);
export const beginOf = shot => starts.get(shot?.id || 'gap') ?? (shot?.start_picture ? 'board' : '');
function startRow(segment, shot) {
  const board = boardOf(shot), options = [['', 'Fresh'], ...beforeOf(segment) ? [['before', 'Where the last shot ends']] : [], ...board ? [['board', 'Its first picture']] : []];
  return options.length > 1 ? keep('Begin from', 'begin', shot?.id || 'gap', beginOf(shot), options) : null;
}
/** The still pictures a clip can be led to: other pictures of this shot, and the first picture of any shot. */
function stillsFor(shot) {
  const own = (shot.versions || []).filter(take => poster(take) && poster(take) !== boardOf(shot)).map(take => [poster(take), take.video ? `Start of ${takeName(take.id).toLowerCase()}` : `Its picture, ${takeName(take.id).toLowerCase()}`]);
  const others = app.project.edit.shots.filter(one => one.id !== shot.id).map(one => [app.project.shot(one.id)?.start_picture || app.project.versionOf(one)?.image, `Start of shot ${app.project.edit.shots.indexOf(one) + 1}`]);
  return own.concat(others).filter(([path], index, all) => path && all.findIndex(([one]) => one === path) === index);
}
const stillRow = (shot, name, label, about, able) => model => { const list = stillsFor(shot); return list.length && able(model) ? keep(label, about, `${shot.id}-${name}`, starts.get(`${shot.id}-${name}`) || '', [['', name === 'end' ? 'Ends freely' : 'Nothing'], ...list]) : null; };
/** Another clip whose movement and camera the new take follows. */
const guideOf = (segment, shot) => {
  const chosen = starts.get(`${shot.id}-guide`) || '', one = app.project.edit.shots.find(part => part._key === chosen);
  if (one?.clip) { const from = one.clip_in || 0; return {path: one.clip, part: [from, from + Math.min(14.3, Math.max(1, one.duration * (one.speed || 1)))]}; }
  return chosen.includes('/') ? {path: chosen, part: [0, 14.3]} : null;
};
const guideRow = (segment, shot) => model => {
  if (!canFollow(model)) return null;
  const chosen = starts.get(`${shot.id}-guide`) || '', list = app.project.edit.shots.filter(one => one.clip).map(one => [one._key, one === segment ? 'This take' : `Shot ${app.project.edit.shots.indexOf(one) + 1}`]);
  return pick({label: 'Moves like', note: 'moveslike', value: chosen, options: [['', 'Nothing'], ...list, ...chosen.includes('/') ? [[chosen, 'Your clip']] : [], ['file', 'A clip of yours']], does: async value => { starts.set(`${shot.id}-guide`, value === 'file' ? await app.importGuide(shot) || '' : value); drawPaper(); }});
};
const likeRow = shot => model => { const voices = app.project.manifest.assets.filter(asset => asset.kind === 'voice' && !asset.hidden); return voices.length && canSoundLike(model) && usesOf(shot).length && soundOf(shot) === 'yes' ? keep('Voice like', 'voicelike', `${shot.id}-like`, starts.get(`${shot.id}-like`) || '', [['', 'Any voice'], ...voices.map(asset => [asset.id, nameOf(asset)])]) : null; };
const luckRow = (shot, version) => version?.provenance?.seed !== undefined ? keep('Chance', 'chance', `${shot.id}-luck`, starts.get(`${shot.id}-luck`) || '', [['', 'New each time'], ['same', 'The same as this take']]) : null;
const fastRow = shot => model => model.can.fast_mode ? keep('Steps', 'faststeps', `${shot.id}-fast`, starts.get(`${shot.id}-fast`) || '', [['', 'All'], ['fast', 'Half, quicker']]) : null;
/** Everything chosen for the next take of a shot. */
const howFor = (segment, shot, version, model) => ({begin: beginOf(shot), finish: starts.get(`${shot.id}-end`) || '', passes: starts.get(`${shot.id}-pass`) || '', guide: guideOf(segment, shot), like: starts.get(`${shot.id}-like`) || '', sound: soundOf(shot), count: countOf(`${shot.id}-new`), size: sizeOf(model), fast: !!starts.get(`${shot.id}-fast`), ...starts.get(`${shot.id}-luck`) === 'same' ? {seed: version?.provenance?.seed} : {}});
const lasting = (segment, shot, version) => async model => { const how = howFor(segment, shot, version, model), one = await secondsFor(model, 'generate', {size: how.size, seconds: segment.duration * (segment.speed || 1), silent: how.sound === 'no', fast: how.fast, pictures: canCast(model) ? usesOf(shot).flatMap(id => looksIn(shot.production_plan?.looks, app.project.asset(id))).length : 0, frames: [how.begin, how.finish, how.passes].filter(Boolean).length, clips: how.guide ? [how.guide.part[1] - how.guide.part[0]] : [], words: words.get(`${shot.id}-new`) || version?.prompt || ''}); return one && one * how.count; };
const COUNTS = [[1, 'One'], [2, 'Two'], [3, 'Three'], [4, 'Four']], countOf = id => Number(starts.get(`${id}-count`) || 1);
const countRow = id => keep('How many', 'howmany', `${id}-count`, countOf(id), COUNTS);
/** What a first picture is drawn into: the shot's place, or the first picture of another shot. */
function baseRow(shot) {
  const others = app.project.edit.shots.map((one, index) => [one.id, one.id === shot.id ? 'Its own first picture' : `First picture of shot ${index + 1}`]).filter(([id], index, all) => app.project.shot(id)?.start_picture && all.findIndex(([one]) => one === id) === index);
  return others.length ? keep('Drawn into', 'drawninto', `${shot.id}-base`, starts.get(`${shot.id}-base`) || '', [['', 'Its place'], ...others]) : null;
}

// ---- What can be done with a shot. A way that no model on the server knows is not offered ------------------------------
const knows = {change: () => changers().length, extend: () => able('clip', 'extend').length, sound: () => able('clip', 'video_to_audio').length};
function shotWays(segment) {
  if (app.side === 'fix') return ui.about({icon: 'cut', label: 'Repair this part', says: 'Drag the edges of the marked part to a good picture on each side. Only what is between them is filmed again.', action: button({id: 'fixed', label: 'Back to the notes', icon: 'left', size: 'small', does: () => app.repair(false)})});
  const piece = !!segment.clip && (app.isPiece(segment) || mode === 'redo' && app.wholePiece(segment)), all = segment.clip ? SHOT.filter(way => app.offline || (knows[way.id]?.() ?? true)) : [{...SHOT[0], label: 'Film it', says: 'Films the shot from your words.'}];
  return ui.modes({label: 'What to do', value: mode, options: [...all, FRAME].map(way => way.id === 'redo' && piece ? {...way, says: 'Films this piece again, between these two frames.'} : way), does: value => { shelf = ''; app.setMode(segment, value); }});
}
const only = way => ui.modes({label: 'What to do', value: way.id, options: [way]});
function gapPaper(gap) {
  const id = `gap${gap.start}`, tied = () => usesOfGap(gap);
  return writer({id, ways: only({...SHOT[0], label: 'Film it', says: 'Fills this empty spot with a new shot, from your words.'}), kind: 'clip', does: 'generate', hint: 'She opens the door and the snow blows in', uses: bindings(tied(), list => { gapUses.set(gap.start, list); drawPaper(); }, casting(), id, '', false, looksHeld(gapLooks, gap.start)), inline: [sizePick, soundPick(null)], extra: () => [startRow(gap), lengthNote(gap.duration)],
    helps: [button({label: 'Keep the words for later', folds: true, icon: 'text', note: 'later', does: () => app.keepWords(gap)}), button({id: 'close-gap', label: 'Close the gap', folds: true, icon: 'close-gap', note: 'closegap', does: () => app.closeGap(gap)})],
    button: {label: 'Make this shot', async does(text, model) { const uses = tied(), how = {begin: starts.get('gap') || '', sound: soundOf(null), size: sizeOf(model)}, segment = await app.fill(gap, text, uses); gapUses.delete(gap.start); await app.makeShot(segment, text, model, how); }}});
}
/** Lay the words on the timeline without making anything. */
export const wordsOfGap = gap => { const id = `gap${gap.start}`, text = (words.get(id) || '').trim(); words.delete(id); const looks = gapLooks.get(gap.start) || {}; gapLooks.delete(gap.start); return [text, usesOfGap(gap), looks]; };
export const setMode = value => { mode = value; closeWindow('settings'); };
const LONGER = [[3, '3 s'], [5, '5 s'], [8, '8 s'], [12, '12 s']];
const changing = new Map();   // who else goes into a change, by shot
/** One frame of a clip, for a chip or a card. */
const stills = new Map();
export function frameOf(path, second) {
  const node = el('img', {alt: '', draggable: false}), id = `${path}:${second}`;
  attempt(async () => { const media = await app.project.media(path); if (!media) return; if (!stills.has(id)) stills.set(id, frames(media.blob, [Math.max(0, Math.round(second * FPS))]).then(([still]) => URL.createObjectURL(still))); node.src = await stills.get(id); });
  return node;
}
function shotPaper({key}) {
  const {project} = app, segment = project.edit.shots.find(one => one._key === key), shot = segment && project.shot(segment.id);
  if (!segment) return null;
  if (!shot) return paper({words: note(`${segment.id} is on the timeline but not in project.json.`)});
  const version = app.tried({owner: shot}) || project.versionOf(segment), made = !!segment.clip, part = app.part();
  if (!made && mode !== 'frame') mode = 'new';
  const id = `${shot.id}-${mode}`, start = made ? written(project, version) || shot.purpose || '' : shot.purpose || '', long = segment.duration * (segment.speed || 1), both = {id, ways: shotWays(segment), kind: 'clip'};
  const media = project.files.get(segment.clip), clipSize = media?.wide ? [media.wide, media.tall] : app.size(), clipFile = button({label: 'Use a clip of yours', folds: true, icon: 'folder', does: () => app.importClip(segment)});
  const papers = {
    new: () => writer({...both, start, does: 'generate', hint: made ? 'Describe the new take' : 'She opens the door and the snow blows in', kept: made ? null : text => project.updateShot(shot.id, 'purpose', one => { one.purpose = text; }),
      uses: withWhere(bindings(usesOf(shot), bindShot(shot), casting(), id, start, beginOf(shot) === 'board', looksOfShot(shot.id)), shot), inline: [sizePick, soundPick(shot)], time: lasting(segment, shot, version), helps: [clipFile],
      extra: () => [startRow(segment, shot), stillRow(shot, 'pass', 'Passes', 'passes', canPass), stillRow(shot, 'end', 'Ends on', 'endon', canEnd), guideRow(segment, shot), likeRow(shot), countRow(`${shot.id}-new`), luckRow(shot, version), fastRow(shot), lengthNote(long)],
      button: {label: made ? 'Make a take' : 'Make this shot', does: (text, model) => app.makeShot(segment, text, model, howFor(segment, shot, version, model))}}),
    change: () => { const who = changing.get(shot.id) || []; return writer({...both, does: 'edit', hint: 'Make it night, with the lamps on', uses: bindings(who, list => { changing.set(shot.id, list); drawPaper(); }, null, id, '', true, looksHeld(changeLooks, shot.id)), time: model => secondsFor(model, 'edit', {size: clipSize, seconds: long, source: long, pictures: who.length}), button: {label: 'Change it', does: (text, model) => app.changeClip(segment, text, model, who, changeLooks.get(shot.id))}}); },
    redo: () => { const open = starts.get(`${shot.id}-land`) === 'open'; return writer({...both, does: 'generate', hint: 'What should happen there instead?', uses: [part && ui.between({first: frameOf(segment.clip, part.from), last: open ? null : frameOf(segment.clip, part.to - 1 / FPS), shape: clipSize, words: el('span', {id: 'part-reading', className: 'ui-note'}, readingOf(part, segment)), note: 'between'})],
      inline: [choose({label: 'How it ends', note: 'meets', value: open ? 'open' : '', options: [['', 'Meets the next frame'], ['open', 'Ends freely']], does: value => { starts.set(`${shot.id}-land`, value); drawPaper(); }})], time: model => part && secondsFor(model, 'generate', {size: clipSize, seconds: part.to - part.from, silent: true, frames: 2}),
      button: {label: 'Redo this part', does: (text, model) => app.redoPart(segment, text, model, open)}}); },
    extend: () => { const more = Number(starts.get(`${shot.id}-more`) || 3); return writer({...both, does: 'extend', hint: 'What happens next?', inline: [choose({label: 'How much more', note: 'howmuch', value: more, options: LONGER.map(([seconds, name]) => [seconds, `${name} more`]), does: value => { starts.set(`${shot.id}-more`, value); drawPaper(); }})], extra: () => [stillRow(shot, 'end', 'Ends on', 'endon', canEnd)], time: model => secondsFor(model, 'extend', {size: clipSize, seconds: more, source: Math.min(6, long)}), button: {label: 'Keep going', does: (text, model) => app.keepGoing(segment, text, model, more, starts.get(`${shot.id}-end`) || '')}}); },
    sound: () => writer({...both, does: 'video_to_audio', hint: 'Rain on a tin roof, distant thunder', time: model => secondsFor(model, 'video_to_audio', {size: clipSize, seconds: long, source: long}), button: {label: 'Give it sound', does: (text, model) => app.newSound(segment, text, model)}}),
    frame: () => writer({...both, start: shot.purpose || '', kind: 'picture', does: 'edit', hint: 'The moment the shot begins', uses: withWhere(bindings(usesOf(shot), bindShot(shot), null, id, shot.purpose || '', false, looksOfShot(shot.id)), shot), extra: () => [baseRow(shot), countRow(id)], button: {label: 'Draw the first picture', does: (text, model) => app.makeFrame(segment, text, model, starts.get(`${shot.id}-base`) || '', countOf(id))}}),
  };
  return (papers[mode] || papers.new)();
}
/** Where the marked part is, in the seconds of the film: the same numbers as above the timeline. */
export const readingOf = (part, segment) => { const at = second => (segment.start + (second - (segment.clip_in || 0)) / (segment.speed || 1)).toFixed(1); return `${at(part.from)} to ${at(part.to)} s`; };
/** What the film asks for next: shots that show someone as they were, new takes that wait, and drafts that still play. */
/** Shots that wait to be filmed, and those in them who have no picture yet. */
export function undrawn() {
  const {project} = app, open = project.edit.shots.filter(one => !one.clip && project.shot(one.id)?.purpose), used = new Set(open.flatMap(one => usesOf(project.shot(one.id))));
  return {open, cast: project.manifest.assets.filter(asset => used.has(asset.id) && !asset.hidden && !poster(selectedOf(asset)))};
}
const listed = names => names.length < 3 ? names.join(' and ') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
/** What to do after the plan, one step at a time: pictures of everyone first, then the shots. */
function nextStep() {
  if (app.offline || !app.asked) return null;
  const {project} = app, {open, cast} = undrawn(), bare = cast.filter(asset => !app.jobOf(asset.id));
  if (bare.length) return [`${bare.length > 3 ? `${bare.length} people, places and things have` : `${listed(bare.map(nameOf))} ${bare.length > 1 ? 'have' : 'has'}`} no picture yet.`, bare.length > 1 ? `Make ${bare.length} pictures` : 'Make the picture', () => app.drawCast(bare)];
  const waits = cast.length ? [] : open.filter(one => !app.jobFor(one) && !waitsForYou(project.shot(one.id)));   // the shots wait until everyone has a picture
  return waits.length ? [`${waits.length} ${waits.length === 1 ? 'shot is' : 'shots are'} not filmed yet.`, waits.length > 1 ? `Make ${waits.length} quick drafts` : 'Make a quick draft', () => app.draftShots(waits)] : null;
}
const numbers = list => { const all = list.map(one => app.project.edit.shots.indexOf(one) + 1); return `Shot${all.length > 1 ? 's' : ''} ${all.join(', ')}`; };
const later = one => { const shot = app.project.shot(one.id); return shot.versions.filter(take => take.video && take.id > (app.project.versionOf(one)?.id || '')); };
/** A take that was really made with the new picture, and waits. */
const waits = one => later(one).filter(take => app.project.changed(app.project.versionOf(one)).every(({owner, to}) => (take.inputs || []).some(input => (input.asset_id || input.shot_id) === owner.id && input.version === to))).at(-1);
/** Said where the picture was changed: which shots were filmed with an earlier one. */
function filmedBefore(asset) {
  const {project} = app, shots = project.edit.shots.filter(one => one.clip && project.shot(one.id) && project.changed(project.versionOf(one)).some(({owner}) => owner === asset)), ready = shots.filter(waits), old = shots.filter(one => !waits(one) && !app.jobFor(one));
  const list = ready.length ? ready : old;
  if (!list.length || app.offline) return null;
  return ui.notice({id: 'renew', kind: 'quiet', text: `${numbers(list)} ${list.length > 1 ? 'use' : 'uses'} an earlier picture.`, action: button({label: ready.length ? 'Compare with the new takes' : 'Film again with this one', size: 'small', async does() { if (ready.length) return app.compare(ready.map(one => ({key: one._key, take: waits(one)})), nameOf(asset)); for (const one of old) await app.remake(one); }})});
}
/** What the film asks for next, in the bar. */
export function drawNews() {
  const {project} = app, box = $('news'), shots = project.edit.shots.filter(one => one.clip && project.shot(one.id)), drafts = shots.filter(one => project.versionOf(one)?.draft && project.versionOf(one).recipe && !app.jobFor(one) && !later(one).some(take => !take.draft));
  const news = drafts.length && !app.offline ? [`${numbers(drafts)} play${drafts.length > 1 ? '' : 's'} a quick draft.`, drafts.length > 1 ? 'Make them full size' : 'Make it full size', async () => { for (const one of drafts) await app.fullSize(one); }] : nextStep(), key = news ? news.slice(0, 2).join() : '';
  box.hidden = !news;
  box.act = news?.[2];
  if (box.dataset.said === key) return;
  box.dataset.said = key;
  box.replaceChildren(...news ? [el('span', {className: 'ui-note', title: news[0]}, news[0]), button({label: news[1], does: () => box.act()})] : []);
}
function assetPaper({id}) {
  const {project} = app, asset = project.asset(id);
  if (!asset) return null;
  const change = act => project.update(manifest => act(manifest.assets.find(one => one.id === id))), from = poster(selectedOf(asset));
  const name = () => named('Name', field({label: 'Name', hint: 'Name', value: asset.label || '', does: label => app.nameAsset(id, label)}), 'Write this name in a shot, and the editor offers to put them in.'), about = text => change(one => { one.description = text; });
  if (asset.kind === 'voice') return voicePaper(asset, name, about);
  if (asset.kind === 'music') return songPaper(asset);
  const how = from ? starts.get(`${id}-how`) || 'change' : 'over', change1 = how === 'change';
  const details = () => [name(), named('Always', field({label: 'Description', lines: 'many', hint: 'What must stay the same every time', value: asset.description || '', does: about}), 'about'),
    asset.kind === 'character' ? named('Sounds like', field({label: 'Sounds like', lines: 'many', hint: 'Woman of 27, light clear voice, Taiwanese Mandarin accent', value: asset.voice_description || '', does: text => change(one => { one.voice_description = text; })}), 'soundslike') : null];
  return writer({id: `${id}-${how}`, ways: from ? ui.modes({label: 'What to do', value: how, options: PERSON, does: value => { shelf = ''; starts.set(`${id}-how`, value); drawPaper(); writeHere(); }}) : only({...PERSON[1], label: 'Make its picture', says: 'Makes a picture from your words. Every shot it is in follows this picture.', how: {...PERSON[1].how, expect: 'One picture. Make others and keep the best.'}}), news: filmedBefore(asset), keeps: true, start: change1 ? '' : asset.description || '', kind: 'picture', does: change1 ? 'edit' : 'generate', name: 'Name and details', extra: details, helps: [button({label: 'Use a file', folds: true, icon: 'folder', note: 'file', does: () => app.importPicture(asset)})],
    hint: change1 ? {character: 'Angry, seen from the side. Everything else stays.', setting: 'Make it dusk, with lamps lit. Everything else stays.'}[asset.kind] || 'Paint it red. Everything else stays.' : 'What does it look like?', button: {label: change1 ? 'Change it' : 'Make the picture', does: (text, model) => app.makePicture(asset, text, model, change1 ? from : '', !!from)}});
}
const lengths = new Map();   // how long each recording is, once it was read
function lengthOf(path) {
  if (path && !lengths.has(path)) { lengths.set(path, 0); attempt(async () => { lengths.set(path, (await sound(app.project, path))?.duration || 0); drawPaper(); }); }
  return lengths.get(path) || 0;
}
/** A voice to copy: whose it is, which part of a long recording is copied, and the words said there. */
function voicePaper(asset, name, about) {
  const now = selectedOf(asset), path = now?.reference_audio || now?.audio, models = able('voice', 'clone'), reader = models.find(readsWords), partIn = version => partOfSample(version, lengthOf(path), models), part = now && partIn(now), words = now ? wordsOfSample(now, part) : '';
  const change = act => app.project.updateOne('assets', asset.id, 'versions', one => act(one.versions.find(version => version.id === now.id))), move = to => change(version => { const held = partIn(version); movePart(version, {...held, from: Math.min(held.from, held.last + held.seconds - (to.seconds || held.seconds)), ...to}); });   // read again each time, because the window can be older than the last change
  const rows = () => [name(),
    part && ui.slider({label: 'Copies from', note: 'copyfrom', value: part.from, from: 0, to: part.last, step: .1, shows: from => `${from.toFixed(1)} s`, does: from => move({from})}),
    part && ui.slider({label: 'Copies for', note: 'copyfor', value: part.seconds, from: part.least, to: part.longest, step: .1, shows: seconds => `${seconds.toFixed(1)} s`, does: seconds => move({seconds})}),
    part && button({label: 'Hear this part', icon: 'play', does: () => listenTo(path, part.from, part.from + part.seconds)}),
    path && named(part ? 'Words in this part' : 'Words in the recording', field({label: part ? 'Words in this part' : 'Words in the recording', lines: 'many', rows: 3, hint: 'Exactly what is said, word for word', value: words, does: text => change(version => writeWords(version, partIn(version), text.trim()))}), 'samplewords')];
  const missing = path && reader && !words.trim() && note(part ? 'This recording is long. Pick the part to copy and write its words in Voice settings.' : `${reader.name} needs the words said in this recording. Write them in Voice settings.`);
  return paper({modes: ui.about({icon: 'voice', label: nameOf(asset), own: true, says: 'Spoken lines can copy this voice.'}), uses: missing ? [missing] : [], words: field({id: 'words', label: 'Description', lines: 'many', hint: 'Whose voice it is, and how it sounds', value: asset.description || '', does: about}), settings: [settingsButton(rows, {name: 'Voice settings', text: 'What spoken lines copy from this voice.'})]});
}
/** A field with its name above it, for a window. */
const named = (name, control, about) => stack({gap: 'close', note: about, inside: [label(name), control]});
/** Music: what it sounds like, how long, and every take to hear. */
function songPaper(asset) {
  const {project} = app, id = `${asset.id}-song`, takes = (asset.versions || []).filter(take => take.audio).reverse(), film = Math.max(15, Math.ceil(project.length) + 2), lyrics = `${id}-lyrics`;
  return writer({id, ways: only(SONG), start: takes[0]?.prompt || '', kind: 'song', does: 'generate', hint: 'Light and playful, plucked strings and brushes, 112 beats a minute, a clear ending', name: 'Name and words',
    helps: takes.length ? [button({label: 'Put it in the film', folds: true, icon: 'tray-arrow', note: 'putsong', does: () => app.addSound(selectedOf(asset).audio, true)})] : [],
    inline: [countChoice(id)],
    extra: () => [named('Name', field({label: 'Name', hint: 'Name', value: asset.label || '', does: label => app.nameAsset(asset.id, label)}), 'Also the name of its folder.'), model => canLast(model) ? ui.setting({label: 'How long', note: 'songlength', control: ui.number({label: 'How long', unit: 's', value: starts.get(`${id}-long`) || film, does: value => { starts.set(`${id}-long`, Math.max(5, Math.min(300, value || film))); }})}) : null, named('Sung words', field({label: 'Sung words', lines: 'many', rows: 3, hint: 'Leave it empty for music without singing', value: words.get(lyrics) || '', does: text => { words.set(lyrics, text); }}), 'sung')],
    button: {label: 'Make the music', does: (text, model) => app.makeSong(asset, text, model, {seconds: Number(starts.get(`${id}-long`)) || film, lyrics: words.get(lyrics) || '', count: countOf(id)})}});
}
const countChoice = id => choose({label: 'How many', note: 'howmany', value: countOf(id), options: [[1, 'One take'], [2, 'Two takes'], [3, 'Three takes'], [4, 'Four takes']], does: value => { starts.set(`${id}-count`, value); }});
/** How the one who speaks sounds. It stands with the person, so all their lines get the same voice words. */
const personOf = name => name?.trim() && app.project.manifest.assets.find(asset => asset.kind === 'character' && nameOf(asset).toLowerCase() === name.trim().toLowerCase());
export const soundOfPerson = name => personOf(name)?.voice_description || '';
function linePaper(picked) {
  const {project} = app, shot = project.shot(picked.shot), spoken = linesOf(shot).find(one => one.at === picked.at);
  if (!spoken) return null;
  const change = act => project.updateShot(shot.id, 'dialogue', one => act(linesOf(one).find(mine => mine.at === picked.at))), job = app.works.jobs.find(one => one.type === 'line' && one.owner === spoken.asset_id);
  const person = personOf(spoken.speaker), voices = project.manifest.assets.filter(asset => asset.kind === 'voice' && !asset.hidden), speaker = speakers().find(model => model.id === choice()['voice-line']) || speakers()[0];
  const loud = spoken.audio && !spoken.in_clip && {gain: spoken.gain, path: spoken.audio, kind: 'voice', change: gain => change(one => { one.gain = gain; })};
  const nobody = !spoken.voice && !spoken.direction?.trim() && !person?.voice_description?.trim();
  return paper({modes: only(LINE), uses: nobody ? [note('Nobody has said how this voice sounds, so the model picks any voice.')] : [], words: field({id: 'words', label: 'Says', lines: 'many', hint: 'What they say', value: spoken.line || '', does: text => change(one => { one.line = text; })}),
    settings: [field({label: 'Who', short: true, hint: 'Who says it', list: 'people', value: spoken.speaker || '', does: speaker => change(one => { one.speaker = speaker; })}), field({label: 'How', hint: 'How: warm and quiet', value: spoken.direction || '', does: text => change(one => { one.direction = text; })}), settingsButton(() => [
      person && !spoken.voice ? named('Sounds like', field({label: 'Sounds like', lines: 'many', hint: 'Woman of 27, light clear voice, Taiwanese Mandarin accent', value: person.voice_description || '', does: text => project.update(manifest => { manifest.assets.find(one => one.id === person.id).voice_description = text; })}), 'soundslike') : null,
      voices.length ? pick({label: 'Voice', note: 'voice', value: spoken.voice || '', options: [['', 'From how it is said'], ...voices.map(voice => [voice.id, nameOf(voice)])], does: voice => change(one => { one.voice = voice; })}) : null,
      speakers().length ? modelPick(speakers(), speaker.id, 'voice-line') : null,
      spoken.audio ? pick({label: 'You hear', note: 'heard', value: spoken.in_clip ? 'clip' : 'line', options: [['line', 'This recording'], ['clip', 'The clip itself']], does: value => change(one => { if (value === 'clip') one.in_clip = true; else delete one.in_clip; })}) : null,
      loud ? levelRow(loud) : null], {text: 'How this line sounds.', actions: loud && levelButton(loud)})],
    helps: spoken.line?.trim() ? [button({label: 'Show it as a subtitle', folds: true, icon: 'text', note: 'subtitle', does: () => app.addSubtitle(picked)})] : [],
    make: button({id: 'make', kind: 'make', label: spoken.audio ? 'Record it again' : 'Record it', note: 'record', off: !(spoken.line?.trim() && speakers().length) || job?.state === 'working', does: () => app.recordLine(shot, picked.at, speaker.id)})});
}
function titlePaper({key}) {
  const {project} = app, title = project.edit.titles.find(one => one._key === key), set = (name, value) => project.change(() => { title[name] = value; });
  if (!title) return null;
  const modes = ui.about(title.subtitle ? {icon: 'text', label: 'Subtitle', says: 'What is said, written on the picture.'} : {icon: 'title', label: 'Title', says: 'Words that stand on the picture.'});
  if (title.image) return paper({modes, words: note('This title is a picture file.')});
  return paper({modes, words: field({id: 'words', label: 'Text', lines: 'many', hint: 'What it says', value: title.text || '', types: text => app.typeTitle(key, text), does: text => { app.typeTitle(key, null); return set('text', text); }}),
    settings: [stack({gap: 'normal', inside: [
      ui.setting({label: 'Size', note: 'size', control: ui.segments({label: 'Size', value: title.size || 'medium', options: [['small', 'Small'], ['medium', 'Regular'], ['large', 'Large']], does: size => set('size', size)})}),
      ui.setting({label: 'Position', note: 'place', control: ui.segments({label: 'Position', value: title.place || 'middle', options: [['top', 'Top'], ['middle', 'Middle'], ['bottom', 'Bottom']], does: place => set('place', place)})}), ...factsParts().inside]})], helps: [button({label: 'Start at the playhead', icon: 'tray-arrow', does: () => app.startHere('titles', key)})]});
}
const soundPaper = ({key}) => {
  const song = songOf(key), sound = app.project.edit.sounds.find(one => one._key === key), {inside, actions} = factsParts() || {};
  return sound ? paper({modes: ui.about({icon: 'music', label: titleOf(sound.path), own: true, says: 'How it plays in the film.'}), words: inside[0], helps: song ? [button({label: 'Another take', icon: 'music', does: () => app.select({type: 'asset', id: song.id})})] : [], make: actions?.inside[0]}) : null;
};
/** Someone dropped on the box goes into the shot. */
export const takeDrop = id => dropped && attempt(() => dropped(id));

// ---- In the middle: a spot with no picture yet, between its neighbours ------------------------------------------------
const second = value => value.toFixed(1);
const echo = tagged => { const text = bare(app.project, tagged), node = $('spot').querySelector('[data-hint]'); if (node) node.textContent = text || node.dataset.hint; };
/** The empty spot as a card with your words on it, the last picture before it and the first one after it. */
export function drawSpot() {
  const {project} = app, picked = app.picked(), segment = picked?.type === 'shot' ? project.edit.shots.find(one => one._key === picked.key) : picked?.type === 'gap' ? picked : picked?.type === 'line' ? project.edit.shots.find(one => one.id === picked.shot) : null, spot = $('spot');
  const asset = picked?.type === 'asset' && project.asset(picked.id), blank = asset && !heard(asset) && !poster(selectedOf(asset));
  if (!blank && (!segment || segment.clip)) { spot.replaceChildren(); return; }
  const shot = segment && project.shot(segment.id), job = segment ? app.jobFor(segment) : app.jobOf(asset.id), working = job?.state === 'working', key = shot?.id || 'gap', on = starts.get(key) === 'before', id = asset ? `${asset.id}-over` : shot ? `${shot.id}-new` : `gap${segment.start}`;
  const text = working ? bare(project, job.text) : words.get(id) ?? (asset ? asset.description : shot?.purpose) ?? '', hint = asset ? 'No picture yet. Say what it looks like, or drop a picture here.' : 'Write what happens here';
  const before = segment && beforeOf(segment), after = segment && project.edit.shots.find(one => one.clip && one.start >= segment.start + segment.duration - .02), still = shot?.start_picture;
  const said = el('span', {translate: !text, data: {hint}}, bare(project, text) || hint), below = working ? ui.progress({text: doingNow(job), share: shareOf(job)}) : null;
  if (below) { below.classList.add('stepping'); below.steps = () => { const now = newest(job); below.now({text: doingNow(now), share: now.progress?.total ? shareOf(now) : undefined, left: now.began ? clock((Date.now() - now.began) / 1000) : ''}); }; }
  const at = (one, last) => frameOf(one.clip, last ? (one.clip_in || 0) + one.duration * (one.speed || 1) - 2 / FPS : one.clip_in || 0);
  spot.dataset.sides = [before, after].filter(Boolean).length;
  spot.replaceChildren(...[
    before && ui.still({name: 'Go on from here', src: at(before, true), badge: on ? 'Goes on from here' : 'Go on from here', on, note: {name: 'The shot before', text: 'Press it to start the new shot from exactly this picture, so the two run on without a jump.'}, does: () => { if (working) return; starts.set(key, on ? '' : 'before'); drawPaper(); }}),
    ui.still({name: hint, state: 'words', src: still ? picture(still, {whole: true}) : undefined, words: stack({gap: 'normal', inside: [said, below || (segment ? label(`${second(segment.duration)} s`) : null)]}), does: writeHere}),
    after && ui.still({name: 'The shot after', src: at(after, false), badge: 'Then this', does: () => app.take({type: 'shot', key: after._key})})].filter(Boolean));
}

// ---- The windows of the desk -----------------------------------------------------------------------------------------
/** The numbers of the thing in hand. Null when it has none. */
export function factsParts() {
  const {project} = app, picked = app.picked(), cut = project.edit;
  const seconds = (label, about, value, does, from) => ui.setting({label, note: about, control: ui.number({label, value: Number(value.toFixed(2)), step: .25, unit: 's', from, does})});
  let sets = null;
  const level = (one, facts) => { const how = {...facts, change: gain => project.change(() => { one.gain = gain; })}; sets = levelButton(how); return levelRow(how); };
  const segment = picked?.type === 'shot' && cut.shots.find(one => one._key === picked.key), sound = picked?.type === 'sound' && cut.sounds.find(one => one._key === picked.key), title = picked?.type === 'title' && cut.titles.find(one => one._key === picked.key);
  const rows = [
    segment && seconds('Length', 'length', segment.duration, value => app.setLength(segment, value), .25),
    segment?.clip && pick({label: 'Speed', note: 'speed', value: segment.speed || 1, options: [[.25, '25%'], [.5, '50%'], [.75, '75%'], [1, '100%'], [1.5, '150%'], [2, '200%']], does: value => app.setSpeed(segment, Number(value))}),
    segment?.clip && slipRow(segment),
    segment?.clip && level(segment, {...partOf(segment), ...linesOf(project.shot(segment.id)).some(line => line.in_clip) ? {kind: 'voice'} : {}}),
    ...segment?.clip ? joinRows(segment) : [],
    sound && seconds('Starts at', 'starts', sound.at, value => project.change(() => { sound.at = Math.max(0, value); }), 0), sound && level(sound, {gain: sound.gain, path: sound.path, kind: 'music', from: sound.from}), ...sound ? soundRows(sound) : [],
    title && seconds('Starts at', 'starts', title.start, value => project.change(() => { const long = title.end - title.start; title.start = Math.max(0, value); title.end = title.start + long; }), 0),
    title && seconds('Length', 'Seconds the title stays on the picture.', title.end - title.start, value => project.change(() => { title.end = title.start + Math.max(.25, value); }), .25),
  ].filter(Boolean);
  return rows.length ? {title: 'Adjust', inside: [stack({gap: 'normal', inside: rows})], ...sets ? {actions: {inside: [sets]}} : {}} : null;
}
/** Has the thing in hand any numbers to set? */
export const hasFacts = () => app.picked()?.type === 'shot';   // a title and a sound have few numbers, so those stand in the box
/** The sizes the video model makes in the shape of this film. */
function sizesOf([wide, tall]) {
  const mine = `${wide}x${tall}`, found = (casting()?.can.shapes || []).filter(shape => Math.abs(shape.width / shape.height - wide / tall) < .06 && shape.width * shape.height >= 250000).map(({width, height}) => `${width}x${height}`);
  return [...new Set([...found, mine])].map(size => [size, size.replace('x', ' × ')]);
}
/** The film itself: its name, its story, and what was exported. */
export function filmParts() {
  const {project} = app, {manifest} = project, [wide, tall] = app.size(), exports = manifest.exports || [];
  return {title: 'This film', note: `${clock(project.length)}, ${FPS} frames a second`, inside: [
    named('Name', field({label: 'Name of the film', value: manifest.title || '', does: title => project.update(one => { one.title = title; })}), 'Also used for the exported file.'),
    named('Story', field({label: 'Story', lines: 'many', rows: 4, hint: 'What the film is about', value: manifest.brief || '', does: brief => project.update(one => { one.brief = brief; })}), 'What the film is about. Agents working in the folder read it too.'),
    pick({label: 'Picture', note: 'filmsize', value: `${wide}x${tall}`, options: sizesOf([wide, tall]), does: value => { const [width, height] = value.split('x').map(Number); return project.update(one => { (one.settings ||= {}).film_size = {width, height}; }); }}),
    ...exports.length ? [stack({gap: 'normal', inside: [heading('Exports'), ...[...exports].sort((one, two) => two.path.localeCompare(one.path, 'en', {numeric: true})).slice(0, 4).map(one => ui.entry({name: one.path.split('/').pop(), end: ui.iconButton({icon: 'download', label: 'Save a copy to your downloads', size: 'small', does: () => app.saveCopy(one.path)})}))]})] : []]};
}
const STEPS = [['Write', 'One line for each shot. An empty spot on the timeline works too.'], ['Cast', 'Give people and places a picture, and drag them onto shots. They look the same every time.'], ['Make', 'Make a take, then another. Keep the best one.'], ['Fix', 'Split a shot before and after a bad moment. Press the piece, and say what should happen instead.'], ['Cut', 'Drag edges to trim, move shots, add titles, lines and music. Then export.'], ['Hand over', 'An agent that works in this folder sees what you change. Press the robot at the top to leave it notes, and follow its work there too.']];
const HOTKEYS = [['Space', 'Play or pause'], ['← →', 'One frame, with Shift one second'], ['↑ ↓', 'Previous or next cut'], ['S', 'Split at the playhead'], ['⌥ drag', 'Slide a clip under its cuts'], ['Delete', 'Delete, with Shift the other way'], ['⌘Z', 'Undo, with Shift redo'], ['+ −', 'Zoom the timeline'], ['0', 'Show the whole film'], ['N', 'Snapping on or off'], ['⌘ Return', 'Make what you wrote']];
export const guideParts = () => ({title: 'How a film is made here', note: 'Right-click anything for what you can do with it. Rest on a control to read what it is for.', size: 'wide', inside: [ui.columns({inside: [
  stack({inside: [heading('Steps'), ...STEPS.map(([name, does]) => stack({gap: 'close', inside: [say(name), note(does)]}))]}), stack({inside: [heading('Keys'), ui.keys({list: HOTKEYS})]})]})]});
