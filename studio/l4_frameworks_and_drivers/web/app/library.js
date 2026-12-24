// Working on many things at once: favourites, filters, selection, saving in bulk and bringing a backup back.
import {fromBackup, isEarlier} from './earlier.js';
import {$, attempt, el, icon, local, state, toast} from './base.js';
import {unzip, zip} from './zip.js';

let acts = {};
export const libraryActs = given => { acts = given; };
state.model_find = ''; state.mode_find = ''; state.starred = false; state.oldest = false;
state.picked = null;   // a set of IDs while selecting, or null

const modelOf = item => item.recipe?.model || '';
export function kept(item) {
  const find = state.find.trim().toLowerCase(), recipe = item.recipe || {}, name = state.models.find(model => model.id === recipe.model)?.name || '';
  const said = `${item.text} ${item.title || ''} ${item.id} ${recipe.model || ''} ${name} ${recipe.seed ?? ''} ${recipe.lyrics || ''}`.toLowerCase();
  return (!state.kind || item.kind === state.kind) && (!state.starred || item.starred) && (!state.model_find || modelOf(item) === state.model_find)
    && (!state.mode_find || recipe.action === state.mode_find) && (!find || said.includes(find));
}
export const inOrder = items => state.oldest ? [...items].reverse() : items;
export const filtering = () => !!(state.find || state.model_find || state.mode_find || state.starred);

// ---- The filter menu -----------------------------------------------------------------------------
const pick = (label, options, now, act) => { const select = el('select', {'aria-label': label, onchange: () => act(select.value)}, ...options.map(([value, text]) => el('option', {value, textContent: text}))); select.value = now; return el('label', {className: 'row'}, el('span', {className: 'name', textContent: label}), select); };
const check = (label, on, act) => { const box = el('input', {type: 'checkbox', checked: on, onchange: () => act(box.checked)}); return el('label', {className: 'tick'}, box, label); };
export function drawFilter(ACTIONS) {
  const ids = [...new Set(state.items.map(modelOf).filter(Boolean))], used = new Set(state.items.map(item => item.recipe?.action).filter(Boolean));
  const set = (name, value) => { state[name] = value; drawFilter(ACTIONS); acts.draw(); };
  const count = [state.model_find, state.mode_find, state.starred, state.oldest].filter(Boolean).length;
  $('filter').replaceChildren(
    pick('Model', [['', 'Any'], ...ids.map(id => [id, state.models.find(model => model.id === id)?.name || id])], state.model_find, value => set('model_find', value)),
    pick('How it was made', [['', 'Anything'], ...ACTIONS.filter(action => used.has(action.id)).map(action => [action.id, action.label])], state.mode_find, value => set('mode_find', value)),
    pick('Order', [['', 'Newest first'], ['old', 'Oldest first']], state.oldest ? 'old' : '', value => set('oldest', !!value)),
    check('Favourites only', state.starred, value => set('starred', value)),
    ...count ? [el('button', {type: 'button', className: 'ghost', textContent: 'Clear', onclick() { Object.assign(state, {model_find: '', mode_find: '', starred: false, oldest: false}); drawFilter(ACTIONS); acts.draw(); }})] : []);
  $('filter-open').dataset.count = count || '';
}

// ---- Favourites ----------------------------------------------------------------------------------
export async function star(items, on = items.some(item => !item.starred)) {
  for (const item of items) await local.edit(item.id, {starred: on});
  await acts.load();
}

