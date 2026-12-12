// The form: what the sidebar holds, what it derives, and what it says on the
// run button.
//
// The controls the form is drawn from are components, and each one takes what it
// cannot read for itself on its own door. What is left is the model behind them:
// the mode in force, the references, the Look picks, the size derivations, the
// cost of a run, and the sentence the run button carries. That is this module.
//
// The page's own script is still a classic script, so it cannot import this
// module. The listener is registered while the markup is parsed and this fires
// while the module is evaluated: after the markup, before any interaction, so
// the form is drawn before the first click. This module is declared first of the
// modules for the same reason, and every later door is handed on to it.

import './focus-editor.js';
import {t, plural, refusal} from './i18n.js';
import {navigate} from './navigation.js';
import {isImageFile, readImageFile} from './image-import.js';
import {spell} from './time-format.js';

const page = {};

function editing() {
  return document.getElementById('mode-edit').checked;
}

// Which workspace the form is in. One form serves both, and the page writes the mode
// onto it, so this asks the form rather than keeping a copy: a tab switch that moved
// one copy and not the other would leave a press on the wrong prompt box.
function video() {
  return page.el.form.dataset.mediaMode === 'video';
}

function currentMode() {
  return page.modes[editing() ? 'edit' : 'generate'];
}

function paramSpec(id) {
  return currentMode().params.find(function (param) { return param.id === id; });
}

function maxReferences() {
  return currentMode().max_references;
}

// A choice param fills its hidden select, so the request stays a plain form. The mode in use
// names the choices, because a mode can offer its own: an edit that works only at a large
// size offers no small one. A mode without the param leaves the first list that has it.
function choiceSpec(id) {
  const inUse = editing() ? 'edit' : 'generate';
  const specs = page.studio.modes.map(function (mode) {
    return { mode: mode.id, spec: mode.params.find(function (param) { return param.id === id; }) };
  }).filter(function (entry) { return entry.spec; });
  const entry = specs.find(function (one) { return one.mode === inUse; }) || specs[0];
  return entry && entry.spec;
}

function fillSelect(select, id) {
  const spec = choiceSpec(id);
  if (!spec) return;
  select.replaceChildren();
  spec.choices.forEach(function (choice) { select.add(new Option(choice.label, choice.value)); });
  select.value = spec.default;
}

// A mode switch refills a select whose choices differ in the new mode. A value the new mode
// also offers stays when the switch keeps the settings.
function followModeChoices(preserveValues) {
  let refilled = false;
  [page.el.sizeSelect, page.el.resolutionSelect].forEach(function (select) {
    const spec = choiceSpec(select.name);
    if (!spec) return;
    const offered = Array.from(select.options).map(function (option) { return option.value; });
    const wanted = spec.choices.map(function (choice) { return choice.value; });
    if (offered.join() === wanted.join()) return;
    const kept = select.value;
    fillSelect(select, select.name);
    if (preserveValues && wanted.indexOf(kept) >= 0) select.value = kept;
    refilled = true;
  });
  if (!refilled) return;
  readSizes();
  redrawSizes();
}

// A number param takes its range from the spec of the mode in use. The value
// carries over a mode switch when it still fits the new range. An input takes
// its default the first time a mode applies it, because a range input never
// starts empty: it reads as the middle of its range, and the new range clamps
// that to a value that fits, such as 10 for a guidance of 1 to 10. A
// choice param takes the mode's default here. Size and resolution then follow
// openModeChoices: a press on a mode tab gives each mode back its own last pick,
// and its default only until it has one.
function applyParams(preserveValues = false) {
  const form = page.el.form;
  form.querySelectorAll('[data-param]').forEach(function (node) {
    node.hidden = !paramSpec(node.dataset.param);
  });
  document.getElementById('size-field').hidden = !paramSpec('size') && !paramSpec('resolution');
  followModeChoices(preserveValues);
  currentMode().params.filter(function (param) { return param.kind === 'number'; }).forEach(function (param) {
    const input = document.getElementById(param.id);
    if (!input) return;
    input.min = param.minimum === null ? '' : param.minimum;
    input.max = param.maximum === null ? '' : param.maximum;
    input.step = param.step === null ? 'any' : param.step;
    const value = Number(input.value);
    const fits = input.value !== '' && (param.minimum === null || value >= param.minimum)
      && (param.maximum === null || value <= param.maximum);
    if (!input.dataset.applied || (!preserveValues && !fits)) input.value = param.default;
    input.dataset.applied = '1';
    // A value the model fixes, such as Turbo's 8 steps, reads as the caption beside the label.
    // A slider that cannot move read as a minimum. The input stays in the form, hidden and not
    // disabled, so the value is still sent.
    input.hidden = param.minimum !== null && param.minimum === param.maximum;
  });
  if (preserveValues) return;
  currentMode().params.filter(function (param) { return param.kind === 'choice'; }).forEach(function (param) {
    const select = document.getElementById(param.id);
    if (select) select.value = param.default;
  });
}

// ---- References -----------------------------------------------------------
// References live in one array, whatever put them there: the picker, a drop,
// a paste, or "Use as reference" on a result. Each mode sets how many it
// takes. When a mode takes one, a new one replaces the old. Files are read here
// and posted as base64 in a normal form field, which keeps the server off
// multipart parsing that the standard library no longer ships.
//
// The list is drawn by components/reference-list.js from the store, which this
// mirrors on every change. What stays here is the list itself, the zone that
// fills it, and the three things the page owns: the form's flag, the file
// input's `multiple`, and the Remove all button.
let nextReferenceId = 1;

function referenceLimit() {
  return maxReferences();
}

// Pictures a model switch brought for a mode this model lacks, such as Edit pictures on a
// model with no Edit. They stay on the form, and nothing else joins them, until they go.
function heldReferences() {
  return page.references().filter(function (one) { return one.heldFor && one.heldFor !== currentMode().id; });
}

function firstReference() {
  return page.references()[0];
}

function lastReference() {
  return page.references()[page.references().length - 1];
}

// The follow-ups a new list needs. The tree itself is the module's: this
// pushes the array into the store, which is what redraws it.
function renderReferences() {
  const count = page.references().length;
  const form = page.el.form;
  form.classList.toggle('has-ref', count > 0);
  document.getElementById('reference-field').hidden = !maxReferences() && !count;
  renderEachChoice();
  page.el.referenceInput.multiple = editing();
  document.getElementById('clear-reference').hidden = count < 2;
  pushReferences();
  page.renderMediaActions();
  refreshForm();
  page.region().sync();
  // An empty stage says what to do next, and that depends on the references.
  if (page.view() === null) page.renderStage();
}

// The estimate, the "Match" size, the progress card's shape and the region
// canvas all need the pixel size, so it is read once here. Reading it is
// asynchronous, which is why the size is checked rather than assumed.
function probeSize(entry) {
  if (entry.width) return;
  const probe = new Image();
  probe.onload = function () {
    entry.width = probe.naturalWidth;
    entry.height = probe.naturalHeight;
    renderReferences();
  };
  probe.src = studioImageDataUrl(entry.b64);
}

// `source` is the id of the frame the image came from; an upload has none. A refusal returns
// false after its one notice, so a drop of many files stops at the first file refused.
function addReference(b64, name, source, metadata) {
  const held = heldReferences();
  if (held.length) {
    page.notify('info', plural(held.length, t('form.reason.heldReferences')).replace('{mode}', held[0].heldLabel));
    return false;
  }
  if (referenceLimit() === 1) page.setReferences([]);
  if (!referenceLimit()) {
    // A paste or a drop still reaches here when the field is hidden.
    page.notify('info', t('form.reference.none'));
    return false;
  }
  if (page.references().length >= referenceLimit()) {
    page.notify('info', plural(maxReferences(), t('form.reference.limit')));
    return false;
  }
  const entry = {
    id: 'reference-' + nextReferenceId++,
    b64: b64,
    name: name,
    width: metadata?.width || 0,
    height: metadata?.height || 0,
    source: source || null,
    sourceSeed: metadata?.seed,
    sourceBackend: metadata?.backendId,
  };
  page.references().push(entry);
  probeSize(entry);
  renderReferences();
}

// Each size choice finishes before the next file opens, so picker order stays intact.
async function addFiles(files) {
  for (const file of Array.from(files)) {
    if (!isImageFile(file)) {
      page.notify('error', t('form.error.notImage', {name: file.name}));
      continue;
    }
    const store = page.store();
    try {
      store?.set('importing', file.name);
      const reference = await readImageFile(file);
      if (reference && addReference(reference.b64, reference.name, null, reference) === false) return;
    } catch (error) {
      page.notify('error', error.message);
    } finally {
      store?.set('importing', null);
    }
  }
}

// ---- Size -----------------------------------------------------------------
// The hidden selects stay the form fields, filled by the server as before.
// The chips only drive them, so the request is exactly what it was.
// The size chips hold these two arrays, so a new list goes into the same arrays.
const sizeOptions = [];
const ratios = [];
const RATIO_ORDER = ['1:1', '16:9', '9:16', '4:3', '3:4', '3:2', '2:3'];
const resolutionOptions = [];

function readSizes() {
  sizeOptions.length = 0;
  ratios.length = 0;
  resolutionOptions.length = 0;
  Array.from(page.el.resolutionSelect.options).forEach(function (option) { resolutionOptions.push(option.value); });
  Array.from(page.el.sizeSelect.options).filter(function (option) {
    return option.value !== 'match';
  }).forEach(function (option) {
    const parts = option.value.split('x').map(Number);
    const named = option.textContent.match(/\((\d+:\d+)\)/);
    sizeOptions.push({ value: option.value, width: parts[0], height: parts[1],
                       ratio: parts[0] === parts[1] ? '1:1' : (named ? named[1] : parts[0] + ':' + parts[1]) });
  });
  sizeOptions.forEach(function (option) {
    if (ratios.indexOf(option.ratio) < 0) ratios.push(option.ratio);
  });
  // One chip order for every model, whatever order a model declares its sizes in. A ratio
  // outside the list keeps its declared place after the listed ones.
  const rank = ratio => (RATIO_ORDER.includes(ratio) ? RATIO_ORDER.indexOf(ratio) : RATIO_ORDER.length);
  ratios.sort((a, b) => rank(a) - rank(b));
}

