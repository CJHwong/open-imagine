// The stage: the print, the bar under it, and the two sheets.
//
// This is behaviour and not a tree. The stage is cleared and rebuilt in the task
// that asked for it, `fitStage` measures the plate and the print from their own
// boxes in that same task, and the caption's ResizeObserver marks a caption the
// moment a resize cuts it. A Lit render lands a microtask later, so a tree here
// would fit a plate that is not drawn yet and mark a caption that has not
// wrapped. The module owns its own redraw, and the page asks for it.
//
// The fit is measured from the canvas's own box, and that box is not final when
// the draw lands: `#strip-wrap` is unhidden in the same task, but the frames
// inside `<image-strip>` are drawn by a Lit element a microtask later, and the
// strip grows and takes the stage's height with it. Nothing re-fit the print, so
// a first entry measured a stage taller than the one it painted into and kept a
// print too big for it until the next resize. The watcher below re-fits whenever
// the box the print was fitted to moves, whatever moved it.
//
// The page's own script is still a classic script, so it cannot import this
// module. The listener is registered while the markup is parsed and this fires
// while the module is evaluated: after the markup, before any interaction, so
// the handle is in place before the first draw asks for a stage.

import {mediaDownloadName} from '../lib/download-name.js';
import {openSheet, dismissSheet} from '../lib/sheet.js';
import {openRunSheet, openResultSheet} from '../lib/run-sheet.js';
import {navigate} from '../lib/navigation.js';
import {t} from '../lib/i18n.js';
import {seconds} from '../lib/time-format.js';
import {bindImageZoom, openImageViewer} from '../lib/image-viewer.js';

// What the stage draws with. The DOM helpers live here because the stage and the
// region module are the two that build buttons, and the region takes
// `iconButton` off the handle below rather than keeping a second copy.
export function icon(name) {
  return '<svg class="icon" aria-hidden="true"><use href="#i-' + name + '"/></svg>';
}

export function iconButton(name, label, handler, extra, caption = label) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'icon-btn labeled-action' + (extra ? ' ' + extra : '');
  button.setAttribute('aria-label', label);
  button.innerHTML = icon(name) + '<span class="control-label"></span>';
  button.querySelector('.control-label').textContent = caption;
  button.addEventListener('click', handler);
  return button;
}

export function textButton(name, label, handler, caption = label) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'btn quiet labeled-action';
  button.setAttribute('aria-label', label);
  button.innerHTML = icon(name) + '<span class="control-label"></span>';
  button.querySelector('.control-label').textContent = caption;
  button.addEventListener('click', handler);
  return button;
}

// A frame's number, as printed on the film's edge.
export function frameNumber(id) {
  const entry = page.gallery?.().find(function (one) { return one.id === id; });
  return String(entry?.number || id).padStart(2, '0');
}

const page = {};
let previewZoom = null;
let zoomedFrame = null;

// The card takes the shape of the coming image, fitted inside the stage the
// way the image itself will be.
const REBATE_WIDTH = 20;   // the film's left and right rebate together
const REBATE_HEIGHT = 34;  // top and bottom, the bottom holding the edge print

function fitBox(box, ratio, share) {
  const width = Math.max(1, Math.min((page.canvas.clientWidth - 48 - REBATE_WIDTH) * share,
    (page.canvas.clientHeight - 48 - REBATE_HEIGHT) * share * ratio));
  box.style.width = Math.round(width) + 'px';
  box.style.height = Math.round(width / ratio) + 'px';
}

export function fitStage() {
  const plate = page.canvas.querySelector('.card .plate');
  if (plate) fitBox(plate, page.runRatio(), 1);
  const pic = page.canvas.querySelector('.pic');
  if (pic) fitBox(pic, Number(pic.dataset.ratio), 1);
  previewZoom?.fit();
}

// The stage's own box is what the print is fitted to, so a change to it is a
// reason to fit again: the strip's frames landing, the bar's height moving, a
// window changes. The callback runs after layout and before paint, so the
// print is the right size in the first frame the change paints.
const stageWatch = new ResizeObserver(function () { fitStage(); });

