// Help with the words: a rewrite by the model's own writer, or a change you ask for. You see it before you use it.
import {$, attempt, clock, el, icon, state, toast} from './base.js';
import {rewrite, studio, studioOpen} from './make.js';
import {prepare, waitingWords} from './status.js';

let assistant = null, running = null;
const loadAssistant = async () => { try { assistant ??= await studioOpen('prompts'); } catch (error) { console.warn('No Prompt Assistant here:', error.message); assistant = {models: [], profiles: []}; } return assistant; };
export const profileFor = model => assistant?.profiles.find(profile => profile.target_models.includes(model?.id));
/** A model's own writer serves some of its modes, and the Prompt Assistant serves some models. Without either there is nothing to press. */
export function canHelp({action, model, mode}, redraw) {
  if (!model || !action || action.silent || !['picture', 'clip'].includes(action.kind)) return false;
  if (model.rewrites.includes(mode)) return true;
  if (!assistant) loadAssistant().then(() => { if (profileFor(model)) redraw(); });
  return !!(assistant?.models.length && profileFor(model));
}

/** What changed, word by word: kept, taken out, put in. */
export function difference(before, after) {
  const [a, b] = [before, after].map(text => text.split(/(\s+)/).filter(Boolean));
  if (a.length * b.length > 4e6) return [['out', before], ['in', after]];
  const best = Array.from({length: a.length + 1}, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) best[i][j] = a[i] === b[j] ? best[i + 1][j + 1] + 1 : Math.max(best[i + 1][j], best[i][j + 1]);
  const parts = [], add = (kind, word) => { if (parts.at(-1)?.[0] === kind) parts.at(-1)[1] += word; else parts.push([kind, word]); };
  let i = 0, j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { add('same', a[i++]); j++; }
    else if (j >= b.length || i < a.length && best[i + 1][j] >= best[i][j + 1]) add('out', a[i++]);
    else add('in', b[j++]);
  }
  return parts;
}
const modeOf = (now, pictures) => {   // which of the writer's own grammars fits what is attached
  if (now.action.id === 'extend') return 'extend';
  const roles = now.media.map(one => one.role), other = roles.some(role => !['start', 'end'].includes(role));
  if (!roles.length) return 't2va';
  if (other || !pictures) return 'ref2va';
  return roles.includes('start') ? roles.includes('end') ? 'fl2va' : 'i2va' : 'l2va';
};
/** now: {action, model, media, labels, seconds, text}. `use` puts the words in the box. */
export async function openWords(now, show, use) {
  await loadAssistant();
  const profile = profileFor(now.model), writers = profile ? assistant.models : [], box = el('div', {className: 'words', data: {kind: now.action.kind}});
  const say = el('input', {type: 'text', placeholder: 'Make it night, keep the rest', 'aria-label': 'What to change'}), note = el('p', {className: 'hint', role: 'status'});
  const writer = writers.length ? el('select', {'aria-label': 'Writer', onchange: () => attempt(async () => { await studioOpen('prompts/model', {model: writer.value}); assistant.selected = writer.value; })}, ...writers.map(one => el('option', {value: one.id, textContent: one.name, title: one.description}))) : null;
  if (writer) writer.value = assistant.selected;
  const buttons = [];
  const work = async (label, ask) => {
    running?.abort();
    const mine = running = new AbortController(), asked = $('text').value;
    state.writing = true;   // the top bar must not call this somebody else's work
    for (const button of buttons) button.disabled = true;
    const since = Date.now(), spent = el('b', {textContent: '0:00'}), tick = setInterval(() => { spent.textContent = clock((Date.now() - since) / 1000); }, 500);
    note.classList.remove('bad');
    note.textContent = '';
    room.hidden = out.hidden = true;
    show(null);   // the progress is in the box itself, where the words are
    const head = el('b', {textContent: label}), hint = el('p', {textContent: 'Usually 15 to 40 seconds. The first time loads the writer, so it can take a minute.'}), tell = (words, about) => { head.textContent = words; hint.textContent = about; };
    $('writing').replaceChildren(icon('pen'), head, spent, el('button', {type: 'button', className: 'ghost', textContent: 'Stop', onclick: () => mine.abort()}), el('i', {className: 'going'}), hint);
    $('writing').hidden = false;
    $('box').classList.add('writing');
    $('help-words').disabled = true;
    try { const answer = await ask(mine.signal, tell); note.textContent = ''; if ($('text').value === asked) result(answer); else { show(null); toast('Your words changed in the meantime, so the new wording was dropped.'); } }
    catch (error) { if (mine.signal.aborted) { if (running === mine) toast('Stopped. Your words were not changed.'); } else { full(error, absent => work(label, absent ? async (signal, tell) => {
      if (!await prepare(absent, async news => { tell(waitingWords(news), 'Only the first time. Your words are rewritten right after it.'); return signal.aborted; })) throw new Error('The download was stopped.');
      tell(label, 'Usually 15 to 40 seconds. The first time loads the writer, so it can take a minute.');
      return ask(signal, tell);
    } : ask)); console.error(error); } }
    finally { clearInterval(tick); for (const button of buttons) button.disabled = false; if (running === mine) { state.writing = false; $('writing').hidden = true; $('box').classList.remove('writing'); $('help-words').disabled = false; } }
  };
  /** A Studio that keeps other models loaded refuses the writer, and never unloads them by itself. So the page offers to. */
  function full(error, again) {
    const crowded = /does not fit beside/.test(error.message), absent = error.code === 'model_not_ready' && error.backend;
    note.classList.add('bad');
    note.textContent = crowded ? 'Your words were not changed. Other models fill the server\'s memory, so the writer cannot load.' : absent ? 'Your words were not changed. The model that writes is not on the server yet. It has to be downloaded once, and that can take a while.' : error.message;
    note.classList.toggle('bad', !absent);
    room.hidden = !crowded && !absent;
    room.textContent = absent ? 'Download it and go on' : 'Make room and try again';
    room.title = absent ? '' : ROOM;
    room.onclick = async () => {
      if (absent) return again(absent);
      room.disabled = true;
      try { await studio('memory/release', {open: true, body: {}}); await again(); }
      catch (failure) { note.textContent = failure.status === 409 ? 'Something is being made right now. Try again when it ends.' : failure.message; }
      finally { room.disabled = false; }
    };
    show(box);
  }
  const ROOM = 'Unloads the models that are not in use. Each one loads again the next time it is needed, which takes a little longer.';
  const room = el('button', {type: 'button', className: 'main', textContent: 'Make room and try again', hidden: true});
  const assist = (operation, instruction) => signal => {
    const pictures = now.media.filter(one => one.item.kind === 'picture'), max = assistant.models.find(one => one.id === assistant.selected)?.max_images || 0;
    return studioOpen(`prompts/${operation}`, {prompt: $('text').value, profile: profile.id, model: assistant.selected, target_mode: modeOf(now, pictures.length), ...now.seconds && {duration_seconds: now.seconds}, ...now.labels?.length && {reference_labels: now.labels}, ...instruction && {instruction}, pictures: pictures.slice(0, max)}, signal);
  };
  const own = el('button', {type: 'button', className: 'ghost', onclick: () => work('Rewriting', profile ? assist('enhance') : signal => rewrite(now, $('text').value, signal))}, icon('pen'), 'Rewrite it for me');
  buttons.push(own);
  const change = profile && el('button', {type: 'submit', className: 'ghost', textContent: 'Change it'});
  if (change) buttons.push(change);
  const out = el('div', {className: 'proposal', hidden: true});
  function result(answer) {
    const before = $('text').value, area = el('textarea', {rows: 6, value: answer.prompt, 'aria-label': 'New words'}), parts = difference(before, answer.prompt), kept = parts.filter(([kind]) => kind === 'same').reduce((sum, [, words]) => sum + words.trim().length, 0);
    const fresh = kept < answer.prompt.length * .4;   // nearly all of it is new, so marking what is new would paint every line
    const diff = el('p', {className: 'diff', tabIndex: 0}, ...fresh ? [answer.prompt] : parts.map(([kind, words]) => kind === 'same' ? words : el(kind === 'in' ? 'ins' : 'del', {textContent: words})));
    out.replaceChildren(diff, el('details', {}, el('summary', {textContent: 'Edit before using'}, icon('caret')), area), ...[answer.note, answer.warning].filter(Boolean).map((text, index) => el('p', {className: `hint${text === answer.warning ? ' bad' : ''}`, textContent: text})),
      el('div', {className: 'buttons'}, el('button', {type: 'button', className: 'main', textContent: 'Use these words', onclick() { use(area.value, before); }}), el('button', {type: 'button', className: 'ghost', textContent: 'Keep mine', onclick() { out.hidden = true; show(null); }})));
    out.hidden = false;
    show(box);
  }
  box.append(el('div', {className: 'buttons'}, own), ...change ? [el('form', {className: 'joined', onsubmit(event) { event.preventDefault(); if (say.value.trim()) work('Changing it', assist('refine', say.value.trim())); else say.focus(); }}, say, change)] : [], ...writer ? [el('label', {className: 'row'}, el('span', {className: 'name', textContent: 'Writer'}), writer)] : [],
    ...profile ? [el('p', {className: 'hint', textContent: 'The writer runs on your server but cannot run as a private job. It keeps your last request in memory until it is unloaded.'})] : [], note, room, out);
  show(box);
  if (!$('text').value.trim()) { for (const button of buttons) button.disabled = true; note.textContent = 'Write a few words in the box first.'; }
  else if (!profile) own.click();   // nothing to choose, so the press that opened this is enough
}
