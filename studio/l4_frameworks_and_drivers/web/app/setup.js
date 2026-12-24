// The first screen of a server that has no models yet: what do you want to make? It fetches one model for each answer.
// Downloads go to the server one at a time, and wait while something of yours is in line, so a first picture is never last.
import {$, BY_HAND, KIND_ICON, attempt, byHand, onlySetup, el, icon, state, toast} from './base.js';
import {prepare, studioJson as json} from './status.js';
import {EXAMPLES} from './examples/list.js';
import {USUAL} from './models.js';

// About how many GB each model downloads, as measured on both machines. The server knows no total before a download.
const SIZES = {
  mlx: {qwen_image_2_1_turbo: 32.5, minimax_h3_flash: 50, auk_flash: 8.3, ace_music_v1_flash: 10.9, minimax_h3: 69.3, ltx_2_5: 82.8, drama_3: 42.2, yue_2: 13.2, qwen_image_2_1: 33, flux_3_klein: 20, krea_2: 22, minimax_h3_image: 49},
  cuda: {qwen_image_2_1_turbo: 32.5, minimax_h3_flash: 133, auk_flash: 18.8, ace_music_v1_flash: 17.1, minimax_h3: 210.3, drama_3: 41.5, yue_2: 10},
};
const KIND = {image: 'picture', video: 'clip', voice: 'voice', music: 'song'};
const FACE = {picture: 'cat.jpg', clip: 'boat.mp4', voice: 'voice.m4a', song: 'song.m4a'}, NAME = {picture: 'Pictures', clip: 'Clips', voice: 'Voices', song: 'Songs'}, MODEL = {picture: 'Downloading the picture model', clip: 'Downloading the clip model', voice: 'Downloading the voice model', song: 'Downloading the song model'};
let engine = 'mlx', listed = [];
export const sizeOf = id => SIZES[engine][id] || 0;
/** What a person must know before the files come. */
export const terms = id => /^minimax_h3(_flash)?$/.test(id) ? 'MiniMax H3 is not licensed for use in the EU, the UK, South Korea or the USA.' : '';
const gigabytes = size => `${Number(size.toFixed(1))} GB`;
export const about = id => sizeOf(id) ? gigabytes(sizeOf(id)) : '';
async function look() {
  const [{models}, {studio}] = await Promise.all([json('models'), json('state')]);
  engine = studio.image?.backends?.[0]?.engine === 'cuda' ? 'cuda' : 'mlx';
  listed = models.filter(model => KIND[model.workspace]);
  return listed;
}

// ---- The line of downloads -----------------------------------------------------------------------------------
const line = () => JSON.parse(localStorage.setup || '[]');
const keep = ids => { if (ids.length) localStorage.setup = JSON.stringify(ids); else localStorage.removeItem('setup'); };
let running = false, stopped = false;
export const waits = id => line().includes(id);
/** Adds models to the line. The line is kept, so a reload goes on with it. */
export function add(ids) { keep([...new Set([...line(), ...ids])]); attempt(run); }
const pause = time => new Promise(resolve => setTimeout(resolve, time));
async function run() {
  if (running) return;
  running = true; stopped = false;
  try {
    for (let [id] = line(); id; [id] = line()) {
      const model = (await look()).find(one => one.id === id);
      if (!model) { keep(line().slice(1)); continue; }
      while (!model.operation && state.jobs.some(job => job.state === 'working')) { draw(model, null); await pause(1500); if (stopped) return; }
      state.fetching = true;
      const ready = await prepare(id, news => { draw(model, news); return stopped; }, true);
      if (!ready) return;
      keep(line().slice(1));
      toast(line().length ? `${model.name} is ready. The next download starts now.` : 'Everything you chose is ready.');
      seen = [];
    }
  } catch (error) { keep([]); throw error; }
  finally { running = false; state.fetching = false; $('setup-strip').hidden = true; document.dispatchEvent(new Event('models-changed')); }
}
function stop() { stopped = true; keep([]); $('setup-stop').disabled = true; }
let seen = [];   // when and how much, over the last minute: the pace of now, not of the whole download
/** How long the rest takes at this pace. Nothing is said before there is a pace to go by. */
function left(got, total) {
  const now = Date.now() / 1000;
  seen = [...seen.filter(([at]) => now - at < 60), [now, got]];
  const [at, had] = seen[0];
  if (!total || now - at < 5 || got - had < .05) return '';
  const minutes = (total - got) / ((got - had) / (now - at)) / 60;
  return minutes <= 0 ? '' : minutes < 1 ? 'Less than a minute left' : minutes < 90 ? `About ${Math.round(minutes)} min left` : `About ${Math.round(minutes / 60)} h left`;
}
const put = (node, words) => { if (node.dataset.said !== words) { node.dataset.said = words; node.textContent = words; } };
function draw(model, news) {
  const strip = $('setup-strip'), kind = KIND[model.workspace], total = sizeOf(model.id), got = news?.size ? parseFloat(news.size) / (news.size.endsWith('MB') ? 1000 : 1) : 0, part = total && got ? Math.min(.99, got / total) : 0;
  const next = line().slice(1).map(id => KIND[listed.find(one => one.id === id)?.workspace]).filter(Boolean), key = [model.id, ...next].join();
  if (strip.dataset.key !== key) {   // drawn anew for each model only, so the bar glides and Stop keeps the focus
    strip.dataset.key = key; strip.dataset.kind = kind;
    strip.replaceChildren(el('span', {className: 'sign'}, icon(KIND_ICON[kind])), el('div', {className: 'what'}, el('b', {textContent: MODEL[kind]}), el('span', {className: 'pace'}, el('span', {className: 'far'}), el('span', {className: 'left'}))), el('button', {type: 'button', className: 'ghost', id: 'setup-stop', textContent: 'Stop', onclick: stop}),
      el('i', {className: 'meter'}, el('i')), el('div', {className: 'after'}, next.length ? el('span', {textContent: 'Next'}) : null, ...next.map(one => el('span', {className: 'next', data: {kind: one}}, icon(KIND_ICON[one]), el('span', {textContent: NAME[one]}))), el('span', {textContent: 'You can write your idea now.'})));
  }
  const find = name => strip.querySelector(name), meter = find('.meter');
  put(find('.far'), !news ? 'Waits for your job to finish' : got ? total ? `${got.toFixed(1)} of ${gigabytes(total)}` : `${got.toFixed(1)} GB so far` : 'Getting ready');
  put(find('.left'), got ? left(got, total) : '');
  meter.toggleAttribute('data-known', !!part);
  meter.firstChild.style.transform = part ? `scaleX(${part})` : '';
  $('setup-stop').disabled = stopped;
  strip.hidden = false;
}

