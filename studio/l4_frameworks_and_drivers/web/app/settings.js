// Settings: how the page looks and speaks, what this browser keeps, the shared Studio, the phone app, and help.
import {about, add, waits} from './setup.js';
import {LICENSES, MORE, terms} from './licenses.js';
import {USUAL} from './models.js';
import {wake} from './alive.js';
import {installer} from './desk.js';
import {byHand, KIND_ICON, $, attempt, el, icon, state, toast as say} from './base.js';
import {LANGUAGES, language, setLanguage, tr} from './i18n.js';
import {guide} from './guide.js';
import {studioJson as json} from './status.js';
import * as store from './store.js';

const THEMES = [['', 'Automatic', ['light', 'dark']], ['light', 'Light mode', ['light']], ['dark', 'Dark mode', ['dark']]];
const TABS = [['look', 'Look and language'], ['browser', 'This browser'], ['studio', 'Memory'], ['storage', 'Model storage'], ['phone', 'Phone app'], ['licenses', 'Licenses'], ['help', 'Help']];
const TAB_ICON = {look: 'palette', browser: 'window', studio: 'chip', storage: 'disk', phone: 'phone', licenses: 'text', help: 'help'};
const button = (text, act, more = {}) => el('button', {type: 'button', className: 'plain', textContent: text, onclick: act, ...more});
const line = (name, help, control) => el('div', {className: 'set'}, el('span', {textContent: name}), control, help ? el('p', {textContent: help}) : null);
function turn(name, on, act) {
  const node = el('button', {type: 'button', role: 'switch', className: 'switch', 'aria-checked': String(on), 'aria-label': name, onclick: () => act(node.getAttribute('aria-checked') !== 'true', node)}, el('i'));
  return node;
}
const said = (text = '', bad = false) => { $('prefs-said').textContent = text; $('prefs-said').classList.toggle('bad', bad); };
const trying = work => work().catch(error => said(error.message, true));
const amount = bytes => { const power = Math.min(4, Math.floor(Math.log10(bytes || 1) / 3)); return `${(bytes / 1000 ** power).toFixed(power > 2 ? 1 : 0)} ${['B', 'KB', 'MB', 'GB', 'TB'][power]}`; };