export function selected() {
  const gallery = page.gallery();
  const view = page.view();
  return gallery.find(function (entry) { return entry.id === view; });
}

// What the frame was made from: "Generated", "Edited from 01", "Generated from
// your image". A kept image from before the sources were recorded names only
// the mode.
function madeBadge(entry) {
  const badge = document.createElement('span');
  badge.className = 'made';
  badge.append(entry.mode === 'edit' ? t('stage.badge.edited') : t('stage.badge.generated'));
  const sources = entry.sources || [];
  if (!sources.length) return badge;
  const frameIds = [...new Set(sources.filter(Boolean))];
  const uploads = sources.filter(function (source) { return !source; }).length;
  const parts = frameIds.map(function (id) {
    if (!page.gallery().some(function (other) { return other.id === id; })) return frameNumber(id);
    const link = document.createElement('button');
    link.type = 'button';
    link.textContent = frameNumber(id);
    link.setAttribute('aria-label', t('stage.badge.showFrame', {frame: frameNumber(id)}));
    link.addEventListener('click', function () { page.show(id); });
    return link;
  });
  if (uploads) {
    parts.push(uploads === 1 ? t('stage.badge.upload.one') : t('stage.badge.upload.many', {count: uploads}));
  }
  badge.append(t('stage.badge.from'));
  parts.forEach(function (part, index) {
    if (index) badge.append(index === parts.length - 1 ? t('stage.badge.and') : t('stage.badge.separator'));
    badge.append(part);
  });
  return badge;
}

// An empty stage names the next step and offers it as a button. It carries the same mark,
// serif line and one action as the Video, Voice and Music stages.
function renderEmpty() {
  const empty = document.createElement('div');
  empty.className = 'empty video-empty';
  const mark = document.createElement('div');
  mark.className = 'video-empty-mark';
  mark.textContent = t('stage.empty.mark');
  const title = document.createElement('strong');
  const line = document.createElement('span');
  const start = document.createElement('button');
  start.type = 'button';
  start.className = 'btn';
  const references = page.references();
  empty.append(mark, title, line);
  if (page.editing() && references.length) {
    title.textContent = t('stage.empty.readyEdit');
    line.textContent = t('stage.empty.readyEditLine');
    page.canvas.append(empty);
    return;
  }
  if (page.editing()) {
    title.textContent = t('stage.empty.editTitle');
    line.textContent = t('stage.empty.editLine');
    start.innerHTML = icon('image-in') + t('stage.empty.choose');
    start.addEventListener('click', function () { navigate('controls'); page.referenceInput.click(); });
  } else if (!page.currentMode().templates.length) {
    title.textContent = t('stage.empty.preview');
    line.textContent = t('stage.empty.previewGenerate');
    page.canvas.append(empty);
    return;
  } else {
    title.textContent = t('stage.empty.preview');
    line.textContent = t('stage.empty.previewTemplate');
    start.innerHTML = icon('layout') + t('stage.empty.templates');
    start.addEventListener('click', function (event) {
      event.stopPropagation();  // the click would reach the document and close the menu
      page.openTemplates();
    });
  }
  empty.append(start);
  page.canvas.append(empty);
}

