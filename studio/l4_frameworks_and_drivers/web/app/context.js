// The menu of a thing: right-click on a desktop, hold on a touch screen. Both pages fill it with their own rows.
const make = (tag, props = {}, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children.filter(Boolean)); return node; };
const glyph = name => { const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('class', 'i'); svg.setAttribute('aria-hidden', 'true'); svg.innerHTML = `<use href="#i-${name}"/>`; return svg; };
export const context = make('div', {id: 'context', popover: 'manual'});
context.setAttribute('role', 'menu');
document.body.append(context);

export const menuOpen = () => context.matches(':popover-open');
export function closeMenu() { if (menuOpen()) context.hidePopover(); }
/** rows: {label, icon, act, key, risky}, or null for a line between groups. about: what the menu belongs to, shown on a phone. */
export function openMenu(rows, {x, y, face, about = ''}) {
  const groups = rows.filter((row, at) => row || at && rows[at - 1] && rows.slice(at + 1).some(Boolean));   // no line at an end, and never two in a row
  const row = one => {
    const button = make('button', {type: 'button', className: one.risky ? 'risky' : '', onclick() { closeMenu(); one.act(); }}, glyph(one.icon), make('span', {textContent: one.label}), one.key && make('kbd', {textContent: one.key}));
    button.setAttribute('role', 'menuitem');
    return button;
  };
  context.replaceChildren(make('div', {className: 'about'}, face && make('img', {src: face, alt: ''}), make('span', {textContent: about, translate: false})), ...groups.map(one => one ? row(one) : make('hr')));
  if (!menuOpen()) context.showPopover();
  const box = context.getBoundingClientRect();
  context.style.left = `${Math.max(8, Math.min(x, innerWidth - box.width - 8))}px`;
  context.style.top = `${Math.max(8, Math.min(y, innerHeight - box.height - 8))}px`;
  context.querySelector('button')?.focus({preventScroll: true, focusVisible: false});
}
context.addEventListener('keydown', event => {
  const list = [...context.querySelectorAll('button')], at = list.indexOf(document.activeElement), to = {ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: list.length - 1}[event.key];
  if (event.key === 'Tab') closeMenu();
  if (to === undefined) return;
  event.preventDefault();
  event.stopPropagation();
  list[(to + list.length) % list.length].focus();
});
