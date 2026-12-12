// A template marks each blank to fill as {{name}}. Square brackets stay free for the prompt,
// because some models read them as their own syntax. The server reads the same pattern
// (TEMPLATE_BLANK in studio/l1_entities/capabilities.py). The page's own script is a classic
// script, so the pattern lives on globalThis, beside the other shared page constants.
globalThis.STUDIO_TEMPLATE_BLANK = /\{\{([^{}\n]+)\}\}/;

// Every blank name the offered templates use: the English name, and each translated label,
// since a prompt shows a translated template in the reader's language.
globalThis.studioTemplateBlankNames = function (templates) {
  const names = new Set();
  const blanks = new RegExp(globalThis.STUDIO_TEMPLATE_BLANK.source, 'g');
  (templates || []).forEach(function (template) {
    for (const found of String(template.text || '').matchAll(blanks)) names.add(found[1]);
    (template.translations || []).forEach(function (translation) {
      (translation.placeholders || []).forEach(function (pair) { pair.forEach(name => names.add(name)); });
    });
  });
  return names;
};

// Templates marked their blanks as [name] before. A draft kept from then still holds them,
// and the run would now send "[surface]" to the model as words. A [name] that is a blank of an
// offered template becomes {{name}} again; any other bracket is the writer's own and stays.
globalThis.studioUpgradeDraftBlanks = function (text, names) {
  if (typeof text !== 'string' || !names.size) return text;
  return text.replace(/\[([^\[\]\n]+)\]/g, (whole, name) => (names.has(name) ? '{{' + name + '}}' : whole));
};
