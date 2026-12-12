// The References: the empty zone's words, the thumbnails and their remove, the
// tile that offers one more, and the note that counts them and measures the last.
//
// A tree drawn from the store, so Lit. The render root is the element itself, so
// every id a check reaches stays on the node it names: `#refs-empty` with its
// `#refs-title` and `#refs-sub`, `#thumbs` and the thumbnail inside it, and
// `#refs-note`. The element draws no box of its own (`display: contents`), so
// those three sit in the zone exactly as they did, and the zone stays the page's:
// `#refs` carries the click, the keydown and the three drag listeners that open
// the chooser, and the page hangs them while the markup is parsed.
//
// The list itself stays the page's, because it is what a run posts and the page
// is the only thing that can read a file into it. The page mirrors the array into
// the store on every change, which is what redraws this tree. The two things the
// tree cannot see arrive on `reference-list-ready`: how many images the mode
// takes, and what a remove does, which is the page's because it owns the array.

import { LitElement, html } from '/page/vendor/lit.js';
import { get, subscribe } from '../lib/state.js';
import { t } from '../lib/i18n.js';
import { importBusyTile } from '../lib/image-import.js';

// The page's helpers, on `reference-list-ready`.
let page = null;

// `importing` names the file being read, so its tile holds the place the picture takes.
const FIELDS = ['references', 'mode', 'importing'];

// The sprite the page draws its icons from, in the page's own document.
function icon(name) {
  return html`<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
}

class ReferenceList extends LitElement {
  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    subscribe(FIELDS, () => this.requestUpdate());
  }

  // The note counts the images and reads the last one's measured size back, so a
  // wrong measurement is visible where the mask would take its own shape from it.
  note() {
    const references = get('references') || [];
    if (!references.length) return '';
    // One picture is replaced by the next. A mode that takes more counts them, as Edit does.
    if (page.limit() <= 1) return t('image.refs.note_replace');
    const last = references[references.length - 1];
    const values = {count: references.length, limit: page.limit()};
    return last.width
      ? t('image.refs.note_size', Object.assign({}, values, {width: last.width, height: last.height}))
      : t('image.refs.note', values);
  }

  render() {
    if (!page) return html``;
    const references = get('references') || [];
    const editing = get('mode') === 'edit';
    const limit = page.limit();
    const count = references.length;
    const importing = get('importing');
    // A mode that takes one picture replaces it; one that takes more adds them, Generate or Edit.
    const adds = editing || limit > 1;
    const starting = document.querySelector('#reference-field .generate-only');
    if (starting) starting.textContent = t(limit > 1 ? 'page.reference.startingMany' : 'page.reference.starting');
    return html`<div class="refs-empty" id="refs-empty" role="button" tabindex="0" ?hidden=${count > 0 || importing}>${icon('image')}
      <div><strong id="refs-title">${editing ? t('image.refs.add_title') : t('image.refs.start_title')}</strong>
        <span id="refs-sub">${adds ? t('image.refs.add_sub', {limit}) : t('image.refs.start_sub')}</span></div></div>
      <div class="thumbs" id="thumbs">${references.map((reference, index) => html`
        <div class="thumb"><img src=${studioImageDataUrl(reference.b64)} alt=${reference.name}>
          <span class="reference-caption">${reference.name}</span>
          <button type="button" class="remove labeled-action icon-only" aria-label=${t('image.refs.remove', {name: reference.name})}
            @click=${(event) => { event.stopPropagation(); page.remove(index); }}>
            ${icon('x')}<span class="control-label">${t('ui.action.remove')}</span></button></div>`)}
        ${importing ? importBusyTile(importing) : ''}
        ${adds && !importing && count && count < limit ? html`<div class="add-tile" role="button" tabindex="0" aria-label=${t('image.refs.add_title')}>${icon('plus')}</div>` : ''}</div>
      ${count && !adds
        ? html`<div class="refs-note" id="refs-note" role="button" tabindex="0">${this.note()}</div>`
        : html`<div class="refs-note" id="refs-note" ?hidden=${count === 0}>${this.note()}</div>`}`;
  }
}

customElements.define('reference-list', ReferenceList);

// The door. The page registered its listener while the markup was parsed, and
// this fires while the module is evaluated: after the markup, before any
// interaction. The handle is in place before the first render, because Lit
// renders on a microtask and this dispatch is synchronous.
document.dispatchEvent(new CustomEvent('reference-list-ready', {
  detail: {
    configure: function (helpers) {
      page = helpers;
      document.querySelectorAll('reference-list').forEach(function (element) { element.requestUpdate(); });
    },
  },
}));
