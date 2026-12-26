// The film screen, built only from the parts, to press and to talk about. Nothing here makes or saves anything.
import './icons.js';
import {el} from '../dom.js';
import * as ui from './parts.js';
import {inspect} from './check.js';
import {SHOT, PERSON} from './ways.js';
const {stack, line, heading, say, note, label} = ui, pic = name => `film/parts/sample/${name}.webp`;
const PIECES = [{id: 'one', name: 'Shot 1', src: 'sh01_v001', from: 0, long: .34}, {id: 'a', name: 'Shot 2', src: 'sh02_v001', from: .34, long: .22}, {id: 'piece', name: 'Shot 2, piece', src: 'sh02_v002', from: .56, long: .1}, {id: 'c', name: 'Shot 2', src: 'sh02_v001', from: .66, long: .34}];
const PEOPLE = [{id: 'lena', name: 'Lena', src: 'calm'}, {id: 'stop', name: 'The bus stop', src: 'stop'}, {id: 'bus', name: 'The bus', src: 'bus'}];
const now = {kind: 'shot', id: 'a', way: 'new'};
const go = more => { Object.assign(now, more); draw(); };
const ASK = {   // the words, the button, the time and the hint of each way
  shot: {new: ['She reads the timetable, then turns to the camera, angry.', 'Make a take', 'About 4 min', ''], change: ['', 'Change it', 'About 5 min', 'Make it night, with the lights on'], redo: ['', 'Redo this part', 'About 1 min', 'What should happen in this part instead?'], extend: ['', 'Keep going', 'About 3 min', 'What happens next?'], sound: ['', 'Give it sound', 'About 1 min', 'Rain on a tin roof, distant thunder']},
  person: {change: ['', 'Change it', 'About 20 s', 'Angry, seen from the side'], over: ['A woman with dark curly hair in a yellow raincoat.', 'Make the picture', 'About 20 s', '']},
};
const used = one => ui.chip({name: one.name, pictures: one.id === 'lena' ? [pic('calm'), pic('angry')] : [pic(one.src)], does() {}, opens: event => ui.open(looks(one), event.currentTarget)});
const WHEN = [['', 'Whole shot'], ['start', 'At the start'], ['end', 'At the end']];
const looks = one => ui.win({title: `${one.name} in this shot`, note: 'Pick one picture or several.', size: 'large', inside: [ui.tiles({shape: 'square', list: [{name: 'Take 1', src: pic(one.src), tag: 'Usual', on: true, control: ui.choice({label: 'When Take 1 is seen', value: one.id === 'lena' ? 'start' : '', options: WHEN})}, ...one.id === 'lena' ? [{name: 'Angry', src: pic('angry'), on: true, control: ui.choice({label: 'When Angry is seen', value: 'end', options: WHEN})}] : [], {name: 'Another look', state: 'add'}]})]});
const help = () => ui.win({title: 'How a film is made here', inside: [stack({gap: 'close', inside: [say('Write'), note('One line for each shot.')]}), stack({gap: 'close', inside: [say('Cast'), note('Give people and places a picture. They look the same every time.')]}), stack({gap: 'close', inside: [say('Make'), note('Make a take, then another. Keep the best one.')]}), stack({gap: 'close', inside: [say('Fix'), note('Split a shot before and after a bad moment, press the piece, and say what should happen instead.')]})]});
const activity = () => ui.win({title: 'Notes for your agent', note: 'Copy all notes and paste them to your agent. Nothing starts before that.', inside: [ui.field({label: 'Note for the agent', lines: 'many', hint: 'Leave it a note: warmer light in every shot'}), stack({gap: 'normal', inside: [ui.entry({name: 'Six new takes of the line in shot 6', note: '10:36 to 10:37'}), ui.entry({name: 'Five new voices for Mina', note: '10:34 to 10:35'})]})], actions: {inside: [], end: [ui.button({label: 'Leave the note', kind: 'main'})]}});
const words = one => ui.field({label: 'What happens', lines: 'many', value: one[0], hint: one[3]});