function currentOption() {
  return sizeOptions.find(function (option) { return option.value === page.el.sizeSelect.value; });
}

// The size capability declares when Match keeps the first reference's dimensions.
function matchesFirstReferenceDimensions() {
  const size = paramSpec('size');
  return Boolean(size && size.match_first_reference_dimensions);
}

// The megapixels a Match choice names in its own label, such as "about 4 MP". A label that
// names none is the 1 MP the first backends match at.
function matchMegapixels() {
  const match = Array.from(page.el.sizeSelect.options).find(function (option) { return option.value === 'match'; });
  const named = match && match.textContent.match(/(\d+(?:\.\d+)?) MP/);
  return named ? Number(named[1]) : 1;
}

// The size chips redraw on a change of the form. A new list of choices under the same
// values is no such change, so the list asks for the redraw itself.
function redrawSizes() {
  document.querySelectorAll('size-chips, tier-sizes, edit-sizes, size-caption').forEach(function (node) {
    if (node.requestUpdate) node.requestUpdate();
  });
}

// The size and resolution each mode last showed. A press on a mode tab opens that mode's own
// pick, or the mode's default when it has none yet: an edit keeps the reference's shape, so a
// square picked for a Generate does not follow the pictures into Edit. A restore or a model
// switch sets the size after the mode, so they keep their own value.
const choicesByMode = {};
let shownMode = null;

function rememberModeChoices(preserveParams) {
  if (!preserveParams) Object.keys(choicesByMode).forEach(function (mode) { delete choicesByMode[mode]; });
  else if (shownMode) choicesByMode[shownMode] = {size: page.el.sizeSelect.value, resolution: page.el.resolutionSelect.value};
  shownMode = currentMode().id;
}

function openModeChoices() {
  const chosen = choicesByMode[currentMode().id] || {};
  [page.el.sizeSelect, page.el.resolutionSelect].forEach(function (select) {
    const spec = paramSpec(select.name);
    if (!spec) return;
    const offered = Array.from(select.options).map(function (option) { return option.value; });
    const value = offered.indexOf(chosen[select.name]) >= 0 ? chosen[select.name] : String(spec.default);
    if (offered.indexOf(value) >= 0) select.value = value;
  });
  pushForm();
  redrawSizes();
}

function setSelect(select, value) {
  select.value = value;
  select.dispatchEvent(new Event('change', { bubbles: true }));
}

// A resolution param sets pixels only, and the shape follows the reference.
// A size param sets both. Which one a mode has decides the size, not the mode.
function followsReference() {
  return Boolean(paramSpec('resolution'));
}

function editResolution() {
  const chosen = page.el.resolutionSelect.value;
  if (chosen !== 'match') return Number(chosen);
  const reference = lastReference();
  if (!reference || !reference.width) return 1024;
  const side = Math.round(Math.sqrt(reference.width * reference.height));
  const estimate = estimateModel();
  const cap = estimate && estimate.match_cap;
  return cap ? Math.min(side, cap) : side;
}

// The shape the next image will have, for the progress card and its frame.
function targetRatio() {
  const exactMatch = page.el.sizeSelect.value === 'match' && matchesFirstReferenceDimensions();
  const reference = exactMatch ? firstReference() : lastReference();
  const referenceRatio = reference && reference.width ? reference.width / reference.height : 1;
  if (followsReference()) return referenceRatio;
  const current = currentOption();
  return current ? current.width / current.height : referenceRatio;
}

// ---- Count, steps, seed ------------------------------------------------------
// Whether several images are edited one at a time. The mode declares the choice at all, and
// the control says which way it is set, so a mode without the declaration is composed, always.
function chosenEach() {
  const choice = document.querySelector('#each-choice input[name=each_reference]:checked');
  // A drawn region is one more image of one run, so there is no batch to make: the mark goes
  // with the single-image edit, and the choice is out of force while it exists.
  if (page.region().count()) return false;
  return Boolean(currentMode().each_reference) && Boolean(choice) && choice.value === '1';
}

// Whether the page offers the choice at all, which it does not while a region is drawn.
function offersEach() {
  return Boolean(currentMode().each_reference) && !page.region().count();
}

// The choice goes, and the note with it, wherever the mode or the mark changes what is offered.
function renderEachChoice() {
  const offers = offersEach();
  document.getElementById('each-choice').hidden = !offers;
  document.getElementById('each-note').hidden = !offers;
  renderEachNote();
  renderEachRows();
}

// The images a run makes. The count is what each reference gets, so with one result per
// reference the run makes that many for every reference: three images and a count of two is
// six, which is what the button promises and what the server will spend.
function imageCount() {
  return clampCount() * (chosenEach() ? Math.max(1, page.references().length) : 1);
}

function renderEachNote() {
  const note = document.getElementById('each-note');
  if (!chosenEach()) {
    note.textContent = t('form.each.single');
    return;
  }
  // The same number the run button promises: the count is what each reference gets, so the
  // results are the count times the references, and the caption has to say the product.
  const results = imageCount();
  // The rewriter reads one picture at a time, so it can name the picture it read, and a
  // batch uses that: the rows below hold one instruction per image, each written from its own
  // picture. The box's words lead every image and a row joins them, which is how the marked
  // rows are composed too.
  const batched = eachOffered();
  note.textContent = plural(results, t('form.each.own'))
    + (batched ? ' ' + t('form.each.rows') : '');
}

// ---- One instruction for each image of a batch -------------------------------
// A batch applies one instruction to every image. The box holds it, and this holds
// what one image is asked instead, once a press has written it: the rewriter reads
// one picture at a time, so its answer can name that picture, and four pictures
// read at once come back as a paragraph about one of them.
let eachText = {};        // the place of a reference to the words that image is asked

// Whether the rows are in force: a batch of more than one image, which is the only
// case where one instruction per image means anything.
function eachOffered() {
  return chosenEach() && page.references().length > 1;
}

function eachLabel(place) {
  return t('form.each.rowLabel', {number: place + 1});
}

function setEachRow(place, text) {
  eachText[place] = text;
  const field = document.querySelector('#each-rows [aria-label="' + eachLabel(place) + '"]');
  if (!field) return;
  field.value = text;
  growField(field);
}

// One instruction out of two: the words in the box, closed as a sentence, then what that
// image's own row says. This is how the mark path composes them, where the box's words lead
// and each marked area's row follows. A trailing row joins the sentence rather than standing
// beside it, and either half may be empty and write nothing.
function withRow(lead, row) {
  const said = lead.trim();
  const own = row.trim();
  if (!said) return own;
  if (!own) return said;
  return (/[.!?。！？]$/.test(said) ? said : said + '.') + ' ' + own;
}

// What each image of a batch is asked, in the order of the references. `asked` is the whole
// instruction that image's request carries, before the Look; `own` is the words that image
// was asked in its own right, which is its row, or the box's words for a row left empty.
// That second one is what the card hands back on Reuse prompt.
function eachPlan() {
  if (!eachOffered()) return [];
  const lead = page.el.promptInput.value.trim();
  return page.references().map(function (_, place) {
    const row = (eachText[place] || '').trim();
    return { asked: withRow(lead, row), own: row || lead };
  });
}

// Whether every image of the batch carries words of its own, which is a whole instruction with
// nothing in the box. A batch of rows is the case a marked run already allows, so the run is
// offered there too, and a row still left empty holds the run back.
function eachCarries() {
  return eachOffered() && page.references().every(function (_, place) {
    return (eachText[place] || '').trim();
  });
}

function eachRow(place) {
  const row = document.createElement('div');
  row.className = 'each-row';
  const reference = page.references()[place];
  if (reference) {
    // The picture itself is the row's name: four images of a batch are told apart by
    // looking at them, and a number would only be a place in a list.
    const thumb = document.createElement('img');
    thumb.className = 'each-thumb';
    thumb.alt = '';
    thumb.src = studioImageDataUrl(reference.b64);
    row.append(thumb);
  }
  const input = document.createElement('textarea');
  input.rows = 1;
  input.value = eachText[place] || '';
  input.setAttribute('aria-label', eachLabel(place));
  input.addEventListener('input', function () {
    eachText[place] = input.value;
    growField(input);
    refreshForm();
  });
  row.append(input);
  return row;
}

// What tells one set of references from another, cheaply: the head of each picture and
// its length. A cancel puts the same references back, and this has to see that they are
// the same, so a run that is cancelled keeps the rows it was pressed for.
function referenceKey() {
  return page.references().map(function (reference) {
    return reference.b64.slice(0, 24) + reference.b64.length;
  }).join('|');
}

// The rows are rebuilt when the references change and not on every pass, so a rebuild
// never lands under the caret while a row is being typed in. Different images mean the
// rows were written from other pictures, so their words go with them: an instruction
// written for one image is not another image's.
function renderEachRows() {
  const rows = document.getElementById('each-rows');
  const offered = eachOffered();
  rows.hidden = !offered;
  if (!offered) return;
  const wanted = referenceKey();
  if (rows.dataset.wanted === wanted) return;
  if (rows.dataset.wanted) eachText = {};
  rows.dataset.wanted = wanted;
  rows.replaceChildren.apply(rows, page.references().map(function (_, place) { return eachRow(place); }));
  // A field measures itself off its own content, and it has none until it is in the page: a
  // textarea grown while it is still detached takes the height of nothing and is drawn as a
  // squashed line until someone types in it.
  rows.querySelectorAll('textarea').forEach(growField);
}

