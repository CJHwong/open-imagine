// UI copy for the components. The one implementation lives in the page's classic script,
// because the page's own inline script needs it at parse time; this module hands the same
// functions to the components. The server inlines the chosen table and, for a translated
// page, the English one, so a key no translator has reached yet falls back to real copy.

const {t, plural, number, date, locale, label} = window.studioI18n;
export {t, plural, number, date, locale, label};

// A refusal with a code reads in the page's language. Its English text is the API's, and the
// page falls back to it for a code it has no sentence for.
function settingName(id) {
  for (const key of ['run.field.' + id, 'label.param.' + id]) {
    const text = t(key);
    if (text !== key) return text;
  }
  return id;
}

export function refusal(code, values, english) {
  if (!code) return english;
  const key = 'error.' + code;
  const text = t(key, Object.assign({}, values, {setting: settingName(values?.setting)}));
  return text === key ? english : text;
}
