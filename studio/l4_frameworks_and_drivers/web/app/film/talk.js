// The producer and the agent: one list of notes, copied to the agent in one go, and what the agent did with them.
import {$, el, toast} from './dom.js';
import * as ui from './parts/parts.js';
import {named} from './desk.js';
import {frameOf, takeName} from './panels.js';

const LATEST = 40, GROUPS = 12;
const {stack, line, heading, note, label} = ui;
let app, draft = '', whole = false;   // `whole`: the note is about the whole film
export const talk = given => { app = given; app.side = ''; app.notes = {get open() { return app.side === 'notes' || !!app.watching && !app.side; }, pane, show, follow}; };
const nameOf = id => { const {project} = app, shot = project.shot(id); return shot ? named(shot) : project.asset(id)?.label || id || ''; };
const clockOf = at => new Date(at).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});

/** One line of the agent's record in plain words, or null when it says nothing to a person. */
function told(line) {
  const name = nameOf(line.on), take = line.take && takeName(line.take);
  if (line.act === 'made') return line.on ? `New take of ${name}` : 'Made a file';
  if (line.act === 'failed') return line.on ? `A take of ${name} did not work` : 'A job did not work';
  if (line.act === 'use') return `Put ${take} of ${name} in the film`;
  if (line.act === 'caught_up') return 'Read what you changed';
  return null;
}
/** The record, newest first. The same thing done several times in a row is one entry with a count. */
function grouped(lines) {
  const groups = [];
  for (const one of lines) {
    const what = told(one), last = groups.at(-1);
    if (what && last?.what === what) { last.times.push(one.at); continue; }
    groups.push({what, text: one.text, times: [one.at]});
  }
  return groups.slice(0, GROUPS);
}
const spanOf = ({times}) => { const from = clockOf(times.at(-1)), to = clockOf(times[0]); return from === to ? to : `${from} to ${to}`; };
const entry = group => stack({gap: 'close', inside: [label(`${spanOf(group)}${group.times.length > 1 ? `, ${group.times.length} times` : ''}`), group.what ? ui.say(group.what) : null, group.text && group.times.length === 1 ? el('p', {className: 'ui-note pickable', translate: false}, group.text) : null]});

export function drawAgent() {
  const {partner} = app.project, now = partner.now(), jobs = [...partner.jobs.values()], live = now || jobs.some(job => !job.quiet), face = $('agent'), words = now?.text || (jobs.length ? `Making ${app.project.shot(jobs[0].owner) ? placeOf({on: jobs[0].owner}).toLowerCase() : nameOf(jobs[0].owner)}` : '');
  if (live) face.dataset.live = ''; else delete face.dataset.live;
  $('agent-now').textContent = words; $('agent-now').title = words; $('agent-now').hidden = !words;
  const waiting = partner.open_notes.length;
  if (waiting) face.dataset.count = waiting; else delete face.dataset.count;
  face.setAttribute('aria-label', waiting ? `Notes for your agent, ${waiting} open` : 'Notes for your agent');
  face.setAttribute('aria-pressed', String(app.notes.open));
}
export const stepsOf = job => job.progress ? `${job.doing}, step ${job.progress.step} of ${job.progress.total}` : job.doing;