function growField(field) {
  field.style.height = 'auto';
  field.style.height = field.scrollHeight + 'px';
}

function countLimit() {
  const references = chosenEach() ? Math.max(1, page.references().length) : 1;
  return Math.min(page.maxBatch, Math.floor(page.batchLimit / references));
}

function clampCount() {
  const countInput = page.el.countInput;
  const value = Math.min(countLimit(), Math.max(1, parseInt(countInput.value, 10) || 1));
  countInput.value = value;
  document.getElementById('count-shown').textContent = '×' + value;
  page.el.countToggle.setAttribute('aria-label', plural(value, t('form.count.aria')));
  return value;
}

// The count is part of the run button, so it reads as "Generate ×2". The menu
// opens on the current count, marked with a check.
function openCount() {
  const menus = page.menus();
  const countMenu = page.el.countMenu;
  const current = clampCount();
  countMenu.replaceChildren();
  const help = document.createElement('p');
  help.className = 'control-help menu-help';
  help.id = 'count-help';
  help.textContent = t(editing() ? 'page.count.titleEdit' : 'page.count.title');
  countMenu.append(help);
  page.el.countToggle.setAttribute('aria-describedby', help.id);
  for (let count = 1; count <= countLimit(); count++) {
    const option = menus.menuItem('check', plural(count, t('form.count.option')), function () {
      page.el.countInput.value = count;
      clampCount();
      refreshForm();
      page.el.countToggle.focus();
    });
    option.setAttribute('role', 'menuitemradio');
    option.setAttribute('aria-checked', String(count === current));
    countMenu.append(option);
  }
  menus.toggleMenu(countMenu);
  if (!countMenu.hidden) countMenu.querySelector('[aria-checked=true]').focus();
}

// The advanced panel's own readouts belong to components/advanced-panel.js,
// which draws them from the store. Two things stay here. The reference
// strength is not part of that panel. And Clear is a real button, so it stays
// in the page's markup, where a screen reader and the keyboard reach it.
function renderStrength() {
  const steps = document.getElementById('steps').value;
  document.getElementById('strength-value').textContent =
    Number(document.getElementById('strength').value).toFixed(2);
  document.getElementById('strength-hint').textContent =
    t('form.strength.hint', {run: stepsToRun(), steps: steps});
}

// A result can outlive its gallery entry in a saved draft. Keep its seed with
// the reference, and compare digits exactly even beyond Number.MAX_SAFE_INTEGER.
function seedForEdit(entry) {
  const field = document.getElementById('seed');
  const value = field.value.trim();
  if (!currentMode().avoid_reference_seed) {
    if (!value) field.value = entry.seed;
  } else if ((!entry.backendId || entry.backendId === page.studio.backend.id)
      && /^\d+$/.test(value) && /^\d+$/.test(entry.seed) && BigInt(value) === BigInt(entry.seed)) {
    field.value = '';
  }
  refreshForm();
}

function replaysSeed(seed, count) {
  const each = chosenEach();
  const refs = page.references();
  return refs.some(function (ref, index) {
    if (ref.sourceBackend && ref.sourceBackend !== page.studio.backend.id) return false;
    if (!/^\d+$/.test(ref.sourceSeed)) return false;
    const offset = BigInt(ref.sourceSeed) - seed;
    return offset >= 0n && offset < BigInt(count) && (!each || Number(offset) % refs.length === index);
  });
}

function avoidSeedReplay(parameters) {
  if (!currentMode().avoid_reference_seed || String(parameters.seed || '').trim()) return;
  if (!page.references().some(ref => ref.sourceSeed != null)) return;
  // Keep the field random across runs, including if the random draw collides
  // with a reference later in a sequential batch.
  let seed = BigInt(crypto.getRandomValues(new Uint32Array(1))[0] % 1000000001);
  while (replaysSeed(seed, parameters.count)) seed = (seed + 1n) % 1000000001n;
  parameters.seed = String(seed);
}

function renderClearSeed() {
  const field = document.getElementById('seed');
  const value = field.value.trim();
  document.getElementById('clear-seed').hidden = !value;
  const warn = currentMode().avoid_reference_seed && /^\d+$/.test(value) && replaysSeed(BigInt(value), imageCount());
  document.getElementById('seed-replay').hidden = !warn;
  if (warn) field.setAttribute('aria-describedby', 'seed-replay-text');
  else field.removeAttribute('aria-describedby');
}

// mflux skips the start of the schedule for a starting image:
// init_time_step = max(1, int(steps * strength)). Only the rest runs.
function stepsToRun() {
  const steps = Number(document.getElementById('steps').value) || 0;
  const strength = Number(document.getElementById('strength').value) || 0;
  return steps - Math.max(1, Math.floor(steps * strength));
}

// ---- Estimate and the run button -----------------------------------------
// Cost, before you spend it. The backend gives seconds per step at one
// megapixel and how that grows with size; its adapter holds the measurements.
// A mode without an estimate shows no time.

// The mode's guidance scale, whichever of the two names it declares.
function scaleParam() {
  return paramSpec('cfg') ? 'cfg' : paramSpec('guidance') ? 'guidance' : '';
}

// A backend with a negative prompt runs the second pass only for a set
// negative: qwen21 at guidance 2.5 and a blank negative takes the time of
// guidance 1. A backend without one runs it for any guidance above 1.
function twoPass() {
  const id = scaleParam();
  if (!id || Number(document.getElementById(id).value) <= 1) return false;
  return !paramSpec('negative') || Boolean(negativeText());
}

// The key names every input the estimate scales by, so a rate learned for one shape is not
// reused for another. The reference aspect ratio is one of them, but only for a backend that
// charges for it: the constants then hold it through `per_reference_ratio`, and a square
// reference says nothing about the rate of a long one.
function costKey() {
  const model = estimateModel();
  const ratio = model && model.per_reference_ratio ? excessRatio() : 0;
  return page.studio.backend.id + ' ' + currentMode().id + ' ' + engineReferences() + ' images'
    + (ratio ? ' ratio ' + ratio : '')
    + (twoPass() ? ' two-pass' : '');
}

function estimateModel() {
  const mode = currentMode();
  return page.references().length && mode.reference_estimate ? mode.reference_estimate : mode.estimate;
}

// The images a run will carry: the references, and the mask when one is drawn.
// Each one is encoded and attended to, so the count is part of the cost.
function sentReferences() {
  return page.references().length + (page.region().count() ? 1 : 0);
}

// One more image costs more per step, by the factor the backend measured. It
// scales the constants only: a rate this device has shown already has the shape
// it was shown for, because the key carries the count.
// How many pictures one run of this form hands to the engine. A batch of one result each gives
// every run exactly one, so the mode's own growth for several references does not apply to it,
// and neither does the learned rate, which is learned per reference count.
function engineReferences() {
  return chosenEach() ? 1 : sentReferences();
}

function referenceFactor(model) {
  const growth = model.per_reference
    ? 1 + model.per_reference * Math.max(0, engineReferences() - 1) : 1;
  return model.per_reference_ratio ? growth + model.per_reference_ratio * excessRatio() : growth;
}

// How far the pictures of one run are from square: the long side over the short side, less
// 1, summed. A batch of one result each carries one picture a run, so it takes the mean. A
// picture that did not load yet has no sides, and counts as square.
function excessRatio() {
  const pictures = page.references().filter((entry) => entry.width && entry.height);
  const excess = pictures.reduce((sum, entry) =>
    sum + Math.max(entry.width, entry.height) / Math.min(entry.width, entry.height) - 1, 0);
  return chosenEach() && page.references().length ? excess / page.references().length : excess;
}

function targetPixels() {
  if (followsReference()) return Math.pow(editResolution(), 2);
  const reference = firstReference();
  if (page.el.sizeSelect.value === 'match' && matchesFirstReferenceDimensions() && reference && reference.width && reference.height) {
    return reference.width * reference.height;
  }
  const current = currentOption();
  return current ? current.width * current.height : 1024 * 1024;
}

// The reference pixels one image attends to, for an engine that resizes each reference's
// short edge into the estimate's `reference_short_edge`. A batch of one result each carries
// one picture a run, so it takes the mean. A picture that did not load yet adds nothing.
function referencePixels(model) {
  if (!model || !model.reference_short_edge) return 0;
  const low = model.reference_short_edge[0];
  const high = model.reference_short_edge[1];
  const total = page.references().filter((entry) => entry.width && entry.height).reduce((sum, entry) => {
    const short = Math.min(entry.width, entry.height);
    const scale = Math.min(Math.max(short, low), high) / short;
    return sum + entry.width * entry.height * scale * scale;
  }, 0);
  return chosenEach() && page.references().length ? total / page.references().length : total;
}

// The pixels the step cost reads: the output's, and the references' for an engine that
// attends to them.
function costPixels() {
  return targetPixels() + referencePixels(estimateModel());
}

// Seconds per step for the form as it stands, from what this device has
// shown so far or else from the backend's constants.
function stepSeconds(estimate) {
  const costModel = estimate || estimateModel();
  if (!costModel) return 0;
  // The constant holds the passes it was measured with, so rescale it to the
  // passes the form asks for. A learned rate is already per pass count.
  const passes = (twoPass() ? 2 : 1) / (costModel.two_pass ? 2 : 1);
  const learned = page.learnedCost[costKey()];
  const cost = learned === undefined
    ? costModel.step_cost * passes * referenceFactor(costModel) : learned;
  return cost * Math.pow((targetPixels() + referencePixels(costModel)) / 1e6, costModel.exponent);
}