function renderStageBar(entry) {
  const stageBar = page.stageBar;
  const region = page.region();
  const menus = page.menus();
  stageBar.hidden = false;
  stageBar.innerHTML = '';
  const about = document.createElement('div');
  about.className = 'about';
  const facts = document.createElement('div');
  facts.className = 'facts num';
  facts.append(madeBadge(entry));
  // The server writes the run time as text ("12"), a stored entry keeps whatever it was given,
  // and a voice take passes a number or null. Convert once; no timing means no Took fact.
  const elapsed = entry.elapsed === '' || entry.elapsed == null ? NaN : Number(entry.elapsed);
  // Two groups: which image, then how it was made. A phone puts each on its own line.
  [[entry.position === '1 image' ? '' : t('stage.fact.position', {position: entry.position}),
    t('stage.fact.seed', {seed: entry.seed})],
   [entry.width + ' × ' + entry.height, t('stage.fact.steps', {count: entry.steps}),
    Number.isFinite(elapsed) ? t('stage.fact.took', {time: seconds(elapsed)}) : '']
  ].forEach(function (group, index) {
    if (index) {
      const lineBreak = document.createElement('span');
      lineBreak.className = 'break';
      facts.append(lineBreak);
    }
    group.forEach(function (text) {
      if (!text) return;
      const fact = document.createElement('span');
      fact.textContent = text;
      facts.append(fact);
    });
  });
  // The prompt leads, as the frame's caption; the facts sit quietly under it.
  //
  // The Look shows as the muted end of the caption, so the facts leave it out. The
  // sentence it ends is the one the run sent, and a marked run pins the rest of the
  // picture after that sentence: there the pick stands inside it and not at its end.
  // Cutting the last sentence off by the pick's length cut the pin instead, and it
  // left the pick half-written above itself. So the cut runs only where the pick
  // really ends the sentence. A marked run's caption shows its sentence whole, and
  // the pick is not dimmed there.
  const prompt = document.createElement('p');
  prompt.className = 'prompt-line';
  const sent = entry.look ? entry.look.sent : entry.prompt;
  const said = entry.look && sent.endsWith(entry.look.adds) ? entry.look.adds : '';
  if (said) {
    const muted = document.createElement('span');
    muted.className = 'look-said';
    muted.textContent = said;
    prompt.append(sent.slice(0, -said.length), muted);
  } else {
    prompt.textContent = sent;
  }
  prompt.addEventListener('click', function () { toggleSheet(prompt, entry); });
  prompt.addEventListener('keydown', function (event) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    toggleSheet(prompt, entry);
  });
  about.append(prompt, facts);

  // Every action is page state only; nothing is sent until the next run.
  const actions = document.createElement('div');
  actions.className = 'actions image-actions preview-actions';
  if (entry.before) {
    const compare = page.strip().toggle();
    compare.classList.add('icon-btn', 'labeled-action');
    compare.setAttribute('aria-label', t('image.compare.toggle'));
    compare.innerHTML = icon('compare') + '<span class="control-label"></span>';
    compare.querySelector('.control-label').textContent = t('image.compare.toggle');
    actions.append(compare);
  }
  const details = textButton('info', t('run.details'), function () {
    openResultSheet({kind: 'image', model: entry.backend, mode: entry.mode,
      request: {...entry, prompt: entry.look?.sent || entry.prompt, look: entry.look?.adds,
        references: entry.sources}, elapsed: entry.elapsed, trigger: details});
  });
  details.classList.add('preview-details-toggle');
  actions.append(details);
  // Edit this and Download are the two next steps people take; the reuse
  // actions are rarer, so they wait behind More to keep the row short.
  const more = document.createElement('div');
  more.className = 'menu-anchor';
  const moreToggle = iconButton('more', t('stage.action.more'), function () { menus.toggleMenu(moreMenu); }, '', t('ui.action.more'));
  // Every item behind this menu writes the form, and one of them writes the box a press is
  // filling, so the whole menu waits for the press with Edit this.
  moreToggle.disabled = page.rewriting();
  if (moreToggle.disabled) moreToggle.setAttribute('aria-describedby', 'stage-action-help');
  moreToggle.setAttribute('aria-controls', 'more-menu');
  moreToggle.setAttribute('aria-expanded', 'false');
  const moreMenu = document.createElement('div');
  moreMenu.className = 'menu up';
  moreMenu.id = 'more-menu';
  moreMenu.setAttribute('role', 'menu');
  moreMenu.hidden = true;
  const bothKinds = Boolean(page.videoTakesPictures?.());
  moreMenu.append(
    menus.menuItem('image-in', t('stage.menu.reference'), function () {
      page.referFrom(entry);
    }),
    // The first door adds a keyframe, under the words it always had. A video model that runs
    // pictures beside keyframes gets a second door, for a picture.
    menus.menuItem('image-in', t('stage.menu.video'), function () {
      page.useInVideo(entry);
    }),
    ...(bothKinds ? [menus.menuItem('image-in', t('stage.menu.videoPicture'), function () {
      page.useInVideo(entry, 'picture');
    })] : []),
    menus.menuItem('hash', t('stage.menu.reuseSeed', {seed: entry.seed}), function () {
      navigate('controls', 'seed');
      document.getElementById('seed').value = entry.seed;
      document.getElementById('advanced').open = true;
      page.refreshForm();
    }),
    menus.menuItem('text', t('stage.menu.reusePrompt'), function () {
      // A Look this mode cannot show comes back as text, so the prompt still says what
      // the model got. Otherwise the user's own words come back, which a region run may
      // have none of: its instruction is the rows, and handing back the composed
      // sentence would put words in the box the user never wrote. An image kept before
      // this field existed has no `typed`, so its prompt stands in.
      const picks = entry.look ? page.picksHere(entry.look.picks) : {};
      page.promptInput.value = picks
        ? (entry.typed !== undefined ? entry.typed : entry.prompt)
        : entry.look.sent;
      page.setLook(picks || {});
      if (page.paramSpec('negative')) document.getElementById('negative').value = entry.negative;
      page.growPrompt();
      page.refreshForm();
      navigate('controls', 'prompt');
      page.promptInput.focus();
    })
  );
  more.append(moreToggle, moreMenu);
  const download = document.createElement('a');
  download.className = 'icon-btn labeled-action icon-only';
  download.href = entry.src;
  download.download = fileName(entry);
  download.setAttribute('aria-label', t('stage.action.download'));
  download.innerHTML = icon('download') + '<span class="control-label"></span>';
  download.querySelector('.control-label').textContent = t('ui.action.download');
  download.classList.add('preview-secondary-action');
  const remove = iconButton('trash', t('stage.action.remove'), function () { page.strip().remove(entry.id); }, 'danger preview-secondary-action icon-only', t('ui.action.remove'));
  const mobileDownload = menus.menuItem('download', t('stage.action.download'), () => download.click());
  const mobileRemove = menus.menuItem('trash', t('stage.action.remove'), () => remove.click());
  mobileDownload.className = mobileRemove.className = 'mobile-preview-action';
  moreMenu.append(mobileDownload, mobileRemove);
  const rule = document.createElement('span');
  rule.className = 'rule';
  // A rewrite writes into the form, and Edit this empties it: the mode switch clears the
  // prompt and the Look. So it is locked while one is writing, and says why.
  // A model with no edit mode has nothing for it to switch to, so it is left out.
  if (page.canEdit()) {
    const edit = textButton('brush', t('stage.action.edit'), function () { page.editThis(entry); }, t('ui.action.edit'));
    edit.classList.add('preview-primary-action');
    edit.disabled = page.rewriting();
    if (edit.disabled) edit.setAttribute('aria-describedby', 'stage-action-help');
    actions.append(edit);
  }
  actions.append(more,
    rule, download, remove);
  const zoom = iconButton('zoom', t('image.viewer.zoom'), () => openImageViewer(entry, zoom),
    'image-zoom-toggle');
  actions.append(zoom);
  if (page.region().onPrint()) page.region().tools(stageBar);
  stageBar.append(about, actions);
  if (page.rewriting()) {
    const help = document.createElement('p');
    help.id = 'stage-action-help';
    help.className = 'caption control-help';
    help.textContent = t('stage.action.locked');
    stageBar.append(help);
  }
  captionWatch.disconnect();
  captionWatch.observe(prompt);
}

