// On a phone a card is a sheet at the foot of the screen. Its head stays while the rest scrolls under it: what this is, and a way out.
import {$, el, icon} from './base.js';

const PHONE = matchMedia('(max-width: 599px)'), SHEETS = ['menu', 'refs', 'filter', 'kept', 'recorder'];
const NAMES = {'q-cues': 'Directions', model: 'Model', 'panel-model': 'Model', 'q-looks': 'Look', 'help-words': 'Add detail'};
function titleOf(sheet) {
  if (sheet.id === 'filter') return 'Filter';
  const own = sheet.querySelector(':scope > b');
  if (sheet.id !== 'menu') return own?.textContent || '';
  const from = sheet.dataset.from;
  if (sheet.querySelector('.picker')) return 'Templates';
  return NAMES[from] || sheet.querySelector('.name, label')?.firstChild?.textContent || $(from)?.getAttribute('aria-label') || '';
}
function crown(sheet) {
  const head = sheet.querySelector(':scope > .sheet-head');
  if (!PHONE.matches) { head?.remove(); return; }
  if (head) return;
  const title = titleOf(sheet);
  sheet.prepend(el('div', {className: 'sheet-head'}, el('b', {textContent: title}), el('button', {type: 'button', className: 'icon', 'aria-label': 'Close', onclick: () => sheet.hidePopover()}, icon('x'))));
}
const seen = new WeakSet();
document.addEventListener('beforetoggle', event => {
  const sheet = event.target;
  if (event.newState !== 'open' || !SHEETS.includes(sheet.id)) return;
  crown(sheet);
  sheet.classList.remove('under');
  if (seen.has(sheet)) return;
  seen.add(sheet);
  new MutationObserver(() => crown(sheet)).observe(sheet, {childList: true});   // a sheet that is drawn anew keeps its head
  sheet.addEventListener('scroll', () => sheet.classList.toggle('under', sheet.scrollTop > 2), {passive: true});
}, true);
document.addEventListener('toggle', event => { if (event.newState === 'open' && SHEETS.includes(event.target.id)) event.target.scrollTop = 0; }, true);
$('panel-body').addEventListener('scroll', () => $('panel').classList.toggle('under', $('panel-body').scrollTop > 2), {passive: true});