function estimate() {
  const count = imageCount();
  const images = count > 1 ? plural(count, t('form.count.option')) : '';
  const costModel = estimateModel();
  if (!costModel || !paramSpec('steps')) return images;
  // Every run of a one-each batch carries one reference, so the mode's own growth for several
  // references does not apply to any of them.
  const steps = Number(document.getElementById('steps').value) || 0;
  const measuredSteps = costModel.strength_scales_steps && page.references().length
    ? stepsToRun() : steps;
  const perStep = stepSeconds(costModel);
  // Each image pays the fixed cost of every reference it carries, such as its encode.
  const encode = count * (costModel.per_reference_seconds || 0) * engineReferences();
  const overhead = (costModel.overhead_per_image ? count * costModel.overhead : costModel.overhead) + encode;
  const time = t('form.estimate.about', {time: spell(count * measuredSteps * perStep + overhead)});
  return images ? t('form.estimate.both', {images: images, time: time}) : time;
}

// What stops a run, said on the button itself rather than as an error after.
// The mark component names a colour in the model's own words, so the sentence
// that names an area reads it back from the table the swatches use.
const AREA_NAMES = {
  red: 'image.region.colour.red', orange: 'image.region.colour.orange',
  green: 'image.region.colour.green', blue: 'image.region.colour.blue',
};

// The rows carry a marked colour as its hex; the sentence names it, so the name comes from
// the region's own palette and not from a second copy kept here.
function areaName(colour) {
  const name = page.region().name(colour) || colour;
  return AREA_NAMES[name] ? t(AREA_NAMES[name]) : name;
}

// A model switch keeps every picture, so a form can hold more than this mode takes. The run
// waits for the user to choose which go, rather than the page sending a subset. A rewrite
// sends the same pictures, so it waits for the same reason.
function pictureBlocker() {
  const held = heldReferences();
  if (held.length) return plural(held.length, t('form.reason.heldReferences')).replace('{mode}', held[0].heldLabel);
  const extra = page.references().length - (referenceLimit() || 0);
  if (extra <= 0) return '';
  return plural(extra, t(referenceLimit() ? 'form.reason.tooManyReferences' : 'form.reason.noReferencesHere'))
    .replace('{max}', String(referenceLimit() || 0));
}

function blocker() {
  const region = page.region();
  // A press writes into this form, and a run frees the rewriter the press is writing with:
  // `run_image_use_case` releases it, because the rewriter does not fit beside an engine. So
  // a run waits for the press. The keyboard shortcut obeys this for free, since it asks the
  // button's own disabled state.
  if (rewriteStage !== 'idle') return t('form.reason.rewrite');
  const pictures = pictureBlocker();
  if (pictures) return pictures;
  if (editing() && !page.references().length) return t('form.reason.noReference');
  // With a region marked, the per area rows are the prompt, so the field is not
  // asked for one.
  const regions = region.count();
  // An edit run may be driven by a Look pick alone, because the pick is the whole
  // instruction: a grade or a retouch sentence needs no typed words beside it. A
  // generate run still asks for the user's own words, since a pick there is a style
  // over a subject rather than an instruction. The sentence is what is read, not the
  // picked labels, so a pick that matches no option cannot pass this and then reach
  // the server as nothing.
  const picked = Boolean(lookText());
  // A batch whose every image carries words of its own is a whole instruction with nothing in
  // the box, the way a marked run's rows already are. One row still empty holds the run back
  // and says so, because that image would reach the server with no words at all.
  const carried = eachCarries();
  if (!regions && !carried && !page.el.promptInput.value.trim() && !(editing() && picked)) {
    if (eachOffered()) return t('form.reason.eachOrPrompt');
    return editing() ? t('form.reason.describe') : t('form.reason.prompt');
  }
  // The region token is not the user's to fill: the page replaces it with the
  // number of the image carrying the mask. Without a drawn region there is no
  // such image, so the run waits for one. With the tool off, the wait would never
  // end, so that case names the way out instead. A Look pick carries the token too:
  // a Retouch option names the area it wants, and it wants one just as much.
  const names = region.mentions(page.el.promptInput.value) || region.mentions(lookText());
  if (names && !regions) {
    return region.markable() ? t('form.reason.drawRegion') : t('form.reason.oneImage');
  }
  const typed = region.withoutMarker(page.el.promptInput.value);
  if (PLACEHOLDER.test(typed)) return t('form.reason.brackets');
  if (regions) {
    // The prompt may name the region itself, from the template, and then a row is a
    // second way to say the same thing rather than the only way. The page writes
    // whichever the user filled, and asks for a row only when nothing else says what
    // changes.
    const named = region.mentions(page.el.promptInput.value);
    const silent = region.colours().filter(function (colour) { return !region.text(colour).trim(); });
    // A pick names the change, so it takes the row's place: the sentence the page writes
    // carries the pick, and the row stays a second way to say the same thing.
    if (!named && silent.length && !picked) return t('form.reason.region', {area: areaName(silent[0])});
    // The page writes a sentence around the row, so a bare phrase is a fragment:
    // "to green" would read as "to green in the orange area of <image2>". A comma
    // means the row carries its own clause, and an instruction may open with a
    // preposition: "in the corner, add a lamp" is a whole one.
    const fragment = region.colours().filter(function (colour) {
      const typed = region.text(colour).trim();
      return /^(to|for|in|with|as)\b/i.test(typed) && typed.indexOf(',') < 0;
    });
    if (fragment.length) {
      return t('form.reason.wholeInstruction', {area: areaName(fragment[0])});
    }
  }
  return '';
}

// `busy()` is true for any image run, this tab's or another client's. This tab's own run
// draws the button itself, so only that one returns here. Another client's run says so:
// on a wide screen the panel notice is hidden, and the sub line is the reason left.
function renderRunButton() {
  if (page.busy() && !page.sharedBusy()) return;
  if (page.sharedBusy()) {
    page.el.go.disabled = true;
    page.el.goSub.textContent = t('form.busy.shared');
    return;
  }
  const reason = blocker();
  page.el.go.disabled = Boolean(reason);
  page.el.goSub.textContent = reason || estimate();
}

// A negative prompt works only through a guidance above 1, and the spec
// names the value it needs in `with_negative`. So when a negative prompt
// appears, the page raises the scale to that value. When it goes, the page
// puts the old value back, unless the scale was moved by hand in between.
// A scale moved below 1 by hand stays there, with a note.
let hadNegative = false;
let raisedFrom = null;    // the scale's value before the page raised it

// The negative the model gets: the typed one, then the avoid parts of the
// picked Looks. Only the typed one is the user's own text.
function typedNegative() {
  return paramSpec('negative') ? document.getElementById('negative').value.trim() : '';
}

function negativeText() {
  return [typedNegative(), lookAvoids()].filter(Boolean).join(', ');
}

function followNegative() {
  const id = scaleParam();
  const spec = id ? paramSpec(id) : null;
  const note = document.getElementById('negative-note');
  const wanted = Boolean(negativeText());
  if (!spec || spec.with_negative === null) {
    note.hidden = true;
    hadNegative = wanted;
    return;
  }
  const input = document.getElementById(id);
  if (wanted && !hadNegative && Number(input.value) < spec.with_negative) {
    raisedFrom = input.value;
    input.value = spec.with_negative;
  }
  if (!wanted && hadNegative && raisedFrom !== null && Number(input.value) === spec.with_negative) {
    input.value = raisedFrom;
  }
  if (!wanted) raisedFrom = null;
  hadNegative = wanted;
  note.hidden = !wanted;
  note.textContent = Number(input.value) > 1
    ? t('form.negative.scaled', {guidance: input.value})
    : t('form.negative.above');
}

// The field keeps the user's own text, as the prompt field does. What the
// Look adds shows under it, so the field never looks empty while a
// negative prompt is sent.
function renderNegativeLook() {
  const line = document.getElementById('negative-look');
  const avoids = lookAvoids();
  line.hidden = !avoids;
  line.textContent = avoids ? t('form.negative.look', {avoids: avoids}) : '';
}

function refreshForm() {
  document.querySelector('clipboard-paste[for="reference"]')?.setAttribute('context', 'image:' + (editing() ? 'edit' : 'generate'));
  page.region().preview();
  renderNegativeLook();
  // The negative raises the scale, so it runs before the fields are mirrored
  // and the panel draws the value the run will use.
  followNegative();
  renderStrength();
  renderClearSeed();
  pushForm();
  renderRunButton();
  renderRewriteButton();
  renderEachChoice();
  document.dispatchEvent(new CustomEvent('draft-change', {detail: 'image'}));
}

// Every field the drawn components read is mirrored into the store here, in
// one place, so a component redraws when a field of its own changes and
// nothing draws itself because something else happened to run first. The page
// still reads the fields straight from the DOM for its own work; the store is
// the components' copy. `negative` is the prompt the model will get, so a Look
// that adds an avoid part moves it.
function pushForm() {
  const store = page.store();
  if (!store) return;
  store.set('mode', editing() ? 'edit' : 'generate');
  store.set('size', page.el.sizeSelect.value);
  store.set('resolution', page.el.resolutionSelect.value);
  store.set('steps', document.getElementById('steps').value);
  store.set('guidance', document.getElementById('guidance').value);
  store.set('cfg', document.getElementById('cfg').value);
  store.set('seed', document.getElementById('seed').value);
  store.set('negative', negativeText());
}

// The references are an array the page mutates in place, so the store gets a
// copy: the store compares by identity, and a push that does not change it
// would leave the caption and the panel reading a stale list.
function pushReferences() {
  const store = page.store();
  if (!store) return;
  store.set('references', page.references().slice());
}

// The picks are an object the page mutates in place, so the store gets a copy
// for the same reason the references do. The Look trees redraw on it.
function pushLook() {
  const store = page.store();
  if (!store) return;
  store.set('looks', Object.assign({}, look));
}

// The gallery is an array the page mutates in place too, and the strip draws
// from the store, so it reaches the store as a copy for the same reason. The
// shown frame and the run state travel with it: a frame's waiting card and the
// frame in front of it are the same redraw.
function pushGallery() {
  const store = page.store();
  if (!store) return;
  store.set('gallery', page.gallery().slice());
  store.set('view', page.view());
  store.set('busy', page.busy());
}

