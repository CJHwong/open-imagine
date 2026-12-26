// What a take was really made with. It comes from the request that was sent, which is saved beside the take, never from what the shot is tied to now.
import {attempt} from './dom.js';
import * as ui from './parts/parts.js';
import {picture, nameOf, poster, takeName} from './panels.js';

const known = new Map();   // request path -> what it held, or null when it cannot be read
const SEEN = {picture: 'Looks like', video: 'Moves like', source: 'Goes on from', base: 'Drawn into', first: 'First picture', last: 'Last picture', middle: 'Passes through', drive: 'Lips follow', voice: 'Voice like'};
const pathOf = one => typeof one === 'string' ? one : one?.path || Object.values(one || {}).find(value => value?.sha256)?.path || '';
function read(saved) {
  const job = saved.job || saved, ask = job.request || job, frames = (job.references || []).filter(one => one.kind === 'keyframe' || one.frame_index !== undefined), last = (ask.num_frames || 0) - 1;
  const seen = [], add = (role, one) => seen.push({role, path: pathOf(one)});
  const drawing = ask.kind === 'image' || ask.kind === 'picture';
  (job.references || []).forEach((one, at, all) => {
    if (frames.includes(one)) return add(!one.frame_index ? 'first' : one.frame_index >= last - 8 ? 'last' : 'middle', one);
    if (drawing) return add(at === all.length - 1 ? 'base' : 'picture', one);
    add(one.kind === 'video' || one.role === 'reference' ? 'video' : one.kind === 'audio' ? 'voice' : 'picture', one);
  });
  for (const one of job.pictures || ask.pictures || []) add('picture', one);
  if (job.source || ask.source) add('source', job.source || ask.source);
  if (job.audio || ask.audio) add((job.audio || ask.audio).role === 'drive' ? 'drive' : 'voice', job.audio || ask.audio);
  const rank = Object.keys({first: 1, last: 1, middle: 1, base: 1, source: 1, picture: 1, video: 1, drive: 1, voice: 1});
  return seen.sort((one, two) => rank.indexOf(one.role) - rank.indexOf(two.role));
}
/** The list for one take: at once when it was read before, else `undefined` now and `then` when it is there. */
export function madeWith(project, version, then) {
  const path = version?.provenance?.request;
  if (!path || version.render_status === 'planned') return null;
  if (known.has(path)) return known.get(path);
  known.set(path, undefined);
  attempt(async () => {
    let found = null;
    try { const text = await project.folder.text(path); found = text ? read(JSON.parse(text)) : null; } catch (error) { console.warn(`${path}:`, error.message); }
    known.set(path, found);
    if (!found) return;
    await Promise.all(found.map(one => one.path && project.media(one.path)));
    then();
  });
}
/** Who or what a file of the project is, which take of it, and whether another take is in use now. */
export function ownerOf(project, path) {
  for (const list of ['assets', 'shots']) for (const owner of project.manifest[list]) for (const version of owner.versions || [])
    if ([version.image, version.video, version.audio, version.reference_audio].includes(path)) return {list, owner, version, old: list === 'assets' && owner.selected !== version.id};
  return null;
}
const isSound = path => /\.(wav|mp3|m4a|flac)$/i.test(path), isFilm = path => /\.(mp4|mov|webm)$/i.test(path);
function titleOf(app, {role, path}, found) {
  if (role === 'drive') return 'The spoken line';
  if (!path) return 'A file that was not kept';
  if (!found) return path.split('/').slice(-3, -1).join(' ');
  if (found.list === 'assets') return nameOf(found.owner);
  return `Shot ${app.project.edit.shots.findIndex(one => one.id === found.owner.id) + 1 || found.owner.id}`;
}
/** Small faces for a clip on the timeline and under a take. */
export const facesOf = list => (list || []).filter(({path}) => path && !isSound(path) && !isFilm(path)).sort((one, two) => (two.role === 'picture') - (one.role === 'picture')).map(({path}) => path);
/** The pictures, clips and sounds that went into a take. Rest on one to see it large. */
export function madeCard(app, version) {
  const {project} = app, list = madeWith(project, version, () => app.usesRead());
  if (list === undefined) return null;
  const card = (...inside) => ui.stack({gap: 'normal', data: {madewith: ''}, inside: [ui.heading(`${takeName(version.id)} was made with`), ...inside]});
  if (!list) return card(ui.note('Nobody kept a record of this take.'));
  if (!list.length) return card(ui.note('Words only. No picture was sent.'));
  const node = card(ui.tiles({size: 'small', shape: 'square', list: list.map(one => {
    const found = one.path && ownerOf(project, one.path), newer = found && project.changed(version).find(({owner, from}) => owner === found.owner && from === found.version.id), still = one.path && !isSound(one.path) && !isFilm(one.path), asset = found?.list === 'assets';
    return {name: titleOf(app, one, found), own: asset, tag: newer ? `${SEEN[one.role]}. ${takeName(newer.to)} is in use now` : SEEN[one.role], ...still ? {src: picture(one.path)} : {icon: isFilm(one.path) ? 'video' : one.role === 'drive' || one.role === 'voice' ? 'voice' : 'music'},
      ...found ? {note: {name: titleOf(app, one, found), text: found.version.look || takeName(found.version.id)}} : {}, does: () => asset && ['character', 'setting', 'prop', 'music', 'voice'].includes(found.owner.kind) ? app.select({type: 'asset', id: found.owner.id}) : null};
  })}));
  node.querySelectorAll('.ui-picture').forEach((press, at) => { if (!list[at].path || isSound(list[at].path) || isFilm(list[at].path)) return; press.onpointerenter = () => attempt(() => app.preview(list[at].path)); press.onpointerleave = () => attempt(() => app.preview()); });
  return node;
}
