// The editor: opens a production, wires the parts together, and holds every action a person can take.
import '../i18n.js';
import './screen.js';
import {$, attempt, el, icon, toast} from './dom.js';
import {desk, named} from './desk.js';
import {Folder, sha256} from './folder.js';
import {askFilm, planStory} from './story.js';
import {waitsForYou, removed, FPS, Project, create, end, linesOf, looksIn, newKey, placed, recent, selectedOf, snap} from './project.js';
import {Player, render} from './play.js';
import {Works, able, canCast, models, sizesFor} from './jobs.js';
import {Timeline, place, shift, timecode} from './timeline.js';
import {polish} from './polish.js';
import * as ui from './parts/parts.js';
import {faceUrl, filmsIn, glance, listAll} from './films.js';
import {closeWindow, drawWindow, showWindow} from './windows.js';
import {beatsOf} from './beats.js';
import {drawAgent, talk} from './talk.js';
import {written as wordsOfTake} from './names.js';
import {beginOf, boardOf, carryWords, casting, clock, drawAroundPrompt, drawInspector, drawProject, drawSpot, drawTakes, filmParts, filmSize, guideParts, hasFacts, holding, hush, nameOf, openShelf, panels, renameTags, poster, readingOf, setMode, showSteps, soundOfPerson, takeName, undrawn, usesOf, wordsOfGap, writeHere} from './panels.js';
import {frames} from '../media.js';

const app = {project: null, offline: false, part: () => band, picked: () => picked};
let picked = null, band = null, trial = null, player, line, exporting = null;
panels(app);
talk(app);
polish(app);
desk(app);
const edit = () => app.project.edit;
const segmentNow = () => picked?.type === 'shot' ? edit().shots.find(one => one._key === picked.key) : null;

// ---- Drawing --------------------------------------------------------------------------------------------
let frame = 0, partnerFrame = 0, partnerJob = 'null', partnerNews = '';
setInterval(() => { if (!document.hidden) showSteps(); }, 1000);   // the clock of a job that runs
function redraw(parts = 'all') {
  cancelAnimationFrame(frame);
  frame = requestAnimationFrame(() => { if (!app.project) return; follow(); line.draw(); drawInspector(); drawProject(); drawWindow('film-facts'); drawTrial(); drawBar(); drawAgent(); if (parts === 'all' && !player.playing) player.draw(); else if (!player.playing) player.titles(); });
}
/** News from the agent touches only what shows it, so a take someone is watching or a box someone is using stays as it is. */
function redrawPartner() {
  const {partner} = app.project, news = JSON.stringify([partner.stamp, partner.mine.length, partner.now()?.at, [...partner.jobs.values()].map(({owner, version, quiet}) => [owner, version, quiet])]);
  if (news === partnerNews) { showSteps(); return; }
  partnerNews = news;
  cancelAnimationFrame(partnerFrame);
  partnerFrame = requestAnimationFrame(() => { if (!app.project) return; line.draw(); drawAgent(); if (app.notes.open) drawInspector(); const mine = JSON.stringify(app.project.partner.jobs.get(segmentNow()?.id || picked?.id) || null); if (mine !== partnerJob) { partnerJob = mine; drawTakes(); drawSpot(); } });
}
function drawBar() {
  const {project} = app;
  drawView();
  const name = $('name').querySelector('.ui-name');
  name.textContent = name.title = document.title = project.manifest.title || project.manifest.id;
  $('undo').disabled = !project.done.length; $('redo').disabled = !project.undone.length;
  $('state').textContent = project.conflict || project.saveFailed ? 'Not saved' : project.dirty ? 'Saving' : 'Saved';
  $('retry-save').hidden = !project.saveFailed || !!project.conflict;
  $('conflict').hidden = !project.conflict;
  $('total').textContent = timecode(project.length);
  $('open-adjust').disabled = !hasFacts(); $('open-adjust').setAttribute('aria-pressed', String(app.side === 'adjust'));
  $('play').replaceChildren(icon(player.playing ? 'pause' : 'play')); $('play').setAttribute('aria-label', player.playing ? 'Pause' : 'Play');
  $('snap').setAttribute('aria-pressed', String(line.snapping)); $('ripple').setAttribute('aria-pressed', String(line.ripple));
  $('split').disabled = !splittable(); $('speak').disabled = !app.shotNow(); $('remove').disabled = !picked;
  layout();
  const arrived = project.takes().filter(take => project.finished(take) && project.isNew(take.owner, take.version)), unmade = written();
  $('arrived').hidden = !arrived.length; $('arrived').lastElementChild.textContent = arrived.length === 1 ? 'See the new take' : `See ${arrived.length} new takes`;
  $('make-all').hidden = !unmade.length || app.offline || !!undrawn().cast.length; $('make-all').lastElementChild.textContent = unmade.length === 1 ? 'Make it full size' : `Make ${unmade.length} full size`;
  const busy = app.works.jobs.filter(job => job.state === 'working').length;
  $('busy').hidden = !busy; $('busy').textContent = busy ? `${busy} in the making` : '';
}
/** The shots that have words and no picture yet. */
const written = () => edit().shots.filter(one => !one.clip && app.project.shot(one.id)?.purpose && !app.jobFor(one) && !waitsForYou(app.project.shot(one.id)));
/** What you see is what you change: the shot under the playhead is the one in hand. */
/** Is the thing in hand still in the film? Undo, the agent or another window can take it away. */
function stands({type, key, id, shot, at}) {
  const {project} = app, list = {shot: 'shots', title: 'titles', sound: 'sounds'}[type];
  if (list) return edit()[list].some(one => one._key === key);
  if (type === 'asset') return !!project.asset(id) && !project.asset(id).hidden;
  if (type === 'line') return linesOf(project.shot(shot)).some(one => one.at === at);
  return true;
}
function follow() {
  if (picked && !stands(picked)) { endTrial(); endPairs(); hush(); picked = null; }
  if (picked && (player.playing || !['shot', 'gap'].includes(picked.type))) return;
  const {time} = player, mine = picked?.type === 'shot' ? segmentNow() : null;
  if (mine && time >= mine.start - .03 && time <= end(mine) + .03) return;
  const one = player.at(time) || edit().shots.at(-1), gap = line.gaps().find(gap => time >= gap.start - .01 && time < gap.start + gap.duration - .01);
  picked = gap ? {type: 'gap', ...gap} : one ? {type: 'shot', key: one._key} : null;
  opensWith();
}

