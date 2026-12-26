// A story becomes a plan: shots, spoken lines, and the people, places and things in them. Plain rules find these, so they can miss some.
// That is why the plan is shown first, and nothing is laid out before a person has looked at it.
import {$} from './dom.js';
import * as ui from './parts/parts.js';
import {WHERE, crowd, mentions, nameOf} from './panels.js';

const PEOPLE = 'woman|man|girl|boy|child|kid|baby|mother|father|mom|dad|sister|brother|grandmother|grandfather|grandma|grandpa|friend|neighbour|neighbor|baker|chef|cook|doctor|nurse|teacher|student|driver|farmer|fisherman|sailor|singer|dancer|painter|writer|soldier|guard|waiter|waitress|clerk|detective|beekeeper|keeper|courier|postman|robot|king|queen|prince|princess|witch|wizard|knight|monk|astronaut|pilot|stranger|cat|dog|rabbit|fox|bird|bear|horse'.split('|');
const PLACES = 'room|kitchen|bedroom|bathroom|flat|apartment|house|home|garden|street|road|alley|market|shop|bakery|cafe|restaurant|bar|office|school|classroom|library|station|train|hospital|church|temple|park|forest|wood|woods|beach|sea|ocean|lake|river|island|mountain|hill|desert|field|farm|village|city|town|harbour|harbor|lighthouse|castle|bridge|roof|rooftop|balcony|cave|studio|gallery|museum|theatre|theater'.split('|');
const NO_PLACE = 'morning|evening|afternoon|night|dawn|dusk|noon|moment|end|start|beginning|middle|time|front|back|way|hand|hands|arms|air|distance|background|light|dark|rain|snow|wind|silence|camera|face|eyes|other|side|top|bottom|same|sun'.split('|');
const WORN = 'apron|coat|raincoat|jacket|dress|suit|shirt|hat|cap|uniform|sweater|scarf|boots|shoes|gloves|skirt|jeans|robe|helmet|mask|glasses|costume|kimono|silence|voice|whisper|hurry|mood|line|row|circle'.split('|');   // "in a blue apron" is no place
const NO_NAME = 'The|A|An|She|He|It|They|We|I|You|Her|His|Their|Its|My|Our|Then|Now|Later|Next|Suddenly|Outside|Inside|Meanwhile|Finally|When|While|As|After|Before|In|On|At|From|To|And|But|So|One|Two|Three|Close|Wide|Fixed|Slow|Camera|Dawn|Dusk|Night|Day|Morning|Evening|Noon|There|This|That|These|Those|What|Who|Where|Why|How|No|Yes|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Someone|Everyone|Nobody|Nothing|Everything|With|Without|Cut|Shot|Scene|Sound'.split('|');
const SAYS = 'says|said|asks|asked|whispers|whispered|shouts|shouted|answers|answered|replies|replied|mutters|calls|yells';
const HAN = /\p{Script=Han}/u, NAME = "\\p{Lu}[\\p{L}'’-]+", LONG = 5, TAIWAN = 'Taiwanese Mandarin accent (台灣腔國語)';
const title = text => text[0].toUpperCase() + text.slice(1);