// ---- Look and language -------------------------------------------------------------------------------------
function setTheme(id) { if (id) { localStorage.theme = id; document.documentElement.dataset.theme = id; } else { localStorage.removeItem('theme'); delete document.documentElement.dataset.theme; } paintBars(); }
/** The strips of a phone above and below the page take its colours. A browser reads the first from the page's head. The phone app is told both. */
function paintBars() {
  const probe = el('i', {hidden: true}), colour = name => { probe.style.backgroundColor = `var(--${name})`; return '#' + getComputedStyle(probe).backgroundColor.match(/\d+/g).slice(0, 3).map(part => Number(part).toString(16).padStart(2, '0')).join(''); };
  document.body.append(probe);
  const bar = colour('bar'), ground = colour('ground');
  probe.remove();
  for (const meta of document.querySelectorAll('meta[name=theme-color]')) meta.content = bar;
  window.PhoneBridge?.postMessage(`bars ${bar} ${ground}`);
}
paintBars();
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', paintBars);
function look() {
  const now = localStorage.theme || '';
  const themes = el('div', {id: 'themes', role: 'radiogroup', 'aria-label': 'Theme'}, ...THEMES.map(([id, name, schemes]) => {
    const face = el('i', {}, ...schemes.map(scheme => { const half = el('span', {className: 'half'}, el('b'), el('b'), el('b'), el('b')); half.style.colorScheme = scheme; return half; }));   // drawn with the page's own greys
    return el('button', {type: 'button', role: 'radio', 'aria-checked': String(id === now), tabIndex: id === now ? 0 : -1, data: {id}, onclick() { setTheme(id); open('look'); $('themes').querySelector(`[data-id="${id}"]`).focus(); }}, face, name);
  }));
  const speak = el('select', {'aria-label': 'Language', onchange: () => setLanguage(speak.value)}, ...LANGUAGES.map(([code, name]) => el('option', {value: code, textContent: name})));
  speak.value = localStorage.language || '';
  return [el('h3', {textContent: 'Theme'}), themes, line('Language', 'Menus, hints and the templates that have a translation. Your own words stay as you wrote them.', speak)];
}
// ---- This browser ------------------------------------------------------------------------------------------------
function browser() {
  const forget = turn('Forget everything when I close this page', store.forgetting(), async (on, node) => trying(async () => {
    await store.forget(on);
    node.setAttribute('aria-checked', String(on));
    said(on ? 'Nothing is stored from now on. Closing or reloading this page erases everything here.' : 'Everything here is stored in this browser again.');
  }));
  forget.disabled = store.cannotKeep();
  const play = turn('Play when opened', localStorage.autoplay !== 'off', (on, node) => { localStorage.autoplay = on ? 'on' : 'off'; node.setAttribute('aria-checked', String(on)); });
  const flip = (key, change = () => {}) => (on, node) => { if (on) delete localStorage[key]; else localStorage[key] = 'off'; node.setAttribute('aria-checked', String(on)); change(); };
  const moving = turn('Clips move in the gallery', localStorage.moving !== 'off', flip('moving', wake)), examples = turn('Show examples', localStorage.examples !== 'off', flip('examples', () => document.dispatchEvent(new Event('examples'))));
  return [el('h3', {textContent: 'On a shared computer'}), line('Forget everything when I close this page', store.cannotKeep() ? 'This private window cannot keep files, so this is always on here.' : 'Pictures, clips, sounds and words stay in this tab only. Save what you want to keep first.', forget),
    ...installer() ? [el('h3', {textContent: 'As an app'}), line('Give Open Imagine its own window', 'It gets an icon and opens without the browser around it. The server must still be running.', button('Install', () => installer()()))] : [],
    el('h3', {textContent: 'Playback'}), line('Play when opened', 'Clips and sounds start as soon as you open them.', play), line('Clips move in the gallery', 'They play without sound while you can see them.', moving),
    el('h3', {textContent: 'Examples'}), line('Show examples', 'They sit below your own things until you have made ten.', examples),
    el('h3', {textContent: 'The old page'}), line('Go back to the old page', 'It goes away soon. Things you make here do not show there.', button('Open the old page', () => location.assign('/old')))];
}

// ---- Licenses ------------------------------------------------------------------------------------------------------
const link = (text, href) => el('a', {href, target: '_blank', rel: 'noopener noreferrer', textContent: text, translate: false});
function licenses() {
  const has = new Set(state.models.map(model => model.id)), here = LICENSES.filter(one => one.ids.some(id => has.has(id))), other = LICENSES.filter(one => !here.includes(one));
  const row = one => el('li', {}, el('b', {textContent: one.name, translate: false}), el('p', {textContent: one.rule}), el('small', {}, link(one.terms, one.url), one.credit ? link(one.credit, one.site || one.url) : null));
  const part = (title, rows) => rows.length ? [el('h3', {textContent: title}), el('ul', {className: 'licenses'}, ...rows.map(row))] : [];
  return [el('p', {textContent: 'Every model has its own license. It says what you may do with the model and with what it makes. This is a short summary, so read the license before you publish or sell something.'}),
    ...part('Models on this server', here), ...part('Other models', other), el('p', {}, link('GitHub: model-licenses.md', MORE))];
}