// ---- Selecting -----------------------------------------------------------------------------------
export function select(on) {
  state.picked = on ? new Set() : null;
  document.body.classList.toggle('picking', !!on);
  drawPicked();
  acts.draw();
}
export function toggle(items) {
  const on = !items.every(item => state.picked.has(item.id));
  for (const item of items) on ? state.picked.add(item.id) : state.picked.delete(item.id);
  drawPicked();
  acts.draw();
}
const chosen = () => state.items.filter(item => state.picked?.has(item.id));
export function drawPicked() {
  const items = chosen(), none = !items.length, act = (label, name, work) => el('button', {type: 'button', className: 'ghost', disabled: none, onclick: () => attempt(work)}, icon(name), label);
  $('picked').hidden = !state.picked;
  if (!state.picked) return;
  $('picked').replaceChildren(el('b', {textContent: none ? 'Pick things to work on' : `${items.length} selected`}),
    el('button', {type: 'button', className: 'ghost', textContent: 'All of them', onclick() { for (const item of acts.shown()) state.picked.add(item.id); drawPicked(); acts.draw(); }}),
    act('Save', 'download', () => save(items)), act(items.some(item => !item.starred) ? 'Favourite' : 'Not a favourite', 'star', () => star(items).then(drawPicked)),
    act('Remove', 'trash', async () => {
      for (const item of items) await local.remove(item.id, true);
      select(false);
      await acts.load();
      toast(`Removed ${items.length}. They are erased when you next open the page.`, 'Undo', () => attempt(async () => { for (const item of items) await local.remove(item.id, false); await acts.load(); }));
    }), el('button', {type: 'button', className: 'ghost', textContent: 'Done', onclick: () => select(false)}));
}

// ---- Saving and bringing back --------------------------------------------------------------------
const PART = 1.5e9;   // a browser holds one ZIP file in memory, so a big library becomes several
/** One picked thing is saved as it is. A backup is always a ZIP. More become a ZIP that "Bring back a backup" reads. */
export async function save(items, whole = false) {
  if (items.length === 1 && !whole) { const file = await local.file(items[0].id); give(file.blob, file.name); return; }
  const parts = [[]];
  let size = 0;
  for (const item of items) {
    const file = await local.file(item.id);
    if (size + file.blob.size > PART && parts.at(-1).length) { parts.push([]); size = 0; }
    size += file.blob.size;
    parts.at(-1).push(item.id);
  }
  const day = new Date().toLocaleDateString('sv');
  for (const [index, ids] of parts.entries()) give(await zip((await Promise.all(ids.map(id => local.backup(id)))).flat()), `open-imagine-${day}${parts.length > 1 ? `-${index + 1}-of-${parts.length}` : ''}.zip`);
  toast(`Saved ${items.length} item${items.length === 1 ? '' : 's'}${parts.length > 1 ? ` in ${parts.length} files` : ''}, with their words and settings.`);
}
function give(blob, name) {
  const link = el('a', {href: URL.createObjectURL(blob), download: name});
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
/** A backup is a ZIP from here, or the files of a folder saved from here. What is already here stays as it is. */
export async function bringBack(files) {
  const found = new Map();
  for (const file of files) {
    if (/\.zip$/i.test(file.name)) for (const [name, blob] of await unzip(file)) found.set(name, blob);
    else found.set(file.name, file);
  }
  if (isEarlier(found)) {
    const {added, bad, all} = await fromBackup(found);
    await acts.load();
    toast(`Brought back ${added}.${all - added - bad ? ` ${all - added - bad} were already here.` : ''}${bad ? ` ${bad} could not be read.` : ''}`);
    return;
  }
  const facts = [...found.keys()].filter(name => name.endsWith('.json') && found.has(name.slice(0, -5)));
  if (!facts.length) throw new Error('That is not a backup from this page. Pick the ZIP file, or every file in the folder.');
  let added = 0, bad = 0;
  for (const name of facts) {
    try { added += await local.restore(JSON.parse(await found.get(name).text()), found.get(name.slice(0, -5))); }
    catch (error) { bad++; console.error(name, error); }
  }
  await acts.load();
  toast(`Brought back ${added}.${facts.length - added - bad ? ` ${facts.length - added - bad} were already here.` : ''}${bad ? ` ${bad} could not be read.` : ''}`);
}
