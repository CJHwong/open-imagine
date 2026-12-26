// Help, for someone who has made nothing yet: things to press first, short answers after, long lists last.
import {$, KIND_ICON, el, icon, state} from './base.js';
import {ACTIONS, modeOf} from './models.js';
import {EXAMPLES} from './examples/list.js';

const HELP = {
  picture: 'Name the subject, the place and the light. Put words that must appear in the picture in quotes.', clip: 'Describe what happens, in order, and what the camera does.', voice: 'Write the words to say. Describe the speaker in Settings beside the box.', song: 'Name the genre, instruments and mood. Put the words to sing in the second field.',
  change: 'Say only what must change. Mark an area to show the model where. The rest can still shift a little.', move: 'The picture becomes the first frame. Say what moves.', talk: 'Write a line and the person in the picture says it.', variation: 'Makes a new picture that starts from this one.', speak: 'The person in the picture speaks your recording.', extend: 'Adds new seconds to the end of a clip.', 'change-clip': 'Changes the whole clip and keeps its movement. Some models offer ready-made effects.', redo: 'Films one part again. The rest of the clip stays as it is.', trim: 'Keeps the part between the two handles.', soundtrack: 'Adds sound that fits a clip.', join: 'Puts clips one after another, in the order you picked them.', clone: 'The same voice says something new.', 'fix-voice': 'Replaces words, removes noise or changes the delivery.', cover: 'Keeps the tune and plays it in another style.', film: 'Uses a clip or a sound to guide a new clip.',
};
const MAC = /Mac|iPhone|iPad/.test(navigator.platform), CMD = MAC ? '⌘' : 'Ctrl', SHIFT = MAC ? '⇧' : 'Shift', ALL = matchMedia('(hover: none)').matches ? 'Hold it' : 'Right click';
/** By the moment you need them. Each entry: what it does, then one or two ways to do it, each a row of keys. */
const KEYS = [
  ['While you write', [['Make', ['Enter']], ['New line', [SHIFT, 'Enter']], ['Next coloured part of a template', ['Tab']], ['Go to the box', ['/']]]],
  ['In the gallery', [['Move around', ['←', '↑', '↓', '→']], ['Search the gallery', [CMD, 'F']], ['Select several', [CMD, 'Click'], [SHIFT, 'Click']], ['Everything you can do with a thing', [ALL]], ['Remove the thing you are on', ['Delete']]]],
  ['While something is open', [['Play or pause', ['Space']], ['One frame back or on', [','], ['.']], ['Close what is open', ['Esc']]]],
];
const keys = () => el('div', {className: 'keys'}, ...KEYS.map(([when, all]) => el('section', {}, el('h4', {textContent: when}), ...all.map(([does, ...ways]) => el('div', {}, el('span', {textContent: does}), el('span', {className: 'caps'}, ...ways.flatMap((way, at) => [at ? el('small', {textContent: 'or'}) : null, ...way.map(key => el('kbd', {textContent: key}))])))))));
const FIRST = [['cat.jpg', 'Make a picture'], ['boat.mp4', 'Make a clip'], ['voice.m4a', 'Make a voice'], ['song.m4a', 'Make a song']];
/** What to try on something you have: the job, what it needs, and what it is called when it stands alone. */
const NEXT = [['change', 'picture', 'Change a picture', 'For example: make it night.'], ['move', 'picture', 'Make a picture move', 'It becomes the first frame of a clip.'], ['talk', 'picture', 'Make a person talk', 'Write a line and the person in the picture says it.'], ['extend', 'clip', 'Make a clip longer', 'Say what happens next.'], ['clone', 'voice', 'Use a voice again', 'The same voice says something new.'], ['cover', 'song', 'Change the style of a song', 'The tune stays, the sound changes.']];
const NEEDS = {picture: 'Make a picture first', clip: 'Make a clip first', voice: 'Make a voice first', song: 'Make a song first'};