function growPrompt() {
  const promptInput = page.el.promptInput;
  // Measure the words alone, so the CSS min-height is the one floor: 112 px at rest, 160 px
  // focused. An auto height reads the rows attribute, and a measure under the focused floor stays
  // as the box's height after the focus leaves.
  promptInput.style.minHeight = '0';
  promptInput.style.height = '0';
  const height = promptInput.scrollHeight + 2;
  promptInput.style.minHeight = '';
  promptInput.style.height = Math.min(height, 320) + 'px';
}

// Templates come from the backend, tuned on its model.
const PLACEHOLDER = globalThis.STUDIO_TEMPLATE_BLANK;

// The list is rebuilt on each open, because it follows the current mode. The
// header and the hint are not items, so arrow keys and Tab skip them.
function openTemplates() {
  navigate('controls');
  const menus = page.menus();
  const region = page.region();
  const templatesMenu = page.el.templatesMenu;
  templatesMenu.replaceChildren();
  const head = document.createElement('div');
  head.className = 'menu-head';
  head.textContent = editing() ? t('form.templates.head.edit') : t('form.templates.head.generate');
  templatesMenu.append(head);
  currentMode().templates.forEach(function (template) {
    // A template that names the region token needs the draw tool, so it is not
    // offered where the tool is off. With more than one reference there is no
    // print to draw on, and the run would wait for a region that cannot exist.
    if (region.mentions(template.text) && !region.markable()) return;
    const option = menus.menuItem('', template.display_name || template.name, function () { useTemplate(template.text); });
    const note = document.createElement('span');
    note.className = 'item-note';
    note.textContent = template.hint;
    option.querySelector('.item-text').append(note);
    templatesMenu.append(option);
  });
  const foot = document.createElement('div');
  foot.className = 'menu-foot';
  foot.textContent = t('form.templates.foot');
  templatesMenu.append(foot);
  menus.toggleMenu(templatesMenu);
}

function useTemplate(text) {
  navigate('controls');
  page.el.promptInput.value = text;
  growPrompt();
  refreshForm();
  page.el.promptInput.focus();
  selectPlaceholder(0);
}

// Selects the next {{blank}} at or after a position, so typing replaces
// it. Returns false when none is left, and Tab then moves focus as usual.
function selectPlaceholder(from) {
  const found = PLACEHOLDER.exec(page.el.promptInput.value.slice(from));
  if (!found) return false;
  page.el.promptInput.setSelectionRange(from + found.index, from + found.index + found[0].length);
  return true;
}

// ---- Look -------------------------------------------------------------------
// Each choice adds one sentence after the prompt, at run time only, so the
// prompt field keeps the user's own text and a pick stays one click to undo.
// The sentence shows under the field, and the caption shows it muted. The
// rows and their wording come from the backend, tuned on its model.
//
// The rows, the summary's read-back and the chips under the prompt are
// components/look-rows.js. The picks stay here, because the run posts them
// inside the prompt; the page mirrors them into the store, which is what
// redraws those trees. The door below hands over the rows and the pick.
let look = {};            // row name to the labels picked in it

function lookRows() {
  return currentMode().looks;
}

function lookText() {
  return lookRows().map(function (row) {
    const picked = row.options.find(function (option) { return (look[row.name] || []).includes(option[0]); });
    return picked ? picked[1] : '';
  }).filter(Boolean).join(' ');
}

function lookAvoids() {
  if (!paramSpec('negative')) return '';
  return lookRows().map(function (row) {
    const picked = (row.avoids || []).find(function (avoid) { return (look[row.name] || []).includes(avoid[0]); });
    return picked ? picked[1] : '';
  }).filter(Boolean).join(', ');
}

function lookLabels() {
  return lookRows().flatMap(function (row) { return look[row.name] || []; });
}

// ---- The video Look -------------------------------------------------------
// The same rows and the same component on a second board. The video mode is the page's, so
// the rows are read from the mode its switch has in force; Generate is the one that carries
// them. The picks are a second object: a video Look must not redraw the image board or
// travel in an image request.
let videoLook = {};

function videoModeId() {
  const checked = document.querySelector('#video-modes input:checked');
  return checked ? checked.value : 'generate';
}

function videoLookRows() {
  const capabilities = page.studio.video && page.studio.video.capabilities;
  const mode = ((capabilities && capabilities.modes) || [])
    .find(function (one) { return one.id === videoModeId(); });
  return (mode && mode.looks) || [];
}

function videoLookText() {
  return videoLookRows().map(function (row) {
    const picked = row.options.find(function (option) {
      return (videoLook[row.name] || []).includes(option[0]);
    });
    return picked ? picked[1] : '';
  }).filter(Boolean).join(' ');
}

function videoLookLabels() {
  return videoLookRows().flatMap(function (row) { return videoLook[row.name] || []; });
}

function pickVideoLook(row, label) {
  const had = (videoLook[row.name] || []).includes(label);
  videoLook[row.name] = had ? [] : [label];
  page.store().set('video-looks', Object.assign({}, videoLook));
  document.dispatchEvent(new CustomEvent('draft-change', {detail: 'video'}));
}

// A pick replaces the row's pick, so a second click on the chip in force
// takes it back off. The trees read it back through the store.
function pickLook(row, label) {
  const had = (look[row.name] || []).includes(label);
  look[row.name] = had ? [] : [label];
  pushLook();
  refreshForm();
}

// A copy of the picks if this mode offers every one of them, else null.
// Rows differ by mode, so a pick is matched by its row and label.
function picksHere(picks) {
  const fits = Object.keys(picks).filter(function (name) { return picks[name].length; })
    .every(function (name) {
      const row = lookRows().find(function (candidate) { return candidate.name === name; });
      return row && picks[name].every(function (label) {
        return row.options.some(function (option) { return option[0] === label; });
      });
    });
  return fits ? JSON.parse(JSON.stringify(picks)) : null;
}

// The prompt as the model gets it: the user's text, closed as a sentence,
// then the look.
function withLook(prompt) {
  const added = lookText();
  if (!added) return prompt;
  // A pick may be the whole instruction, and then nothing was typed beside it: a run
  // driven by a pick alone must not open on the full stop of a sentence that is not
  // there. It used to, and the model read a stray period before the instruction.
  if (!prompt.trim()) return added;
  return (/[.!?。！？]$/.test(prompt) ? prompt : prompt + '.') + ' ' + added;
}

// ---- LoRAs ------------------------------------------------------------------
// The picks are components/lora-picks.js's, which also draws the hidden field the
// form posts. The form tells it what the mode in force offers. The page calls them
// add-ons; LoRA is the API's word.
let loraDoor = null;

function renderLoras() {
  if (loraDoor) loraDoor.refresh('image');
  // The closed Advanced section names the add-ons in force.
  document.querySelectorAll('advanced-values').forEach(element => element.requestUpdate?.());
}

function loraPicks() {
  return loraDoor ? loraDoor.picks('image') : [];
}

function setLoraPicks(picks) {
  if (loraDoor) loraDoor.setPicks('image', picks || []);
}

function applyMode(preserveParams = false) {
  const form = page.el.form;
  rememberModeChoices(preserveParams);
  form.classList.toggle('mode-edit', editing());
  form.classList.toggle('mode-generate', !editing());
  page.el.promptInput.placeholder = currentMode().prompt_hint;
  page.el.templatesToggle.hidden = !currentMode().templates.length;
  document.getElementById('look').hidden = !currentMode().looks.length;
  // A mode that takes no picture, such as Generate on a model without a starting image,
  // shows no place to add one.
  // Pictures a model switch left on the form stay in sight, so they can be removed.
  document.getElementById('reference-field').hidden = !maxReferences() && !page.references().length;
  renderLoras();
  // The choice is drawn only where the mode declares it, and the caption says which way it is
  // set, so a mode that composes and nothing else never shows the control or its note.
  renderEachChoice();
  applyParams(preserveParams);
  // The verb on the run button follows the mode. The store carries the mode to
  // the button's labels; `refreshForm`, a few lines below in every switch,
  // mirrors it.
  hadNegative = false;
  raisedFrom = null;
}

// A mode the backend lacks stays in view, disabled, so the page keeps its shape. The reason
// is the tab's tip, and a sentence under the bar would push the form down. The mode bar's
// description carries the same words for a screen reader, in a node the eye does not see.
function setupModes() {
  const form = page.el.form;
  const unavailable = [];
  form.querySelectorAll('input[name=mode]').forEach(function (radio) {
    const spec = page.modes[radio.value];
    const label = form.querySelector('label[for=' + radio.id + ']');
    radio.disabled = !spec;
    delete label.dataset.tip;
    if (spec) {
      label.lastChild.textContent = spec.label;
      return;
    }
    label.dataset.tip = t('form.mode.missing', {
      backend: page.studio.backend.name, mode: label.textContent.trim().toLowerCase(),
    });
    unavailable.push(label.dataset.tip);
  });
  document.getElementById('image-mode-help').textContent = unavailable.join(' ');
  const first = form.querySelector('input[name=mode]:not(:disabled)');
  if (form.querySelector('input[name=mode]:checked').disabled) first.checked = true;
}