// ---- The shared Studio ----------------------------------------------------------------------------------------------
const SHARED = 'Everyone who uses this server shares these.', MACHINE = 'The computer that makes things keeps its models in memory. Everyone who uses it shares these.';
async function studio(box) {
  const [settings, about] = await Promise.all([json('settings'), json('studio')]);
  const names = new Map(['image', 'video', 'voice', 'music'].flatMap(kind => about[kind]?.backends || []).map(model => [model.id, model.name]));
  const loaded = (about.memory?.resident || []).map(id => { const [model, part] = id.split(':'); return (names.get(model) || model) + (part === 'rewriter' ? ' (prompt rewriter)' : ''); });
  const check = turn('Check memory before a run', settings.require_memory_estimate, (on, node) => trying(async () => {
    const now = await json('settings', {require_memory_estimate: on});
    node.setAttribute('aria-checked', String(now.require_memory_estimate));
    said('Saved for everyone who uses this server.');
  }));
  const free = button('Release', () => trying(async () => {
    free.disabled = true;
    try { await json('memory/release', {}); said('The memory is free. The next run loads its model again.'); }
    catch (error) { throw error.status === 409 ? new Error('Something is being made with it. Release it when that ends.') : error; }
    finally { await fill('studio'); }
  }), {disabled: !loaded.length});
  box.replaceChildren(el('p', {textContent: MACHINE}), line('Check memory before a run', 'Refuses a run that is known not to fit in the free memory. A run nobody has measured goes ahead unchecked.', check),
    line('Loaded models', loaded.length ? new Intl.ListFormat(language).format(loaded) : 'No model is loaded.', free));
}

