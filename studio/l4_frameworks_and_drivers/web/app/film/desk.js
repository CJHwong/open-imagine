// What makes the editor behave like an app: a menu on everything, one press outside closes it, Back goes to the films, and pictures can be dropped in.
import {closeMenu, context, menuOpen, openMenu} from '../context.js';
import {tip} from '../tips.js';
import {$, attempt, toast} from './dom.js';
import {end, linesOf, selectedOf} from './project.js';
import {NOTES} from './notes.js';
import {closeWindow} from './windows.js';
import {listen, nameOf, poster, takeAt, takeName, renameAsset, renameTake, takeDrop, titleOf, usesOf, wordsOf, writeHere} from './panels.js';

const TEXT = 'input:not([type=range]), textarea, .pickable', HOLD = 450;
let app;
const row = (label, icon, act, more = {}) => ({label, icon, act: () => attempt(act), ...more});
const copy = async text => { await navigator.clipboard.writeText(text); toast('Words copied.'); };
const write = what => { app.take(what); setTimeout(writeHere, 80); };

// ---- What can be done with each thing --------------------------------------------------------------------------
const ROWS = {
  shot(what) {
    const {project} = app, segment = project.edit.shots.find(one => one._key === what.key), shot = segment && project.shot(segment.id);
    if (!segment) return [];
    const words = wordsOf(shot, project.versionOf(segment)), remove = [row('Remove', 'trash', () => app.remove(), {key: '⌫', risky: true}), app.closing() ? row('Remove, keep the space', 'trash', () => app.remove(true), {key: '⇧⌫', risky: true}) : row('Remove, close the space', 'trash', () => app.remove(true), {key: '⇧⌫', risky: true})];
    if (!segment.clip) return [row('Write the words', 'text', () => write(what)), shot && row('Use a clip of yours', 'folder', () => app.importClip(segment)), words && !app.offline && !app.jobFor(segment) && row('Make this shot', 'video', () => app.makeWritten(segment)), null, ...remove];
    const go = mode => () => { app.take(what); app.setMode(segment, mode); };
    return [row('Play from here', 'play', () => app.playFrom(segment.start)), null, row('New take', 'plus', go('new')), row('Change it', 'pen', go('change')), row(app.isPiece(segment) ? 'Redo this piece' : 'Redo a part', 'repeat', go('redo')), row('Keep going', 'film-next', go('extend')), row('Give it sound', 'music', go('sound')), row('First picture', 'image', go('frame')), null,
      app.canSplit(segment) && row('Split at the playhead', 'cut', () => app.split(), {key: 'S'}), shot && row('Add a spoken line', 'voice', () => app.addLine(segment)), words && row('Copy words', 'text', () => copy(words)), row('Use a clip of yours', 'folder', () => app.importClip(segment)), row('Save the clip', 'download', () => app.saveCopy(segment.clip)), null, ...remove];
  },
  gap: what => [row('Write a shot here', 'text', () => write(what)), row('Close the gap', 'close-gap', () => app.closeGap(what), {key: '⌫'})],
  title: what => [row('Change the words', 'text', () => write(what)), row('Start at the playhead', 'tray-arrow', () => app.startHere('titles', what.key)), null, row('Remove', 'trash', () => app.remove(), {key: '⌫', risky: true})],
  sound: what => [row('Start at the playhead', 'tray-arrow', () => app.startHere('sounds', what.key)), null, row('Remove', 'trash', () => app.remove(), {key: '⌫', risky: true})],
  line(what) { const line = linesOf(app.project.shot(what.shot)).find(one => one.at === what.at); return [row('Change the words', 'text', () => write(what)), line?.line && row('Copy words', 'text', () => copy(line.line)), null, row('Remove', 'trash', () => app.remove(), {key: '⌫', risky: true})]; },
  asset(what) {
    const gone = [null, row('Remove', 'trash', () => app.removeAsset(what.id), {key: '⌫', risky: true})], {project} = app, asset = project.asset(what.id), now = app.shotNow(), shot = now && project.shot(now.id), picture = poster(selectedOf(asset));
    if (['voice', 'music'].includes(asset.kind)) { const now = selectedOf(asset), path = now?.audio || now?.reference_audio; return [row('Rename', 'text', () => renameAsset(what.id)), path && row('Hear it', 'play', () => { app.select(what); return listen(path); }), path && asset.kind === 'music' && row('Put it in the film', 'tray-arrow', () => app.addSound(path)), ...gone]; }
    return [row('Rename', 'text', () => renameAsset(what.id)), picture && row('Change this picture', 'pen', () => write(what)), !picture && row('Describe it', 'text', () => write(what)), row('Use a file', 'folder', () => app.importPicture(asset)), picture && row('Save the picture', 'download', () => app.saveCopy(picture)), null,
      picture && shot && !usesOf(shot).includes(asset.id) && row(`Put in shot ${project.edit.shots.indexOf(now) + 1}`, 'film-next', () => app.drop(now, asset.id)), ...gone];
  },
  take({id}) {
    const {now, take} = takeAt(id) || {};
    if (!take) return [];
    const mark = (status, label, off, icon) => row(take.review_status === status ? off : label, icon, () => app.judge(now, take, status));
    return [take !== now.now && row(`Use ${takeName(id).toLowerCase()}`, 'check', () => now.use(take)), now.list === 'assets' && row('Name it', 'pen', () => renameTake(id, document.querySelector(`#takes [data-id="${CSS.escape(id)}"] .ui-icon`))), take.prompt && row('Copy words', 'text', () => copy(take.prompt)), row('Save a copy', 'download', () => app.saveCopy(take.video || poster(take))), null, mark('approved', 'Approve', 'Not approved', 'picked'), mark('revise', 'Needs work', 'No longer needs work', 'flag')];
  },
  film: () => [row('Play', 'play', () => $('play').click()), row('Add a title here', 'text', () => app.addTitle()), row('Add an empty shot', 'plus', () => app.addShot()), null, row('Show the whole film', 'fit', () => $('fit').click(), {key: '0'})],
};
/** What was pressed, as the editor names it. */
function whatOf(node) {
  const {type, key, id, shot, at, start, duration} = node.closest?.('[data-type]')?.dataset || {}, take = node.closest?.('#takes .ui-tile[data-id]')?.dataset.id, person = node.closest?.('#cast [data-id]')?.dataset.id;
  if (node.closest?.('#takes [data-madewith]')) return null;
  if (take) return {type: 'take', id: take};
  if (person) return {type: 'asset', id: person};
  if (type === 'gap') return {type, start: Number(start), duration: Number(duration)};
  if (type === 'line') return {type, shot, at: Number(at), segment: key};
  if (type) return {type, key};
  if (node.closest?.('#stage')) return app.picked()?.type === 'asset' ? app.picked() : app.shotNow() ? {type: 'shot', key: app.shotNow()._key} : {type: 'film'};
  return node.closest?.('#timeline') ? {type: 'film'} : null;
}
function menuOf(what, x, y) {
  if (!['take', 'film'].includes(what.type) && JSON.stringify(what) !== JSON.stringify(app.picked())) app.take(what);
  const rows = ROWS[what.type](what).map(one => one === null ? null : one || undefined).filter(one => one !== undefined);
  closeWindow();
  if (rows.length) openMenu(rows, {x, y});
}

