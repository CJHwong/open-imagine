// The page's words in another language. Code is written in English; this looks each drawn sentence up and swaps it.
// What a person wrote (prompts, lyrics, names) is never looked up.
const pick = localStorage.language || '';
const wants = pick || (navigator.languages || [navigator.language]).map(tag => tag.toLowerCase()).find(tag => /^(en|zh)/.test(tag)) || 'en';
export const LANGUAGES = [['', 'Automatic'], ['en', 'English'], ['zh-TW', '正體中文']];
export const language = wants.startsWith('zh') ? 'zh-TW' : 'en';
export function setLanguage(code) { if (code) localStorage.language = code; else localStorage.removeItem('language'); location.reload(); }

const OWN = '#where, #story p, .says, .waiting p, .line li span, .input > span, .listen p, textarea, input, script, style, [data-own], [translate=no]';
const NESTED = new Set(['label', 'action', 'what', 'time', 'kind', 'size', 'rest']);   // these blanks hold words of the page, not of a person
let exact = new Map(), shapes = [];
const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
/** "{name}" in a sentence takes anything; "{n}" and "{n2}" take a number. */
function shapeOf(english, chinese) {
  const names = [], parts = english.split(/(\{\w+\})/).map(part => { const name = /^\{(\w+)\}$/.exec(part)?.[1]; if (!name) return escape(part); names.push(name); return /^n\d?$/.test(name) ? '([\\d.,:/]+)' : name === 'note' ? '([A-G][b#♭♯]?)' : name === 's' ? '(s?)' : name === 'rest' ? '([\\s\\S]*?)' : '([\\s\\S]+?)'; });
  return {test: new RegExp(`^${parts.join('')}$`), names, chinese, weight: english.replace(/\{\w+\}/g, '').length};
}
export function learn(table) {
  for (const [english, chinese] of Object.entries(table)) if (/\{\w+\}/.test(english) && !/\{\{/.test(english)) shapes.push(shapeOf(english, chinese)); else exact.set(english, chinese);
  shapes.sort((a, b) => b.weight - a.weight);   // the most specific sentence wins
}
export function tr(text, deep = 0) {
  if (language === 'en' || typeof text !== 'string') return text;
  const plain = text.trim();
  if (!/[A-Za-z]/.test(plain)) return text;
  let found = exact.get(plain);
  if (found === undefined) for (const shape of shapes) {
    const match = shape.test.exec(plain);
    if (match) { found = shape.names.reduce((out, name, at) => out.replace(`{${name}}`, () => NESTED.has(name) && deep < 3 ? tr(match[at + 1], deep + 1) : match[at + 1]), shape.chinese); break; }
  }
  return found === undefined ? text : text.replace(plain, () => found);
}
const ATTRIBUTES = ['title', 'aria-label', 'placeholder', 'label'];
const own = node => (node.nodeType === 1 ? node : node.parentElement)?.closest(OWN);
function words(node) { if (own(node)) return; const said = tr(node.data); if (said !== node.data) node.data = said; }
function names(node) {   // a box holds a person's words, but its hint and its name are the page's
  if (node.closest('[translate=no]')) return;
  for (const name of ATTRIBUTES) { const now = node.getAttribute(name); if (now) { const said = tr(now); if (said !== now) node.setAttribute(name, said); } }
}
export function dress(root) {
  if (root.nodeType === 3) { words(root); return; }
  if (root.nodeType !== 1) return;
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  for (let node = root; node; node = walk.nextNode()) node.nodeType === 3 ? words(node) : names(node);
}
/** A model's templates and Looks arrive with their own translations. A template is text the model reads, so it is replaced as data. */
export function localize(models) {
  if (language === 'en') return models;
  for (const {can} of models) for (const holder of [can, ...(can.modes || []).filter(mode => typeof mode === 'object')]) for (const template of holder.templates || []) {
    const other = (template.translations || []).find(one => one.locale === language);
    if (!other || template.own) continue;
    template.own = template.name;
    learn({[template.name]: other.name, ...template.hint && {[template.hint]: other.hint}});
    Object.assign(template, {label: other.name, hint: other.hint});
    let blank = 0;
    template.text = other.text.replace(/\{\{[\s\S]*?\}\}/g, whole => { const field = other.placeholders?.[blank++]; return field ? `{{${field[1]}}}` : whole; });
    for (const field of template.fields || []) {
      const mine = (other.fields || []).find(one => one.id === field.id);
      if (!mine) continue;
      field.label = mine.label;
      if (mine.default != null) field.default = mine.default;
      const said = Object.fromEntries(mine.choices || []);
      for (const choice of field.choices || []) choice.label = said[choice.value] ?? choice.label;
    }
  }
  return models;
}
if (language !== 'en') {
  document.documentElement.lang = language;
  try {
    const table = await (await fetch(new URL('zh-TW.json', import.meta.url))).json();
    learn(table.models); learn(table.page);
    dress(document.body);
    new MutationObserver(changes => { for (const change of changes) { if (change.type === 'attributes') names(change.target); else if (change.type === 'characterData') words(change.target); else change.addedNodes.forEach(dress); } })
      .observe(document.documentElement, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTES});
  } catch (error) { console.error('The page stays in English:', error); }
}
document.documentElement.classList.remove('wording');
/** Several names on one line, each in the reader's language. */
export const listed = names => names.map(name => tr(name)).join(language === 'zh-TW' ? '、' : ', ');