// ---- Model storage ----------------------------------------------------------------------------------------------------
const KIND_OF = {image: 'picture', video: 'clip', voice: 'voice', music: 'song'};
const KINDS = {image: 'Pictures', video: 'Clips', voice: 'Voices', music: 'Songs'};
const REASONS = {shared: 'Another model needs it', runtime: 'The runtime stays', external: 'Kept outside the server\'s own folder', overlap: 'Shares its place with other files. Remove it by hand'};
async function storage(box) {
  const [stored, {models: offered}] = await Promise.all([json('model-storage'), json('models').catch(() => ({models: []}))]), chosen = new Set(), nameOf = id => stored.models.find(model => model.id === id)?.name || id;
  const installed = stored.models.map(model => ({...model, files: stored.assets.filter(asset => asset.models.includes(model.id))})).filter(model => model.files.length);
  // The list gives 0 for a folder the server does not manage. The list of models knows the real size of a model that is only there.
  for (const {id, files} of installed) if (files.length === 1 && files[0].blocked === 'external' && !files[0].bytes) files[0].bytes = offered.find(model => model.id === id)?.bytes || 0;
  const sizeOf = file => file.bytes ? amount(file.bytes) : 'Size unknown';
  const total = stored.assets.reduce((sum, asset) => sum + asset.bytes, 0), sum = files => files.reduce((all, file) => all + file.bytes, 0);
  const runtime = turn('Also remove unused runtimes', false, (on, node) => { node.setAttribute('aria-checked', String(on)); plain(); });
  const review = button('Review what goes', () => trying(preview), {disabled: true}), result = el('div');
  function plain() { result.replaceChildren(); review.hidden = false; review.disabled = !chosen.size; }
  async function preview() {
    const selection = {models: [...chosen], include_runtime: runtime.getAttribute('aria-checked') === 'true'}, plan = await json('model-storage/plan', selection);
    const row = asset => el('li', {}, el('b', {textContent: asset.label}), asset.bytes ? ` ${amount(asset.bytes)}` : '', asset.reason ? el('div', {textContent: REASONS[asset.reason] || asset.reason}) : null);
    const go = button(`Remove ${amount(plan.bytes)}`, () => trying(async () => {
      go.disabled = true;
      await json('model-storage/remove', {...selection, revision: plan.revision});
      document.dispatchEvent(new Event('models-changed'));
      await fill('storage');
      said('The files are removed.');
    }), {className: 'plain risky', disabled: !plan.remove.length});
    review.hidden = true;
    result.replaceChildren(el('h3', {textContent: 'These files go'}), el('ul', {className: 'stored'}, ...plan.remove.map(row)), ...plan.retain.length ? [el('h3', {textContent: 'These stay'}), el('ul', {className: 'stored'}, ...plan.retain.map(row))] : [],
      el('p', {textContent: 'This cannot be undone. A removed model has to be downloaded again before it can run.'}), el('div', {className: 'buttons'}, go, button('Keep everything', plain)));
  }
  const absent = offered.filter(model => KINDS[model.workspace] && model.state !== 'ready').sort((a, b) => USUAL.includes(b.id) - USUAL.includes(a.id));
  const fetchable = absent.length ? [el('h3', {textContent: 'Not downloaded yet'}), ...absent.map(model => el('div', {className: 'stored absent', data: {kind: KIND_OF[model.workspace]}}, icon(KIND_ICON[KIND_OF[model.workspace]]), el('span', {}, el('b', {textContent: model.name, translate: false}), el('small', {}, el('span', {textContent: KINDS[model.workspace]}), about(model.id) && !byHand(model) ? el('span', {textContent: about(model.id)}) : null, USUAL.includes(model.id) ? el('em', {textContent: 'Default'}) : null), terms(model.id) ? el('small', {textContent: terms(model.id)}) : null),
    button(model.state === 'preparing' ? 'Downloading' : waits(model.id) ? 'In line' : byHand(model) ? 'By hand' : 'Download', () => { add([model.id]); dialog.close(); }, {disabled: waits(model.id) || model.state === 'preparing' || byHand(model), title: byHand(model) ? model.setup : ''})))] : [];
  installed.sort((a, b) => USUAL.includes(b.id) - USUAL.includes(a.id));
  box.replaceChildren(el('h3', {textContent: 'Models on this server'}), el('p', {textContent: SHARED}), ...!stored.available ? [el('p', {textContent: 'This is a test server. It does not look at real model files.'})] : !installed.length ? [el('p', {textContent: 'No downloaded models.'})] : [
    el('p', {textContent: `${amount(total)} in all`}),
    ...installed.map(model => el('div', {className: 'stored'}, el('label', {}, el('input', {type: 'checkbox', onchange: event => { if (event.target.checked) chosen.add(model.id); else chosen.delete(model.id); plain(); }}), el('span', {}, el('span', {textContent: model.name}), USUAL.includes(model.id) ? el('em', {textContent: 'Default'}) : null), el('span', {className: 'size', textContent: sizeOf({bytes: sum(model.files)})}), el('small', {textContent: KINDS[model.workspace] || model.workspace})),
      el('details', {}, el('summary', {}, el('small', {textContent: 'Files'})), el('ul', {}, ...model.files.map(file => { const others = file.models.filter(id => id !== model.id).map(nameOf); return el('li', {}, `${file.label}, ${sizeOf(file)}`, el('div', {textContent: file.location, translate: false}), file.blocked === 'external' ? el('div', {textContent: 'In a folder of its own. It cannot be removed from here.'}) : null, others.length ? el('div', {textContent: `Also used by ${others.join(', ')}`}) : null); }))))),
    line('Also remove unused runtimes', 'The extra programs a model needs to run.', runtime), el('div', {className: 'buttons'}, review), result], ...fetchable);
}