export function renderStage() {
  const region = page.region();
  // A mark belongs to the picture it was drawn on: another frame, another
  // reference, or a mode that does not take a region drops it. A run moves the
  // stage to its progress card and takes the mark with it, which is the one case
  // that is not the user's doing, so that one is dropped without a word.
  region.dropStale(page.busy() || page.view() === 'progress' ? '' : t('stage.mark.dropped'));
  const entry = selected();
  const zoomState = entry?.id === zoomedFrame ? previewZoom?.snapshot() : null;
  previewZoom?.dispose();
  previewZoom = null;
  zoomedFrame = entry?.id ?? null;
  page.canvas.innerHTML = '';
  page.canvas.removeAttribute('tabindex');
  page.canvas.removeAttribute('role');
  page.canvas.removeAttribute('aria-label');
  page.canvas.removeAttribute('aria-describedby');
  const stageBar = page.stageBar;
  stageBar.hidden = true;
  // Cleared, or the last frame's facts stay in this hidden bar. A check read them as the
  // run's own, which turned an engine failure into a report about the wrong mode.
  stageBar.innerHTML = '';
  stageBar.classList.remove('reserved');
  if (page.view() === 'progress' && page.busy()) {
    // The caption's room is kept through the run, so the frame does not
    // move when the plate turns into the print.
    stageBar.innerHTML = '';
    stageBar.hidden = false;
    stageBar.classList.add('reserved');
    // The card is components/progress-card.js. htmx keeps `#progress`, the
    // element the poll swaps, and that module draws this and never touches it.
    page.progressCard().mount(page.canvas, page.edgeName, frameNumber(page.nextId()));
    fitStage();
    page.renderProgress();
    return;
  }
  if (!entry) return renderEmpty();
  const shot = document.createElement('div');
  shot.className = 'shot' + (entry.id === page.arrivedId() ? ' arrive' : '');
  const pic = document.createElement('div');
  pic.className = 'pic';
  pic.dataset.ratio = entry.width / entry.height;
  const image = document.createElement('img');
  image.src = entry.src;
  image.alt = entry.prompt;
  image.draggable = false;
  pic.append(image);
  if (entry.before && page.strip().comparing()) page.strip().compare(pic, entry);
  const edge = document.createElement('div');
  edge.className = 'edge';
  // The model that made this frame, not the one selected now. A record written
  // before this field existed has none, and none is invented for it: the active
  // model's name is a claim about a picture that model did not make, which is
  // the reading this field exists to remove. There the frame number stands alone.
  // The name is recorded as the server writes it. The edge draws it the way the
  // film does, in capitals with the hyphens opened out, whatever path made it.
  const edgeModel = String(entry.backend || '').toUpperCase().replace(/-/g, ' ');
  const modelLabel = document.createElement('span');
  modelLabel.textContent = edgeModel;
  const numberLabel = document.createElement('span');
  numberLabel.textContent = frameNumber(entry.id);
  edge.append(modelLabel, numberLabel);
  shot.append(pic, edge);
  if (region.onPrint()) shot.classList.add('marking');
  // A brush on the print takes the drag that the divided view's divider would
  // take, since the divider covers the whole print. The divided view goes while
  // the brush is here, and it is off the print rather than shown dead.
  page.canvas.append(shot);
  if (region.onPrint()) region.mount(pic);
  const hint = document.createElement('p');
  hint.className = 'image-preview-help sr-only';
  hint.id = 'image-preview-help';
  page.canvas.append(hint);
  page.canvas.tabIndex = 0;
  page.canvas.setAttribute('role', 'group');
  page.canvas.setAttribute('aria-label', t('image.viewer.surface'));
  page.canvas.setAttribute('aria-describedby', hint.id);
  page.clearArrived();
  // The bar takes its height from the stage, so the shot is fitted after it.
  renderStageBar(entry);
  fitStage();
  previewZoom = bindImageZoom(page.canvas, image, null, hint, {
    picture: pic, state: zoomState, brush: region.onPrint(),
    comparing: Boolean(entry.before && page.strip().comparing()),
  });
  region.sync();
}

