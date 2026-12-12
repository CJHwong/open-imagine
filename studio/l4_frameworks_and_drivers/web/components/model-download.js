// The download a model gets on its first run.
//
// A run never downloads or packs a model: the server refuses one for a model whose files
// are not on disk, and names the model in that refusal. Every request that can start a
// model goes through `post`, which reads that refusal, prepares the named model and sends
// the same request once more. The server stays the judge of readiness, so a stale list here
// costs one refused request and nothing else. While the prepare runs, the page sets
// `data-model-preparing` on the body, the stylesheet hides the run footers, and this footer
// shows the download and its Cancel. A prepare is an operation like a run, so it waits in
// the same queue and stops through the same cancel route.
//
// The server knows no total size before the download, so the second line shows what is
// on disk already. It grows while the prepare downloads, which is the progress there is.
// The status is drawn like a busy run, with the spinner the other progress lines use, and not
// as the solid run button: nothing in it can be pressed.

import { LitElement, html } from '/page/vendor/lit.js';
import { t, number, refusal as refusalText } from '../lib/i18n.js';

const POLL_MS = 1500;
const WORKSPACES = ['image', 'video', 'voice', 'music'];
const ENDED = ['succeeded', 'failed', 'cancelled'];
// Why the run that waited on a prepare is not sent. A prepare that succeeded sends it.
const ENDED_REASONS = {
  failed: operation => refusalText(operation.error_code, operation.error_values, operation.error) || t('page.download.failed'),
  cancelled: () => t('page.download.cancelled'),
};

// A prepare the server no longer knows, such as one from before a restart, has ended for
// the page: polling it again would keep the run waiting forever.
async function readOperation(operationId) {
  const answer = await fetch('/api/v1/operations/' + encodeURIComponent(operationId), {cache: 'no-store'});
  if (answer.status === 404) return {status: 'failed', error: t('page.download.lost')};
  if (!answer.ok) throw new Error('/api/v1/operations answered ' + answer.status);
  return answer.json();
}

async function readJson(path) {
  const answer = await fetch(path, {cache: 'no-store'});
  if (!answer.ok) throw new Error(path + ' answered ' + answer.status);
  return answer.json();
}

// The readiness labels the server writes (model_readiness_gateway.py). A missing file reads
// as its bare label. The rest end on a reason in parentheses or are fixed phrases.
const REFUSED_PACK = 'Pack for this build';
const UNFINISHED = 'Download not finished';

// A pack on disk that is out of date reads "<pack> out of date (<why>)", and the pack's name
// varies, such as "Generate rewriter pack". When only such packs are missing, the files are
// there and a prepare rebuilds them; nothing downloads.
function staleLabel(label) {
  return label.includes(' out of date (') || label === REFUSED_PACK;
}

function outOfDate(model) {
  const missing = model.missing || [];
  return missing.length > 0 && missing.every(staleLabel);
}

// A weight or pack file that is not on disk. An engine environment uv has not built reads
// "<engine> (<why>)", and an unfinished prepare reads its own phrase: neither is a download.
function absentFile(label) {
  return !label.endsWith(')') && label !== REFUSED_PACK && label !== UNFINISHED;
}

function announceAbsent(models) {
  document.dispatchEvent(new CustomEvent('model-files', {
    detail: {notDownloaded: models.map(model => model.workspace + ':' + model.id)},
  }));
}

// The model a refused request names, or '' when the answer is anything else.
async function refusedModel(answer) {
  if (!(answer.headers.get('Content-Type') || '').includes('json')) return '';
  const body = await answer.clone().json().catch(() => null);
  return body?.code === 'model_not_ready' ? body.backend || '' : '';
}

// The answer a caller reads when the prepare did not end in a ready model. Every caller
// already shows the `error` of a refused request, so this needs no new path there.
function refusal(message) {
  return new Response(JSON.stringify({error: message}), {status: 409, headers: {'Content-Type': 'application/json'}});
}

function onDisk(bytes) {
  if (!bytes) return t('page.download.none');
  return t('page.download.on_disk', {size: number(bytes / 1e9, {maximumFractionDigits: 1})});
}

