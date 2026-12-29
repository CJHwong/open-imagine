import {galleryStepIndex} from '../lib/gallery-navigation.js';
import {uuid} from '../lib/uuid.js';
import {musicSongs, saveMusicSong, updateMusicSong, deleteMusicSong, musicDraft, saveMusicDraft, clearMusic,
  musicSource, putMusicSource, sourceIdFor, sweepMusicSources, musicLink, putMusicLink, deleteMusicLink} from '../lib/music-store.js';
import {renderNotation} from '../lib/music-notation.js';
import {renderSongText} from '../lib/music-lyrics.js';
import {lyricLength} from '../lib/lyric-limit.js';
import {closeMenus, menuItem, toggleMenu} from './popup-menu.js';
import {blobBase64, normalizeReference} from '../lib/voice-audio.js';
import {MINIMUM_ACTIVE_SECONDS, startRecording} from '../lib/recorder.js';
import {musicScore, musicCoverPrompt, musicCoverImagePrompt, musicCoverNeedsRewrite} from '../lib/music-score.js';
import {rememberGalleryView, preferredGalleryId, galleryBatch, neighbourOf} from '../lib/gallery-view.js';
import {openSheet, dismissSheet} from '../lib/sheet.js';
import {stashCarry, takeCarry, carryFits} from '../lib/switch-carry.js';
import {trackSeconds} from '../lib/media-facts.js';
import './audio-card.js';
import {openRunSheet} from '../lib/run-sheet.js';
import {navigate, bindSwipe} from '../lib/navigation.js';
import {html, nothing, render} from '/page/vendor/lit.js';
import {encodeMp3} from '../lib/mp3.js';
import {encodeFiles, filesName, saveBundle} from '../lib/gallery-bundle.js';
import {pencilLoop, playingMark} from './gallery-marker.js';
import './gallery-browser.js';
import './gallery-tile.js';
import './run-button.js';
import {configureLookRows} from './look-rows.js';
import {t, plural, refusal, number} from '../lib/i18n.js';
import {clock, seconds, spell} from '../lib/time-format.js';

// What a run emptied, kept for this tab so a reload can still put it back. The reference
// travels as its stored source id, never as bytes.
const CLEARED_KEY = 'studio-music-cleared';

// The longest recording the Record button takes. The line under the button states it.
const RECORD_SECONDS = 120;

// The engine's sampling controls, in the order the form draws them. A blank field keeps
// the engine's own value for that stage; the request carries only the fields it sets.
const SAMPLING_FIELDS = ['temperature', 'top_p', 'top_k', 'repetition_penalty', 'penalty_window', 'max_tokens'];
const DEFAULT_SAMPLING_BOUNDS = {
  temperature: [0.1, 2], top_p: [0.1, 1], top_k: [1, 200],
  repetition_penalty: [1, 2], penalty_window: [1, 100], max_tokens: [512, 16000],
};
const DEFAULT_CFG_RANGE = [0, 5];

// The run button says Generate in every workflow, as every other workspace's does, and
// the sub line names what this one makes. The mode picker is the four workflows the
// engine declares, so a workflow is never hidden behind an Advanced checkbox.
const MODE_CAPTIONS = {
  generate: 'music.mode_caption.generate',
  plan: 'music.mode_caption.plan',
  transcribe: 'music.mode_caption.transcribe',
  cover: 'music.mode_caption.cover',
  retake: 'music.generation.retaking',
};
// The empty pane says what the chosen output needs. Generate and Compose are the two
// choices; a reference recording turns them into a cover and a transcription, so the copy
// names that result rather than a fourth mode.
const EMPTY_COPY = {
  generate: [t('music.empty.generate'), t('music.empty.action'), 'style'],
  plan: [t('music.empty.plan'), t('music.empty.action'), 'style'],
  transcribe: [t('music.empty.transcribe'), t('music.empty.choose_keep'), 'task'],
  cover: [t('music.empty.cover'), t('music.empty.action'), 'style'],
};

// The row names and the chip labels are UI copy. The sentence is the model's and stays
// English. The third field stays English too, because a saved draft may still name its
// preset that way.
const STYLE_ROW_SLUGS = {
  Genre: 'genre', Mood: 'mood', Instruments: 'instrument', Vocals: 'vocal',
  Tempo: 'tempo', Production: 'production', Language: 'language',
};
function presetSlug(legacy) {
  return String(legacy).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
}
const MUSIC_STYLE_ROWS_EN = [
  {name: "Genre", options: [
    ["Pop", "Use a pop arrangement with a memorable melodic hook and clear verse and chorus sections over a steady pulse.", "pop"],
    ["Hip hop", "Use a hip hop arrangement with a syncopated groove and repeated motifs that leave room for the lead.", "hip hop"],
    ["Rock", "Use a rock arrangement with a firm backbeat and strong rhythmic accents that build contrast between sections.", "rock"],
    ["Electronic", "Use an electronic arrangement with repeating rhythmic patterns and evolving layers that build through distinct sections.", "electronic"],
    ["R&B", "Use an R&B arrangement with a smooth syncopated groove and rich harmonies supporting expressive melodic phrases.", "r&b"],
    ["Country", "Use a country arrangement with a steady backbeat and clear storytelling phrases over simple chord changes.", "country"],
    ["Latin", "Use a Latin arrangement with interlocking rhythmic patterns and syncopated accents that support a flowing melodic lead.", "latin"],
    ["Metal", "Use a metal arrangement with tightly accented rhythmic patterns and strong contrasts between sustained power and rapid attacks.", "metal"],
    ["Jazz", "Use a jazz arrangement with a swinging rhythmic feel and extended harmonies that invite expressive melodic variation.", "jazz"],
    ["Classical", "Use a classical arrangement with developed melodic themes and contrasting phrases shaped by clear harmonic movement.", "classical"],
    ["Folk", "Use a folk arrangement with a simple memorable melody and repeating verse structure that supports musical storytelling.", "folk"],
    ["Reggae", "Use a reggae arrangement with offbeat chord accents and a steady syncopated groove that leaves space between phrases.", "reggae"],
    ["Lo-fi", "Use a lo-fi arrangement with understated repeating motifs and a loosely placed groove around a compact harmonic loop.", "lo-fi"],
    ["Ambient", "Use an ambient arrangement with evolving harmonic layers and spacious melodic fragments rather than a prominent rhythmic pattern.", "ambient"],
    ["House", "Use a house arrangement with a steady four-on-the-floor pulse and syncopated repeating figures.", "house"],
    ["Techno", "Use a techno arrangement with a persistent pulse and small evolving rhythmic variations.", "techno"],
    ["Funk", "Use a funk arrangement with interlocking syncopated figures and deliberate spaces between accents.", "funk"],
    ["Neo-soul", "Use a neo-soul arrangement with rich harmonies and a relaxed syncopated groove.", "neo-soul"],
    ["Gospel", "Use a gospel-inspired arrangement with expressive call-and-response and rising vocal intensity.", "gospel"],
    ["Motown soul", "Use a Motown-inspired soul arrangement with a strong melodic hook and a tight danceable pulse.", "motown soul"],
    ["Heavy metal", "Use a heavy metal arrangement with tightly accented riffs and strong contrasts between sustained power and fast attacks.", "heavy metal"],
    ["Punk rock", "Use a punk rock arrangement with short forceful phrases and a direct urgent pulse.", "punk rock"],
    ["Bossa nova", "Use a bossa nova arrangement with understated syncopation and gently moving harmonies.", "bossa nova"],
    ["Salsa", "Use a salsa arrangement with energetic layered rhythmic patterns and sharply answered melodic phrases.", "salsa"],
    ["Samba", "Use a samba arrangement with buoyant interlocking rhythmic figures and flowing melodic responses.", "samba"],
    ["Tango", "Use a tango arrangement with strongly shaped accents and dramatic pauses between melodic phrases.", "tango"],
    ["Afrobeat-inspired", "Use an Afrobeat-inspired arrangement with interlocking cyclical figures and extended rhythmic momentum.", "afrobeat-inspired"],
    ["Drum and bass", "Use a drum and bass arrangement with fast broken-beat accents and contrasting sustained harmonic space.", "drum and bass"],
    ["Trance", "Use a trance arrangement with repeating arpeggios and a rising sense of harmonic release.", "trance"],
    ["Dubstep", "Use a dubstep arrangement with a spacious half-time feel and abrupt rhythmic contrasts.", "dubstep"],
    ["Psychedelic rock", "Use a psychedelic rock arrangement with circling motifs and gradually changing harmonic colors.", "psychedelic rock"],
    ["Progressive rock", "Use a progressive rock arrangement with contrasting sections and asymmetrical rhythmic groupings.", "progressive rock"],
    ["Shoegaze", "Use a shoegaze arrangement with layered harmonic motion and blurred melodic boundaries.", "shoegaze"],
    ["Math rock", "Use a math rock arrangement with irregular accents and abrupt stops between tightly repeated figures.", "math rock"],
    ["Bluegrass", "Use a bluegrass arrangement with rapid interlocking melodic figures and a strong acoustic pulse.", "bluegrass"],
    ["Delta blues", "Use a Delta blues arrangement with repeated call-and-response phrases and an earthy relaxed pulse.", "delta blues"],
    ["Chicago blues", "Use a Chicago blues arrangement with a firm shuffle and strongly shaped answering phrases.", "chicago blues"],
    ["Ragtime", "Use a ragtime arrangement with a syncopated upper melody against a regular alternating bass.", "ragtime"],
    ["New Orleans jazz", "Use a New Orleans jazz arrangement with collective melodic responses and a buoyant two-beat feel.", "new orleans jazz"],
    ["Bebop", "Use a bebop arrangement with agile melodic lines and rapid harmonic responses.", "bebop"],
    ["Modal jazz", "Use a modal jazz arrangement with spacious melodic exploration over a sustained tonal center.", "modal jazz"],
    ["Plainchant", "Use a plainchant-inspired melody with unison voices and flexible phrasing without a drum groove.", "plainchant"],
    ["Renaissance choral", "Use Renaissance-inspired choral writing with overlapping melodic entries and balanced contrapuntal phrases.", "renaissance choral"],
    ["Baroque chamber", "Use a Baroque chamber arrangement with sequential melodic figures and active contrapuntal movement.", "baroque chamber"],
    ["Classical chamber", "Use a Classical-era chamber arrangement with balanced question-and-answer phrases and clear cadences.", "classical chamber"],
    ["Romantic era", "Use a Romantic arrangement with expressive melodic shaping and broad harmonic movement.", "romantic era"],
    ["Impressionist", "Use an impressionist arrangement with floating harmonic colors and gently shifting melodic fragments.", "impressionist"],
    ["Son cubano", "Use a son cubano-inspired arrangement with interlocking syncopated phrases and a clear cyclical groove.", "son cubano"],
    ["Highlife-inspired", "Use a highlife-inspired arrangement with bright interlocking melodic patterns and a buoyant dance pulse.", "highlife-inspired"],
    ["Mande-inspired", "Use a Mande-inspired arrangement with cyclical interlocking phrases and ornamented melodic variation.", "mande-inspired"],
    ["Arabic taqsim-inspired", "Use an Arabic taqsim-inspired arrangement with free-sounding melodic exploration and carefully shaped ornaments.", "arabic taqsim-inspired"],
    ["Hindustani-inspired", "Use a Hindustani-inspired arrangement with sustained tonal focus and ornamented cyclical melodic development.", "hindustani-inspired"],
    ["Qawwali-inspired", "Use qawwali-inspired call-and-response phrases that build through repeated rhythmic cycles and emphatic group responses.", "qawwali-inspired"],
    ["Chinese traditional-inspired", "Use a Chinese traditional-inspired arrangement with pentatonic melodic turns and delicately balanced answering phrases.", "chinese traditional-inspired"],
    ["Japanese koto-inspired", "Use a Japanese koto-inspired arrangement with spacious plucked phrases and expressive pauses around the melodic line.", "japanese koto-inspired"],
    ["Gamelan-inspired", "Use a gamelan-inspired arrangement with interlocking cyclical patterns and clear punctuating phrase endings.", "gamelan-inspired"],
    ["Celtic jig-inspired", "Use a Celtic jig arrangement with a lilting compound pulse and lively repeated melodic turns.", "celtic jig-inspired"],
    ["Flamenco-inspired", "Use a flamenco-inspired arrangement with sharply shaped accents and expressive melodic tension.", "flamenco-inspired"],
    ["Balkan brass-inspired", "Use a Balkan brass-inspired arrangement with asymmetrical rhythmic groupings and rapid ornamented phrases.", "balkan brass-inspired"],
  ]},
  {name: "Mood", options: [
    ["Warm", "Create a warm mood with rounded timbres and gentle phrasing that feels intimate and welcoming.", "warm"],
    ["Dreamy", "Create a dreamy atmosphere with soft attacks and lingering notes over spacious harmonies.", "dreamy"],
    ["Energetic", "Keep the mood energetic with decisive attacks and strong accents that sustain forward movement.", "energetic"],
    ["Melancholic", "Create a melancholic mood with restrained dynamics and wistful melodic phrases over unresolved harmonies.", "melancholic"],
    ["Uplifting", "Create an uplifting mood with rising melodic shapes and open harmonies that build toward a hopeful release.", "uplifting"],
    ["Dark", "Create a dark mood with weighty textures and tense harmonies that keep the atmosphere uneasy.", "dark"],
    ["Playful", "Create a playful mood with light articulation and surprising rhythmic turns that keep the phrases lively.", "playful"],
    ["Romantic", "Create a romantic mood with tender phrasing and flowing melodies that linger over warm harmonies.", "romantic"],
    ["Calm", "Keep the mood calm with gentle dynamics and smooth phrases that leave space between musical gestures.", "calm"],
    ["Epic", "Create an epic mood with broad melodic statements and layered crescendos that build toward a strong climax.", "epic"],
  ]},
  {name: "Instruments", options: [
    ["Piano", "Feature an acoustic piano with clear hammer attacks and resonant chords supporting expressive melodic lines.", "piano"],
    ["Acoustic guitar", "Feature clear acoustic guitar picking and strumming with audible string texture and natural resonance.", "acoustic guitar"],
    ["Electric guitar", "Feature an electric guitar with articulate riffs and sustained notes that shape the main melodic voice.", "electric guitar"],
    ["Strings", "Feature bowed strings with sustained ensemble lines and expressive swells that connect the musical phrases.", "strings"],
    ["Synthesizers", "Feature synthesizers with shaped electronic tones and evolving layers that carry the melody and harmonic texture.", "synthesizers"],
    ["Bass", "Feature a prominent bass line with clearly defined low notes that connect the rhythm and harmony.", "bass"],
    ["Drums", "Feature a detailed drum part with a clear kick and snare pattern and fills that mark phrase changes.", "drums"],
    ["Saxophone", "Feature a saxophone with breath-shaped phrases and a rounded tone that carries the main melody.", "saxophone"],
    ["Flute", "Feature a flute with airy sustained notes and light melodic runs above the accompaniment.", "flute"],
    ["Brass", "Feature a brass section with bright chord accents and strong melodic calls that answer the main theme.", "brass"],
    ["Organ", "Feature an organ with sustained chords and a rich resonant tone that supports the groove.", "organ"],
    ["Harp", "Feature a harp with clear plucked notes and flowing arpeggios that ring into the surrounding harmony.", "harp"],
  ]},
  {name: "Vocals", options: [
    ["Female vocals", "Use a female lead vocal with clear words and expressive phrasing that follows the supplied lyrics.", "female vocals"],
    ["Male vocals", "Use a male lead vocal with clear words and expressive phrasing that follows the supplied lyrics.", "male vocals"],
    ["Duet", "Use two contrasting lead voices that alternate phrases and join in harmony while singing the supplied lyrics.", "duet"],
    ["Choir", "Use a choir singing the supplied lyrics in blended harmonies with coordinated entrances and clear phrase endings.", "choir"],
    ["Falsetto", "Use a light falsetto vocal register with controlled breath and smooth transitions through the supplied lyrics.", "falsetto"],
    ["Whispered", "Deliver the supplied lyrics in a close whispered vocal with soft consonants and audible breath.", "whispered vocals"],
    ["Rap", "Deliver the supplied lyrics as rhythmic rap with clear consonants and precise placement against the beat.", "rap"],
  ]},
  {name: "Tempo", options: [
    ["Slow", "Keep a slow tempo with a spacious pulse and enough time for each phrase to breathe.", "slow tempo"],
    ["Mid-tempo", "Keep a moderate tempo with an even pulse that supports a comfortable head-nodding groove.", "mid-tempo"],
    ["Upbeat", "Use a brisk tempo with a buoyant pulse that keeps the arrangement moving lightly forward.", "upbeat"],
    ["Driving", "Maintain a driving rhythmic pulse with persistent accented patterns that propel the music forward.", "driving rhythm"],
    ["Half-time", "Create a half-time feel by spacing the main backbeat across a slower pulse while the underlying subdivisions continue.", "half-time"],
    ["Waltz", "Use a waltz rhythm in triple meter with a clear strong first beat followed by two lighter beats.", "waltz"],
  ]},
  {name: "Production", options: [
    ["1960s", "Use 1960s production with a compact stereo image and warm saturation while keeping the main melody clearly forward.", "1960s production"],
    ["1970s", "Use 1970s production with warm analog color and natural room ambience while preserving separation between musical parts.", "1970s production"],
    ["1980s", "Use 1980s production with a wide polished stereo image and pronounced reverberation around sharply defined rhythmic accents.", "1980s production"],
    ["1990s", "Use 1990s production with a full midrange and controlled ambience that keeps each part distinct in the mix.", "1990s production"],
    ["Modern", "Use modern production with a balanced mix and controlled low frequencies that preserve detail across the stereo field.", "modern production"],
    ["Tape", "Apply gentle tape saturation with softened transients and subtle harmonic color while keeping the mix clear.", "tape saturation"],
  ]},
  {name: "Language", options: [
    ["English", "Sing the supplied lyrics in English with clear consonants and natural stress across each musical phrase.", "english lyrics"],
    ["Mandarin", "Sing the supplied lyrics in Mandarin with clear syllables and natural phrasing that preserves the words.", "mandarin lyrics"],
    ["Cantonese", "Sing the supplied lyrics in Cantonese with clear syllables and natural phrasing that preserves the words.", "cantonese lyrics"],
    ["Japanese", "Sing the supplied lyrics in Japanese with clear vowel sounds and natural phrasing across each musical line.", "japanese lyrics"],
    ["Korean", "Sing the supplied lyrics in Korean with clear syllable endings and natural phrasing across each musical line.", "korean lyrics"],
    ["Spanish", "Sing the supplied lyrics in Spanish with clear vowels and natural stress across each musical phrase.", "spanish lyrics"],
    ["French", "Sing the supplied lyrics in French with clear vowel shaping and natural phrasing across each musical line.", "french lyrics"],
  ]},
];

// Presets whose sentences ask for opposite things. Both stay in Style; the form says so.
// A pair names its presets by the English keyword, which does not change with the language.
const STYLE_CLASHES = [
  ['plainchant', 'drums'],
  ['ambient', 'driving rhythm'],
];
const LANGUAGE_PRESETS = MUSIC_STYLE_ROWS_EN.find(row => row.name === 'Language').options.map(([, , legacy]) => legacy);

const MUSIC_STYLE_ROWS = MUSIC_STYLE_ROWS_EN.map(row => ({
  name: t('music.row.' + STYLE_ROW_SLUGS[row.name]),
  options: row.options.map(([label, sentence, legacy]) => [
    t('music.' + STYLE_ROW_SLUGS[row.name] + '.' + presetSlug(legacy)), sentence, legacy,
  ]),
}));
const GENRE_LABELS = new Map(MUSIC_STYLE_ROWS_EN[0].options.map(([label, , legacy]) => [
  label, t('music.genre.' + presetSlug(legacy)),
]));
const GENRE_GROUP_KEYS = {
  Popular: 'music.genre_group.popular',
  Rock: 'music.genre.rock',
  Electronic: 'music.genre.electronic',
  'Soul and roots': 'music.genre_group.soul_and_roots',
  'Jazz and blues': 'music.genre_group.jazz_and_blues',
  'Latin and Caribbean': 'music.genre_group.latin_and_caribbean',
  'Classical and historical': 'music.genre_group.classical_and_historical',
  'Regional inspirations': 'music.genre_group.regional_inspirations',
};

const MUSIC_GENRE_GROUPS = [
  [
    "Popular",
    [
      "Pop",
      "Hip hop",
      "R&B",
      "Country"
    ]
  ],
  [
    "Rock",
    [
      "Rock",
      "Metal",
      "Heavy metal",
      "Punk rock",
      "Psychedelic rock",
      "Progressive rock",
      "Shoegaze",
      "Math rock"
    ]
  ],
  [
    "Electronic",
    [
      "Electronic",
      "House",
      "Techno",
      "Lo-fi",
      "Ambient",
      "Drum and bass",
      "Trance",
      "Dubstep"
    ]
  ],
  [
    "Soul and roots",
    [
      "Folk",
      "Funk",
      "Neo-soul",
      "Gospel",
      "Motown soul",
      "Bluegrass"
    ]
  ],
  [
    "Jazz and blues",
    [
      "Jazz",
      "Delta blues",
      "Chicago blues",
      "Ragtime",
      "New Orleans jazz",
      "Bebop",
      "Modal jazz"
    ]
  ],
  [
    "Latin and Caribbean",
    [
      "Latin",
      "Reggae",
      "Bossa nova",
      "Salsa",
      "Samba",
      "Tango",
      "Son cubano"
    ]
  ],
  [
    "Classical and historical",
    [
      "Classical",
      "Plainchant",
      "Renaissance choral",
      "Baroque chamber",
      "Classical chamber",
      "Romantic era",
      "Impressionist"
    ]
  ],
  [
    "Regional inspirations",
    [
      "Afrobeat-inspired",
      "Highlife-inspired",
      "Mande-inspired",
      "Arabic taqsim-inspired",
      "Hindustani-inspired",
      "Qawwali-inspired",
      "Chinese traditional-inspired",
      "Japanese koto-inspired",
      "Gamelan-inspired",
      "Celtic jig-inspired",
      "Flamenco-inspired",
      "Balkan brass-inspired"
    ]
  ]
];


// The genre picker writes a whole sentence into the style text. A song keeps the
// short name too, so the MP3 tag and a later reader do not have to parse prose.
function genreOf(song) {
  const style = String(song?.settings?.style || '');
  if (!style) return '';
  const phrases = style.split(/[,\n]/).map(phrase => phrase.trim().toLowerCase());
  const option = MUSIC_STYLE_ROWS_EN[0].options.find(([, sentence, legacy]) =>
    phrases.includes(sentence.toLowerCase()) || phrases.includes(legacy));
  return option ? option[0] : '';
}

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url; link.download = name; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function recordPlayer() {
  return `<div class="music-turntable" aria-hidden="true">
    <div class="music-record"><span>♪</span></div>
    <span class="music-tonearm"><i></i></span>
    <span class="music-power"></span><span class="music-rpm">33⅓ RPM</span>
  </div>`;
}

// A phone gives the words the artwork's place, so the switch there returns to the
// cover rather than to the style. Above that width both texts share the column.
function lyricsTitle(shown) {
  if (!shown) return t('music.text.show_lyrics');
  return matchMedia('(max-width: 760px)').matches
    ? t('music.text.show_artwork') : t('music.text.show_style');
}

