// The sentence for a marked picture. Apart from marks.js, because a job is built where no page is drawn.
export const TOKEN = '[the region you marked]';   // a template's or a Look's way to say "the marked area"
export const COLOURS = {orange: [226, 118, 30], red: [226, 56, 31], green: [47, 158, 79], blue: [47, 111, 224]};   // colours a sentence can name
/** The marker of an area, as it stands in a person's words and in a recipe. The box shows it in the page's language. */
export const markerOf = name => `<${name} area>`;
export const bare = words => words.trim().replace(/[.。]+$/, '');   // the area's name still follows these words
// Measured on Qwen-Image-2.1-Turbo (docs/explanation/page.md): with "the orange area" alone, the new thing itself came out orange.
const place = (name, count) => `the place covered by the ${name} mark in <image${count}>`;
const NOTE = count => `The marks in <image${count}> only show places. Their colours are not part of the picture: give each new thing the colours described, or else its natural real-life colours.`;
/** The sentence the model reads. `count` is the number of the image that carries the mask. */
export function markedPrompt({lead, looks, areas}, count) {
  let said = [lead && `${bare(lead)}.`, looks].filter(Boolean).join(' ').replaceAll(TOKEN, `<image${count}>`);
  for (const name of Object.keys(COLOURS)) said = said.replaceAll(markerOf(name), ` ${place(name, count)} `);
  said = said.replace(/[^\S\n]+/g, ' ').replace(/ (?=[.,!?;])/g, '').replace(/\n/g, '. ').replace(/([.!?])\s*\. /g, '$1 ').replace(/ +/g, ' ').trim();
  const clauses = areas.filter(area => area.words).map(area => `${bare(area.words)} in ${place(area.name, count)}`);
  return `${said ? `${said} ` : ''}${clauses.length ? `${clauses.join('. ')}. ` : ''}${NOTE(count)} Keep the background and everything else unchanged.`;
}