class ModelDownload extends LitElement {
  static properties = {
    model: {state: true},
    stage: {state: true},
    position: {state: true},
    error: {state: true},
  };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.models = [];
    this.active = {};
    this.following = '';
    this.position = 0;
    this.pending = null;
    // The prepare the person cancelled. A load that cannot be killed can still finish after
    // the press, and the run must not go then.
    this.cancelledOperation = '';
    // Each read of the model list takes a ticket. A read that answers after a newer one
    // is dropped, or it could undo the newer list and start a prepare nobody needs.
    this.listTicket = 0;
    this.listApplied = 0;
    // A run can end because its engine found the files out of date, such as a pack from
    // another torch. The server then reads the model as missing, so the list is read
    // again whenever a run ends.
    this.wasBusy = document.body.classList.contains('busy');
    this.watcher = new MutationObserver(() => {
      const busy = document.body.classList.contains('busy');
      if (this.wasBusy && !busy) this.refresh();
      else this.pick();
      this.wasBusy = busy;
    });
    this.watcher.observe(document.body, {attributes: true, attributeFilter: ['data-media', 'class']});
    this.refresh();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this.watcher.disconnect();
    clearTimeout(this.timer);
  }

  async refresh() {
    const ticket = ++this.listTicket;
    try {
      const [studio, models] = await Promise.all([readJson('/api/v1/studio'), readJson('/api/v1/models')]);
      if (ticket < this.listApplied) return;
      this.listApplied = ticket;
      this.active = Object.fromEntries(WORKSPACES.map(workspace => [workspace, studio[workspace]?.active]));
      this.models = models.models;
      // The model menu marks each model with a weight or pack file that is not on disk.
      announceAbsent(this.models.filter(model => model.state === 'missing' && (model.missing || []).some(absentFile)));
    } catch (error) {
      // Without the list, gating the run would lock the page; the server still refuses a
      // run on a model that is not ready, and says why.
      console.warn('The model list is unavailable:', error);
      if (ticket < this.listApplied) return;
      this.listApplied = ticket;
      this.models = [];
      // Marks from an older list could be wrong by now, and a missing mark costs nothing.
      announceAbsent([]);
    }
    this.pick();
  }

  // Show the prepare in flight: the one a run waits on, or one another tab or a program
  // started for the model the shown workspace has picked.
  pick() {
    const workspace = document.body.dataset.media || 'image';
    const picked = this.models.find(one => one.workspace === workspace && one.id === this.active[workspace]);
    // A prepare a run waits on keeps the footer: following another would settle that run
    // with the other prepare's outcome.
    if (!this.pending && picked?.operation && this.following !== picked.operation) this.follow(picked.operation);
    const backend = this.pending?.backend || picked?.id;
    this.model = this.stage ? this.models.find(one => one.id === backend) || null : null;
    document.body.toggleAttribute('data-model-preparing', Boolean(this.model));
    this.hidden = !this.model;
  }

  // Send a request that may start a model. A refusal for a model that is not ready yet
  // prepares it and sends the request once more, so a person only presses the run button.
  // A second refusal after a prepare is the server's last word and goes to the caller.
  async post(url, init) {
    const answer = await fetch(url, init);
    const backend = await refusedModel(answer);
    if (!backend) return answer;
    const failure = await this.prepare(backend);
    return failure ? refusal(failure) : fetch(url, init);
  }

  // The image form's single run cannot use `post`: htmx sends it as a form and swaps the
  // answer in, so there is no refusal to read. The form asks this before it sends. A model
  // missing from the list reads ready, and the server's refusal is then the answer.
  unready(backend) {
    const model = this.models.find(one => one.id === backend);
    return Boolean(model && model.state !== 'ready');
  }

  preparing() {
    return Boolean(this.pending);
  }

  // Resolve with '' once the model is prepared, or with the reason it is not. Two requests
  // for the same model share one prepare.
  prepare(backend) {
    if (this.pending?.backend === backend) return this.pending.done;
    // One prepare at a time. The server refuses a model switch while one runs, so a second
    // model here is a race; it waits for nothing and says why.
    if (this.pending) {
      const other = this.models.find(one => one.id === this.pending.backend)?.name || this.pending.backend;
      return Promise.resolve(t('page.download.other', {model: other}));
    }
    let settle;
    const done = new Promise(resolve => { settle = resolve; });
    this.pending = {backend, done, settle};
    this.download(backend);
    return done;
  }

  settle(reason) {
    const pending = this.pending;
    this.pending = null;
    pending?.settle(reason);
  }

  async download(backend) {
    this.error = '';
    this.stage = 'queued';
    this.position = 0;
    this.pick();
    try {
      if (!this.models.some(one => one.id === backend)) await this.refresh();
      const model = this.models.find(one => one.id === backend);
      if (!model) throw new Error(t('page.download.unknown', {model: backend}));
      if (model.operation) {
        this.follow(model.operation);
        return;
      }
      const request = {kind: 'prepare', workspace: model.workspace, backend};
      const answer = await fetch('/api/v1/operations', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request),
      });
      const body = await answer.json();
      if (!answer.ok) throw new Error(refusalText(body.error_code, body.error_values, body.error) || String(answer.status));
      this.follow(body.id);
    } catch (error) {
      this.stage = '';
      this.position = 0;
      this.error = error.message;
      this.pick();
      this.settle(error.message);
    }
  }

  follow(operationId) {
    clearTimeout(this.timer);
    this.following = operationId;
    this.poll();
  }

  async poll() {
    const operationId = this.following;
    let operation;
    try {
      operation = await readOperation(operationId);
      const ticket = ++this.listTicket;
      const models = await readJson('/api/v1/models');
      if (ticket > this.listApplied) {
        this.listApplied = ticket;
        this.models = models.models;
      }
    } catch (error) {
      this.error = error.message;
      this.timer = setTimeout(() => this.poll(), POLL_MS);
      return;
    }
    if (operationId !== this.following) return;
    if (ENDED.includes(operation.status)) {
      this.following = '';
      this.stage = '';
      this.position = 0;
      if (operation.status === 'failed') this.error = refusalText(operation.error_code, operation.error_values, operation.error) || t('page.download.failed');
      const pressed = this.cancelledOperation === operationId;
      this.cancelledOperation = '';
      await this.refresh();
      this.settle(pressed ? ENDED_REASONS.cancelled() : ENDED_REASONS[operation.status]?.(operation) ?? '');
      return;
    }
    this.stage = operation.status === 'queued' ? 'queued' : operation.progress.stage;
    this.position = operation.status === 'queued' ? Number(operation.queue_position) || 0 : 0;
    this.pick();
    this.timer = setTimeout(() => this.poll(), POLL_MS);
  }

  async cancel() {
    if (!this.following) return;
    this.stage = 'stopping';
    this.cancelledOperation = this.following;
    try {
      const answer = await fetch('/api/v1/operations/' + encodeURIComponent(this.following) + '/cancel', {method: 'POST'});
      // 404: the prepare is already gone, and the next poll ends it.
      if (!answer.ok && ![404, 409].includes(answer.status)) throw new Error(String(answer.status));
    } catch (error) {
      this.error = error.message;
    }
  }

  stageLabel() {
    if (this.stage === 'queued') {
      return this.position
        ? t('page.queue.waiting', {position: this.position})
        : t('page.download.queued');
    }
    if (this.stage === 'rewriter') return t('page.download.rewriter');
    if (this.stage === 'stopping') return t('page.run.stopping');
    return t('page.download.engine');
  }

  // The download takes the run footer's place until the run it waits on is sent.
  render() {
    if (!this.model) return html``;
    const stale = outOfDate(this.model);
    return html`<div class="footer download-footer">
      <p class="download-note" role="status">${this.error
        ? html`<span class="download-error">${this.error}</span>`
        : t(stale ? 'page.download.stale_note' : 'page.download.note', {model: this.model.name})}</p>
      <div class="download-actions">
        <div class="download-progress" id="model-download-progress">
          <span class="operation-indicator" aria-hidden="true"></span>
          <span class="download-copy">
            <span class="main">${this.stageLabel()}</span>
            <span class="sub num">${onDisk(this.model.bytes)}</span>
          </span>
        </div>
        <button type="button" class="download-cancel" ?disabled=${this.stage === 'stopping'}
          @click=${() => this.cancel()}>${t('page.download.cancel')}</button>
      </div>
    </div>`;
  }
}

customElements.define('model-download', ModelDownload);