/** One line is one shot. A single paragraph is cut at its sentences instead, never inside a quotation. */
export function shotsIn(text) {
  const lines = text.split('\n').map(line => line.trim()).filter(Boolean);
  if (lines.length !== 1) return lines;
  const found = [];
  let open = false, now = '';
  const push = () => { const one = now.trim(); now = ''; if (!one) return; if (found.length && (/^[“"「『]/.test(one) || new RegExp(`^(she|he|they)\\s+(${SAYS})\\b|^[她他]說`, 'i').test(one))) found[found.length - 1] += ` ${one}`; else if (found.length && /^\P{Script=Han}+$/u.test(found.at(-1)) && found.at(-1).split(/\s+/).length < 3) found[found.length - 1] += ` ${one}`; else found.push(one); };   // "Dawn." belongs to what comes after it
  [...lines[0]].forEach((sign, at, all) => {
    now += sign;
    if ('“「『'.includes(sign)) open = true; else if ('”」』'.includes(sign)) open = false; else if (sign === '"') open = !open;
    const ends = '。！？'.includes(sign) || '.!?'.includes(sign) && (!all[at + 1] || /\s/.test(all[at + 1])), shut = '”"」』'.includes(sign) && /[.!?。！？]/.test(all[at - 1] || '') && !open;
    if (!open && (ends && !'”"」』'.includes(all[at + 1] || ' ') || shut)) push();
  });
  push();
  return found;
}
/** What is said in one shot, and by whom when the words tell. */
export function linesIn(text) {
  const found = [];
  for (const match of text.matchAll(/“([^”]+)”|"([^"]+)"|「([^」]+)」|『([^』]+)』/g)) {
    const line = (match[1] || match[2] || match[3] || match[4]).trim(), before = text.slice(0, match.index), after = text.slice(match.index + match[0].length);
    const name = new RegExp(`(${NAME}(?: ${NAME})?)[^.!?]*$`, 'u').exec(before)?.[1], next = new RegExp(`^\\s*(?:(?:${SAYS})\\s+)?(${NAME}(?: ${NAME})?)`, 'u').exec(after)?.[1], han = /([\p{Script=Han}]{1,4}?)(?:小聲|大聲|輕聲)?[說問喊答][：:，,]?\s*$/u.exec(before)?.[1];
    const who = han && !/^[她他它]$/.test(han) ? han : [name, next].map(one => (one || '').split(' ').filter(part => !NO_NAME.includes(part)).join(' ')).find(Boolean);
    if (/[.!?。！？,，]$/.test(line) || /[:：,，]\s*$/.test(before) || new RegExp(`\\b(${SAYS})\\b|[說問喊答]`).test(before.slice(-40) + after.slice(0, 20))) found.push({speaker: who || '', line});   // other quotations are signs and titles
  }
  return found;
}
/** People, places and things the story names. */
export function castIn(shots) {
  const found = new Map(), all = shots.map(text => text.replace(/“[^”]*”|"[^"]*"|「[^」]*」|『[^』]*』/g, ' ')), add = (label, kind) => { const key = label.toLowerCase(); if (!found.has(key)) found.set(key, {label, kind, about: ''}); };
  for (const text of all) for (const match of text.matchAll(new RegExp(`(?<![\\p{L}'’])(${NAME}(?: ${NAME})?)`, 'gu'))) {
    const label = match[1].split(' ').filter(one => !NO_NAME.includes(one)).join(' ').replace(/['’]s$/, ''), first = !text.slice(0, match.index).trim() || /[.!?]\s*$/.test(text.slice(0, match.index));
    if (label.length < 2 || NO_PLACE.includes(label.toLowerCase())) continue;
    const again = all.join(' ').split(label).length > 2, acts = /^\s+(?:\w+ly\s+)?(?:is|has|\w+s)\b/.test(text.slice(match.index + match[0].length));
    if (!first || again || acts) add(label, /\b(in|at|to|near|through|across|from|over)\s+$/i.test(text.slice(0, match.index)) && !acts ? 'setting' : 'character');
  }
  for (const shot of shots) for (const {speaker} of linesIn(shot)) if (speaker) add(speaker, 'character');
  const people = new RegExp(`\\b(?:an?|the|her|his)\\s+((?:\\p{Ll}+\\s+){0,2}?(${PEOPLE.join('|')}))\\b`, 'giu'), places = /\b(?:in|inside|into|at|through|across)\s+(?:an?|the|her|his|their)\s+((?:[\p{Ll}-]+\s+){0,2}?[\p{Ll}-]+)(?=\s*(?:[.,;:!?]|$|\s(?:and|with|at|in|on|to|as|while|where|that|from|by|for|under|after|before|holding|carrying|looking)\b))/giu;
  // A room or a landscape after "a" or "the", whatever words stand between: "an old lighthouse". Not the first half of a longer name, such as "the school bus".
  const spots = new RegExp(`\\b(?:an?|the|her|his|their|\\p{L}+['’]s)\\s+(?:[\\p{L}-]+\\s+){0,2}(${PLACES.join('|')})(?=\\s*(?:[.,;:!?]|$|\\s(?:and|with|at|in|on|to|as|while|where|that|from|by|for|under|after|before|is|was)\\b))`, 'giu');
  // "Ahe wipes the counter, an old cook in an apron": what follows the comma says who Ahe is.
  const also = (text, at) => { const who = [...found.values()].filter(one => one.kind === 'character' && !one.label.startsWith('The ')), named = who.findLast(one => text.slice(0, at).split(/[.!?]\s/).at(-1).includes(one.label)); return /,\s*$/.test(text.slice(0, at)) ? named : null; };
  for (const text of all) {
    for (const {0: whole, 1: phrase, 2: noun, index} of text.matchAll(people)) { const same = /^an?\s/i.test(whole) && also(text, index); if (same) { same.about ||= title(phrase); continue; } const key = `the ${noun}`.toLowerCase(); if (!found.has(key)) found.set(key, {label: `The ${noun}`, kind: 'character', about: phrase === noun ? '' : title(phrase)}); }
    for (const [, phrase] of text.matchAll(places)) { const noun = phrase.split(' ').at(-1); if (!NO_PLACE.includes(noun) && !WORN.includes(noun) && !PEOPLE.includes(noun) && !found.has(`the ${noun}`)) found.set(`the ${noun}`, {label: `The ${noun}`, kind: 'setting', about: phrase === noun ? '' : title(phrase)}); }
  }
  // A thing that comes back in another shot has to look the same there. Rooms and landscapes are places even when nobody is said to be in them.
  const heads = all.map(text => new Set([...text.toLowerCase().matchAll(/\b(?:an?|the|her|his|their|\p{L}+['’]s)\s+(?:[\p{L}-]+\s+){0,2}?([\p{L}-]{3,})(?=\s*(?:[.,;:!?]|$|\s\p{L}+(?:s|ed)?\b))/gu)].flatMap(match => match[0].split(/\s+/).slice(1)).concat([...text.toLowerCase().matchAll(spots)].map(match => match[1]))));
  for (const noun of new Set(heads.flatMap(one => [...one]))) {
    const place = PLACES.includes(noun), many = all.filter(text => new RegExp(`\\b${noun}\\b`, 'i').test(text)).length, plain = all.some(text => new RegExp(`\\bthe ${noun}\\b`, 'i').test(text));
    if (all.every(text => !new RegExp(`\\b${noun}\\b(?! (?:of|${PLACES.join('|')})\\b)`, 'i').test(text))) continue;   // the train of "train station", the roof of the shop
    if (!(place || many > 1 && plain) || NO_PLACE.includes(noun) || PEOPLE.includes(noun) || [...found.keys()].some(key => key.split(' ').at(-1) === noun)) continue;
    const phrase = all.map(text => new RegExp(`\\ban?\\s+((?:\\p{Ll}+\\s+){1,2}${noun})\\b`, 'iu').exec(text)?.[1]).find(Boolean);
    found.set(`the ${noun}`, {label: `The ${noun}`, kind: place ? 'setting' : 'prop', about: phrase ? title(phrase) : ''});
  }
  return [...found.values()];
}
const lasting = lines => Math.min(10, Math.max(LONG, Math.ceil(1.5 + lines.reduce((sum, {line}) => sum + (HAN.test(line) ? line.length / 4 : line.split(/\s+/).length / 2.4), 0))));

const {stack, line, label, note} = ui;
const EXAMPLE = 'Mina opens the shutters of an old lighthouse.\nShe climbs the stairs with a lamp. "Hold on, I am coming."\nThe beam sweeps over a small boat.';
const asked = (name, control) => stack({gap: 'close', inside: [label(name), control]});
/** Where a story is written, the same on every screen. */
export const storyField = ({id, value = '', rows = 7, types}) => stack({gap: 'close', inside: [label('Story'), ui.field({id, label: 'Story', lines: 'many', rows, hint: EXAMPLE, value, types}), note('One line for each shot. Put spoken words in quotation marks.')]});

const SHAPES = [['[1024,576]', 'Wide 16:9'], ['[576,1024]', 'Tall 9:16'], ['[768,768]', 'Square 1:1']];
const draft = {title: '', shape: SHAPES[0][0], story: ''};   // a window closed by mistake loses nothing
/** Asks for a new film. `make` gets {title, size, story} and makes the folder. The window stays when no folder was chosen. */
export function askFilm(make) {
  const go = async story => { await make({title: draft.title.trim() || 'Untitled film', size: JSON.parse(draft.shape), story}); Object.assign(draft, {title: '', story: ''}); node.close(); };
  const plan = ui.button({id: 'new-go', label: 'Plan the film', kind: 'make', off: !draft.story.trim(), does: () => go(draft.story)});
  const node = ui.sheet({id: 'new', title: 'New film', note: 'Write it down, and it becomes a plan of shots, people and places. Nothing is made before you say so.', inside: [
    ui.columns({inside: [asked('Name', ui.field({id: 'new-title', label: 'Name of the film', hint: 'Untitled film', value: draft.title, types: text => { draft.title = text; }})),
      asked('Shape', ui.segments({id: 'new-shape', label: 'Shape', value: draft.shape, options: SHAPES, does: shape => { draft.shape = shape; }}))]}),
    storyField({id: 'new-script', value: draft.story, types(text) { draft.story = text; plan.disabled = !text.trim(); }})],
    actions: {inside: [ui.button({id: 'new-empty', label: 'Start without a story', does: () => go('')})], end: [note('Next, you choose where to keep it.'), plan]}});
  node.onclose = () => node.remove();
  document.body.append(node); node.showModal(); node.querySelector('#new-title').focus();
}

const KINDS = [['character', 'Person'], ['setting', 'Place'], ['prop', 'Thing']], MARK = {character: 'person', setting: 'place', prop: 'thing'}, LOOKS = {character: 'Age, hair, clothes', setting: 'What is there, and the light', prop: 'Shape, colour, material'};
/** Shows the plan. `lay` gets {shots: [{text, long, lines, cast}], cast} when the person agrees; `back` gets the words when they do not. */
export function planStory(text, known, {lay, back}) {
  const more = !text.trim(), shots = more ? [{text: ''}] : shotsIn(text).map(one => ({text: one}));
  const cast = castIn(shots.map(one => one.text)).filter(one => !known.some(asset => nameOf(asset).toLowerCase() === one.label.toLowerCase()));
  const all = () => [...known.map(asset => ({asset, label: nameOf(asset), kind: asset.kind})), ...cast.filter(one => one.label.trim())], named = (words, one) => mentions(words, {label: one.label, id: one.label});
  /** Who is in each shot. "She" is the person before her, and a scene stays where it is until the words name another place. */
  const read = () => {
    let place = null, person = null;
    return shots.map(shot => {
      const lines = linesIn(shot.text), inside = all().filter(one => named(shot.text, one) || lines.some(line => line.speaker === one.label)), here = inside.find(one => one.kind === 'setting'), where = one => { const at = shot.text.toLowerCase().indexOf(one.label.toLowerCase().split(' ').at(-1)); return at < 0 ? Infinity : at; }, who = inside.filter(one => one.kind === 'character').sort((one, two) => where(one) - where(two));
      for (const line of lines) line.speaker ||= (who.at(-1) || person)?.label || '';
      if (!who.length && person && /\b(she|he|her|his|him|they)\b|[她他]/i.test(shot.text)) inside.push(person);
      place = here || place; person = who[0] || person;   // "she" is the one the shot before began with
      if (place && !here) inside.push(place);
      return {text: shot.text, positions: shot.positions || '', lines: lines.map(one => ({...one, direction: HAN.test(one.line) ? TAIWAN : ''})), long: lasting(lines), cast: inside};
    });
  };
  const draw = () => {
    const seen = read(), long = seen.reduce((sum, one) => sum + one.long, 0);
    const small = (icon, name, does) => ui.iconButton({icon, label: name, size: 'small', does() { does(); draw(); }});
    const inIt = one => [...one.cast.map(who => ({icon: MARK[who.kind], name: who.label, says: 'Is in this shot.'})), ...one.lines.map(({speaker}) => ({icon: 'voice', name: speaker || '?', says: speaker ? 'Says the words in quotation marks.' : 'Nobody is named for the words in quotation marks.'}))];
    const oneShot = (shot, at) => ui.item({data: {shot: at}, mark: String(at + 1), inside: [ui.field({label: `Shot ${at + 1}`, lines: 'many', rows: 1, hint: 'What we see', value: shot.text, does(words) { shot.text = words.trim(); if (!shot.text) shots.splice(at, 1); draw(); }}), shot.positions || crowd(seen[at].cast) ? ui.field({label: `Where everyone is in shot ${at + 1}`, lines: 'many', rows: 1, hint: WHERE, value: shot.positions || '', does(words) { shot.positions = words.trim(); }}) : null, inIt(seen[at]).length ? ui.facts({list: inIt(seen[at])}) : null],
      end: [at ? small('close-gap', `Join shot ${at + 1} with the one above`, () => { shots[at - 1].text += ` ${shot.text}`; shots.splice(at, 1); }) : null, small('x', `Remove shot ${at + 1}`, () => shots.splice(at, 1))]});
    const oneName = (one, at) => ui.item({data: {person: at}, mark: ui.face({kind: MARK[one.kind]}), inside: [
      line({inside: [ui.field({label: 'Name', hint: 'Name', value: one.label, does(name) { one.label = name.trim(); draw(); }}), ui.choice({label: `What ${one.label || 'this'} is`, value: one.kind, options: KINDS, does(kind) { one.kind = kind; draw(); }})]}),
      ui.field({label: `What ${one.label || 'this one'} looks like`, lines: 'many', rows: 1, hint: LOOKS[one.kind], value: one.about, does(about) { one.about = about.trim(); }})],
      end: small('x', `Remove ${one.label || 'this one'}`, () => cast.splice(at, 1))});
    const list = (name, about, add, items) => stack({gap: 'normal', inside: [line({inside: [ui.heading(name)], end: add}), note(about), ...items]});
    const adds = (name, all, one, where) => ui.button({label: name, icon: 'plus', size: 'small', does() { all.push(one); draw(); [...sheet.querySelectorAll(where)].at(-1).focus(); }});
    const fresh = ui.sheet({title: more ? 'What happens next?' : 'Your plan', note: 'Change anything that is wrong. Nothing is made yet.', size: 'large', inside: [ui.columns({inside: [
      list('Shots', 'They play in this order.', adds('Add a shot', shots, {text: ''}, '[data-shot] textarea'), shots.map(oneShot)),
      list('Who and where', known.length ? `${known.map(nameOf).join(', ')}: already in this film` : 'Each gets one picture, to look the same in every shot.', adds('Add someone or something', cast, {label: '', kind: 'character', about: ''}, '[data-person] input'), cast.map(oneName))]})],
      actions: {inside: [ui.button({id: 'plan-back', label: more ? 'Cancel' : 'Back to the story', does: () => sheet.close()})], end: [note(`${shots.length} ${shots.length === 1 ? 'shot' : 'shots'}, about ${long} s`), ui.button({id: 'plan-go', label: 'Use this plan', kind: 'make', off: !shots.some(one => one.text), async does() { const made = {shots: read().filter(one => one.text), cast: cast.filter(one => one.label.trim())}; agreed = true; sheet.close(); await lay(made); }})]}});
    if (!sheet) { sheet = fresh; sheet.id = 'plan'; document.body.append(sheet); return; }
    const top = sheet.querySelector('.ui-body').scrollTop;
    sheet.replaceChildren(...fresh.children);
    sheet.querySelector('.ui-body').scrollTop = top;
  };
  let sheet = null;
  let agreed = false;
  draw();
  sheet.onclose = () => { sheet.remove(); if (!agreed) back(shots.map(one => one.text).join('\n')); };
  sheet.onkeydown = event => event.stopPropagation();   // the keys of the editor rest while the plan is open
  sheet.showModal(); (more ? sheet.querySelector('textarea') : $('plan-go')).focus();
}