// ---- Looking at a take before the film gets it ----------------------------------------------------------------------
app.tried = now => trial && now?.owner && trial.owner === now.owner.id ? now.owner.versions.find(take => take.id === trial.id) || null : null;
/** A press on a take shows it large. The film keeps the one it has until you say so. */
app.tryTake = (now, take) => {
  app.project.see(now.owner, take);
  if (player.playing) player.pause();
  hush(); endPairs();
  const mine = now.now && take.id === now.now.id;   // the usual picture of a person is on the stage already
  trial = mine && !take.video ? null : {owner: now.owner.id, id: take.id, now, take};
  redraw('panels');
};
// ---- Old and new side by side, one shot after the other ------------------------------------------------------------
let pairs = null;
app.compare = (list, who) => { pairs = {list, who, at: 0, taken: 0}; return drawPair(); };
const endPairs = () => { if (!pairs) return false; pairs = null; $('compare').hidden = true; $('compare').replaceChildren(); return true; };
async function drawPair() {
  const mine = pairs, box = $('compare'), {key, take} = mine.list[mine.at], segment = edit().shots.find(one => one._key === key), now = segment && app.project.versionOf(segment);
  const next = async act => { if (pairs !== mine) return; await act?.(); if (pairs !== mine) return; if (++mine.at < mine.list.length) return drawPair(); endPairs(); redraw(); toast(mine.taken ? `Done. ${mine.taken} of ${mine.list.length} shots use the new take now.` : 'Done. The film stays as it was.'); };
  if (!segment || !now) return next();
  if (player.playing) player.pause();
  pairs = null; app.take({type: 'shot', key}); pairs = mine;   // taking another thing in hand ends a comparison, except this one
  const [old, fresh] = await Promise.all([app.project.media(segment.clip), app.project.media(take.video)]);
  if (pairs !== mine) return;
  if (!old || !fresh) return next();
  const film = (media, from) => el('video', {src: `${media.url}#t=${from}`, muted: true, autoplay: true, loop: true, playsInline: true});
  const side = (title, name, media, from, label, does, main) => ui.stack({gap: 'normal', inside: [ui.say(title), film(media, from), ui.line({inside: [ui.note(name)], end: ui.button({label, kind: main ? 'main' : 'plain', does})})]});
  const shot = edit().shots.indexOf(segment) + 1;
  box.replaceChildren(ui.line({inside: [ui.heading(`Shot ${shot}`), ui.note(`${mine.at + 1} of ${mine.list.length}`)], end: ui.iconButton({icon: 'x', label: 'Close', size: 'small', does() { endPairs(); redraw(); }})}),
    side('In the film now', takeName(now.id), old, segment.clip_in || 0, 'Keep this one', () => next(() => app.project.accept(now))),
    side(mine.who === 'The new take' ? mine.who : 'With the new picture', takeName(take.id), fresh, take.plays_from || 0, 'Use this one', () => next(async () => { await app.useTake(segment, take); mine.taken++; }), true));
  box.hidden = false;
}
const endTrial = () => { if (!trial) return false; trial = null; return true; };
async function drawTrial() {
  const box = $('trial');
  if (!trial) { box.querySelector('video')?.pause(); box.hidden = true; box.replaceChildren(); box.dataset.id = ''; return; }
  const {now, take} = trial, id = `${trial.owner}:${take.id}:${now.now?.id}`, path = take.video || poster(take), film = now.list === 'shots';
  if (box.dataset.id === id && !box.hidden) return;
  box.dataset.id = id;
  const media = await app.project.media(path);
  if (box.dataset.id !== id) return;
  if (!media) { trial = null; box.dataset.id = ''; toast(`${path} is missing from the folder.`); return; }
  const from = take.plays_from ?? (take.plays === 'start' ? 0 : segmentNow()?.clip_in || 0), view = take.video ? el('video', {src: `${media.url}#t=${from}`, controls: true, autoplay: true, loop: true, playsInline: true, ontimeupdate: () => app.notes.follow()}) : el('img', {src: media.url, alt: ''});
  const start = film && !take.video;
  const back = () => { trial = null; redraw(); }, use = async () => { trial = null; if (start) await app.startWith(now.owner, take); else await now.use(take); redraw(); }, name = takeName(take.id);
  const mine = now.now?.id === take.id, says = start ? 'A first picture of this shot.' : !now.now ? name : mine ? `${name}. It is in the film.` : film ? `${name}. The film plays ${takeName(now.now.id).toLowerCase()}.` : `${name}. The usual picture is ${takeName(now.now.id).toLowerCase()}.`;
  box.replaceChildren(view, ui.notice({text: says, kind: 'quiet', action: [ui.button({id: 'trial-back', label: film ? 'Go back' : 'Keep it as another look', does: back}), !mine && ui.button({id: 'use-take', kind: 'main', label: start ? 'Start the next take from it' : film ? `Use ${name.toLowerCase()}` : 'Use it everywhere', does: use})].filter(Boolean)}));
  box.hidden = false;
}

