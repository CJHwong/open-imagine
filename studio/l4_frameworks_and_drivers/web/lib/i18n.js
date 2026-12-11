// UI copy for the components. The one implementation lives in the page's classic script,
// because the page's own inline script needs it at parse time; this module hands the same
// functions to the components. The server inlines the chosen table and, for a translated
// page, the English one, so a key no translator has reached yet falls back to real copy.

const {t, plural, number, date, locale, label} = window.studioI18n;
export {t, plural, number, date, locale, label};

// A refusal with a code reads in the page's language. Its English text is the API's, and the
// page falls back to it for a code it has no sentence for.
// A refusal names its setting by the word the form shows for it: a run field, a model setting
// or a template blank. cfg is the guidance scale under the engine's own id.
const SETTING_WORDS = {cfg: 'guidance'};
function settingName(id) {
  const word = Object.hasOwn(SETTING_WORDS, id) ? SETTING_WORDS[id] : id;
  for (const key of ['run.field.' + word, 'label.param.' + word, 'label.templatefield.' + word]) {
    const text = t(key);
    if (text !== key) return text;
  }
  return id;
}

// Only a value past the maximum carries the model's note on where a larger one fits.
const NOTED_CODES = new Set(['setting.range', 'setting.max']);

export function refusal(code, values, english) {
  if (!code) return english;
  const key = 'error.' + code;
  const text = t(key, Object.assign({}, values, {setting: settingName(values?.setting)}));
  if (text === key) return english;
  if (!values?.note || !NOTED_CODES.has(code)) return text;
  // The note is found by its key, as the voice form finds it, and its English is the fallback.
  const note = values.note_key ? label('limit', values.note_key, values.note) : values.note;
  return t('error.withNote', {message: text, note});
}
