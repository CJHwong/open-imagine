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

// Places a words layer over the invisible copies its button keeps. The gallery card and
// the browser's pending card share it, so every gallery button draws its words one way.
// `root` holds the button and, right after it, the layer. Each spot names a part of the
// button and its copy in the layer; a `box` copy also takes the part's size and layout.
export class TileWords {
  constructor(spots) {
    this.spots = spots;
    this.resizes = new ResizeObserver(() => this.place());
  }

  // The parts can change size after a draw, as when an image loads, so the words follow.
  watch(root) {
    this.resizes.disconnect();
    this.root = root;
    const button = root?.querySelector(':scope > .frame');
    if (!root?.isConnected || !button) return;
    const parts = this.spots.map(({spot}) => button.querySelector(spot)).filter(Boolean);
    for (const part of [button, ...parts]) this.resizes.observe(part);
    this.place();
  }

  disconnect() {
    this.resizes.disconnect();
  }

  // Offsets are taken from the button's own box, so the entry slide, a transform, moves
  // nothing; the words take the same slide in the page's rules.
  place() {
    const button = this.root?.querySelector(':scope > .frame');
    const words = this.root?.querySelector(':scope > .tile-words');
    if (!button || !words) return;
    const origin = button.getBoundingClientRect();
    for (const {spot, shown, box} of this.spots) {
      const part = button.querySelector(spot), copy = words.querySelector(shown);
      if (!part || !copy) continue;
      const rect = part.getBoundingClientRect();
      copy.style.left = button.offsetLeft + rect.left - origin.left + 'px';
      copy.style.top = button.offsetTop + rect.top - origin.top + 'px';
      if (!box) continue;
      const layout = getComputedStyle(part);
      for (const name of PICTURE_LAYOUT) copy.style[name] = layout[name];
      copy.style.width = rect.width + 'px';
      copy.style.height = rect.height + 'px';
    }
  }
}

const TILE_SPOTS = [{spot: ':scope > .still', shown: ':scope > .tile-on-still', box: true},
  {spot: ':scope > .no', shown: ':scope > .no', box: false}];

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
    this.words ??= new TileWords(TILE_SPOTS);
    if (!this.hasUpdated) this.performUpdate();
    // A strip may move a drawn tile; it renders nothing then, so the tile watches again here.
    else this.words.watch(this);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this.words.disconnect();
  }

  updated() {
    this.words.watch(this);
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
