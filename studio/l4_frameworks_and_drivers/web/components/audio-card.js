// One card for an audio input, in Voice, Music and the Video audio slot: play, name, length and
// remove. Before, each workspace drew its own, and each left out a different part (AU-09).
//
// The owner keeps its playback, because Voice plays only the part its model hears, and it keeps
// its limits, which arrive here as notes. The card says what was pressed: a `card-play` or a
// `card-remove` event, and the `data-action` the Video panel's own click handler reads.
// It is an element rather than a function, so a render keeps the same buttons, and the focus
// stays on play while the label turns to Pause.

import {LitElement, html, nothing} from '/page/vendor/lit.js';
import {t} from '../lib/i18n.js';
import {seconds as formatSeconds} from '../lib/time-format.js';

const PLAY = 'M9 5l11 7-11 7z';
const PAUSE = 'M9 6v12M15 6v12';

class AudioCard extends LitElement {
  static properties = {
    name: {type: String},
    seconds: {type: Number},
    playing: {type: Boolean},
    disabled: {type: Boolean},
    // Why the model on screen leaves this track out. The card dims and says so.
    unused: {type: String},
    // A length the owner words itself, such as Voice's "First 15 s of 20 s".
    lengthText: {attribute: false},
    notes: {attribute: false},
    // Controls the owner places between the text and remove, such as Video's role switch.
    actions: {attribute: false},
    playId: {attribute: false},
    nameId: {attribute: false},
    removeId: {attribute: false},
    removeLabel: {attribute: false},
    playAction: {attribute: false},
    removeAction: {attribute: false},
  };

  constructor() {
    super();
    this.name = '';
    this.seconds = 0;
    this.notes = [];
    this.actions = [];
  }

  createRenderRoot() { return this; }

  press(kind) {
    this.dispatchEvent(new CustomEvent('card-' + kind, {bubbles: true}));
  }

  render() {
    const length = this.lengthText || (this.seconds > 0 ? formatSeconds(this.seconds) : '');
    return html`<div class="video-audio ${this.unused ? 'unused' : ''}">
      <div class="video-audio-picture">
        <button type="button" class="video-audio-badge labeled-action icon-only" id=${this.playId || nothing}
          data-action=${this.playAction || nothing}
          aria-label=${this.playing ? t('audio.preview.pause') : t('audio.preview.play')} @click=${() => this.press('play')}>
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d=${this.playing ? PAUSE : PLAY}></path></svg>
          <span class="control-label">${this.playing ? t('ui.action.pause') : t('ui.action.play')}</span></button>
      </div>
      <div class="video-picture-text">
        <span class="video-audio-name" id=${this.nameId || nothing}>${this.name}</span>
        ${length ? html`<span class="caption num audio-card-length">${length}</span>` : nothing}
        ${this.notes.filter(Boolean).map(note => html`<span class="caption">${note}</span>`)}
        ${this.unused ? html`<span class="video-tray-unused">${this.unused}</span>` : nothing}
      </div>
      ${this.actions}
      <button type="button" class="video-audio-remove labeled-action icon-only" id=${this.removeId || nothing}
        data-action=${this.removeAction || nothing}
        aria-label=${this.removeLabel || t('ui.action.remove')} ?disabled=${this.disabled} @click=${() => this.press('remove')}>
        <svg class="icon" aria-hidden="true"><use href="#i-x"/></svg><span class="control-label">${t('ui.action.remove')}</span></button>
    </div>`;
  }
}

customElements.define('audio-card', AudioCard);