// ---- Rewrite -----------------------------------------------------------------
// The rewriter is a second model in the backend and it costs about 30s, so it
// is a button rather than something a run does on its own: the rewritten text
// lands in the box, where it can be read and edited before any image time is
// spent. It is offered only where the backend declares a rewriter for the mode
// on screen.
//
// One writer per sentence. This sends the words in the box, and nothing else. A
// Look sentence and a region row are the page's own: each one was sampled on the
// model before it was offered, so its wording is the measured part, and the run
// adds it once at submit. Sending the Look here as well reached the model twice,
// once written out by the rewriter and once verbatim beside it, and the card then
// named the Look under both of its own terms.
//
// A toggle that rewrote each run was tried first. It cannot be built this way:
// htmx handles the submit from a listener of its own, and a listener added
// later never gets to hold the request.
//
// The button is the job's only control, so it carries the job's state. The
// server splits a rewrite in two: `preparing` is the weight load, and `writing`
// starts at the first segment of the answer. A warm load is instant and a cold
// one is about a minute. Only `writing` has something a press can stop, so only
// `writing` offers Cancel.
const rewriteStages = {
  preparing: { key: 'form.rewrite.preparing' },
  writing: { key: 'form.rewrite.writing' },
  stopping: { key: 'form.rewrite.stopping' },
};
let rewriteStage = 'idle';
let rewritePoll = null;
// Which item of the press is being rewritten, so the readout can say where it is, and
// what the press in flight holds, so a row that changes under it cannot move the count.
let rewriteDone = 0;
let rewriteQueue = [];

// The text you typed before a rewrite replaced the box. Held apart so Reuse
// prompt hands back your own words and not the paragraph a model wrote.
let rewrittenFrom = null;


// What one press rewrites, in order: the words in the box, then the words in each
// marked area, in the order the areas were drawn. Each answer lands where its
// instruction lives, so nothing is written twice, and a marked run whose rows carry
// the whole instruction can be rewritten with the box empty.
//
// A batch is the other way round. It applies one instruction to every image, and the
// pictures are what differ, so the press writes one instruction for each image, from
// that image, and lands each answer in that image's own row. The box keeps the words
// that were typed in it: they are the instruction the rows are written from, and they
// stay the words of a run that was never pressed.
//
// The video workspace has one box and no rows, and a clip is one shot, so a press
// there is always one item.
function rewriteItems() {
  const items = [];
  if (video()) {
    if (document.getElementById('video-prompt').value.trim()) items.push({ kind: 'video' });
    return items;
  }
  if (eachOffered()) {
    page.references().forEach(function (_, place) {
      const text = (eachText[place] || '').trim() || page.el.promptInput.value.trim();
      if (text) items.push({ kind: 'image', place: place, text: text });
    });
    return items;
  }
  if (page.el.promptInput.value.trim()) items.push({ kind: 'prompt' });
  const region = page.region();
  region.colours().forEach(function (colour) {
    const text = region.text(colour).trim();
    if (text) items.push({ kind: 'row', colour: colour, text: text });
  });
  return items;
}

// The video workspace is offered the generate rewriter: a video is drawn from words,
// and the workspace's own picture is a frame the clip must hold rather than a picture
// the rewriter reads an instruction from. A backend with no generate rewriter offers
// the button nowhere, video included.
function rewriteOffered() {
  const modes = video() ? page.studio.video?.rewrite_modes : page.studio.rewrite_modes;
  return (modes || []).indexOf(video() ? 'generate' : currentMode().id) >= 0;
}


// Either run holds the one GPU, and the rewriter is a second model that fits beside
// neither, so a press waits for both. The page marks each run on the body, and reading
// those classes keeps this out of the runs' own start and stop paths.
function runInFlight() {
  return page.busy() || document.body.classList.contains('video-busy');
}

// Which verb shows is the DOM's and never the cascade's. The run button's labels
// follow the same rule: `hidden` picks the label. A stylesheet that never loads
// then leaves one verb in the button's name and not four run together.
function showRewriteVerb(button, stage) {
  button.querySelector('.rewrite-idle').hidden = stage !== 'idle';
  button.querySelector('.rewrite-preparing').hidden = stage !== 'preparing';
  button.querySelector('.rewrite-cancel').hidden = stage !== 'writing';
  button.querySelector('.rewrite-stopping').hidden = stage !== 'stopping';
}

function rewriteBlocker(items) {
  if (rewriteStage === 'preparing' || rewriteStage === 'stopping') return t(rewriteStages[rewriteStage].key);
  if (rewriteStage === 'writing') return '';
  if (page.sharedBusy()) return t('form.busy.shared');
  if (runInFlight()) return t('form.rewrite.waitRun');
  const pictures = video() ? '' : pictureBlocker();
  if (pictures) return pictures;
  return items.length ? '' : rewriteGuidance(items);
}

function renderRewriteButton() {
  // The card's own Edit this changes the form a rewrite writes into, so it reads this and
  // locks itself while a press runs. The run button waits for the same reason, through
  // `blocker`. The stage is asked to draw again for those changes, and only when the answer
  // changes.
  const writing = rewriteStage !== 'idle';
  if (document.body.classList.contains('rewriting') !== writing) {
    document.body.classList.toggle('rewriting', writing);
    renderRunButton();
    page.renderStage();
    // The video workspace's run button waits for a press the same way, and the page draws
    // that one from this class.
    page.syncVideoGenerate();
  }
  // One button per workspace, and only one of them is ever on screen. They carry the
  // same job, so they are drawn from the same state here rather than twice.
  const items = rewriteItems();
  const stage = rewriteStages[rewriteStage];
  const reason = rewriteBlocker(items);
  ['rewrite-toggle', 'video-rewrite-toggle'].forEach(function (id) {
    const button = document.getElementById(id);
    if (!button) return;
    button.hidden = !rewriteOffered();
    showRewriteVerb(button, rewriteStage);
    button.disabled = false;
    button.setAttribute('aria-disabled', String(Boolean(reason)));
    const help = document.getElementById(id + '-help');
    help.textContent = reason || (stage ? t(stage.key) : rewriteGuidance(items));
    // The line is the button's description either way. A blocked button's reason is not drawn:
    // a press says why. The guidance and a running rewrite's stage stay, because they tell
    // what a press will cost, such as one rewrite per image.
    const blocked = Boolean(reason) && !stage;
    // An empty box blocks with the guidance's own words. That line keeps its place undrawn,
    // so the first letter shows it without pushing the panel down.
    const unwritten = blocked && reason === rewriteGuidance(items);
    help.hidden = button.hidden || (blocked && !unwritten);
    help.classList.toggle('held', !button.hidden && unwritten);
    const room = document.getElementById(id + '-room');
    room.textContent = rewriteOtherLine(items);
    room.hidden = help.hidden;
    // With neither line shown, the cell goes too, or it keeps the field's gap for nothing.
    help.parentElement.hidden = help.hidden;
  });

}

// The other text the Rewrite line can hold, which only sizes the line's cell: the empty box's
// reason once there are words, and while the box is empty, the guidance its first words bring.
function rewriteOtherLine(items) {
  return items.length ? rewriteGuidance([]) : rewriteGuidance(firstWordItems());
}

// What the first words in the box make: one instruction per picture in a batch, else the prompt.
function firstWordItems() {
  if (video()) return [{kind: 'video'}];
  if (eachOffered()) return page.references().map(function (_, place) { return {kind: 'image', place: place}; });
  return [{kind: 'prompt'}];
}

// What the button promises, in the mode on screen. A generate run draws a picture and has
// no marked areas, so there the words in the box are the only thing a press can write out.
// A batch is the third case: the pictures differ, so the press writes one instruction for
// each of them, and one press over four images is four times the wait.
function rewriteGuidance(items) {
  if (video()) {
    return items.length
      ? t('form.rewrite.title.longer')
      : t('form.rewrite.title.empty');
  }
  if (items.length && items[0].kind === 'image') {
    return items.length === 1
      ? t('form.rewrite.title.imageOne')
      : t('form.rewrite.title.imageEach');
  }
  const hasItems = items.length > 0;
  if (hasItems) {
    return editing()
      ? t('form.rewrite.title.edit')
      : t('form.rewrite.title.longer');
  }
  return editing()
    ? t('form.rewrite.title.editEmpty')
    : t('form.rewrite.title.empty');
}

// What the rewriter reports is the page's only view of the job while the answer
// is still coming. The poll is a plain fetch and not htmx, so it stays out of
// the run's own request handling.
function pollRewriteState() {
  fetch('/rewrite/state').then(function (answer) { return answer.json(); }).then(function (state) {
    // A reply that arrives after the request settled or after a cancel press
    // describes a job this page is no longer holding.
    if (rewriteStage === 'idle' || rewriteStage === 'stopping') return;
    // The state only moves forward, from preparing to writing. A reply that
    // still says preparing must not take Cancel away from a job that is already
    // writing, and a reply that says idle before the request is even registered
    // must not move the button at all.
    if (state.stage === 'writing') {
      rewriteStage = 'writing';
      renderRewriteButton();
    }
    rewritePoll = setTimeout(pollRewriteState, 400);
  }).catch(function () {
    // The rewriter's own answer decides when the panel is released, so a state
    // that cannot be read needs no retry: the job settles on its own and the
    // button takes the release with it.
  });
}

function stopRewritePoll() {
  if (rewritePoll === null) return;
  clearTimeout(rewritePoll);
  rewritePoll = null;
}

// The press that starts a job, and the whole of it: the box's words first when there
// are any, then each marked area's own words. The panel is held across all of them, and
// the poll runs until the request settles, whichever way it settles. A cancel stops the
// press where it is: what is already written stays, and the areas after it are left as
// they were.
async function startRewrite() {
  const items = rewriteItems();
  if (!items.length) return;
  // A second press supersedes the answer the first one left on offer.
  page.hideSharedRewrite?.();
  rewriteQueue = items;
  rewriteStage = 'preparing';
  rewriteDone = 0;
  holdPanel(t('form.hold.rewrite'), true);
  renderRewriteButton();
  pollRewriteState();
  for (const item of items) {
    let result;
    try {
      result = item.kind === 'video' || item.kind === 'prompt' ? await rewritePrompt()
        : item.kind === 'image' ? await rewriteImage(item)
          : await rewriteRow(item);
    } catch (error) {
      page.notify('error', t('form.rewrite.failed', {message: error.message}));
      break;
    }
    if (result && result.cancelled) break;
    rewriteDone += 1;
    renderRewriteButton();
  }
  stopRewritePoll();
  rewriteStage = 'idle';
  rewriteQueue = [];
  rewriteDone = 0;
  holdPanel(t('form.hold.rewrite'), false);
  renderRewriteButton();
}

