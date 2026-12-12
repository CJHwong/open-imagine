import {t, plural} from '../lib/i18n.js';
import {seconds as formatSeconds} from '../lib/time-format.js';

// The References tray: what the clip shows or follows, on no frame of its own. It lists the
// pictures, reference clips and audio references the mode in force declares, in the order the
// run sends them, which is the order the model numbers them in. The plan route names each one;
// the tray shows those names and does not count them itself. An entry the mode does not use
// stays in the tray, marked with the reason, until the person removes it or switches back.

function iconButton(action, icon, label, dataset = {}, className = 'video-audio-remove') {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = className + ' labeled-action icon-only';
  button.dataset.action = action;
  Object.assign(button.dataset, dataset);
  button.setAttribute('aria-label', label);
  button.innerHTML = `<svg class="icon" aria-hidden="true"><use href="#i-${icon}"/></svg><span class="control-label"></span>`;
  return button;
}

function removeButton(entry) {
  // A picture's Remove keeps the action it always had, so a script that pressed it still does.
  const action = entry.kind === 'picture' ? 'remove-picture' : 'remove-tray-entry';
  const label = entry.kind === 'picture' ? t('video.picture.remove', {name: entry.name})
    : t(`video.tray.remove.${entry.kind}`, {name: entry.name});
  const button = iconButton(action, 'x', label, {entryId: entry.id, pictureId: entry.id});
  button.querySelector('.control-label').textContent = t('ui.action.remove');
  return button;
}

export function labelButton(label, name) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'video-picture-label';
  button.dataset.action = 'insert-picture-label';
  button.dataset.label = label;
  button.textContent = label;
  button.setAttribute('aria-label', t('video.picture.insert', {label, name}));
  return button;
}

// What the row says about its media: a clip's length and size, a track's length.
function facts(entry) {
  const parts = [];
  if (entry.seconds) parts.push(formatSeconds(entry.seconds));
  if (entry.kind !== 'audio' && entry.width && entry.height) parts.push(`${entry.width} × ${entry.height}`);
  const line = document.createElement('span');
  line.className = 'video-tray-facts num';
  line.textContent = parts.join(', ');
  line.hidden = !parts.length;
  return line;
}

function pictureThumb(entry) {
  const thumb = document.createElement('div');
  thumb.className = 'video-source-thumb';
  const image = document.createElement('img');
  image.src = entry.src;
  image.alt = '';
  thumb.append(image);
  return thumb;
}

// A clip plays in its own print, muted, so a press previews the motion without the page's sound.
function videoThumb(entry) {
  const thumb = document.createElement('button');
  thumb.type = 'button';
  thumb.className = 'video-source-thumb video-tray-play';
  thumb.dataset.action = 'preview-tray-entry';
  thumb.dataset.entryId = entry.id;
  thumb.setAttribute('aria-label', t('video.tray.playClip', {name: entry.name}));
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.preload = 'metadata';
  video.loop = true;
  if (entry.url) video.src = entry.url;
  if (entry.thumbnailUrl) video.poster = entry.thumbnailUrl;
  thumb.append(video);
  return thumb;
}

function audioThumb(entry) {
  const thumb = document.createElement('button');
  thumb.type = 'button';
  thumb.className = 'video-audio-badge music-reference-play video-tray-play';
  thumb.dataset.action = 'preview-tray-entry';
  thumb.dataset.entryId = entry.id;
  thumb.setAttribute('aria-label', t('video.tray.playAudio', {name: entry.name}));
  thumb.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-music"/></svg>';
  return thumb;
}

const THUMBS = {picture: pictureThumb, video: videoThumb, audio: audioThumb};

function moveButtons(entry, position, count) {
  const box = document.createElement('div');
  box.className = 'video-tray-move';
  const up = iconButton('move-tray-entry', 'tray-arrow', t('video.tray.moveUp', {name: entry.name}),
    {entryId: entry.id, step: '-1'}, 'video-tray-step');
  const down = iconButton('move-tray-entry', 'tray-arrow', t('video.tray.moveDown', {name: entry.name}),
    {entryId: entry.id, step: '1'}, 'video-tray-step');
  up.querySelector('.control-label').textContent = t('video.tray.up');
  down.querySelector('.control-label').textContent = t('video.tray.down');
  up.classList.add('video-tray-up');
  up.disabled = position === 0;
  down.disabled = position === count - 1;
  box.append(up, down);
  return box;
}

function entryLabels(entry, labels) {
  const names = document.createElement('div');
  names.className = 'video-tray-labels';
  (labels.get(entry.id) || []).forEach((label) => names.append(labelButton(label, entry.name)));
  if (!names.childElementCount) {
    const pending = document.createElement('span');
    pending.className = 'video-tray-pending';
    pending.textContent = t('video.tray.labelPending');
    names.append(pending);
  }
  return names;
}

// A plan response only changes the names. Replacing the entire tray interrupts
// a playing clip and starts another metadata read for every video.
export function updateTrayLabels(list, entries, labels) {
  for (const row of list.querySelectorAll('.video-picture')) {
    const entry = entries.find(one => one.id === row.dataset.entryId);
    if (!entry) continue;
    const names = row.querySelector('.video-tray-labels');
    const next = entryLabels(entry, labels);
    if (names.isEqualNode(next)) continue;
    const focused = names.querySelector('button:focus')?.dataset.label;
    names.replaceWith(next);
    if (focused) Array.from(next.children).find(button =>
      tokenKind(button.dataset.label || '') === tokenKind(focused))?.focus({preventScroll: true});
  }
}