/** A shot with no picture shows its words, between the pictures around it. A cast picture takes the whole stage. */
function layout() {
  const asset = picked?.type === 'asset' && app.project.asset(picked.id), segment = segmentNow() || picked?.type === 'line' && edit().shots.find(one => one.id === picked.shot), empty = !edit().shots.length && !asset, blank = !player.playing && (picked?.type === 'gap' || segment && !segment.clip || asset && !['voice', 'music'].includes(asset.kind) && !poster(selectedOf(asset)));
  $('viewer').classList.toggle('write', !!(blank || empty));
  $('script').hidden = !empty; $('spot').hidden = !blank;
  if (asset) app.preview(); else $('plate').hidden = true;
}
app.preview = async path => {
  const asset = picked?.type === 'asset' && app.project.asset(picked.id), show = path || asset && poster(selectedOf(asset)), media = show && await app.project.media(show);
  if (picked?.type !== 'asset' || !media) { $('plate').hidden = true; return; }
  if ($('plate').src !== media.url) $('plate').src = media.url;
  $('plate').hidden = false;
};
app.bind = (id, list) => app.project.updateShot(id, 'production_plan', shot => { const plan = shot.production_plan ||= {}; plan.references = list; if (plan.looks) plan.looks = Object.fromEntries(Object.entries(plan.looks).filter(([one]) => list.includes(one))); });
/** Which pictures of a person this shot uses. An empty list means the usual one. */
app.setPositions = (id, text) => app.project.updateShot(id, 'production_plan', shot => { const plan = shot.production_plan ||= {}; plan.references ||= usesOf(shot); if (text) plan.positions = text; else delete plan.positions; });
app.setLooks = (id, asset, list) => app.project.updateShot(id, 'production_plan', shot => { const plan = shot.production_plan ||= {}; plan.references ||= usesOf(shot); const {[asset]: old, ...rest} = plan.looks || {}; plan.looks = list.length ? {...rest, [asset]: list} : rest; });
app.drop = (segment, asset) => { const shot = app.project.shot(segment.id), mine = usesOf(shot); app.select({type: 'shot', key: segment._key}); app.seek(segment.start); if (!mine.includes(asset)) return app.bind(shot.id, [...mine, asset]); };
/** The same words again, with the cast as it is now. */
const castingFor = segment => { const usual = casting(); return usual && !canCast(usual) && usesOf(app.project.shot(segment.id)).length ? able('clip', 'generate').find(canCast) || usual : usual; };   // a new face needs a model that looks at pictures
app.remake = segment => { const model = castingFor(segment), text = wordsOfTake(app.project, app.project.versionOf(segment)) || app.project.shot(segment.id).purpose; if (!model) throw new Error('No model on the server can do this yet.'); return app.makeShot(segment, text, model); };
/** The quick draft again at the size of the film: the same words, pictures and chance. */
app.fullSize = segment => {
  const version = app.project.versionOf(segment), {recipe} = version, model = able('clip', 'generate').find(one => one.id === recipe.model) || casting();
  if (!model) throw new Error('No model on the server can do this yet.');
  return app.works.add({...base(segment), type: 'shot', nth: 0, ...recipe, model: model.id, size: filmSize(model), seed: version.provenance.seed, notes: `Full size of ${version.id}.`});
};
app.redraw = redraw;
app.beats = beatsOf;
app.select = what => {
  const before = JSON.stringify(picked);
  picked = what;
  if (JSON.stringify(what) !== before) { endTrial(); endPairs(); hush(); opensWith(); }
  if (JSON.stringify(what) !== before) redraw('panels');
};
/** Take a thing in hand from a menu. The playhead goes along: a shot it is not on would lose its place to the one it is on. */
app.take = what => {
  const {shots, titles} = edit(), title = what.type === 'title' && titles.find(one => one._key === what.key), spot = what.type === 'shot' ? shots.find(one => one._key === what.key) : what.type === 'line' ? shots.find(one => one._key === what.segment) : title ? {start: title.start, duration: title.end - title.start} : what.type === 'gap' ? what : null;
  app.select(what);
  if (spot && !(player.time >= spot.start && player.time < spot.start + spot.duration - .01)) app.seek(spot.start);
};
app.drawn = () => redraw();
app.zoomed = scale => { $('zoom').value = Math.log(scale); $('zoom').moved(); };
app.seek = time => { if (endTrial()) redraw('panels'); player.seek(time); if (picked?.type === 'asset') picked = null; const was = JSON.stringify(picked); follow(); if (JSON.stringify(picked) !== was || !$('plate').hidden) redraw('panels'); if (!player.playing) $('split').disabled = !splittable(); };
// ---- Watching and editing ---------------------------------------------------------------------------------------------
/** An agent makes the film. You watch it, say what is wrong, and repair a moment. Everything else waits under Edit. */
let view = localStorage.editorView || 'watch', drawnView = '';
Object.defineProperty(app, 'watching', {get: () => view === 'watch' && !!app.project?.edit.shots.some(one => one.clip)});
app.look = want => { view = localStorage.editorView = want; app.side = ''; opensWith(); redraw(); };
function drawView() {
  const now = app.watching ? 'watch' : 'edit', any = edit().shots.some(one => one.clip);
  $('views').hidden = !any;
  $('fix').disabled = app.offline || !repairable();
  if (drawnView === now && $('views').childElementCount) return;
  drawnView = $('desk').dataset.view = now;
  $('views').replaceChildren(ui.segments({label: 'What you do', value: now, options: [['watch', 'Watch'], ['edit', 'Edit']], does: app.look}));
  drawInspector();
  if (now === 'edit') line.fit(); else line.draw();
}
const repairable = () => { const one = player.at(player.time); return one?.clip && app.project.shot(one.id) ? one : null; };
/** A bad stretch between two good frames. The film keeps both frames, so the cut stays smooth. */
app.repair = (want = true) => {
  if (!want) { app.side = ''; opensWith(); return redraw(); }
  const segment = repairable();
  if (!segment) return;
  app.holdStill(); if ($('desk').classList.contains('large')) large(false);
  app.take({type: 'shot', key: segment._key});
  app.side = 'fix';
  app.setMode(segment, 'redo');
};
app.noteHere = () => { app.holdStill(); if ($('desk').classList.contains('large')) large(false); if (app.side) app.repair(false); drawInspector(); $('box').querySelector('textarea')?.focus({preventScroll: true}); };
app.shotNow = () => { const one = segmentNow() || player?.at(player.time); return one && app.project.shot(one.id) ? one : null; };
app.closing = () => line.ripple;
app.playFrom = time => { app.seek(time); return player.play(); };
app.canSplit = segment => splittable() === segment;
app.setMode = (segment, mode) => { setMode(mode); app.markPart(mode === 'redo' ? segment : null); drawInspector(); writeHere(); };
app.judge = async (now, take, status) => { const next = take.review_status === status ? 'unreviewed' : status; await app.project.review(now.list, now.owner.id, take.id, next); };
/** What a note is about: the shot or the thing in hand, the take on show, and the moment under the playhead. */
app.inHand = () => {
  const segment = segmentNow(), asset = picked?.type === 'asset' && app.project.asset(picked.id);
  if (asset) return {on: asset.id, take: asset.selected};
  if (!segment || !app.project.shot(segment.id)) return null;
  if (trial?.owner === segment.id) return {on: segment.id, take: trial.id, ...trial.take.video ? {clip_second: snap($('trial').querySelector('video')?.currentTime || 0)} : {}};
  const inside = player.time >= segment.start && player.time < end(segment);
  return {on: segment.id, take: app.project.versionOf(segment)?.id, ...inside && segment.clip ? {film_second: snap(player.time), clip_second: snap((segment.clip_in || 0) + (player.time - segment.start) * (segment.speed || 1))} : {}};
};
/** A note is about one moment, so nothing moves while you write it. */
app.holdStill = () => { if (player.playing) player.pause(); $('trial').querySelector('video')?.pause(); };
/** The list of notes opened, closed or changed. */
app.notesMoved = opened => {
  if (opened && $('desk').classList.contains('large')) large(false);
  if ($('box').contains(document.activeElement)) document.activeElement.blur();
  holding(false); drawInspector(); drawAgent();
  if (opened) $('panel').scrollIntoView({block: 'nearest'});
};
/** The shot, the take and the moment a note is about. */
app.goTo = ({on, take, film_second: moment, clip_second: inside}) => {
  const {project} = app, shot = project.shot(on), here = edit().shots.filter(one => one.id === on), segment = here.find(one => moment >= one.start && moment < end(one)) || here[0];
  if (project.asset(on)) return app.select({type: 'asset', id: on});
  if (!shot || !segment) return toast('That shot is not in the film any more.');
  app.take({type: 'shot', key: segment._key});
  const now = project.versionOf(segment), wanted = shot.versions?.find(one => one.id === take), at = inside === undefined ? segment.start : segment.start + (inside - (segment.clip_in || 0)) / (segment.speed || 1);
  if (wanted && wanted.id !== now?.id) return app.tryTake({list: 'shots', owner: shot, now, use: one => app.useTake(segment, one)}, wanted);
  app.seek(at >= segment.start && at < end(segment) ? at : segment.start);
};
app.startHere = (list, key) => app.project.change(cut => { const mine = cut[list].find(one => one._key === key), at = player.time; if (list === 'titles') { mine.end += at - mine.start; mine.start = at; } else mine.at = at; });
/** A copy of a file of the film, in the downloads. */
app.saveCopy = async path => { const media = await app.project.media(path, true); if (!media) throw new Error(`${path} is missing from the folder.`); el('a', {href: media.url, download: path.split('/').slice(-3).join('-')}).click(); };
app.makeWritten = segment => { const model = casting(); if (!model) throw new Error('No model on the server can do this yet.'); return app.makeShot(segment, app.project.shot(segment.id).purpose, model, {begin: beginOf(app.project.shot(segment.id))}); };
app.keepWords = gap => app.fill(gap, ...wordsOfGap(gap));
app.usesRead = () => redraw('panels');
app.jobOf = id => app.works.jobs.find(job => job.owner === id) || app.project.partner.jobs.get(id);
app.jobFor = segment => app.project.partner.jobs.get(segment.id) || app.works.jobs.find(job => job.list === 'shots' && job.owner === segment.id && (!job.key || job.key === segment._key || !edit().shots.some(one => one._key === job.key)));
app.room = segment => app.project.files.get(segment.clip)?.seconds ?? (segment.clip_in || 0) + segment.duration * (segment.speed || 1);
/** The size of the film: as set, or of its first clip. A quick draft does not count, because it is small on purpose. */
app.size = () => { const set = app.project.manifest.settings?.film_size; if (set) return [set.width, set.height]; const {wide, tall} = edit().shots.filter(one => !app.project.versionOf(one)?.draft).map(one => app.project.files.get(one.clip)).find(media => media?.wide) || {}, {width = 1024, height = 576} = app.project.manifest.settings?.preview_render || {}; return wide ? [wide, tall] : [width, height]; };
/** Is this shot one piece of a clip that was split? */
app.isPiece = segment => !!segment?.clip && edit().shots.some(one => one !== segment && one.clip === segment.clip);
const wholeOf = segment => ({key: segment._key, from: segment.clip_in || 0, to: (segment.clip_in || 0) + segment.duration * (segment.speed || 1)});
/** What the box opens with. A piece that was split off is ready to be filmed again, between its own two frames. Anything else asks for a new take. */
function opensWith() {
  if (app.side === 'fix') app.side = '';
  const segment = segmentNow(), piece = app.isPiece(segment) && !app.offline;
  setMode(piece ? 'redo' : 'new');
  band = piece ? wholeOf(segment) : null;
}
app.markPart = segment => {
  if (!segment?.clip) band = null;
  else if (app.isPiece(segment)) band = wholeOf(segment);
  else { const low = segment.clip_in || 0, long = segment.duration * (segment.speed || 1), at = low + (player.time - segment.start) * (segment.speed || 1), from = at > low && at < low + long - .6 ? at : low + long * .3; band = {key: segment._key, from: snap(from), to: snap(Math.min(low + long, from + Math.min(1.5, long * .4)))}; }
  redraw('panels');
};
app.partMoved = (part, second, segment) => { const node = $('part-reading'); if (node) node.textContent = readingOf(part, segment); app.seek(segment.start + (second - (segment.clip_in || 0)) / (segment.speed || 1)); };

