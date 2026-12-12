import {galleryStepIndex} from '../lib/gallery-navigation.js';
// The gallery: the strip's frames, which image is shown, and the before and
// after wipe on an edit's print.
//
// The strip draws a tree from state, so it is a Lit element and its render root
// is the element itself: `#strip` keeps its id, its class and the shape of its
// children, and each frame stays a `button` named `"<mode>, seed <n>"` that a
// role query reaches. The frames are the only thing this draws: the head above
// them, `#strip-note`, `#download-gallery` and `#clear-gallery`, stay in the
// page's markup, because the page holds them and hangs their listeners there.
//
// A frame is never rebuilt while its image lives. `repeat` keys each frame by
// its image id, so an image that arrives at the front moves the others along
// instead of rebuilding them: a rebuilt frame reloads its image and restarts
// its entrance.
//
// The wipe is behaviour and not a tree. It is an input, an animation that
// writes `--split` on the print's own box once per frame, and two tags. It is
// drawn into the `.pic` the stage owns, so the page asks for it and this draws
// it.
//
// The ways out of the gallery are behaviour too. The array itself stays the
// page's to hold, because a run's answer and a kept image both land in it and
// both are the page's to put there; this asks the page for the array the way
// the region asks for the reference list, and never keeps a second copy that
// could disagree with it.

import { LitElement, html } from '/page/vendor/lit.js';
import { get, subscribe } from '../lib/state.js';
import {pencilLoop, starMark} from './gallery-marker.js';
import {encodeFiles, filesName, saveBundle} from '../lib/gallery-bundle.js';
import {mediaDownloadName} from '../lib/download-name.js';
import {galleryBatch, preferredGalleryId, rememberGalleryView} from '../lib/gallery-view.js';
import {t} from '../lib/i18n.js';
import './gallery-browser.js';
import './gallery-media.js';
import './gallery-window.js';
import './gallery-tile.js';

// The page's helpers, on `image-strip-ready`.
let page = null;

// The fields a frame is drawn from. A run's answer, a kept image and another
// tab's message all reach this module through the page's array, which the page
// mirrors into the store; `busy` is what puts the waiting frame in front.
const FIELDS = ['gallery', 'view', 'busy'];

