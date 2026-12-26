// The other one who works in this folder. The agent writes activity/agent.jsonl and the progress of each job; this page writes activity/editor.jsonl.
const MINE = 'activity/editor.jsonl', THEIRS = 'activity/agent.jsonl';
const QUIET = 45_000, FORGOTTEN = 15 * 60_000, HERE = 3 * 60_000;   // no news of a job, and a sentence nobody closed
const lock = (name, work) => navigator.locks ? navigator.locks.request(name, work) : work();
const read = text => (text || '').split('\n').flatMap(line => { try { return line.trim() ? [JSON.parse(line)] : []; } catch { return []; } });   // the last line can be half written
const age = line => Date.now() - Date.parse(line.at);
const STATE = {sending: 'Sending it to the server', queued: 'In line', running: 'The agent is making this', saving: 'Saving it'};

export class Partner {
  constructor(project) { Object.assign(this, {project, mine: [], theirs: [], jobs: new Map(), stamp: '', drawn: ''}); }
  async open() { this.mine = read(await this.project.folder.text(MINE)); await this.look(); }

  // ---- Telling the agent ---------------------------------------------------------------------------------
  async say(lines) {
    if (!lines.length) return;
    const fresh = lines.map(line => ({at: new Date().toISOString(), ...line}));
    this.mine = this.mine.concat(fresh);   // it shows at once, the disk follows
    try { await lock(`editor-activity-${this.project.manifest.id}`, () => this.keep(fresh)); }
    catch (error) { this.mine = this.mine.filter(line => !fresh.includes(line)); this.project.tell('partner'); throw error; }
  }
  async keep(fresh) {
    const before = await this.project.folder.text(MINE) || '', whole = before && !before.endsWith('\n') ? `${before}\n` : before;
    await this.project.folder.write(MINE, whole + fresh.map(line => `${JSON.stringify(line)}\n`).join(''));
  }
  async note(text, about = {}) { await this.say([{act: 'note', id: crypto.getRandomValues(new Uint32Array(1))[0].toString(36), text, ...about}]); this.project.tell('partner'); }
  async withdraw(id) { await this.say([{act: 'withdraw', note: id}]); this.project.tell('partner'); }
  /** Every note, newest first, each with what the agent answered. */
  notes() {
    const gone = new Set(this.mine.filter(line => line.act === 'withdraw').map(line => line.note));
    return this.mine.filter(line => line.act === 'note' && !gone.has(line.id)).map(note => ({...note, answer: this.theirs.find(line => line.act === 'answer' && line.note === note.id)})).reverse();
  }
  get open_notes() { const gone = new Set([...this.mine.filter(line => line.act === 'withdraw'), ...this.theirs.filter(line => line.act === 'answer')].map(line => line.note)); return this.mine.filter(line => line.act === 'note' && !gone.has(line.id)); }

  // ---- What the agent does now ---------------------------------------------------------------------------
  async look() {
    const file = await this.project.folder.file(THEIRS), stamp = file ? `${file.lastModified}:${file.size}` : '';
    if (stamp !== this.stamp) { this.theirs = read(await file?.text()); this.stamp = stamp; }
    await this.lookAtJobs();
    const now = JSON.stringify([stamp, [...this.jobs.values()], this.now()?.at]);
    if (now === this.drawn) return;
    this.drawn = now;
    this.project.tell('partner');
  }
  async lookAtJobs() {
    const jobs = new Map();
    for (const {owner, version, list} of this.project.takes()) {
      const {request, made_in} = version.provenance || {};
      if (version.render_status !== 'rendering' || made_in === 'editor') continue;
      let told = null;
      try { told = JSON.parse(await this.project.folder.text(request.replace(/request\.json$/, 'progress.json'))); } catch { /* not written yet, or half written */ }
      const quiet = !told || age(told) > QUIET;
      jobs.set(owner.id, {outside: true, quiet, state: 'working', list, owner: owner.id, version: version.id, text: version.prompt || version.notes || '', doing: quiet ? 'No news from the agent' : told.queue_position ? `In line, number ${told.queue_position}` : STATE[told.state] || STATE.running, progress: !quiet && told.total ? {step: told.step, total: told.total} : null});
    }
    this.jobs = jobs;
  }
  /** The sentence the agent left about what it does, until it says it is done or falls silent. */
  now() {
    const line = this.theirs.findLast(one => ['doing', 'done'].includes(one.act));
    return line?.act === 'doing' && age(line) < FORGOTTEN ? line : null;
  }
  /** Somebody works in this folder now: the agent said what it does, or read our notes, a short while ago. */
  get here() { return !!this.now() || [...this.jobs.values()].some(job => !job.quiet) || this.theirs.some(one => age(one) < HERE); }
  get known() { return this.theirs.length > 0 || this.jobs.size > 0; }
}