// ---- The cut --------------------------------------------------------------------------------------------
const nextShot = () => `SH${String(Math.max(0, ...[...app.project.manifest.shots, ...edit().shots].map(one => Number(/^SH(\d+)$/.exec(one.id)?.[1] || 0))) + 1).padStart(2, '0')}`;
/** Turn an empty spot into a shot of the project. */
app.fill = async (gap, text, references = [], looks = {}) => {
  const id = nextShot(), segment = {id, start: gap.start, duration: gap.duration, _key: newKey()};
  await app.project.update(manifest => manifest.shots.push({id, added_by: 'editor', start: gap.start, duration: gap.duration, purpose: text, dialogue: [], versions: [], ...references.length && {production_plan: {references, ...Object.keys(looks).length && {looks}}}}));
  app.project.change(cut => cut.shots.push(segment));
  app.select({type: 'shot', key: segment._key});
  app.seek(segment.start);
  return edit().shots.find(one => one._key === segment._key);
};
/** One line of a script, one shot to make. Whoever a line names is in it. */
/** The plan first, then the film. Words that were not used go back to the box they came from. */
app.lay = (text, more = false) => {
  if (!text.trim() && !more) return;
  planStory(text, app.project.manifest.assets.filter(asset => !asset.hidden && ['character', 'setting', 'prop'].includes(asset.kind)), {lay: app.layPlan, back: words => { const box = $('story'); if (!box.value) box.value = words; }});
};
app.layPlan = async ({shots, cast}) => {
  const {project} = app, first = Number(nextShot().slice(2)), begin = Math.max(0, ...edit().shots.map(end)), taken = [...project.manifest.assets], ids = new Map();
  const assets = cast.map(one => { const asset = {id: idFrom(one.label, taken), kind: one.kind, label: one.label, description: one.about, versions: []}; taken.push(asset); ids.set(one, asset.id); return asset; });
  let start = begin;
  const made = shots.map((shot, index) => {
    const references = [...new Set(shot.cast.map(one => one.asset?.id || ids.get(one)).filter(Boolean))], long = shot.long / Math.max(1, shot.lines.length);
    const one = {id: `SH${String(first + index).padStart(2, '0')}`, added_by: 'editor', start, duration: shot.long, purpose: shot.text, dialogue: shot.lines.map(({speaker, line, direction}, at) => ({speaker, line, at: snap(at * long + .5), direction})), versions: [], ...references.length && {production_plan: {references, ...shot.positions && {positions: shot.positions}}}};
    start += shot.long;
    return one;
  });
  await project.update(manifest => { manifest.brief ||= shots.map(one => one.text).join('\n'); manifest.assets.push(...structuredClone(assets)); manifest.shots.push(...structuredClone(made)); });
  project.change(cut => cut.shots.push(...made.map(({id, start, duration}) => ({id, start, duration, _key: newKey()}))));
  $('story').value = '';
  app.select({type: 'shot', key: edit().shots.find(one => one.id === made[0].id)._key});
  line.fit();
  app.seek(begin);
};
/** The two steps after the plan: a picture of everyone, then a small first take of every shot. */
app.drawCast = async list => { const model = able('picture', 'generate')[0]; if (!model) throw new Error('No model on the server can make a picture yet.'); for (const asset of list) await app.makePicture(asset, {character: `Portrait of one person, ${nameOf(asset)}, facing the camera, plain background.`, setting: `${nameOf(asset)}, an empty place with nobody in it.`, prop: `${nameOf(asset)}, one object alone on a plain background.`}[asset.kind] + (asset.description ? ` ${asset.description}.` : ''), model, ''); };
app.draftShots = async list => { for (const segment of list) { const model = castingFor(segment); if (!model) throw new Error('No model on the server can do this yet.'); await app.makeShot(segment, app.project.shot(segment.id).purpose, model, {size: sizesFor(model, app.size())[0]}); } };
app.addShot = () => attempt(async () => { await app.fill({start: Math.max(0, ...edit().shots.map(end)), duration: 5}, ''); setTimeout(writeHere, 60); });
app.closeGap = gap => { app.project.change(cut => shift(cut, gap.start + gap.duration, -gap.duration)); app.select(null); };
app.moveTo = (segment, start) => app.project.change(cut => place(cut, cut.shots.find(one => one._key === segment._key), snap(Math.max(0, start)), false));
app.setLength = (segment, long) => {
  const speed = segment.speed || 1, most = segment.clip ? (app.room(segment) - (segment.clip_in || 0)) / speed : Infinity, fresh = snap(Math.max(.25, Math.min(long, most)));
  app.project.change(cut => { const mine = cut.shots.find(one => one._key === segment._key), next = cut.shots.find(one => one.start >= end(mine) - 1e-3 && one !== mine), by = fresh - mine.duration, old = end(mine); mine.duration = fresh; if (line.ripple || next && end(mine) > next.start) shift(cut, old, line.ripple ? by : end(mine) - next.start, mine._key); });
};
app.setSpeed = (segment, speed) => { const long = segment.duration * (segment.speed || 1) / speed; app.project.change(cut => { const mine = cut.shots.find(one => one._key === segment._key), old = end(mine), by = snap(long) - mine.duration; mine.speed = speed; mine.duration = snap(long); shift(cut, old, by, mine._key); }); };
const splittable = () => { const one = player?.at(player.time); return one?.clip && player.time - one.start > .2 && end(one) - player.time > .2 ? one : null; };
app.split = () => {
  const one = splittable();
  if (!one) { toast('Put the playhead inside a clip to split it.'); return; }
  const time = player.time, key = newKey();
  app.project.change(cut => { const mine = cut.shots.find(shot => shot._key === one._key), old = end(mine); cut.shots.push({...structuredClone(mine), _key: key, start: time, duration: old - time, clip_in: (mine.clip_in || 0) + (time - mine.start) * (mine.speed || 1)}); mine.duration = time - mine.start; });
  app.select({type: 'shot', key});
  if (!app.offline) toast('Split in two. Split again to cut out a short part, then press that piece to redo it.');
};
app.remove = async (other = false) => {
  if (!picked) return;
  const {type, key} = picked, close = line.ripple !== other;
  if (type === 'gap') return app.closeGap(picked);
  if (type === 'line') { await app.project.updateShot(picked.shot, 'dialogue', shot => { shot.dialogue = linesOf(shot).filter(one => one.at !== picked.at); }); return app.select(null); }
  if (type === 'asset') return app.removeAsset(picked.id);
  app.project.change(cut => {
    if (type === 'shot') { const mine = cut.shots.find(one => one._key === key); cut.shots = cut.shots.filter(one => one !== mine); if (close) shift(cut, end(mine), -mine.duration); }
    else cut[`${type}s`] = cut[`${type}s`].filter(one => one._key !== key);
  });
  app.select(null);
};
/** Out of the film's cast. Something that was never made goes for good. A made one leaves the list and the shots, and its files and takes stay. */
app.removeAsset = async id => {
  const {project} = app, asset = project.asset(id), name = asset.label || id;
  if (app.jobOf(id)) throw new Error('Something is being made for it. Stop that first.');
  const used = project.manifest.shots.filter(shot => usesOf(shot).includes(id)).map(shot => shot.id), empty = !(asset.versions || []).length && !used.length, copy = structuredClone(asset), at = project.manifest.assets.indexOf(asset);
  const before = Object.fromEntries(used.map(shot => [shot, structuredClone(project.shot(shot).production_plan) ?? null])), without = Object.fromEntries(used.map(shot => [shot, usesOf(project.shot(shot)).filter(one => one !== id)])), gone = {id, empty, copy, at, before, without};
  await project.update(manifest => removed(manifest, gone, 1));
  project.remember({gone});
  app.select(null); redraw();
  toast(used.length ? `${name} is removed from the list and from ${used.length} ${used.length === 1 ? 'shot' : 'shots'}. Clips you made stay as they are.` : `${name} is removed.`, 'Undo', () => attempt(() => project.undo()));
};
app.addTitle = () => { const start = player.time, title = {_key: newKey(), text: 'Title', start, end: start + 2.5}; app.project.change(cut => cut.titles.push(title)); app.select({type: 'title', key: title._key}); };
app.startWith = (shot, take) => app.project.updateShot(shot.id, '', one => { one.start_picture = poster(take); });
/** The words of a line on the picture for as long as they are heard. */
app.addSubtitle = async ({shot, at}) => {
  const line = linesOf(app.project.shot(shot)).find(one => one.at === at), found = placed(app.project, () => 2).find(one => one.line === line);
  if (!found) throw new Error('This line is outside the film.');
  const long = line.audio ? (await app.project.facts(line.audio)).seconds : Math.max(1.2, line.line.length * .07), one = {_key: newKey(), text: line.line, start: snap(found.start), end: Math.min(snap(found.start + long + .2), end(app.project.edit.shots.find(one => one.id === shot))), size: 'small', place: 'bottom', subtitle: true};
  app.project.change(cut => cut.titles.push(one));
  app.select({type: 'title', key: one._key});
};
app.typeTitle = (key, text) => { app.project.typing = text === null ? null : {key, text}; if (!player.playing) player.titles(); };
app.addSound = (path, first) => { const one = {_key: newKey(), path, at: first ? 0 : player.time, gain: 1}; app.project.change(cut => cut.sounds.push(one)); app.select({type: 'sound', key: one._key}); };
app.openShot = (shot, version, mine) => {
  let segment = mine || edit().shots.find(one => one.id === shot.id);
  if (!segment) {
    const take = version || selectedOf(shot), start = Math.max(0, ...edit().shots.map(end)), fresh = {_key: newKey(), id: shot.id, ...take?.video ? {clip: take.video, clip_in: 0} : {}, start, duration: shot.duration || 5};
    toast(`${named(shot)} is added at the end of the film.`, 'Undo', () => attempt(() => app.project.undo()));
    app.project.change(cut => cut.shots.push(fresh));
    segment = fresh;
  }
  if (version) app.project.see(shot, version);
  app.select({type: 'shot', key: segment._key});
  app.seek(segment.start);
  const now = app.project.versionOf(segment);
  if (version?.video && version.id !== now?.id) app.tryTake({list: 'shots', owner: shot, now, use: one => app.useTake(segment, one)}, version);
};

