// One card for every workspace's gallery browser. The owner still draws the
// thumbnail, because a still, a waveform, a cover and a staff are different
// pictures; everything around it is the same card.
//
// The button is named for what a press does, such as "View image 2", so like a strip tile
// (gallery-tile.js says why) it draws no words. It keeps invisible copies of its words, and
// the card draws them over those spots.
import {LitElement, html, nothing} from '/page/vendor/lit.js';
import {pencilLoop, playingMark, starMark} from './gallery-marker.js';
import {TileWords} from './gallery-tile.js';
import {t, label} from '../lib/i18n.js';
import {seconds} from '../lib/time-format.js';

const WORKSPACE_KEYS = {
  image: 'gallery.workspace.image', video: 'gallery.workspace.video',
  voice: 'gallery.workspace.voice', music: 'gallery.workspace.music',
};
const workspaceName = workspace => WORKSPACE_KEYS[workspace] ? t(WORKSPACE_KEYS[workspace]) : workspace;
const CARD_SPOTS = [{spot: ':scope > .still', shown: ':scope > .tile-on-still', box: true},
  {spot: ':scope > .gallery-card-foot', shown: ':scope > .gallery-card-foot', box: true}];

class GalleryCard extends LitElement {
  static properties = {
    item: {attribute: false}, row: {attribute: false}, workspace: {type: String},
    selected: {type: Boolean}, playing: {type: Boolean}, checked: {type: Boolean},
    selecting: {type: Boolean}, working: {type: Boolean}, thumbnail: {attribute: false},
    fallback: {attribute: false},
  };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.words ??= new TileWords(CARD_SPOTS);
    // The browser's window may move a drawn card without a new render.
    if (this.hasUpdated) this.words.watch(this.querySelector(':scope > article'));
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this.words.disconnect();
  }

  updated() {
    this.words.watch(this.querySelector(':scope > article'));
  }

  render() {
    const {item, row} = this;
    if (!item) return nothing;
    // A result with no picture shows the owner's words in its place.
    const picture = this.thumbnail?.(item);
    const onPicture = html`${picture ? nothing : this.fallback?.(item)}${item.duration
      ? html`<span class="gallery-duration">${seconds(item.duration)}</span>` : nothing}${row.batch
      ? html`<span class="gallery-batch-count">${t('gallery.batch.count', {count: row.batch.length})}</span>` : nothing}`;
    const foot = html`<span class="gallery-card-foot">
          <span class="no">${row.batch ? t('gallery.batch.label') : String(item.number).padStart(2, '0')}</span>
          ${item.mode ? html`<span class="gallery-card-mode">${label('mode', item.mode, item.mode)}</span>` : nothing}
        </span>`;
    return html`<article class="gallery-card${this.checked ? ' checked' : ''}${this.playing ? ' is-playing' : ''}">
      <button type="button" class=${'frame gallery-card-pick' + (this.selected && !row.batch ? ' selected' : '')}
        data-row-id=${row.batch ? 'batch-' + item.id : item.id}
        data-item-id=${row.batch ? nothing : item.id} ?disabled=${this.working}
        aria-label=${row.batch
          ? t('gallery.batch.open', {count: row.batch.length})
          : t('gallery.view', {workspace: workspaceName(this.workspace), number: item.number})}
        aria-pressed=${row.batch ? nothing : String(this.selected)}
        @click=${() => this.dispatchEvent(new CustomEvent('pick', {detail: {item, batch: row.batch, group: item.batch}}))}>
        <span class="still">${picture ?? nothing}
          ${item.starred ? starMark() : nothing}
          ${this.playing ? playingMark() : nothing}
          <span class="tile-spot">${onPicture}</span>
        </span>
        ${foot}
        ${this.selected && !row.batch ? pencilLoop(false) : nothing}
      </button><span class="tile-words" aria-hidden="true"><span class="tile-on-still">${onPicture}</span>${foot}</span>
      ${this.selecting && !row.batch ? html`<label class="gallery-check">
        <input type="checkbox" aria-label=${t('gallery.select', {workspace: workspaceName(this.workspace), number: item.number})}
          .checked=${this.checked} ?disabled=${this.working}
          @change=${() => this.dispatchEvent(new CustomEvent('check', {detail: item.id}))}></label>` : nothing}
      <p class="gallery-card-text">${item.text || item.name || t('gallery.untitled')}</p>
    </article>`;
  }
}

customElements.define('gallery-card', GalleryCard);