const tell = (name, detail) => document.dispatchEvent(new CustomEvent(name, {detail}));
const able = action => action.modes ? state.models.filter(model => model.kind === action.kind && modeOf(model, action)).map(model => model.name) : null;
const text = said => el('p', {textContent: said});
const list = pairs => el('dl', {}, ...pairs.flatMap(([name, said, more, own]) => [el('dt', {textContent: name, translate: !own}), el('dd', {}, el('span', {textContent: said}), more ? el('small', {textContent: more}) : null)]));

function first([file, label], leave) {
  const one = EXAMPLES.find(example => example.file === file), {kind} = one.recipe;
  const face = one.bars ? el('i', {className: 'bars'}, ...one.bars.map(high => { const bar = el('i'); bar.style.height = `${high}%`; return bar; })) : el('img', {src: `examples/${one.still || one.file}`, alt: ''});
  return el('button', {type: 'button', data: {kind}, onclick: () => leave(() => tell('start', one.recipe))}, el('span', {className: 'scene'}, face), el('b', {}, icon(KIND_ICON[kind]), el('span', {textContent: label})), el('span', {textContent: one.says}));
}
function next([id, kind, label, said], leave) {
  const action = ACTIONS.find(one => one.id === id), item = state.items.find(one => one.kind === kind && !one.sheet);
  if (able(action)?.length === 0) return null;   // no model here can do it
  return el('button', {type: 'button', disabled: !item, data: {kind: action.kind}, onclick: () => leave(() => tell('try', {item, id}))}, icon(action.icon), el('b', {textContent: label}), el('span', {textContent: item ? said : NEEDS[kind]}));
}
const answer = (question, ...parts) => el('details', {name: 'guide'}, el('summary', {}, el('span', {textContent: question}), icon('caret')), el('div', {}, ...parts));
/** `leave` closes the window and then acts, so the focus lands where the act puts it; `go` opens another part of it. */
export function guide(leave, go) {
  const kinds = ACTIONS.filter(action => ['picture', 'clip', 'voice', 'song'].includes(action.id));
  return [el('div', {id: 'help'},
    el('h3', {textContent: 'Try one now'}), text('Press one and its words go in the box. Then press Make.'), el('div', {className: 'first'}, ...FIRST.map(one => first(one, leave))),
    el('h3', {textContent: 'Keep going with what you made'}), text('Press one to try it on your newest work. The original stays as it is.'), el('div', {className: 'next'}, ...NEXT.map(one => next(one, leave))),
    el('h3', {textContent: 'Questions'}), el('div', {className: 'answers'},
      answer('How do I describe what I want?', list(kinds.map(action => [action.label, HELP[action.id]])), text('A short sentence is enough to start. Add detail turns it into a full description.')),
      answer('How long does it take?', text('The time stands beside Make before you start. The first job with a model takes longer, because the model has to load.'), text('You can go on working. The result appears at the top of the gallery.')),
      answer('It did not come out right. What now?', text('Make it again: every try is different. Or ask for several results at once and keep the best.'), text('If something is missing, name it. If only one part is wrong, open the picture and change that part.')),
      answer('Can I change only one part of a picture?', text('Yes. Open the picture, press Mark an area and paint over the part. Then say what should be there.'), text('The rest can still shift a little.')),
      answer('Where are my works kept?', text('In this browser, on this device. Another browser does not show them, and clearing the data of this browser removes them.'), el('button', {type: 'button', className: 'plain', textContent: 'Save a copy of everything', onclick: () => go('browser')})),
      answer('What else can I do?', list(ACTIONS.flatMap(action => { const who = able(action); return who && !who.length ? [] : [[action.label, HELP[action.id] || action.hint, who && `With ${who.join(', ')}`]]; }))),
      answer('Which models are there?', list(state.models.map(model => [model.name, model.can.description, '', true]))),
      matchMedia('(hover: none)').matches ? null : answer('Which keys can I use?', keys())),
    el('p', {className: 'build'}, el('a', {href: '/api/docs', target: '_blank', rel: 'noreferrer', textContent: 'Open the API documentation'})))];
}