function entryRow(entry, position, count, {labels, unused, soundFor, switchFor}) {
  const item = document.createElement('div');
  item.className = `video-audio video-picture video-tray-${entry.kind}`;
  item.dataset.entryId = entry.id;
  item.dataset.kind = entry.kind;
  item.setAttribute('role', 'group');
  item.setAttribute('aria-label', entry.name);
  const text = document.createElement('div');
  text.className = 'video-picture-text';
  const names = entryLabels(entry, labels);
  const title = document.createElement('span');
  title.className = 'video-audio-name';
  // Keep the take number and extension visible when a long common prefix is clipped.
  const letters = Array.from(entry.name);
  if (letters.length > 14) {
    const prefix = document.createElement('span');
    prefix.textContent = letters.slice(0, -9).join('');
    title.append(prefix, letters.slice(-9).join(''));
  } else title.textContent = entry.name;
  title.title = entry.name;
  text.append(title, facts(entry), names);
  item.append(THUMBS[entry.kind](entry), text, removeButton(entry));

  const action = soundFor(entry) || switchFor(entry);
  if (action || count > 1) {
    const tools = document.createElement('div');
    tools.className = 'video-tray-tools';
    if (action) tools.append(action);
    if (count > 1) tools.append(moveButtons(entry, position, count));
    item.append(tools);
  }
  const reason = unused.get(entry.id);
  if (reason) {
    item.classList.add('unused');
    const note = document.createElement('span');
    note.className = 'video-tray-unused';
    note.textContent = reason;
    item.append(note);
  }
  return item;
}

function countText(entries) {
  const counts = ['picture', 'video', 'audio'].map((kind) => [kind, entries.filter((one) => one.kind === kind).length]);
  return counts.filter(([, count]) => count).map(([kind, count]) => plural(count, t(`video.tray.count.${kind}`))).join(', ');
}

// `labels` maps an entry id to the names the plan gave it, `unused` an entry id to why the mode in
// force does not use it. `soundFor` makes a clip's sound switch, `switchFor` a picture's switch to
// a keyframe; each returns null where the entry takes none.
export function renderReferenceTray(tray, {entries, busy, labels = new Map(), unused = new Map(),
  soundFor = () => null, switchFor = () => null}) {
  const list = tray.querySelector('#video-pictures');
  const count = tray.querySelector('#video-picture-count');
  // A plan can arrive between focusing an action and pressing Enter. Match
  // the same entry and action after relabelling, even if its row moved.
  const focused = list.querySelector('button:focus');
  const entryId = focused?.closest('.video-picture')?.dataset.entryId;
  list.replaceChildren();
  entries.forEach((entry, position) => list.append(
    entryRow(entry, position, entries.length, {labels, unused, soundFor, switchFor})));
  if (entryId) {
    const {action, step, label} = focused.dataset;
    const row = list.querySelector(`.video-picture[data-entry-id="${CSS.escape(entryId)}"]`);
    const replacement = Array.from(row?.querySelectorAll('button') || []).find(({dataset}) =>
      dataset.action === action && dataset.step === step && tokenKind(dataset.label || '') === tokenKind(label || ''));
    replacement?.focus({preventScroll: true});
  }
  if (busy) list.append(busy);
  count.textContent = countText(entries);
  tray.hidden = !entries.length && !busy;
}

// Put a label into the prompt at the caret, with a space on each side where the text needs one,
// and tell the form the words changed.
export function insertLabel(prompt, label) {
  const start = prompt.selectionStart ?? prompt.value.length;
  const end = prompt.selectionEnd ?? start;
  const before = prompt.value.slice(0, start);
  const after = prompt.value.slice(end);
  const text = (before && !/\s$/.test(before) ? ' ' : '') + label + (after && !/^\s/.test(after) ? ' ' : '');
  prompt.value = before + text + after;
  const caret = before.length + text.length;
  prompt.setSelectionRange(caret, caret);
  prompt.dispatchEvent(new Event('input', {bubbles: true}));
  prompt.focus();
}

const TOKEN = /<(Picture|Video|Audio) \d+>/g;

function tokenKind(label) {
  return label.slice(1, label.indexOf(' '));
}

// The prompt with each label moved to the name its entry now has. `before` and `after` map an
// entry id to its labels, at most one of each kind. A label whose entry is gone, whose entry no
// longer has that kind of name (a clip whose sound was switched off), or that two entries shared,
// cannot be moved safely: the prompt keeps it and the caller flags it. Every label moves in one
// pass, so two pictures that swap places swap their labels too.
export function relabelPrompt(text, before, after, unresolved = []) {
  const owners = new Map();
  before.forEach((labels, id) => labels.forEach((label) => {
    owners.set(label, owners.has(label) ? null : id);
  }));
  const current = new Set([...after.values()].flat());
  const flagged = new Set();
  const moved = text.replace(TOKEN, (token) => {
    // A later plan may reuse a deleted input's number. Never silently adopt that new owner.
    if (unresolved.includes(token)) {
      flagged.add(token);
      return token;
    }
    const owner = owners.get(token);
    const next = owner ? (after.get(owner) || []).find((label) => tokenKind(label) === tokenKind(token)) : undefined;
    if (next) return next;
    if (owners.has(token) || !current.has(token)) flagged.add(token);
    return token;
  });
  return {text: moved, flagged: [...flagged]};
}

// The labels in the prompt that name no entry now.
export function strayLabels(text, labels) {
  const current = new Set([...labels.values()].flat());
  return [...new Set(text.match(TOKEN) || [])].filter((token) => !current.has(token));
}