// ---- Takes and making --------------------------------------------------------------------------------------
const trims = new Map();   // where each take was cut in a shot, so that going back to it brings the cut back too
app.useTake = async (segment, take) => {
  const {seconds} = await app.project.facts(take.video);
  app.project.see(app.project.shot(segment.id), take);
  app.project.change(cut => {
    const mine = cut.shots.find(one => one._key === segment._key), speed = mine.speed || 1, old = end(mine), before = mine.duration, known = trims.get(`${mine._key}|${take.video}`), first = !mine.clip;
    if (mine.clip) trims.set(`${mine._key}|${mine.clip}`, {clip_in: mine.clip_in || 0, duration: mine.duration});
    mine.clip = take.video;
    mine.clip_in = known?.clip_in ?? Math.max(0, Math.min(take.plays === 'start' ? take.plays_from || 0 : mine.clip_in || 0, seconds - .25));
    const rest = (seconds - mine.clip_in) / speed;
    mine.duration = snap(known?.duration ?? (take.plays === 'longer' ? rest : Math.min(mine.duration, rest)));
    if (first) mine.gain ??= 1;
    if (known || take.plays === 'longer') shift(cut, old, mine.duration - before, mine._key);
  });
};
const base = segment => ({list: 'shots', owner: segment.id, home: `06-shots/${segment.id}`, key: segment._key, size: app.size()});
/** What is made from a clip has the size of that clip. */
const like = segment => { const media = app.project.files.get(segment.clip); return {...base(segment), ...media?.wide ? {size: [media.wide, media.tall]} : {}}; };
const playing = segment => { const from = segment.clip_in || 0; return [from, from + segment.duration * (segment.speed || 1)]; };
app.wholePiece = segment => { const [from, to] = playing(segment); return !!band && band.from <= from + .05 && band.to >= to - .05; };
/** `how`: where it begins and ends, what it passes and follows, its sound, size and chance. Everything is optional. */
app.makeShot = async (segment, text, model, {begin = '', finish = '', passes = '', guide = null, like: voice = '', sound = 'line', count = 1, size = filmSize(model), fast = false, seed} = {}) => {
  const shot = app.project.shot(segment.id), before = edit().shots.filter(one => one.clip && end(one) <= segment.start + .02).at(-1), board = boardOf(shot);
  const start = begin === 'before' && before ? {shot: before.id, clip: before.clip, version: app.project.versionOf(before)?.id, frame: Math.max(0, Math.round(((before.clip_in || 0) + before.duration * (before.speed || 1)) * FPS) - 1)} : begin === 'board' && board ? {path: board} : null, full = filmSize(model);
  for (let made = 0; made < count; made++) await app.works.add({...base(segment), type: 'shot', nth: made, finish: finish ? {path: finish} : null, passes, guide, like: voice, fast, size, draft: size[0] * size[1] < full[0] * full[1], model: model.id, text, references: usesOf(shot), positions: shot.production_plan?.positions || '', looks: structuredClone(shot.production_plan?.looks || {}), start, drive: sound === 'line', sound: sound !== 'no', seconds: segment.duration * (segment.speed || 1), ...seed !== undefined && !made ? {seed} : {}});
};
app.changeClip = (segment, text, model, references, looks = {}) => app.works.add({...like(segment), type: 'change', model: model.id, text, clip: segment.clip, part: playing(segment), references, looks, ...parentOf(segment)});
app.newSound = (segment, text, model) => app.works.add({...like(segment), type: 'sound', model: model.id, text, clip: segment.clip, part: playing(segment), ...parentOf(segment)});
app.makeFrame = async (segment, text, model, from, count = 1) => {
  const shot = app.project.shot(segment.id), uses = usesOf(shot), place = uses.map(id => app.project.asset(id)).find(one => one?.kind === 'setting');
  const base = from ? {shot: from, path: app.project.shot(from).start_picture} : place ? (({version}) => ({asset: place.id, version: version.id, path: poster(version)}))(looksIn(shot.production_plan?.looks, place)[0]) : null;
  for (let made = 0; made < count; made++) await app.works.add({type: 'frame', list: 'shots', owner: shot.id, home: `05-board/${shot.id}`, key: segment._key, model: model.id, text, positions: shot.production_plan?.positions || '', references: uses.filter(id => id !== place?.id), looks: structuredClone(shot.production_plan?.looks || {}), base, size: app.size()});
};
app.makeSong = async (asset, text, model, {seconds, lyrics, count}) => { for (let made = 0; made < count; made++) await app.works.add({type: 'song', list: 'assets', owner: asset.id, home: `04-sound/${asset.id}`, model: model.id, text, seconds, lyrics}); };
/** Another take of a song takes the place of the one in the film. */
app.useSound = async (asset, take) => {
  const mine = new Set(asset.versions.map(version => version.audio));
  await app.project.update(manifest => { manifest.assets.find(one => one.id === asset.id).selected = take.id; });
  if (edit().sounds.some(one => mine.has(one.path) && one.path !== take.audio)) app.project.change(cut => { for (const one of cut.sounds) if (mine.has(one.path)) one.path = take.audio; });
};
app.redoPart = (segment, text, model, open = false) => app.works.add({...like(segment), type: 'redo', model: model.id, text, clip: segment.clip, part: [band.from, band.to], open, land: app.wholePiece(segment), ...parentOf(segment)});
app.keepGoing = (segment, text, model, seconds = 3, finish = '') => app.works.add({...like(segment), type: 'extend', model: model.id, text, clip: segment.clip, until: playing(segment)[1], seconds, finish: finish ? {path: finish} : null, ...parentOf(segment)});
const parentOf = segment => { const version = app.project.versionOf(segment); return {parent: version?.id, inputs: version?.inputs || []}; };
app.makePicture = (asset, text, model, from, extra = false) => app.works.add({type: 'picture', extra, list: 'assets', owner: asset.id, home: `${asset.kind === 'character' ? '02-cast' : '03-sets'}/${asset.id}`, model: model.id, text, from, size: asset.kind === 'character' ? [3, 4] : app.size()});
/** What the page says now, not what it said when the button was drawn: the caret can hold a redraw back. */
app.recordLine = async (shot, at, model) => {
  const spoken = linesOf(app.project.shot(shot.id)).find(one => one.at === at), direction = [soundOfPerson(spoken.speaker), spoken.direction].filter(Boolean).join('. ');
  let id = spoken.asset_id;
  if (!id) {
    id = `${shot.id}-L${Math.max(0, ...app.project.manifest.assets.map(asset => Number(new RegExp(`^${shot.id}-L(\\d+)$`).exec(asset.id)?.[1] || 0))) + 1}`;
    await app.project.update(manifest => { manifest.assets.push({id, kind: 'dialogue', label: `${spoken.speaker || 'Line'}, ${shot.id}`, description: spoken.line, versions: []}); linesOf(manifest.shots.find(one => one.id === shot.id)).find(one => one.at === spoken.at).asset_id = id; });
  }
  await app.works.add({type: 'line', list: 'assets', owner: id, home: `04-sound/${id}`, model, shot: shot.id, text: spoken.line, direction, voice: spoken.voice || ''});
};
function made({detail: {job, made}}) {
  if (job.list === 'assets') { const asset = app.project.asset(job.owner), take = asset?.versions.find(one => one.id === job.version); if (job.extra && take && take.id !== asset.selected && picked?.type === 'asset' && picked.id === job.owner && (!trial || trial.owner === asset.id)) app.tryTake({list: 'assets', owner: asset, now: selectedOf(asset), use: one => app.project.updateOne('assets', asset.id, 'selected', mine => { mine.selected = one.id; })}, take); redraw(); toast(`${app.project.asset(job.owner)?.label || job.owner} is ready.`); return; }
  if (job.type === 'frame') { redraw(); toast(`The first picture of ${named(app.project.shot(job.owner))} is ready.`); return; }
  const shot = app.project.shot(job.owner), take = shot.versions.find(version => version.video === made.video), {shots} = edit(), target = shots.find(one => one._key === job.key) || shots.find(one => one.id === job.owner && !one.clip) || shots.find(one => one.id === job.owner);
  if (!target) { toast(`${named(shot)} is ready. It is not in the film.`); return; }
  if (band?.key === target._key && job.type === 'redo') band = null;
  if (!target.clip) { attempt(async () => { await app.useTake(target, take); redraw(); }); toast(`${named(shot)} is ready.`, 'Undo', () => attempt(() => app.project.undo())); return; }
  // The film never changes by itself. A new take shows itself when you are looking at its shot, and waits when you are not.
  if (segmentNow()?._key === target._key && !trial && !player.playing && !document.activeElement.matches('#box textarea, #box input')) { opensWith(); app.tryTake({list: 'shots', owner: shot, now: app.project.versionOf(target), use: one => app.useTake(target, one)}, take); return; }
  redraw();
  toast(`${named(shot)} has a new take.`, 'Look at it', () => app.lookAt(target, take));
}
app.lookAt = (segment, take) => { const shot = app.project.shot(segment.id); app.openShot(shot, null, segment); app.tryTake({list: 'shots', owner: shot, now: app.project.versionOf(segment), use: one => app.useTake(segment, one)}, take); openShelf('takes'); };
// ---- Lines ---------------------------------------------------------------------------------------------------
app.addLine = async segment => {
  const speed = segment.speed || 1, low = segment.clip_in || 0, inside = player.time >= segment.start && player.time < end(segment) - .3;
  let at = snap(low + (inside ? (player.time - segment.start) * speed : 0));
  while (linesOf(app.project.shot(segment.id)).some(one => one.at === at)) at = snap(at + .5);
  await app.project.updateShot(segment.id, 'dialogue', shot => { if (!Array.isArray(shot.dialogue)) shot.dialogue = shot.dialogue ? [{speaker: '', line: shot.dialogue, at: 0}] : []; shot.dialogue.push({speaker: '', line: '', at, direction: ''}); });
  app.select({type: 'line', shot: segment.id, at, segment: segment._key});
};
app.moveLine = (id, from, to) => attempt(async () => {
  if (linesOf(app.project.shot(id)).some(one => one.at === to)) to = snap(to + 1 / FPS);
  if (picked?.type === 'line' && picked.at === from) picked = {...picked, at: to};
  await app.project.updateShot(id, 'dialogue', shot => { linesOf(shot).find(one => one.at === from).at = to; });
});
// ---- Bringing files in ------------------------------------------------------------------------------------------
/** Files are named after the thing, so a folder reads by itself. The name settles with the first picture or sound. */
app.nameAsset = async (id, label) => {
  const asset = app.project.asset(id), fresh = !(asset.versions || []).length && /^NEW-/.test(id) && label.trim() ? idFrom(label, app.project.manifest.assets.filter(one => one.id !== id)) : id;
  renameTags(asset.label || asset.id, label || fresh);
  await app.project.update(manifest => {
    Object.assign(manifest.assets.find(one => one.id === id), {id: fresh, label});
    if (fresh === id) return;
    carryWords(id, fresh);   // someone may be writing already
    if (picked?.id === id) picked = {...picked, id: fresh};
  });
};
const ask = accept => new Promise(resolve => { const input = el('input', {type: 'file', accept, onchange: () => resolve(input.files[0]), oncancel: () => resolve(null)}); input.click(); });
const idFrom = (name, taken) => { const clean = name.replace(/\.\w+$/, '').toUpperCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'NEW'; let id = clean, count = 2; while (taken.some(one => one.id === id)) id = `${clean}-${count++}`; return id; };
app.addAsset = async kind => {
  const name = {character: 'New person', setting: 'New place', prop: 'New thing', music: 'New music'}[kind], id = idFrom(name, app.project.manifest.assets);
  await app.project.update(manifest => manifest.assets.push({id, kind, label: name, description: '', versions: []}));
  app.select({type: 'asset', id});
};
async function bring(id, file, home, name, facts) {
  const version = await app.project.folder.nextVersion(home, (app.project.asset(id).versions || []).map(one => one.id)), path = `${home}/${version}/${name}.${file.name.split('.').pop().toLowerCase()}`;
  await app.project.folder.write(path, file);
  await app.project.update(async manifest => { const asset = manifest.assets.find(one => one.id === id); (asset.versions ||= []).push({id: version, ...facts(path), render_status: 'complete', review_status: 'unreviewed', inputs: [], provenance: {imported_from: {file: file.name, sha256: await sha256(file)}}}); asset.selected = version; });
  app.project.see({id}, {id: version});
  return path;
}
app.importPicture = async (asset, dropped) => { const file = dropped || await ask('image/png,image/jpeg,image/webp'); if (file) await bring(asset.id, file, `${asset.kind === 'character' ? '02-cast' : '03-sets'}/${asset.id}`, 'reference', image => ({image})); };
app.importSound = async kind => {
  const file = await ask('audio/*');
  if (!file) return;
  const id = idFrom(file.name, app.project.manifest.assets);
  await app.project.update(manifest => manifest.assets.push({id, kind, label: file.name.replace(/\.\w+$/, ''), description: '', versions: []}));
  const path = await bring(id, file, `04-sound/${id}`, 'take', audio => ({audio}));
  if (kind === 'music') app.addSound(path); else app.select({type: 'asset', id});
};
/** A clip from this computer becomes a take of a shot, or a new shot at the end of the film. */
app.importClip = async segment => {
  const file = await ask('video/mp4,video/quicktime,video/webm');
  if (!file) return;
  const mine = segment || await app.fill({start: Math.max(0, ...edit().shots.map(end)), duration: 5}, file.name.replace(/\.\w+$/, '')), home = `06-shots/${mine.id}`, id = await app.project.folder.nextVersion(home, app.project.shot(mine.id).versions.map(one => one.id)), video = `${home}/${id}/clip.${file.name.split('.').pop().toLowerCase()}`, image = `${home}/${id}/frame.png`;
  await app.project.folder.write(video, file);
  const {seconds} = await app.project.facts(video), [still] = await frames(file, [0]);
  await app.project.folder.write(image, still);
  const take = {id, video, image, source_duration: seconds, plays: 'start', render_status: 'complete', review_status: 'unreviewed', inputs: [], provenance: {imported_from: {file: file.name, sha256: await sha256(file)}}};
  await app.project.update(manifest => { (manifest.shots.find(one => one.id === mine.id).versions ||= []).push(take); });
  const now = edit().shots.find(one => one._key === mine._key);
  if (now.clip) app.lookAt(now, app.project.shot(mine.id).versions.find(one => one.id === id)); else { if (!segment) app.project.change(cut => { cut.shots.find(one => one._key === mine._key).duration = snap(seconds); }); await app.useTake(now, take); }
};
/** A clip whose movement a new take follows. It is kept with the other things you supplied. */
app.importGuide = async shot => {
  const file = await ask('video/mp4,video/quicktime,video/webm');
  if (!file) return '';
  const path = `00-brief/references/${shot.id}-motion-${(await sha256(file)).slice(0, 8)}.${file.name.split('.').pop().toLowerCase()}`;
  await app.project.folder.write(path, file);
  return path;
};
// ---- Export ----------------------------------------------------------------------------------------------------------
async function save() {
  if (exporting) { exporting.stop = true; return; }
  const {project} = app, mine = exporting = {}, face = $('export').lastElementChild;
  delete $('export').dataset.folds;
  try {
    if (!await project.save() || project.dirty) return;
    const [wide, tall] = app.size().map(side => side - side % 2), blob = await render(project, [wide, tall], share => { if (mine.stop) throw new DOMException('Stopped', 'AbortError'); face.textContent = `${Math.round(share * 100)}%, stop`; });
    const slug = project.manifest.id.replace(/-\d{4}-\d\d-\d\d$/, ''), taken = (await project.folder.names('08-exports')).map(([name]) => Number(/-v(\d+)\.mp4$/.exec(name)?.[1] || 0)), path = `08-exports/${slug}-v${String(Math.max(0, ...taken) + 1).padStart(3, '0')}.mp4`;
    await project.folder.write(path, blob);
    await project.update(manifest => (manifest.exports ||= []).unshift({label: `Film ${/v\d+/.exec(path)[0]}, ${clock(project.length)}`, path, kind: 'film'}));
    toast(`Saved to ${path}`, 'Save a copy', () => attempt(() => app.saveCopy(path)));
  } finally { exporting = null; face.textContent = 'Export'; $('export').dataset.folds = ''; }
}
// ---- Opening ----------------------------------------------------------------------------------------------------------
async function openHandle(handle, remember = true) {
  if (handle.requestPermission && await handle.queryPermission({mode: 'readwrite'}) !== 'granted' && await handle.requestPermission({mode: 'readwrite'}) !== 'granted') throw new Error('The browser needs your permission to read and save in that folder.');
  const project = await new Project(new Folder(handle)).open();
  close();
  if (remember) { await recent.keep(handle, {at: Date.now()}); sketch(handle); }
  Object.assign(app, {project, works: new Works(project)});
  picked = band = null;
  $('start').hidden = true; $('desk').hidden = false;
  sessionStorage.film = handle.name;
  if (!history.state?.film) history.pushState({film: true}, '');   // Back goes to the list of films
  player = new Player(project, $('screen'), time => { $('now').textContent = timecode(time); line?.move(time, player.playing); app.notes.follow(); if (player.playing !== ($('play').getAttribute('aria-label') === 'Pause')) drawBar(); });
  line = new Timeline($('timeline'), project, app);
  project.addEventListener('change', ({detail}) => {
    if (detail?.error) return toast(detail.error.message);
    if (detail === 'conflict') { $('conflict').hidden = false; $('toast').hidden = true; }
    if (detail === 'outside' && !project.conflict) { const waiting = project.takes().filter(take => project.finished(take) && project.isNew(take.owner, take.version)); if (waiting.length) toast(`${waiting.length === 1 ? 'A new take' : `${waiting.length} new takes`} arrived.`, 'See it', () => $('arrived').click()); if (player.playing) player.restart(); }
    if (detail === 'cut' && player.playing) player.restart();
    if (detail === 'partner') return redrawPartner();
    redraw(detail === 'saved' ? 'panels' : 'all');
  });
  app.works.addEventListener('change', () => redraw('panels'));
  app.works.addEventListener('step', showSteps);
  app.works.addEventListener('made', made);
  $('screen').style.setProperty('--shape', app.size().join(' / '));
  await Promise.all([...new Set(edit().shots.map(one => one.clip).filter(Boolean))].map(path => project.facts(path).catch(error => console.warn(error.message))));
  $('screen').style.setProperty('--shape', app.size().join(' / '));
  line.fit();
  redraw();
  await player.seek(0);
  app.offline = true;
  reach(project);
}
/** Find the server, and keep trying: editing works without it. */
async function reach(project) {
  try { await models(); } catch (error) { console.warn('No Studio yet:', error.message); if (!app.asked && app.project === project) { app.asked = true; redraw('panels'); } setTimeout(() => app.project === project && reach(project), 5000); return; }
  if (app.project !== project) return;
  app.offline = false; app.asked = true;
  drawAroundPrompt();
  redraw('panels');
  await app.works.resume();
}
function close() { if (!app.project) return; closeWindow(); app.project.close(); app.asked = false; player.close(); line.close(); app.project = null; }
/** One film opens. A folder that holds several puts all of them on the list. */
async function chooseFolder() {
  const handle = await showDirectoryPicker({mode: 'readwrite', id: 'productions'});
  if (await new Folder(handle).file('project.json')) return openHandle(handle);
  const films = await filmsIn(handle);
  if (!films.length) throw new Error('There is no film in this folder. Choose the folder of a film, or one that holds several.');
  await listAll(films);
  await drawStart();
  toast(films.length === 1 ? '1 film is on the list.' : `${films.length} films are on the list.`);
}
/** Keeps what the card of a film shows. */
const sketch = handle => glance(handle).then(facts => facts && recent.keep(handle, facts)).catch(error => { console.warn('The card of the film is not up to date:', error.message); });
/** `story` is empty when somebody starts without one. */
/** The date on this computer, not in London. */
const today = () => { const now = new Date(); return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(part => String(part).padStart(2, '0')).join('-'); };
async function newProject({title, size, story}) {
  const parent = await showDirectoryPicker({mode: 'readwrite', id: 'productions'});
  const slug = `${title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '') || 'film'}-${today()}`, handle = await parent.getDirectoryHandle(slug, {create: true});
  await create(new Folder(handle), {title, size});
  await openHandle(handle);
  app.lay(story);
}
async function demo(again) {
  const root = await navigator.storage.getDirectory(), name = 'The Keeper (demo)';
  if (again === true) await root.removeEntry(name, {recursive: true}).catch(() => {});
  const handle = await root.getDirectoryHandle(name, {create: true}), folder = new Folder(handle);
  if (!await folder.file('project.json')) {
    const files = await (await fetch(new URL('demo/files.json', import.meta.url))).json();
    for (const path of [...files.filter(one => one !== 'project.json'), 'project.json']) await folder.write(path, await (await fetch(new URL(`demo/${path}`, import.meta.url))).blob());
  }
  await openHandle(handle);
}
async function drawStart() {
  $('start').hidden = false; $('desk').hidden = true; document.title = 'Open Imagine Editor';
  const known = (await recent.all()).sort((a, b) => b.at - a.at), able = 'showDirectoryPicker' in window;
  $('open').hidden = !able; $('unable').hidden = able;
  const isDemo = one => one.name.endsWith('(demo)'), more = (name, items) => event => ui.open(ui.menu({label: name, items}), event.currentTarget);
  const about = one => one.shots ? `${one.shots === 1 ? '1 shot' : `${one.shots} shots`}, ${clock(one.seconds)}` : one.shots === 0 ? 'No shots yet' : 'Open it to see it here';
  const card = one => ({id: one.name, name: one.title || one.name, src: one.face ? faceUrl(one) : undefined, icon: 'video', tag: about(one), note: {words: one.name, text: 'The folder of this film.'}, does: () => openHandle(one.handle), more: more(one.title || one.name, [{icon: 'x', label: 'Take off this list', does: () => attempt(async () => { await recent.drop(one.name); await drawStart(); toast('The folder and its files are still there.'); })}])});
  const played = known.find(isDemo), demoCard = {id: 'demo', name: 'The Keeper', src: played?.face ? faceUrl(played) : 'film/demo/06-shots/SH01/v001/frame.jpg', badge: 'Demo', tag: 'Try anything in it', does: () => demo(), ...played && {more: more('The Keeper', [{icon: 'undo', label: 'Start the demo over', does: () => attempt(() => demo(true))}])}};
  $('recent').replaceChildren(ui.tiles({size: 'large', list: [...able ? [{name: 'New film', state: 'add', id: 'new-film', does: () => askFilm(newProject)}] : [], ...known.filter(one => !isDemo(one)).map(card), demoCard]}));
  $('recent').querySelector('[data-id=demo] .ui-picture').id = 'demo';
}
Object.assign(globalThis, {editorOpen: openHandle, editorCreate: (handle, facts) => create(new Folder(handle), facts), editorApp: app});   // the checks open a folder that no picker chose

