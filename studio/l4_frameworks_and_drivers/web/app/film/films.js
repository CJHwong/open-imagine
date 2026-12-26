// The list of films on the first screen: what each one looks like, kept in the browser. The folders are only read here, never written.
import {frames} from '../media.js';
import {Folder} from './folder.js';
import {recent} from './project.js';

const WIDE = 560, TALL = 315;   // twice the size of a card, for a fine screen
const read = async (folder, path) => { try { return JSON.parse(await folder.text(path)); } catch { return null; } };   // a film with a broken file still has its card, and says what is wrong when it is opened
const now = shot => shot?.versions?.find(take => take.id === shot.selected) || shot?.versions?.at(-1);
const faceOf = take => take?.image || take?.reference || take?.storyboard_image;
async function small(picture) {
  // The card is wide. Of a tall picture it takes the part a little above the middle, where people are.
  const share = Math.max(WIDE / picture.width, TALL / picture.height), wide = WIDE / share, tall = TALL / share, canvas = new OffscreenCanvas(WIDE, TALL), pen = canvas.getContext('2d');
  pen.imageSmoothingQuality = 'high'; pen.drawImage(picture, (picture.width - wide) / 2, (picture.height - tall) * .32, wide, tall, 0, 0, WIDE, TALL); picture.close?.();
  return canvas.convertToBlob({type: 'image/webp', quality: .86});
}
/** The first picture there is: the take that opens the film, else a first picture or someone in it, else a frame of the clip. */
async function faceFor(folder, manifest, cut) {
  const shots = manifest.shots || [], first = [...cut?.shots || []].sort((one, two) => one.start - two.start)[0], shot = shots.find(one => one.id === first?.id), plays = first?.clip && shot?.versions?.find(take => take.video === first.clip);
  for (const path of [faceOf(plays), shot?.start_picture, ...shots.map(one => one.start_picture || faceOf(now(one))), ...(manifest.assets || []).map(asset => faceOf(now(asset)))].filter(Boolean)) {
    const file = await folder.file(path);
    if (file) try { return await small(await createImageBitmap(file)); } catch (error) { console.warn(`${path} cannot be shown:`, error.message); }
  }
  const clip = first?.clip && await folder.file(first.clip);
  return clip ? small(await createImageBitmap((await frames(clip, [Math.round((first.clip_in || 0) * 24)]))[0])) : null;
}
/** What the card of a film says. Null when the folder holds no film. */
export async function glance(handle) {
  const folder = new Folder(handle), manifest = await read(folder, 'project.json');
  if (!manifest) return null;
  const cut = await read(folder, '07-edit/edit.json'), shots = cut?.shots || manifest.shots || [];
  return {title: manifest.title || handle.name, shots: shots.length, seconds: Math.max(0, ...shots.map(one => (one.start || 0) + (one.duration || 0))), face: await faceFor(folder, manifest, cut).catch(error => { console.warn(`${handle.name} has no picture:`, error.message); return null; })};
}
/** The films directly inside a folder. */
export async function filmsIn(handle) {
  const found = [];
  for await (const one of handle.values()) if (one.kind === 'directory' && await new Folder(one).file('project.json')) found.push(one);
  return found;
}
/** Puts films on the list without opening them. The one changed last comes first. */
export async function listAll(handles) {
  for (const handle of handles) await recent.keep(handle, {...await glance(handle), at: (await new Folder(handle).file('project.json')).lastModified});
}
const links = new Map();
/** The address of a kept picture. The old one is given back when the picture changes. */
export function faceUrl({name, face}) {
  const held = links.get(name);
  if (held?.face.size === face.size) return held.url;
  if (held) URL.revokeObjectURL(held.url);
  const url = URL.createObjectURL(face);
  links.set(name, {face, url});
  return url;
}