// A label is a toggle only while it is cut, or its sheet is open. The watch
// marks it again when a resize cuts it or gives it room.
const captionWatch = new ResizeObserver(function (entries) {
  entries.forEach(function (entry) { markCaption(entry.target); });
});

// The open sheet, so the caption can say it is expanded and the close path can
// find it without querying a tree the sheet no longer lives in.
let promptSheet = null;

export function markCaption(prompt) {
  const open = Boolean(promptSheet?.open);
  if (open || prompt.scrollHeight > prompt.clientHeight + 1) {
    prompt.setAttribute('role', 'button');
    prompt.tabIndex = 0;
    prompt.setAttribute('aria-expanded', String(open));
  } else {
    prompt.removeAttribute('role');
    prompt.removeAttribute('tabindex');
    prompt.removeAttribute('aria-expanded');
  }
}

// The typed prompt, the Look's sentence and the negative, each named, as the
// model got them. Focus goes to Close, and back to the label after.
export function toggleSheet(prompt, entry) {
  if (!prompt.hasAttribute('role')) return;
  if (promptSheet) return closeSheet();
  const list = document.createElement('dl');
  [['stage.sheet.prompt', entry.prompt], ['stage.sheet.look', entry.look ? entry.look.adds : ''],
    ['stage.sheet.negative', entry.negative]]
    .forEach(function ([termKey, text]) {
      if (!text) return;
      const name = document.createElement('dt');
      const value = document.createElement('dd');
      name.textContent = t(termKey);
      value.textContent = text;
      list.append(name, value);
    });
  promptSheet = openSheet({
    id: 'prompt-sheet',
    title: t('stage.sheet.title'),
    body: list,
    onClose: function () {
      promptSheet = null;
      const label = page.stageBar.querySelector('.prompt-line');
      if (!label) return;
      markCaption(label);
      label.focus();
    },
  });
  prompt.setAttribute('aria-controls', 'prompt-sheet');
  markCaption(prompt);
}

