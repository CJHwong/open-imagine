// Measures what is on the screen and lists what is wrong. It reads the drawn page, so it also finds faults in screens that do not use the parts.
const PRESSED = 'button, select, input, textarea, a[href]', TEXT = [12, 14, 16, 22], HEIGHTS = [28, 34, 36, 38, 44];
const canvas = document.createElement('canvas'), pen = canvas.getContext('2d', {willReadFrequently: true}), seen = new Map();
canvas.width = canvas.height = 1;
const rgba = colour => {
  if (!seen.has(colour)) { pen.clearRect(0, 0, 1, 1); pen.fillStyle = colour; pen.fillRect(0, 0, 1, 1); const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data; seen.set(colour, [r, g, b, a / 255]); }
  return seen.get(colour);
};
const over = (top, under) => top.slice(0, 3).map((one, at) => one * top[3] + under[at] * (1 - top[3]));
const light = colour => { const [r, g, b] = colour.map(one => { const part = one / 255; return part <= .04045 ? part / 12.92 : ((part + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
const contrast = (one, other) => { const [low, high] = [light(one), light(other)].sort((a, b) => a - b); return (high + .05) / (low + .05); };
const shown = node => node.checkVisibility({visibilityProperty: true, opacityProperty: true}) && node.getClientRects().length > 0;
const painted = node => { const style = getComputedStyle(node); return rgba(style.backgroundColor)[3] > 0 || style.boxShadow !== 'none' || style.borderLeftWidth !== '0px' || node.matches('img, video, canvas, svg, input, textarea, select'); };
const ownText = node => [...node.childNodes].filter(one => one.nodeType === 3 && one.data.trim());
/** Where the eye sees a thing begin: its colour if it has one, otherwise its first word or picture. */
function left(node) {
  if (node.matches('input, textarea') && (node.closest('.ui-item') || !rgba(getComputedStyle(node).backgroundColor)[3])) return node.getBoundingClientRect().left + parseFloat(getComputedStyle(node).paddingLeft);
  if (node.matches('.ui-person')) return left(node.querySelector('.ui-face'));
  if (painted(node) || node.matches('.ui-picture, .ui-modes, .ui-modes > [role=group]')) return node.getBoundingClientRect().left;
  const spots = ownText(node).map(text => { const range = document.createRange(); range.selectNodeContents(text); return range.getBoundingClientRect().left; });
  return Math.min(...spots, ...[...node.children].filter(shown).map(left));
}
const nameOf = node => (node.getAttribute('aria-label') || node.textContent || node.tagName).trim().replace(/\s+/g, ' ').slice(0, 40);
const overlap = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
/** The part of a thing that is not scrolled away. */
const inSight = node => {
  let {left: from, right: to, top: high, bottom: low} = node.getBoundingClientRect();
  for (let up = node.parentElement; up && up !== document.body; up = up.parentElement) if (getComputedStyle(up).overflow !== 'visible') { const box = up.getBoundingClientRect(); from = Math.max(from, box.left); to = Math.min(to, box.right); high = Math.max(high, box.top); low = Math.min(low, box.bottom); }
  return {left: from, right: to, top: high, bottom: low};
};
/** In a row that is moved sideways with a finger. */
const rolls = node => { for (let up = node.parentElement; up && up !== document.body; up = up.parentElement) if (getComputedStyle(up).overflowX === 'auto' && up.scrollWidth > up.clientWidth) return true; return false; };
const layer = node => { for (let up = node; up; up = up.parentElement) if (up.matches('[popover], dialog') || getComputedStyle(up).position === 'sticky') return up; return document.body; };

const RULES = {
  /** Everything in a surface starts at one left edge. */
  edge(all, root, say) {
    const stacks = all.filter(node => node.matches('.ui-stack, .ui-box:not(.ui-pane), .ui-modes') && getComputedStyle(node).flexDirection + getComputedStyle(node).display !== 'rowflex' && getComputedStyle(node).justifyItems !== 'center'), groups = root.matches('[data-measure]') ? [root, ...stacks] : stacks;
    for (const group of groups) {
      const kids = [...group.children].filter(node => shown(node) && !node.matches('.ui-line:has(> .ui-end:first-child), .ui-with:has(> .ui-line:first-child:empty)')).map(node => [node, left(node)]).filter(([, at]) => Number.isFinite(at)), first = Math.min(...kids.map(([, at]) => at));
      for (const [node, at] of kids) if (at - first > 1) say(node, `starts ${Math.round(at - first)} px to the right of the rest`);
    }
    for (const surface of all.filter(node => node.matches('.ui-window, .ui-sheet, .ui-card, .ui-pane'))) {
      const kids = [...surface.querySelectorAll('.ui-head > .ui-stack, .ui-body > .ui-stack, .ui-feet > .ui-line:not(:has(> .ui-end:first-child)), :scope > .ui-stack')].map(node => [node, left(node)]), first = Math.min(...kids.map(([, at]) => at));
      for (const [node, at] of kids) if (at - first > 1) say(node, `starts ${Math.round(at - first)} px to the right of the rest`);
    }
  },
  /** Things pressed in one line share one height and one middle. */
  level(all, root, say) {
    for (const row of all.filter(node => node.matches('.ui-line, .ui-told'))) {
      const kids = [...row.children].filter(node => shown(node) && node.matches('.ui-button, .ui-icon, .ui-choice, .ui-chip, .ui-note, .ui-label, .ui-heading, .ui-line')).map(node => [node, node.getBoundingClientRect()]);
      for (const [node, box] of kids) { const mate = kids.find(([other, at]) => other !== node && at.top < box.bottom && at.bottom > box.top); if (mate && Math.abs((mate[1].top + mate[1].bottom - box.top - box.bottom) / 2) > 1) say(node, 'is not level with its neighbour'); }
    }
    for (const grid of all.filter(node => getComputedStyle(node).display === 'grid' && node.children.length > 1)) {
      const rows = Map.groupBy([...grid.children].filter(node => shown(node) && all.includes(node)), node => `${Math.round(node.getBoundingClientRect().top)} ${node.className}`);
      for (const mates of rows.values()) { const tops = mates.map(node => node.querySelector(':scope select')).filter(Boolean).map(node => [node, node.getBoundingClientRect().top]), high = Math.min(...tops.map(([, top]) => top)); if (mates.length > 1) for (const [node, top] of tops) if (top - high > 1) say(node, `sits ${Math.round(top - high)} px lower than the one beside it`); }
    }
  },
  /** The answers of a window stand in one column, and the ways to work are equally wide. */
  column(all, root, say) {
    for (const surface of all.filter(node => node.matches('.ui-window, .ui-sheet, .ui-card, .ui-pane'))) {
      const list = all.filter(node => node.matches('.ui-setting, .ui-slider') && node.closest('.ui-window, .ui-sheet, .ui-card, .ui-pane') === surface).map(node => node.lastElementChild).filter(node => !node.matches('.ui-note, .ui-icon, .ui-switch')).map(node => [node, node.getBoundingClientRect()]);
      for (const [node, box] of list) if (Math.abs(box.left - list[0][1].left) > 1 || Math.abs(box.right - list[0][1].right) > 1) say(node, 'is not in the column of the other answers');
    }
    for (const row of all.filter(node => node.matches('.ui-modes > [role=group]'))) {
      const wide = [...row.children].map(node => node.getBoundingClientRect().width);
      if (getComputedStyle(row).display === 'grid' && Math.max(...wide) - Math.min(...wide) > 1) say(row, 'has ways of different widths');
      for (const name of [...row.children].map(node => node.lastElementChild)) if (name.textContent.length <= 16 && [...row.children].every(node => node.textContent.length <= 16) && name.getBoundingClientRect().height > parseFloat(getComputedStyle(name).lineHeight) * 1.5) say(name, 'is a short name on two lines');
    }
  },
  /** No word is cut, except a name that shows whole when the pointer rests on it. */
  cut(all, root, say) {
    for (const node of all) {
      if (node.matches('select')) {
        const style = getComputedStyle(node), room = node.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
        pen.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
        const long = [...node.options].map(one => one.text).sort((a, b) => pen.measureText(b).width - pen.measureText(a).width)[0];
        if (long && pen.measureText(long).width > room + 1) say(node, `cuts "${long}"`);
      } else if (ownText(node).length && !node.title && !node.dataset.title && !node.matches('input, textarea') && (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 4) && getComputedStyle(node).overflow !== 'visible' && node.clientWidth) say(node, 'cuts its words');
    }
  },
  /** Nothing sticks out of its surface or the page. */
  outside(all, root, say) {
    for (const node of all.filter(one => one.matches(PRESSED) || ownText(one).length)) {
      const box = node.getBoundingClientRect(), home = node.parentElement?.closest('.ui-window, .ui-sheet, .ui-card, .ui-notice, .ui-entry, .ui-chip, .ui-button, .ui-picture, .ui-menu, [data-measure]')?.getBoundingClientRect();
      if (home && (box.left < home.left - 1 || box.right > home.right + 1)) say(node, 'sticks out of its surface');
      if (!rolls(node)) if (box.left < -1 || box.right > document.documentElement.clientWidth + 1) say(node, 'sticks out of the page');
    }
  },
  /** Two things to press never lie over each other. */
  overlap(all, root, say) {
    const list = all.filter(node => node.matches(PRESSED)).map(node => [node, inSight(node)]);
    list.forEach(([node, box], at) => { for (const [other, place] of list.slice(at + 1)) if (!node.contains(other) && !other.contains(node) && layer(node) === layer(other) && overlap(box, place)) say(other, `lies over "${nameOf(node)}"`); });
  },
  /** Only the sizes of the library. */
  size(all, root, say) {
    for (const node of all) {
      if (ownText(node).length && !TEXT.includes(parseFloat(getComputedStyle(node).fontSize))) say(node, `has words of ${getComputedStyle(node).fontSize}`);
      if (node.matches('.ui-choice, .ui-icon, .ui-input, .ui-chip, .ui-segments:not([data-narrow])') || root.matches('[data-measure]') && node.matches('select, input:not([type=range])')) { const tall = Math.round(node.getBoundingClientRect().height); if (!HEIGHTS.includes(tall)) say(node, `is ${tall} px tall`); }
      if (node.matches(PRESSED)) { const box = node.getBoundingClientRect(); if (Math.min(box.width, box.height) < 24) say(node, 'is too small to press'); }
    }
  },
  /** A control that is not one of the parts. */
  foreign(all, root, say) { for (const node of all.filter(one => one.matches(PRESSED))) if (!node.closest('[class^=ui-]')) say(node, 'is not one of the parts'); },
  /** Something changed a part from outside. */
  changed(all, root, say) { for (const node of all.filter(one => one.matches('[class^=ui-]'))) { const own = node.style; for (const one of own) if (!one.startsWith('--') && !(node.matches('[popover]') && ['left', 'top', 'bottom', 'max-height'].includes(one))) say(node, `has its own ${one}`); } },
  /** Words can be read on what is behind them. */
  contrast(all, root, say) {
    for (const node of all.filter(one => ownText(one).length && !one.closest(':disabled'))) {
      const layers = []; let solid = false;
      for (let up = node; up; up = up.parentElement) { const style = getComputedStyle(up), colour = rgba(style.backgroundColor); if (colour[3]) layers.push(colour); if (colour[3] > .99) { solid = true; break; } }
      if (!solid) continue;
      const behind = layers.reverse().reduce((under, one) => over(one, under), [255, 255, 255]), ratio = contrast(over(rgba(getComputedStyle(node).color), behind), behind);
      if (ratio < 4.5) say(node, `is hard to read (${ratio.toFixed(1)}, needs 4.5)`);
    }
  },
  /** The page starts at its top, and a screen that fills the window fills all of it. */
  space(all, root, say) {
    if (root !== document.body || scrollY) return;
    const first = [...root.children].find(node => shown(node) && !node.matches('[popover], svg') && (painted(node) || node.textContent.trim())), box = first?.getBoundingClientRect();
    if (box?.top > 1) say(first, `starts ${Math.round(box.top)} px under the top of the page`);
    const desk = document.getElementById('desk');
    if (desk && shown(desk) && innerWidth > 720 && Math.abs(desk.getBoundingClientRect().bottom - innerHeight) > 1) say(desk, 'does not fill the window');
  },
  /** No row of a box is wasted on one small button, and its settings and its buttons each take one row. */
  row(all, root, say) {
    for (const box of all.filter(node => node.matches('.ui-box:not(.ui-pane)'))) {
      for (const row of [...box.children].filter(node => shown(node) && node.matches('.ui-line'))) {
        const kids = [...row.querySelectorAll('.ui-button, .ui-icon, .ui-choice, .ui-chip, .ui-input, .ui-segments')].filter(shown);
        if (kids.length === 1 && kids[0].matches('.ui-icon') && row.dataset.row !== 'go') say(kids[0], 'has a whole row to itself');
        if (row.dataset.row !== 'uses' && box.clientWidth >= 480 && new Set(kids.filter(node => !node.closest('.ui-setting, .ui-slider')).map(node => { const at = node.getBoundingClientRect(); return Math.round((at.top + at.bottom) / 12); })).size > 1) say(row, 'needs more than one row');
      }
      if (!box.querySelector(':scope > .ui-modes') && box.closest('#box')) say(box, 'does not say what it is');
    }
  },
  /** An icon is drawn in lines, not filled. */
  icon(all, root, say) { const full = document.querySelector('symbol .ic-full'); if (full && getComputedStyle(full).opacity !== '0') say(document.body, 'shows its icons filled'); },
  /** Everything pressed has a name. */
  name(all, root, say) { for (const node of all.filter(one => one.matches('button, select, input, textarea'))) if (!(node.getAttribute('aria-label') || node.textContent.trim() || node.labels?.length)) say(node, 'has no name'); },
};
/** Every fault under `root`, as {rule, node, text}. `except` leaves parts of the page out. */
export function inspect(root = document.body, {except = '', rules = Object.keys(RULES)} = {}) {
  const all = [root, ...root.querySelectorAll('*')].filter(node => !(except && node.closest(except)) && !node.closest('svg, script, style, #tip') && shown(node)), found = [];
  for (const rule of rules) RULES[rule](all, root, (node, what) => found.push({rule, node, text: `"${nameOf(node)}" ${what}`}));
  return found;
}
export const ruleNames = Object.keys(RULES);