function box() {
  const person = now.kind === 'person', one = ASK[person ? 'person' : 'shot'][now.way], piece = now.id === 'piece';
  const ways = ui.modes({label: 'What to do', value: now.way, options: (person ? PERSON : SHOT).map(way => way.id === 'redo' && piece ? {...way, label: 'Redo this piece', says: 'Films this piece again. Between these two frames.'} : way), does: way => go({way})});
  const between = piece && now.way === 'redo';
  return ui.box({modes: ways, uses: between ? [ui.between({first: el('img', {src: pic('sh02_v001'), alt: ''}), last: el('img', {src: pic('sh02_v002'), alt: ''}), words: note('7.8 to 9.2 s')})] : person || now.way !== 'new' ? [] : PEOPLE.slice(0, 2).map(used), words: words(one),
    settings: now.way === 'sound' ? [] : [ui.choice({label: 'Size', options: person ? [['a', 'Square'], ['b', 'Wide 16:9']] : [['a', 'Film size'], ['b', 'Quick draft']]}), person ? null : ui.choice({label: 'Sound', options: [['a', 'With sound'], ['b', 'Silent']]}), ui.button({label: 'Settings', icon: 'gear'})].filter(Boolean),
    helps: [ui.button({label: 'Reference', icon: 'image-in'}), ui.button({label: 'Add detail', icon: 'pen'})], time: one[2], make: ui.button({label: between ? 'Redo this piece' : one[1], kind: 'make'})});
}
function takes() {
  if (now.kind === 'person') return ui.tiles({shape: 'square', list: now.id === 'lena' ? [{name: 'Take 1', src: pic('calm'), tag: 'Usual', on: true}, {name: 'Angry', src: pic('angry'), tag: 'Used in shot 2', on: false}] : [{name: 'Take 1', src: pic(PEOPLE.find(one => one.id === now.id).src), tag: 'Usual', on: true}]});
  return ui.tiles({list: now.id === 'one' ? [{name: 'Take 1', src: pic('sh01_v001'), badge: 'In the film', on: true}] : [{name: 'Take 2', src: pic('sh02_v002'), on: now.id === 'piece', ...now.id === 'piece' && {badge: 'In the film'}}, {name: 'Take 1', src: pic('sh02_v001'), on: now.id !== 'piece', ...now.id !== 'piece' && {badge: 'In the film'}}]});
}
function draw() {
  const person = PEOPLE.find(one => one.id === now.id), piece = PIECES.find(one => one.id === now.id), hand = person || piece;
  document.getElementById('desk')?.remove();
  document.body.append(el('div', {id: 'desk'},
    el('header', {id: 'bar'}, line({inside: [heading('Bus stop'), note('Saved')], end: [ui.iconButton({icon: 'agent', label: 'Notes for your agent', does: event => ui.open(activity(), event.currentTarget)}), ui.iconButton({icon: 'help', label: 'How it works', does: event => ui.open(help(), event.currentTarget)}), ui.button({label: 'Export', kind: 'main', icon: 'download'})]})),
    el('aside', {id: 'cast', 'aria-label': 'People, places and things'}, (matchMedia('(max-width: 720px)').matches ? line : stack)({inside: PEOPLE.map(one => ui.person({name: one.name, src: pic(one.src), on: now.id === one.id, does: () => go({kind: 'person', id: one.id, way: 'change'})}))})),
    el('section', {id: 'picture', 'aria-label': 'Picture'}, el('img', {src: pic(hand.src), alt: hand.name})),
    el('section', {id: 'ask', 'aria-label': 'What to make'}, box()),
    el('aside', {id: 'takes', 'aria-label': 'Takes'}, stack({gap: 'normal', inside: [heading(hand.name), takes()]})),
    el('section', {id: 'film', 'aria-label': 'The film'}, stack({gap: 'normal', inside: [line({inside: [ui.group({label: 'Steps', inside: [ui.iconButton({icon: 'undo', label: 'Undo'}), ui.iconButton({icon: 'redo', label: 'Redo', off: true})]}), ui.group({label: 'What you picked', inside: [ui.iconButton({icon: 'cut', label: 'Split'}), ui.iconButton({icon: 'trash', label: 'Remove'})]})], end: [ui.iconButton({icon: 'left', label: 'One frame back'}), ui.button({label: 'Play', icon: 'play'}), ui.iconButton({icon: 'right', label: 'One frame on'}), note('00:08 of 00:14')]}),
      stack({gap: 'close', inside: [ui.track({kind: 'shot', name: 'Shots', clips: PIECES.map(one => ({name: one.name, src: pic(one.src), from: one.from, long: one.long, on: one.id === now.id, does: () => go({kind: 'shot', id: one.id, way: one.id === 'piece' ? 'redo' : 'new'})}))}), ui.track({kind: 'sound', name: 'Sound', clips: [{name: 'Rain', from: 0, long: 1}]})]})]}))));
}
globalThis.inspect = inspect; globalThis.go = go;
draw();