export function closeSheet() {
  dismissSheet(promptSheet);
}

function fileName(entry) {
  return mediaDownloadName({kind: 'image', text: entry.prompt, at: entry.at, id: entry.id, extension: 'png'});
}

// The top bar's Details action, for a still run. The request is this page's own,
// or a shared run's record; without either there is nothing to open.
function elapsedFor(shared, runElapsed) {
  const running = runElapsed ? runElapsed() : -1;
  if (running >= 0) return running;
  const started = Number(shared?.started_at) || 0;
  const finished = Number(shared?.finished_at) || 0;
  return started && finished ? finished - started : -1;
}

export function openRunDetails() {
  const shared = page.runShared ? page.runShared() : null;
  const request = (page.runRequest ? page.runRequest() : null) || shared?.settings || null;
  if (!request) return false;
  openRunSheet({
    kind: 'image',
    model: shared?.model || page.edgeName,
    mode: shared?.mode || page.currentMode().id,
    request: request,
    memoryCheck: shared?.memory_check,
    live: function () {
      const state = page.progressState() || {};
      const waiting = Number(state.queuePosition) || 0;
      return {
        status: waiting ? 'queued' : state.stopping ? 'stopping' : 'running',
        queuePosition: waiting,
        stage: state.stage,
        step: state.step,
        total: state.total,
        // A finished run has no live object left to ask, and the sheet then showed no
        // time at all. The shared record keeps the two moments.
        elapsedSeconds: elapsedFor(shared, page.runElapsed),
      };
    },
  });
  return true;
}

const handle = {
  iconButton: iconButton,
  frameNumber: frameNumber,
  fileName: fileName,
  renderStage: renderStage,
  fitStage: fitStage,
  markCaption: markCaption,
  toggleSheet: toggleSheet,
  closeSheet: closeSheet,
  openRunDetails: openRunDetails,
  selected: selected,
};

window.addEventListener('resize', fitStage);

document.dispatchEvent(new CustomEvent('stage-ready', {
  detail: {
    configure: function (helpers) {
      Object.assign(page, helpers);
      stageWatch.observe(page.canvas);
      return handle;
    },
  },
}));
