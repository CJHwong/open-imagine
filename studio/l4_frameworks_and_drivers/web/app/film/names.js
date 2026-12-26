// People, places and things are tags in the words: <Mina>. The box shows the name. The model gets the name and the picture it stands for.
// What is saved in the project is what the model got, so an agent reads the same words as before.
const callOf = asset => asset.label || asset.id;
const labels = project => [...new Set(project.manifest.assets.map(callOf))].filter(Boolean).sort((one, two) => two.length - one.length);
const plain = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const anyOf = list => list.map(plain).join('|');
/** The names that are tags in the box. */
export const tagsOf = project => labels(project);
/** Words without tags, to read. */
export const bare = (project, text) => { const list = labels(project); return list.length ? (text || '').replace(new RegExp(`<(${anyOf(list)})>`, 'g'), '$1') : text || ''; };
/** Words for the model. `seen` is what goes along, in its order. `ahead` pictures come before it. */
export function sent(project, text, seen = [], ahead = 0, called = number => `<Picture ${number}>`) {
  const numbers = new Map();
  seen.forEach(({asset}, at) => numbers.set(callOf(asset), [...numbers.get(callOf(asset)) || [], called(ahead + at + 1)]));
  const tagged = [...numbers].reduce((words, [name, list]) => words.replaceAll(`<${name}>`, `${name} (${list.join(', ')})`), text);
  return bare(project, tagged);
}
const CAST = /^(.+?)(?: \([^()\n]*\))?(?: at the (?:start|end) of the shot)? is shown in <Picture (\d+)>(?:: .*)?$/;
const ADDED = [/^<Picture \d+>(?: and <Picture \d+>)+ show the same (?:person|place|thing), .*\.$/, /^During the shot .+ changes from <Picture \d+> to <Picture \d+>\.$/, /^Follow the movement and the camera of <Video 1>, and nothing else of it\.$/, /^The voice sounds like <Audio 1>\.$/, /^All Mandarin is spoken with a Taiwanese accent \(台灣腔國語\)\.$/];
/** An agent can write a prompt in the form the video model was trained on, under names such as `detailed_description:`. A person reads the scene and its sound. */
const FORM = /^([a-z]+(?:_[a-z]+)+): ?/gm;
function simple(text) {
  const heads = [...text.matchAll(FORM)];
  if (heads.length < 2) return text;
  const part = name => { const at = heads.findIndex(one => one[1] === name); return at < 0 ? '' : text.slice(heads[at].index + heads[at][0].length, heads[at + 1]?.index).trim(); };
  const scene = part('detailed_description') || part('integrated_multimodal_description'), sound = part('overall_soundscape');
  if (!scene) return text;
  return [scene.replace(/\[Shot 1\] ?/, '').replace(/\n+/g, ' '), sound && !/^N\/A/i.test(sound) ? `Sound: ${sound}` : ''].filter(Boolean).join('\n');
}
/** The words of a take as a person would write them. The sentences that say who is in which picture are left out, because every request gets them again. */
export function written(project, version) {
  const list = labels(project), text = simple(version?.prompt || ''), numbers = new Map(), told = new Set();
  if (!list.length) return text;
  (version.inputs || []).filter(one => one.use === 'image_reference').forEach((one, at) => { const asset = project.asset(one.asset_id); if (asset) numbers.set(at + 1, callOf(asset)); });
  const kept = text.split('\n').filter(line => {
    const [, name, number] = CAST.exec(line) || [];
    if (!list.includes(name)) return !ADDED.some(one => one.test(line));
    numbers.set(Number(number), name); told.add(name);
    return false;
  });
  let words = kept.join('\n').trim().replace(new RegExp(`(${anyOf(list)}) \\((?:(?:<Picture \\d+>|Image \\d+)(?:, )?)+\\)`, 'g'), '<$1>').replace(/<Picture (\d+)>/g, (all, number) => numbers.has(Number(number)) ? `<${numbers.get(Number(number))}>` : all);
  for (const name of told) if (!words.includes(`<${name}>`)) words = words.replace(new RegExp(`(?<![\\p{L}<])${plain(name)}(?![\\p{L}>])`, 'u'), `<${name}>`);
  return words;
}