/** One press outside closes the menu, and does nothing else. */
let swallow = false, timer = 0, from = null;
document.addEventListener('pointerdown', event => {
  swallow = menuOpen() && !context.contains(event.target);
  if (swallow) { closeMenu(); event.preventDefault(); event.stopPropagation(); return; }
  clearTimeout(timer);
  from = event.pointerType === 'touch' && app.project && !event.target.closest('#context') && whatOf(event.target) ? [event.clientX, event.clientY] : null;
  if (from) timer = setTimeout(() => { swallow = true; menuOf(whatOf(event.target), ...from); }, HOLD);
}, true);
document.addEventListener('pointermove', event => { if (from && Math.hypot(event.clientX - from[0], event.clientY - from[1]) > 10) { clearTimeout(timer); from = null; } }, true);
for (const over of ['pointerup', 'pointercancel']) document.addEventListener(over, () => clearTimeout(timer), true);
document.addEventListener('click', event => { if (swallow && event.isTrusted) { swallow = false; event.preventDefault(); event.stopPropagation(); } }, true);
addEventListener('contextmenu', event => {
  if (event.target.closest(TEXT) || event.shiftKey) return;   // text keeps the browser's menu, for copy and spelling. Shift asks for it anywhere
  event.preventDefault();
  if (event.pointerType === 'touch' || context.contains(event.target)) return;
  const what = app.project && whatOf(event.target);
  if (what) menuOf(what, event.clientX, event.clientY); else closeMenu();
});
addEventListener('keydown', event => { if (menuOpen() && event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); closeMenu(); } }, true);
document.addEventListener('dragstart', event => { if (!event.target.closest?.(`#cast .ui-person, ${TEXT}`)) event.preventDefault(); });

