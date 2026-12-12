// The run button's labels: the two verbs, and the two states of a run.
//
// The button itself is the form's submit button and stays in the page's markup,
// because a custom element cannot submit a form. This draws what the button
// says, into the element itself as the render root, and the page's `#go-sub`
// beside it stays the page's.
//
// Which label shows is the DOM's and never the cascade's. The page used to give
// all but one label `display: none`, so a stylesheet that failed to load left
// the button named "GenerateEdit Cancel Stopping…" to a screen reader, and no
// verb could be matched in it. `hidden` on the label is what picks, here as
// before, and no rule sets `display` on a label.
//
// The run state arrives as this element's own `data-state`, mirrored from `#go`
// by the page, because `stopping` is a class on the body and not a store field.
// The verb arrives from the store's `mode`.

import { LitElement, html } from '/page/vendor/lit.js';
import { get, subscribe } from '../lib/state.js';
import { t } from '../lib/i18n.js';

class RunLabels extends LitElement {
  // `data-mode` is for a form whose mode is not the image store's: the video workspace has its
  // own Generate and Edit, and it sets the attribute beside this element. Without it the image
  // form's button keeps reading the store, so one element draws both and the verbs cannot
  // drift apart.
  static properties = {
    state: { attribute: 'data-state', type: String },
    mode: { attribute: 'data-mode', type: String },
    // A mode beyond Generate and Edit names its own verb, from its record's run label.
    label: { attribute: 'data-label', type: String },
  };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    subscribe(['mode'], () => this.requestUpdate());
  }

  render() {
    const starting = this.state === 'starting';
    const stopping = this.state === 'stopping';
    const editing = (this.mode || get('mode')) === 'edit';
    if (this.label) {
      return html`<span class="main"><span class="idle-label" ?hidden=${starting || stopping}>${this.label}</span><span class="starting-label" ?hidden=${!starting}>${t('page.run.starting')}</span><span class="stopping-label" ?hidden=${!stopping}>${t('page.run.stopping')}</span></span>`;
    }
    return html`<span class="main"><span class="idle-label" ?hidden=${starting || stopping}><span class="generate-only" ?hidden=${editing}>${t('page.run.generate')}</span><span class="edit-only" ?hidden=${!editing}>${t('page.run.edit')}</span></span><span class="starting-label" ?hidden=${!starting}>${t('page.run.starting')}</span><span class="stopping-label" ?hidden=${!stopping}>${t('page.run.stopping')}</span></span>`;
  }
}

customElements.define('run-button', RunLabels);