// A cancel press. The panel is released by the rewrite's own answer and not by
// this request, because the rewriter can be mid-segment when the cancel lands.
function cancelRewrite() {
  rewriteStage = 'stopping';
  stopRewritePoll();
  renderRewriteButton();
  fetch('/rewrite/cancel', { method: 'POST' }).catch(function () {
    // The rewrite's own answer releases the panel, so a cancel that never lands
    // needs no report: the button leaves Stopping… when the job stops.
  });
}

// One question to the rewriter, and its answer. The pictures the run carries go with
// it, and not the mask: the mask is a technical picture, and the rewriter is asked
// about the scene. A caller that names its own pictures is asking about those alone,
// which is how one image of a batch gets an instruction that names it.
//
// Video uses its native LTX enhancer. Keyframes select its image-to-video wording;
// this MLX enhancer does not inspect their pixels. The workspace also prevents
// an image ratio suggestion from changing video geometry.
async function askRewriter(prompt, pictures) {
  const inVideo = video();
  const images = pictures || page.references().map(function (reference) { return reference.b64; });
  const body = new URLSearchParams();
  body.set('mode', inVideo ? 'generate' : currentMode().id);
  body.set('workspace', inVideo ? 'video' : 'image');
  body.set('prompt', prompt);
  body.set('references', JSON.stringify(inVideo ? page.videoReferences() : images));
  const answer = await document.getElementById('model-download').post('/rewrite', { method: 'POST',
    headers: {'X-Studio-Client': page.clientId, 'X-Studio-Library': page.libraryId}, body: body });
  const text = await answer.text();
  let result = null;
  try {
    result = JSON.parse(text);
  } catch (error) {
    // A proxy's HTML error page is not a message for the person who pressed Rewrite.
    result = null;
  }
  if (!result) throw new Error(t('form.error.rewriteUnavailable'));
  if (!answer.ok || result.error) throw new Error(refusal(result.error_code, result.error_values, result.error) || t('form.error.rewriteUnavailable'));
  return result;
}

// The box's own words, written out at length. A cancelled rewrite answers with no
// prompt, so nothing here is applied: the box keeps the words the user typed and
// `rewrittenFrom` stays as it was.
//
// The video workspace's one item is its own prompt box, and the press there writes
// back into it alone. `rewrittenFrom` is not kept for a video: that field is what the
// stage's own Reuse prompt hands back, and a video output's Reuse prompt restores the
// words its run sent, which are these.
async function rewritePrompt() {
  const inVideo = video();
  const promptInput = inVideo ? document.getElementById('video-prompt') : page.el.promptInput;
  const typed = promptInput.value.trim();
  const result = await askRewriter(typed);
  if (result.cancelled) return result;
  if (inVideo) {
    promptInput.value = result.prompt;
    // The page syncs the video's run button and its frame count off this event, so the
    // box is asked for one rather than the page being reached into.
    promptInput.dispatchEvent(new Event('input', { bubbles: true }));
    page.rewriteApplied?.('video');
    return result;
  }
  rewrittenFrom = typed;
  promptInput.value = result.prompt;
  growPrompt();
  // A shape the rewriter suggested is applied, so the run renders what it
  // described. It arrives as one of this mode's own sizes, or as nothing.
  if (result.size) setSelect(page.el.sizeSelect, result.size);
  refreshForm();
  page.rewriteApplied?.('image');
  return result;
}

// One marked area's own words, written out at length. The row is the user's own
// instruction, so the answer goes back into that row: the box keeps the words that
// were typed in it, and each sentence has one writer. A shape the rewriter named is
// not applied here, because an edit takes the shape of the picture it changes.
async function rewriteRow(item) {
  const result = await askRewriter(item.text);
  if (result.cancelled) return result;
  page.region().setRow(item.colour, result.prompt.trim());
  refreshForm();
  return result;
}

// One image's own words, for a batch: the rewriter is given that picture alone, so its
// answer can name what is in it. The answer lands in that image's row and nowhere else,
// and the box keeps the words the rows were written from.
async function rewriteImage(item) {
  const reference = page.references()[item.place];
  const result = await askRewriter(item.text, reference ? [reference.b64] : []);
  if (result.cancelled) return result;
  setEachRow(item.place, result.prompt.trim());
  refreshForm();
  return result;
}

// ---- The panel the two jobs hold ---------------------------------------------
// A run and a rewrite both hold the panel still: the inputs carry the values the
// job is using, so changing one mid-flight would leave the card disagreeing with
// what was actually sent. Each locked control says which job holds it. The locks
// nest, because a rewrite can finish while a run is starting.
//
// The Run button is never locked: during a run it is Cancel, and locking it would
// trap the user with no way out.
//
// A run's reason is `shown` when the shared status bar already names that run. The bar
// sits above the stage on a wide screen, so there the notice drops those reasons, and the
// stylesheet hides a notice left with nothing else. On the phone the bar and the panel
// are different panes, so the notice keeps every reason.
const holds = new Map();
let held = [];

function holdPanel(reason, on, shown = false) {
  if (on) holds.set(reason, shown);
  else holds.delete(reason);
  const notice = document.getElementById('panel-notice');
  notice.replaceChildren(...Array.from(holds, function ([text, inBar], index) {
    const part = document.createElement('span');
    part.textContent = (index ? ' ' : '') + text;
    part.classList.toggle('named-by-bar', inBar);
    return part;
  }));
  notice.hidden = !holds.size;
  if (holds.size && !held.length) applyHold();
  else if (!holds.size && held.length) releaseHold();
  holdPrompts(holds.has(t('form.hold.rewrite')));
}

// The prompt boxes take typing while a run goes, by the user's decision of 2026-12-11: the
// run already took its words, and the run button still waits, so runs go one at a time. A
// rewrite writes into the box itself, so only a rewrite holds them.
const PROMPT_BOXES = ['prompt', 'video-prompt'];
let promptsHeld = false;

function holdPrompts(on) {
  if (on === promptsHeld) return;
  promptsHeld = on;
  page.el.form.dataset.promptHeld = String(on);
  PROMPT_BOXES.forEach(function (id) {
    const box = document.getElementById(id);
    box.readOnly = on;
    if (on) box.setAttribute('aria-disabled', 'true');
    else box.removeAttribute('aria-disabled');
  });
}

// `disabled` is the obvious way to hold a field and it is the wrong one: the
// browser leaves a disabled field out of the form it submits, so a panel locked
// that way once arrived at the server with no prompt, no mode and no size.
// `readonly` keeps the value in the request, and a pointer-events block covers
// the controls readonly cannot reach, which is the selects and the buttons.
// Neither stops a key, and neither tells a screen reader, so each held control is also
// `aria-disabled`, and the ones readonly cannot hold leave the tab order.
function holdControl(control, kind) {
  held.push([control, kind, control.getAttribute('aria-disabled'), control.getAttribute('tabindex')]);
  control.setAttribute('aria-disabled', 'true');
  if (kind === 'pointer') control.setAttribute('tabindex', '-1');
}

function restoreAttribute(control, name, value) {
  if (value === null) control.removeAttribute(name);
  else control.setAttribute(name, value);
}

function applyHold() {
  held = [];
  page.el.form.dataset.panelHeld = 'true';
  page.el.form.querySelectorAll('input, textarea, select, button, #refs [role=button]').forEach(function (control) {
    // The Run button is Cancel while a run is going, and each rewrite button is
    // Cancel while its own rewrite is writing, so holding any of them would trap the
    // user with no way out. Rewrite also stays reachable to explain why it must wait.
    if (
      control.id === 'go' || control.id === 'rewrite-toggle'
      || control.id === 'video-generate' || control.id === 'video-rewrite-toggle'
      || PROMPT_BOXES.indexOf(control.id) >= 0
    ) return;
    const text = control.tagName === 'TEXTAREA' || (control.tagName === 'INPUT' && control.type === 'text');
    if (text) {
      if (control.readOnly) return;
      control.readOnly = true;
      holdControl(control, 'readOnly');
    } else {
      control.style.pointerEvents = 'none';
      holdControl(control, 'pointer');
    }
  });
}

function releaseHold() {
  delete page.el.form.dataset.panelHeld;
  held.forEach(function (entry) {
    const control = entry[0];
    if (entry[1] === 'readOnly') control.readOnly = false;
    else control.style.pointerEvents = '';
    restoreAttribute(control, 'aria-disabled', entry[2]);
    restoreAttribute(control, 'tabindex', entry[3]);
  });
  held = [];
  // The page's own rules decide which controls stay disabled, so they are asked
  // again rather than trusting the state this put back.
  refreshForm();
}