// ---- The phone app -----------------------------------------------------------------------------------------------------
async function connect(path, body) {
  const reply = await fetch(`/connect/${path}`, {method: body === undefined ? 'GET' : 'POST', cache: 'no-store', ...body ? {headers: {'content-type': 'application/json'}, body: JSON.stringify(body)} : {}});
  const text = await reply.text();
  let answer = {};
  try { answer = text ? JSON.parse(text) : {}; } catch { answer = {error: text.trim()}; }
  if (reply.ok) return answer;
  throw Object.assign(new Error(answer.error || 'The phone access status cannot be read.'), {status: reply.status});
}
let approved = false, watching = '';
const PHONE = {off: 'Phone access is off.', disabled: 'This server was started without phone access.', first: 'Pair a phone to use this server from it.', scan: 'Put the phone on the same network and scan this with the Open Imagine app.', compare: 'Compare this code with the one on the phone before you allow it.', expired: 'The code is too old. Pair again for a new one.', away: 'Open this page on the computer that runs the server to pair a phone.', on: 'Scan this with the Open Imagine app. It opens every feature.', approved: 'The phone is allowed. Go back to the app.'};
const REACH = {reachable: 'Connected to the server.', reconnecting: 'Connecting to the server again.', unreachable: 'The server cannot be reached.'};
async function phone(box) {
  if (window.PhoneBridge) {   // inside the app, which owns the connection. The pairing routes refuse a phone
    const now = REACH[document.documentElement.dataset.phoneApp] || REACH.reachable;
    if (now === watching && box.childElementCount) return;
    watching = now;
    box.replaceChildren(el('h3', {textContent: 'This phone'}), el('p', {textContent: now}), el('div', {className: 'buttons'}, button('Connection options', () => window.PhoneBridge.postMessage('connection'))));
    return;
  }
  const access = await connect('status'), {available, running, hasDevices} = access;
  const invite = !available || running ? {state: 'idle'} : await connect('pair/status').catch(error => { if (error.status === 403) return {state: 'forbidden'}; throw error; });
  const seen = available ? await connect('devices') : {phones: [], active: 0};
  if (!running) approved = false;
  const at = !available ? 'disabled' : running ? approved ? 'approved' : 'on' : {pending: 'compare', waiting: 'scan', expired: 'expired'}[invite.state] || (hasDevices ? 'off' : invite.state === 'forbidden' ? 'away' : 'first');
  const now = JSON.stringify([at, invite.requestId, invite.invitationId, seen.phones.map(one => one.key), seen.active]);
  if (now === watching && box.childElementCount) return;   // nothing moved, so a focused button stays focused
  watching = now;
  const act = (text, path, body = {}, more = {}) => button(text, event => trying(async () => { event.target.disabled = true; try { await connect(path, body); approved = path === 'pair/approve'; } finally { watching = ''; await phone(box); } }), more);
  const code = running ? '/connect/qr.svg' : invite.state === 'waiting' ? '/connect/pair/qr.svg' : '', idle = available && !running && !['waiting', 'pending'].includes(invite.state);
  box.replaceChildren(...[el('h3', {textContent: 'Phone app'}), el('p', {textContent: PHONE[at]}), code ? el('img', {id: 'phone-code', src: `${code}?t=${Date.now()}`, alt: 'Pairing code'}) : null, invite.state === 'pending' ? el('p', {}, el('b', {textContent: `${invite.label} (${invite.fingerprint})`, translate: false})) : null,
    el('div', {className: 'buttons'}, ...[invite.state === 'pending' && act('Allow this phone', 'pair/approve', {requestId: invite.requestId}), ['waiting', 'pending'].includes(invite.state) && act('Cancel', 'pair/cancel'), idle && hasDevices && act('Turn on phone access', 'start'), idle && invite.state !== 'forbidden' && act('Pair a phone', 'pair/start'), running && act('Turn off phone access', 'stop'), running && act('New code', 'refresh')].filter(Boolean)),
    seen.phones.length ? el('h3', {textContent: 'Paired phones'}) : null, el('ul', {className: 'list'}, ...seen.phones.map(one => el('li', {}, el('span', {}, el('span', {textContent: one.label || 'Unnamed phone'}), el('small', {className: 'size', textContent: ` ${one.fingerprint}`})), one.source === 'config' ? el('small', {className: 'size', textContent: 'Listed in studio.toml'}) : sure('Remove', 'It cannot connect again until you pair it again.', () => trying(async () => { await connect('devices/remove', {key: one.key}); watching = ''; await phone(box); })))))].filter(Boolean));
}
/** A button that asks once more, in its own place. */
function sure(text, warning, act) {
  const node = button(text, () => { if (node.dataset.sure) act(); else { node.dataset.sure = 'yes'; node.textContent = `${text} for good?`; node.title = warning; node.classList.add('risky'); } }, {onblur() { delete node.dataset.sure; node.textContent = text; }});
  return node;
}