// ---- Buttons and keys ----------------------------------------------------------------------------------------------------
const on = (id, act) => { $(id).onclick = event => attempt(() => act(event)); };
on('open', chooseFolder);
let leaving = false;
async function leave() {
  if (leaving) return;
  const {project} = app;
  leaving = true;
  try {
    if (!await project.save() || project.dirty || app.project !== project) return;
    delete sessionStorage.film;
    close();
    await sketch(project.folder.handle);
    await drawStart();
  } finally {
    leaving = false;
    // Back already popped the film entry. Keep the editor and make Back usable again.
    if (app.project === project && !history.state?.film) history.pushState({film: true}, '');
  }
}
on('home', () => { if (!leaving) history.back(); });
on('retry-save', () => app.project.save());
addEventListener('popstate', event => { if (!event.state?.film && app.project) attempt(leave); else if (event.state?.film && !app.project) history.back(); });
on('undo', () => app.project.undo()); on('redo', () => app.project.redo()); on('export', save);
/** The words make room for the picture, or come back. The page remembers it. */
function large(want) {
  $('desk').classList.toggle('large', want); $('large').replaceChildren(icon(want ? 'shrink' : 'enlarge')); $('large').setAttribute('aria-label', want ? 'Show the words' : 'Larger picture');
  localStorage['editor-large'] = want ? 'yes' : ''; if (app.project && !player.playing) player.draw();
}
on('large', () => large(!$('desk').classList.contains('large')));
if (localStorage['editor-large']) large(true);
on('play', () => { if (player.playing) return player.pause(); hush(); endPairs(); if (endTrial()) redraw('panels'); if (picked?.type === 'asset') app.seek(player.time); return player.play(); });
on('back', () => app.seek(player.time - 1 / FPS)); on('forward', () => app.seek(player.time + 1 / FPS));
on('fix', () => app.repair()); on('note-here', app.noteHere);
on('split', app.split); on('title', app.addTitle); on('speak', () => app.addLine(app.shotNow()));
on('snap', () => { line.snapping = !line.snapping; localStorage.editorSnap = line.snapping ? 'on' : 'off'; drawBar(); });
on('ripple', () => { line.ripple = !line.ripple; localStorage.editorRipple = line.ripple ? 'on' : 'off'; drawBar(); });
on('fit', () => line.fit()); on('remove', () => app.remove()); on('first-clip', () => app.importClip());
$('zoom').addEventListener('input', event => line.zoom(Math.exp(event.target.value)));
on('make-all', async () => { for (const one of written()) await app.makeWritten(one); });
on('arrived', () => { const {owner, version, list} = app.project.takes().find(take => app.project.finished(take) && app.project.isNew(take.owner, take.version)); app.project.see(owner, version); if (list !== 'shots' && app.watching) app.look('edit'); if (list === 'shots') app.openShot(owner, version); else if (['voice', 'dialogue', 'music'].includes(owner.kind)) redraw(); else app.select({type: 'asset', id: owner.id}); redraw(); if (!app.watching) openShelf('takes'); });
on('lay', () => { const box = $('story'), words = box.value; box.value = ''; return app.lay(words); });
/** Opens or closes what stands in the place of the box. With the large picture there is no such place, so the picture makes room first. */
function beside(want, show) { const hidden = $('desk').classList.contains('large'); if (hidden) large(false); return show(want || hidden); }
const opens = (button, id, make) => on(button, event => showWindow(id, $(button), make));
opens('name', 'film-facts', filmParts); opens('help', 'guide', guideParts); on('open-adjust', () => beside(app.side !== 'adjust', app.adjust)); on('agent', () => beside(!app.notes.open, app.notes.show));
addEventListener('pointerdown', event => { if (event.target.closest?.('#box, #takes')) holding(true); }, true);
for (const name of ['pointerup', 'pointercancel']) addEventListener(name, () => setTimeout(() => holding(false)), true);
on('theirs', () => app.project.resolve(true)); on('mine', () => app.project.resolve(false));
const KEYS = {
  ' ': () => $('play').click(), s: () => app.split(), n: () => $('snap').click(), '+': () => line.zoom(line.scale * 1.4), '=': () => line.zoom(line.scale * 1.4), '-': () => line.zoom(line.scale / 1.4), '0': () => line.fit(),
  ArrowLeft: event => app.seek(player.time - (event.shiftKey ? 1 : 1 / FPS)), ArrowRight: event => app.seek(player.time + (event.shiftKey ? 1 : 1 / FPS)), Home: () => app.seek(0), End: () => app.seek(app.project.length),
  ArrowUp: () => app.seek(Math.max(0, ...cutsNow().filter(cut => cut < player.time - .01))), ArrowDown: () => app.seek(Math.min(app.project.length, ...cutsNow().filter(cut => cut > player.time + .01))),
  Delete: event => app.remove(event.shiftKey), Backspace: event => app.remove(event.shiftKey), Escape: () => { const open = [...document.querySelectorAll('.ui-window:popover-open')].at(-1); if (open) { open.hidePopover(); return; } if (app.side === 'fix') return app.repair(false); if (app.side) return app.side === 'notes' ? app.notes.show(false) : app.adjust(false); if (!endPairs() && !endTrial()) app.select(null); redraw(); }, f: () => $('large').click(),
};
const CUTS = ['s', '+', '=', '-', '0', 'delete', 'backspace'];   // these change the cut or its scale, which Edit shows
const cutsNow = () => edit().shots.flatMap(one => [one.start, end(one)]);
addEventListener('keydown', event => {
  if (!app.project || event.target.closest('input:not([type=range]), textarea, select')) return;
  if (event.metaKey || event.ctrlKey) { if (event.key.toLowerCase() === 'z') { event.preventDefault(); $(event.shiftKey ? 'redo' : 'undo').click(); } return; }
  if (app.watching && CUTS.includes(event.key.toLowerCase())) return;
  if (app.watching && event.key.toLowerCase() === 'n') { event.preventDefault(); return app.noteHere(); }
  const act = KEYS[event.key.length === 1 ? event.key.toLowerCase() : event.key];
  if (/^(Arrow|Home|End)/.test(event.key) && event.target.closest('#box input, .ui-window input')) return;   // a handle in hand moves with the arrows itself
  if (!act || event.key === ' ' && event.target.closest('button') && !event.target.closest('#timeline')) return;
  event.preventDefault();
  attempt(() => act(event));
});
$('box').addEventListener('focusout', () => setTimeout(() => { if (app.stale && app.project) drawInspector(); }));
addEventListener('beforeunload', event => { if (app.project?.dirty || exporting) event.preventDefault(); });
/** Start with the list of films, or after a reload with the film that was open, when the browser still lets the page read it. */
async function begin() {
  const name = history.state?.film && sessionStorage.film, known = name && (await recent.all()).find(one => one.name === name);
  if (known && (name.endsWith('(demo)') || await known.handle.queryPermission?.({mode: 'readwrite'}) === 'granted')) { try { return await openHandle(known.handle); } catch (error) { console.warn('The film did not open again:', error.message); } }
  if (history.state?.film) history.replaceState(null, '');
  return drawStart();
}
await begin();