const handle = {
  updateCapabilities: function (capabilities) {
    page.maxBatch = capabilities.max_batch;
    page.studio.modes = capabilities.modes;
    if (!page.modes[editing() ? 'edit' : 'generate']) document.getElementById('mode-generate').checked = true;
    page.el.form.querySelectorAll('[name="size"], [name="resolution"]').forEach(function (select) {
      select.replaceChildren();
      fillSelect(select, select.name);
    });
    setupModes();
    readSizes();
    applyMode();
    look = picksHere(look) || {};
    pushForm();
    pushLook();
    refreshForm();
    redrawSizes();
  },
  observeMode: function (mode) {
    const radio = page.el.form.querySelector('input[name=mode][value="' + mode + '"]');
    if (!radio || radio.checked || !page.modes[mode]) return;
    radio.checked = true;
    applyMode(true);
    renderStrength();
    pushForm();
    renderRunButton();
    renderRewriteButton();
  },
  holdPanel: holdPanel,
  editing: editing,
  currentMode: currentMode,
  paramSpec: paramSpec,
  maxReferences: maxReferences,
  scaleParam: scaleParam,
  spell: spell,
  lastReference: lastReference,
  addReference: addReference,
  probeSize: probeSize,
  renderReferences: renderReferences,
  reserveReferenceIds: function (references) {
    references.forEach(reference => { nextReferenceId = Math.max(nextReferenceId, Number(reference.id.split('-').at(-1)) + 1 || 1); });
  },
  eachText: function () { return structuredClone(eachText); },
  setEachText: function (words) {
    eachText = structuredClone(words);
    const rows = document.getElementById('each-rows');
    delete rows.dataset.wanted;
    renderEachRows();
  },
  videoLook: function () { return structuredClone(videoLook); },
  setVideoLook: function (picks) { videoLook = picks; page.store().set('video-looks', structuredClone(picks)); },
  look: function () { return look; },
  setLook: function (picks) { look = picks; pushLook(); },
  lookRows: lookRows,
  lookText: lookText,
  lookAvoids: lookAvoids,
  videoLookText: videoLookText,
  videoLookLabels: videoLookLabels,
  lookLabels: lookLabels,
  pickLook: pickLook,
  picksHere: picksHere,
  withLook: withLook,
  imageCount: imageCount,
  seedForEdit,
  avoidSeedReplay,
  eachPlan: eachPlan,
  typedNegative: typedNegative,
  negativeText: negativeText,
  rewrittenFrom: function () { return rewrittenFrom; },
  currentOption: currentOption,
  setSelect: setSelect,
  followsReference: followsReference,
  editResolution: editResolution,
  targetRatio: targetRatio,
  costPixels: costPixels,
  costKey: costKey,
  estimateModel: estimateModel,
  stepSeconds: stepSeconds,
  estimate: estimate,
  refreshForm: refreshForm,
  pushForm: pushForm,
  pushReferences: pushReferences,
  pushLook: pushLook,
  pushGallery: pushGallery,
  renderRunButton: renderRunButton,
  renderRewriteButton: renderRewriteButton,
  applyParams: applyParams,
  clampCount: clampCount,
  growPrompt: growPrompt,
  pushLook: pushLook,
  openTemplates: openTemplates,
  // The doors of the components the form is drawn from. Each one hands over what
  // the component cannot read for itself, and the form is the only one that has
  // all of it.
  useStore: function () {
    pushForm();
    pushReferences();
    pushLook();
    pushGallery();
  },
  useSizeChips: function (detail) {
    detail.configure({
      sizes: sizeOptions,
      ratios: ratios,
      resolutions: resolutionOptions,
      matchMegapixels: matchMegapixels,
      matchesFirstReferenceDimensions: matchesFirstReferenceDimensions,
      firstReference: firstReference,
      setSelect: setSelect,
      sizeSelect: page.el.sizeSelect,
      resolutionSelect: page.el.resolutionSelect,
      currentOption: currentOption,
      editResolution: editResolution,
      followsReference: followsReference,
      lastReference: lastReference,
      editing: editing,
    });
  },
  useAdvanced: function (detail) {
    detail.configure({
      scaleParam: scaleParam,
      addOns: function () { return loraDoor && loraPicks().length ? loraDoor.summary('image') : ''; },
    });
  },
  useLoraPicks: function (detail) {
    loraDoor = detail;
    detail.configure('image', {
      offer: function () { return currentMode().loras || []; },
      max: function () { return currentMode().max_loras || 0; },
      held: function () { return ''; },
      changed: function () { refreshForm(); renderLoras(); },
    });
    renderLoras();
  },
  loraPicks: loraPicks,
  setLoraPicks: setLoraPicks,
  useLookRows: function (detail) {
    detail.configure({
      form: 'image',
      scope: function () { return document.getElementById('look'); },
      fields: ['looks'],
      mode: function () { return page.store().get('mode'); },
      rows: lookRows,
      picks: function () { return look; },
      text: lookText,
      avoids: lookAvoids,
      labels: lookLabels,
      pick: pickLook,
    });
    detail.configure({
      form: 'video',
      scope: function () { return document.getElementById('video-look'); },
      fields: ['video-looks'],
      mode: function () { return 'generate'; },
      rows: videoLookRows,
      picks: function () { return videoLook; },
      text: videoLookText,
      avoids: function () { return ''; },
      labels: videoLookLabels,
      pick: pickVideoLook,
    });
  },
  useReferences: function (detail) {
    detail.configure({
      limit: maxReferences,
      remove: function (index) {
        page.references().splice(index, 1);
        renderReferences();
      },
    });
  },
};

function wire() {
  const el = page.el;
  fillSelect(el.sizeSelect, 'size');
  fillSelect(el.resolutionSelect, 'resolution');
  readSizes();

  el.referenceInput.addEventListener('change', function (event) {
    const importing = addFiles(el.referenceInput.files);
    event.detail?.waitUntil?.(importing);
    el.referenceInput.value = '';
  });
  el.refsZone.addEventListener('click', function () { el.referenceInput.click(); });
  // Only the zone's own button parts open the chooser. A key on a thumbnail's remove
  // button bubbles here too, and must still remove that image.
  el.refsZone.addEventListener('keydown', function (event) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    // A run holds the references, and a picture that renders during the hold is not in it.
    if (el.form.dataset.panelHeld === 'true') return;
    if (!event.target.closest('#refs-empty, .add-tile, #refs-note[role=button]')) return;
    event.preventDefault();
    el.referenceInput.click();
  });
  el.refsZone.addEventListener('dragover', function (event) {
    event.preventDefault();
    el.refsZone.classList.add('over');
  });
  el.refsZone.addEventListener('dragleave', function () { el.refsZone.classList.remove('over'); });
  el.refsZone.addEventListener('drop', function (event) {
    event.preventDefault();
    el.refsZone.classList.remove('over');
    addFiles(event.dataTransfer.files);
  });
  document.addEventListener('paste', function (event) {
    if (document.getElementById('form').dataset.mediaMode !== 'image') return;
    const files = event.clipboardData ? event.clipboardData.files : [];
    const images = Array.from(files || []).filter(isImageFile);
    if (!images.length) return;  // a text paste goes to the field as usual
    event.preventDefault();
    addFiles(images);
  });
  document.getElementById('clear-reference').addEventListener('click', function () {
    page.setReferences([]);
    renderReferences();
  });

  el.countToggle.addEventListener('click', openCount);
  document.getElementById('seed-randomize').addEventListener('click', function () {
    document.getElementById('clear-seed').click();
    document.querySelector('#advanced > summary').focus();
  });
  document.getElementById('clear-seed').addEventListener('click', function () {
    document.getElementById('seed').value = '';
    refreshForm();
  });

  el.templatesToggle.addEventListener('click', function () {
    if (el.templatesMenu.hidden) openTemplates(); else page.menus().closeMenus();
  });
  el.promptInput.addEventListener('keydown', function (event) {
    if (event.key !== 'Tab' || event.shiftKey) return;
    if (selectPlaceholder(el.promptInput.selectionEnd)) event.preventDefault();
  });
  el.form.addEventListener('input', refreshForm);
  el.form.addEventListener('change', refreshForm);
  el.promptInput.addEventListener('input', growPrompt);
  el.promptInput.addEventListener('editor-collapse', growPrompt);

  el.form.querySelectorAll('input[name=mode]').forEach(function (radio) {
    radio.addEventListener('change', function () {
      applyMode(true);
      openModeChoices();
      page.menus().closeMenus();
      // Keep the current references and settings. A mode can hide an input, but switching
      // back must show the value the person entered.
      pushLook();
      growPrompt();
      renderReferences();
      // The run in flight is not this form's, so its frame stays as it is.
      if (page.view() !== 'progress') page.renderStage();
    });
  });

  document.getElementById('each-choice').addEventListener('change', renderEachChoice);

  // Native disabled would swallow the tap before it can explain why Rewrite must wait.
  ['rewrite-toggle', 'video-rewrite-toggle'].forEach(function (id) {
    document.getElementById(id).addEventListener('click', function () {
      if (rewriteStage === 'writing') { cancelRewrite(); return; }
      const reason = rewriteBlocker(rewriteItems());
      if (reason) {
        renderRewriteButton();
        page.notify('info', reason);
        return;
      }
      startRewrite();
    });
  });

  // The prompt box carries an instruction the button depends on, so its state is
  // refreshed as it is typed. refreshForm already runs on input for other reasons.
  el.promptInput.addEventListener('input', function () {
    rewrittenFrom = null;   // typing again is your own words, not the rewrite's
    page.hideSharedRewrite?.('image');
    renderRewriteButton();
  });

  // The video prompt's box is page.html's own field, and the page listens on it to sync
  // the video run button. The rewrite reads the same box for its own state, so it draws
  // from the same event: once when the box is typed in, and once when a press writes into
  // it, which is the event the press raises for the page. Typing after a press is your own
  // words again, so the next run lengthens them rather than leaving them as they are.
  document.getElementById('video-prompt').addEventListener('input', renderRewriteButton);

  // Watching the class the page already sets for a run keeps this out of the run's
  // own start and stop paths, which are easy to get wrong.
  new MutationObserver(function () {
    holdPanel(t('form.hold.run'), page.busy(), true);
  }).observe(document.body, { attributes: true, attributeFilter: ['class'] });
}

document.dispatchEvent(new CustomEvent('form-ready', {
  detail: {
    configure: function (helpers) {
      Object.assign(page, helpers);
      wire();
      setupModes();
      // The form draws itself here. This module is evaluated before every other
      // and the draw needs no component's handle, so it is the slot in the load
      // the page's own startup took. The stage is the one thing that is not here
      // yet, and it asks for its own draw when it arrives.
      applyMode();
      pushLook();
      renderReferences();
      page.renderStrip();
      page.renderStage();
      renderRewriteButton();
      return handle;
    },
  },
}));