class MusicStudio extends HTMLElement {
  constructor() {
    super();
    this.songs = [];
    this.pending = false;
    this.stopping = false;
    this.operation = null;
    this.epoch = 0;
    this.storageQueue = Promise.resolve();
    this.coverImports = new Set();
    this.coverFailures = new Map();
    this.clearedInputs = null;
    this.restoreOnStop = false;
    this.engraving = false;
    this.engravePending = false;
    this.engraveTimer = null;
    this.abcReturnFocus = true;
    this.detailsSheet = null;
    this.detailsQuiet = false;
    this.detailsBodies = new Map();
    this.capture = null;
    this.referencePlayer = null;
    this.referenceSeconds = new WeakMap();
    // Resolves when the reference recording is in the source store. Submit waits for it,
    // so a song never loses the recording it was made from to a slow hash.
    this.referenceReady = null;
    // operation id -> the reference sent to the engine, so the imported song can point at it.
    this.submittedSources = new Map();
    this.recording = false;
    this.recordingPending = false;
    this.recordingText = '';
    this.recordingActive = 0;
    this.livePreview = null;
    this.retakeSource = null;
  }
  connectedCallback() {
    if (this.ready) return;
    this.ready = true;
    this.innerHTML = `<div class="music-studio-shell"><section class="music-preview-area stage" tabindex="0" aria-label="${t('music.preview.label')}">
      <div class="music-preview-pane">
      <div class="music-generation" hidden tabindex="0" role="status" aria-live="polite">
        ${recordPlayer()}
        <strong class="music-generation-label">${t('music.generation.generating')}</strong>
        <div class="music-timeline music-generation-timeline">
          <progress aria-label="${t('music.generation.progress')}"></progress>
          <span class="music-generation-elapsed num">0:00</span>
        </div>
        <span class="music-generation-detail"></span>
      </div>
      <div class="music-empty video-empty empty">
        <div class="video-empty-mark">${t('music.empty.mark')}</div>
        <strong>${t('music.empty.title')}</strong>
        <span id="music-empty-hint">${t('music.empty.hint')}</span>
        <button type="button" class="btn" id="music-write">
          <svg class="icon" aria-hidden="true"><use href="#i-text"/></svg><span>${t('music.empty.action')}</span></button>
      </div>
      <div class="music-songs"></div></div><div class="music-output-bars"></div></section>
      <section class="music-gallery strip-wrap" aria-label="${t('music.gallery.label')}" hidden>
        <div class="strip-head"><span class="music-count">${plural(0, t('music.shelf.songs'))}</span><gallery-browser workspace="music"></gallery-browser>
          <button type="button" class="text-btn music-background-pause" aria-label="${t('music.audio.pause_label')}" hidden>${t('music.audio.pause')}</button>
          <span class="strip-actions">
            <button type="button" class="text-btn" id="music-download-all" aria-describedby="music-gallery-download-help">${t('music.gallery.download_all')}</button>
            <button type="button" class="text-btn" id="music-clear-all" aria-describedby="music-gallery-clear-help">${t('music.gallery.clear_all')}</button>
          </span></div>
        <p class="caption control-help gallery-action-help"><span id="music-gallery-download-help">${t('gallery.downloadAll.title')}</span> <span id="music-gallery-clear-help">${t('gallery.clearAll.title')}</span></p>
        <div class="strip music-strip" role="group" aria-label="${t('music.strip.label')}"></div>
      </section></div>`;
    this.controls = document.getElementById('music-controls');
    // The engraver fixes the staff width when it runs. A window that changes width
    // gets a fresh engraving at the new width: a wide page carries more bars per line,
    // so the score needs fewer systems and less scrolling.
    this.sheetWidth = 0;
    this.sheetResize = new ResizeObserver(() => {
      const sheet = this.querySelector('.music-song:not([hidden]) .music-sheet-notes');
      if (!sheet || this.scoreSynth) return;
      const width = Math.round(sheet.clientWidth);
      if (!width || Math.abs(width - (this.sheetWidth || 0)) < 32) return;
      clearTimeout(this.sheetTimer);
      this.sheetTimer = setTimeout(() => {
        const current = this.querySelector('.music-song:not([hidden]) .music-sheet-notes');
        if (!current || current !== sheet) return;
        delete current.dataset.engraved;
        this.engraveSheet();
      }, 220);
    });
    this.sheetResize.observe(this.querySelector('.music-preview-pane'));
    this.controls.innerHTML = `<div class="modes" role="radiogroup" aria-label="${t('music.mode.label')}">
        <input type="radio" name="music-workflow" id="music-mode-generate" value="generate" checked>
        <label for="music-mode-generate"><svg class="icon" aria-hidden="true"><use href="#i-sparkle"/></svg>${t('music.mode.generate')}</label>
        <input type="radio" name="music-workflow" id="music-mode-plan" value="plan">
        <label for="music-mode-plan"><svg class="icon" aria-hidden="true"><use href="#i-score"/></svg>${t('music.mode.compose')}</label>
      </div>
      <input type="hidden" id="music-mode" value="generate">
      <section class="music-generation-fields field prompt-field">
        <div class="field-head"><label for="music-style">${t('music.field.style')}</label><button type="button" class="text-btn" id="music-examples-open" hidden>${t('music.examples.open')}</button></div>
        <textarea id="music-style" rows="4" placeholder="${t('music.style.placeholder')}" required aria-describedby="music-style-warning"></textarea>
        <p class="caption music-note" id="music-style-warning" aria-live="polite"></p>
      </section>
      <section class="music-reference-fields field">
        <div class="field-head">
          <label for="music-reference">${t('music.field.reference')}</label>
          <span class="music-reference-actions">
            <button type="button" class="text-btn" id="music-reference-record">${t('music.reference.record')}</button>
            <button type="button" class="text-btn" id="music-reference-replace" hidden>${t('music.common.replace')}</button></span></div>
        <input id="music-reference" type="file" hidden accept="audio/*,.wav,.mp3,.flac,.m4a,.ogg,.aiff,.aif">
        <div class="music-reference-drop" id="music-reference-drop">
          <button type="button" class="refs" id="music-reference-choose">
            <span class="refs-empty"><svg class="icon" aria-hidden="true"><use href="#i-music"/></svg>
              <span><strong>${t('music.reference.add')}</strong><span id="music-reference-note"></span></span></span></button>
          <div class="music-reference-preview video-audios" hidden>
            <audio-card id="music-reference-card"></audio-card>
          </div>
        </div>
        <p class="caption control-help" id="music-reference-action-help"></p>
        <p class="caption music-recording-status" id="music-recording-status" hidden></p>
          <div class="music-reference-scope field"><div class="field-head"><label for="music-transcription-task">${t('music.field.keep')}</label></div>
            <select id="music-transcription-task"><option value="melody-full">${t('music.keep.melody_full')}</option><option value="melody-vocal">${t('music.keep.melody_vocal')}</option><option value="full">${t('music.planning.full')}</option></select></div>
      </section>
      <section class="music-generation-fields field prompt-field">
        <div class="music-lyrics-fields field"><div class="field-head"><label for="music-lyrics">${t('music.field.lyrics')}</label><span class="caption num" id="music-lyrics-count" aria-live="polite"></span></div>
          <textarea id="music-lyrics" rows="6" placeholder="${t('music.lyrics.placeholder')}"></textarea>
          <span class="caption">${t('music.lyrics.hint')}</span>
          <details class="music-tag-guide"><summary>${t('music.lyrics.tags')}</summary>
            <ul class="caption music-lyrics-tags">
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Intro]">[Intro]</button> ${t('music.tags.intro')}</li>
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Verse]">[Verse]</button> ${t('music.tags.verse')}</li>
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Pre-Chorus]">[Pre-Chorus]</button> ${t('music.tags.pre_chorus')}</li>
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Chorus]">[Chorus]</button> ${t('music.tags.chorus')}</li>
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Bridge]">[Bridge]</button> ${t('music.tags.bridge')}</li>
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Instrumental]">[Instrumental]</button> ${t('music.tags.instrumental')}</li>
              <li><button type="button" class="text-btn music-section-tag" data-music-section="[Outro]">[Outro]</button> ${t('music.tags.outro')}</li>
            </ul>
          </details></div>
      </section>
      <details id="music-style-presets" open><summary><span class="music-style-label">${t('music.style.presets')}</span> <look-values class="values" data-form="music"></look-values></summary>
      <div id="music-genre-presets" class="look-row menu-anchor">
        <button type="button" class="look-row-toggle" id="music-genre-toggle" aria-haspopup="menu" aria-controls="music-genre-menu" aria-expanded="false"><span class="label">${t('music.row.genre')}</span><span class="look-pick">${t('music.common.none')}</span><svg class="icon" aria-hidden="true"><use href="#i-caret"></use></svg></button>
        <div id="music-genre-menu" class="menu look-menu" role="menu" hidden>
          <button type="button" role="menuitemradio" data-music-genre="" aria-checked="true"><span class="item-text">${t('music.common.none')}</span><svg class="icon choice-check" aria-hidden="true"><use href="#i-check"></use></svg></button>
          <div class="music-genre-groups">${MUSIC_GENRE_GROUPS.map(([family, labels]) => `<section class="music-genre-family"><h3>${t(GENRE_GROUP_KEYS[family] || family)}</h3><div>${labels.map(label => { const translated = GENRE_LABELS.get(label) || label; return `<button type="button" role="menuitemradio" data-music-genre="${translated}" aria-checked="false"><span class="item-text">${translated}</span><svg class="icon choice-check" aria-hidden="true"><use href="#i-check"></use></svg></button>`; }).join('')}</div></section>`).join('')}</div>
          <p class="menu-foot">${t('music.genre.note')}</p>
        </div>
      </div>
        <look-rows class="look" data-form="music"></look-rows>
        <p class="look-note">${t('music.style.note')}</p>
      </details>
      <details class="music-advanced-fields"><summary>${t('music.advanced.title')} <span class="values num" id="music-advanced-values"></span></summary>
        <div class="advanced">
          <div class="field"><div class="field-head"><label for="music-seed">${t('music.field.seed')}</label></div>
            <input id="music-seed" type="number" min="0" max="4294967295" step="1" placeholder="${t('music.seed.random')}">
            <span class="caption">${t('music.seed.hint')}</span></div>
          <div class="field music-composition-fields"><div class="field-head"><label for="music-cot">${t('music.field.planning')}</label></div>
              <select id="music-cot"><option value="full">${t('music.planning.full')}</option><option value="melody">${t('music.planning.melody')}</option><option value="off">${t('music.planning.off')}</option></select>
              <span class="caption">${t('music.planning.hint')}</span></div>
          <div class="field music-composition-fields"><div class="field-head"><span class="label" id="music-abc-label">${t('music.score.label')}</span>
              <button type="button" class="text-btn" id="music-abc-edit">${t('music.score.add')}</button></div>
              <pre class="music-abc-preview is-empty" id="music-abc-preview" aria-labelledby="music-abc-label">${t('music.score.empty')}</pre>
              <span class="caption" id="music-abc-hint">${t('music.score.hint')}</span></div>
          <div class="field music-synthesis-fields music-sound-fields"><div class="field-head"><label for="music-steps">${t('music.field.steps')}</label></div>
              <select id="music-steps"><option value="32">${t('music.steps.standard')}</option><option value="16">${t('music.steps.balanced')}</option><option value="8">${t('music.steps.fast')}</option></select>
              <span class="caption">${t('music.steps.hint')}</span></div>
          <div class="field music-synthesis-fields music-sound-fields"><div class="field-head"><label for="music-cfg-scale">${t('music.field.cfg')}</label></div>
              <input id="music-cfg-scale" type="number" min="0" max="5" step="0.1" value="1">
              <span class="caption">${t('music.cfg.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-temperature">${t('music.field.temperature')}</label></div>
              <input id="music-temperature" type="number" min="0.1" max="2" step="0.05" placeholder="1">
              <span class="caption">${t('music.temperature.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-top-p">${t('music.field.top_p')}</label></div>
              <input id="music-top-p" type="number" min="0.1" max="1" step="0.05" placeholder="0.95">
              <span class="caption">${t('music.top_p.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-top-k">${t('music.field.top_k')}</label></div>
              <input id="music-top-k" type="number" min="1" max="200" step="1" placeholder="100">
              <span class="caption">${t('music.top_k.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-repetition-penalty">${t('music.field.repetition')}</label></div>
              <input id="music-repetition-penalty" type="number" min="1" max="2" step="0.05" placeholder="1.2">
              <span class="caption">${t('music.repetition.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-penalty-window">${t('music.field.penalty_window')}</label></div>
              <input id="music-penalty-window" type="number" min="1" max="100" step="1" placeholder="50">
              <span class="caption">${t('music.penalty_window.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-max-tokens">${t('music.field.max_tokens')}</label></div>
              <input id="music-max-tokens" type="number" min="512" max="16000" step="256" placeholder="9000">
              <span class="caption">${t('music.max_tokens.hint')}</span></div>
          <div class="field music-synthesis-fields"><div class="field-head"><label for="music-count">${t('music.field.count')}</label></div>
              <select id="music-count"><option value="1">1</option><option value="2">2</option><option value="4">4</option><option value="8">8</option><option value="16">16</option></select>
              <span class="caption">${t('music.count.hint')}</span></div>
          <div class="field music-duration-fields"><div class="field-head"><label for="music-duration">${t('music.field.duration')}</label></div>
              <input id="music-duration" type="number" min="0.08" max="600" step="any" placeholder="${t('music.duration.auto')}">
              <span class="caption">${t('music.duration.hint')}</span></div>
          <div class="field music-duration-fields"><div class="field-head"><label for="music-max-duration">${t('music.field.max_duration')}</label></div>
              <input id="music-max-duration" type="number" min="0.08" max="600" step="any" placeholder="${t('music.duration.auto')}">
              <span class="caption">${t('music.max_duration.hint')}</span></div>
          <div class="field music-plan-fields"><div class="field-head"><label for="music-bpm">${t('music.field.bpm')}</label></div>
              <input id="music-bpm" type="number" min="0.08" max="300" step="any" placeholder="${t('music.duration.auto')}">
              <span class="caption">${t('music.bpm.hint')}</span></div>
          <div class="field music-plan-fields"><div class="field-head"><label for="music-keyscale">${t('music.field.keyscale')}</label></div>
              <input id="music-keyscale" type="text" maxlength="64" placeholder="A minor">
              <span class="caption">${t('music.keyscale.hint')}</span></div>
          <div class="field music-plan-fields"><div class="field-head"><label for="music-timesignature">${t('music.field.timesignature')}</label></div>
              <input id="music-timesignature" type="text" maxlength="32" placeholder="4">
              <span class="caption">${t('music.timesignature.hint')}</span></div>
          <div class="field music-plan-fields"><div class="field-head"><label for="music-language">${t('music.field.language')}</label></div>
              <input id="music-language" type="text" maxlength="8" pattern="[A-Za-z]{2,3}" placeholder="en">
              <span class="caption">${t('music.language.hint')}</span></div>
          <div class="field music-plan-fields"><div class="field-head"><label for="music-plan-caption">${t('music.field.plan_caption')}</label></div>
              <textarea id="music-plan-caption" rows="2" maxlength="2048"></textarea>
              <span class="caption">${t('music.plan_caption.hint')}</span></div>
          <div class="field music-loop-fields"><div class="field-head"><label for="music-loop-depth">${t('music.field.loop_depth')}</label></div>
              <select id="music-loop-depth"></select>
              <span class="caption">${t('music.loop_depth.hint')}</span></div>
          <div class="field music-plan-file"><div class="field-head"><span class="label">${t('music.plan_json.title')}</span>
              <span><button type="button" class="text-btn" id="music-plan-load">${t('music.plan_json.load')}</button>
              <button type="button" class="text-btn" id="music-plan-save">${t('music.plan_json.save')}</button></span></div>
              <input id="music-plan-file" type="file" hidden accept="application/json,.json">
              <span class="caption">${t('music.plan_json.hint')}</span></div>
        </div>
      </details>
      <dialog class="music-abc-dialog" id="music-abc-dialog" aria-labelledby="music-abc-dialog-title">
        <div class="music-abc-dialog-head"><h2 id="music-abc-dialog-title">${t('music.score.label')}</h2>
          <button type="button" class="icon-btn close labeled-action icon-only" id="music-abc-close" aria-label="${t('music.score.close_label')}">
            <svg class="icon" aria-hidden="true"><use href="#i-x"/></svg><span class="control-label">${t('ui.action.close')}</span></button></div>
        <div class="music-abc-tools music-score-tools" hidden>
          <button type="button" class="text-btn" id="music-score-down">${t('music.score_tools.transpose_down')}</button>
          <button type="button" class="text-btn" id="music-score-up">${t('music.score_tools.transpose_up')}</button>
          <button type="button" class="text-btn" id="music-octave-down">${t('music.score_tools.octave_down')}</button>
          <button type="button" class="text-btn" id="music-octave-up">${t('music.score_tools.octave_up')}</button>
          <button type="button" class="text-btn" id="music-mashup-open">${t('music.score_tools.mashup')}</button>
        </div>
        <div class="music-abc-editor">
          <textarea id="music-abc" rows="14" spellcheck="false" aria-labelledby="music-abc-dialog-title"></textarea>
          <div class="music-abc-sheet">
            <div class="music-abc-notation" id="music-abc-notation" role="region" aria-label="${t('music.score.preview_label')}" tabindex="0"></div>
            <p class="music-abc-facts" id="music-abc-facts" hidden></p>
            <p class="music-note" id="music-abc-status" aria-live="polite"></p>
          </div>
        </div>
      </dialog>
      <dialog class="music-abc-dialog" id="music-examples-dialog" aria-labelledby="music-examples-title">
        <div class="music-abc-dialog-head"><h2 id="music-examples-title">${t('music.examples.title')}</h2>
          <button type="button" class="icon-btn close labeled-action icon-only" id="music-examples-close" aria-label="${t('music.examples.close')}">
            <svg class="icon" aria-hidden="true"><use href="#i-x"/></svg><span class="control-label">${t('ui.action.close')}</span></button></div>
        <div class="music-examples-dialog">
          <div class="music-examples-filters">
            <select id="music-examples-language" aria-label="${t('music.examples.language')}"></select>
            <select id="music-examples-family" aria-label="${t('music.examples.family')}"></select>
            <input id="music-examples-search" type="search" placeholder="${t('music.examples.search')}" aria-label="${t('music.examples.search')}">
          </div>
          <p class="caption music-examples-status" id="music-examples-status" aria-live="polite"></p>
          <div class="music-examples-list" id="music-examples-list"></div>
        </div>
      </dialog>
      <dialog class="music-abc-dialog" id="music-mashup-dialog" aria-labelledby="music-mashup-title">
        <div class="music-abc-dialog-head"><h2 id="music-mashup-title">${t('music.mashup.title')}</h2>
          <button type="button" class="icon-btn close labeled-action icon-only" id="music-mashup-close" aria-label="${t('music.mashup.close')}">
            <svg class="icon" aria-hidden="true"><use href="#i-x"/></svg><span class="control-label">${t('ui.action.close')}</span></button></div>
        <div class="music-mashup-dialog">
          <label for="music-mashup-melody">${t('music.mashup.melody')}</label>
          <textarea id="music-mashup-melody" rows="6" spellcheck="false"></textarea>
          <label for="music-mashup-accompaniment">${t('music.mashup.accompaniment')}</label>
          <textarea id="music-mashup-accompaniment" rows="6" spellcheck="false"></textarea>
          <p class="caption" id="music-mashup-hint">${t('music.mashup.hint')}</p>
          <p class="music-note" id="music-mashup-status" aria-live="polite"></p>
          <div class="music-mashup-actions"><button type="button" class="btn" id="music-mashup-combine">${t('music.mashup.combine')}</button></div>
        </div>
      </dialog>
      <dialog class="music-abc-dialog" id="music-retake-dialog" aria-labelledby="music-retake-title">
        <div class="music-abc-dialog-head"><h2 id="music-retake-title">${t('music.retake.title')}</h2>
          <button type="button" class="icon-btn close labeled-action icon-only" id="music-retake-close" aria-label="${t('music.retake.close')}">
            <svg class="icon" aria-hidden="true"><use href="#i-x"/></svg><span class="control-label">${t('ui.action.close')}</span></button></div>
        <div class="music-retake-dialog">
          <div class="field"><div class="field-head"><label for="music-retake-kind">${t('music.retake.kind')}</label></div>
            <select id="music-retake-kind"><option value="time">${t('music.retake.time')}</option><option value="score">${t('music.retake.score')}</option></select></div>
          <div class="field" id="music-retake-time-field"><div class="field-head"><label for="music-retake-seconds">${t('music.retake.seconds')}</label></div>
            <input id="music-retake-seconds" type="number" min="0" step="0.1"></div>
          <div class="field" id="music-retake-score-field" hidden><div class="field-head"><label for="music-retake-prefix">${t('music.retake.prefix')}</label></div>
            <textarea id="music-retake-prefix" rows="6" spellcheck="false"></textarea></div>
          <div class="field"><div class="field-head"><label for="music-retake-seed">${t('music.retake.seed')}</label></div>
            <input id="music-retake-seed" type="number" min="0" max="4294967295" step="1" placeholder="${t('music.seed.random')}"></div>
          <p class="music-note" id="music-retake-status" aria-live="polite"></p>
          <div class="music-mashup-actions"><button type="button" class="btn" id="music-retake-start">${t('music.retake.start')}</button></div>
        </div>
      </dialog>
      <dialog class="sheet record-sheet" id="music-record-sheet" aria-labelledby="music-record-title">
        <div class="sheet-head"><h2 id="music-record-title">${t('music.record.title')}</h2>
          <button type="button" class="icon-btn close labeled-action icon-only" id="music-record-close" aria-label="${t('record.close')}">
            <svg class="icon" aria-hidden="true"><use href="#i-x"></use></svg><span class="control-label">${t('ui.action.close')}</span></button></div>
        <div class="sheet-body">
          <div class="record-stage">
            <div class="record-live" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></div>
            <p class="caption record-status" id="music-record-status"></p>
            <div class="record-progress" aria-hidden="true"><span></span></div>
          </div>
          <p class="caption music-note record-hint">${t('music.record.hint')}</p>
        </div>
        <div class="sheet-foot">
          <button type="button" class="btn quiet" id="music-record-cancel">${t('record.cancel')}</button>
          <button type="button" class="btn" id="music-record-stop">${t('music.common.stop')}</button>
        </div>
      </dialog>
      <p class="music-note" id="music-loading-note" hidden></p>`;
    configureLookRows({form: 'music', fields: [], scope: () => this.controls,
      mode: () => this.controls.querySelector('#music-mode').value,
      rows: () => MUSIC_STYLE_ROWS.slice(1), picks: () => this.stylePicks(),
      labels: () => {
        const labels = Object.entries(this.stylePicks()).filter(([name]) => name !== MUSIC_STYLE_ROWS[0].name).flatMap(([, labels]) => labels);
        return labels.length > 2 ? [plural(labels.length, t('music.style.count'))] : labels;
      }, text: () => '', avoids: () => '',
      pick: (row, label) => this.pickStyle(row, label)});
    const footer = document.getElementById('music-footer');
    footer.innerHTML = `<button type="button" id="music-generate" class="run-button" data-state="idle">
      <run-button id="music-run-labels" data-mode="generate" data-state="idle"></run-button>
      <span class="sub num" id="music-go-sub"></span></button>`;
    this.generateButton = footer.querySelector('#music-generate');
    this.generateButton.addEventListener('click', () => this.generate());
    this.querySelector('#music-write').addEventListener('click', () => {
      const target = (EMPTY_COPY[this.draft().mode] || EMPTY_COPY.generate)[2];
      navigate('controls');
      if (target === 'task') this.controls.querySelector('#music-transcription-task').focus();
      else this.controls.querySelector('#music-style').focus();
    });
    this.controls.addEventListener('input', event => {
      if (event.target.matches('input[name="music-workflow"]')) { this.pausePlayback(); this.syncEngineMode(); }
      this.epoch++;
      this.sync();
      if (this.keeping) this.store(() => saveMusicDraft(this.savedDraft())).catch(() => {});
    });
    const abcDialog = this.controls.querySelector('#music-abc-dialog');
    this.controls.querySelector('#music-abc-edit').addEventListener('click', () => this.openAbcEditor());
    this.controls.querySelector('#music-abc-close').addEventListener('click', () => this.closeAbcEditor());
    this.controls.querySelector('#music-abc-notation').addEventListener('keydown', event => this.scrollScore(event));
    this.controls.querySelector('#music-abc').addEventListener('input', () => {
      if (abcDialog.open) this.scheduleEngraving();
    });
    abcDialog.addEventListener('close', () => {
      if (!this.abcReturnFocus || this.hidden || this.busy) return;
      // The browser restores focus to the element that opened the dialog after this event,
      // so the panel's own Edit button has to wait its turn.
      setTimeout(() => this.controls.querySelector('#music-abc-edit').focus(), 0);
    });
    abcDialog.addEventListener('click', event => {
      if (event.target !== abcDialog) return;
      const rect = abcDialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right
        || event.clientY < rect.top || event.clientY > rect.bottom) this.closeAbcEditor();
    });
    this.controls.querySelector('#music-examples-open').addEventListener('click', () => this.openExamples());
    this.controls.querySelector('#music-examples-close').addEventListener('click', () => this.controls.querySelector('#music-examples-dialog').close());
    for (const id of ['music-examples-language', 'music-examples-family', 'music-examples-search']) {
      this.controls.querySelector('#' + id).addEventListener(id.endsWith('search') ? 'input' : 'change', () => this.loadExamples());
    }
    for (const [id, options] of [['music-score-down', {score_semitones: -1}], ['music-score-up', {score_semitones: 1}],
      ['music-octave-down', {score_octaves: -1}], ['music-octave-up', {score_octaves: 1}]]) {
      this.controls.querySelector('#' + id).addEventListener('click', () => this.transformScore(options));
    }
    this.controls.querySelector('#music-mashup-open').addEventListener('click', () => this.openMashup());
    this.controls.querySelector('#music-mashup-close').addEventListener('click', () => this.controls.querySelector('#music-mashup-dialog').close());
    this.controls.querySelector('#music-mashup-combine').addEventListener('click', () => this.combineMashup());
    this.controls.querySelector('#music-retake-close').addEventListener('click', () => this.controls.querySelector('#music-retake-dialog').close());
    this.controls.querySelector('#music-retake-kind').addEventListener('change', event => {
      this.syncRetakeDialog();
    });
    this.controls.querySelector('#music-retake-start').addEventListener('click', () => this.startRetake());
    this.controls.querySelector('#music-plan-load').addEventListener('click', () => this.controls.querySelector('#music-plan-file').click());
    this.controls.querySelector('#music-plan-save').addEventListener('click', () => this.savePlanFile());
    this.controls.querySelector('#music-plan-file').addEventListener('change', event => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (file) this.loadPlanFile(file);
    });
    this.controls.querySelector('#music-genre-toggle').addEventListener('click', () => {
      toggleMenu(document.getElementById('music-genre-menu'));
    });
    this.controls.querySelector('#music-genre-menu').addEventListener('click', event => {
      const button = event.target.closest('[data-music-genre]');
      if (!button) return;
      closeMenus();
      const trigger = this.controls.querySelector('#music-genre-toggle');
      if (trigger.matches(':disabled') || trigger.closest('[inert]')) return;
      // The active genre, chosen again, clears itself, as None does.
      const current = this.stylePicks()[MUSIC_STYLE_ROWS[0].name][0] || '';
      this.pickStyle(MUSIC_STYLE_ROWS[0], button.dataset.musicGenre || current);
      trigger.focus();
    });
    this.controls.querySelector('.music-tag-guide').addEventListener('click', event => {
      const button = event.target.closest('[data-music-section]');
      if (button) this.insertSectionTag(button.dataset.musicSection);
    });
    const referenceInput = this.controls.querySelector('#music-reference');
    for (const id of ['music-reference-choose', 'music-reference-replace']) this.controls.querySelector('#' + id).addEventListener('click', () => referenceInput.click());
    referenceInput.addEventListener('change', () => {
      const file = referenceInput.files[0];
      if (file) this.setReference(file, file.name || 'reference.wav');
    });
    const card = this.controls.querySelector('#music-reference-card');
    Object.assign(card, {playId: 'music-reference-play', nameId: 'music-reference-name', removeId: 'music-reference-remove',
      removeLabel: t('music.reference.remove_label')});
    card.addEventListener('card-remove', () => this.setReference(null));
    this.controls.querySelector('#music-reference-record').addEventListener('click', () => this.toggleRecording());
    const recordSheet = this.controls.querySelector('#music-record-sheet');
    this.controls.querySelector('#music-record-cancel').addEventListener('click', () => this.cancelRecording());
    this.controls.querySelector('#music-record-close').addEventListener('click', () => this.cancelRecording());
    this.controls.querySelector('#music-record-stop').addEventListener('click', () => this.finishRecording());
    recordSheet.addEventListener('cancel', event => { event.preventDefault(); this.cancelRecording(); });
    recordSheet.addEventListener('close', () => {
      if (this.recording || this.recordingPending) this.cancelRecording();
    });
    card.addEventListener('card-play', () => this.toggleReferencePlayback());
    const drop = this.controls.querySelector('#music-reference-drop');
    // A file dropped anywhere on the panel becomes the reference, as in Voice. The reference box
    // lights up while a file is over the panel, so the drop says where it goes.
    const carriesFile = event => Array.from(event.dataTransfer?.types || []).includes('Files');
    this.controls.addEventListener('dragover', event => {
      if (this.busy || !carriesFile(event)) return;
      event.preventDefault();
      drop.classList.add('dragover');
    });
    this.controls.addEventListener('dragleave', event => {
      if (!this.controls.contains(event.relatedTarget)) drop.classList.remove('dragover');
    });
    this.controls.addEventListener('drop', event => {
      drop.classList.remove('dragover');
      const file = event.dataTransfer?.files[0];
      if (this.busy || !file) return;
      event.preventDefault();
      this.setReference(file, file.name || 'reference.wav');
    });
    // A paste reaches the document, so only the Music panel on screen takes it, as Voice does.
    document.addEventListener('paste', event => {
      if (this.hidden || this.busy || this.controls.hidden) return;
      const file = Array.from(event.clipboardData?.files || []).find(item => item.type.startsWith('audio/'));
      if (!file) return;
      event.preventDefault();
      this.setReference(file, file.name || 'reference.wav');
    });
    this.querySelector('.music-background-pause').addEventListener('click', () => this.pausePlayback());
    this.querySelector('#music-download-all').addEventListener('click', event =>
      this.downloadSongs(this.songs.map(song => song.id), event.currentTarget));
    this.querySelector('#music-clear-all').addEventListener('click', () => this.clearAllSongs());
    window.addEventListener('pagehide', () => { this.pausePlayback(); this.stopLivePreview(); });
    window.addEventListener('keydown', event => {
      if (this.hidden || !event.altKey || event.code !== 'KeyC' || event.target.closest?.('input, textarea, select, [contenteditable]')) return;
      const song = this.songs.find(item => item.id === this.selectedId);
      if (song && !this.busy) { event.preventDefault(); this.generateCover(song); }
    });
    // The preview takes the arrow keys too, so a person can step through the songs
    // while looking at the one that is open. A control or the scrolling words keep
    // their own arrow keys.
    this.querySelector('.music-preview-area').addEventListener('keydown', event => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      if (event.target.closest('input, textarea, select, button, audio, [contenteditable], .music-track-text, .music-output-details')) return;
      if (!this.stepSong(event.key === 'ArrowRight' ? 1 : -1)) return;
      event.preventDefault();
    });
    // A phone steps to the next song with a sideways swipe on the preview, the same step
    // the arrow keys take. Mouse drags are left alone, and a control, the seek bar, the
    // words, or a score's own scroller keeps its drag.
    bindSwipe(this.querySelector('.music-preview-area'), direction => this.stepSong(direction));
    // The Browse/Compact switch sits in the shelf's head, outside the strip's own keys.
    // A person who presses it still expects the arrow keys to step the songs.
    this.querySelector('gallery-browser').addEventListener('keydown', event => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      if (!event.target.closest('.gallery-browse-toggle')) return;
      if (!this.stepSong(event.key === 'ArrowRight' ? 1 : -1, false)) return;
      event.preventDefault();
    });
    this.querySelector('.music-strip').addEventListener('keydown', event => {
      const buttons = [...this.querySelectorAll('.music-strip button')];
      const index = buttons.indexOf(event.target);
      if (index < 0) return;
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
        : event.key === 'ArrowRight' ? galleryStepIndex(buttons.length, index, 1) : event.key === 'ArrowLeft' ? galleryStepIndex(buttons.length, index, -1) : null;
      if (next === null) return;
      event.preventDefault();
      if (next === index) return;
      buttons[next].click();
      buttons[next].focus();
    });
    window.addEventListener('storage', event => {
      if (event.key === 'studio-music-changed' && this.keeping) {
        this.restoreSongs().catch(error => this.options.notify('error', t('music.error.restore', {message: error.message})));
      }
    });
  }
  get busy() { return this.pending || this.coverStarting || Boolean(this.operation); }
  // The operation this workspace may stop: its own song, or the artwork request it started.
  get ownOperation() {
    const operation = this.operation;
    return operation && (operation.kind === 'music' || this.isCoverOperation(operation)) ? operation : null;
  }
  needsReference() {
    return ['cover', 'transcribe'].includes(this.draft().mode);
  }
  // The two choices are Generate and Compose. A reference recording is the source, so it
  // turns them into a cover and a transcription, the engine's other two modes.
  syncEngineMode() {
    const modes = this.capabilities?.modes || ['generate', 'plan', 'transcribe', 'cover'];
    const visible = this.controls.querySelector('input[name="music-workflow"]:checked')?.value || 'generate';
    const withReference = visible === 'plan' ? 'transcribe' : 'cover';
    let mode = this.reference && modes.includes(withReference) ? withReference : visible;
    if (!modes.includes(mode)) mode = modes.find(entry => entry === 'generate' || entry === 'plan') || 'generate';
    this.controls.querySelector('#music-mode').value = mode;
  }
  get takesCount() { return this.songs.length; }
  configure(options) {
    this.options = options;
    this.capabilities = options.capabilities;
    const caps = this.capabilities;
    if (caps.backend_id && this.configuredBackend !== caps.backend_id) {
      this.configuredBackend = caps.backend_id;
      const steps = this.controls.querySelector('#music-steps');
      if (steps && Array.from(steps.options).some(option => option.value === String(caps.default_steps))) {
        steps.value = String(caps.default_steps);
      }
      const planning = this.controls.querySelector('#music-cot');
      if (planning && (caps.planning_modes || []).includes(caps.default_planning)) planning.value = caps.default_planning;
      const loop = this.controls.querySelector('#music-loop-depth');
      if (loop) {
        loop.replaceChildren(...(caps.loop_depths || []).map(depth => {
          const option = document.createElement('option'); option.value = String(depth); option.textContent = String(depth);
          return option;
        }));
        if (caps.default_loop_depth !== null && caps.default_loop_depth !== undefined) {
          loop.value = String(caps.default_loop_depth);
        }
      }
    }
    const cfgRange = caps.cfg_scale_range || DEFAULT_CFG_RANGE;
    const cfgInput = this.controls.querySelector('#music-cfg-scale');
    cfgInput.min = String(cfgRange[0]);
    cfgInput.max = String(cfgRange[1]);
    const bounds = Object.fromEntries((caps.sampling_bounds || []).map(([name, low, high]) => [name, [low, high]]));
    for (const name of SAMPLING_FIELDS) {
      const input = this.controls.querySelector('#music-' + name.replaceAll('_', '-'));
      const [low, high] = bounds[name] || DEFAULT_SAMPLING_BOUNDS[name];
      input.min = String(low);
      input.max = String(high);
    }
    if (caps.duration_range) {
      for (const id of ['music-duration', 'music-max-duration']) {
        this.controls.querySelector('#' + id).min = String(caps.duration_range[0]);
        this.controls.querySelector('#' + id).max = String(caps.duration_range[1]);
      }
    }
    this.syncEngineMode();
    // Native maxlength counts UTF-16 units and silently truncates pasted text.
    // Lyrics over the limit stay whole, so nothing is cut without a word: the count beside
    // the field turns red and the run waits. A paste from a model with a longer limit, such
    // as 20000 characters on the Mac against 2500 on CUDA, meets the same rule.
    this.controls.querySelector('#music-lyrics').removeAttribute('maxlength');
    this.controls.querySelector('#music-loading-note').textContent = caps.loading_note;
    if (this.keeping === undefined) this.setKeeping(options.keeping());
    this.sync();
  }
  selectWorkflow(mode) {
    const engine = ['generate', 'plan', 'transcribe', 'cover'].includes(mode) ? mode : 'generate';
    const visible = engine === 'plan' || engine === 'transcribe' ? 'plan' : 'generate';
    this.controls.querySelector('#music-mode-' + visible).checked = true;
    this.syncEngineMode();
  }
  insertSectionTag(tag) {
    const lyrics = this.controls.querySelector('#music-lyrics');
    if (this.busy || this.hidden || lyrics.disabled) return;
    const cursor = lyrics.selectionStart ?? lyrics.value.length;
    const before = lyrics.value.slice(0, cursor);
    const insertion = (before && !before.endsWith('\n') ? '\n' : '') + tag + '\n';
    const {count, limit} = lyricLength(lyrics.value + insertion, this.capabilities);
    if (this.capabilities && count > limit) {
      this.options.notify('error', t('music.error.lyrics_too_long')); return;
    }
    lyrics.focus();
    lyrics.setRangeText(insertion, cursor, cursor, 'end');
    lyrics.dispatchEvent(new Event('input', {bubbles: true}));
  }
  syncGenre() {
    const selected = this.stylePicks()[MUSIC_STYLE_ROWS[0].name][0];
    const section = this.controls.querySelector('#music-genre-presets');
    const summary = section.querySelector('.look-pick');
    const label = selected || t('music.common.none');
    if (summary.textContent !== label) summary.textContent = label;
    summary.classList.toggle('picked', Boolean(selected));
    document.querySelectorAll('#music-genre-menu [data-music-genre]').forEach(button => {
      button.setAttribute('aria-checked', String(button.dataset.musicGenre === (selected || '')));
    });
  }
  stylePicks() {
    return Object.fromEntries(Object.entries(this.styleMatches()).map(([name, options]) => [name, options.map(([label]) => label)]));
  }
  styleMatches() {
    const phrases = this.controls.querySelector('#music-style').value.split(/[,\n]/).map(phrase => phrase.trim().toLowerCase());
    return Object.fromEntries(MUSIC_STYLE_ROWS.map(row => [row.name, row.options.filter(([, sentence, legacy]) => phrases.includes(sentence.toLowerCase()) || phrases.includes(legacy.toLowerCase())).slice(0, 1)]));
  }
  // Says what in Style the run cannot honour, and changes none of it.
  syncStyleWarning(draft) {
    const picked = new Map(Object.values(this.styleMatches()).flat().map(([label, , legacy]) => [legacy, label]));
    const notes = STYLE_CLASHES.filter(([first, second]) => picked.has(first) && picked.has(second))
      .map(([first, second]) => t('music.style.warning.clash', {first: picked.get(first), second: picked.get(second)}));
    if (draft.instrumental && LANGUAGE_PRESETS.some(legacy => picked.has(legacy))) notes.unshift(t('music.style.warning.language'));
    const warning = this.controls.querySelector('#music-style-warning');
    const text = notes.join('\n');
    if (warning.textContent !== text) warning.textContent = text;
  }
  pickStyle(row, label) {
    row = MUSIC_STYLE_ROWS.find(candidate => candidate.name === row.name);
    if (!row) return;
    if (this.busy || this.hidden || this.controls.querySelector('#music-style').disabled) return;
    const input = this.controls.querySelector('#music-style'), sentence = row.options.find(([name]) => name === label)?.[1];
    if (!sentence) return;
    const parts = input.value.split(/[,\n]/).map(part => part.trim()).filter(Boolean);
    const picked = this.stylePicks()[row.name].includes(label);
    const rowPhrases = new Set(row.options.flatMap(([, sentence, legacy]) => [sentence.toLowerCase(), legacy.toLowerCase()]));
    const remaining = parts.filter(part => !rowPhrases.has(part.toLowerCase()));
    const next = (picked ? remaining : [...remaining, sentence]).join(', ').replace(/\.\s*,\s*/g, '.\n');
    if (this.capabilities && Array.from(next).length > this.capabilities.max_style_characters) {
      this.options.notify('error', t('music.error.style_too_long'));
      return;
    }
    input.value = next; input.dispatchEvent(new Event('input', {bubbles: true}));
  }
  draft() {
    const values = Object.fromEntries(['mode', 'style', 'lyrics', 'seed', 'cot', 'abc', 'steps', 'cfg-scale', 'count', 'transcription-task',
      'temperature', 'top-p', 'top-k', 'repetition-penalty', 'penalty-window', 'max-tokens',
      'duration', 'max-duration', 'bpm', 'keyscale', 'timesignature', 'language', 'plan-caption', 'loop-depth']
      .map(key => [key.replaceAll('-', '_'), this.controls.querySelector('#music-' + key).value]));
    return {...values, instrumental: !values.lyrics.trim()};
  }
  // Run keeps what says what to make, so the next song is one press: the style with its Look
  // picks and the lyrics, by the user's decision of 2026-12-11 that the prompt stays, and the
  // seed and the reference recording, by the decision of 2026-12-12. The rest of Advanced goes
  // back to its defaults, as before: the song count, the sampler settings, the transcription
  // task and the score. The score hides while a recording is in, so a kept one could ride
  // along unseen. A cancelled or failed run puts all of it back.
  blankAfterRun() {
    const field = id => this.controls.querySelector('#music-' + id);
    const defaults = {
      count: '1',
      steps: String(this.capabilities?.default_steps || 32),
      'cfg-scale': '1',
      cot: this.capabilities?.default_planning || 'full',
      abc: '',
      'transcription-task': 'melody-full',
      temperature: '', 'top-p': '', 'top-k': '', 'repetition-penalty': '', 'penalty-window': '', 'max-tokens': '',
      duration: '', 'max-duration': '', bpm: '', keyscale: '', timesignature: '', language: '', 'plan-caption': '',
      'loop-depth': this.capabilities?.default_loop_depth !== null && this.capabilities?.default_loop_depth !== undefined
        ? String(this.capabilities.default_loop_depth) : '',
    };
    for (const [id, value] of Object.entries(defaults)) field(id).value = value;
    this.syncEngineMode();
    this.controls.dispatchEvent(new Event('input', {bubbles: true}));
  }
  // A reset empties the whole form and returns to the first workflow. The recording is not
  // lost: a song made from it points at it, and that song's menu restores it. No sweep here:
  // the link and the draft decide what survives.
  blankInputs() {
    const field = id => this.controls.querySelector('#music-' + id);
    const workflow = this.controls.querySelector('input[name="music-workflow"]');
    if (workflow) workflow.checked = true;
    field('style').value = '';
    field('lyrics').value = '';
    field('seed').value = '';
    this.releaseReferenceAudio();
    this.reference = null;
    this.referenceReady = null;
    this.updateReference();
    this.blankAfterRun();
  }
  clearInputs() {
    const field = id => this.controls.querySelector('#music-' + id);
    const advanced = ['seed', 'count', 'steps', 'cfg-scale', 'cot', 'abc', 'transcription-task',
      'temperature', 'top-p', 'top-k', 'repetition-penalty', 'penalty-window', 'max-tokens',
      'duration', 'max-duration', 'bpm', 'keyscale', 'timesignature', 'language', 'plan-caption', 'loop-depth'];
    this.clearedInputs = {
      style: field('style').value,
      lyrics: field('lyrics').value,
      reference: this.reference,
      advanced: Object.fromEntries(advanced.map(id => [id, field(id).value])),
    };
    this.rememberCleared(this.operation?.id);
    this.blankAfterRun();
  }
  // A reset is the person's own choice, so it keeps nothing to put back.
  resetInputs() {
    this.clearedInputs = null;
    this.forgetCleared();
    this.blankInputs();
  }
  // A reload loses this tab's own copy, so the submit writes one to sessionStorage. It
  // holds the reference's stored id, not its bytes.
  rememberCleared(operationId) {
    const snapshot = this.clearedInputs;
    const reference = snapshot?.reference;
    try {
      sessionStorage.setItem(CLEARED_KEY, JSON.stringify({...snapshot,
        reference: reference ? {name: reference.name, sourceId: reference.sourceId || ''} : null,
        operationId: operationId || null}));
    } catch (_) { /* The run still works; a reload then has nothing to put back. */ }
  }
  storedCleared() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(CLEARED_KEY) || 'null');
      return saved && typeof saved === 'object' ? saved : null;
    } catch (_) { return null; }
  }
  forgetCleared() {
    try { sessionStorage.removeItem(CLEARED_KEY); } catch (_) { /* Nothing to forget. */ }
  }
  restoreInputs() {
    const snapshot = this.clearedInputs || this.storedCleared();
    this.clearedInputs = null;
    this.restoreOnStop = false;
    if (!snapshot) return;
    const field = id => this.controls.querySelector('#music-' + id);
    field('style').value = snapshot.style;
    field('lyrics').value = snapshot.lyrics;
    for (const [id, value] of Object.entries(snapshot.advanced || {})) field(id).value = value;
    this.releaseReferenceAudio();
    const saved = snapshot.reference || null;
    if (saved?.sourceId && !saved.blob) {
      // A reloaded tab has the id and not the bytes; the stored record still holds them.
      this.reference = null;
      this.referenceReady = musicSource(saved.sourceId).then(source => {
        if (source?.blob) return this.setReference(source.blob, saved.name || source.name, saved.sourceId);
      }).catch(() => {});
    } else {
      this.reference = saved;
      // The submit cleared the draft pointer; the restore puts it back so a reload still
      // finds the recording.
      this.referenceReady = this.reference ? this.persistReference() : null;
    }
    this.forgetCleared();
    this.updateReference();
    this.syncEngineMode();
    this.controls.dispatchEvent(new Event('input', {bubbles: true}));
  }
  prepareCancel() { this.restoreOnStop = Boolean(this.clearedInputs || this.storedCleared()); }
  // The shared poll reports a terminal failure from its history, after the active slot
  // emptied. This tab's run owns the snapshot; after a reload the stored operation id is
  // what proves the same run.
  restoreAfterFailure(operation) {
    const stored = this.storedCleared();
    const mine = operation?.client_id === this.options?.clientId
      || Boolean(stored?.operationId && stored.operationId === operation?.id);
    if (!mine) return;
    if (this.livePreview?.id === operation?.id) this.stopLivePreview();
    this.restoreInputs();
    // A failed or cancelled run never imports a song, so its link would outlive it.
    if (operation.id) {
      const ids = [operation.id];
      for (let index = 0; index < (operation.batch_total || 0); index++) ids.push(operation.id + ':' + index);
      for (const id of ids) this.forgetSourceLink(id);
    }
  }
  async forgetSourceLink(id) {
    this.submittedSources.delete(id);
    await deleteMusicLink(id).catch(() => {});
  }
  savedDraft() {
    const reference = this.reference;
    // A stored reference travels as a pointer to its one record. One that has no id yet
    // keeps its bytes, so a draft saved before the hash lands still restores.
    return {...this.draft(), reference: reference ? (reference.sourceId
      ? {sourceId: reference.sourceId, name: reference.name}
      : {blob: reference.blob, name: reference.name}) : null};
  }
  async setReference(blob, name, sourceId = '') {
    if (this.busy) return;
    const limit = this.capabilities?.max_reference_bytes || 32 * 1024 * 1024;
    const label = name || 'reference.wav';
    if (blob && (!blob.size || blob.size > limit)) {
      this.controls.querySelector('#music-reference').value = '';
      this.options.notify('error', t('music.error.file_too_large', {size: Math.round(limit / 1024 / 1024)})); return;
    }
    if (blob && blob.type && !blob.type.startsWith('audio/') && !/\.(wav|mp3|flac|m4a|ogg|aiff?|aac|opus)$/i.test(label)) {
      this.controls.querySelector('#music-reference').value = '';
      this.options.notify('error', t('music.error.file_type')); return;
    }
    this.closeScore(false);
    this.releaseReferenceAudio();
    this.reference = blob ? {blob, name: label, sourceId} : null;
    this.syncEngineMode();
    this.controls.querySelector('#music-reference').value = '';
    this.updateReference(); this.epoch++; this.sync();
    this.referenceReady = this.persistReference();
    await this.referenceReady;
  }
  // One record holds the bytes, keyed by their hash, so the same hum for five covers is
  // stored once. A selection that changes while the hash runs keeps its own result.
  async persistReference() {
    const reference = this.reference;
    try {
      if (!reference) {
        // Removing the reference also clears the draft pointer and releases a record no
        // song uses any more.
        if (!this.keeping) return;
        await this.store(() => saveMusicDraft(this.savedDraft()));
        await this.store(sweepMusicSources).catch(() => {});
        return;
      }
      const id = reference.sourceId || await sourceIdFor(reference.blob);
      if (!this.keeping) {
        if (this.reference === reference) this.reference = {...reference, sourceId: id};
        return;
      }
      const draft = this.reference === reference
        ? {...this.savedDraft(), reference: {sourceId: id, name: reference.name}} : this.savedDraft();
      await this.store(() => saveMusicDraft(draft, {id, blob: reference.blob, name: reference.name}));
      if (this.reference === reference) {
        this.reference = {...reference, sourceId: id};
        this.updateReference();
      }
    } catch (_) {
      // The run still works without a stored copy; that song then offers only its own audio.
    }
  }
  // A hum is short, so the chip plays it back before the run. The player stays off the
  // page: the form holds no media element, and the only URL it reads is the one it made.
  toggleReferencePlayback() {
    if (!this.reference) return;
    if (!this.referencePlayer) {
      this.referencePlayer = new Audio(URL.createObjectURL(this.reference.blob));
      this.referencePlayer.addEventListener('play', () => this.paintReferencePlayback(true));
      this.referencePlayer.addEventListener('pause', () => this.paintReferencePlayback(false));
      this.referencePlayer.addEventListener('ended', () => this.paintReferencePlayback(false));
    }
    if (this.referencePlayer.paused) this.referencePlayer.play().catch(() => {
      this.paintReferencePlayback(false);
      this.options.notify('error', t('audio.error.play_failed'));
    });
    else this.referencePlayer.pause();
  }
  paintReferencePlayback(playing) {
    const card = this.controls?.querySelector('#music-reference-card');
    if (card) card.playing = playing;
  }
  releaseReferenceAudio() {
    if (!this.referencePlayer) return;
    this.referencePlayer.pause();
    URL.revokeObjectURL(this.referencePlayer.src);
    this.referencePlayer = null;
    this.paintReferencePlayback(false);
  }
  updateReference() {
    const attached = Boolean(this.reference);
    const preview = this.controls.querySelector('.music-reference-preview');
    preview.hidden = !attached;
    this.controls.querySelector('#music-reference-choose').hidden = attached;
    this.controls.querySelector('#music-reference-replace').hidden = !attached;
    const card = this.controls.querySelector('#music-reference-card');
    card.name = this.reference?.name || '';
    card.seconds = 0;
    if (attached) this.measureReference(this.reference.blob, card);
  }
  // A draft, a switch and a recording each hand over a blob and no length, so the length is
  // read off the blob each time the card shows it. The reading is kept per blob.
  measureReference(blob, card) {
    if (!this.referenceSeconds.has(blob)) this.referenceSeconds.set(blob, trackSeconds(blob));
    this.referenceSeconds.get(blob)
      .then(seconds => { if (this.reference?.blob === blob) card.seconds = seconds; })
      .catch(error => console.warn('The reference length could not be read:', error));
  }
  // The microphone hands back WebM, which the transcription may not read. The Voice
  // workspace normalises its takes the same way, so both reach the engine as WAV.
  async recordReference(file) {
    try {
      const normalized = await normalizeReference(file, 44100, 120);
      await this.setReference(new File([normalized.blob], 'hum-mmm.wav', {type: 'audio/wav'}), 'hum-mmm.wav');
    } catch (error) {
      this.options.notify('error', error.message);
    } finally {
      this.sync();
    }
  }
  toggleRecording() {
    if (this.recording) { this.finishRecording(); return; }
    if (this.recordingPending || this.busy || this.hidden || this.reference) return;
    this.recordingPending = true;
    this.openRecordSheet();
    this.sync();
    this.capture = startRecording({
      maxSeconds: RECORD_SECONDS,
      onStart: () => {
        this.recording = true;
        this.recordingPending = false;
        this.recordingActive = 0;
        this.recordingText = this.recordingTextFor({active: 0, needed: MINIMUM_ACTIVE_SECONDS});
        this.sync();
      },
      onTick: values => {
        this.recordingActive = values.active;
        this.recordingText = this.recordingTextFor(values);
        this.paintRecordingStatus();
      },
      onShort: values => this.reportShortTake(values),
      onFinish: file => {
        this.recording = false;
        this.capture = null;
        this.closeRecordSheet();
        this.recordReference(file);
      },
      onError: message => {
        this.recording = false;
        this.recordingPending = false;
        this.capture = null;
        this.closeRecordSheet();
        this.sync();
        this.options.notify('error', message);
      },
    });
  }
  // The button ends a take and keeps it. Leaving the workspace drops it, so a half-finished
  // hum never lands in the form by surprise.
  finishRecording() { this.capture?.stop(); }
  // A hum is a take like a Voice take, so it gets the same sheet: the live bars, the count
  // and the way out. There is no script to read here; the tune is the words.
  openRecordSheet() {
    const dialog = this.controls?.querySelector('#music-record-sheet');
    if (!dialog || dialog.open) return;
    dialog.show();
    this.paintRecordingStatus();
  }
  closeRecordSheet() {
    const dialog = this.controls?.querySelector('#music-record-sheet');
    if (dialog?.open) dialog.close();
  }
  cancelRecording() {
    this.capture?.cancel();
    this.capture = null;
    this.recording = false;
    this.recordingPending = false;
    this.recordingText = '';
    this.recordingActive = 0;
    this.sync();
    this.closeRecordSheet();
  }
  // The line under the door: the microphone opening, then the seconds of sound the take
  // holds, then that it is long enough. Stop below the minimum asks for a moment more.
  recordingTextFor({active, needed}) {
    return active >= needed
      ? t('record.ready', {needed: seconds(needed)})
      : t('record.progress', {active: seconds(active), needed: seconds(needed)});
  }
  paintRecordingStatus() {
    const text = this.recordingPending ? t('record.opening') : this.recordingText;
    const inline = this.controls?.querySelector('#music-recording-status');
    if (inline) {
      inline.hidden = !(this.recording || this.recordingPending);
      inline.textContent = text;
      inline.classList.toggle('is-recording', this.recording);
    }
    const sheetStatus = this.controls?.querySelector('#music-record-status');
    if (sheetStatus) sheetStatus.textContent = text;
    this.controls?.querySelectorAll('#music-record-sheet .record-live').forEach(node => {
      node.classList.toggle('is-recording', this.recording);
      node.classList.toggle('is-pending', this.recordingPending);
    });
    const progress = Math.min(1, this.recordingActive / MINIMUM_ACTIVE_SECONDS) * 100;
    this.controls?.querySelector('#music-record-sheet')?.style.setProperty('--record-progress', progress.toFixed(1) + '%');
  }
  reportShortTake({active, needed}) {
    this.recording = false;
    this.recordingPending = false;
    this.capture = null;
    this.recordingText = '';
    this.closeRecordSheet();
    this.sync();
    this.options.notify('error', t('record.dropped', {active: seconds(active), needed: seconds(needed)}));
  }
  stopRecording() {
    if (!this.capture && !this.recording && !this.recordingPending) return;
    this.capture?.cancel();
    this.capture = null;
    this.recording = false;
    this.recordingPending = false;
    this.closeRecordSheet();
    this.sync();
  }
  // A track this studio generated is a source like any other: put its audio back in the
  // reference door, and the form turns that into a cover or a transcription.
  useReference(song) {
    if (this.busy || !song.blob) return;
    closeMenus();
    navigate('controls');
    this.setReference(song.blob, `music-${song.seed}.wav`).catch(error => this.options.notify('error', error.message));
    this.controls.querySelector('.music-reference-fields')?.scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  }
  // The recording the song was made from, not the rendered song. It is one stored record,
  // and several songs can point at it.
  async useOriginalReference(song) {
    if (this.busy || !song.sourceId) return;
    closeMenus();
    const source = await musicSource(song.sourceId).catch(() => null);
    if (!(source?.blob instanceof Blob)) {
      this.options.notify('info', t('music.error.source_missing'));
      this.useReference(song);
      return;
    }
    // The song remembers the file name its run saw. The record's name is the last one
    // that touched the same bytes, so it is only the fallback.
    await this.setReference(source.blob, song.settings?.reference_name || source.name || 'reference.wav', song.sourceId);
    navigate('controls');
    this.controls.querySelector('.music-reference-fields')?.scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
  }
  // The item's whole job: the song's score becomes the form's score, and the form shows
  // where it landed. The editor stays behind the form's own Edit score link.
  useScore(song) {
    if (this.busy || !song.score) return;
    closeMenus();
    if (['cover', 'transcribe'].includes(this.draft().mode)) this.selectWorkflow('generate');
    this.controls.querySelector('#music-abc').value = song.score;
    this.controls.querySelector('.music-advanced-fields').open = true;
    this.epoch++; this.sync();
    navigate('controls');
    const field = this.controls.querySelector('#music-abc-preview').closest('.field');
    field?.scrollIntoView({block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
    if (this.keeping) this.store(() => saveMusicDraft(this.savedDraft())).catch(() => {});
  }
  applyPlanFields(plan, score = '') {
    if (!plan || typeof plan !== 'object') return false;
    const field = id => this.controls.querySelector('#music-' + id);
    const put = (id, value) => {
      const input = field(id);
      if (input && value !== undefined && value !== null) input.value = String(value);
    };
    put('style', plan.style);
    put('lyrics', plan.instrumental ? '' : plan.lyrics);
    put('seed', plan.seed ?? '');
    if (plan.cot) put('cot', plan.cot);
    if (plan.abc || score) put('abc', score || plan.abc);
    put('steps', plan.steps);
    put('cfg-scale', plan.cfg_scale);
    for (const [name, value] of Object.entries(plan.sampling || {})) {
      put(name.replaceAll('_', '-'), value);
    }
    put('duration', plan.duration ?? '');
    put('max-duration', plan.max_duration ?? '');
    put('bpm', plan.bpm ?? '');
    put('keyscale', plan.keyscale ?? '');
    put('timesignature', plan.timesignature ?? '');
    put('language', plan.language ?? '');
    put('plan-caption', plan.plan_caption ?? '');
    if (plan.loop_depth !== undefined && plan.loop_depth !== null && field('loop-depth')?.querySelector(`option[value="${plan.loop_depth}"]`)) {
      field('loop-depth').value = String(plan.loop_depth);
    }
    this.epoch++;
    this.sync();
    this.setAbcFacts(field('abc')?.value || '');
    return true;
  }
  planFromDraft() {
    const draft = this.draft();
    const number = value => value === '' || value === null || value === undefined ? null : Number(value);
    const sampling = {};
    for (const name of SAMPLING_FIELDS) {
      if (draft[name] !== '' && draft[name] !== undefined) sampling[name] = Number(draft[name]);
    }
    const plan = {
      plan_version: 1, kind: 'music', style: draft.style, lyrics: draft.lyrics, mode: this.capabilities?.modes?.includes(draft.mode) ? draft.mode : 'generate',
      seed: number(draft.seed), cot: draft.cot, abc: draft.abc, instrumental: Boolean(draft.instrumental), steps: Number(draft.steps),
      cfg_scale: Number(draft.cfg_scale), transcription_task: draft.transcription_task, sampling,
      duration: number(draft.duration), max_duration: number(draft.max_duration), bpm: number(draft.bpm), keyscale: draft.keyscale,
      timesignature: draft.timesignature, language: draft.language, plan_caption: draft.plan_caption,
      loop_depth: (this.capabilities?.loop_depths || []).length ? number(draft.loop_depth) : null,
      score_semitones: 0, score_octaves: 0,
    };
    return plan;
  }
  savePlanFile() {
    const plan = this.planFromDraft();
    saveBlob(new Blob([JSON.stringify(plan, null, 2)], {type: 'application/json'}), 'music-plan.json');
  }
  async loadPlanFile(file) {
    try {
      const plan = JSON.parse(await file.text());
      if (!plan || typeof plan !== 'object' || plan.kind !== 'music') throw new Error(t('music.plan_json.invalid'));
      this.applyPlanFields(plan, plan.abc || plan.score || '');
      this.selectWorkflow(plan.mode === 'plan' ? 'plan' : 'generate');
      this.options.notify('info', t('music.plan_json.loaded'));
    } catch (error) {
      this.options.notify('error', error?.message || t('music.plan_json.invalid'));
    }
  }
  async downloadPlan(song) {
    const plan = song.metadata?.plan || {...this.planFromDraft(), score: song.score, seconds: song.seconds, seed: song.seed};
    saveBlob(new Blob([JSON.stringify(plan, null, 2)], {type: 'application/json'}), `music-${song.seed}-plan.json`);
  }
  remixSong(song) {
    if (this.busy || !song?.score) return;
    closeMenus();
    const plan = song.metadata?.plan || {...(song.settings || {}), mode: 'generate'};
    this.applyPlanFields({...plan, mode: 'generate'}, song.score);
    this.selectWorkflow('generate');
    this.controls.querySelector('.music-advanced-fields').open = true;
    navigate('controls');
    this.controls.querySelector('#music-style').focus();
  }
  renderPlan(song) {
    if (this.busy || !song?.score) return;
    closeMenus();
    const plan = song.metadata?.plan || {...(song.settings || {}), mode: 'generate'};
    this.applyPlanFields({...plan, mode: 'generate'}, song.score);
    this.selectWorkflow('generate');
    this.controls.querySelector('.music-advanced-fields').open = true;
    navigate('controls');
    this.controls.querySelector('#music-generate').focus();
  }
  async openExamples() {
    if (this.busy || this.hidden) return;
    const dialog = this.controls.querySelector('#music-examples-dialog');
    if (!dialog || dialog.open) return;
    dialog.showModal();
    await this.loadExamples(true);
  }
  async loadExamples(first = false) {
    const language = this.controls.querySelector('#music-examples-language');
    const family = this.controls.querySelector('#music-examples-family');
    const search = this.controls.querySelector('#music-examples-search');
    const list = this.controls.querySelector('#music-examples-list');
    const status = this.controls.querySelector('#music-examples-status');
    const query = new URLSearchParams();
    if (language.value) query.set('language', language.value);
    if (family.value) query.set('family', family.value);
    if (search.value.trim()) query.set('query', search.value.trim());
    try {
      const response = await fetch('/api/v1/music/examples' + (query.toString() ? '?' + query : ''), {cache: 'no-store'});
      const data = await response.json();
      if (!response.ok) throw new Error(refusal(data.error_code, data.error_values, data.error) || data.error || t('music.examples.error'));
      if (first) {
        const fill = (select, values, firstLabel) => {
          const current = select.value;
          select.replaceChildren(new Option(firstLabel, ''), ...values.map(value => new Option(value, value)));
          if (values.includes(current)) select.value = current;
        };
        fill(language, data.languages || [], t('music.examples.all_languages'));
        fill(family, data.families || [], t('music.examples.all_families'));
      }
      status.textContent = t('music.examples.count', {count: number(data.count), total: number(data.total)});
      list.replaceChildren(...(data.examples || []).map(item => {
        const button = document.createElement('button'); button.type = 'button'; button.className = 'music-example-item';
        const title = document.createElement('strong'); title.textContent = `${item.id} — ${item.style} (${item.language})`;
        const caption = document.createElement('span'); caption.className = 'caption'; caption.textContent = item.caption;
        button.append(title, caption);
        button.addEventListener('click', () => {
          this.controls.querySelector('#music-style').value = item.caption;
          this.controls.querySelector('#music-lyrics').value = item.lyrics || '';
          this.controls.querySelector('#music-examples-dialog').close();
          this.controls.dispatchEvent(new Event('input', {bubbles: true}));
          this.options.notify('info', t('music.examples.loaded', {id: item.id}));
        });
        return button;
      }));
    } catch (error) {
      status.textContent = error?.message || t('music.examples.error');
    }
  }
  openMashup() {
    if (this.busy || this.hidden) return;
    const dialog = this.controls.querySelector('#music-mashup-dialog');
    if (!dialog || dialog.open) return;
    this.controls.querySelector('#music-mashup-melody').value = this.controls.querySelector('#music-abc').value;
    this.controls.querySelector('#music-mashup-accompaniment').value = '';
    this.controls.querySelector('#music-mashup-status').textContent = '';
    dialog.showModal();
    this.controls.querySelector('#music-mashup-accompaniment').focus();
  }
  async combineMashup() {
    const dialog = this.controls.querySelector('#music-mashup-dialog');
    const status = this.controls.querySelector('#music-mashup-status');
    const melody = this.controls.querySelector('#music-mashup-melody').value;
    const accompaniment = this.controls.querySelector('#music-mashup-accompaniment').value;
    status.textContent = '';
    try {
      const response = await fetch('/api/v1/music/score/mashup', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({melody_abc: melody, accompaniment_abc: accompaniment}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(refusal(data.error_code, data.error_values, data.error) || data.error || t('music.mashup.error'));
      const abc = this.controls.querySelector('#music-abc');
      abc.value = data.abc;
      abc.dispatchEvent(new Event('input', {bubbles: true}));
      this.setAbcFacts(data.abc);
      this.scheduleEngraving();
      dialog.close();
    } catch (error) {
      status.textContent = error?.message || t('music.mashup.error');
    }
  }
  async transformScore(shift) {
    if (this.busy || this.hidden) return;
    const abc = this.controls.querySelector('#music-abc');
    if (!abc.value.trim()) {
      this.options.notify('error', t('music.score_tools.empty'));
      return;
    }
    try {
      const response = await fetch('/api/v1/music/score/transform', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({abc: abc.value, ...shift}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('music.score_tools.error'));
      abc.value = data.abc;
      abc.dispatchEvent(new Event('input', {bubbles: true}));
      this.setAbcFacts(data.abc);
      this.scheduleEngraving();
    } catch (error) {
      this.options.notify('error', error?.message || t('music.score_tools.error'));
    }
  }
  openRetake(song) {
    if (this.busy || !song?.metadata?.session_id || !this.capabilities?.retake) return;
    closeMenus();
    this.retakeSource = song;
    const dialog = this.controls.querySelector('#music-retake-dialog');
    const seconds = this.controls.querySelector('#music-retake-seconds');
    seconds.max = String(Math.max(0, song.seconds || 0));
    seconds.value = String(Math.min(song.seconds || 30, 30));
    this.controls.querySelector('#music-retake-prefix').value = song.score || '';
    this.controls.querySelector('#music-retake-seed').value = '';
    this.controls.querySelector('#music-retake-status').textContent = '';
    this.controls.querySelector('#music-retake-kind').value = 'time';
    this.syncRetakeDialog();
    dialog.showModal();
    seconds.focus();
  }
  syncRetakeDialog() {
    const kind = this.controls.querySelector('#music-retake-kind').value;
    this.controls.querySelector('#music-retake-time-field').hidden = kind !== 'time';
    this.controls.querySelector('#music-retake-score-field').hidden = kind !== 'score';
  }
  async startRetake() {
    const song = this.retakeSource;
    if (!song || this.busy) return;
    const kind = this.controls.querySelector('#music-retake-kind').value;
    const status = this.controls.querySelector('#music-retake-status');
    const seedValue = this.controls.querySelector('#music-retake-seed').value.trim();
    const seed = seedValue === '' ? null : Number(seedValue);
    if (seed !== null && (!Number.isInteger(seed) || seed < 0 || seed > 4294967295)) {
      status.textContent = t('music.run.seedRange', {maximum: '4294967295'});
      return;
    }
    const payload = {kind: 'music', backend: this.capabilities.backend_id, mode: 'retake',
      retake_of: song.metadata?.session_id, seed, count: 1, client_id: this.options.clientId, library_id: this.options.libraryId};
    if (kind === 'time') {
      const seconds = Number(this.controls.querySelector('#music-retake-seconds').value);
      if (!Number.isFinite(seconds) || seconds < 0 || seconds > (song.seconds || 600)) {
        status.textContent = t('music.retake.bad_seconds'); return;
      }
      payload.retake_seconds = seconds;
    } else {
      const prefix = this.controls.querySelector('#music-retake-prefix').value;
      if (!prefix.trim()) { status.textContent = t('music.retake.bad_prefix'); return; }
      payload.retake_abc_prefix = prefix;
    }
    this.controls.querySelector('#music-retake-dialog').close();
    this.submittedRun = payload;
    this.pending = true; this.showGeneration = true; this.ensureLiveAudio(); this.sync(); this.options.onBusyChange();
    try {
      const answer = await document.getElementById('model-download').post('/music/operations', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
      });
      const operation = await answer.json();
      if (!answer.ok) throw new Error(refusal(operation.error_code, operation.error_values, operation.error) || t('music.error.start_failed'));
      this.setOperation(operation);
      navigate('preview');
      document.dispatchEvent(new CustomEvent('music-submitted'));
    } catch (error) {
      this.options.notify('error', error?.message || t('music.error.start_failed'));
    } finally {
      this.pending = false;
      this.sync();
      this.options.onBusyChange();
    }
  }
  async downloadFlac(song, trigger) {
    if (!song?.blob) return;
    try {
      const response = await fetch(`/api/v1/operations/${encodeURIComponent(song.id)}/flac`, {cache: 'no-store'});
      if (!response.ok) throw new Error(t('music.error.flac'));
      saveBlob(await response.blob(), `music-${song.seed}.flac`);
    } catch (error) {
      this.options.notify('error', error?.message || t('music.error.flac'));
    }
  }
  ensureLiveAudio() {
    if (!this.capabilities?.streaming || !this.options.autoplay?.()) return null;
    try {
      if (!this.liveAudio && typeof AudioContext !== 'undefined') {
        this.liveAudio = new AudioContext();
        this.liveGain = this.liveAudio.createGain();
        this.liveGain.connect(this.liveAudio.destination);
      }
      this.liveAudio?.resume?.().catch(() => {});
    } catch (_) { this.liveAudio = null; }
    return this.liveAudio;
  }
  stopLivePreview() {
    const preview = this.livePreview;
    this.livePreview = null;
    preview?.controller?.abort();
    for (const node of preview?.nodes || []) {
      try { node.stop(); } catch (_) { /* A finished node cannot stop. */ }
    }
  }
  async startLivePreview(operation) {
    if (!this.capabilities?.streaming || !this.options.autoplay?.()) return;
    if (operation?.client_id !== this.options.clientId) return;
    if (['plan', 'transcribe'].includes(operation.mode)) return;
    if (this.livePreview?.id === operation.id) return;
    this.stopLivePreview();
    const context = this.ensureLiveAudio();
    if (!context) return;
    const state = {id: operation.id, context, controller: new AbortController(), nextTime: 0, nodes: [], segments: []};
    this.livePreview = state;
    try {
      const response = await fetch(`/api/v1/operations/${encodeURIComponent(operation.id)}/stream`, {
        signal: state.controller.signal, cache: 'no-store',
      });
      if (!response.ok || !response.body) {
        if (this.livePreview === state) this.livePreview = null;
        return;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = '';
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        pending += decoder.decode(value, {stream: true});
        let end;
        while ((end = pending.indexOf('\n')) >= 0) {
          const line = pending.slice(0, end).trim(); pending = pending.slice(end + 1);
          if (!line || this.livePreview !== state) continue;
          let item; try { item = JSON.parse(line); } catch (_) { continue; }
          if (item.type === 'audio') this.playLiveChunk(context, state, item);
        }
      }
    } catch (error) {
      if (error?.name !== 'AbortError') this.livePreview = this.livePreview === state ? null : this.livePreview;
    }
  }
  playLiveChunk(context, state, item) {
    try {
      const bytes = Uint8Array.from(atob(item.pcm), character => character.charCodeAt(0));
      const frames = Math.floor(bytes.length / 4);
      if (!frames) return;
      const sampleRate = Number(item.sample_rate) || 48000;
      const buffer = context.createBuffer(2, frames, sampleRate);
      const left = buffer.getChannelData(0), right = buffer.getChannelData(1);
      const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
      for (let index = 0; index < frames; index++) {
        left[index] = view.getInt16(index * 4, true) / 32768;
        right[index] = view.getInt16(index * 4 + 2, true) / 32768;
      }
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(this.liveGain || context.destination);
      const start = Math.max(context.currentTime + 0.03, state.nextTime || 0);
      source.start(start);
      const audioStart = Number.isFinite(Number(item.start)) ? Number(item.start) / sampleRate : (state.nextPosition || 0);
      const audioEnd = audioStart + buffer.duration;
      state.segments.push({contextStart: start, contextEnd: start + buffer.duration, audioStart, audioEnd});
      state.nextTime = start + buffer.duration;
      state.nextPosition = audioEnd;
      state.nodes.push(source);
    } catch (_) { /* A preview chunk is optional. */ }
  }
  livePosition(preview, now = preview?.context?.currentTime || 0) {
    let position = 0;
    for (const segment of preview?.segments || []) {
      if (now < segment.contextStart) return position;
      if (now <= segment.contextEnd) return segment.audioStart + (now - segment.contextStart);
      position = segment.audioEnd;
    }
    return position;
  }
  openAbcEditor() {
    if (this.busy || this.hidden || this.needsReference()) return;
    const dialog = this.controls.querySelector('#music-abc-dialog');
    if (!dialog || dialog.open) return;
    this.controls.querySelector('.music-advanced-fields').open = true;
    dialog.showModal();
    this.controls.querySelector('#music-abc').focus();
    this.setAbcFacts(this.controls.querySelector('#music-abc').value);
    this.scheduleEngraving();
  }
  closeAbcEditor(focus = true) {
    const dialog = this.controls.querySelector('#music-abc-dialog');
    if (!dialog?.open) return;
    clearTimeout(this.engraveTimer);
    this.engraveTimer = null;
    this.abcReturnFocus = focus;
    dialog.close();
  }
  // The sheet must follow the text, so this listens to `input` rather than abcjs's own
  // Editor, which binds onkeyup and onchange as element properties and misses a
  // programmatic value set.
  // The sheet draws the key and meter as symbols. This line says them in words.
  setAbcFacts(score) {
    const facts = this.controls.querySelector('#music-abc-facts');
    if (!facts) return;
    const parsed = musicScore(score);
    const meters = [...new Set((String(score || '').match(/^M:\s*(\S+)/gm) || []).map(line => line.replace(/^M:\s*/, '')))];
    const tempo = String(parsed.tempo || '').match(/=\s*(\d+(?:\.\d+)?)/)?.[1];
    const items = [
      [t('music.score.key'), parsed.key],
      [t('music.score.meter'), meters.join(', ')],
      [t('music.score.tempo'), tempo ? tempo + ' BPM' : ''],
    ].filter(([, value]) => value);
    // A label over its value, in columns: three facts read as a table, and each one keeps
    // its own name instead of running into the next when the line is copied out.
    facts.replaceChildren(...items.map(([name, value]) => {
      const pair = document.createElement('div');
      const label = document.createElement('dt'); label.textContent = name;
      const data = document.createElement('dd'); data.textContent = value;
      pair.append(label, data); return pair;
    }));
    facts.hidden = !items.length;
  }
  scheduleEngraving() {
    clearTimeout(this.engraveTimer);
    this.engraveTimer = setTimeout(() => { this.engraveTimer = null; this.engraveAbc(); }, 250);
  }
  engraveDetails(pane, score) {
    if (pane.dataset.engraved === '1') return;
    renderNotation(pane, score).then(() => { pane.dataset.engraved = '1'; }).catch(() => {
      pane.textContent = t('music.error.engraving_source');
    });
  }
  scoreLimitError(score) {
    const count = Array.from(score).length;
    // The form can take input before the studio's music record arrives. A limit that is not
    // known yet cannot be checked here; the server refuses an over-long score anyway.
    const limit = this.capabilities?.max_score_characters;
    return limit !== undefined && count > limit
      ? t('music.run.score_too_long', {count: number(count), limit: number(limit)}) : '';
  }
  async engraveAbc() {
    const dialog = this.controls.querySelector('#music-abc-dialog');
    const pane = this.controls.querySelector('#music-abc-notation');
    const status = this.controls.querySelector('#music-abc-status');
    if (!dialog?.open) return;
    if (this.engraving) { this.engravePending = true; return; }
    this.engraving = true;
    try {
      do {
        this.engravePending = false;
        const score = this.controls.querySelector('#music-abc').value;
        const error = this.scoreLimitError(score);
        if (error || !score.trim()) {
          pane.replaceChildren();
          this.setAbcFacts('');
          status.textContent = error;
          break;
        }
        this.setAbcFacts(score);
        status.textContent = '';
        try {
          const {warnings} = await renderNotation(pane, score);
          status.textContent = warnings ? t('music.error.notation_warning') : '';
        } catch (_) {
          pane.replaceChildren();
          status.textContent = t('music.error.engraving');
        }
      } while (this.engravePending);
    } finally { this.engraving = false; }
  }
  store(action) {
    const pending = this.storageQueue.then(action);
    this.storageQueue = pending.then(value => { this.storageFailure = ''; return value; }, error => {
      if (this.storageFailure !== error.message) this.options?.notify('error', t('music.error.save', {message: error.message}));
      this.storageFailure = error.message;
    });
    return pending;
  }
  setKeeping(on) {
    return this.changeKeeping(on).catch(() => {});
  }
  async changeKeeping(on) {
    if (this.keeping === on) return;
    const first = this.keeping === undefined;
    this.keeping = on;
    const epoch = this.epoch;
    if (!on) {
      // The carried inputs are read first, so a failed clear below cannot leave them unread.
      if (first) {
        await this.takeSwitchInputs().catch(error => this.options?.notify('error', t('page.switch.failed', {message: error.message})));
        this.sync();
      }
      await this.store(clearMusic);
      // The stored originals went with the store. A song that comes back without one
      // offers its own audio and nothing more.
      for (const song of this.songs) delete song.sourceId;
      return;
    }
    if (first) {
      try {
        const draft = await musicDraft();
        if (!this.keeping || this.epoch !== epoch) return;
        if (draft) {
          this.applyDraftFields(draft);
          await this.restoreReference(draft.reference, epoch);
          this.selectWorkflow(draft.mode || 'generate');
        }
        await this.restoreSongs();
        await this.store(sweepMusicSources).catch(() => {});
      } catch (error) { this.options?.notify('error', t('music.error.restore', {message: error.message})); }
    } else {
      if (this.reference) await this.persistReference().catch(() => {});
      else await this.store(() => saveMusicDraft(this.savedDraft())).catch(() => {});
      await this.store(async () => { for (const song of this.songs) await saveMusicSong(song); });
    }
    this.sync();
  }
  applyDraftFields(draft) {
    for (const [key, value] of Object.entries(draft)) {
      const input = this.controls.querySelector('#music-' + key.replaceAll('_', '-'));
      if (input && input.type !== 'file') { if (input.type === 'checkbox') input.checked = Boolean(value); else input.value = value; }
    }
    if (draft.instrumental) this.controls.querySelector('#music-lyrics').value = '';
  }
  // With Keep on, the one Music draft already serves every model. With Keep off nothing is
  // stored, so a model switch carries the inputs across its reload in this tab alone.
  async stashForSwitch(backend) {
    if (this.keeping) return;
    const reference = this.reference ? {blob: this.reference.blob, name: this.reference.name} : null;
    await stashCarry({workspace: 'music', backend, keeping: false, inputs: {...this.draft(), reference},
      withoutMedia: carried => ({inputs: {...carried, reference: null}, dropped: carried.reference ? [carried.reference.name] : []})});
  }
  async takeSwitchInputs() {
    const before = this.reference;
    const carried = await takeCarry('music', false);
    if (!carryFits(carried, this.capabilities?.backend_id)) return;
    const draft = carried.inputs;
    if (draft) {
      this.applyDraftFields(draft);
      // A paste or a drop that landed during the read is newer than the carried recording.
      if (draft.reference?.blob instanceof Blob && this.reference === before) {
        this.reference = {blob: draft.reference.blob, name: draft.reference.name || 'reference.wav', sourceId: ''};
        this.updateReference();
      }
      this.selectWorkflow(draft.mode || 'generate');
    }
    const notes = [];
    if (carried.error) notes.push(t('page.switch.failed', {message: carried.error}));
    if (carried.dropped.length) notes.push(t('page.switch.dropped', {names: carried.dropped.join(', ')}));
    if (notes.length) this.options?.notify('info', notes.join(' '));
  }
  // A draft from this version points at the stored bytes. One from the version before it
  // carries the bytes; loading it once puts them in the store and rewrites the pointer.
  async restoreReference(saved, epoch) {
    if (!saved) return;
    if (saved.sourceId) {
      const source = await musicSource(saved.sourceId).catch(() => null);
      if (!this.keeping || this.epoch !== epoch || !(source?.blob instanceof Blob)) return;
      this.reference = {blob: source.blob, name: saved.name || source.name, sourceId: saved.sourceId};
      this.updateReference();
      return;
    }
    if (!(saved.blob instanceof Blob)) return;
    this.reference = {blob: saved.blob, name: saved.name || 'reference.wav', sourceId: ''};
    this.updateReference();
    this.referenceReady = this.persistReference();
    await this.referenceReady.catch(() => {});
  }
  async restoreSongs() {
    const epoch = this.restoreEpoch = (this.restoreEpoch || 0) + 1;
    const saved = await musicSongs();
    if (!this.keeping || epoch !== this.restoreEpoch) return;
    this.songs = saved.sort((a, b) => a.createdAt - b.createdAt);
    if (!this.songs.some(song => song.id === this.selectedId)) this.selectedId = preferredGalleryId('music', this.songs, this.keeping) || this.songs.at(-1)?.id;
    this.renderSongs();
  }
  // The figure beside the run button, from the constants the backend measured. The
  // engine chooses the song length, so only the lyrics sent move it, and an instrumental
  // also pays for the melody plan it transfers. `MusicEstimate.seconds` holds the same line.
  estimateText(draft) {
    const estimate = this.capabilities?.estimate;
    if (!estimate) return '';
    const lyrics = Array.from((draft.lyrics || '').trim()).length;
    let figure = null;
    if (draft.mode === 'plan') figure = estimate.plan_seconds;
    else if (draft.mode === 'cover') figure = estimate.cover_seconds;
    else if (draft.mode === 'transcribe') figure = estimate.transcribe_seconds;
    else if (draft.mode === 'generate') {
      figure = estimate.generate_base_seconds + estimate.generate_seconds_per_lyric_character * lyrics;
      if (draft.instrumental) figure += estimate.instrumental_extra_seconds;
    }
    const count = draft.mode === 'transcribe' ? 1 : Number(draft.count);
    return figure ? t('form.estimate.about', {time: spell(figure * count)}) : '';
  }
  sync() {
    const draft = this.draft();
    this.controls.querySelectorAll('[data-form=music]').forEach(element => element.requestUpdate?.());
    const transcribe = draft.mode === 'transcribe', coverSong = draft.mode === 'cover';
    const needsReference = transcribe || coverSong, scoreOnly = draft.mode === 'plan';
    const modes = new Set(this.capabilities?.modes || ['generate', 'plan', 'transcribe', 'cover']);
    const referenceOffered = modes.has('cover') || modes.has('transcribe');
    this.controls.querySelector('.music-reference-fields').hidden = !referenceOffered;
    const allowedPlanning = new Set(this.capabilities?.planning_modes || ['full', 'melody', 'off']);
    const allowedSampling = new Set(this.capabilities?.sampling_fields || SAMPLING_FIELDS);
    this.controls.querySelector('.music-reference-scope').hidden = !this.reference;
    this.controls.querySelectorAll('.music-generation-fields').forEach(section => { section.hidden = transcribe; });
    this.controls.querySelectorAll('.music-composition-fields').forEach(field => { field.hidden = needsReference; });
    this.controls.querySelectorAll('.music-synthesis-fields').forEach(field => { field.hidden = transcribe; });
    this.controls.querySelectorAll('.music-sound-fields').forEach(field => { field.hidden = transcribe || scoreOnly; });
    const planControls = Boolean(this.capabilities?.plan_controls);
    const durationControls = Boolean(this.capabilities?.duration_range);
    this.controls.querySelectorAll('.music-plan-fields').forEach(field => { field.hidden = transcribe || !planControls; });
    this.controls.querySelectorAll('.music-duration-fields').forEach(field => { field.hidden = transcribe || !durationControls; });
    const loopDepths = this.capabilities?.loop_depths || [];
    this.controls.querySelectorAll('.music-loop-fields').forEach(field => { field.hidden = !loopDepths.length; });
    this.controls.querySelectorAll('.music-score-tools').forEach(tool => { tool.hidden = !this.capabilities?.score_tools; });
    const examplesButton = this.controls.querySelector('#music-examples-open');
    if (examplesButton) examplesButton.hidden = !this.capabilities?.prompt_examples;
    for (const name of SAMPLING_FIELDS) {
      const field = this.controls.querySelector('#music-' + name.replaceAll('_', '-'));
      if (field?.closest('.field')) field.closest('.field').hidden = !allowedSampling.has(name) || transcribe;
    }
    this.controls.querySelector('#music-style-presets').hidden = transcribe;
    this.controls.querySelector('#music-genre-presets').hidden = transcribe;
    this.syncGenre();
    this.syncStyleWarning(draft);
    this.controls.querySelector('#music-style').disabled = transcribe;
    this.controls.querySelector('#music-style').required = !transcribe;
    this.controls.querySelector('#music-lyrics').disabled = transcribe;
    this.controls.querySelectorAll('[data-music-section]').forEach(button => { button.disabled = transcribe || this.busy; });
    this.controls.querySelector('#music-lyrics').required = !transcribe && !draft.instrumental;
    const cot = this.controls.querySelector('#music-cot');
    cot.disabled = needsReference;
    for (const option of cot.options) {
      option.disabled = !allowedPlanning.has(option.value) || (option.value === 'off' && (scoreOnly || draft.instrumental));
    }
    if (cot.selectedOptions[0]?.disabled) {
      cot.value = allowedPlanning.has('full') ? 'full' : (cot.options[0]?.value || 'full');
    }
    this.controls.querySelector('#music-abc').disabled = needsReference;
    const abc = this.controls.querySelector('#music-abc').value;
    const abcPreview = this.controls.querySelector('#music-abc-preview');
    abcPreview.textContent = abc.trim() ? abc : t('music.score.empty');
    abcPreview.classList.toggle('is-empty', !abc.trim());
    // A cover or a transcription carries no score, so the door says why it is off
    // instead of returning silently when it is pressed.
    const abcEdit = this.controls.querySelector('#music-abc-edit');
    abcEdit.textContent = abc.trim() ? t('music.score.edit') : t('music.score.add');
    abcEdit.disabled = this.busy || needsReference;
    this.controls.querySelector('#music-abc-hint').textContent = needsReference ? t('music.score.title_reference')
      : this.busy ? t('music.score.title_busy') : t('music.score.hint');
    abcEdit.setAttribute('aria-describedby', 'music-abc-hint');
    // The door's second line names what this mode does with a recording. It sits inside
    // the door, one line like the Video form's media door, so the field keeps its shape.
    this.controls.querySelector('#music-reference-note').textContent = transcribe
      ? t('music.reference.note_transcribe')
      : coverSong ? t('music.reference.note_cover')
        : draft.mode === 'plan' ? t('music.reference.note_plan')
          : t('music.reference.note_generate');
    const record = this.controls.querySelector('#music-reference-record');
    record.hidden = Boolean(this.reference);
    record.textContent = this.recording ? t('music.common.stop') : this.recordingPending ? t('music.reference.opening') : t('music.reference.record');
    record.disabled = this.busy || this.recordingPending;
    const recordHelp = this.controls.querySelector('#music-reference-action-help');
    recordHelp.hidden = record.hidden;
    recordHelp.textContent = this.recording ? t('music.reference.title_stop')
      : this.busy ? t('music.reference.title_busy') : t('music.reference.title_idle', {time: seconds(RECORD_SECONDS)});
    record.setAttribute('aria-describedby', 'music-reference-action-help');
    this.paintRecordingStatus();
    if ((this.busy || this.hidden || needsReference) && this.controls.querySelector('#music-abc-dialog').open) {
      this.closeAbcEditor(false);
    }
    for (const key of ['steps', 'cfg-scale']) this.controls.querySelector('#music-' + key).disabled = transcribe || scoreOnly;
    this.controls.querySelector('#music-count').disabled = transcribe;
    this.controls.querySelector('#music-seed').disabled = transcribe;
    const [hint, action, target] = EMPTY_COPY[draft.mode] || EMPTY_COPY.generate;
    this.querySelector('#music-empty-hint').textContent = hint;
    this.querySelector('#music-write span').textContent = action;
    this.querySelector('#music-write use').setAttribute('href', target === 'task' ? '#i-layout' : '#i-text');
    const seed = this.controls.querySelector('#music-seed').value.trim();
    this.controls.querySelector('#music-advanced-values').textContent = [
      transcribe || scoreOnly ? t('music.summary.score_only') : t('music.summary.steps', {count: draft.steps}),
      transcribe || scoreOnly ? null : t('music.summary.guidance', {value: draft.cfg_scale}),
      seed ? t('music.summary.seed', {value: seed}) : t('music.summary.random_seed'),
    ].filter(Boolean).join(t('ui.list.separator'));
    // The API counts Unicode code points before trimming, including emoji.
    const {count: characters, limit} = lyricLength(draft.lyrics, this.capabilities);
    const lyricsLimit = limit || Infinity;
    const lyricsOver = !transcribe && characters > lyricsLimit;
    const lyricsCount = this.controls.querySelector('#music-lyrics-count');
    lyricsCount.textContent = Number.isFinite(lyricsLimit)
      ? t('music.lyrics.count', {count: number(characters), limit: number(lyricsLimit)}) : '';
    lyricsCount.classList.toggle('is-over', lyricsOver);
    const missing = this.missingInput(draft, transcribe, needsReference, characters, lyricsOver ? lyricsLimit : 0);
    const ready = !this.recording && !this.recordingPending && !missing;
    this.controls.disabled = this.busy || this.hidden;
    this.querySelectorAll('[data-music-send]').forEach(button => { button.disabled = this.busy || button.dataset.stub === 'true'; });
    this.querySelectorAll('[data-music-reuse]').forEach(button => { button.disabled = this.busy; });
    // A control that cannot act is off and says why, rather than taking the press
    // and returning in silence.
    this.querySelectorAll('[data-music-score]').forEach(button => {
      button.disabled = this.busy;
    });
    this.querySelectorAll('[data-music-more]').forEach(button => {
      button.disabled = this.busy;
      button.setAttribute('aria-disabled', String(this.busy));
    });
    this.querySelectorAll('.music-action-help').forEach(help => {
      help.hidden = !this.busy;
      help.textContent = t('music.actions.title_busy');
    });
    const downloadAll = this.querySelector('#music-download-all');
    const clearAll = this.querySelector('#music-clear-all');
    if (downloadAll) downloadAll.disabled = !this.songs.length;
    if (clearAll) clearAll.disabled = !this.songs.length || this.busy;
    this.querySelectorAll('[data-music-cover]').forEach(button => { button.disabled = this.busy; });
    this.syncRunButton(draft, ready, missing);
    const generating = this.pending || this.operation?.kind === 'music';
    const previewingGeneration = generating && this.showGeneration !== false;
    const generationView = this.querySelector('.music-generation');
    generationView.hidden = !previewingGeneration;
    // A run takes the focus as it starts, so the preview a person is watching answers the
    // arrow keys and the transport without a click.
    const generationKey = previewingGeneration ? (this.operation?.id || 'pending') : '';
    if (generationKey && this.focusedGeneration !== generationKey) {
      this.focusedGeneration = generationKey;
      generationView.focus({preventScroll: true});
    } else if (!generationKey) {
      this.focusedGeneration = '';
    }
    this.querySelector('.music-empty').hidden = this.songs.length > 0 || generating;
    for (const card of this.querySelectorAll('.music-song, .music-output-details')) card.hidden = previewingGeneration || card.dataset.songId !== this.selectedId;
    if (!previewingGeneration) this.engraveSheet();
    if (previewingGeneration || this.hidden) { this.closeDetails(false); this.closeScore(false); }
    const scores = this.songs.filter(song => !song.blob).length, recordings = this.songs.length - scores;
    // The head names what the shelf holds, and what happens to it, the way the Image strip
    // does. It is the first child, so the shared head rule sets it at the left edge.
    const songs = plural(recordings, t('music.shelf.songs'));
    const shelf = scores ? t('music.shelf.both', {songs, scores: plural(scores, t('music.shelf.scores'))}) : songs;
    this.querySelector('.music-count').textContent = this.keeping
      ? t('music.shelf.kept', {count: shelf})
      : t('music.shelf.tab', {count: shelf});
    const progress = this.operation?.progress || {};
    this.querySelector('.music-generation-label').textContent = this.operation?.status === 'stopping' ? t('music.generation.stopping')
      : progress.stage === 'preparing' ? t('music.generation.loading') : progress.stage === 'transcribing' ? t('music.generation.transcribing_reference') : this.runVerb(this.operation?.mode || draft.mode);
    const model = this.operation?.model || this.capabilities?.name;
    const progressText = ['preparing', 'transcribing'].includes(progress.stage) ? ''
      : progress.total > 0 ? t('music.generation.steps', {step: progress.step, total: progress.total})
      : progress.step > 0 ? plural(progress.step, t('music.generation.tokens')) : t('music.generation.composing_recording');
    this.querySelector('.music-generation-detail').textContent = generating
      ? (model && progressText ? t('music.generation.detail', {model, progress: progressText}) : progressText || model || '') : '';
    const started = Number(this.operation?.started_at) || 0;
    const elapsed = started ? Math.max(0, Math.floor(Date.now() / 1000 - started)) : 0;
    this.querySelector('.music-generation-elapsed').textContent =
      Math.floor(elapsed / 60) + ':' + String(elapsed % 60).padStart(2, '0');
    this.syncBackgroundPlayback();
  }
  // What the run still needs, in the order a person fills the form, or empty when it is ready.
  missingInput(draft, transcribe, needsReference, characters, lyricsLimit) {
    if (transcribe) return this.reference ? '' : t('music.run.need_recording');
    if (!draft.style.trim()) return t('music.run.need_style');
    const style = Array.from(draft.style).length;
    // The form can take input before the studio's music record arrives. A limit that is not
    // known yet cannot be checked here; the server refuses an over-long style anyway.
    if (this.capabilities && style > this.capabilities.max_style_characters) {
      return t('music.run.style_too_long', {count: number(style), limit: number(this.capabilities.max_style_characters)});
    }
    const scoreError = draft.mode === 'cover' ? '' : this.scoreLimitError(draft.abc);
    if (scoreError) return scoreError;
    const maximum = 2 ** 32 - Number(draft.count);
    const seed = Number(draft.seed);
    if (!Number.isInteger(seed) || seed < 0 || seed > maximum) return t('music.run.seedRange', {maximum});
    if (lyricsLimit) return t('music.run.lyrics_too_long', {count: number(characters), limit: number(lyricsLimit)});
    const textLimit = this.capabilities?.max_text_characters;
    if (textLimit && style + characters > textLimit) {
      return t('music.run.text_too_long', {limit: number(textLimit)});
    }
    if (needsReference && !this.reference) return t('music.run.need_recording');
    return '';
  }
  // The verb of a run of this mode, which the stage and the button both show.
  runVerb(mode) {
    return t({plan: 'music.generation.composing', transcribe: 'music.generation.transcribing', cover: 'music.generation.covering', retake: 'music.generation.retaking'}[mode] || 'music.generation.generating');
  }
  // The run button is the shared one, and it keeps its verb. The shared status bar owns
  // Cancel, so this button waits disabled while a run goes. Its second line says what the
  // form still needs, or that this tab's run is going, and the time only when neither holds.
  syncRunButton(draft, ready, missing) {
    if (!this.generateButton) return;
    const own = this.ownOperation;
    const stopping = Boolean(own) && (this.stopping || own.status === 'stopping');
    const starting = Boolean(this.pending || this.coverStarting) && !own;
    const state = stopping ? 'stopping' : starting ? 'starting' : own ? 'busy' : 'idle';
    this.generateButton.dataset.state = state;
    const labels = this.generateButton.querySelector('run-button');
    const sub = this.generateButton.querySelector('.sub');
    // A mode that makes no song names its own verb, as Voice's Edit does.
    if (labels) {
      labels.dataset.state = state; labels.dataset.mode = 'generate';
      labels.dataset.label = draft.mode === 'generate' ? '' : t('music.run.' + draft.mode);
    }
    this.generateButton.disabled = state !== 'idle' || !this.capabilities || !ready || this.busy;
    if (sub) sub.textContent = starting ? t('music.run.preparing')
      : own ? this.runVerb(own.kind === 'music' ? own.mode : draft.mode)
        : this.recording ? t('music.run.stop_recording_first')
          : missing || this.estimateText(draft) || t(MODE_CAPTIONS[draft.mode] || 'music.mode_caption.generate');
  }
  setOperation(operation) {
    if (operation?.kind === 'music' && this.operation?.id !== operation.id) this.showGeneration = true;
    const previous = this.operation;
    const stopped = !operation && Boolean(previous) && this.restoreOnStop;
    this.operation = operation;
    if (!this.ownOperation) this.stopping = false;
    if (operation?.kind === 'music' && ['running', 'queued'].includes(operation.status)) {
      this.startLivePreview(operation);
    } else if (operation?.status === 'succeeded' && operation.id === this.livePreview?.id) {
      // Keep the preview playing until the completed song hands it over at the same position.
      this.livePreview.awaiting = true;
    } else if (!operation && this.livePreview && previous?.id === this.livePreview.id) {
      // The active slot empties before the result imports; keep the preview until it does.
      this.livePreview.awaiting = true;
    } else if (!(this.livePreview?.awaiting && !operation)) {
      this.stopLivePreview();
    }
    if (stopped) this.restoreInputs();
    this.sync();
    this.syncGallery();
  }
  async generate() {
    if (this.generateButton.disabled || this.busy) return;
    if (this.recording || this.recordingPending) return this.options.notify('info', t('music.error.stop_recording_first'));
    if (!Array.from(this.controls.querySelectorAll('input, textarea, select')).every(input => input.disabled || input.reportValidity())) return;
    const draft = this.draft();
    if (['generate', 'plan'].includes(draft.mode) && draft.abc.trim() && draft.cot === 'off') return this.options.notify('error', t('music.error.planning_for_score'));
    this.pending = true;
    this.showGeneration = true;
    this.sync();
    this.options.onBusyChange();
    try {
      const needsReference = ['transcribe', 'cover'].includes(draft.mode);
      // The source record is written before the run starts, so the imported song can
      // point at the recording that made it. A failed store still lets the run go.
      if (needsReference && this.reference) await this.referenceReady?.catch(() => {});
      const sent = needsReference ? this.reference : null;
      const reference = sent
        ? {reference_audio: await blobBase64(sent.blob), reference_name: sent.name} : {};
      const scoreOnly = ['plan', 'transcribe'].includes(draft.mode);
      // The sampling fields travel as one object, and a blank field keeps the engine's
      // own value for that stage.
      const sampling = {};
      const allowedSampling = new Set(this.capabilities?.sampling_fields || SAMPLING_FIELDS);
      for (const name of SAMPLING_FIELDS) {
        if (allowedSampling.has(name) && draft[name] !== '') sampling[name] = Number(draft[name]);
        delete draft[name];
      }
      if (this.capabilities?.plan_controls || this.capabilities?.duration_range) {
        for (const name of ['duration', 'max_duration', 'bpm']) {
          draft[name] = draft[name] === '' ? null : Number(draft[name]);
        }
      } else {
        for (const name of ['duration', 'max_duration', 'bpm', 'keyscale', 'timesignature', 'language', 'plan_caption']) {
          delete draft[name];
        }
      }
      if ((this.capabilities?.loop_depths || []).length) {
        draft.loop_depth = Number(draft.loop_depth);
      } else {
        delete draft.loop_depth;
      }
      this.ensureLiveAudio();
      const payload = {...draft, ...reference, sampling, steps: scoreOnly ? 32 : Number(draft.steps), cfg_scale: scoreOnly ? 1 : Number(draft.cfg_scale), count: 1,
        abc: ['generate', 'plan'].includes(draft.mode) ? draft.abc : '',
        // Transcribe hides Style and Lyrics, so words a run kept there stay off the wire.
        style: draft.mode === 'transcribe' ? '' : draft.style, lyrics: draft.mode === 'transcribe' ? '' : draft.lyrics,
        cot: ['transcribe', 'cover'].includes(draft.mode) ? (draft.transcription_task === 'full' ? 'full' : 'melody') : draft.cot, instrumental: draft.mode === 'transcribe' ? false : draft.instrumental,
        seed: draft.mode === 'transcribe' || draft.seed === '' ? null : Number(draft.seed), kind: 'music',
        backend: this.capabilities.backend_id, client_id: this.options.clientId, library_id: this.options.libraryId};
      const count = draft.mode === 'transcribe' ? 1 : Number(draft.count);
      if (count > 1) payload.items = Array.from({length: count}, (_, index) => ({seed: payload.seed === null ? null : payload.seed + index}));
      this.submittedRun = payload;
      const answer = await document.getElementById('model-download').post('/music/operations', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
      });
      const operation = await answer.json();
      if (!answer.ok) throw new Error(refusal(operation.error_code, operation.error_values, operation.error) || t('music.error.start_failed'));
      if (sent?.sourceId) {
        const ids = Array.from({length: count}, (_, index) => count > 1 ? operation.id + ':' + index : operation.id);
        for (const id of ids) this.submittedSources.set(id, sent);
        // The link lives in the store, so a tab that did not start the run can still find
        // the recording when it imports the song.
        await Promise.all(ids.map(id => putMusicLink({id, sourceId: sent.sourceId, name: sent.name}))).catch(() => {});
      }
      this.setOperation(operation);
      this.clearInputs();
      navigate('preview');
      document.dispatchEvent(new CustomEvent('music-submitted'));
    } catch (error) {
      const message = error instanceof TypeError ? t('form.error.serverSilent')
        : error instanceof SyntaxError ? t('music.error.start_failed') : (error.message || t('music.error.start_failed'));
      this.options.notify('error', message);
    }
    finally { this.pending = false; this.sync(); this.options.onBusyChange(); }
  }
  // The run sheet reads the request the page sent, then follows the sampler.
  openRunDetails() {
    const settings = this.operation?.settings || this.submittedRun || {};
    openRunSheet({
      kind: 'music',
      model: (this.operation?.model || this.capabilities?.name),
      mode: this.operation?.mode || settings.mode || this.submittedRun?.mode,
      request: settings,
      memoryCheck: this.operation?.memory_check,
      live: () => {
        const progress = this.operation?.progress || {};
        const started = Number(this.operation?.started_at) || 0;
        return {
          status: this.operation?.status === 'stopping' ? 'stopping' : 'running',
          stage: progress.stage || progress.label,
          step: progress.step,
          total: progress.total,
          // A finished operation keeps the time it took, instead of counting on.
          elapsedSeconds: started
            ? (Number(this.operation?.finished_at) || Date.now() / 1000) - started
            : -1,
        };
      },
    });
  }
  async importOperation(operation, answer) {
    if (operation.batch_total) {
      const manifest = await answer.json();
      for (const item of manifest.items || []) {
        const id = operation.id + ':' + item.index;
        if (this.songs.some(song => song.id === id)) continue;
        const response = await fetch(item.result_url, {cache: 'no-store'});
        if (!response.ok) throw new Error(t('music.error.batch_load'));
        await this.importSong({...operation, ...item, id, result_url: item.result_url, started_at: item.started_at, batch_total: null}, response);
      }
    } else await this.importSong(operation, answer);
  }
  async importSong(operation, answer) {
    const existing = this.songs.find(song => song.id === operation.id);
    if (existing) {
      // Another tab may have imported it first, before the link that names the source.
      if (this.keeping && !existing.sourceId) {
        const source = await this.sourceFor(operation.id);
        if (source?.sourceId) { await this.attachSource(existing, source); this.renderSongs(); }
      }
      return;
    }
    const scoreOnly = (answer.headers.get('content-type') || '').includes('application/json');
    const blob = scoreOnly ? null : await answer.blob();
    const metadataAnswer = await fetch(operation.result_url.replace(/\/result$/, '/metadata'), {cache: 'no-store'});
    if (!metadataAnswer.ok) throw new Error(t('music.error.details_load'));
    const details = await metadataAnswer.json();
    const finished = operation.completed_at || operation.finished_at;
    const generationSeconds = Number.isFinite(operation.started_at) && Number.isFinite(finished) && finished >= operation.started_at
      ? finished - operation.started_at : null;
    let song = {id: operation.id, blob, ...details, title: t('music.common.untitled'), settings: operation.settings,
      model: operation.model, createdAt: finished * 1000, generationSeconds, genre: genreOf({settings: operation.settings})};
    if (this.keeping) {
      song = await this.store(() => saveMusicSong(song));
      if (!song) return;
      song = await this.attachSource(song, await this.sourceFor(operation.id));
    } else this.submittedSources.delete(operation.id);
    if (this.songs.some(item => item.id === song.id)) return;
    this.restoreEpoch = (this.restoreEpoch || 0) + 1;
    this.songs.push(song);
    this.selectedId = song.id;
    this.showGeneration = false;
    this.renderSongs();
    this.playArrival(operation, song);
    // The run made its song, so nothing is waiting to be put back.
    this.forgetCleared();
    localStorage.setItem('studio-music-changed', String(Date.now()));
  }
  // A finished song plays once, when the page allows it and this tab started the run.
  // Every other tab imports the same song and stays silent. A browser that blocks the
  // sound leaves it paused: the policy is not a failure.
  playArrival(operation, song) {
    const preview = this.livePreview?.id === operation?.id ? this.livePreview : null;
    if (!song.blob || document.hidden) {
      if (preview) this.stopLivePreview();
      return;
    }
    if (!this.options.autoplay?.() || operation?.client_id !== this.options.clientId) {
      if (preview) this.stopLivePreview();
      return;
    }
    const card = Array.from(this.querySelectorAll('.music-song')).find(item => item.dataset.songId === song.id);
    const audio = card?.querySelector('audio') || this.querySelector('.music-song:not([hidden]) audio');
    if (!audio) {
      if (preview) this.stopLivePreview();
      return;
    }
    this.pausePlayback();
    if (!preview) {
      audio.play().catch(() => {});
      return;
    }
    void this.handoffLivePreview(preview, audio);
  }
  waitForAudio(audio, timeout = 2000) {
    if (audio.readyState >= 1) return Promise.resolve();
    return new Promise(resolve => {
      let timer = 0;
      const finish = () => {
        clearTimeout(timer);
        audio.removeEventListener('loadedmetadata', finish);
        audio.removeEventListener('error', finish);
        resolve();
      };
      timer = setTimeout(finish, timeout);
      audio.addEventListener('loadedmetadata', finish, {once: true});
      audio.addEventListener('error', finish, {once: true});
    });
  }
  liveHandoffPosition(preview, audio) {
    const position = this.livePosition(preview);
    if (!Number.isFinite(audio.duration) || audio.duration <= 0) return Math.max(0, position);
    return Math.max(0, Math.min(position, Math.max(0, audio.duration - 0.02)));
  }
  async handoffLivePreview(preview, audio) {
    await this.waitForAudio(audio);
    if (this.livePreview !== preview) return;
    try { audio.currentTime = this.liveHandoffPosition(preview, audio); } catch (_) { /* Playback starts at the element's own position. */ }
    let released = false;
    const release = () => {
      if (released) return;
      released = true;
      audio.removeEventListener('playing', release);
      audio.removeEventListener('error', release);
      if (this.livePreview !== preview) return;
      try { audio.currentTime = this.liveHandoffPosition(preview, audio); } catch (_) { /* Keep the element's own position. */ }
      this.stopLivePreview();
    };
    audio.addEventListener('playing', release, {once: true});
    audio.addEventListener('error', release, {once: true});
    const played = audio.play();
    if (played?.catch) played.catch(() => { if (this.livePreview === preview) release(); });
  }
  // This tab knows the reference from its submit; another tab knows it from the link.
  async sourceFor(id) {
    return this.submittedSources.get(id) || await musicLink(id).catch(() => null);
  }
  // The song points at the recording that made it. The update is conditional, so a song
  // that already names a source keeps it.
  async attachSource(song, source) {
    if (!song || !source?.sourceId) return song;
    if (!song.sourceId) song.sourceId = source.sourceId;
    if (!this.keeping) return song;
    await this.store(() => updateMusicSong(song.id, saved => saved.sourceId ? null : {...saved, sourceId: source.sourceId})).catch(() => {});
    // A cleanup in another tab can drop the record between its write and this insert.
    const stored = await musicSource(source.sourceId).catch(() => null);
    if (!stored && source.blob) await this.store(() => putMusicSource({id: source.sourceId, blob: source.blob, name: source.name})).catch(() => {});
    await this.forgetSourceLink(song.id);
    return song;
  }
  pausePlayback() {
    this.stopScore();
    this.querySelectorAll('audio').forEach(audio => audio.pause());
    this.controls?.querySelectorAll('audio').forEach(audio => audio.pause());
    this.referencePlayer?.pause();
  }
  syncBackgroundPlayback() {
    const control = this.querySelector('.music-background-pause');
    const playing = [...this.querySelectorAll('.music-song audio')].find(audio => !audio.paused && !audio.ended);
    control.hidden = !playing || !playing.closest('.music-song').hidden;
    control.textContent = playing ? t('music.audio.pause_named', {name: playing.getAttribute('aria-label')}) : t('music.audio.pause');
    const playingId = playing?.closest('.music-song').dataset.songId || null;
    this.querySelector('gallery-browser').playingId = playingId;
    for (const thumb of this.querySelectorAll('.music-thumb')) {
      const active = thumb.dataset.songId === playingId;
      thumb.classList.toggle('is-playing', active);
      thumb.querySelector('.music-playing-state').hidden = !active;
    }
  }
  // A score's preview is a performance: the programme line, the engraved page and one
  // transport under it. The notes light as the synth reaches them, and the line fills with
  // the same clock, so the sheet sounds and moves with the music.
  sheetFor(song) {
    const wrap = document.createElement('div');
    wrap.className = 'music-sheet';
    const score = musicScore(song.score);
    const timing = this.scoreTiming(song.score);
    // The heading, the plate and the controls take the Voice preview's shape, which the
    // workspace's own listening surface already uses.
    const heading = document.createElement('div');
    heading.className = 'audio-preview-heading music-sheet-heading';
    const name = document.createElement('strong');
    name.textContent = t('music.common.music_score');
    const facts = document.createElement('span');
    facts.className = 'music-sheet-facts';
    const tempo = String(score.tempo || '').replace(/^1\/\d+\s*=\s*/, '♩ = ');
    for (const [label, value] of [[t('music.score.key'), score.key], [t('music.score.meter'), score.meter], [t('music.score.tempo'), tempo]]) {
      if (!value) continue;
      const fact = document.createElement('span');
      fact.textContent = t('music.score.fact', {label, value});
      facts.append(fact);
    }
    heading.append(name, facts);
    const page = document.createElement('div');
    page.className = 'music-sheet-page';
    const sheet = document.createElement('div');
    sheet.className = 'music-sheet-notes music-abc-notation';
    sheet.dataset.songId = song.id;
    page.append(sheet);
    const controls = document.createElement('div');
    controls.className = 'audio-preview-controls music-sheet-controls';
    const row = document.createElement('div');
    row.className = 'audio-preview-player music-sheet-player';
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', t('music.score.playback'));
    const play = document.createElement('button');
    play.type = 'button'; play.className = 'icon-btn music-sheet-play labeled-action icon-only'; play.dataset.musicScorePlay = '';
    this.paintScoreButton(play, false);
    play.addEventListener('click', () => this.toggleScorePlayback(song, play));
    const seek = document.createElement('div');
    seek.className = 'music-sheet-seek';
    const fill = document.createElement('i');
    seek.append(fill);
    const output = document.createElement('output');
    output.className = 'audio-preview-position-value music-sheet-position';
    output.textContent = '0:00 / ' + clock(timing.seconds);
    row.append(play, seek, output);
    controls.append(row);
    wrap.append(heading, page, controls);
    return wrap;
  }
  engraveSheet() {
    const sheet = this.querySelector('.music-song:not([hidden]) .music-sheet-notes');
    if (!sheet || sheet.dataset.engraved) return;
    const song = this.songs.find(item => item.id === sheet.dataset.songId);
    if (!song?.score) return;
    sheet.dataset.engraved = 'yes';
    this.sheetWidth = Math.round(sheet.clientWidth);
    renderNotation(sheet, song.score).then(({tunes}) => {
      this.scoreTunes ||= new Map();
      if (tunes[0]) this.scoreTunes.set(song.id, tunes[0]);
    }).catch(() => { sheet.textContent = t('music.score.unavailable'); });
  }
  // The ABC carries the length: its meter, its tempo and its bar count.
  scoreTiming(source) {
    const score = musicScore(source);
    const bars = score.sections.reduce((total, section) => total + section.bars.length, 0);
    const meter = /^(\d+)\/(\d+)/.exec(score.meter || '');
    const tempo = /^1\/(\d+)\s*=\s*(\d+(?:\.\d+)?)/.exec(score.tempo || '');
    const [numerator, denominator] = meter ? [Number(meter[1]), Number(meter[2])] : [4, 4];
    const [beatDenominator, bpm] = tempo ? [Number(tempo[1]), Number(tempo[2])] : [4, 120];
    const beats = bars * numerator * beatDenominator / denominator;
    return {seconds: bpm ? beats * 60 / bpm : 0, qpm: beatDenominator ? bpm * 4 / beatDenominator : 120};
  }
  paintScoreButton(button, playing) {
    const label = playing ? t('music.score.stop') : t('music.score.play');
    button.setAttribute('aria-pressed', String(playing));
    button.setAttribute('aria-label', label);
    button.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${playing
      ? '<path d="M7 5h3v14H7zm7 0h3v14h-3z"/>' : '<path d="m8 5 11 7-11 7z"/>'}</svg><span class="control-label">${playing ? t('ui.action.stop') : t('ui.action.play')}</span>`;
  }
  lightScore(elements) {
    for (const element of this.scoreLit || []) element.classList?.remove('score-lit');
    this.scoreLit = [];
    for (const element of elements) {
      if (!element?.classList) continue;
      element.classList.add('score-lit');
      this.scoreLit.push(element);
    }
  }
  paintScore(event, button) {
    this.lightScore((event.elements || []).flat());
    const card = button.closest('.music-sheet');
    const fill = card?.querySelector('.music-sheet-seek i');
    const output = card?.querySelector('.music-sheet-position');
    const elapsed = Math.max(0, Number(event.milliseconds) || 0) / 1000;
    const share = this.scoreTotal ? Math.min(100, elapsed / this.scoreTotal * 100) : 0;
    if (fill) fill.style.width = `${share}%`;
    if (output) output.textContent = clock(elapsed) + ' / ' + clock(this.scoreTotal || 0);
  }
  async toggleScorePlayback(song, button) {
    if (this.scoreSynth) { this.stopScore(); return; }
    button.disabled = true;
    try {
      const abcjs = await import('/page/vendor/abcjs.js');
      const module = abcjs.default || abcjs;
      // The tune comes from the sheet on the page, so the notes it lights are the ones a
      // person sees.
      const tune = this.scoreTunes?.get(song.id);
      if (!tune) throw new Error(t('music.score.unavailable'));
      this.scoreContext ||= new AudioContext();
      const synth = new module.synth.CreateSynth();
      await synth.init({visualObj: tune, audioContext: this.scoreContext});
      await synth.prime();
      // The selection or the card can move while the synth primes.
      if (this.selectedId !== song.id || !button.isConnected) { synth.stop?.(); return; }
      const timing = this.scoreTiming(song.score);
      this.scoreSynth = synth;
      this.scoreButton = button;
      this.scoreTotal = timing.seconds;
      this.lightScore([]);
      this.scoreTimer = new module.TimingCallbacks(tune, {
        qpm: timing.qpm,
        eventCallback: event => this.paintScore(event, button),
      });
      if (typeof synth.onEnded === 'function') synth.onEnded(() => this.stopScore());
      await synth.start();
      this.scoreTimer.start();
      this.paintScoreButton(button, true);
    } catch (error) {
      this.options.notify('error', error?.message || t('music.score.unavailable'));
    } finally { button.disabled = false; }
  }
  stopScore() {
    this.scoreTimer?.stop?.();
    this.scoreTimer = null;
    this.scoreSynth?.stop?.();
    this.scoreSynth = null;
    this.lightScore([]);
    const button = this.scoreButton?.isConnected ? this.scoreButton : this.querySelector('.music-song:not([hidden]) [data-music-score-play]');
    this.scoreButton = null;
    if (button) {
      this.paintScoreButton(button, false);
      const card = button.closest('.music-sheet');
      const fill = card?.querySelector('.music-sheet-seek i');
      const output = card?.querySelector('.music-sheet-position');
      if (fill) fill.style.width = '0%';
      if (output) output.textContent = '0:00 / ' + clock(this.scoreTotal || 0);
    }
    this.scoreTotal = null;
  }
  selectSong(id) {
    if (!this.songs.some(song => song.id === id)) return;
    this.stopScore();
    this.closeDetails(false);
    this.closeScore(false); this.selectedId = id; this.showGeneration = false;
    rememberGalleryView('music', {selected: id}, this.keeping);
    this.sync(); this.syncGallery();
    this.revealSong(id);
  }
  // One step for the preview and the shelf, so both keys walk the order a person sees:
  // the strip shows the pending preview at its left, then the newest song. A step from
  // the shelf keeps focus on its switch, which still owns Escape.
  stepSong(delta, focusPane = true) {
    const generating = Boolean(this.pending || this.operation?.kind === 'music');
    const order = (generating ? ['__pending__'] : []).concat(this.songs.slice().reverse().map(song => song.id));
    const current = generating && this.showGeneration !== false ? '__pending__' : this.selectedId;
    const index = order.indexOf(current);
    if (index < 0) return false;
    const next = galleryStepIndex(order.length, index, delta);
    if (next === index) return false;
    if (order[next] === '__pending__') {
      this.showGeneration = true; this.sync(); this.syncGallery();
      if (focusPane) this.querySelector('.music-generation')?.focus({preventScroll: true});
    } else {
      this.selectSong(order[next]);
      if (focusPane) this.querySelector('.music-preview-area')?.focus({preventScroll: true});
    }
    return true;
  }
  // The strip scrolls. A song chosen from the keyboard or the browser brings its tile
  // into view, or the circled tile sits off screen while the preview changes.
  revealSong(id) {
    const strip = this.querySelector('.music-strip');
    const thumb = strip?.querySelector('[data-song-id="' + CSS.escape(String(id)) + '"]');
    if (!strip || !thumb) return;
    const frame = strip.getBoundingClientRect(), tile = thumb.getBoundingClientRect();
    const delta = (tile.left + tile.width / 2) - (frame.left + frame.width / 2);
    if (Math.abs(delta) > 2) strip.scrollLeft += delta;
  }
  syncGallery() {
    const gallery = this.querySelector('gallery-browser');
    gallery.items = this.songs.slice().reverse().map((song, i) => {
      const hasAudio = song.blob instanceof Blob && song.blob.size > 0;
      return {id: song.id, number: this.songs.length - i,
        text: this.songTitle(song), description: song.settings?.style || song.settings?.reference_name,
        model: song.model, seed: song.seed,
        at: song.createdAt, duration: song.seconds, thumbnail: this.coverUrls?.get(song.id),
        // Only a score has no recording, so only a score wears the staff and the score badge.
        score: !hasAudio, mode: hasAudio ? '' : t('music.thumb.score'),
        batch: galleryBatch(song.id)};
    });
    gallery.selectedId = this.selectedId; gallery.keeping = this.keeping;
    gallery.pending = this.pending || this.operation?.kind === 'music';
    gallery.pendingSelected = gallery.pending && this.showGeneration !== false;
    gallery.showPending = () => { this.closeScore(false); this.showGeneration = true; this.sync(); this.syncGallery(); };
    const section = this.querySelector('.music-gallery');
    if (section) section.hidden = !this.songs.length && !gallery.pending;
    const strip = this.querySelector('.music-strip');
    let pending = strip.querySelector('.music-pending-thumb');
    if (gallery.pending && !pending) {
      const tile = document.createElement('gallery-tile');
      tile.extra = 'music-pending-thumb'; tile.pending = true; tile.stillClass = 'music-thumb-art';
      tile.label = t('music.generation.show_label'); tile.onPick = () => gallery.showPending();
      tile.footer = () => 'NEW';
      tile.mark = () => pencilLoop(true);
      tile.selected = Boolean(gallery.pendingSelected);
      tile.content = () => nothing;
      tile.overlay = () => html`<span class="video-pending-indicator"></span><span>${t('music.common.generating')}</span>`;
      strip.prepend(tile);
      pending = tile.querySelector('.music-pending-thumb');
    }
    if (!gallery.pending && pending) (pending.closest('gallery-tile') || pending).remove();
    else if (pending) pending.closest('gallery-tile').selected = Boolean(gallery.pendingSelected);
    gallery.choose = id => this.selectSong(id);
    gallery.removeItem = id => this.removeSong(id);
    gallery.download = async ids => this.downloadSongs(ids);
    gallery.playback = () => {
      const audio = this.querySelector('.music-song:not([hidden]) audio');
      if (audio) { if (audio.paused) audio.play().catch(error => this.options.notify('error', error.message)); else audio.pause(); }
    };
    this.querySelectorAll('.music-strip [data-song-id]').forEach(button => {
      const selected = button.dataset.songId === this.selectedId && !gallery.pendingSelected;
      button.closest('gallery-tile').selected = selected;
    });
  }
  // One path for every download, so the strip and the browser panel cannot
  // disagree about a file's name or its type.
  async downloadSongs(ids, trigger) {
    if (trigger?.classList.contains('is-busy')) return;
    if (trigger) { trigger.classList.add('is-busy'); trigger.disabled = true; }
    const progress = window.studioProgress?.(t('gallery.saving'));
    try {
      const files = [];
      const chosen = this.songs.filter(song => ids.includes(song.id));
      for (const [index, song] of chosen.entries()) {
        if (song.blob) {
          try {
            files.push({name: `music-${song.seed}.mp3`, blob: await this.encodeMp3File(song)});
          } catch (error) {
            this.options.notify('error', t('music.error.mp3'));
            files.push({name: `music-${song.seed}.wav`, blob: song.blob});
          }
        } else {
          files.push({name: `music-${song.seed}.abc`,
            blob: new Blob([song.score || ''], {type: 'text/vnd.abc'})});
        }
        progress?.set({done: index + 1, total: chosen.length, index: index + 1, count: chosen.length});
      }
      if (files.length) {
        saveBundle(await encodeFiles(files, Date.now(), step => progress?.set(step)), filesName('songs'));
      }
    } finally {
      progress?.close();
      if (trigger) { trigger.classList.remove('is-busy'); trigger.disabled = false; }
    }
  }
  // A song leaves as a tagged MP3. If the encoder cannot load, the WAV is still
  // the run's own output, so the person gets that file and is told why.
  async encodeMp3File(song) {
    const cover = song.coverBlob
      ? {type: song.coverBlob.type, bytes: new Uint8Array(await song.coverBlob.arrayBuffer())}
      : null;
    return encodeMp3(song.blob, {
      title: this.songTitle(song),
      genre: song.genre || genreOf(song),
      artist: song.model,
      year: new Date(song.createdAt || Date.now()).getFullYear(),
      comment: song.settings?.style || '',
      lengthMs: (song.seconds || 0) * 1000,
      cover,
    });
  }
  async downloadMp3(song, trigger) {
    if (!song.blob) return;
    if (trigger) { trigger.disabled = true; trigger.classList.add('is-busy'); trigger.setAttribute('aria-busy', 'true'); }
    try {
      saveBlob(await this.encodeMp3File(song), `music-${song.seed}.mp3`);
    } catch (error) {
      this.options.notify('error', t('music.error.mp3'));
      saveBlob(song.blob, `music-${song.seed}.wav`);
    } finally {
      if (trigger) { trigger.disabled = false; trigger.classList.remove('is-busy'); trigger.removeAttribute('aria-busy'); }
    }
  }
  // The gallery file carries each song, its cover and its original recording.
  // An import saves the source first, because the song points at it.
  async collectBundle() {
    if (!this.keeping) return [];
    const items = [];
    for (const song of await musicSongs()) {
      const media = [];
      if (song.blob instanceof Blob) media.push({role: 'audio', blob: song.blob});
      if (song.coverBlob instanceof Blob) media.push({role: 'cover', blob: song.coverBlob});
      if (song.sourceId) {
        const source = await musicSource(song.sourceId).catch(() => null);
        if (source?.blob instanceof Blob) media.push({role: 'source', blob: source.blob});
      }
      const {blob, coverBlob, ...record} = song;
      items.push({workspace: 'music', id: song.id, at: song.createdAt || 0, record, media});
    }
    return items;
  }
  async restoreBundle(items) {
    let imported = 0, skipped = 0;
    for (const item of items) {
      const media = Object.fromEntries((item.media || []).map(entry => [entry.role, entry.blob]));
      if (!(media.audio instanceof Blob)) { skipped += 1; continue; }
      const song = {...item.record, id: item.id, blob: media.audio};
      if (media.cover instanceof Blob) song.coverBlob = media.cover;
      const source = song.sourceId && media.source instanceof Blob
        ? {id: song.sourceId, blob: media.source, name: song.settings?.reference_name || 'reference'} : null;
      // A source that cannot be stored still lets the song in, as it did when they were
      // two writes; the song then offers only its own audio.
      const saved = await saveMusicSong(song, source).catch(() => source ? saveMusicSong(song).catch(() => null) : null);
      if (saved) imported += 1; else skipped += 1;
    }
    await this.restoreSongs();
    return {imported, skipped};
  }
  async clearAllSongs() {
    if (this.busy || !this.songs.length) return;
    const count = this.songs.length;
    if (!confirm(plural(count, t('music.confirm.remove')))) return;
    try {
      if (this.keeping) await this.store(clearMusic);
      // Clearing the gallery also clears the store. The form keeps its reference, so put
      // it back, or the next reload would find a pointer to nothing.
      if (this.keeping && this.reference) await this.persistReference().catch(() => {});
      this.songs = []; this.selectedId = null;
      this.renderSongs();
      localStorage.setItem('studio-music-changed', String(Date.now()));
      this.options.notify('info', plural(count, t('music.toast.removed')));
    } catch (error) {
      this.options.notify('error', error.message || t('music.error.remove_failed'));
    }
  }
  async removeSong(id) {
    try {
      if (this.keeping) await this.store(() => deleteMusicSong(id));
      if (this.keeping) await this.store(sweepMusicSources).catch(() => {});
      this.restoreEpoch = (this.restoreEpoch || 0) + 1;
      const neighbour = neighbourOf(this.songs.slice().reverse().map(song => song.id), id);
      this.songs = this.songs.filter(song => song.id !== id);
      if (this.selectedId === id) this.selectedId = neighbour;
      this.renderSongs(); localStorage.setItem('studio-music-changed', String(Date.now())); return true;
    } catch (_) { return false; }
  }
  isCoverOperation(operation) {
    return ['image', 'rewrite'].includes(operation?.kind) && (operation.client_id?.startsWith(this.options?.clientId + ':music-cover:')
      || this.songs.some(song => song.coverClientId && [song.coverClientId, song.coverClientId + ':brief'].includes(operation.client_id)));
  }
  songTitle(song) { return typeof song?.title === 'string' && song.title.trim() ? song.title.trim().slice(0, 120) : t('music.common.untitled'); }
  async renameSong(id, value) {
    const title = value.trim().slice(0, 120) || t('music.common.untitled');
    const update = current => current ? {...current, title} : null;
    try {
      const updated = this.keeping ? await this.store(() => updateMusicSong(id, update)) : update(this.songs.find(song => song.id === id));
      if (!updated || !this.songs.some(song => song.id === id)) {
        this.options.notify('error', t('music.error.song_missing')); return;
      }
      this.restoreEpoch = (this.restoreEpoch || 0) + 1;
      this.songs = this.songs.map(song => song.id === id ? {...song, title: updated.title} : song);
      const current = this.songs.find(song => song.id === id);
      for (const card of this.querySelectorAll('.music-song')) {
        if (card.dataset.songId !== id) continue;
        card.querySelector('.music-title-name').textContent = this.songTitle(current);
        card.querySelector('audio')?.setAttribute('aria-label', this.songTitle(current));
      }
      this.syncGallery();
      localStorage.setItem('studio-music-changed', String(Date.now()));
    } catch (_) { /* The storage queue reports a failed save; retain the previous title. */ }
  }
  renderTitle(song) {
    const heading = document.createElement('h2'); heading.className = 'music-song-title';
    const button = document.createElement('button'); button.type = 'button'; button.className = 'text-btn music-title-button labeled-action';
    const name = document.createElement('span'); name.className = 'music-title-name'; name.textContent = this.songTitle(song);
    const caption = document.createElement('span'); caption.className = 'control-label'; caption.textContent = t('ui.action.rename');
    button.append(name, caption);
    const input = document.createElement('input'); input.type = 'text'; input.className = 'music-title-input'; input.maxLength = 120;
    input.setAttribute('aria-label', t('music.title.label')); input.hidden = true;
    let editing = false;
    const finish = (save, focus) => {
      if (!editing) return;
      editing = false; input.hidden = true; button.hidden = false;
      if (save) this.renameSong(song.id, input.value);
      if (focus) button.focus();
    };
    button.addEventListener('click', () => {
      editing = true; input.value = this.songTitle(this.songs.find(current => current.id === song.id));
      button.hidden = true; input.hidden = false; input.focus(); input.select();
    });
    input.addEventListener('blur', () => finish(true, false));
    input.addEventListener('keydown', event => {
      if (!['Enter', 'Escape'].includes(event.key)) return;
      event.preventDefault(); event.stopPropagation(); finish(event.key === 'Enter', true);
    });
    heading.append(button, input); return heading;
  }
  async updateSong(id, update) {
    const updated = this.keeping ? await this.store(() => updateMusicSong(id, update)) : update(this.songs.find(song => song.id === id));
    if (!updated || !this.songs.some(song => song.id === id)) return null;
    this.restoreEpoch = (this.restoreEpoch || 0) + 1;
    this.songs = this.songs.map(song => song.id === id ? updated : song);
    this.renderSongs(); localStorage.setItem('studio-music-changed', String(Date.now())); return updated;
  }
  async planCover(request) {
    const answer = await document.getElementById('model-download').post('/api/v1/operations', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request)});
    let operation = await answer.json();
    if (!answer.ok) throw new Error(refusal(operation.error_code, operation.error_values, operation.error) || t('music.cover.error.prepare'));
    if (!operation.id || !operation.status_url) throw new Error(t('music.cover.error.invalid_operation'));
    this.setOperation(operation);
    const owned = {id: operation.id, clientId: operation.client_id};
    const deadline = Date.now() + 180000;
    const timeout = async () => {
      if (owned.clientId === request.client_id) {
        try { await fetch('/api/v1/operations/' + encodeURIComponent(owned.id) + '/cancel', {method: 'POST', signal: AbortSignal.timeout(5000)}); } catch (_) { /* Only this request may be cancelled. */ }
      }
      throw new Error(t('music.cover.error.timeout'));
    };
    while (!['succeeded', 'failed', 'cancelled'].includes(operation.status)) {
      if (Date.now() >= deadline) return timeout();
      await new Promise(resolve => setTimeout(resolve, 250));
      if (Date.now() >= deadline) return timeout();
      try {
        const status = await fetch(operation.status_url, {cache: 'no-store', signal: AbortSignal.timeout(Math.max(1, deadline - Date.now()))});
        if (!status.ok) throw new Error(t('music.cover.error.status'));
        operation = await status.json();
      } catch (error) { if (Date.now() >= deadline) return timeout(); throw error; }
    }
    if (operation.status !== 'succeeded') throw new Error(refusal(operation.error_code, operation.error_values, operation.error) || (operation.status === 'cancelled' ? t('music.cover.error.artwork_cancelled') : t('music.cover.error.prepare')));
    if (!operation.result_url) throw new Error(t('music.cover.error.unavailable'));
    if (Date.now() >= deadline) return timeout();
    let brief;
    try {
      const result = await fetch(operation.result_url, {cache: 'no-store', signal: AbortSignal.timeout(Math.max(1, deadline - Date.now()))});
      if (!result.ok) throw new Error(t('music.cover.error.load'));
      brief = await result.json();
    } catch (error) { if (Date.now() >= deadline) return timeout(); throw error; }
    if (brief.cancelled) throw new Error(t('music.cover.error.artwork_cancelled'));
    if (typeof brief.prompt !== 'string' || !brief.prompt.trim()) throw new Error(t('music.cover.error.empty'));
    return musicCoverImagePrompt(brief.prompt);
  }
  async generateCover(song) {
    if (this.busy) return;
    this.closeScore(false); this.coverStarting = true; this.sync(); this.options.onBusyChange();
    const clientId = this.options.clientId + ':music-cover:' + uuid();
    try {
      const stateAnswer = await fetch('/api/v1/studio', {cache: 'no-store'});
      if (!stateAnswer.ok) throw new Error(t('music.cover.error.image_models'));
      const image = (await stateAnswer.json()).image;
      const mode = image?.capabilities?.modes.find(mode => mode.id === 'generate');
      const squares = (mode?.params.find(param => param.id === 'size')?.choices || [])
        .filter(choice => { const match = choice.value.match(/^(\d+)x(\d+)$/); return match && match[1] === match[2]; })
        .sort((a, b) => Math.abs(Number(a.value.split('x')[0]) - 512) - Math.abs(Number(b.value.split('x')[0]) - 512));
      if (!mode || !squares.length) throw new Error(t('music.cover.error.no_square'));
      const current = await this.updateSong(song.id, item => item && (!item.coverClientId || item.coverError)
        ? {...item, coverClientId: clientId, coverRequestedAt: Date.now(), coverError: ''} : null);
      if (!current) throw new Error(t('music.cover.error.busy'));
      const defaults = Object.fromEntries(mode.params.filter(param => param.default != null).map(param => [param.id, param.default]));
      const parameters = {...defaults, mode: 'generate', backend: image.active, size: squares[0].value, count: 1, library_id: this.options.libraryId};
      let prompt = musicCoverPrompt(current);
      if (musicCoverNeedsRewrite(current)) prompt = await this.planCover({...parameters, kind: 'rewrite', prompt, client_id: clientId + ':brief'});
      const latest = await this.updateSong(song.id, item => item?.coverClientId === clientId
        ? {...item, coverRequestedAt: Date.now()} : null);
      if (!latest) throw new Error(t('music.cover.error.request_changed'));
      const answer = await document.getElementById('model-download').post('/api/v1/operations', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...parameters, kind: 'image', prompt, client_id: clientId})});
      const operation = await answer.json();
      if (!answer.ok) throw new Error(refusal(operation.error_code, operation.error_values, operation.error) || t('music.cover.error.start_failed'));
      this.setOperation(operation);
    } catch (error) {
      try { await this.updateSong(song.id, item => item?.coverClientId === clientId ? {...item, coverError: error.message} : null); } catch (_) { /* Report the initiating error too. */ }
      this.options.notify('error', error.message);
    } finally { this.coverStarting = false; this.sync(); this.options.onBusyChange(); }
  }
  observeCoverOperations(operations) {
    // Allow a submitting tab two minutes before recovering an abandoned request.
    for (const song of this.songs) {
      const key = 'missing:' + song.id;
      if (!song.coverClientId || song.coverError || this.coverStarting || this.coverImports.has(key)
        || Date.now() - (song.coverRequestedAt || 0) < 120000
        || operations.some(operation => operation.client_id === song.coverClientId
          || (operation.client_id === song.coverClientId + ':brief' && !['succeeded', 'failed', 'cancelled'].includes(operation.status)))) continue;
      this.coverImports.add(key);
      this.updateSong(song.id, current => current?.coverClientId === song.coverClientId
        ? {...current, coverClientId: '', coverError: t('music.cover.error.expired')} : null)
        .catch(error => this.options.notify('error', error.message)).finally(() => this.coverImports.delete(key));
    }
    for (const operation of operations) {
      const song = this.songs.find(song => song.coverClientId && song.coverClientId === operation.client_id);
      if (!song || !['succeeded', 'failed', 'cancelled'].includes(operation.status) || this.coverImports.has(operation.id)) continue;
      this.coverImports.add(operation.id);
      this.importCover(song, operation).then(() => this.coverFailures.delete(operation.id)).catch(error => {
        if (this.coverFailures.get(operation.id) !== error.message) this.options.notify('error', t('music.cover.error.save', {message: error.message}));
        this.coverFailures.set(operation.id, error.message);
      })
        .finally(() => this.coverImports.delete(operation.id));
    }
  }
  async importCover(song, operation) {
    const clientId = operation.client_id;
    let cover = {};
    if (operation.status === 'succeeded') {
      const answer = await fetch(operation.result_url, {cache: 'no-store'});
      if (!answer.ok) {
        if ([404, 410].includes(answer.status)) {
          await this.updateSong(song.id, current => current?.coverClientId === clientId
            ? {...current, coverClientId: '', coverError: t('music.cover.error.result_expired')} : null);
          return;
        }
        throw new Error(t('music.cover.error.load_failed'));
      }
      const image = (await answer.json()).images?.[0];
      if (!image?.png_base64 || image.width !== image.height) {
        await this.updateSong(song.id, current => current?.coverClientId === clientId
          ? {...current, coverClientId: '', coverError: t('music.cover.error.not_square')} : null);
        return;
      }
      const response = await fetch('data:image/png;base64,' + image.png_base64);
      cover = {coverBlob: await response.blob(), coverPrompt: image.prompt, coverModel: operation.model, coverSeed: image.seed};
    }
    await this.updateSong(song.id, current => current?.coverClientId === clientId
      ? {...current, ...cover, coverClientId: '', coverError: operation.status === 'succeeded' ? '' : refusal(operation.error_code, operation.error_values, operation.error) || t('music.cover.error.cancelled')} : null);
  }
  setTextView(id, mode) {
    const card = this.querySelector('.music-song[data-song-id="' + CSS.escape(id) + '"]');
    if (!card) return;
    const song = this.songs.find(item => item.id === id);
    const lyrics = mode === 'lyrics' && !song.settings?.instrumental && Boolean(song.settings?.lyrics?.trim());
    this.lyricsShown ||= new Set();
    if (lyrics) this.lyricsShown.add(id); else this.lyricsShown.delete(id);
    const content = card.querySelector('.music-track-text');
    content.dataset.mode = lyrics ? 'lyrics' : 'style';
    const list = this.querySelector('.music-songs');
    if (list) list.classList.toggle('shows-lyrics', lyrics);
    const pane = this.querySelector('.music-preview-pane');
    if (pane) pane.classList.toggle('shows-lyrics', lyrics);
    card.classList.toggle('shows-lyrics', lyrics);
    content.setAttribute('aria-label', lyrics ? t('music.text.lyrics_label') : t('music.text.style_label'));
    content.querySelector('.music-style-panel').hidden = lyrics;
    content.querySelector('.music-inline-lyrics').hidden = !lyrics;
    content.scrollTop = 0;
    card.querySelectorAll('[data-music-text-mode]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.musicTextMode === content.dataset.mode)));
    const toggle = card.querySelector('.music-lyrics-toggle');
    toggle.querySelector('.control-label').textContent = lyricsTitle(lyrics);
  }
  closeDetails(focus = true) {
    this.querySelectorAll('[data-music-details]').forEach(button => button.setAttribute('aria-expanded', 'false'));
    if (!this.detailsSheet) {
      if (focus) this.detailsTrigger?.focus();
      return;
    }
    this.detailsQuiet = !focus;
    dismissSheet(this.detailsSheet);
  }
  openDetails(songId, trigger) {
    const detail = this.detailsBodies.get(songId);
    if (!detail) return;
    this.closeScore(false); this.closeDetails(false); this.detailsTrigger = trigger;
    trigger.setAttribute('aria-expanded', 'true');
    this.detailsSheet = openSheet({
      id: detail.id,
      title: detail.title,
      label: t('music.details.label'),
      closeLabel: t('music.details.close_label'),
      body: detail.body,
      footer: detail.footer,
      onClose: () => {
        const quiet = this.detailsQuiet;
        this.detailsQuiet = false;
        this.detailsSheet = null;
        this.querySelectorAll('[data-music-details]').forEach(button => button.setAttribute('aria-expanded', 'false'));
        if (!quiet) this.detailsTrigger?.focus();
      },
    });
  }
  closeScore(focus = true) { this.closeAbcEditor(focus); }
  scrollScore(event) {
    if (event.target !== event.currentTarget || event.altKey || event.ctrlKey || event.metaKey) return;
    const pane = event.currentTarget;
    const distance = {ArrowLeft: -40, ArrowRight: 40, ArrowDown: 40, ArrowUp: -40, PageDown: pane.clientHeight * .85, PageUp: -pane.clientHeight * .85,
      Home: -pane.scrollHeight, End: pane.scrollHeight}[event.key];
    if (distance === undefined) return;
    event.preventDefault(); event.stopPropagation();
    if (['ArrowLeft', 'ArrowRight'].includes(event.key)) pane.scrollLeft += distance; else pane.scrollTop += distance;
  }
  scoreArtifacts(song) {
    const links = document.createElement('div'); links.className = 'music-score-downloads';
    for (const artifact of song.metadata?.artifacts || song.artifacts || []) {
      try {
        if (typeof artifact.name !== 'string' || typeof artifact.base64 !== 'string') continue;
        const bytes = Uint8Array.from(atob(artifact.base64), byte => byte.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], {type: artifact.content_type || 'application/octet-stream'})); this.urls.push(url);
        const link = document.createElement('a'); link.className = 'text-btn'; link.href = url; link.download = artifact.name.split(/[\\/]/).at(-1);
        const stem = link.download.replace(/\.[^.]+$/, '').replace(/[_.-]+/g, ' ').trim();
        const names = {'melody vocal': t('music.artifact.vocal'), 'melody instrumental': t('music.artifact.instrumental'), 'melody full': t('music.artifact.full')};
        const label = names[stem.toLowerCase()] || stem.charAt(0).toUpperCase() + stem.slice(1);
        link.textContent = /\.midi?$/i.test(link.download) ? t('music.artifact.download_midi', {name: label}) : /\.lab$/i.test(link.download) ? t('music.artifact.download_lab', {name: label}) : t('music.artifact.download', {name: link.download});
        links.append(link);
      } catch (_) { /* An unavailable export must not hide the composition. */ }
    }
    return links;
  }
  renderPlayer(audio, song, showingLyrics = false) {
    const player = document.createElement('div'); player.className = 'music-player';
    const timeline = document.createElement('div'); timeline.className = 'music-timeline';
    const seek = document.createElement('input'); seek.type = 'range'; seek.min = '0'; seek.max = '0'; seek.step = '0.1'; seek.value = '0';
    seek.setAttribute('aria-label', t('music.player.position'));
    const times = document.createElement('div'); times.className = 'music-times num';
    const elapsed = document.createElement('span'); elapsed.className = 'music-time-elapsed';
    const remaining = document.createElement('span'); remaining.className = 'music-time-remaining';
    times.append(elapsed, remaining); timeline.append(seek, times);
    const transport = document.createElement('div'); transport.className = 'music-transport';
    const control = (label, paths) => {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'icon-btn music-playback-action';
      button.setAttribute('aria-label', label);
      button.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
      return button;
    };
    const back = control(t('music.player.back'), '<path d="M6 7a8 8 0 1 1-1 10M6 3v5H1" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><text x="12" y="16" text-anchor="middle" font-size="10" font-family="sans-serif">5</text>');
    const toggle = control(t('music.player.play'), ''); toggle.classList.add('music-play');
    const forward = control(t('music.player.forward'), '<path d="M18 7a8 8 0 1 0 1 10M18 3v5h5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><text x="12" y="16" text-anchor="middle" font-size="10" font-family="sans-serif">5</text>');
    back.classList.add('music-seek-back'); forward.classList.add('music-seek-forward');
    transport.append(back, toggle, forward);
    const hasLyrics = !song.settings?.instrumental && Boolean(song.settings?.lyrics?.trim());
    const lyricsShown = hasLyrics && showingLyrics;
    const lyrics = document.createElement('button'); lyrics.type = 'button'; lyrics.className = 'icon-btn music-lyrics-toggle labeled-action';
    lyrics.dataset.musicTextMode = 'lyrics'; lyrics.disabled = !hasLyrics;
    lyrics.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-text"/></svg><span class="control-label"></span>';
    lyrics.querySelector('.control-label').textContent = lyricsTitle(lyricsShown);
    lyrics.setAttribute('aria-pressed', String(Boolean(lyricsShown))); lyrics.setAttribute('aria-controls', 'music-text-' + song.id);
    // The mode lives in the region, not only in this set: the small view opens on the
    // lyrics without recording a choice, and the first press must still flip them.
    lyrics.addEventListener('click', () => {
      const region = this.querySelector('.music-song[data-song-id="' + CSS.escape(song.id) + '"] .music-track-text');
      this.setTextView(song.id, region?.dataset.mode === 'lyrics' ? 'style' : 'lyrics');
    });
    transport.append(lyrics);
    const error = document.createElement('p'); error.className = 'music-error music-player-error'; error.setAttribute('role', 'status'); error.hidden = true;
    const duration = () => Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : 0;
    const sync = () => {
      const length = duration(), ready = length > 0 && audio.readyState > 0 && !audio.error;
      const position = Math.max(0, Math.min(length, Number.isFinite(audio.currentTime) ? audio.currentTime : 0));
      seek.max = String(length); seek.value = String(position); seek.disabled = !ready;
      seek.style.setProperty('--music-progress', `${length ? position / length * 100 : 0}%`);
      seek.setAttribute('aria-valuetext', t('music.player.position_of', {position: clock(position), duration: clock(length)}));
      elapsed.textContent = clock(position); remaining.textContent = '−' + clock(length - position);
      back.disabled = toggle.disabled = forward.disabled = !ready;
      const playing = !audio.paused && !audio.ended;
      toggle.setAttribute('aria-label', playing ? t('music.audio.pause') : t('music.player.play'));
      toggle.setAttribute('aria-pressed', String(playing));
      toggle.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${playing ? '<path d="M7 5h3v14H7zm7 0h3v14h-3z"/>' : '<path d="m8 5 11 7-11 7z"/>'}</svg>`;
      if (audio.error) { error.textContent = t('music.player.error'); error.hidden = false; }
    };
    const move = value => { if (!duration() || audio.error) return; audio.currentTime = Math.max(0, Math.min(duration(), value)); sync(); };
    back.addEventListener('click', () => move(audio.currentTime - 5));
    forward.addEventListener('click', () => move(audio.currentTime + 5));
    seek.addEventListener('input', () => move(Number(seek.value)));
    toggle.addEventListener('click', () => {
      if (!audio.paused) { audio.pause(); return; }
      if (audio.ended) move(0);
      error.hidden = true;
      audio.play().catch(() => { error.textContent = t('music.player.error'); error.hidden = false; sync(); });
    });
    audio.addEventListener('loadedmetadata', () => { if (!audio.error) error.hidden = true; });
    for (const event of ['loadedmetadata', 'durationchange', 'timeupdate', 'play', 'pause', 'ended', 'error', 'emptied', 'loadstart']) audio.addEventListener(event, sync);
    player.append(timeline, transport, error); sync(); return player;
  }
  renderSongs() {
    this.lyricsShown?.forEach(id => { if (!this.songs.some(song => song.id === id)) this.lyricsShown.delete(id); });
    this.closeDetails(false);
    this.closeScore(false);
    this.detailsBodies = new Map();
    const players = new Map();
    for (const card of this.querySelectorAll('.music-song')) {
      const audio = card.querySelector('audio');
      if (!audio) continue;
      if (!this.songs.some(song => song.id === card.dataset.songId)) { audio.pause(); continue; }
      players.set(card.dataset.songId, {audio, controls: card.querySelector('.music-player')});
      // Keep the media connected while the gallery redraws around it.
      this.append(audio);
    }
    const retainedUrls = new Set([...players.values()].map(player => player.audio.src));
    this.urls?.forEach(url => { if (!retainedUrls.has(url)) URL.revokeObjectURL(url); });
    this.urls = [];
    this.coverUrls = new Map();
    if (!this.songs.some(song => song.id === this.selectedId)) this.selectedId = this.songs.at(-1)?.id;
    const list = this.querySelector('.music-songs');
    list.replaceChildren();
    const bars = this.querySelector('.music-output-bars'); bars.replaceChildren();
    const strip = this.querySelector('.music-strip'); strip.replaceChildren();
    for (const song of this.songs.slice().reverse()) {
      const card = document.createElement('article');
      card.className = 'music-song';
      card.dataset.songId = song.id;
      const hasAudio = song.blob instanceof Blob && song.blob.size > 0;
      const artworkLabel = song.coverBlob ? t('music.cover.new_title') : t('music.cover.generate_title');
      if (!hasAudio) card.classList.add('is-score');
      const title = this.renderTitle(song);
      const retained = players.get(song.id);
      const audio = retained?.audio || document.createElement('audio');
      const url = retained ? audio.src : URL.createObjectURL(hasAudio ? song.blob : new Blob([song.score || ''], {type: 'text/vnd.abc'})); this.urls.push(url);
      audio.controls = false; audio.hidden = true; if (hasAudio && !retained) audio.src = url; audio.preload = 'metadata';
      audio.setAttribute('aria-label', this.songTitle(song));
      const artwork = document.createElement('div'); artwork.className = 'music-artwork';
      artwork.innerHTML = recordPlayer();
      if (song.coverBlob) {
        const cover = document.createElement('img'); const coverUrl = URL.createObjectURL(song.coverBlob);
        this.urls.push(coverUrl); this.coverUrls.set(song.id, coverUrl);
        cover.src = coverUrl; cover.alt = t('music.cover.alt'); artwork.prepend(cover); artwork.classList.add('has-cover');
      }
      const playback = document.createElement('span'); playback.className = 'music-playback-label'; playback.textContent = song.stub ? t('music.playback.test') : hasAudio ? t('music.playback.ready') : t('music.playback.score_only');
      artwork.append(playback);
      if (song.coverClientId && !song.coverError) {
        const pending = document.createElement('span'); pending.className = 'music-cover-pending'; pending.textContent = t('music.cover.making'); artwork.append(pending);
      }
      const syncPlayback = () => {
        const playing = !audio.paused && !audio.ended;
        card.classList.toggle('is-playing', playing);
        playback.textContent = song.stub ? t('music.playback.test') : playing ? t('music.playback.playing') : audio.ended ? t('music.playback.finished') : t('music.playback.ready');
        this.syncBackgroundPlayback();
      };
      audio.onplay = () => {
        this.querySelectorAll('audio').forEach(other => { if (other !== audio) other.pause(); });
        this.controls.querySelectorAll('audio').forEach(reference => reference.pause());
        syncPlayback();
      };
      audio.onpause = audio.onended = syncPlayback;
      card.classList.toggle('is-playing', !audio.paused && !audio.ended);
      if (!audio.paused && !audio.ended) playback.textContent = song.stub ? t('music.playback.test') : t('music.playback.playing');
      const download = document.createElement(hasAudio ? 'button' : 'a');
      download.className = 'icon-btn labeled-action icon-only';
      if (hasAudio) {
        // Encoding waits on the CDN and on the decoder, so the control is a button.
        download.type = 'button';
        download.setAttribute('aria-label', t('music.download.mp3'));
        download.addEventListener('click', () => this.downloadMp3(song, download));
      } else {
        download.href = url; download.download = `music-${song.seed}.abc`;
        download.setAttribute('aria-label', t('music.download.abc'));
      }
      download.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-download"></use></svg><span class="control-label"></span>';
      download.querySelector('.control-label').textContent = t('ui.action.download');
      const details = document.createElement('div');
      details.className = 'music-details-body';
      const metadata = document.createElement('dl');
      const planning = song.metadata?.config?.cot || song.settings?.cot;
      const planningKey = {full: 'music.planning.full', melody: 'music.planning.melody', off: 'music.planning.off'}[planning];
      for (const [name, value] of [[t('music.meta.model'), song.model], [t('music.meta.genre'), song.genre || genreOf(song)], [t('music.field.seed'), song.seed], [t('music.meta.length'), hasAudio ? seconds(song.seconds) : null], [t('music.meta.cut_short'), song.metadata?.cut_short?.length ? t('music.meta.cut_short_value') : null], [t('music.meta.time'), Number.isFinite(song.generationSeconds) ? seconds(song.generationSeconds) : null],
        [t('music.meta.audio_label'), hasAudio ? t('music.meta.audio_value') : t('music.meta.score_value')], [t('music.meta.workflow'), t({generate: 'music.meta.workflow_song', plan: 'music.meta.workflow_plan', transcribe: 'music.meta.workflow_transcribe', cover: 'music.meta.workflow_cover', retake: 'music.meta.workflow_retake'}[song.settings?.mode || 'generate'])], [t('music.meta.reference'), song.settings?.reference_name], [t('music.meta.instrumental'), song.settings?.instrumental ? t('music.common.yes') : null], [t('music.meta.steps'), hasAudio ? song.settings?.steps || 32 : null], [t('music.meta.guidance'), hasAudio ? song.settings?.cfg_scale ?? 1 : null], [t('music.field.style'), song.settings?.style], [t('music.field.planning'), planningKey ? t(planningKey) : null], [t('music.cover.artwork'), hasAudio ? artworkLabel : null], [t('music.meta.cover_model'), song.coverModel], [t('music.meta.cover_seed'), song.coverSeed]]) {
        if (value === undefined || value === null || value === '') continue;
        const label = document.createElement('dt'); label.textContent = name;
        const data = document.createElement('dd'); data.textContent = String(value); metadata.append(label, data);
      }
      details.append(metadata);
      // The words are the longest thing in the sheet and the least often read,
      // so they start folded. A song with no words has nothing to fold.
      const lyrics = String(song.settings?.lyrics || '').trim();
      if (lyrics) {
        const fold = document.createElement('details'); fold.className = 'music-details-lyrics';
        const lyricsHead = document.createElement('summary'); lyricsHead.textContent = t('music.field.lyrics');
        const words = document.createElement('p'); words.textContent = lyrics;
        fold.append(lyricsHead, words); details.append(fold);
      }
      // The sheet the song was written from, then the text it was written in. A score
      // arrives engraved when the sheet opens, because the engraver needs a laid-out box.
      if (song.score) {
        const scoreView = document.createElement('section'); scoreView.className = 'music-details-score';
        const pane = document.createElement('div'); pane.className = 'music-abc-notation music-details-notation';
        pane.tabIndex = 0; pane.setAttribute('role', 'region'); pane.setAttribute('aria-label', t('music.score.rendered_label'));
        pane.addEventListener('keydown', event => this.scrollScore(event));
        // Both readings start folded, so the sheet opens on the metadata. The engraver needs
        // a laid-out box, so it runs on the first open rather than on a hidden element.
        const sheetFold = document.createElement('details'); sheetFold.className = 'music-details-sheet';
        const sheetHead = document.createElement('summary'); sheetHead.textContent = t('music.common.score');
        sheetFold.addEventListener('toggle', () => {
          if (sheetFold.open) this.engraveDetails(pane, song.score);
        });
        sheetFold.append(sheetHead, pane);
        const source = document.createElement('details'); const sourceHead = document.createElement('summary'); sourceHead.textContent = t('music.score.source');
        const notation = document.createElement('pre'); notation.textContent = song.score;
        source.append(sourceHead, notation);
        scoreView.append(sheetFold, source); details.append(scoreView);
      }
      // The downloads sit in the sheet's own foot, so they stay reachable while
      // the body scrolls through the metadata.
      let downloads = null;
      if (song.score || hasAudio) {
        downloads = song.score ? this.scoreArtifacts(song) : document.createElement('div');
        downloads.className = 'music-score-downloads';
        if (song.score) {
          const abc = document.createElement('a'); abc.className = 'text-btn'; abc.textContent = t('music.download.abc'); abc.download = `music-${song.seed}.abc`;
          const abcUrl = URL.createObjectURL(new Blob([song.score], {type: 'text/vnd.abc;charset=utf-8'})); this.urls.push(abcUrl); abc.href = abcUrl;
          downloads.prepend(abc);
        }
        if (hasAudio) {
          const flac = document.createElement('button'); flac.type = 'button'; flac.className = 'text-btn'; flac.textContent = t('music.download.flac');
          flac.addEventListener('click', () => this.downloadFlac(song, flac));
          downloads.append(flac);
        }
        const plan = document.createElement('button'); plan.type = 'button'; plan.className = 'text-btn'; plan.textContent = t('music.plan_json.download');
        plan.addEventListener('click', () => this.downloadPlan(song));
        downloads.append(plan);
      }
      const send = menuItem('music', t('music.menu.send_video'), () => {
        if (this.busy || song.stub) return;
        this.options.onSendToVideo({blob: song.blob, name: `music-${song.seed}.wav`}).catch(error => this.options.notify('error', error.message));
      });
      send.dataset.musicSend = ''; send.dataset.stub = String(song.stub);
      send.disabled = this.busy || song.stub;
      // A video model that takes a track in two roles gets a second door, for the role its
      // Generate does not put a track in by default.
      const otherRole = this.options.videoAudioRole?.() || '';
      const sendAs = otherRole ? menuItem('music', t(`music.menu.send_video_${otherRole}`), () => {
        if (this.busy || song.stub) return;
        this.options.onSendToVideo({blob: song.blob, name: `music-${song.seed}.wav`}, otherRole).catch(error => this.options.notify('error', error.message));
      }) : null;
      if (sendAs) { sendAs.dataset.musicSendRole = otherRole; sendAs.disabled = send.disabled; }
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'icon-btn danger labeled-action icon-only'; remove.setAttribute('aria-label', t('music.common.delete'));
      remove.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-trash"></use></svg><span class="control-label"></span>';
      remove.querySelector('.control-label').textContent = t('ui.action.remove');
      remove.addEventListener('click', () => this.removeSong(song.id));
      const artworkButton = document.createElement('button'); artworkButton.type = 'button'; artworkButton.className = 'btn quiet labeled-action';
      artworkButton.dataset.musicCover = '';
      artworkButton.innerHTML = `<svg class="icon" aria-hidden="true"><use href="#i-image"/></svg><span class="control-label">${t('ui.action.artwork')}</span>`;
      // A native title draws the browser's own tooltip, so the explanation is a description
      // that a screen reader says with the button's visible label.
      const artworkHelp = document.createElement('span'); artworkHelp.className = 'visually-hidden';
      artworkHelp.id = 'music-cover-help-' + this.songs.indexOf(song); artworkHelp.textContent = artworkLabel;
      card.append(artworkHelp);
      artworkButton.setAttribute('aria-describedby', artworkHelp.id);
      artworkButton.setAttribute('aria-keyshortcuts', 'Alt+C');
      artworkButton.addEventListener('click', () => this.generateCover(song));
      const facts = document.createElement('div'); facts.className = 'facts num'; facts.setAttribute('aria-label', t('music.meta.label'));
      for (const value of [song.model, hasAudio ? seconds(song.seconds) : t('music.playback.score_only'), Number.isFinite(song.generationSeconds) ? t('music.facts.took', {value: seconds(song.generationSeconds)}) : hasAudio ? t('music.facts.audio') : t('music.facts.abc'), t('music.facts.seed', {value: song.seed})]) { const fact = document.createElement('span'); fact.textContent = value; facts.append(fact); }
      const detailsId = 'music-details-' + this.songs.indexOf(song);
      this.detailsBodies.set(song.id, {id: detailsId, title: hasAudio ? t('music.details.song_title') : t('music.details.score_title'), body: details, footer: downloads});
      const about = document.createElement('div'); about.className = 'about';
      const caption = document.createElement('p'); caption.className = 'prompt-line'; caption.textContent = song.settings?.style || song.settings?.reference_name || (hasAudio ? t('music.common.song') : t('music.common.music_score'));
      caption.setAttribute('role', 'button'); caption.tabIndex = 0; caption.dataset.musicDetails = ''; caption.setAttribute('aria-controls', detailsId); caption.setAttribute('aria-expanded', 'false');
      caption.addEventListener('click', () => this.openDetails(song.id, caption));
      caption.addEventListener('keydown', event => { if (['Enter', ' '].includes(event.key)) { event.preventDefault(); this.openDetails(song.id, caption); } });
      about.append(caption, facts);
      const actions = document.createElement('div'); actions.className = 'actions preview-actions music-song-actions';
      const detailsToggle = document.createElement('button');
      detailsToggle.type = 'button'; detailsToggle.className = 'btn quiet preview-details-toggle labeled-action';
      detailsToggle.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-info"/></svg><span class="control-label"></span>';
      detailsToggle.querySelector('.control-label').textContent = t('run.details');
      detailsToggle.dataset.musicDetails = ''; detailsToggle.setAttribute('aria-controls', detailsId);
      detailsToggle.setAttribute('aria-expanded', 'false');
      detailsToggle.addEventListener('click', () => this.openDetails(song.id, detailsToggle));
      actions.append(detailsToggle);
      // A score moves into the form from here; the modal belongs to the form's own
      // Edit score link, so this item never opens it.
      const useScore = menuItem('music', t('music.menu.use_score'), () => this.useScore(song), t('music.score.copy_title')); useScore.dataset.musicScore = '';
      const remix = song.score && this.capabilities?.score_tools ? menuItem('music', t('music.menu.remix'), () => this.remixSong(song)) : null;
      if (remix) remix.dataset.musicRemix = '';
      const renderPlan = song.score && !hasAudio && song.metadata?.plan ? menuItem('music', t('music.menu.render_plan'), () => this.renderPlan(song)) : null;
      if (renderPlan) renderPlan.dataset.musicRenderPlan = '';
      const retake = hasAudio && song.metadata?.session_id && this.capabilities?.retake
        ? menuItem('music', t('music.menu.retake'), () => this.openRetake(song)) : null;
      if (retake) retake.dataset.musicRetake = '';
      // A generated track is a source too: it can go back in the reference door. A score
      // has no audio, so the item is not offered for one. The recording that made the
      // song leads when the store still holds it.
      const useOriginal = menuItem('music', t('music.menu.use_original_reference'), () => this.useOriginalReference(song));
      useOriginal.dataset.musicSource = '';
      const useReference = menuItem('music', t('music.menu.use_reference'), () => this.useReference(song));
      useReference.dataset.musicReference = '';
      const more = document.createElement('div'); more.className = 'menu-anchor';
      const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'icon-btn labeled-action icon-only'; toggle.dataset.musicMore = ''; toggle.setAttribute('aria-label', t('music.actions.more'));
      const menu = document.createElement('div'); menu.className = 'menu up'; menu.id = 'music-actions-' + this.songs.indexOf(song); menu.hidden = true; menu.setAttribute('role', 'menu'); menu.setAttribute('aria-label', t('music.actions.menu_label'));
      toggle.setAttribute('aria-controls', menu.id); toggle.setAttribute('aria-expanded', 'false'); toggle.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-more"></use></svg><span class="control-label"></span>'; toggle.querySelector('.control-label').textContent = t('ui.action.more'); toggle.addEventListener('click', () => toggleMenu(menu));
      // A score has no recording, so it never offers Send to Video.
      menu.append(...(song.score ? [useScore] : []), ...(renderPlan ? [renderPlan] : []), ...(remix ? [remix] : []), ...(retake ? [retake] : []),
        ...(song.sourceId ? [useOriginal] : []),
        ...(hasAudio ? [useReference, send, ...(sendAs ? [sendAs] : [])] : []));
      const reuse = menuItem('text', t('music.menu.reuse'), () => {
        if (this.busy) return;
        for (const key of ['style', 'lyrics']) this.controls.querySelector('#music-' + key).value = song.settings?.[key] || '';
        if (song.settings?.instrumental) this.controls.querySelector('#music-lyrics').value = '';
        const seed = Number.isFinite(song.seed) ? song.seed : song.settings?.seed;
        if (Number.isFinite(seed)) this.controls.querySelector('#music-seed').value = String(seed);
        this.selectWorkflow('generate');
        this.controls.dispatchEvent(new Event('input', {bubbles: true}));
        navigate('controls', 'music-style');
        this.controls.querySelector('#music-style').focus();
      }); reuse.dataset.musicReuse = ''; menu.append(reuse); more.append(toggle, menu);
      const mobileDownload = menuItem('download', download.getAttribute('aria-label'), () => download.click());
      const mobileRemove = menuItem('trash', remove.getAttribute('aria-label'), () => remove.click());
      mobileDownload.className = mobileRemove.className = 'mobile-preview-action';
      download.classList.add('preview-secondary-action'); remove.classList.add('preview-secondary-action');
      menu.append(mobileDownload, mobileRemove);
      const rule = document.createElement('span'); rule.className = 'rule'; rule.setAttribute('aria-hidden', 'true');
      // A score has no recording, so there is nothing to draw artwork for.
      actions.append(...(hasAudio ? [artworkButton] : []), more, rule, download, remove);
      const actionHelp = document.createElement('p'); actionHelp.className = 'caption control-help music-action-help'; actionHelp.hidden = !this.busy; actionHelp.textContent = t('music.actions.title_busy');
      const bar = document.createElement('section'); bar.className = 'stage-bar music-output-details'; bar.dataset.songId = song.id; bar.setAttribute('aria-label', t('music.preview.details_label')); bar.append(about, actions, actionHelp); bars.append(bar);
      const body = document.createElement('div'); body.className = 'music-track-body';
      body.append(title);
      if (song.stub) { const warning = document.createElement('p'); warning.className = 'music-note music-stub-note'; warning.textContent = hasAudio ? t('music.stub.audio') : t('music.stub.score'); body.append(warning); }
      const hasLyrics = !song.settings?.instrumental && Boolean(song.settings?.lyrics?.trim());
      const showingLyrics = Boolean(hasLyrics && this.lyricsShown?.has(song.id));
      card.classList.toggle('shows-lyrics', showingLyrics);
      body.append(hasAudio ? renderSongText(song, showingLyrics) : this.sheetFor(song));
      // The player belongs to the card, not to the words column: it spans the bottom
      // edge so every song keeps the transport in one place, whatever the words do.
      const player = hasAudio ? (retained?.controls || this.renderPlayer(audio, song, showingLyrics)) : null;
      if (hasAudio) body.append(audio);
      if (song.coverError) { const error = document.createElement('p'); error.className = 'music-error'; error.textContent = song.coverError; body.append(error); }
      card.append(artwork, body);
      if (player) card.append(player);
      list.append(card);
      const number = this.songs.indexOf(song) + 1;
      const thumb = document.createElement('gallery-tile');
      thumb.mark = () => pencilLoop(true);
      thumb.extra = 'music-thumb'; thumb.songId = song.id; thumb.stillClass = 'music-thumb-art';
      thumb.label = t('music.thumb.select', {kind: hasAudio ? t('music.thumb.song') : t('music.thumb.score'), number});
      thumb.onPick = () => this.selectSong(song.id);
      thumb.footer = () => t('music.thumb.meta', {number: String(number).padStart(2, '0'),
        value: hasAudio ? seconds(song.seconds) : t('music.thumb.score')});
      thumb.content = () => html`${song.coverBlob ? html`<img src=${this.coverUrls.get(song.id)} alt="">` : nothing}<span class="music-playing-state" hidden>${playingMark()}</span>`;
      thumb.overlay = song.coverBlob ? null
        : () => html`<span class="music-thumb-note">${hasAudio ? '♫' : html`<svg class="icon"><use href="#i-score"></use></svg>`}</span>`;
      strip.append(thumb);
    }
    this.revealSong(this.selectedId);
    const selected = this.songs.find(song => song.id === this.selectedId);
    const showingLyrics = Boolean(selected && this.lyricsShown?.has(selected.id));
    list.classList.toggle('shows-lyrics', showingLyrics);
    this.querySelector('.music-preview-pane')?.classList.toggle('shows-lyrics', showingLyrics);
    this.sync(); this.syncGallery();
  }
}
customElements.define('music-studio', MusicStudio);
