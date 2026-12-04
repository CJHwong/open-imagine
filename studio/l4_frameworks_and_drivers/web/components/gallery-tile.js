// One compact tile for the four strips. The gallery browser draws the full card; a
// strip shows the same picture, number and marks without the caption and the checkbox.
// The owner supplies the picture, the foot line and the mark, because a still, a wave,
// a frame and a cover are different pictures.
//
// The button's name says what a press selects, such as "Select audio 2". A speech user says
// what they see, and WCAG 2.5.3 asks for the visible text to be part of the name, so no text
// is drawn inside the button. The button keeps an invisible copy of the foot line and of the
// `overlay` an owner puts on the picture, so every box keeps its size, and the tile draws
// the words over the spots those copies hold.
import { LitElement, html, nothing } from '/page/vendor/lit.js';
import { pencilLoop } from './gallery-marker.js';

// The words on the picture were laid out by the picture's own box, so the box over it takes
// the same layout. Colours stay with the page's rules, which follow the theme, and the line
// height stays inherited: the page sets it as a factor, and a computed copy would be pixels.
const PICTURE_LAYOUT = ['display', 'flexDirection', 'alignItems', 'justifyItems', 'alignContent',
  'justifyContent', 'rowGap', 'columnGap', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
  'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth',
  'fontFamily', 'fontSize', 'fontWeight', 'letterSpacing', 'textAlign'];

class GalleryTile extends LitElement {
  static properties = {
    label: { type: String }, extra: { type: String },
    stillClass: { type: String }, selected: { type: Boolean }, pending: { type: Boolean },
    disabled: { type: Boolean }, width: { attribute: false }, content: { attribute: false },
    footer: { attribute: false }, mark: { attribute: false }, onPick: { attribute: false },
    overlay: { attribute: false },
    action: { type: String }, clipId: { attribute: false }, takeId: { attribute: false },
    segmentId: { attribute: false }, songId: { attribute: false },
  };

  createRenderRoot() { return this; }

  // The strips redraw from a template that is replaced on every state change, so the
  // tile must have its button in place the moment it is inserted. Lit renders on a
  // microtask by default; this one draws now.
  connectedCallback() {
    super.connectedCallback();
    this.resizes ??= new ResizeObserver(() => this.placeWords());
    if (!this.hasUpdated) this.performUpdate();
    // A strip may move a drawn tile; it renders nothing then, so the tile watches again here.
    else this.watch();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this.resizes.disconnect();
  }

  updated() {
    this.watch();
  }

  // The picture can change size after a draw, as when an image loads, so the words follow.
  watch() {
    this.resizes.disconnect();
    const button = this.querySelector(':scope > .frame');
    if (!this.isConnected || !button) return;
    for (const part of [button, ...button.querySelectorAll(':scope > .still, :scope > .no')]) this.resizes.observe(part);
    this.placeWords();
  }

  // Offsets are taken from the button's own box, so the entry slide, a transform, moves
  // nothing; the words take the same slide in the page's rules.
  placeWords() {
    const button = this.querySelector(':scope > .frame');
    const words = this.querySelector(':scope > .tile-words');
    if (!button || !words) return;
    const origin = button.getBoundingClientRect();
    const place = (shown, spot) => {
      const box = spot.getBoundingClientRect();
      shown.style.left = button.offsetLeft + box.left - origin.left + 'px';
      shown.style.top = button.offsetTop + box.top - origin.top + 'px';
      return box;
    };
    const picture = button.querySelector(':scope > .still');
    const onPicture = words.querySelector(':scope > .tile-on-still');
    if (picture && onPicture) {
      const box = place(onPicture, picture);
      const layout = getComputedStyle(picture);
      for (const name of PICTURE_LAYOUT) onPicture.style[name] = layout[name];
      onPicture.style.width = box.width + 'px';
      onPicture.style.height = box.height + 'px';
    }
    const number = button.querySelector(':scope > .no');
    const shownNumber = words.querySelector(':scope > .no');
    if (number && shownNumber) place(shownNumber, number);
  }

  render() {
    const classes = ['frame'].concat(this.extra ? this.extra.split(' ') : [])
      .concat(this.pending ? ['pending'] : []).concat(this.selected ? ['selected'] : []);
    return html`<button type="button" class=${classes.join(' ')}
      style=${this.width ? 'width:' + this.width + 'px' : nothing}
      ?disabled=${this.disabled} aria-pressed=${String(this.selected)}
      aria-label=${this.label || nothing}
      data-action=${this.action || nothing} data-clip-id=${this.clipId ?? nothing}
      data-take-id=${this.takeId ?? nothing} data-segment-id=${this.segmentId ?? nothing}
      data-song-id=${this.songId ?? nothing}
      @click=${() => this.onPick?.()}><span class=${"still" + (this.stillClass ? " " + this.stillClass : "") + (this.pending ? " waiting" : "")} style=${this.width ? "width:100%" : nothing}>${this.content?.()}${this.overlay
        ? html`<span class="tile-spot">${this.overlay()}</span>` : nothing}</span>${this.footer ? html`<span class="no">${this.footer()}</span>` : nothing}${this.selected && this.mark ? this.mark() : nothing}
    </button>${this.overlay || this.footer ? html`<span class="tile-words" aria-hidden="true">${this.overlay
      ? html`<span class="tile-on-still">${this.overlay()}</span>` : nothing}${this.footer
      ? html`<span class="no">${this.footer()}</span>` : nothing}</span>` : nothing}`;
  }
}

customElements.define('gallery-tile', GalleryTile);
