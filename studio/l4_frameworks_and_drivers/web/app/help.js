// What each setting is for, in a sentence a newcomer can act on. A model's own note is used where this list has none.
const FOR = {
  size: 'The shape of the result. The picture shown is only an example.', pixels: 'Width and height in pixels. Larger takes longer and shows more detail.', resolution: 'How big the result is. Match keeps the size of your picture.',
  each: 'Makes one result for every picture, instead of one from all of them.', num_frames: 'How long the clip is. A longer clip takes longer to make.', 'num_frames:Add': 'How much new footage to add to your clip.',
  length: 'The clip lasts as long as the recording.', include_audio: 'Makes sound together with the clip. Turn it off for a silent clip.',
  count: 'How many versions to make from the same words, so you can pick the best. More takes longer.', seed: 'A number that fixes the chance part. The same seed and settings make the same result. Leave it empty for something new each time.',
  steps: 'How many passes the model makes over the result. More takes longer and can add detail.', 'steps:fixed': 'How many passes the model makes over the result. This model always uses the same number.',
  guidance: 'How closely it follows your words. Lower leaves it more freedom, higher is stricter.', cfg: 'How closely it follows your words. Lower leaves it more freedom, higher is stricter.', cfg_scale: 'How closely it follows the style you describe. Lower leaves it more freedom, higher is stricter.',
  strength: 'How far to move from your picture. Low stays close to it, high keeps little of it.', negative: 'Things you do not want to see. This doubles the time.',
  voice: 'Who is speaking: age, tone, pace, accent. As much or as little as you like.', seconds: 'How long the recording is. Auto lets the words set the length.', ref_text: 'Exactly what is said in the recording. It helps the model copy the voice.',
  convert: 'This model can misread Traditional characters. Converting changes only how they are read. Your text stays as you wrote it.',
  'template-text': 'Puts a finished description in the box. You change the coloured parts.', 'template-voice': 'A ready-made voice description. You fill in the details.',
  looks: 'Adds words about style, light and camera to yours. Pick one in each group, or none.', styles: 'Adds words about the sound to yours. Pick one in each group, or none.',
  task: 'Ready-made edits for a recording. Or write the change yourself.', adapter: 'A ready-made change for the whole clip.', adapter_strength: 'How strong the effect is.', loras: 'Small add-ons that teach the model one style or skill.',
  result: 'A song you can play, or only its notes. Notes are quick to make and you can change them first.', duration: 'How long the song is, in seconds. Leave it empty and the model decides.', max_duration: 'The longest the song may be, in seconds. Useful when the length is left to the model.',
  bpm: 'Beats per minute. 70 is slow, 120 is a common pop beat, 170 is fast. Leave it empty and the model decides.', keyscale: 'The note the song feels at home on. Major often sounds bright, minor often sounds sad.', timesignature: 'Beats in each bar. 4 fits most pop, 3 gives a waltz.',
  language: 'The language of the singing, as a short code such as en or zh.', plan_caption: 'Say how the song grows. For example: a quiet start, then a big last chorus.', transcription_task: 'What to write down from the recording.',
  cot: 'Writes the melody and chords before it makes the sound. Music without lyrics needs a plan.', loop_depth: 'How many times the core of the model works on each step. 2 is usual. A change makes the model load again.',
  score_semitones: 'Moves your own score up or down. 12 semitones make one octave.', score_octaves: 'Moves your own score up or down by whole octaves.', abc: 'Write or paste notes in ABC, a way to type music as text. The song then follows these notes.',
  temperature: 'How varied the result is. Lower is steadier, higher brings more surprises.', top_p: 'Lower keeps to the most likely sounds. Higher lets rarer ones in.', top_k: 'How many options the model weighs at each moment. Lower is steadier, higher is more varied.',
  repetition_penalty: 'Higher repeats itself less.', penalty_window: 'How far back the model looks for repeats.', max_tokens: 'A safety limit, not a length. A song that reaches it is kept, but may lose its ending. Speech that reaches it stops with an error.',
};
export const helpOf = ({id, label, type, help}) => { const key = id.replace(/^sampling\./, ''); return FOR[`${key}:${label}`] || FOR[`${key}:${type}`] || FOR[key] || help || ''; };
export const SETTING = FOR;
export const SECTION = {
  Task: 'What to change in your recording.', Effect: 'A ready-made change for the whole clip.', Recording: 'About the recording you added.', Voice: 'Who is speaking and how.', Frame: 'The shape and size of the result, and how long it runs.', Music: 'What to make and how long it runs.',
  Style: 'How it should sound. Each pick adds words to yours.', Template: 'A finished description to start from.', Look: 'How it should look. Each pick adds words to yours.', Results: 'How many to make, and how to get the same one again.', Arrangement: 'Tempo, key and structure. Everything here can stay on Auto.',
  Quality: 'More detail or a shorter wait. The model\'s own values are a good start.', Score: 'Notes you bring yourself.', 'Fine tuning': 'How the model makes its choices. Most people never need this.', LoRAs: 'Small add-ons that teach the model one style or skill.',
};
export const RATIO = {
  '1:1': ['Square', 'Good for covers and profile pictures.'], '16:9': ['Wide', 'Fits screens, slides and most video sites.'], '9:16': ['Tall', 'Fills a phone held upright.'], '4:3': ['Classic', 'A little wide, like a tablet or an old television.'], '3:4': ['Portrait', 'A little tall. Good for people and posters.'],
  '3:2': ['Photo', 'Wide, the shape of most camera photos.'], '2:3': ['Print', 'Tall, like a photo print or a book cover.'], '21:9': ['Cinema', 'Very wide, like a film in a cinema.'], '9:21': ['Banner', 'Very tall and narrow.'],
};
/** The groups inside Look and Style. */
export const GROUP = {
  Medium: 'What it is made of: a photo, a painting, a drawing.', Film: 'The colours and grain of a real film stock.', Color: 'The range of colours.', Light: 'Where the light comes from and how soft it is.', Camera: 'Where the camera stands and which lens it has.', 'Room for text': 'Leaves an empty area where a title can go.',
  Realism: 'Natural skin and small flaws, so a person looks real.', Portrait: 'How a person sits or looks.', Atmosphere: 'The weather and the air in the scene.', Grade: 'The colour finish of the whole result.', Mix: 'What you hear in the clip.', Exposure: 'How bright the picture is.', 'White balance': 'Makes the light colder or warmer.',
  Lens: 'How the lens sees: how wide, and how blurred the background is.', Finish: 'A last touch, such as grain or dark corners.', Retouch: 'Small fixes to a face. Mark the area first.',
  Genre: 'The kind of music.', Mood: 'The feeling it should leave.', Instruments: 'The instrument in front.', Vocals: 'Who sings, or how.', Tempo: 'How fast it feels.', Production: 'The recorded sound of an era.', Language: 'The language of the singing. It needs lyrics.',
};
export const CHOICE = {
  'result:song': 'Makes the finished song.', 'result:score': 'Writes only the notes. You can read and change them, then play them as a song.',
  'steps:8': 'Quickest. Good for trying ideas.', 'steps:16': 'A middle way between time and detail.', 'steps:32': 'Slowest, and can add detail.',
  'loop_depth:1': 'One pass for each step.', 'loop_depth:2': 'Two passes for each step. The usual choice.', 'loop_depth:3': 'Three passes for each step.',
};
export const ACTION = {
  picture: 'Makes a still picture from your words.', clip: 'Makes a short video from your words.', voice: 'Reads your words aloud in a voice you describe.', song: 'Makes music from a description, with or without lyrics.',
  change: 'Changes this picture the way you describe. Without a marked area it works on all of it.', move: 'Turns this picture into a video.', talk: 'Makes the person in this picture say your words.', variation: 'Makes a new picture that starts from this one.', speak: 'Makes the person in the picture say this recording.',
  extend: 'Adds new footage to the end of this clip.', 'change-clip': 'Changes how this clip looks and keeps its motion.', redo: 'Makes one part of this clip again and leaves the rest.', trim: 'Keeps the part between the handles.', soundtrack: 'Adds sound that fits what happens in this clip.', join: 'Puts these clips into one, in this order.',
  clone: 'Says new words in the voice of this recording.', 'fix-voice': 'Changes words, noise or delivery in this recording.', cover: 'Plays this song again in another style.', transcribe: 'Writes the recording down as notes you can edit.', render: 'Makes a new song from the notes of this one.', mash: 'Puts the melody of one song over the music of the other.',
  'trim-voice': 'Keeps the part between the handles.', 'trim-song': 'Keeps the part between the handles.', 'join-voice': 'Puts these recordings into one, in this order.', 'join-song': 'Puts these recordings into one, in this order.', film: 'Makes a new clip that uses what you added.',
};
/** What a model can do, from the numbers it publishes. */
export function factsOf({kind, can, state}) {
  const modes = (can.modes || []).map(mode => typeof mode === 'string' ? {id: mode} : mode), has = id => modes.some(mode => mode.id === id), most = Math.max(0, ...modes.map(mode => mode.max_references || 0));
  const steps = modes.flatMap(mode => mode.params || []).find(entry => entry.id === 'steps')?.default, longest = can.max_frames / can.frame_rate;
  const facts = {
    picture: () => [steps && `${steps} steps`, most > 1 ? `Up to ${most} references` : most && 'One reference'],
    clip: () => [`Up to ${Math.floor(longest * 10) / 10} s`, modes.some(mode => mode.can_skip_audio) && 'With sound'],
    voice: () => [has('clone') && 'Copies a voice', has('edit') && 'Edits recordings'],
    song: () => [can.duration_range ? `Up to ${Math.round(can.duration_range[1] / 60)} min` : 'Length follows the words', has('cover') ? 'Covers' : 'Scores'],
  }[kind]();
  return [...facts, state !== 'ready' && 'Downloads first'].filter(Boolean);
}