// ---- A picture dropped from the computer --------------------------------------------------------------------------
const picturesIn = event => [...event.dataTransfer?.items || []].some(one => one.kind === 'file');
addEventListener('dragover', event => { if (picturesIn(event)) { event.preventDefault(); event.dataTransfer.dropEffect = app.project && assetUnder(event) ? 'copy' : 'none'; } });
const assetUnder = event => { const id = event.target.closest?.('#cast [data-id]')?.dataset.id || event.target.closest?.('#stage, #box') && app.picked()?.type === 'asset' && app.picked().id; return id && app.project.asset(id); };
addEventListener('drop', event => {
  if (!picturesIn(event)) return;
  event.preventDefault();
  const asset = app.project && assetUnder(event), file = [...event.dataTransfer.files].find(one => /^image\/(png|jpeg|webp)$/.test(one.type));
  if (asset && file && asset.kind !== 'voice') attempt(() => app.importPicture(asset, file)); else if (app.project) toast('Drop a picture on a person, a place or a thing.');
});

/** `given` is the editor. Every fixed button gets its note here. */
export function desk(given) {
  app = given;
  app.menu = menuOf;
  app.addMenu = (x, y) => openMenu([row('A person', 'person', () => app.addAsset('character')), row('A place', 'place', () => app.addAsset('setting')), row('A thing', 'thing', () => app.addAsset('prop')), row('Music to make', 'music', () => app.addAsset('music')), row('More of the story', 'text', () => app.lay('', true)), null,
    row('A clip of yours', 'video', () => app.importClip()), row('A song or a sound', 'folder', () => app.importSound('music')), row('A voice to copy', 'voice', () => app.importSound('voice'))], {x, y});
  for (const node of document.querySelectorAll('#bar [id], #tools [id], #transport [id], #open')) if (NOTES[node.id]) { tip(node, NOTES[node.id]); node.removeAttribute('title'); }
  $('cast').ondblclick = event => { const id = document.elementFromPoint(event.clientX, event.clientY)?.closest('#cast .ui-person')?.dataset.id; if (id) { if (app.picked()?.id !== id) app.select({type: 'asset', id}); requestAnimationFrame(() => requestAnimationFrame(() => renameAsset(id))); } };
  // Someone from the left, dropped on the box, goes into the shot.
  $('box').ondragover = event => { if (event.dataTransfer.types.includes('text/asset')) event.preventDefault(); };
  $('box').ondrop = event => { const one = event.dataTransfer.getData('text/asset'); if (one) takeDrop(one); };
  addEventListener('storage', event => { if (event.key === 'theme') { if (event.newValue) document.documentElement.dataset.theme = event.newValue; else delete document.documentElement.dataset.theme; app.drawn(); } });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => app.drawn());
}
export const named = shot => { const words = wordsOf(shot, selectedOf(shot)).split(/\s+/).slice(0, 6).join(' ').replace(/[.,;:]$/, ''); return words ? `“${words}”` : 'The shot'; };
