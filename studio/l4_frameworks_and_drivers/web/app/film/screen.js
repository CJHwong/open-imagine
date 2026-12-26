// The fixed part of the screen: the list of films, and the desk with its bar, its panels and its tools. All of it is built from the parts.
// What follows the film is drawn into these places by the other files.
import {el} from './dom.js';
import * as ui from './parts/parts.js';
import {storyField} from './story.js';

const {stack, line, title, heading, note} = ui, hide = node => { node.hidden = true; return node; };
const place = (id, name, ...inside) => el('section', {id, 'aria-label': name}, ...inside);

// The first screen: a new film, or one of yours. The same bar as on the desk.
const start = el('main', {id: 'start', hidden: true},
  el('header', {id: 'hall'}, ui.strip({start: [el('img', {src: 'logo.svg', alt: '', width: 24, height: 24}), heading('Open Imagine Editor')], end: [ui.button({id: 'to-simple', label: 'Make single things', icon: 'image', does() { location.href = './'; }})]})),
  el('div', {id: 'intro'}, stack({inside: [
    stack({gap: 'close', inside: [line({inside: [title('Your films')], end: [ui.button({id: 'open', label: 'Open a folder', icon: 'folder'})]}), note('Each film is a folder on this computer.')]}),
    hide(ui.notice({id: 'unable', kind: 'quiet', text: 'This browser cannot open folders. Use Chrome or Edge, at an https address or on this machine. The demo still works.'})),
    el('div', {id: 'recent'})]})));

const bar = ui.strip({id: 'bar', start: [ui.button({id: 'home', label: 'All films', icon: 'left', folds: true}), ui.button({id: 'name', label: ui.named('Film'), icon: 'caret'}), el('span', {id: 'state', className: 'ui-note', role: 'status', data: {wide: ''}}), hide(ui.button({id: 'retry-save', label: 'Try saving again'}))],
  end: [hide(el('span', {id: 'news', className: 'ui-line', role: 'status'})), hide(ui.button({id: 'make-all', label: 'Make it full size'})), hide(el('span', {id: 'busy', className: 'ui-note', role: 'status', data: {wide: ''}})), hide(ui.button({id: 'arrived', label: 'See the new take', kind: 'main'})),
    hide(el('span', {id: 'agent-now', className: 'ui-note', translate: false, data: {wide: ''}})), el('span', {id: 'views'}), ui.group({label: 'Help', inside: [ui.iconButton({id: 'agent', icon: 'agent', label: 'Notes for your agent', on: false}), ui.iconButton({id: 'help', icon: 'help', label: 'How it works, and the keys'})]}), ui.button({id: 'export', label: 'Export', kind: 'main', icon: 'download'})]});

// Under the picture: what plays it. Over the timeline: what cuts it. An icon that says it all stands alone, and its name and key show when the pointer rests on it.
const transport = ui.strip({id: 'transport', start: [el('span', {id: 'clock', className: 'ui-note', translate: false}, el('output', {id: 'now'}, '00:00:00'), el('span', {}, ' / '), el('output', {id: 'total'}))],
  middle: [ui.iconButton({id: 'back', icon: 'left', label: 'One frame back'}), ui.iconButton({id: 'play', icon: 'play', label: 'Play', kind: 'main'}), ui.iconButton({id: 'forward', icon: 'right', label: 'One frame on'})],
  end: [ui.button({id: 'fix', label: 'Repair this part', icon: 'cut'}), ui.button({id: 'note-here', label: 'Note this moment', icon: 'pen', kind: 'make'}), ui.iconButton({id: 'large', icon: 'enlarge', label: 'Larger picture'})]});
const tools = ui.strip({id: 'tools', start: [ui.group({label: 'Steps', inside: [ui.iconButton({id: 'undo', icon: 'undo', label: 'Undo'}), ui.iconButton({id: 'redo', icon: 'redo', label: 'Redo'})]}),
  ui.group({label: 'What you picked', inside: [ui.iconButton({id: 'split', icon: 'cut', label: 'Split'}), ui.iconButton({id: 'open-adjust', icon: 'sliders', label: 'Adjust'}), ui.iconButton({id: 'remove', icon: 'trash', label: 'Remove'})]}),
  ui.group({label: 'Add', inside: [ui.iconButton({id: 'title', icon: 'title', label: 'Add a title'}), ui.iconButton({id: 'speak', icon: 'voice', label: 'Add a spoken line'})]})],
  end: [ui.group({label: 'While you drag', inside: [ui.iconButton({id: 'snap', icon: 'magnet', label: 'Snap', on: true}), ui.iconButton({id: 'ripple', icon: 'close-gap', label: 'Close gaps', on: true})]}),
    ui.group({label: 'How much you see', inside: [ui.range({id: 'zoom', label: 'Zoom', value: 4.1, from: 1.386, to: 6.173, step: .01}), ui.iconButton({id: 'fit', icon: 'fit', label: 'Show the whole film'})]})]});

const script = hide(el('div', {id: 'script', className: 'ui-stack'}, ui.card({inside: [heading('What happens in the film?'), storyField({id: 'story'}),
  line({inside: [ui.button({id: 'first-clip', label: 'Use my own clips', icon: 'folder'})], end: [ui.button({id: 'lay', label: 'Plan the film', kind: 'make'})]})]})));

const desk = el('div', {id: 'desk', hidden: true},
  el('header', {id: 'top'}, bar),
  el('aside', {id: 'cast', 'aria-label': 'People, places, things and sounds'}),
  place('viewer', 'Viewer', el('div', {id: 'stage'}, el('div', {id: 'screen'}), hide(el('img', {id: 'plate', alt: ''})), hide(el('div', {id: 'spot'})), hide(el('div', {id: 'trial'})), hide(el('div', {id: 'compare'}))), transport, script),
  place('panel', 'What to make', el('div', {id: 'box', role: 'form', 'aria-label': 'What to make'})),
  place('lower', 'The film', tools, el('div', {id: 'timeline', className: 'ui-film'})), el('datalist', {id: 'people'}));

const conflict = hide(el('div', {id: 'conflict', role: 'alertdialog', 'aria-label': 'The cut changed outside'}, ui.notice({kind: 'quiet', text: 'The film was changed somewhere else while you were editing. The version you leave is kept as a backup.', action: [ui.button({id: 'theirs', label: 'Use theirs'}), ui.button({id: 'mine', label: 'Use mine'})]})));
document.body.append(start, desk, conflict, hide(el('div', {id: 'toast', role: 'status'})));
