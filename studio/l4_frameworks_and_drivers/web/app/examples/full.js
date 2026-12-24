// A sample gallery to try the page with many works: open the page with ?full=600. It lives in this tab's memory and never meets your own.
import {EXAMPLES} from './list.js';
const HOUR = 3600, fetched = new Map();
const get = name => { if (!fetched.has(name)) fetched.set(name, fetch(new URL(name, import.meta.url)).then(answer => answer.blob())); return fetched.get(name); };
const TYPE = {jpg: 'image/jpeg', m4a: 'audio/mp4'};
export async function fill(count) {
  const kinds = await Promise.all(EXAMPLES.map(async one => ({one, blob: new Blob([await get(one.file)], {type: TYPE[one.file.split('.').pop()]}), thumb: one.bars ? undefined : await get(one.file)})));
  let at = Date.now() / 1000;
  return Array.from({length: count}, (_, index) => {
    const {one, blob, thumb} = kinds[(index * 7 + Math.floor(index / kinds.length) * 3) % kinds.length], {text} = one.recipe, kind = one.bars ? one.recipe.kind : 'picture', id = `sample-${index}`;
    at -= HOUR * (index < 12 ? .4 : index < 40 ? 4 : 14);
    return {id, stack: id, kind, at, made: true, project: 'Library', name: `${id}.${one.file.split('.').pop()}`, text, blob, thumb, ...!one.bars && {width: Math.round(1000 * one.ratio), height: 1000}, ...kind !== 'picture' && {seconds: 5}, ...one.bars && {peaks: one.bars.map(high => high / 100)}, recipe: one.recipe};
  });
}
