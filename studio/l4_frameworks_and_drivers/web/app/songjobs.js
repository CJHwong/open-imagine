// Song and sound jobs. The page's job runner calls these the way it calls its own.
import * as store from './store.js';
import {SHEET, coverImagePrompt, coverPrompt, mashup} from './score.js';
import {cutSound, joinSounds} from './sound.js';

/** The score and the files that came with a song. Taken before the server's copy is deleted. */
export async function notesOf(operation, studio, abc = '') {
  try {
    const {score, metadata = {}} = await (await studio(`operations/${operation}/metadata`)).json();
    return {score: score || abc || '', session: metadata.session_id || '', plan: metadata.plan || null, files: (metadata.artifacts || []).filter(file => typeof file.name === 'string' && typeof file.base64 === 'string').map(file => ({name: file.name.split(/[\\/]/).at(-1), type: file.content_type || 'application/octet-stream', base64: file.base64}))};
  } catch (error) { console.warn('No score came with this song:', error.message); return {score: abc || ''}; }
}
export const songJobs = ({step, bodyOf, bytes, Refused}) => ({
  async compose(job, wish, used) {
    await step(job, 'main', 'Writing the notes', () => bodyOf(wish, used));
    const {score} = job.steps.main.notes || {};
    if (!score) throw new Refused('No notes came back. Try again, or pick another model.');
    return new Blob([score], {type: SHEET});
  },
  render: (job, wish, used) => step(job, 'main', 'Playing the notes', () => bodyOf({...wish, options: {...wish.options, abc: used[0].item.score}}, [])),
  mash: (job, wish, used) => step(job, 'main', 'Playing them together', () => bodyOf({...wish, options: {...wish.options, abc: mashup(used[0].item.score, used[1].item.score)}}, [])),
  retake: (job, wish) => step(job, 'main', 'Playing it again from there', () => ({kind: 'music', backend: wish.model, mode: 'retake', seed: wish.seed, ...wish.options})),
  async art(job, wish) {
    const song = await store.get('items', wish.song);
    if (!song) throw new Refused('The song has been removed.');
    let words = coverPrompt(song);
    if (song.recipe?.lyrics?.trim()) try {   // a writing model turns the lyrics into one image, when there is one
      const brief = JSON.parse(await (await step(job, 'brief', 'Thinking of an image', () => ({kind: 'rewrite', workspace: 'image', backend: wish.model, mode: 'generate', prompt: words}))).text());
      if (brief.prompt?.trim()) words = coverImagePrompt(brief.prompt);
    } catch (error) { if (!(error instanceof Refused)) throw error; console.warn('The cover uses the lyrics as they are:', error.message); }
    const first = JSON.parse(await (await step(job, 'main', 'Painting the cover', () => ({kind: 'image', backend: wish.model, mode: 'generate', prompt: words, count: 1, seed: wish.seed, ...wish.options}))).text()).images[0];
    await store.put('items', {...await store.get('items', wish.song), art: job.id});
    return bytes(first.png_base64, 'image/png');
  },
  trimSound: (job, wish, used) => cutSound(used[0].item.blob, wish.part),
  joinSound: (job, wish, used) => joinSounds(used.map(({item}) => item.blob)),
});
