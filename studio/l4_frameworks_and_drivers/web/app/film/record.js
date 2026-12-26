// What the producer did, told in lines an agent can read. Each line comes from comparing two states, so Undo and drags are told as they ended.
const same = (one, two) => JSON.stringify(one ?? null) === JSON.stringify(two ?? null);
const second = value => `${Number((value || 0).toFixed(2))} s`;
const takeOf = clip => /\/(v\d+)\/[^/]*$/.exec(clip || '')?.[1];

function shotLine(was, now) {
  if (!was) return {act: 'cut', on: now.id, take: takeOf(now.clip), text: `Put in the film at ${second(now.start)}, ${second(now.duration)} long`};
  if (was.clip !== now.clip) return {act: 'pick', on: now.id, take: takeOf(now.clip), text: `The film now plays ${takeOf(now.clip) || now.clip}, ${second(now.duration)} long, from ${second(now.clip_in)} of the clip`};
  if (['join', 'fade_out', 'framing', 'look'].some(name => !same(was[name], now[name]))) return {act: 'finish', on: now.id, take: takeOf(now.clip), text: `Finished with ${JSON.stringify({join: now.join, fade_out: now.fade_out, framing: now.framing, look: now.look})}`};
  if (['duration', 'clip_in', 'speed', 'gain'].every(name => same(was[name], now[name]))) return null;
  return {act: 'cut', on: now.id, take: takeOf(now.clip), text: `Now ${second(now.duration)} long, from ${second(now.clip_in)} of the clip, speed ${now.speed || 1}, volume ${now.gain ?? 1}`};
}
const wordsOf = list => list.map(one => `${second(one.start)} to ${second(one.end)}: ${one.text || one.image}`).join(' / ') || 'none';
const bare = list => list.map(({_key, _row, ...rest}) => rest);

/** The changes between two cuts. A shot that only moved because an earlier one changed is not told on its own. */
export function cutLines(before, after) {
  const was = new Map(before.shots.map(one => [one._key, one])), left = new Set(after.shots.map(one => one._key));
  const lines = after.shots.map(one => shotLine(was.get(one._key), one)).filter(Boolean);
  for (const one of before.shots) if (!left.has(one._key)) lines.push({act: 'cut', on: one.id, text: `Taken out of the film at ${second(one.start)}`});
  const order = cut => cut.shots.map(one => one.id);
  if (!same(order(before), order(after))) lines.push({act: 'order', text: `The film now runs ${order(after).join(', ') || 'empty'}`});
  const titles = (cut, sub) => bare(cut.titles).filter(one => !!one.subtitle === sub);
  for (const [sub, name] of [[false, 'Titles'], [true, 'Subtitles']]) if (!same(titles(before, sub), titles(after, sub))) lines.push({act: name.toLowerCase(), text: `${name} now: ${wordsOf(titles(after, sub))}`});
  if (!same(bare(before.sounds), bare(after.sounds))) lines.push({act: 'sound', text: `Sounds now: ${after.sounds.map(one => `${one.path} at ${second(one.at)}, volume ${one.gain ?? 1}`).join(' / ') || 'none'}`});
  return lines;
}

const JUDGED = {approved: ['approved', 'Approved this take'], revise: ['sent_back', 'This take needs work'], unreviewed: ['cleared', 'Took the review back']};
function versionLines(owner, was) {
  const known = new Map((was?.versions || []).map(one => [one.id, one]));
  return (owner.versions || []).flatMap(now => {
    const old = known.get(now.id), lines = [], review = now.review_status || 'unreviewed';
    if (old && (old.review_status || 'unreviewed') !== review) lines.push({act: JUDGED[review][0], on: owner.id, take: now.id, text: JUDGED[review][1]});
    const done = now.render_status === 'complete' && old?.render_status !== 'complete', mine = now.provenance?.made_in === 'editor';
    if (done && (mine || now.provenance?.imported_from)) lines.push({act: 'made', on: owner.id, take: now.id, text: mine ? `Made a take: ${now.prompt || now.transcript || now.notes || ''}` : 'Brought in a file'});
    return lines;
  });
}
function ownerLines(now, was, shot) {
  const lines = versionLines(now, was);
  if (!was) return [{act: 'added', on: now.id, text: `${shot ? 'New shot' : `New ${now.kind}`}: ${now.purpose || now.label || ''}`}, ...lines];
  const tell = (act, name, text) => { if (!same(was[name], now[name])) lines.push({act, on: now.id, text}); };
  tell('words', 'purpose', `The shot is now: ${now.purpose}`);
  tell('words', 'label', `Now called ${now.label}`);
  tell('words', 'description', `Now described as: ${now.description}`);
  if (Array.isArray(now.dialogue)) tell('line', 'dialogue', `Spoken lines now: ${now.dialogue.map(one => `${one.speaker || 'Someone'} at ${second(one.at)}, "${one.line}"${one.direction ? ` (${one.direction})` : ''}`).join(' / ') || 'none'}`);
  if (!same(was.production_plan?.references, now.production_plan?.references)) lines.push({act: 'cast', on: now.id, text: `In this shot now: ${(now.production_plan?.references || []).join(', ') || 'nobody'}`});
  if ((was.production_plan?.positions || '') !== (now.production_plan?.positions || '')) lines.push({act: 'cast', on: now.id, text: now.production_plan?.positions ? `Where everyone is: ${now.production_plan.positions}` : 'No longer says where everyone is'});
  if (!same(was.production_plan?.looks, now.production_plan?.looks)) lines.push({act: 'cast', on: now.id, text: `Pictures chosen for this shot: ${Object.entries(now.production_plan?.looks || {}).map(([id, list]) => `${id} ${list.map(one => `${one.version}${one.when ? ` at the ${one.when}` : ''}`).join(' and ')}`).join(', ') || 'the usual ones'}`});
  if (!shot && !same(was.selected, now.selected) && now.selected) lines.push({act: 'pick', on: now.id, take: now.selected, text: `Uses ${now.selected} from now on`});
  return lines;
}
/** The changes the producer made to project.json. What the cut already tells is left to `cutLines`. */
export function manifestLines(before, after) {
  const lines = [];
  for (const list of ['shots', 'assets']) for (const now of after[list] || []) lines.push(...ownerLines(now, (before[list] || []).find(one => one.id === now.id), list === 'shots'));
  if (!same(before.title, after.title)) lines.push({act: 'film', text: `The film is now called ${after.title}`});
  if (!same(before.brief, after.brief)) lines.push({act: 'film', text: `The story is now: ${after.brief}`});
  for (const one of after.exports || []) if (!(before.exports || []).some(old => old.path === one.path)) lines.push({act: 'export', text: `Exported ${one.path}`});
  return lines;
}