// The page draws its own controls from the same sprite, and the two must agree
// on the three lines, so this draws a glyph exactly as `popup-menu.js` does.
function glyph(name) {
  return html`<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
}

// A tile is as wide as the picture's own shape, at the strip's 60px height. The
// width is explicit so a tile keeps its place while its picture is unloaded;
// gallery-window reads the same number to size its spacers.
function frameWidth(row) {
  const entry = row?.entry;
  const ratio = entry && entry.width && entry.height
    ? Number(entry.width) / Number(entry.height)
    : page?.pending?.()?.ratio;
  const base = entry ? 60 : 64;
  const clamped = Number.isFinite(ratio) && ratio > 0 ? Math.min(2, Math.max(0.5, ratio)) : 1;
  return Math.round(base * clamped);
}

class ImageStrip extends LitElement {
  createRenderRoot() { return this; }

  // The frames that have arrived, so a frame's entrance plays once and its
  // class stays, as it did while the page built a frame by hand and kept the
  // node it built.
  arrivedIds = new Set();
  // The frame the loop was last drawn on, so the loop draws once. It is this
  // module's own: no consumer outside it reads it, so it is not a store field.
  markedId = undefined;
  // Whether this redraw is the one that picks the frame, for the loop.
  drawLoop = false;
  // A step the arrow keys asked for, kept until this element's own trees draw.
  pendingStep = null;

  connectedCallback() {
    super.connectedCallback();
    subscribe(FIELDS, () => this.requestUpdate());
  }

  // The page hands the one-shot over here, before the stage clears it: the
  // arrival is read while the strip still holds it, and the class it adds stays
  // on the frame.
  arrived(id) {
    if (id !== null && id !== undefined) this.arrivedIds.add(id);
  }

  // Which frame the loop is drawn on, decided before the tree draws so the
  // class is part of the render and no imperative pass has to chase it.
  willUpdate() {
    const view = get('view');
    this.drawLoop = view !== 'progress' && this.markedId !== view;
    this.markedId = view;
  }

  // The arrow keys walk the strip. The correction needs the selected frame's
  // box after the redraw, and Lit redraws after the key returns, so the page
  // asks for the step and this reads the geometry once its own trees have
  // drawn. The page does not sequence a render it does not own.
  step(delta) {
    const order = (get('busy') ? ['progress'] : []).concat(this.entries().map((entry) => entry.id));
    const next = order[galleryStepIndex(order.length, order.indexOf(page.view()), delta)];
    if (next === undefined || next === page.view()) return false;
    this.pendingStep = { focus: this.contains(document.activeElement) };
    page.show(next);
    return true;
  }

  async updated() {
    if (!page) return;
    const browser = document.getElementById('image-gallery-browser');
    if (browser) {
      browser.items = this.entries().map(entry => ({id: entry.id, number: page.frameNumber(entry.id),
        text: entry.prompt, description: entry.look?.sent, model: entry.backend || entry.backendId,
        mode: entry.mode, seed: entry.seed, at: entry.at, starred: Boolean(entry.starred),
        loadMedia: async () => ({blob: entry.loadMedia ? (await entry.loadMedia())?.png : await (await fetch(entry.src)).blob()}),
        batch: galleryBatch(entry.operationId, true), downloadable: Boolean(entry.src || entry.stored)}));
      browser.selectedId = get('view');
      browser.keeping = page.keeping();
      browser.pending = get('busy');
      browser.pendingSelected = get('view') === 'progress';
      browser.showPending = () => page.show('progress');
      browser.choose = id => page.show(id);
      browser.removeItem = id => { remove(id); return !this.entries().some(entry => entry.id === id); };
      browser.starItem = (id, starred) => page.star(id, starred);
      browser.download = ids => download(ids);
    }
    if (this.entries().some(entry => entry.id === get('view'))) {
      rememberGalleryView('image', {selected: get('view')}, page.keeping());
    }
    // The waiting frame takes its width from the shape of the run in flight,
    // which is the page's. It is read here rather than mirrored, because a
    // mirror of the run's shape is a copy that can disagree with it.
    const waiting = this.querySelector('.frame.pending .still');
    if (waiting) {
      waiting.style.width = Math.round(64 * Math.min(2, Math.max(0.5, page.pending().ratio))) + 'px';
    }
    const step = this.pendingStep;
    this.pendingStep = null;
    if (!step) return;
    const view = get('view'), window = this.querySelector('gallery-window');
    if (window) {
      await window.updateComplete;
      const index = this.rows().findIndex(row => row.key === String(view));
      if (index >= 0) await window.reveal(index);
    }
    if (get('view') !== view) return;
    const selected = this.querySelector('.frame.selected');
    if (!selected) return;
    selected.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (step.focus) selected.focus();
  }

  entries() {
    return get('gallery') || [];
  }

  // One frame per image, oldest first, with the waiting frame in front while a
  // run goes. `key` is the frame's own identity for `repeat`.
  rows() {
    const view = get('view');
    const rows = this.entries().map((entry) => ({
      key: String(entry.id), entry: entry,
      selected: view === entry.id, arrive: this.arrivedIds.has(entry.id),
      draw: this.drawLoop && view === entry.id, number: page.frameNumber(entry.id),
    }));
    if (get('busy')) {
      rows.unshift({
        key: 'progress', pending: true, selected: view === 'progress',
        number: page.frameNumber(page.pending().number),
      });
    }
    return rows;
  }

  frame(row) {
    const entry = row.entry;
    const mode = entry.mode === 'edit' ? t('image.frame.mode.edit') : entry.mode === 'generate' ? t('image.frame.mode.generate') : entry.mode;
    // The tile takes the picture's own shape, the way the big preview does.
    return html`<gallery-tile extra=${row.arrive ? 'arrive' : ''}
      style=${'width:' + frameWidth(row) + 'px'} .width=${frameWidth(row)} ?selected=${row.selected}
      label=${t('image.frame.aria', {mode, seed: entry.seed})}
      .footer=${() => row.number} .mark=${() => pencilLoop(row.draw)}
      .onPick=${() => page.show(entry.id)}
      .content=${() => html`<gallery-media .identity=${'image-' + entry.id}
        .load=${async () => ({blob: entry.loadMedia ? (await entry.loadMedia())?.png : await (await fetch(entry.src)).blob()})}></gallery-media>${entry.starred ? starMark() : ''}${entry.mode === 'edit' ? html`<span class="corner">${glyph('brush')}</span>` : ''}`}></gallery-tile>`;
  }

  waiting(row) {
    return html`<gallery-tile ?pending=${true} ?selected=${row.selected}
      style=${'width:' + frameWidth(row) + 'px'} .width=${frameWidth(row)}
      label=${t('image.frame.pending')} .footer=${() => row.number} .mark=${() => pencilLoop(false)}
      .onPick=${() => page.show('progress')}
      .content=${() => html`<span class="exposure"></span>`}></gallery-tile>`;
  }

  render() {
    if (!page) return html``;
    return html`<gallery-window .items=${this.rows()} .selected=${get('view')} .itemSize=${row => frameWidth(row)} .renderItem=${row => row.pending ? this.waiting(row) : this.frame(row)}></gallery-window>`;
  }
}

customElements.define('image-strip', ImageStrip);

// ---- The before and after wipe -------------------------------------------------
// One choice for every edit, kept across reloads like the theme. It is the
// wipe's own state: the stage bar draws the switch, so it asks for it here.
const COMPARE_KEY = 'studio-compare';
let comparing = readCompare();

function readCompare() {
  try {
    return localStorage.getItem(COMPARE_KEY) !== 'off';
  } catch (error) {
    console.warn('The compare setting was not read:', error);
    return true;
  }
}

// The stage bar's switch. It carries its own state, which is what a user reads,
// and the stage was drawn again after a press, so focus goes back to it.
function toggle() {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'compare';
  button.textContent = t('image.compare.toggle');
  button.setAttribute('aria-pressed', String(comparing));
  button.addEventListener('click', function () {
    comparing = !comparing;
    try {
      localStorage.setItem(COMPARE_KEY, comparing ? 'on' : 'off');
    } catch (error) {
      console.warn('The compare setting was not saved:', error);
    }
    page.renderStage();
    const again = document.querySelector('#image-stage .compare');
    if (again) again.focus();
  });
  return button;
}

// The first time an edit shows, the divider sweeps from the whole of the before picture
// to the middle, which shows both what the edit started from and that the divider can be
// dragged. It used to sweep the other way, from the whole of the after to the middle, and
// then the first thing a person saw was the result and the original only crept in.
// After that first time it opens at the middle. The wipe is drawn into the print's own
// box, which the stage owns, so the page asks for it.
function compare(pic, entry) {
  const before = document.createElement('img');
  before.className = 'before';
  before.src = entry.before;
  before.alt = t('image.compare.before_alt');
  const range = document.createElement('input');
  range.type = 'range';
  range.className = 'compare-range';
  range.min = '0';
  range.max = '100';
  range.setAttribute('aria-label', t('image.compare.range'));
  const divider = document.createElement('div');
  divider.className = 'divider';
  divider.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-grip"/></svg>';
  const left = document.createElement('span');
  left.className = 'compare-tag left';
  left.textContent = t('image.compare.before');
  const right = document.createElement('span');
  right.className = 'compare-tag right';
  right.textContent = t('image.compare.after');
  function split() { pic.style.setProperty('--split', range.value + '%'); }
  range.addEventListener('input', split);
  // Chromium also drags native ranges through touch events after pointer capture moves away.
  range.addEventListener('touchstart', event => event.preventDefault(), {passive: false});
  function moveDivider(event) {
    const bounds = pic.getBoundingClientRect();
    range.value = String(Math.max(0, Math.min(100, (event.clientX - bounds.left) / bounds.width * 100)));
    range.dispatchEvent(new Event('input', {bubbles: true}));
  }
  range.addEventListener('pointerdown', event => {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    event.preventDefault();
    range.focus({preventScroll: true});
    range.setPointerCapture(event.pointerId);
    moveDivider(event);
  });
  range.addEventListener('pointermove', event => {
    if (!range.hasPointerCapture(event.pointerId)) return;
    event.preventDefault();
    moveDivider(event);
  });
  pic.append(before, range, divider, left, right);
  range.value = '50';
  split();
  if (entry.swept || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  sweep(range, split, entry);
}

// The wipe paints in the frame the browser is about to draw, so the property it
// writes is read back on the next paint and the sweep is smooth. It stops when
// the print goes or a person takes the control. The whole of the before picture
// holds while the print takes focus, and the divider then walks back to the middle.
const sweepStarts = new WeakMap();
function sweep(range, split, entry) {
  const delay = 650;      // once the print is in focus, while its grain still settles
  const length = 650;
  function paint(now) {
    const progress = Math.min(1, Math.max(0, (now - sweepStarts.get(entry)) / length));
    range.value = String(Math.round(50 + 50 * Math.pow(1 - progress, 3)));
    split();
    return progress;
  }
  function finish() {
    entry.swept = true;
    sweepStarts.delete(entry);
  }
  // A gallery update can replace the range before or during its first sweep.
  // Resume on the original clock, leaving the detached range alone.
  if (!sweepStarts.has(entry)) sweepStarts.set(entry, performance.now() + delay);
  paint(performance.now());
  requestAnimationFrame(function frame(now) {
    if (!range.isConnected || entry.swept) return;
    if (paint(now) < 1) requestAnimationFrame(frame);
    else finish();
  });
  range.addEventListener('pointerdown', finish, {once: true});
  range.addEventListener('keydown', finish, {once: true});
}

// ---- The ways out of the gallery ------------------------------------------------
// A download gives files. It leaves as one ZIP, so the browser asks once instead of
// once per picture, and the archive carries no records: Import would refuse it.
async function download(ids = null) {
  const chosen = page.gallery().filter(entry => !ids || ids.includes(entry.id)).slice().reverse();
  const befores = new Map();
  const facts = [];
  const progress = window.studioProgress?.(t('gallery.saving'));
  let index = 0;
  try {
    const files = [];
    for (const entry of chosen) {
      if (!entry.src && entry.loadMedia) await page.hydrate(entry);
      const name = page.fileName(entry);
      files.push({name, blob: await (await fetch(entry.src)).blob()});
      const fact = {file: name, before: null};
      page.keptFields().forEach(function (field) { fact[field] = entry[field]; });
      facts.push(fact);
      index += 1;
      progress?.set({done: index, total: chosen.length, index, count: chosen.length});
      if (!entry.before) continue;
      const known = befores.has(entry.before);
      if (!known) {
        // The picture an edit started from keeps its own bytes, so it may be a JPEG or a WebP.
        const blob = await (await fetch(entry.before)).blob();
        const extension = {'image/jpeg': '.jpg', 'image/webp': '.webp', 'image/gif': '.gif'}[blob.type] || '.png';
        befores.set(entry.before, name.replace(/\.png$/, '-before' + extension));
        files.push({name: befores.get(entry.before), blob});
      }
      fact.before = befores.get(entry.before);
    }
    if (files.length) {
      files.push({name: mediaDownloadName({kind: 'image', text: 'metadata', at: Date.now(), extension: 'json'}),
        blob: new Blob([JSON.stringify(facts, null, 2)], {type: 'application/json'})});
      saveBundle(await encodeFiles(files, Date.now(), step => progress?.set(step)), filesName('images'));
    }
    progress?.close();
  } catch (error) {
    progress?.close();
    page.notify('error', t(ids ? 'image.download.selected_failed' : 'image.download.all_failed',
      {message: error.message}));
  }
}

// The shown image gives way to its neighbour. Another tab's removal leaves this
// tab's view alone unless it shows that image.
function drop(id) {
  const gallery = page.gallery();
  const index = gallery.findIndex(function (entry) { return entry.id === id; });
  if (index < 0) return;
  page.release(gallery.splice(index, 1)[0]);
  if (page.view() === id) {
    const neighbour = gallery[Math.min(index, gallery.length - 1)];
    page.setView(neighbour ? neighbour.id : null);
  }
  page.redraw();
  page.renderStage();
}

function remove(id) {
  drop(id);
  page.forget(function (images) { images.delete(id); }, { kind: 'remove', id: id });
}

function dropAll(keep = []) {
  const gallery = page.gallery();
  const keptIds = new Set(keep.map(entry => entry.id));
  const cleared = gallery.filter(entry => !keptIds.has(entry.id));
  gallery.length = 0;
  gallery.push(...keep);
  cleared.forEach(page.release);
  if (get('busy')) page.setView('progress');
  else if (!keep.some(entry => entry.id === page.view())) {
    page.setView(keep.length ? keep[keep.length - 1].id : null);
  }
  page.redraw();
  page.renderStage();
}

function clear() {
  const gallery = page.gallery();
  const starred = gallery.filter(entry => entry.starred);
  const removable = gallery.filter(entry => !entry.starred);
  const count = removable.length;
  if (!count) return;
  const single = count === 1;
  let question = page.keeping()
    ? t(single ? 'image.clear.browser_one' : 'image.clear.browser', {count})
    : t(single ? 'image.clear.tab_one' : 'image.clear.tab', {count});
  if (starred.length) question += '\n\n' + t(starred.length === 1 ? 'image.clear.starred_one' : 'image.clear.starred', {count: starred.length});
  if (!confirm(question)) return;
  const ids = removable.map(entry => entry.id);
  const keep = starred.map(entry => entry.id);
  dropAll(starred);
  page.forget(function (images) { images.clear(); }, { kind: 'clear', ids: ids, keep: keep });
}

const handle = {
  compare: compare,
  comparing: function () { return comparing; },
  toggle: toggle,
  download: download,
  clear: clear,
  remove: remove,
  drop: drop,
  dropAll: dropAll,
  arrived: function (id) {
    const element = document.querySelector('image-strip');
    if (element) element.arrived(id);
  },
  step: function (delta) {
    const element = document.querySelector('image-strip');
    return element ? element.step(delta) : false;
  },
  preferredId: function () { return preferredGalleryId('image', page.gallery(), page.keeping()); },
};

// The door. The page registered its listener while the markup was parsed, and
// this fires while the module is evaluated: after the markup, before any
// interaction. The page hands over the array it holds and the rest of what it
// owns and this module cannot see, and takes the handle back. The element is
// redrawn here as well, because it was upgraded by `customElements.define`
// above and its first render must wait for the page's helpers.
document.dispatchEvent(new CustomEvent('image-strip-ready', {
  detail: {
    configure: function (helpers) {
      page = helpers;
      const element = document.querySelector('image-strip');
      if (element) element.requestUpdate();
      return handle;
    },
  },
}));