// ---- The window -----------------------------------------------------------------------------------------------------------
const PARTS = {look, browser, licenses, help: () => guide(act => { dialog.addEventListener('close', act, {once: true}); dialog.close(); }, open)}, LIVE = {studio, storage, phone};
let shown = 'look', timer;
async function fill(name) {
  const box = $('prefs-part');
  if (PARTS[name]) { box.replaceChildren(...PARTS[name]()); return; }
  if (box.dataset.name !== name) { watching = ''; box.replaceChildren(el('div', {}, el('p', {textContent: 'One moment'}))); }
  box.dataset.name = name;
  await LIVE[name](box.firstElementChild);   // a late answer then lands in its own part, not in the one opened since
}
const dialog = el('dialog', {id: 'prefs', 'aria-labelledby': 'prefs-name'},
  el('nav', {role: 'tablist', 'aria-label': 'Settings', 'aria-orientation': 'vertical'}, el('h2', {id: 'prefs-name', textContent: 'Settings'}), ...TABS.map(([id, name]) => el('button', {type: 'button', role: 'tab', id: `prefs-${id}`, 'aria-controls': 'prefs-part', onclick: () => open(id)}, icon(TAB_ICON[id]), el('span', {textContent: name})))),
  el('div', {}, el('h2', {id: 'prefs-title'}), el('p', {id: 'prefs-said', role: 'status'}), el('section', {id: 'kept-here', hidden: true}), el('section', {id: 'prefs-part', role: 'tabpanel'})),
  el('button', {type: 'button', className: 'icon', id: 'prefs-close', 'aria-label': 'Close', title: 'Close', onclick: () => dialog.close()}, icon('x')));
document.body.append(dialog);
$('kept-here').append(...$('kept').childNodes);   // what is stored, with its buttons and their handlers
export function open(name = shown) {
  shown = name;
  for (const [id] of TABS) { const tab = $(`prefs-${id}`); tab.setAttribute('aria-selected', String(id === name)); tab.tabIndex = id === name ? 0 : -1; }
  $('prefs-title').textContent = TABS.find(([id]) => id === name)[1];
  $('prefs-part').setAttribute('aria-labelledby', `prefs-${name}`);
  if (PARTS[name]) delete $('prefs-part').dataset.name;
  $('kept-here').hidden = name !== 'browser';
  said();
  if (!dialog.open) { dialog.append($('toast')); dialog.showModal(); }   // a message must not end up behind the window
  dialog.querySelector('div').scrollTop = 0;
  clearInterval(timer);
  trying(() => fill(name));
  if (name === 'phone') timer = setInterval(() => phone($('prefs-part').firstElementChild).catch(error => console.warn('Phone access:', error.message)), 2000);
}
dialog.addEventListener('close', () => { document.body.append($('toast')); clearInterval(timer); $('prefs-open').focus(); });
dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
dialog.addEventListener('keydown', event => {
  if (event.key === 'Escape') event.stopPropagation();
  const one = event.target.closest('[role=tab], [role=radio]'), step = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[event.key];
  if (!one || !step && !['Home', 'End'].includes(event.key)) return;
  event.preventDefault(); event.stopPropagation();
  const list = [...one.parentElement.querySelectorAll(`[role=${one.getAttribute('role')}]`)], to = event.key === 'Home' ? 0 : event.key === 'End' ? list.length - 1 : (list.indexOf(one) + step + list.length) % list.length;
  list[to].focus();
  list[to].click();
});
$('prefs-open').onclick = () => open();
addEventListener('beforeunload', event => { if (store.forgetting() && !store.isSample() && state.items.length) event.preventDefault(); });
if (store.isSample()) document.addEventListener('examples-ready', () => say('This is a sample gallery. Nothing in it is saved, and your own works are not here.'), {once: true});
