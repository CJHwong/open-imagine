// One take from the microphone. Every way out of here also lets the microphone go.
import {$, attempt, clock, el, icon, toast} from './base.js';
import {quiet} from './listen.js';

const LONGEST = 120, ENOUGH = 7, FLOOR = .01;   // a voice copy wants seven seconds of real sound; the floor is about -40 dBFS
let take = null;
function letGo() {
  if (!take) return;
  const {stream, context, ticker, recorder} = take;
  take = null;
  clearInterval(ticker);
  if (recorder.state === 'recording') recorder.stop();
  stream.getTracks().forEach(track => track.stop());
  context.close().catch(error => console.warn('The meter did not close:', error));
}
async function start(finish) {
  quiet();   // or the microphone hears the song too
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('Open this page over HTTPS or on this machine to use the microphone.');
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({audio: true}); }
  catch (error) { throw new Error(error.name === 'NotAllowedError' ? 'The browser blocks the microphone. Allow it in the address bar, then try again.' : `The microphone did not open: ${error.message}`); }
  const context = new AudioContext(), ear = context.createAnalyser(), recorder = new MediaRecorder(stream), chunks = [], began = performance.now(), samples = new Float32Array(1024);
  ear.fftSize = 1024;
  context.createMediaStreamSource(stream).connect(ear);
  let heard = 0, wanted = false;
  recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
  recorder.onstop = () => { if (wanted) finish(new File(chunks, `Recording ${new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}.webm`.replaceAll(':', '.'), {type: recorder.mimeType.split(';')[0]}), heard); };
  const level = el('i'), time = el('output'), done = () => { wanted = true; letGo(); $('recorder').hidePopover(); };
  const ticker = setInterval(() => {
    ear.getFloatTimeDomainData(samples);
    const loud = Math.sqrt(samples.reduce((sum, one) => sum + one * one, 0) / samples.length), spent = (performance.now() - began) / 1000;
    if (loud > FLOOR || context.state !== 'running') heard += .1;
    level.style.width = `${Math.min(100, loud * 400)}%`;
    time.textContent = clock(spent);
    if (spent >= LONGEST) done();
  }, 100);
  take = {stream, context, ticker, recorder};
  $('recorder').replaceChildren(el('b', {textContent: 'Recording'}), time, el('div', {className: 'level'}, level), el('p', {textContent: `Speak or hum. ${ENOUGH} seconds or more gives the best copy of a voice.`}),
    el('div', {className: 'buttons'}, el('button', {type: 'button', className: 'solid', onclick: done}, 'Use it'), el('button', {type: 'button', className: 'ghost', onclick: () => $('recorder').hidePopover()}, 'Throw it away')));
  recorder.start();
}
/** The button beside "+". `add` takes the finished file the way a chosen file is taken. */
export function mountRecorder(add) {
  const button = el('button', {type: 'button', id: 'record', title: 'Record with the microphone', 'aria-label': 'Record with the microphone'}, icon('voice'), el('span', {textContent: 'Record'}));
  const box = el('div', {id: 'recorder', popover: 'auto', role: 'dialog', 'aria-label': 'Recording', ontoggle: event => { if (event.newState === 'closed') letGo(); }});
  button.onclick = () => attempt(async () => {
    await start((file, heard) => attempt(async () => {
      if (heard < .5) throw new Error('Nothing was heard. Check the microphone and try again.');
      await add([file]);
      if (heard < ENOUGH) toast(`Only ${Math.round(heard)} s of sound. It works, but ${ENOUGH} s or more copies a voice better.`);
    }));
    box.showPopover();
    const at = $('refer').getBoundingClientRect();
    box.style.left = `${Math.max(12, Math.min(at.left + at.width / 2 - box.offsetWidth / 2, innerWidth - box.offsetWidth - 12))}px`;
    box.style.top = `${Math.max(12, at.top - box.offsetHeight - 8)}px`;
  });
  document.body.append(box);
  $('add').after(button);
}