// ---- The notes ---------------------------------------------------------------------------------------------------
/** The list takes the place of the box, so the film stays in sight and in reach while you write. */
function show(want = !app.notes.open) { app.side = want ? 'notes' : ''; if (want) whole = false; app.notesMoved(want); }
const minutes = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
const shotsNow = () => app.project.edit.shots;
/** Which shot, take and moment, in the words of the page. */
function placeOf(about) {
  if (!about?.on) return 'The whole film';
  const {project} = app, shot = project.shot(about.on);
  if (!shot) return ui.named(project.asset(about.on)?.label || about.on);
  const at = shotsNow().findIndex(one => one.id === shot.id) + 1, take = about.take && takeName(about.take).toLowerCase(), second = about.film_second ?? about.clip_second;
  return at ? [`Shot ${at}`, take, second === undefined ? '' : minutes(second)].filter(Boolean).join(', ') : ui.named(named(shot));
}
const tenth = seconds => Math.round(seconds * 100) / 100;
/** Everything an agent needs to start, also one that has never seen this film or an older skill. */
export function briefOf(project, notes) {
  const lines = notes.map((one, at) => {
    const shot = project.shot(one.on), asset = project.asset(one.on), version = (shot || asset)?.versions?.find(take => take.id === one.take), file = version?.video || version?.image || version?.audio, number = shot && project.edit.shots.findIndex(part => part.id === shot.id) + 1;
    const what = shot ? `${number ? `Shot ${number}` : 'A shot that is not in the film'} (${shot.id})` : asset ? `${asset.label || asset.id} (${asset.id})` : 'The whole film';
    const when = [one.clip_second !== undefined && `${tenth(one.clip_second)} s into the clip`, one.film_second !== undefined && `${tenth(one.film_second)} s into the film`].filter(Boolean).join(', ');
    return [`${at + 1}. ${[what, one.take && `take ${one.take}`, when].filter(Boolean).join(', ')} [note ${one.id}]`, file && `   File: ${file}`, `   ${one.text.replace(/\n/g, '\n   ')}`].filter(Boolean).join('\n');
  });
  return `Please work through my notes on the film "${project.manifest.title || project.manifest.id}".
Folder: ${project.folder.name}
It holds project.json. If you do not know where it is, look in ~/open-imagine-productions first, then ask me.
Use the studio-video skill.

${lines.join('\n\n')}

Each note asks for work on that shot or thing only. Add new takes. Do not change which take the film plays, unless the note asks for it.
When a note is done, tick it off, so that I see it in the film editor:
- If the skill has scripts/live.py: python3 <skill>/scripts/live.py <folder>/project.json answer <note id> "what changed" --take <take id>
- If it does not: add one line to activity/agent.jsonl in the folder, and keep the lines that are there:
  {"at": "<time now, ISO 8601>", "act": "answer", "note": "<note id>", "on": "<shot id>", "take": "<take id>", "text": "what changed"}
`;
}
/** The name of the moment moves with the picture, without drawing the list again. */
function follow() {
  const face = app.notes.open && $('box').querySelector('.ui-segments [data-id=this]'), place = face && app.inHand(), said = place && placeOf(place);
  if (typeof said === 'string' && face.dataset.said !== said) { face.dataset.said = said; face.textContent = said; }
}
const QUICK = ['Slower', 'Wrong side', 'Wrong face'];
/** What the agent made for a note, beside what the film plays. The film changes only when you say so. */
function offer(one) {
  const shot = app.project.shot(one.on), take = shot?.versions?.find(version => version.id === one.answer.take && version.video), segment = shotsNow().find(part => part.id === one.on);
  if (!take || !segment) return null;
  if (app.project.versionOf(segment)?.id === take.id) return label('In the film now');
  return line({inside: [ui.button({label: 'Compare', size: 'small', does: () => app.compare([{key: segment._key, take}], 'The new take')}), ui.button({label: 'Use the new take', size: 'small', does: () => app.useTake(segment, take)})]});
}
function pane() {
  const {partner} = app.project, here = app.inHand(), about = () => whole ? {} : app.inHand() || {}, redraw = () => app.notesMoved();
  const add = async () => {
    const text = draft.trim(), place = about();
    if (!text) return;
    draft = ''; document.activeElement?.blur();
    const saved = partner.note(text, place);
    redraw(); $('box').querySelector('textarea')?.focus({preventScroll: true});
    await saved;
  };
  const words = ui.field({label: 'Your note', lines: 'many', rows: 3, hint: 'Slower, and she does not smile', value: draft, sends: add, types(text) { draft = text; go.disabled = !text.trim(); }});
  const go = ui.button({label: 'Add the note', note: {text: partner.here ? 'Your agent reads it in a moment.' : 'Saved in the film’s folder. It does not start the agent.', usual: 'Keys: ⌘ and Return'}, off: !draft.trim(), does: add});
  const quick = name => ui.button({label: name, size: 'small', does() { draft = draft.trim() ? `${draft.trim()} ${name}.` : `${name}. `; redraw(); const box = $('box').querySelector('textarea'); box?.focus({preventScroll: true}); box?.setSelectionRange(draft.length, draft.length); }});
  const scope = here && ui.segments({label: 'What the note is about', value: whole ? 'film' : 'this', options: [['this', placeOf(here)], ['film', 'The whole film']], does(id) { whole = id === 'film'; }});
  words.onfocus = () => { app.holdStill(); follow(); };   // a note is about one moment, so the picture stops there
  const all = partner.notes(), open = all.filter(one => !one.answer), done = all.filter(one => one.answer).slice(0, GROUPS);
  const row = one => stack({gap: 'close', data: {note: one.answer ? 'answered' : 'open'}, inside: [
    line({inside: [one.on ? ui.button({label: placeOf(one), size: 'small', note: {name: 'Go there', text: 'Shows the take and the moment this note is about.'}, does: () => app.goTo(one)}) : label(placeOf(one))], end: one.answer ? [] : ui.iconButton({icon: 'x', label: 'Remove this note', size: 'small', async does() { const saved = partner.withdraw(one.id); redraw(); await saved; }})}),
    el('p', {className: 'ui-words pickable', translate: false}, one.text),
    one.answer ? el('p', {className: 'ui-note pickable', translate: false}, one.answer.text) : null, one.answer ? offer(one) : null]});
  /** The picture the note is about, so a list of notes reads without playing the film. */
  const seen = one => { const take = app.project.shot(one.on)?.versions?.find(version => version.id === one.take); return take?.video ? el('div', {className: 'ui-line', data: {seen: ''}}, el('span', {data: {still: ''}}, frameOf(take.video, one.clip_second || 0)), row(one)) : row(one); };
  const copyAll = async () => { await navigator.clipboard.writeText(briefOf(app.project, [...open].reverse())); toast('Copied. Paste it to your agent to start it.'); };
  const jobs = [...partner.jobs.values()], past = grouped(partner.theirs.filter(one => !['doing', 'answer'].includes(one.act)).slice(-LATEST).reverse());
  return ui.pane({title: 'Notes for your agent', note: partner.here ? 'Your agent is here. It reads each note when you add it.' : 'Write what should change. At the end, copy all notes and paste them to your agent, such as Claude Code. Nothing starts before that.', ...!app.watching && {close: () => show(false)}, inside: [
    ...jobs.map(job => stack({gap: 'close', inside: [label(nameOf(job.owner)), ui.progress({text: stepsOf(job), share: job.progress ? job.progress.step / job.progress.total : undefined})]})),
    stack({gap: 'normal', inside: [words, scope, line({inside: app.watching ? QUICK.map(quick) : [], end: go})]}),
    open.length ? stack({inside: open.map(seen)}) : null,
    done.length ? stack({inside: [heading('Done by the agent'), ...done.map(seen)]}) : null,
    past.length ? stack({inside: [heading('What the agent did'), ...past.map(entry)]}) : null].filter(Boolean),
  actions: {inside: [], end: ui.button({id: 'copy-notes', label: open.length > 1 ? `Copy ${open.length} notes for the agent` : 'Copy the note for the agent', ...!partner.here && {kind: 'main'}, icon: 'text', off: !open.length, does: copyAll})}});
}