// ---- The question ------------------------------------------------------------------------------------------------
function face(kind) {
  const one = EXAMPLES.find(example => example.file === FACE[kind]);
  return el('span', {className: 'scene'}, one.bars ? el('i', {className: 'bars'}, ...one.bars.filter((_, at) => at % 2 === 0).map(high => { const bar = el('i'); bar.style.height = `${high}%`; return bar; })) : el('img', {src: `examples/${one.still || one.file}`, alt: ''}));
}
const dialog = el('dialog', {id: 'setup', 'aria-labelledby': 'setup-title'});
document.body.append(dialog);
dialog.addEventListener('close', () => { localStorage.setupSeen = '1'; });
dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
/** Opens the question. Models that are ready say so and cannot be chosen again. */
export async function ask() {
  await look();
  const offered = USUAL.map(id => listed.find(model => model.id === id)).filter(Boolean), chosen = new Set();
  const first = offered.find(model => model.state !== 'ready' && !byHand(model));
  if (first) chosen.add(first.id);
  const law = el('p', {id: 'setup-terms', role: 'status'}), sum = el('div', {id: 'setup-sum', role: 'status'}, el('b'), el('span')), start = el('button', {type: 'button', id: 'setup-go', textContent: 'Start the download', onclick() { dialog.close(); add([...chosen]); }});
  const count = () => {
    const need = offered.filter(model => chosen.has(model.id)), files = need.filter(model => !onlySetup(model)), known = files.reduce((all, model) => all + sizeOf(model.id), 0);
    start.disabled = !need.length;
    put(law, need.map(model => terms(model.id)).find(Boolean) || '');
    law.hidden = !law.textContent;
    const [much, note] = !need.length ? ['Choose at least one', first ? 'You can add more later.' : 'Everything is ready.'] : !files.length ? ['Nothing to download', 'Only a setup is left.'] : files.some(model => !sizeOf(model.id)) ? ['A large download', 'Its size is not known.'] : [`About ${gigabytes(known)}`, 'You download it only once.'];
    put(sum.firstChild, much); put(sum.lastChild, note);
  };
  const card = model => {
    const kind = KIND[model.workspace], ready = model.state === 'ready', box = el('input', {type: 'checkbox', checked: ready || chosen.has(model.id), disabled: ready || byHand(model), onchange() { if (box.checked) chosen.add(model.id); else chosen.delete(model.id); count(); }});
    return el('label', {data: {kind}, title: byHand(model) ? BY_HAND : ''}, box, face(kind), el('b', {}, icon(KIND_ICON[kind]), el('span', {textContent: NAME[kind]}), el('small', {textContent: ready ? 'Ready' : byHand(model) ? 'By hand' : onlySetup(model) ? 'Setup only' : about(model.id)})), el('span', {className: 'model', textContent: model.name, translate: false}), el('span', {className: 'pickmark', 'aria-hidden': 'true'}, icon('check')));
  };
  dialog.replaceChildren(el('h2', {id: 'setup-title', tabIndex: -1, autofocus: true, textContent: 'What do you want to make?'}), el('p', {textContent: 'Each one needs its own model. Start with one and add the rest whenever you like.'}),
    el('div', {className: 'kinds'}, ...offered.map(card)), law, el('footer', {}, sum, el('button', {type: 'button', className: 'ghost', textContent: 'Look around first', onclick: () => dialog.close()}), start));
  count();
  dialog.showModal();
}
/** At the start: go on with a line that was cut off, or ask when this server has nothing ready at all. */
export async function begin() {
  if (line().length) { run().catch(error => toast(error.message)); return; }
  if (localStorage.setupSeen) return;
  await look();
  if (listed.length && !listed.some(model => model.state !== 'missing')) await ask();
}
