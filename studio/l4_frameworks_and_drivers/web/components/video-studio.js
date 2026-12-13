import {galleryStepIndex} from '../lib/gallery-navigation.js';
import {uuid} from '../lib/uuid.js';
import { LitElement, html, nothing, render as renderTemplate } from '/page/vendor/lit.js';
import { closeMenus, menuItem, toggleMenu } from './popup-menu.js';
import {mediaDownloadName, mediaExtension} from '../lib/download-name.js';
import {encodeFiles, filesName, saveBundle} from '../lib/gallery-bundle.js';
import {pencilLoop, starMark} from './gallery-marker.js';
import './gallery-browser.js';
import './gallery-media.js';
import './gallery-window.js';
import './gallery-tile.js';
import {galleryBatch, galleryView, neighbourOf, rememberGalleryView} from '../lib/gallery-view.js';
import {openSheet, dismissSheet} from '../lib/sheet.js';
import {openRunSheet, openResultSheet} from '../lib/run-sheet.js';
import {t, plural} from '../lib/i18n.js';
import {seconds as formatTime} from '../lib/time-format.js';
import {navigate} from '../lib/navigation.js';
import {importBusyTile, isImageFile, readImageFile} from '../lib/image-import.js';
import {insertLabel, labelButton, relabelPrompt, renderReferenceTray, strayLabels, updateTrayLabels} from './video-picture-tray.js';
import {clipFacts, clipHasSound, trackSeconds} from '../lib/media-facts.js';
import './audio-card.js';

const phonePlayer = window.matchMedia('(max-width: 599px)');
const PHONE_CONTROLS = 'nofullscreen nodownload noplaybackrate noremoteplayback';

let nextClipId = 1;
// A public result stays on the server ten minutes at most, and less once its limits fill
// (API.md, "Tabs and retained results"); its run's `references` record goes with it. A result
// younger than five minutes goes by its id unchecked.
const RESULT_KEPT_MS = 10 * 60 * 1000;
const RESULT_FRESH_MS = 5 * 60 * 1000;
// What the page learned of each earlier result, for its lifetime. A result the studio no
// longer holds never comes back, so that answer stays. One it holds expires on its own clock,
// so that answer is reused for a minute only: a plan on every form change asks once.
const RESULT_HELD_RECHECK_MS = 60 * 1000;
const resultChecks = new Map();

// Whether the studio no longer holds a result. A network fault proves nothing, so it reads as
// held and is not kept: the run then reports whatever the studio answers.
async function resultGone(id, now) {
  const known = resultChecks.get(id);
  if (known && (known.gone || now - known.at < RESULT_HELD_RECHECK_MS)) return known.gone;
  const answer = await fetch('/api/v1/operations/' + encodeURIComponent(id), {cache: 'no-store'}).catch(() => null);
  if (!answer) return false;
  const gone = answer.status === 404;
  resultChecks.set(id, {gone, at: now});
  return gone;
}
// The plan names the source clip and a track sent in the track's field by these ids.
const SOURCE_ENTRY = 'source';
const SLOT_ENTRY = 'track';

function isVideoFile(file) {
  return file.type.startsWith('video/') || /\.(mp4|m4v|mov|webm|ogv)$/i.test(file.name);
}

function isAudioFile(file) {
  return file.type.startsWith('audio/') || /\.(wav|mp3|flac|ogg|oga|m4a|aac|aiff?)$/i.test(file.name);
}

function base64OfBytes(bytes) {
  let binary = '';
  const chunk = 0x8000;
  for (let index = 0; index < bytes.length; index += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
  }
  return btoa(binary);
}

// The bytes a base64 string decodes to, as the controller counts them: three quarters of each
// full group, less the padding. The page used to round the product down, which read up to two
// bytes over and refused a run whose media sat exactly on the budget.
function decodedBase64Bytes(value) {
  if (!value) return 0;
  const padding = value.endsWith('==') ? 2 : value.endsWith('=') ? 1 : 0;
  return Math.floor(value.length / 4) * 3 - padding;
}

function videoMetadata(settings, result = {}) {
  const references = Array.isArray(settings.references) ? settings.references : [];
  const seed = result.seed ?? settings.seed ?? null;
  return {
    operationId: settings.operationId || '',
    backend: settings.backend || '',
    modelName: settings.modelName || t('video.monitor.video'),
    precision: settings.precision || '',
    fastMode: Boolean(settings.fastMode ?? settings.fast_mode),
    mode: settings.mode || 'generate',
    effect: settings.adapter || '',
    effectFile: settings.effectFile || '',
    effectStrength: settings.effectStrength ?? null,
    stage2: settings.stage2 ?? null,
    prompt: settings.prompt || '',
    pipeline: settings.pipeline || '',
    audio: settings.audioName || '',
    // Whether the run left a `references` record, which the restore door reads.
    keptMedia: Boolean(settings.keptMedia),
    look: settings.look || '',
    // The page that sent the run names the picks by label. A clip taken in from an operation
    // has only the ids it was sent with, so it names them by id.
    loras: settings.loraLabel || (Array.isArray(settings.loras)
      ? settings.loras.map(pick => pick.id + ' ' + Number(pick.strength ?? 1).toFixed(2)).join(', ') : ''),
    width: Number(result.width ?? settings.width ?? 0),
    height: Number(result.height ?? settings.height ?? 0),
    numFrames: Number(result.num_frames ?? settings.numFrames ?? 0),
    frameRate: Number(result.frame_rate ?? settings.frameRate ?? 0),
    // The length the studio measured. A clip whose rate varies has no whole rate that gives it.
    duration: Number(result.duration ?? settings.duration ?? 0) || null,
    // The LoRAs the run applied only in part, as the studio reported them.
    loraSkips: Array.isArray(result.lora_skips) ? result.lora_skips
      : Array.isArray(settings.loraSkips) ? settings.loraSkips : [],
    // The lines the picked LoRAs' authors ask a clip to carry, as the page that sent it saw them.
    loraCredits: Array.isArray(settings.loraCredits) ? settings.loraCredits : [],
    seed: Number.isInteger(seed) ? seed : null,
    elapsedSeconds: Number(settings.elapsedSeconds) || 0,
    references: references,
  };
}

// A clip's length: the one the studio measured, or, for a clip saved before it reported one,
// its frames at its rate.
function clipSeconds(metadata) {
  if (metadata.duration) return metadata.duration;
  return metadata.numFrames && metadata.frameRate ? metadata.numFrames / metadata.frameRate : 0;
}

async function createVideoThumbnail(sourceUrl) {
  const video = document.createElement('video');
  video.muted = true;
  video.preload = 'auto';
  const frameReady = new Promise(function (resolve, reject) {
    video.addEventListener('loadeddata', resolve, { once: true });
    video.addEventListener('error', function () {
      reject(new Error(t('video.error.videoDecode')));
    }, { once: true });
  });
  let timeoutId;
  video.src = sourceUrl;
  video.load();
  try {
    const timeout = new Promise(function (resolve, reject) {
      timeoutId = window.setTimeout(function () {
        reject(new Error(t('video.error.thumbnailTimeout')));
      }, 10000);
    });
    await Promise.race([frameReady, timeout]);
    if (!video.videoWidth || !video.videoHeight) {
      throw new Error(t('video.error.thumbnailNoFrame'));
    }
    await seekThumbnailFrame(video);
    const scale = Math.min(1, 240 / video.videoWidth, 320 / video.videoHeight);
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const context = canvas.getContext('2d');
    if (!context) throw new Error(t('video.error.thumbnailCanvas'));
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const thumbnail = await new Promise(function (resolve, reject) {
      canvas.toBlob(function (blob) {
        if (blob) resolve(blob);
        else reject(new Error(t('video.error.thumbnailSave')));
      }, 'image/jpeg', 0.78);
    });
    return thumbnail;
  } finally {
    window.clearTimeout(timeoutId);
    video.pause();
    video.removeAttribute('src');
    video.load();
  }
}

function seekThumbnailFrame(video) {
  const targetTime = video.duration * 0.65;
  if (!Number.isFinite(targetTime) || targetTime < 0.05) return Promise.resolve();
  return new Promise(function (resolve) {
    let timeoutId;
    const finish = function () {
      window.clearTimeout(timeoutId);
      video.removeEventListener('seeked', finish);
      resolve();
    };
    video.addEventListener('seeked', finish, {once: true});
    timeoutId = window.setTimeout(finish, 1500);
    try {
      video.currentTime = targetTime;
    } catch {
      finish();
    }
  });
}

function releaseClipUrls(clip) {
  if (clip.objectUrl) URL.revokeObjectURL(clip.url);
  if (clip.thumbnailUrl) URL.revokeObjectURL(clip.thumbnailUrl);
}

// A clip or a track in the tray plays from an object URL, which a draft cannot keep, so it is
// made again from the file when the entry comes back.
// The fields that name an earlier result in a run body: its id and, in a batch, its item.
function resultFields(media) {
  return media.item ? {result_id: media.resultId, item: media.item} : {result_id: media.resultId};
}

// One medium of an earlier result, read the way the studio reads it for a run: a batch's
// manifest leads to its item's route, and a run that made several images names one by `item`.
// Returns the answer and which of its images is meant, or null when the result is gone.
async function readResult(id, item) {
  const route = '/api/v1/operations/' + encodeURIComponent(id);
  const answer = await fetch(route + '/result', {cache: 'no-store'});
  if (!answer.ok) return null;
  if (!(answer.headers.get('Content-Type') || '').includes('json')) return {answer, image: 1};
  const manifest = await answer.clone().json().catch(() => null);
  if (!Array.isArray(manifest?.items)) return {answer, image: item || 1};
  const itemAnswer = await fetch(route + '/items/' + (item || 1) + '/result', {cache: 'no-store'});
  return itemAnswer.ok ? {answer: itemAnswer, image: 1} : null;
}

// The picture at a place in an image result.
async function restoredImage(answer, place) {
  const document = await answer.json().catch(() => null);
  const image = Array.isArray(document?.images) ? document.images[place - 1] : null;
  const base64 = typeof image?.png_base64 === 'string' ? image.png_base64 : '';
  return base64 ? {base64, src: 'data:image/png;base64,' + base64} : null;
}

function withEntryUrl(entry) {
  return entry.file && entry.kind !== 'picture' ? {...entry, url: URL.createObjectURL(entry.file)} : entry;
}

function releaseEntryUrl(entry) {
  if (entry.url) URL.revokeObjectURL(entry.url);
  if (entry.thumbnailUrl) URL.revokeObjectURL(entry.thumbnailUrl);
}

function videoExportMetadata(clip, file) {
  const metadata = clip.metadata || {};
  return {
    file: file,
    prompt: metadata.prompt || '',
    model: metadata.modelName || '',
    modelId: metadata.backend || '',
    precision: metadata.precision || '',
    mode: metadata.mode || '',
    effect: metadata.effect || '',
    effectFile: metadata.effectFile || '',
    effectStrength: metadata.effectStrength ?? null,
    stage2: metadata.stage2 ?? null,
    pipeline: metadata.pipeline || '',
    audio: metadata.audio || '',
    look: metadata.look || '',
    references: metadata.references || [],
    durationSeconds: clip.duration,
    width: metadata.width || clip.width || null,
    height: metadata.height || clip.height || null,
    frameRate: metadata.frameRate || null,
    frames: metadata.numFrames || null,
    seed: Number.isInteger(metadata.seed) ? metadata.seed : null,
    elapsedSeconds: metadata.elapsedSeconds || null,
  };
}

function videoDownloadName(clip) {
  return mediaDownloadName({kind: 'video', text: clip.metadata?.prompt || clip.name,
    at: clip.createdAt, id: clip.id, extension: mediaExtension(clip.mp4Blob?.type, 'mp4')});
}

function atEnd(video) {
  return video.ended || (Number.isFinite(video.duration) && video.currentTime >= video.duration - 0.05);
}

class VideoStudio extends LitElement {
  clips = [];
  imageReferences = [];
  // The References tray, in the order the run sends it: pictures of who or what the clip shows,
  // reference clips and audio references, each on no frame of its own. Each entry keeps a stable
  // id, so its label can follow it when the order changes. The page sets the rules from the
  // mode: which kinds it takes and how many, whether they sit beside keyframes, and whether a
  // keyframe goes only on the first or the last frame. An entry the mode does not take stays,
  // marked, and the run waits until it goes.
  trayEntries = [];
  // The mode's kinds by tray kind, each a reference kind from the record or null.
  trayKinds = {picture: null, video: null, audio: null};
  listsMedia = false;
  maxMediaReferences = null;
  modeLabel = '';
  // The plan's names for each entry id, the notes it adds, and the prompt labels that point at
  // nothing since the last answer.
  planLabels = new Map();
  labelNotes = [];
  labelFlags = [];
  planError = '';
  maxPictures = 0;
  picturesWithKeyframes = false;
  clipsWithKeyframes = false;
  // The clip or track that plays in its tray row, one at a time.
  trayPlayer = null;
  slotPlayer = null;
  entryThumbnailsPending = new Set();
  audioSeconds = new WeakMap();
  // On an empty form of a one-kind model, what the next image becomes.
  intakeKind = 'picture';
  referenceAudio = false;
  audioRoleRequired = false;
  // The roles this mode reads a track in, the role of the track in the Audio slot, and where a
  // soundtrack starts. An audio reference is a tray entry; the slot holds the soundtrack, or on
  // a mode that lists no media, the one track the run sends.
  audioRoles = [];
  audioRole = '';
  defaultAudioRole = '';
  audioStart = 0;
  driveKind = null;
  numberedKeyframes = false;
  numberedKeyframesBesidePictures = true;
  // The modes a gallery clip can go to, and the word a source mode's bar uses for its own.
  clipModes = [];
  clipActionLabel = '';
  keyframesAtEnds = false;
  // The pictures among the tray's entries, in their order.
  get pictures() {
    return this.trayEntries.filter((entry) => entry.kind === 'picture');
  }

  // The track a generate run follows, as the file the person chose. The form keeps the file
  // rather than its bytes: a three minute track is read once, when the run is sent.
  audio = null;
  // Set by the page from the mode. An edit changes a clip and takes no image references, so
  // the media door refuses an image while it is on.
  needsClip = false;
  sourceLabel = false;
  // Whether the empty stage may offer the templates. The page sets it from the mode and the
  // capabilities: an edit's prompt is the effect's own words, so templates stay away there.
  templateShortcut = false;
  takesClip = true;
  galleryStore = null;
  keepEnabled = true;
  // Whether the browser promised to keep the store. `null` is "not asked yet"; the gallery's
  // note says so only when the answer is a refusal and there is something saved.
  storagePersisted = null;
  generationProgress = null;
  generationEpoch = 0;
  pendingRender = null;
  // Whether a run in flight owns the screen. A new run takes it, and picking a clip
  // takes it back, so the render keeps going while an older clip is on the monitor.
  showRender = true;
  previewResume = null;
  sourcePanel = null;
  selectedReferenceId = null;
  // What the monitor shows, and, separately, the clip an edit would change. A finished run
  // moves the first and never the second: showing is not picking.
  selectedClipId = null;
  editTargetId = null;
  maxReferences = null;
  minReferenceStrength = null;
  maxReferenceStrength = null;
  referenceStrengthStep = null;
  defaultReferenceStrength = null;
  supportsSeed = false;
  currentTime = 0;
  duration = 0;
  frameLimit = null;
  // Set by the page from the mode: a mode that pins its look image to a frame (Layout to
  // Render pins it to 0) locks the rail, and every reference sits on that frame.
  lockedFrame = null;
  referenceDrag = null;
  railWidth = 0;
  referencesPanel = null;
  railResizeObserver = null;
  outputWidth = 16;
  outputHeight = 9;
  outputFrameRate = 24;
  outputModelName = t('video.monitor.video');
  previewResizeObserver = null;
  outputPromptResizeObserver = new ResizeObserver((observations) => {
    observations.forEach((observation) => this.markOutputPrompt(observation.target));
  });
  observedOutputPrompt = null;
  error = '';
  handleSourceClick = (event) => this.onComponentClick(event);
  handleSourceChange = (event) => this.onComponentChange(event);
  handleSourceInput = (event) => this.onComponentInput(event);
  handleSourceKeydown = (event) => this.onSourceKeydown(event);
  handleSourceDragOver = (event) => this.onSourceDragOver(event);
  handleSourceDragLeave = (event) => this.onSourceDragLeave(event);
  handleSourceDrop = (event) => this.onSourceDrop(event);
  handleRailKeydown = (event) => this.onReferenceKeydown(event);
  handleRailPointerDown = (event) => this.onReferencePointerDown(event);
  handleRailPointerMove = (event) => this.onReferencePointerMove(event);
  handleRailPointerUp = (event) => this.onReferencePointerUp(event);
  handleRailDragOver = (event) => this.onRailDragOver(event);
  handleRailDragLeave = (event) => this.onRailDragLeave(event);
  handleRailDrop = (event) => this.onRailDrop(event);
  handleDocumentPaste = (event) => this.onPaste(event);
  handleDocumentKeydown = (event) => this.onShortcutPaste(event);

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.sourcePanel = document.getElementById('video-source-panel');
    this.referencesPanel = document.getElementById('video-references');
    this.addEventListener('click', this.onComponentClick);
    this.addEventListener('keydown', this.onOutputKeydown);
    this.addEventListener('change', this.onComponentChange);
    this.addEventListener('input', this.onComponentInput);
    this.addEventListener('loadedmetadata', this.onMetadata, true);
    this.addEventListener('timeupdate', this.onTimeUpdate, true);
    this.addEventListener('error', this.onMediaError, true);
    document.addEventListener('paste', this.handleDocumentPaste);
    document.addEventListener('keydown', this.handleDocumentKeydown);
    document.getElementById('video-prompt')?.addEventListener('input', this.handlePromptInput);
    if (this.sourcePanel) {
      this.sourcePanel.addEventListener('click', this.handleSourceClick);
      this.sourcePanel.addEventListener('change', this.handleSourceChange);
      this.sourcePanel.addEventListener('input', this.handleSourceInput);
      this.sourcePanel.addEventListener('keydown', this.handleSourceKeydown);
      this.sourcePanel.addEventListener('dragover', this.handleSourceDragOver);
      this.sourcePanel.addEventListener('dragleave', this.handleSourceDragLeave);
      this.sourcePanel.addEventListener('drop', this.handleSourceDrop);
    }
    if (this.referencesPanel) {
      // The tray lives in the page's sidebar, not inside this element, so the rail's own
      // events are heard where it is.
      this.referencesPanel.addEventListener('keydown', this.handleRailKeydown);
      this.referencesPanel.addEventListener('pointerdown', this.handleRailPointerDown);
      this.referencesPanel.addEventListener('pointermove', this.handleRailPointerMove);
      this.referencesPanel.addEventListener('pointerup', this.handleRailPointerUp);
      this.referencesPanel.addEventListener('pointercancel', this.handleRailPointerUp);
      this.referencesPanel.addEventListener('dragover', this.handleRailDragOver);
      this.referencesPanel.addEventListener('dragleave', this.handleRailDragLeave);
      this.referencesPanel.addEventListener('drop', this.handleRailDrop);
    }
  }

  disconnectedCallback() {
    this.removeEventListener('click', this.onComponentClick);
    this.removeEventListener('keydown', this.onOutputKeydown);
    document.getElementById('video-prompt')?.removeEventListener('input', this.handlePromptInput);
    this.removeEventListener('change', this.onComponentChange);
    this.removeEventListener('input', this.onComponentInput);
    this.removeEventListener('loadedmetadata', this.onMetadata, true);
    this.removeEventListener('timeupdate', this.onTimeUpdate, true);
    this.removeEventListener('error', this.onMediaError, true);
    document.removeEventListener('paste', this.handleDocumentPaste);
    document.removeEventListener('keydown', this.handleDocumentKeydown);
    if (this.sourcePanel) {
      this.sourcePanel.removeEventListener('click', this.handleSourceClick);
      this.sourcePanel.removeEventListener('change', this.handleSourceChange);
      this.sourcePanel.removeEventListener('input', this.handleSourceInput);
      this.sourcePanel.removeEventListener('keydown', this.handleSourceKeydown);
      this.sourcePanel.removeEventListener('dragover', this.handleSourceDragOver);
      this.sourcePanel.removeEventListener('dragleave', this.handleSourceDragLeave);
      this.sourcePanel.removeEventListener('drop', this.handleSourceDrop);
    }
    if (this.referencesPanel) {
      this.referencesPanel.removeEventListener('keydown', this.handleRailKeydown);
      this.referencesPanel.removeEventListener('pointerdown', this.handleRailPointerDown);
      this.referencesPanel.removeEventListener('pointermove', this.handleRailPointerMove);
      this.referencesPanel.removeEventListener('pointerup', this.handleRailPointerUp);
      this.referencesPanel.removeEventListener('pointercancel', this.handleRailPointerUp);
      this.referencesPanel.removeEventListener('dragover', this.handleRailDragOver);
      this.referencesPanel.removeEventListener('dragleave', this.handleRailDragLeave);
      this.referencesPanel.removeEventListener('drop', this.handleRailDrop);
    }
    if (this.railResizeObserver) this.railResizeObserver.disconnect();
    this.railResizeObserver = null;
    if (this.previewResizeObserver) this.previewResizeObserver.disconnect();
    this.outputPromptResizeObserver.disconnect();
    this.observedOutputPrompt = null;
    super.disconnectedCallback();
    this.clips.forEach(releaseClipUrls);
  }

  firstUpdated() {
    // The page may have set the empty stage's template shortcut before this element upgraded,
    // so the upgrade asks again rather than keeping the default.
    document.dispatchEvent(new CustomEvent('video-studio-ready'));
    this.renderImageReferences();
    this.renderSourceVideos();
    this.renderSelectedClip();
    const preview = this.querySelector('#video-preview-content-root');
    if (preview) {
      this.previewResizeObserver = new ResizeObserver(() => this.fitVideoMonitor());
      this.previewResizeObserver.observe(preview);
    }
    // The rail's positions are pixels. A hidden workspace has no width, so the first draw
    // can be wrong; the rail redraws once its box has a width.
    if (this.referencesPanel) {
      this.railResizeObserver = new ResizeObserver(() => this.onRailResize());
      this.railResizeObserver.observe(this.referencesPanel);
    }
  }

  async setGalleryStore(store, keeping) {
    this.galleryStore = store;
    this.keepEnabled = keeping;
    if (!keeping) return;
    const restore = !this.galleryRestored && !this.clips.length;
    const preferred = restore ? galleryView('video').selected : null;
    this.galleryRestored = true;
    await this.updateComplete;
    const records = await store.loadVideos();
    records.forEach((record) => {
      if (store.videoWasRemoved?.(record)) return;
      const existing = this.clips.find((clip) => clip.id === record.id);
      if (existing) {
        if (record.starred && !existing.starred) {
          existing.starred = true;
          this.renderVideoGallery();
        }
        if (record.nativeMetadata && !existing.nativeMetadata) {
          Object.assign(existing, {metadata: record.metadata, nativeMetadata: true, keptInBrowser: true});
          this.renderOutputDetails();
          this.renderVideoGallery();
        }
        return;
      }
      const clip = {
        id: record.id,
        kind: 'generated',
        name: record.name,
        url: null,
        loadMedia: () => store.videoRecord(record.id),
        objectUrl: false,
        duration: record.duration,
        metadata: record.metadata,
        createdAt: record.createdAt,
        nativeMetadata: record.nativeMetadata,
        starred: Boolean(record.starred),
        keptInBrowser: true,
      };
      this.clips = this.clips.concat(clip);
    });
    if (restore && this.clips.length) this.selectClip(this.clips.some(clip => clip.id === preferred) ? preferred : this.clips.at(-1).id);
    else this.renderVideoGallery();
  }

  setStoragePersisted(value) {
    this.storagePersisted = value;
    this.renderVideoGallery();
  }

  // The page owns the autoplay setting; this element reads it when a clip lands.
  setAutoplay(read) {
    this.autoplay = read;
  }

  setKeeping(keeping) {
    this.keepEnabled = keeping;
    rememberGalleryView('video', {}, keeping);
    if (!keeping) {
      this.clips.forEach((clip) => { clip.keptInBrowser = false; });
      this.renderVideoGallery();
      return Promise.resolve();
    }
    return this.persistGeneratedVideos().then(() => this.renderVideoGallery());
  }

  persistGeneratedVideos() {
    const saves = this.clips.filter((clip) => clip.kind === 'generated' && !clip.stub)
      .map(async (clip) => { clip.keptInBrowser = await this.persistVideo(clip); });
    return Promise.all(saves);
  }

  async persistVideo(clip) {
    if (!this.keepEnabled || !this.galleryStore) return Promise.resolve(false);
    if (!clip.mp4Blob && clip.loadMedia) await this.ensureClip(clip);
    return this.galleryStore.keepVideo(clip, clip.mp4Blob, clip.thumbnailBlob).then((kept) => {
      clip.keptInBrowser = kept;
      if (kept) clip.loadMedia = () => this.galleryStore.videoRecord(clip.id);
      this.trimClipMedia();
      return kept;
    });
  }

  // A reference clip's thumb is a <video> that a browser may leave blank until it plays, so
  // it gets the source slot's first frame as its poster (V-19).
  // A sound toggle or a stale result replaces the entry with a copy while the frame is read,
  // so the capture is keyed by the entry's id and lands on the entry that holds it now.
  createEntryThumbnail(entry) {
    const id = entry.id;
    if (this.entryThumbnailsPending.has(id)) return;
    this.entryThumbnailsPending.add(id);
    createVideoThumbnail(entry.url).then((thumbnail) => {
      this.entryThumbnailsPending.delete(id);
      const current = this.trayEntries.find((one) => one.id === id);
      if (!current) return;
      current.thumbnailUrl = URL.createObjectURL(thumbnail);
      this.renderPictures();
    }).catch((error) => {
      this.entryThumbnailsPending.delete(id);
      const current = this.trayEntries.find((one) => one.id === id);
      if (current) current.thumbnailError = true;
      console.warn('The reference clip has no thumbnail:', error);
    });
  }

  createThumbnail(clip) {
    // A source clip wants one too, and a redraw arrives per state change, so the flag
    // keeps a second capture off a clip whose first one is still running.
    if (clip.thumbnailPending) return;
    clip.thumbnailPending = true;
    createVideoThumbnail(clip.url).then((thumbnail) => {
      clip.thumbnailPending = false;
      if (!this.isConnected || !this.clips.includes(clip)) return;
      clip.thumbnailBlob = thumbnail;
      clip.thumbnailUrl = URL.createObjectURL(thumbnail);
      if (clip.kind === 'source') this.renderSourceVideos();
      else this.renderVideoGallery();
      // A phone WebView paints a grey play graphic over a clip it has not started, until the
      // clip has a poster. The first frame is that poster.
      if (clip === this.selectedClip()) this.renderPreview();
      // Only a generated clip is kept, so only it has a stored thumbnail to write.
      if (clip.kind === 'generated' && this.keepEnabled && this.galleryStore) {
        this.galleryStore.keepVideoThumbnail(clip.id, thumbnail);
      }
    }).catch((error) => {
      clip.thumbnailPending = false;
      clip.thumbnailError = error.message;
      if (clip.kind === 'source') this.renderSourceVideos();
      else this.renderVideoGallery();
    });
  }

  // The settings the page is sending, kept for the run sheet.
  rememberRun(settings) { this.runDetails = settings; }

  openRunDetails() {
    const settings = this.runDetails || {};
    openRunSheet({
      kind: 'video',
      model: settings.modelName,
      mode: settings.mode,
      request: settings,
      memoryCheck: settings.memoryCheck,
      live: () => {
        const progress = this.generationProgress || {};
        return {
          status: progress.stopping ? 'stopping' : progress.queued ? 'queued' : 'running',
          queuePosition: progress.queued ? progress.position : null,
          stage: progress.stage,
          step: progress.step,
          total: progress.total,
          elapsedSeconds: Number(progress.elapsedSeconds) || 0,
        };
      },
    });
  }

  // A queued run owns the preview before its first step. The position is the
  // one fact the page has while it waits, so it takes the same placeholder.
  setQueued(position, operationId) {
    const place = Number(position) || 0;
    if (operationId) this.queuedOperationId = operationId;
    if (this.generationProgress?.queued && this.generationProgress.position === place) return;
    this.queueCancelling = false;
    this.queueCancelError = '';
    this.showRender = true;
    this.generationProgress = {queued: true, position: place};
    this.renderPreview();
    this.renderVideoGallery();
    this.renderOutputDetails();
  }

  // The shared Cancel stops the server's active operation. A waiting run is not
  // active, so it stops through its own id, and the poll then ends the wait.
  async cancelQueued() {
    if (!this.queuedOperationId || this.queueCancelling) return;
    this.queueCancelling = true;
    this.queueCancelError = '';
    this.renderPreview();
    try {
      const answer = await fetch('/api/v1/operations/' + encodeURIComponent(this.queuedOperationId) + '/cancel',
        {method: 'POST'});
      if (!answer.ok) throw new Error(t('page.queue.cancelFailed'));
    } catch (error) {
      this.queueCancelling = false;
      this.queueCancelError = error.message || t('page.queue.cancelFailed');
      this.renderPreview();
    }
  }

  setGenerationProgress(state, elapsedSeconds, outputShape) {
    if (state?.running && (!this.generationProgress || this.generationProgress.queued)) {
      this.generationEpoch += 1;
      this.showRender = true;
      const video = this.querySelector('#video-preview');
      if (video) this.previewResume = {clipId: this.selectedClipId, time: video.currentTime};
    }
    if (outputShape && outputShape.width > 0 && outputShape.height > 0) {
      this.outputWidth = outputShape.width;
      this.outputHeight = outputShape.height;
      this.outputModelName = outputShape.modelName || this.outputModelName;
    }
    // A run this tab did not start still has a record with its settings, so its
    // Details sheet can name what was sent.
    if (outputShape && outputShape.settings) {
      this.runDetails = {...outputShape.settings, modelName: outputShape.modelName, mode: outputShape.mode};
    }
    if (!state) {
      this.generationProgress = null;
      this.pendingRender = null;
    } else if (state.running) {
      this.generationProgress = {
        stage: state.stage,
        step: state.step,
        total: state.total,
        phase: state.phase,
        stopping: Boolean(state.stopping),
        elapsedSeconds: elapsedSeconds,
      };
      this.pendingRender = {
        ...(this.pendingRender || {}),
        ...(outputShape || {}),
        elapsedSeconds: elapsedSeconds,
        modelName: this.outputModelName,
      };
    }
    this.renderPreview();
    this.renderVideoGallery();
    this.renderOutputDetails();
  }

  setCancelRequested(stopping) {
    if (!this.generationProgress) return;
    this.generationProgress.stopping = stopping;
    this.renderPreview();
    this.renderVideoGallery();
  }

  inputsChanged() {
    document.dispatchEvent(new CustomEvent('draft-change', {detail: 'video'}));
  }

  inputSnapshot() {
    const clip = this.clips.find(item => item.id === this.editTargetId);
    // `pictures` stays beside `tray` so a draft read by an older page still finds them.
    const tray = this.trayEntries.map(({url, thumbnailUrl, thumbnailError, previewing, ...kept}) => kept);
    return {planLabels: [...this.planLabels], labelFlags: this.labelFlags,
      imageReferences: this.imageReferences, pictures: this.pictures, tray, audio: this.audio, audioRole: this.audioRole,
      clip: clip ? {id: clip.id, kind: clip.kind, name: clip.name, duration: clip.duration,
        metadata: clip.metadata, createdAt: clip.createdAt, nativeMetadata: clip.nativeMetadata,
        stub: clip.stub, file: clip.file || clip.mp4Blob} : null};
  }

  restoreInputs(snapshot) {
    this.imageReferences = snapshot.imageReferences || [];
    this.selectedReferenceId = this.imageReferences[0]?.id || null;
    // A draft from before the tray held clips and sounds has its pictures alone.
    this.trayEntries.forEach(releaseEntryUrl);
    this.trayEntries = (snapshot.tray || (snapshot.pictures || []).map((picture) => ({...picture, kind: 'picture'})))
      .map(withEntryUrl);
    this.audio = snapshot.audio || null;
    if (this.audio && snapshot.audioRole && this.audioRoles.includes(snapshot.audioRole)) this.audioRole = snapshot.audioRole;
    const target = snapshot.clip;
    this.editTargetId = null;
    if (target && !this.galleryStore?.videoWasRemoved?.(target)) {
      const existing = this.clips.find(clip => clip.id === target.id);
      if (!existing) this.clips = this.clips.concat({...target,
        url: target.file ? URL.createObjectURL(target.file) : null, objectUrl: Boolean(target.file),
        mp4Blob: target.kind === 'generated' ? target.file : null});
      this.editTargetId = target.id;
      this.selectedClipId = target.id;
    }
    [...this.imageReferences, ...this.trayEntries, ...(target ? [target] : [])].forEach(item => {
      nextClipId = Math.max(nextClipId, Number(item.id.split('-').at(-1)) + 1 || 1);
    });
    // The next plan can renumber pictures across backends. Keep the old owners for that transition.
    this.planLabels = new Map(snapshot.planLabels || []);
    this.labelFlags = snapshot.labelFlags || [];
    this.renderImageReferences();
    this.renderAudio();
    this.renderPictures();
    this.renderSourceVideos();
    this.renderSelectedClip();
    this.announceSelection();
  }

  // Remove every input the mode in force does not use: the tray entries it marks, and a
  // soundtrack it does not follow. The run waits on these until they go.
  removeUnusedInputs() {
    const unused = this.unusedEntries();
    this.trayEntries.filter((entry) => unused.has(entry.id)).forEach(releaseEntryUrl);
    this.trayEntries = this.trayEntries.filter((entry) => !unused.has(entry.id));
    if (this.driveUnused()) {
      this.audio = null;
      this.audioStart = 0;
    }
    // Keyframes past the limit go from the end, so the ones the mode can use stay.
    if (this.keyframesUnused()) {
      this.imageReferences = this.imageReferences.slice(0, this.maxReferences);
      if (!this.imageReferences.some((one) => one.id === this.selectedReferenceId)) {
        this.selectedReferenceId = this.imageReferences[0]?.id ?? null;
      }
      this.renderImageReferences();
    }
    this.renderAudio();
    this.renderPictures();
    this.inputsChanged();
  }

  // Why the mode in force does not use the keyframes, or empty when it uses every one.
  keyframesUnused() {
    const held = this.imageReferences.length;
    if (!held || this.maxReferences === null) return '';
    if (this.maxReferences === 0) return t('video.tray.unused', {mode: this.modeLabel, reason: t('video.tray.none.keyframe')});
    if (held > this.maxReferences) {
      return t('video.tray.unused', {mode: this.modeLabel, reason: plural(this.maxReferences, t('video.tray.max.keyframe'))});
    }
    return '';
  }

  // Why the run waits on the inputs, or empty when every one is used.
  unusedInputsReason() {
    return this.unusedEntries().size || this.driveUnused() || this.keyframesUnused() ? t('video.tray.unusedBlock') : '';
  }

  captureInputEpoch() {
    return this.generationProgress ? null : this.generationEpoch;
  }

  canCommitInput(epoch) {
    return epoch !== null && !this.generationProgress && epoch === this.generationEpoch;
  }

  // Whether a file joins the run body within its 64 MiB, beside everything the form holds.
  fileFitsRequest(file) {
    return this.imageReferenceFitsRequest(null, file);
  }

  // The model's advertised cap in bytes, or 0 when the record names none.
  mediaCapBytes(megabytes) {
    return typeof megabytes === 'number' && megabytes > 0 ? megabytes * 1024 * 1024 : 0;
  }

  // Why a track is past the model's advertised audio cap, or empty. The server refuses it
  // after the whole upload, so the form refuses it first.
  audioSizeBlock(file) {
    const limit = this.mediaCapBytes(this.maxAudioMegabytes);
    if (!limit || !file || file.size <= limit) return '';
    return t('error.video.audio_size', {megabytes: String(this.maxAudioMegabytes)});
  }

  // Why a clip is past the model's advertised clip cap, or empty.
  clipSizeBlock(file) {
    const limit = this.mediaCapBytes(this.maxClipMegabytes);
    if (!limit || !file || file.size <= limit) return '';
    return t('error.video.clip_size', {megabytes: String(this.maxClipMegabytes)});
  }

  // The bytes the run sends, as far as the page holds them. A medium named by an earlier
  // result has no local bytes; the studio reads and counts it.
  mediaBytesInForm() {
    const sizes = [];
    if (this.maxReferences > 0) {
      this.imageReferences.forEach((reference) => sizes.push(decodedBase64Bytes(reference.base64)));
    }
    this.sentEntries().forEach((entry) => {
      if (entry.base64) sizes.push(decodedBase64Bytes(entry.base64));
      else if (entry.size) sizes.push(entry.size);
    });
    const sound = this.slotSound();
    if (sound?.size) sizes.push(sound.size);
    const drive = this.driveInForce();
    if (drive?.size) sizes.push(drive.size);
    const clip = this.targetClip();
    if (clip?.file?.size) sizes.push(clip.file.size);
    return sizes;
  }

  // The soundtrack the run would send: the slot sound when the mode reads one, else the drive
  // track. Empty when this mode takes no track. Only this one is checked and counted: a track
  // left on the form by another mode is not in the body.
  driveInForce() {
    if (this.needsClip) return null;
    const sound = this.slotSound();
    if (sound) return null;
    return this.driveKind && !this.driveUnused() ? this.audio : null;
  }

  // The clip this mode would send: the edit target or the source. Empty when the mode takes
  // no clip, so a clip left in the gallery is not checked or counted.
  targetClip() {
    return this.takesClip ? this.clips.find((one) => one.id === this.editTargetId) || null : null;
  }

  // Why the media the run sends is past the caps the model advertises, or empty. The caps are
  // the record's, never a page constant. Only media the body would carry is checked: a track
  // or clip another mode left on the form is not in this run. A mode that lists media or takes
  // a source has one budget over every field, as the controller reads it; other modes have the
  // body cap alone.
  mediaSizeBlock() {
    const audioLimit = this.mediaCapBytes(this.maxAudioMegabytes);
    const clipLimit = this.mediaCapBytes(this.maxClipMegabytes);
    const budgetLimit = this.mediaCapBytes(this.maxMediaMegabytes);
    const sounds = [this.driveInForce(), this.slotSound(), ...this.sentEntries().filter((entry) => entry.kind === 'audio')];
    if (sounds.some((entry) => entry?.file && audioLimit && entry.file.size > audioLimit)) {
      return t('error.video.audio_size', {megabytes: String(this.maxAudioMegabytes)});
    }
    const clips = [...this.sentEntries().filter((entry) => entry.kind === 'video'), this.targetClip()];
    if (clips.some((entry) => entry?.file && clipLimit && entry.file.size > clipLimit)) {
      return t('error.video.clip_size', {megabytes: String(this.maxClipMegabytes)});
    }
    if (!this.budgetsMedia || !budgetLimit) return '';
    const total = this.mediaBytesInForm().reduce((sum, size) => sum + size, 0);
    return total > budgetLimit
      ? t('error.video.media_budget', {megabytes: String(this.maxMediaMegabytes)}) : '';
  }

  imageReferenceFitsRequest(reference, extraFile = null) {
    const references = this.imageReferences.concat(reference ? [reference] : []).map(item => ({
      name: item.name, image: item.base64, frame_index: item.frameIndex ?? 0,
      strength: this.normalizeReferenceStrength(item.strength),
    }));
    const prompt = document.getElementById('video-prompt')?.value || '';
    const clip = this.clips.find(item => item.id === this.editTargetId);
    const media = this.needsClip ? clip?.file || clip?.mp4Blob : this.audio?.file;
    const files = [media, extraFile, ...this.trayEntries.map((entry) => entry.file)];
    const mediaBytes = files.reduce((sum, file) => sum + 4 * Math.ceil((file?.size || 0) / 3), 0);
    const pictures = this.pictures.map(item => ({name: item.name, image: item.base64}));
    const referenceBytes = new TextEncoder().encode(JSON.stringify({references, pictures, prompt})).length;
    // Leave room for scalar settings, media names, and prompt aids in the 64 MiB HTTP body.
    return referenceBytes + mediaBytes + 64 * 1024 <= 64 * 1024 * 1024;
  }

  addImageReference(reference, epoch = this.captureInputEpoch()) {
    if (!this.canCommitInput(epoch)) return;
    if (this.imageReferences.some(function (saved) { return saved.id === reference.id; })) return;
    // The same picture twice adds nothing. A name alone does not make a repeat: pasted and phone
    // pictures share names such as image.png. The bytes alone do not either, because one still
    // on the first and the last frame makes a loop.
    if (this.imageReferences.some(function (saved) {
      return saved.name === reference.name && saved.base64 === reference.base64;
    })) {
      this.setError(t('video.reference.duplicate'));
      return;
    }
    if (this.maxReferences !== null && this.imageReferences.length >= this.maxReferences) {
      this.setError(this.maxReferences === 0
        ? t('video.reference.none')
        : plural(this.maxReferences, t('video.reference.max')));
      return;
    }
    if (this.keyframeBlock()) {
      this.setError(this.keyframeBlock());
      return;
    }
    if (!this.imageReferenceFitsRequest(reference)) {
      this.setError(t('image.import.videoTooLarge'));
      return;
    }
    // A locked rail holds every picture on its frame. Elsewhere each picture gets a frame of its
    // own, because a model such as MiniMax H3 refuses two pictures on one frame. A picture that
    // names no frame goes where it is farthest from the others: frame 0, then the last frame,
    // then the middle. One that names a taken frame, such as a capture at 0:00, takes the
    // nearest free frame.
    let frameIndex = this.lockedFrame === null ? null : Math.min(this.railLimit() - 1, this.lockedFrame);
    if (frameIndex === null && this.keyframesAtEnds) {
      frameIndex = this.freeEndFrame(Number.isInteger(reference.frameIndex) ? reference.frameIndex : 0);
    } else if (frameIndex === null) {
      frameIndex = Number.isInteger(reference.frameIndex)
        ? this.freeReferenceFrame(reference.frameIndex)
        : this.spreadReferenceFrame();
    }
    if (frameIndex === null) {
      this.setError(t('video.reference.noRoom'));
      return;
    }
    this.clearError();
    this.imageReferences = this.imageReferences.concat({
      id: reference.id,
      name: reference.name,
      src: reference.src,
      base64: reference.base64,
      frameIndex: frameIndex,
      strength: this.normalizeReferenceStrength(reference.strength),
      resultId: reference.resultId || '',
      item: reference.item || null,
    });
    if (!this.selectedReferenceId) this.selectedReferenceId = reference.id;
    this.renderImageReferences();
    this.renderPictures();
    this.inputsChanged();
  }

  // Why a keyframe cannot join the form now, or empty when it can. A model that runs pictures
  // and keyframes as two workflows takes one kind at a time, and the tray's clips and sounds
  // are references too. A model that keeps reference clips and keyframes apart says so itself.
  keyframeBlock() {
    if (this.needsClip) return '';
    if (!this.clipsWithKeyframes && this.trayEntries.some((entry) => entry.kind === 'video')) {
      return t('video.tray.keyframesBesideClips');
    }
    if (this.picturesWithKeyframes || !this.maxPictures) return '';
    if (this.trayEntries.length) return t('video.picture.keyframesBlocked');
    return '';
  }

  // Whether the tray holds an audio reference. It sits beside the pictures, not on the timeline.
  referenceTrack() {
    return this.trayEntries.some((entry) => entry.kind === 'audio');
  }

  // An added image shows who or what is in the clip, so it is a picture wherever the model takes
  // one. It is a keyframe where a picture cannot join and a keyframe can, such as beside the
  // keyframes of a model that takes one kind per run. A drop on the timeline is a keyframe on
  // that frame, and does not come through here.
  addsAsPicture() {
    if (!this.maxPictures) return false;
    // An edit's images are pictures where its mode takes them and no keyframes. One that runs
    // pictures beside keyframes, as MLX H3 Edit does, takes a picture first, as Generate does,
    // and its switch moves it onto the source's timeline.
    if (this.needsClip && (!this.maxReferences || !this.picturesWithKeyframes)) return !this.maxReferences;
    // On an empty form of a one-kind model, the choice says what the first image becomes.
    if (this.takesOneKind() && !this.pictures.length && !this.imageReferences.length
      && this.intakeKind === 'keyframe' && !this.keyframeBlock()) return false;
    return !this.pictureBlock() || Boolean(this.keyframeBlock());
  }

  // Why the tray cannot take one more of this kind, or empty when it can: the kind's own limit,
  // then the mode's limit on every reference together.
  trayKindBlock(kind) {
    const declared = this.trayKinds[kind];
    if (!declared) return t(`video.tray.none.${kind}`);
    const held = this.trayEntries.filter((entry) => entry.kind === kind).length;
    if (held >= declared.maximum) return plural(declared.maximum, t(`video.tray.max.${kind}`));
    // A sound the model reads needs a picture or a clip beside it, as its kind says, and a
    // keyframe is neither. A model that takes one kind per run has no room for the picture.
    if (kind === 'audio' && this.imageReferences.length && !this.soundHasVisual(declared)) {
      return !this.picturesWithKeyframes && this.maxPictures ? t('video.audio.keyframesBlocked') : t('video.audio.needsVisual');
    }
    if (this.maxMediaReferences !== null && this.trayEntries.length >= this.maxMediaReferences) {
      return plural(this.maxMediaReferences, t('video.tray.maxTotal'));
    }
    return '';
  }

  // Whether the tray holds what a sound of this kind needs beside it: a picture or a clip.
  soundHasVisual(declared) {
    const needs = declared.requires_any || [];
    return !needs.length || this.trayEntries.some((entry) => needs.includes(entry.kind));
  }

  // Why a picture cannot join the form now, or empty when it can.
  pictureBlock() {
    if (!this.maxPictures) return t('video.picture.none');
    if (!this.picturesWithKeyframes && this.imageReferences.length) return t('video.picture.blocked');
    if (this.pictures.length >= this.maxPictures) return plural(this.maxPictures, t('video.picture.max'));
    if (this.maxMediaReferences !== null && this.trayEntries.length >= this.maxMediaReferences) {
      return plural(this.maxMediaReferences, t('video.tray.maxTotal'));
    }
    return '';
  }

  addPicture(picture, epoch = this.captureInputEpoch()) {
    if (!this.canCommitInput(epoch)) return;
    if (this.pictures.some((saved) => saved.name === picture.name && saved.base64 === picture.base64)) {
      this.setError(t('video.picture.duplicate'));
      return;
    }
    if (this.pictureBlock()) {
      this.setError(this.pictureBlock());
      return;
    }
    if (!this.imageReferenceFitsRequest({...picture, frameIndex: 0})) {
      this.setError(t('image.import.videoTooLarge'));
      return;
    }
    this.clearError();
    this.addTrayEntry({id: picture.id, kind: 'picture', name: picture.name, src: picture.src, base64: picture.base64,
      width: picture.width, height: picture.height, resultId: picture.resultId, item: picture.item || null});
    this.renderImageReferences();
  }

  addTrayEntry(entry) {
    this.trayEntries = this.trayEntries.concat(entry);
    this.renderPictures();
    this.inputsChanged();
  }

  // A model that takes pictures but not beside keyframes runs one kind of image per run.
  takesOneKind() {
    return !this.needsClip && this.maxPictures > 0 && !this.picturesWithKeyframes;
  }

  // The kind the images are now, or on an empty form the kind the next image becomes.
  imageKind() {
    if (this.pictures.length) return 'picture';
    if (this.imageReferences.length) return 'keyframe';
    // A track that came after the choice refuses a keyframe, so the next image is a picture.
    return this.intakeKind === 'keyframe' && !this.keyframeBlock() ? 'keyframe' : 'picture';
  }

  // Why a press on this kind cannot move the images there, or empty when it can.
  imageKindBlock(kind) {
    if (kind === this.imageKind()) return '';
    const first = this.pictures[0] || this.imageReferences[0];
    if (first) return this.switchBlock(first.id, kind === 'picture');
    // With no image yet, a keyframe is still refused beside a reference track.
    return kind === 'keyframe' ? this.keyframeBlock() : '';
  }

  chooseImageKind(kind) {
    if (kind === this.imageKind()) return;
    const reason = this.imageKindBlock(kind);
    if (reason) {
      this.setError(reason);
      return;
    }
    // The press also sets what the next image becomes, so the choice holds once the form is empty.
    this.intakeKind = kind;
    const first = this.pictures[0] || this.imageReferences[0];
    if (first) this.switchImageKind(first.id, kind === 'picture');
    this.renderKindChoice();
  }

  // A blocked kind stays pressable, so a press on a phone, which has no hover, still says why.
  renderKindChoice() {
    const choice = document.getElementById('video-image-kind');
    if (!choice) return;
    const shown = this.takesOneKind();
    choice.hidden = !shown;
    this.sourcePanel?.toggleAttribute('data-kind-choice', shown);
    const kind = this.imageKind();
    choice.querySelectorAll('button[data-kind]').forEach((button) => {
      const reason = this.imageKindBlock(button.dataset.kind);
      button.setAttribute('aria-pressed', String(button.dataset.kind === kind));
      button.setAttribute('aria-disabled', String(Boolean(reason)));
      button.title = reason;
    });
    const count = document.getElementById('video-media-count');
    if (!count) return;
    const pictures = this.pictures.length;
    const keyframes = this.imageReferences.length;
    count.textContent = !shown ? ''
      : pictures ? plural(pictures, t('video.picture.count'))
        : keyframes ? plural(keyframes, t('video.reference.count')) : '';
  }

  // The hint says how to name an entry in the prompt, so it goes once the prompt names one. It
  // stays, with the reason, while a label in the prompt names nothing, while the plan refuses the
  // tray, or while the plan's labels rest on something it could not read.
  renderPictureHint() {
    const hint = document.querySelector('#video-picture-tray > .caption');
    const prompt = document.getElementById('video-prompt');
    if (!hint || !prompt) return;
    const stray = this.planLabels.size ? strayLabels(prompt.value, this.planLabels) : [];
    const flags = [...new Set([...this.labelFlags.filter((label) => prompt.value.includes(label)), ...stray])];
    const lines = [];
    if (this.planError) lines.push(this.planError);
    if (flags.length) lines.push(t('video.tray.labelFlag', {labels: flags.join(', ')}));
    lines.push(...this.labelNotes);
    const unused = [...this.unusedEntries().values()];
    if (unused.length) lines.push(t('video.tray.unusedBlock'));
    if (!lines.length && /<(Picture|Video|Audio) \d+>/.test(prompt.value)) {
      hint.hidden = true;
      return;
    }
    hint.hidden = false;
    hint.classList.toggle('video-tray-warning', lines.length > 0);
    // Where the tray takes sounds and a sound is on the form, the hint also says how a sound
    // there differs from a soundtrack. With no sound, the sentence explains nothing on screen.
    const sound = this.audio || this.trayEntries.some((entry) => entry.kind === 'audio');
    const plain = this.trayKinds.audio && sound ? `${t('page.video.referencesHint')} ${t('video.tray.audioHint')}` : t('page.video.referencesHint');
    const text = lines.length ? lines.join(' ') : plain;
    // The hint is drawn again on every redraw, and a new button under a press that has begun
    // loses the press, so an unchanged hint keeps its nodes.
    const drawn = JSON.stringify([text, unused.length > 0]);
    if (hint.dataset.drawn === drawn) return;
    hint.dataset.drawn = drawn;
    hint.textContent = text;
    if (!unused.length) return;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'text-btn video-tray-remove-unused';
    button.dataset.action = 'remove-unused-inputs';
    button.textContent = t('video.tray.removeUnused');
    hint.append(' ', button);
  }

  handlePromptInput = (event) => {
    this.labelFlags = this.labelFlags.filter(label => event.target.value.includes(label));
    this.renderPictureHint();
  };

  // Where the model mixes the kinds, a switch moves the one image. Where a run takes one kind,
  // it moves every image of that kind, because the two cannot stand side by side.
  switchMoves(id, toPicture) {
    const source = toPicture ? this.imageReferences : this.pictures;
    return this.picturesWithKeyframes ? source.filter((one) => one.id === id) : source.slice();
  }

  // Why a switch of this image cannot run now, or empty when it can.
  switchBlock(id, toPicture) {
    const count = this.switchMoves(id, toPicture).length;
    if (toPicture) {
      return this.pictures.length + count > this.maxPictures ? plural(this.maxPictures, t('video.picture.max')) : '';
    }
    if (!this.picturesWithKeyframes && this.referenceTrack()) return t('video.picture.keyframesBlocked');
    if (!this.clipsWithKeyframes && this.trayEntries.some((entry) => entry.kind === 'video')) {
      return t('video.tray.keyframesBesideClips');
    }
    if (this.maxReferences !== null && this.imageReferences.length + count > this.maxReferences) {
      return plural(this.maxReferences, t('video.reference.max'));
    }
    return '';
  }

  // The image keeps its bytes and its name. It joins the other kind through the same checks as
  // a new one, and a refusal puts both kinds back as they were.
  switchImageKind(id, toPicture) {
    if (!this.canCommitInput(this.captureInputEpoch())) return;
    const reason = this.switchBlock(id, toPicture);
    if (reason) {
      this.setError(reason);
      return;
    }
    const moving = this.switchMoves(id, toPicture);
    const ids = new Set(moving.map((one) => one.id));
    const before = {entries: this.trayEntries, keyframes: this.imageReferences, selected: this.selectedReferenceId};
    if (toPicture) this.imageReferences = this.imageReferences.filter((one) => !ids.has(one.id));
    else this.trayEntries = this.trayEntries.filter((one) => !ids.has(one.id));
    if (ids.has(this.selectedReferenceId)) this.selectedReferenceId = this.imageReferences[0]?.id ?? null;
    const expected = (toPicture ? this.pictures : this.imageReferences).length + moving.length;
    moving.forEach(({id: movedId, name, src, base64}) => {
      if (toPicture) this.addPicture({id: movedId, name, src, base64});
      else this.addImageReference({id: movedId, name, src, base64});
    });
    if ((toPicture ? this.pictures : this.imageReferences).length !== expected) {
      this.trayEntries = before.entries;
      this.imageReferences = before.keyframes;
      this.selectedReferenceId = before.selected;
    }
    this.renderImageReferences();
    this.renderPictures();
    this.inputsChanged();
  }

  removePicture(id) {
    this.removeTrayEntry(id);
  }

  removeTrayEntry(id) {
    const entry = this.trayEntries.find((one) => one.id === id);
    if (!entry) return;
    releaseEntryUrl(entry);
    this.trayEntries = this.trayEntries.filter((one) => one.id !== id);
    this.renderPictures();
    this.renderImageReferences();
    this.inputsChanged();
  }

  // One step up or down the tray. The order is the run's order, so the labels follow, and the
  // prompt's labels move with them once the plan names the new order.
  moveTrayEntry(id, step) {
    const from = this.trayEntries.findIndex((one) => one.id === id);
    const to = from + step;
    if (from < 0 || to < 0 || to >= this.trayEntries.length) return;
    const entries = this.trayEntries.slice();
    [entries[from], entries[to]] = [entries[to], entries[from]];
    this.trayEntries = entries;
    this.renderPictures();
    this.inputsChanged();
    // The focus stays on the moved entry's same button, so a keyboard can keep moving it.
    const direction = step < 0 ? '-1' : '1';
    const button = document.querySelector(
      `#video-pictures [data-action=move-tray-entry][data-entry-id="${CSS.escape(id)}"][data-step="${direction}"]`);
    const fallback = document.querySelector(
      `#video-pictures [data-action=move-tray-entry][data-entry-id="${CSS.escape(id)}"]:not(:disabled)`);
    (button && !button.disabled ? button : fallback)?.focus();
  }

  // A clip's own sound goes with it only when the person says so.
  toggleTraySound(id) {
    const entry = this.trayEntries.find((one) => one.id === id);
    if (!entry || entry.kind !== 'video' || !this.takesClipSound()) return;
    this.trayEntries = this.trayEntries.map((one) => (one.id === id ? {...one, withSound: !one.withSound} : one));
    this.renderPictures();
    this.inputsChanged();
  }

  // Whether a reference clip can bring its own sound on this mode, as its kind declares.
  takesClipSound() {
    return Boolean(this.trayKinds.video && this.trayKinds.video.with_sound !== false && this.listsMedia);
  }

  // Play or stop a clip or a track in its own row. One plays at a time.
  previewTrayEntry(id) {
    const row = document.querySelector(`#video-pictures [data-entry-id="${CSS.escape(id)}"].video-picture`);
    const entry = this.trayEntries.find((one) => one.id === id);
    if (!row || !entry?.url) return;
    const playing = this.trayPlayer && this.trayPlayer.dataset.entryId === id && !this.trayPlayer.paused;
    this.stopTrayPreview();
    if (playing) return;
    const player = entry.kind === 'video' ? row.querySelector('video') : new Audio(entry.url);
    if (!player) return;
    player.dataset.entryId = id;
    this.trayPlayer = player;
    row.querySelector('.video-tray-play')?.setAttribute('aria-pressed', 'true');
    player.addEventListener('ended', () => this.stopTrayPreview(), {once: true});
    player.play().catch(() => this.stopTrayPreview());
  }

  stopTrayPreview() {
    const player = this.trayPlayer;
    this.trayPlayer = null;
    if (!player) return;
    player.pause();
    document.querySelectorAll('#video-pictures .video-tray-play[aria-pressed=true]')
      .forEach((button) => button.setAttribute('aria-pressed', 'false'));
  }

  // The rules come from the mode, so a mode or a model change sets them and redraws.
  setPictureRules(mode) {
    this.maxPictures = mode.max_pictures || 0;
    this.picturesWithKeyframes = Boolean(mode.pictures_with_keyframes);
    this.clipsWithKeyframes = Boolean(mode.clips_with_keyframes);
    this.listsMedia = Boolean(mode.lists_media);
    // The controller's one media budget covers a mode that lists media or takes a source.
    this.budgetsMedia = Boolean(mode.lists_media || mode.source);
    this.maxMediaReferences = mode.max_media_references ?? null;
    this.modeLabel = mode.label || '';
    const kinds = mode.references || [];
    const audioKinds = kinds.filter((kind) => kind.kind === 'audio');
    // A picture kind of a mode that numbers no pictures is still declared by `max_pictures`.
    const pictureKind = kinds.find((kind) => kind.kind === 'picture')
      || (this.maxPictures ? {kind: 'picture', minimum: 0, maximum: this.maxPictures} : null);
    const referenceKind = audioKinds.find((kind) => kind.role === 'reference')
      || (mode.reference_audio && !audioKinds.length ? {kind: 'audio', role: 'reference', minimum: 0, maximum: 1} : null);
    this.trayKinds = {picture: pictureKind, video: kinds.find((kind) => kind.kind === 'video') || null, audio: referenceKind};
    // The Audio slot holds the soundtrack. A mode with no audio kinds that still takes a track
    // follows it, as a track always has there.
    this.audioRoles = audioKinds.map((kind) => kind.role);
    this.driveKind = audioKinds.find((kind) => kind.role === 'drive')
      || (mode.accepts_audio && !mode.reference_audio && !audioKinds.length ? {kind: 'audio', role: 'drive', minimum: 0, maximum: 1} : null);
    this.defaultAudioRole = mode.default_audio_role || (referenceKind && !this.driveKind ? 'reference' : 'drive');
    this.audioRole = 'drive';
    this.referenceAudio = Boolean(referenceKind);
    this.audioRoleRequired = Boolean(mode.audio_role_required);
    this.numberedKeyframes = Boolean(mode.numbered_keyframes);
    this.numberedKeyframesBesidePictures = mode.numbered_keyframes_beside_pictures !== false;
    this.sourceLabel = Boolean(mode.source_label);
    this.keyframesAtEnds = Boolean(mode.keyframes_at_ends);
    if (this.keyframesAtEnds) this.moveKeyframesToEnds();
    // The keyframes are drawn again too: a mode that takes fewer marks the ones it cannot use.
    if (this.imageReferences.length) this.renderImageReferences();
    this.renderPictures();
    this.renderAudio();
  }

  // Why the mode in force does not use each entry, by entry id. A kind it does not take, or one
  // past the kind's limit or the limit on all references together, waits in the tray marked.
  unusedEntries() {
    const reasons = new Map();
    const held = {picture: 0, video: 0, audio: 0};
    let total = 0;
    this.trayEntries.forEach((entry) => {
      const kind = this.trayKinds[entry.kind];
      held[entry.kind] += 1;
      if (!kind) {
        reasons.set(entry.id, t('video.tray.unused', {mode: this.modeLabel, reason: t(`video.tray.none.${entry.kind}`)}));
        return;
      }
      if (held[entry.kind] > kind.maximum) {
        reasons.set(entry.id, t('video.tray.unused', {mode: this.modeLabel,
          reason: plural(kind.maximum, t(`video.tray.max.${entry.kind}`))}));
        return;
      }
      total += 1;
      if (this.maxMediaReferences !== null && total > this.maxMediaReferences) {
        reasons.set(entry.id, t('video.tray.unused', {mode: this.modeLabel,
          reason: plural(this.maxMediaReferences, t('video.tray.maxTotal'))}));
      }
    });
    return reasons;
  }

  // The tray shows on every mode that takes a kind of it, and on any mode while it holds
  // entries, so an entry the mode does not use stays in sight with its reason.
  renderPictures() {
    const tray = document.getElementById('video-picture-tray');
    if (!tray) return;
    const busy = this.importingPicture ? importBusyTile(this.importingPicture) : null;
    // Some engines omit keyframe labels beside any listed media.
    const labels = this.referencesPanel?.querySelector('.video-keyframe-labels');
    if (labels) labels.hidden = !this.keyframesNumbered();
    // A model that mixes the kinds switches one picture from its row. One that takes a kind per
    // run switches every image with the choice above the trays.
    const mixes = this.picturesWithKeyframes && !this.needsClip;
    const unused = this.unusedEntries();
    this.trayEntries.filter((entry) => entry.kind === 'video' && entry.url && !entry.thumbnailUrl && !entry.thumbnailError)
      .forEach((entry) => this.createEntryThumbnail(entry));
    renderReferenceTray(tray, {entries: this.trayEntries, busy, labels: this.planLabels, unused,
      soundFor: (entry) => this.soundSwitchFor(entry),
      switchFor: (entry) => {
        if (entry.kind === 'audio') return this.soundToDriveFor(entry);
        return mixes && entry.kind === 'picture' && !unused.has(entry.id) ? this.switchButton(entry, false) : null;
      }});
    this.renderPictureHint();
    this.renderMediaEmptyState();
  }

  soundSwitchFor(entry) {
    if (entry.kind !== 'video' || !this.takesClipSound()) return null;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'video-tray-sound';
    button.dataset.action = 'toggle-tray-sound';
    button.dataset.entryId = entry.id;
    button.disabled = entry.hasAudio === false;
    button.setAttribute('role', 'switch');
    button.setAttribute('aria-checked', String(!button.disabled && Boolean(entry.withSound)));
    button.textContent = t(button.disabled ? 'video.tray.noSound' : 'video.tray.withSound');
    if (!button.disabled) {
      button.title = t(entry.withSound ? 'video.tray.withSoundOn' : 'video.tray.withSoundOff');
      button.setAttribute('aria-description', button.title);
      const track = document.createElement('span');
      track.className = 'video-sound-track';
      track.setAttribute('aria-hidden', 'true');
      button.prepend(track);
    }
    return button;
  }

  async addPictureFiles(files, epoch = this.captureInputEpoch()) {
    if (!this.canCommitInput(epoch)) return;
    for (const file of files) {
      if (!this.canCommitInput(epoch)) return;
      if (!isImageFile(file)) {
        this.setError(t('video.media.chooseImage'));
        continue;
      }
      try {
        this.importingPicture = file.name;
        this.renderPictures();
        const imported = await readImageFile(file);
        if (!this.canCommitInput(epoch) || !imported) continue;
        this.addPicture({id: 'video-picture-' + nextClipId++, name: file.name,
          src: studioImageDataUrl(imported.b64), base64: imported.b64, width: imported.width, height: imported.height}, epoch);
      } catch (error) {
        if (!this.canCommitInput(epoch)) return;
        this.setError(t('video.error.imageAdd', {error: error.message}));
      } finally {
        this.importingPicture = null;
        this.renderPictures();
      }
    }
  }

  // A clip read for its motion or its camera, in the tray. Its length, size and sound are read
  // first, so the row and the plan can show them; a clip the browser cannot read is refused here.
  async addClipEntry(file, epoch = this.captureInputEpoch(), extra = {}) {
    if (!this.canCommitInput(epoch)) return false;
    const reason = this.trayKindBlock('video') || this.keyframeBesideClipBlock();
    if (reason) {
      this.setError(reason);
      return false;
    }
    if (this.trayEntries.some((entry) => entry.kind === 'video' && entry.name === file.name && entry.size === file.size)) {
      this.setError(t('video.media.clipDuplicate'));
      return false;
    }
    const oversized = this.clipSizeBlock(file);
    if (oversized) {
      this.setError(oversized);
      return false;
    }
    if (!extra.resultId && !this.fileFitsRequest(file)) {
      this.setError(t('image.import.videoTooLarge'));
      return false;
    }
    let facts;
    try {
      facts = await clipFacts(file);
    } catch (error) {
      if (this.canCommitInput(epoch)) this.setError(t('video.tray.unreadable', {name: file.name}));
      return false;
    }
    if (!this.canCommitInput(epoch)) return false;
    const limit = this.trayKinds.video?.max_seconds;
    if (limit && facts.seconds > limit + 1e-6) {
      this.setError(t('video.tray.clipLong', {seconds: formatTime(facts.seconds, 2), limit: formatTime(limit, 2)}));
      return false;
    }
    this.clearError();
    this.addTrayEntry(withEntryUrl({id: 'video-tray-' + nextClipId++, kind: 'video', name: file.name, size: file.size,
      file, withSound: false, ...facts, ...extra}));
    return true;
  }

  // Keyframes on a mode that keeps them apart from reference clips refuse a clip, as a clip
  // refuses a keyframe.
  keyframeBesideClipBlock() {
    return !this.clipsWithKeyframes && this.imageReferences.length && !this.needsClip
      ? t('video.tray.clipsBesideKeyframes') : '';
  }

  // A sound the model reads as a reference and answers with a new soundtrack, in the tray.
  async addSoundEntry(file, epoch = this.captureInputEpoch(), extra = {}) {
    if (!this.canCommitInput(epoch)) return false;
    const oversized = this.audioSizeBlock(file);
    if (oversized) {
      this.setError(oversized);
      return false;
    }
    const reason = this.trayKindBlock('audio');
    if (reason) {
      this.setError(reason);
      return false;
    }
    if (this.trayEntries.some((entry) => entry.kind === 'audio' && entry.name === file.name && entry.size === file.size)) {
      this.setError(t('video.audio.duplicate'));
      return false;
    }
    if (!extra.resultId && !this.fileFitsRequest(file)) {
      this.setError(t('image.import.videoTooLarge'));
      return false;
    }
    let seconds = 0;
    try {
      seconds = await trackSeconds(file);
    } catch (error) {
      seconds = 0;
    }
    if (!this.canCommitInput(epoch)) return false;
    this.clearError();
    this.addTrayEntry(withEntryUrl({id: 'video-tray-' + nextClipId++, kind: 'audio', name: file.name, size: file.size,
      file, seconds, ...extra}));
    return true;
  }

  removeImageReference(id) {
    this.imageReferences = this.imageReferences.filter(function (reference) { return reference.id !== id; });
    if (this.selectedReferenceId === id) {
      this.selectedReferenceId = this.imageReferences.length ? this.imageReferences[0].id : null;
    }
    this.renderImageReferences();
    this.renderPictures();
    this.inputsChanged();
  }

  clearImageReferences() {
    this.imageReferences = [];
    this.selectedReferenceId = null;
    this.renderImageReferences();
    this.inputsChanged();
  }

  // Why this track cannot become the soundtrack now, or empty when it can. A sender in another
  // workspace reads it first, so the refusal is said once, where the person is.
  audioBlock(file) {
    // A track past the model's cap would be refused after the upload.
    const oversized = this.audioSizeBlock(file);
    if (oversized) return oversized;
    // The track is a generate input: an edit's whole input is the clip it was handed.
    if (this.needsClip) return t('video.audio.editInput');
    // The same track twice is the same refusal, named by the file's own identity: a name
    // alone would refuse two different tracks that happen to share one.
    if (this.audio && this.audio.name === file.name && this.audio.size === file.size) {
      return t('video.audio.duplicate');
    }
    // One soundtrack is one timing, and a second would have to fight the first for it.
    if (this.audio) return t('video.audio.oneAtATimeRemove');
    if (!this.driveKind) return t('video.audio.noDrive');
    return '';
  }

  // Where an added track goes: the tray, as an audio reference, or the Audio slot, as the
  // soundtrack. The mode's default role decides, and a row's own switch moves it later.
  audioDestination() {
    if (this.needsClip) return 'drive';
    if (!this.trayKinds.audio || (this.defaultAudioRole !== 'reference' && this.driveKind)) return 'drive';
    // Beside keyframes alone a sound has nothing to see, so a model that also takes a drive
    // follows the track instead of refusing it.
    const blind = this.imageReferences.length && !this.soundHasVisual(this.trayKinds.audio);
    return blind && this.driveKind ? 'drive' : 'tray';
  }

  // Returns whether the track was added, at once for the soundtrack and after its length is
  // read for an audio reference.
  addAudioFile(file, epoch = this.captureInputEpoch(), role = this.audioDestination() === 'tray' ? 'reference' : 'drive', origin = {}) {
    if (!this.canCommitInput(epoch)) return false;
    const oversized = this.audioSizeBlock(file);
    if (oversized) {
      this.setError(oversized);
      return false;
    }
    if (role === 'reference') return this.addSoundEntry(file, epoch, origin);
    const reason = this.audioBlock(file);
    if (reason) {
      this.setError(reason);
      return false;
    }
    this.audio = { name: file.name, size: file.size, file: file, ...origin };
    this.clearError();
    this.renderAudio();
    this.renderPictures();
    this.renderMediaEmptyState();
    this.inputsChanged();
    return true;
  }

  clearAudio() {
    if (!this.audio) return;
    this.stopSlotPlayback();
    this.audio = null;
    // A start belongs to the track it was set for; the next track starts at its beginning.
    this.audioStart = 0;
    this.renderAudio();
    this.renderPictures();
    this.renderMediaEmptyState();
    this.inputsChanged();
  }

  // Move a tray sound to the Audio slot, as the soundtrack, or the soundtrack to the tray. The
  // person presses for it: a track never changes what it does on its own.
  useSoundAsDrive(id) {
    const entry = this.trayEntries.find((one) => one.id === id && one.kind === 'audio');
    if (!entry || !this.driveKind || this.audio) return;
    this.trayEntries = this.trayEntries.filter((one) => one.id !== id);
    releaseEntryUrl(entry);
    this.audio = {name: entry.name, size: entry.size, file: entry.file, resultId: entry.resultId, item: entry.item};
    this.renderAudio();
    this.renderPictures();
    this.inputsChanged();
  }

  async useDriveAsSound() {
    const audio = this.audio;
    if (!audio || !this.trayKinds.audio) return;
    const reason = this.trayKindBlock('audio');
    if (reason) {
      this.setError(reason);
      return;
    }
    this.audio = null;
    this.audioStart = 0;
    if (!(await this.addSoundEntry(audio.file, this.captureInputEpoch(), {resultId: audio.resultId, item: audio.item}))) {
      this.audio = audio;
    }
    this.renderAudio();
    this.renderPictures();
  }

  // The tray's one sound, where the mode lists no media and so takes it in the track's field.
  slotSound() {
    if (this.listsMedia || !this.trayKinds.audio) return null;
    const unused = this.unusedEntries();
    return this.trayEntries.find((entry) => entry.kind === 'audio' && !unused.has(entry.id)) || null;
  }

  // Why the mode in force does not use the soundtrack, or empty when it does.
  driveUnused() {
    if (!this.audio || this.needsClip) return '';
    if (!this.driveKind) return t('video.tray.unused', {mode: this.modeLabel, reason: t('video.audio.noDrive')});
    if (this.slotSound()) return t('video.tray.unused', {mode: this.modeLabel, reason: t('video.audio.oneTrackField')});
    return '';
  }

  async audioPayload() {
    const sound = this.slotSound();
    const audio = sound || (this.driveKind && !this.driveUnused() ? this.audio : null);
    if (!audio) return undefined;
    const payload = audio.resultId ? resultFields(audio)
      : {name: audio.name, data: base64OfBytes(new Uint8Array(await audio.file.arrayBuffer()))};
    // A mode that reads a track as a reference too, or asks for a role, as an MLX edit does, is
    // told the role. One that reads a track one way only, such as LTX with its drive, gets the
    // body it always got, and the controller applies that way.
    if (this.referenceAudio || this.audioRoles.length > 1 || this.audioRoleRequired) {
      payload.role = sound ? 'reference' : 'drive';
    }
    if (!sound && this.driveKind?.start_offset && this.audioStart > 0) {
      payload.start_seconds = this.audioStart;
    }
    return payload;
  }

  // The soundtrack plays in its own player, so a press previews the track the run will use.
  // A track that leaves the slot stops it.
  toggleSlotPlayback() {
    const file = this.audio?.file;
    if (!file) return;
    if (this.slotPlayer && !this.slotPlayer.paused) { this.stopSlotPlayback(); return; }
    this.stopSlotPlayback();
    const player = new Audio(URL.createObjectURL(file));
    this.slotPlayer = player;
    player.addEventListener('ended', () => this.stopSlotPlayback(), {once: true});
    player.addEventListener('play', () => this.paintSlotPlayback());
    player.play().catch(error => {
      this.stopSlotPlayback();
      this.setError(t('audio.error.play_failed'));
      console.warn('The soundtrack did not play:', error);
    });
  }

  stopSlotPlayback() {
    const player = this.slotPlayer;
    this.slotPlayer = null;
    if (player) {
      player.pause();
      URL.revokeObjectURL(player.src);
    }
    this.paintSlotPlayback();
  }

  slotPlaying() {
    return Boolean(this.slotPlayer && !this.slotPlayer.paused);
  }

  paintSlotPlayback() {
    const card = document.querySelector('#video-audios audio-card');
    if (card) card.playing = this.slotPlaying();
  }

  // A draft, a switch and a result each hand over a file and no length, so the length is read
  // off the file when the card shows it, once per file.
  measureAudio(file, card) {
    if (!file) return;
    if (!this.audioSeconds.has(file)) this.audioSeconds.set(file, trackSeconds(file));
    this.audioSeconds.get(file)
      .then(seconds => { if (this.audio?.file === file) card.seconds = seconds; })
      .catch(error => console.warn('The soundtrack length could not be read:', error));
  }

  renderAudio() {
    const tray = document.getElementById('video-audio-tray');
    const list = document.getElementById('video-audios');
    if (!tray || !list) return;
    this.roleChoice();
    tray.hidden = this.needsClip || !this.audio;
    // Both slots read Soundtrack. A mode that also takes audio references
    // explains the difference in the hint.
    const named = this.trayKinds.audio ? 'page.video.soundtrack' : 'page.video.audio';
    const head = tray.querySelector('.video-audio-head strong');
    const hint = tray.querySelector('.video-audio-head span');
    if (head) head.textContent = t(named);
    if (hint) hint.textContent = t(named + 'Hint');
    tray.setAttribute('aria-label', t(named));
    list.replaceChildren();
    if (!this.audio) return;
    const actions = [];
    if (this.trayKinds.audio && !this.needsClip) actions.push(this.roleButton('drive-to-sound', t('video.audio.toReference'),
      t('video.audio.toReferenceLabel', {name: this.audio.name}), {}, this.trayKindBlock('audio')));
    const card = document.createElement('audio-card');
    Object.assign(card, {name: this.audio.name, unused: this.driveUnused() || '', actions, playing: this.slotPlaying(),
      playAction: 'play-audio', removeAction: 'remove-audio', removeLabel: t('video.audio.remove', {name: this.audio.name})});
    this.measureAudio(this.audio.file, card);
    list.append(card);
    if (this.driveKind && this.driveKind.start_offset) list.append(this.trackStart());
  }

  // The button that moves a track between the tray and the Audio slot. A blocked move stays
  // pressable, so a press on a phone still says why.
  roleButton(action, text, label, dataset, reason = '') {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'video-kind-switch labeled-action';
    button.dataset.action = action;
    Object.assign(button.dataset, dataset);
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-disabled', String(Boolean(reason)));
    button.title = reason;
    button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-swap"/></svg><span class="control-label"></span>';
    button.querySelector('.control-label').textContent = text;
    return button;
  }

  // The tray sound's switch to the Audio slot, where the mode also takes a soundtrack.
  soundToDriveFor(entry) {
    if (entry.kind !== 'audio' || !this.driveKind || this.needsClip) return null;
    const reason = this.audio ? t('video.audio.oneAtATimeRemove') : '';
    return this.roleButton('sound-to-drive', t('video.audio.toDrive'), t('video.audio.toDriveLabel', {name: entry.name}),
      {entryId: entry.id}, reason);
  }

  // The older choice of the track's role. The tray and the Audio slot say the role now, each
  // in its own place, so the choice stays hidden.
  roleChoice() {
    const box = document.getElementById('video-audio-role');
    if (box) box.hidden = true;
  }

  // Where in the track the clip starts, for a soundtrack the model reads from an offset.
  trackStart() {
    const field = document.createElement('label');
    field.className = 'video-audio-start';
    const before = document.createElement('span');
    before.textContent = t('video.audio.start');
    const input = document.createElement('input');
    input.type = 'number';
    input.id = 'video-audio-start';
    input.min = '0';
    input.step = '0.1';
    input.inputMode = 'decimal';
    input.value = String(this.audioStart || 0);
    input.addEventListener('input', () => { this.audioStart = Number(input.value) || 0; this.inputsChanged(); });
    const after = document.createElement('span');
    after.textContent = t('video.audio.startUnit');
    field.append(before, input, after);
    return field;
  }

  selectReference(id) {
    if (!this.imageReferences.some(function (reference) { return reference.id === id; })) return;
    this.selectedReferenceId = id;
    this.renderImageReferences();
  }

  setFrameLimit(frameCount) {
    if (!Number.isInteger(frameCount) || frameCount < 1) return 0;
    const changed = this.frameLimit !== frameCount;
    this.frameLimit = frameCount;
    const lastFrame = frameCount - 1;
    const frameOf = (reference) => (Number.isInteger(reference.frameIndex) ? reference.frameIndex : 0);
    // A picture past the new end takes the last frame. A picture in its way steps back one
    // frame, and so on down the rail, so the pictures keep their order and one frame each: the
    // picture that ended the clip still ends it. A picture that does not move sets no limit, so
    // pictures that already share a frame stay as they are.
    const targets = new Map();
    let ceiling = lastFrame;
    this.imageReferences
      .map((reference, position) => ({reference, position}))
      .sort((a, b) => frameOf(b.reference) - frameOf(a.reference) || b.position - a.position)
      .forEach(({reference}) => {
        const frame = Math.max(0, Math.min(frameOf(reference), ceiling));
        if (frame === frameOf(reference)) {
          ceiling = lastFrame;
          return;
        }
        targets.set(reference.id, frame);
        ceiling = frame - 1;
      });
    this.imageReferences = this.imageReferences.map((reference) =>
      (targets.has(reference.id) ? {...reference, frameIndex: targets.get(reference.id)} : reference));
    if (this.keyframesAtEnds) this.imageReferences = this.imageReferences.map((reference) =>
      (reference.frameIndex === 0 ? reference : {...reference, frameIndex: lastFrame}));
    // A locked rail (an ending frame) follows the new length rather than keeping the old end.
    if (this.lockedFrame !== null) {
      const pinned = Math.min(lastFrame, this.lockedFrame);
      this.imageReferences = this.imageReferences.map((reference) => ({...reference, frameIndex: pinned}));
    }
    const movedReferences = targets.size;
    // Every chip's x depends on the length, so a new length redraws even with no clamp.
    if (movedReferences || changed) this.renderImageReferences();
    return movedReferences;
  }

  setModelCapabilities(capabilities) {
    this.outputFrameRate = capabilities.frame_rate;
    this.maxReferences = capabilities.max_references;
    // The size caps the server enforces. The page refuses past them before the upload, so a
    // refused track or clip never crosses the wire.
    this.maxAudioMegabytes = Number.isFinite(capabilities.max_audio_megabytes)
      ? capabilities.max_audio_megabytes : null;
    this.maxClipMegabytes = Number.isFinite(capabilities.max_clip_megabytes)
      ? capabilities.max_clip_megabytes : null;
    this.maxMediaMegabytes = Number.isFinite(capabilities.max_media_megabytes)
      ? capabilities.max_media_megabytes : null;
    this.minReferenceStrength = capabilities.min_reference_strength;
    this.maxReferenceStrength = capabilities.max_reference_strength;
    this.referenceStrengthStep = capabilities.reference_strength_step;
    this.defaultReferenceStrength = capabilities.default_reference_strength;
    this.supportsSeed = capabilities.min_seed !== null && capabilities.max_seed !== null;
    this.imageReferences = this.imageReferences.map((reference) => ({
      ...reference,
      strength: this.normalizeReferenceStrength(reference.strength),
    }));
    this.renderImageReferences();
    // The page sets these from the mode too, but its first pass runs before this element
    // upgrades. Pictures are a Generate input, and an edit hides them by `needsClip`.
    this.setPictureRules((capabilities.modes || []).find((mode) => mode.id === 'generate') || {});
  }

  normalizeReferenceStrength(value) {
    const strength = Number.isFinite(value) ? value : this.defaultReferenceStrength;
    if (this.minReferenceStrength === null || this.maxReferenceStrength === null) return strength;
    return Math.min(this.maxReferenceStrength, Math.max(this.minReferenceStrength, strength));
  }

  setReferenceStrength(id, control) {
    const reference = this.imageReferences.find((item) => item.id === id);
    if (!reference) return;
    reference.strength = Number(control.value);
    control.nextElementSibling.textContent = reference.strength.toFixed(2);
  }

  renderImageReferences() {
    const list = document.getElementById('video-references');
    const count = document.getElementById('video-reference-count');
    if (!list || !count) return;
    count.textContent = plural(this.imageReferences.length, t('video.reference.count'));
    list.replaceChildren();
    const busy = this.importingImage ? importBusyTile(this.importingImage) : null;
    if (!this.imageReferences.length) {
      this.railWidth = 0;
      if (busy) list.append(busy);
      this.renderMediaEmptyState();
      if (this.picturesWithKeyframes) this.renderPictures();
      return;
    }
    // The tray is hidden until it has a picture, and a hidden box has no width. Unhide it
    // before the rail is measured, or every chip would land on the left edge.
    const tray = document.getElementById('video-reference-tray');
    if (tray) tray.hidden = false;
    const rail = document.createElement('div');
    rail.className = 'video-keyframe-rail';
    rail.id = 'video-reference-rail';
    rail.setAttribute('role', 'group');
    rail.setAttribute('aria-label', t('video.reference.rail'));
    if (this.lockedFrame !== null) rail.classList.add('locked');
    const scale = document.createElement('div');
    scale.className = 'video-keyframe-scale';
    scale.setAttribute('aria-hidden', 'true');
    this.scaleTimes().forEach((seconds) => {
      const label = document.createElement('span');
      label.textContent = formatTime(seconds);
      scale.append(label);
    });
    const line = document.createElement('div');
    line.className = 'video-keyframe-line';
    const lanes = document.createElement('div');
    lanes.className = 'video-keyframe-lanes';
    const caption = document.createElement('p');
    caption.className = 'video-reference-actions';
    rail.append(scale, line, lanes, caption);
    this.imageReferences.forEach((reference) => lanes.append(this.referenceSlot(reference)));
    list.append(rail);
    const unused = this.keyframesUnused();
    if (unused) {
      const note = document.createElement('p');
      note.className = 'video-tray-unused';
      note.textContent = unused + ' ';
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'text-btn video-tray-remove-unused';
      button.dataset.action = 'remove-unused-inputs';
      button.textContent = t('video.tray.removeUnused');
      note.append(button);
      list.append(note);
    }
    list.classList.toggle('unused', Boolean(unused));
    if (this.numberedKeyframes) list.append(this.keyframeLabels());
    if (busy) list.append(busy);
    this.railWidth = rail.clientWidth;
    this.layoutReferenceRail(rail, line, lanes, caption);
    this.renderMediaEmptyState();
    // Where keyframes sit beside pictures, the pictures' numbers start after them.
    if (this.picturesWithKeyframes) this.renderPictures();
  }

  // The ids a plan body lists, in the order the plan names them: the source, the keyframes, the
  // tray's entries the run sends, then a track sent in the track's field. `media` is the list
  // the run's references carry, which `requestEntries` builds.
  planOrder(source, keyframes) {
    const sound = this.slotSound();
    return {source, keyframes: keyframes.map((reference) => reference.id),
      media: this.sentEntries().map((entry) => entry.id), track: sound ? sound.id : null};
  }

  // What makes two plan answers different forms, beyond the label order: the source clip and
  // the geometry the run reads from it, and whether each listed clip carries its own sound.
  // A plan for a form with another source names another clip and prices another run.
  planSignature(order) {
    const sound = this.slotSound();
    return JSON.stringify({
      order,
      source: this.sourceIdentity(),
      media: this.sentEntries().map((entry) => [entry.id, entry.kind,
        entry.kind === 'video' && entry.withSound && this.takesClipSound() ? 1 : 0]),
      track: sound ? [sound.id, sound.kind] : null,
    });
  }

  // The clip a source or an edit run would send, with the facts its geometry comes from.
  sourceIdentity() {
    if (!this.takesClip) return '';
    const clip = this.clips.find((one) => one.id === this.editTargetId);
    if (!clip) return '';
    return [clip.id, clip.name || '', clip.size || 0, clip.width || 0, clip.height || 0,
      Number(clip.duration || 0).toFixed(3), clip.hasAudio === true ? 1 : clip.hasAudio === false ? 0 : ''].join(':');
  }

  // The tray's entries the run sends: the ones the mode in force uses, in the tray's order. A
  // sound the mode takes in the track's field goes there instead.
  sentEntries() {
    const unused = this.unusedEntries();
    const sound = this.slotSound();
    return this.trayEntries.filter((entry) => !unused.has(entry.id) && entry !== sound);
  }

  // Take the plan's labels for the order it was sent, and move the prompt's labels with their
  // entries. A plan whose kinds do not line up with the order sent names nothing: the tray waits
  // for the next answer rather than guessing.
  setPlanLabels(order, labelled, notes = []) {
    const kinds = new Map(this.trayEntries.map((entry) => [entry.id, entry.kind]));
    const media = order.media.slice();
    const keyframes = order.keyframes.slice();
    const next = new Map();
    let matched = true;
    (labelled || []).forEach((one) => {
      let id = null;
      if (one.kind === 'source') id = order.source ? SOURCE_ENTRY : null;
      else if (one.kind === 'keyframe') id = keyframes.shift() ?? null;
      else if (one.kind === 'track') id = order.track;
      else {
        id = media.shift() ?? null;
        if (id && kinds.get(id) !== one.kind) id = null;
      }
      if (id === null) matched = false;
      else next.set(id, one.labels);
    });
    if (!matched) {
      this.setPlanError(t('video.tray.labelMismatch'));
      return false;
    }
    const prompt = document.getElementById('video-prompt');
    const previous = this.planLabels;
    this.planLabels = next;
    // Drafts snapshot the form synchronously on input. Save the new owners
    // with their new text, or a reload applies a reorder twice.
    if (prompt && JSON.stringify([...previous]) !== JSON.stringify([...next])) {
      const {text, flagged} = relabelPrompt(prompt.value, previous, next, this.labelFlags);
      if (previous.size) this.labelFlags = flagged;
      if (text !== prompt.value) {
        prompt.value = text;
        prompt.dispatchEvent(new Event('input', {bubbles: true}));
      } else this.inputsChanged();
    }
    this.labelNotes = notes || [];
    this.planError = '';
    this.renderLabels();
    return true;
  }

  // The plan refused the form as it stands. The tray keeps the last labels and says why.
  setPlanError(message) {
    this.planError = message || '';
    this.renderPictureHint();
  }

  renderLabels() {
    updateTrayLabels(document.getElementById('video-pictures'), this.trayEntries, this.planLabels);
    this.renderPictureHint();
    const keyframeRow = this.referencesPanel?.querySelector('.video-keyframe-labels');
    if (keyframeRow) {
      const next = this.keyframeLabels();
      if (!keyframeRow.isEqualNode(next)) keyframeRow.replaceWith(next);
    }
    this.renderSourceVideos();
  }

  // A model that numbers its keyframes as pictures names each one in the prompt the same way,
  // in the order the request lists them.
  // Whether the prompt names the keyframes as <Picture n>, as the plan's labels do.
  keyframesNumbered() {
    return this.numberedKeyframes && (this.numberedKeyframesBesidePictures || !this.sentEntries().length);
  }

  keyframeLabels() {
    const row = document.createElement('div');
    row.className = 'video-keyframe-labels';
    row.hidden = !this.keyframesNumbered();
    // The plan names each keyframe the run numbers; one it names none of carries no button.
    this.imageReferences.forEach((reference) => {
      (this.planLabels.get(reference.id) || []).forEach((label) => row.append(labelButton(label, reference.name)));
    });
    return row;
  }

  // One picture through the import, with its busy tile in the tray until it is read.
  async importImage(file) {
    this.importingImage = file.name;
    this.renderImageReferences();
    try {
      return await readImageFile(file);
    } finally {
      this.importingImage = null;
      this.renderImageReferences();
    }
  }

  // Removal belongs to the selected reference, so nearby chips keep separate targets.
  referenceSlot(reference) {
    const slot = document.createElement('div');
    slot.className = 'video-reference-slot';
    slot.dataset.referenceId = reference.id;
    if (reference.id === this.selectedReferenceId) slot.classList.add('selected');
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'video-reference';
    if (reference.id === this.selectedReferenceId) chip.classList.add('selected');
    chip.dataset.action = 'select-reference';
    chip.dataset.referenceId = reference.id;
    chip.setAttribute('aria-pressed', String(reference.id === this.selectedReferenceId));
    chip.setAttribute('aria-label', t('video.reference.selectAt', {
      name: reference.name,
      time: formatTime(this.referenceTime(reference.frameIndex)),
    }));
    const image = document.createElement('img');
    image.src = reference.src;
    image.alt = '';
    image.draggable = false;
    chip.append(image);
    slot.append(chip);
    return slot;
  }

  layoutReferenceRail(rail, line, lanes, caption) {
    const width = rail.clientWidth;
    const chip = 30;
    const laneHeight = chip + 8;
    line.replaceChildren();
    this.renderReferenceCaption(caption);
    if (!width) {
      // A hidden workspace has no width. Every slot waits at the start until the observer
      // sees the box and draws again.
      Array.from(lanes.children).forEach((slot) => {
        slot.style.left = '0px';
        slot.style.top = '0px';
      });
      lanes.style.height = chip + 'px';
      return;
    }
    const spans = [[], []];
    const placements = [];
    this.sortedReferences().forEach((reference) => {
      const trueX = this.railX(reference.frameIndex, width);
      const choice = this.nearestLane(spans, trueX, width);
      if (!choice) return;
      spans[choice.lane].push({left: choice.x, right: choice.x + chip});
      placements.push({reference, lane: choice.lane, x: choice.x, trueX});
    });
    let laneCount = 1;
    placements.forEach((placement) => {
      const slot = Array.from(lanes.children)
        .find((child) => child.dataset.referenceId === placement.reference.id);
      if (!slot) return;
      slot.style.left = placement.x + 'px';
      slot.style.top = placement.lane * laneHeight + 'px';
      laneCount = Math.max(laneCount, placement.lane + 1);
      const marker = document.createElement('span');
      marker.className = 'video-keyframe-marker';
      if (placement.reference.id === this.selectedReferenceId) marker.classList.add('selected');
      marker.style.left = placement.trueX + chip / 2 - 1 + 'px';
      marker.setAttribute('aria-hidden', 'true');
      line.append(marker);
    });
    lanes.style.height = (laneCount - 1) * laneHeight + chip + 'px';
  }

  // A chip keeps its true x when that space is free. Otherwise it moves to the closest free
  // space in either lane, so every picture stays visible and can be selected.
  nearestLane(spans, trueX, width) {
    let best = null;
    spans.forEach((laneSpans, lane) => {
      const x = this.nearestFreeX(laneSpans, trueX, width);
      if (x === null) return;
      const distance = Math.abs(x - trueX);
      if (!best || distance < best.distance) best = {lane, x, distance};
    });
    if (best) return best;
    return {lane: 0, x: Math.min(Math.max(0, trueX), Math.max(0, width - 30)), distance: 0};
  }

  nearestFreeX(spans, x, width) {
    const chip = 30;
    const gap = 4;
    const gaps = [];
    let cursor = 0;
    [...spans].sort((a, b) => a.left - b.left).forEach((span) => {
      if (cursor + chip <= span.left) gaps.push([cursor, span.left]);
      cursor = Math.max(cursor, span.right + gap);
    });
    if (cursor + chip <= width) gaps.push([cursor, width]);
    let best = null;
    gaps.forEach(([left, right]) => {
      const position = Math.min(Math.max(x, left), right - chip);
      if (best === null || Math.abs(position - x) < Math.abs(best - x)) best = position;
    });
    return best;
  }

  sortedReferences() {
    return this.imageReferences
      .map((reference, order) => ({reference, order}))
      .sort((a, b) => a.reference.frameIndex - b.reference.frameIndex || a.order - b.order)
      .map((entry) => entry.reference);
  }

  renderReferenceCaption(caption) {
    const selected = this.imageReferences.find((reference) => reference.id === this.selectedReferenceId);
    if (!selected) {
      caption.textContent = this.lockedFrame !== null
        ? t('video.reference.locked') : t('video.reference.hint');
      return;
    }
    const name = document.createElement('span');
    name.className = 'video-reference-caption';
    name.textContent = t('video.reference.caption', {
      name: selected.name,
      time: formatTime(this.referenceTime(selected.frameIndex)),
      frame: selected.frameIndex,
    });
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'video-reference-remove labeled-action icon-only';
    remove.dataset.action = 'remove-reference';
    remove.dataset.referenceId = selected.id;
    remove.setAttribute('aria-label', t('video.reference.remove', {name: selected.name}));
    remove.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-x"/></svg><span class="control-label"></span>';
    remove.querySelector('.control-label').textContent = t('ui.action.remove');
    const actions = this.needsClip || !this.picturesWithKeyframes ? [] : [this.switchButton(selected, true)];
    caption.replaceChildren(name, ...actions, remove);
  }

  // A blocked switch stays pressable, so a press on a phone, which has no hover, still says why.
  switchButton(image, toPicture) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'video-kind-switch labeled-action';
    button.dataset.action = toPicture ? 'keyframe-to-picture' : 'picture-to-keyframe';
    if (toPicture) button.dataset.referenceId = image.id;
    else button.dataset.pictureId = image.id;
    const reason = this.switchBlock(image.id, toPicture);
    button.setAttribute('aria-disabled', String(Boolean(reason)));
    button.title = reason;
    button.setAttribute('aria-label', t(toPicture ? 'video.reference.toPictureLabel' : 'video.picture.toKeyframeLabel',
      {name: image.name}));
    button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-swap"/></svg><span class="control-label"></span>';
    button.querySelector('.control-label').textContent = t(toPicture ? 'video.reference.toPicture' : 'video.picture.toKeyframe');
    return button;
  }

  railLimit() {
    if (Number.isInteger(this.frameLimit) && this.frameLimit >= 2) return this.frameLimit;
    const highest = this.imageReferences.reduce(
      (top, reference) => Math.max(top, Number.isInteger(reference.frameIndex) ? reference.frameIndex : 0), 0);
    return Math.max(2, highest + 1);
  }

  referenceTime(frame) {
    const rate = Number(this.outputFrameRate) > 0 ? Number(this.outputFrameRate) : 24;
    return frame / rate;
  }

  scaleTimes() {
    const last = this.railLimit() - 1;
    return [0, Math.floor(last / 2), last].map((frame) => this.referenceTime(frame));
  }

  railX(frame, width) {
    const last = this.railLimit() - 1;
    const ratio = last > 0 ? Math.min(1, Math.max(0, frame / last)) : 0;
    return ratio * Math.max(0, width - 30);
  }

  frameAtCenter(center, width) {
    const last = this.railLimit() - 1;
    const span = width - 30;
    if (last < 1 || span <= 0) return 0;
    const ratio = Math.min(1, Math.max(0, (center - 15) / span));
    return Math.round(ratio * last);
  }

  referenceSlotFor(id) {
    return Array.from(this.referencesPanel?.querySelectorAll('.video-reference-slot') || [])
      .find((slot) => slot.dataset.referenceId === id) || null;
  }

  focusReference(id) {
    const chip = Array.from(this.referencesPanel?.querySelectorAll('.video-reference') || [])
      .find((element) => element.dataset.referenceId === id);
    chip?.focus();
  }

  referencesUseFrame(frame, exceptId) {
    return this.imageReferences.some(
      (reference) => reference.id !== exceptId && reference.frameIndex === frame);
  }

  // One door for every move. The rail reports the refusal, and the caller decides whether to
  // redraw (a refused drag snaps back) or just restore focus (a refused key press).
  assignReferenceFrame(id, frame) {
    const reference = this.imageReferences.find((item) => item.id === id);
    if (!reference) return false;
    const last = this.railLimit() - 1;
    let target = Math.min(last, Math.max(0, frame));
    if (this.keyframesAtEnds) target = target * 2 < last ? 0 : last;
    if (target === reference.frameIndex) return true;
    if (this.referencesUseFrame(target, id)) {
      this.setError(t('video.reference.taken', {
        frame: target, time: formatTime(this.referenceTime(target)),
      }));
      return false;
    }
    this.imageReferences = this.imageReferences.map(
      (item) => (item.id === id ? {...item, frameIndex: target} : item));
    // Moving a picture picks it, so the caption names the one the person just placed.
    this.selectedReferenceId = id;
    this.renderImageReferences();
    this.inputsChanged();
    return true;
  }

  setRailCaption(id, frame) {
    const caption = this.referencesPanel?.querySelector('.video-reference-caption');
    const reference = this.imageReferences.find((item) => item.id === id);
    if (!caption || !reference) return;
    caption.textContent = t('video.reference.caption', {
      name: reference.name,
      time: formatTime(this.referenceTime(frame)),
      frame,
    });
  }

  // The free frame farthest from every placed picture, frame 0 when there is none, or null
  // when every frame holds one.
  spreadReferenceFrame() {
    const used = this.imageReferences.map((reference) => reference.frameIndex).filter(Number.isInteger);
    if (!used.length) return 0;
    let best = null;
    let bestGap = 0;
    for (let frame = 0; frame < this.railLimit(); frame += 1) {
      const gap = Math.min(...used.map((taken) => Math.abs(taken - frame)));
      if (gap > bestGap) {
        best = frame;
        bestGap = gap;
      }
    }
    return best;
  }

  // On a model that takes keyframes only at the ends: the end nearer the preferred frame, the
  // other end when that one is taken, or null when both are.
  freeEndFrame(preferred) {
    const last = this.railLimit() - 1;
    const near = preferred * 2 < last ? 0 : last;
    const far = near === 0 ? last : 0;
    if (!this.referencesUseFrame(near)) return near;
    return this.referencesUseFrame(far) ? null : far;
  }

  // Every keyframe off frame 0 goes to the last frame, so a longer clip keeps its last frame
  // at the end. Two keyframes between the ends keep their order.
  moveKeyframesToEnds() {
    const last = this.railLimit() - 1;
    const sorted = this.sortedReferences();
    if (sorted.length === 1) {
      const [only] = sorted;
      this.imageReferences = [{...only, frameIndex: only.frameIndex * 2 < last ? 0 : last}];
    } else if (sorted.length > 1) {
      // Only two ends exist. The keyframes between them go to the back of the list with their
      // own frames, so the caller's trim to the model's limit removes them, and names them.
      const first = {...sorted[0], frameIndex: 0};
      const final = {...sorted[sorted.length - 1], frameIndex: last};
      this.imageReferences = [first, final, ...sorted.slice(1, -1)];
    }
    this.renderImageReferences();
  }

  freeReferenceFrame(preferred) {
    const limit = this.railLimit();
    const used = new Set(this.imageReferences.map((reference) => reference.frameIndex));
    const start = Math.min(limit - 1, Math.max(0, preferred));
    for (let distance = 0; distance < limit; distance += 1) {
      const right = start + distance;
      const left = start - distance;
      if (right < limit && !used.has(right)) return right;
      if (distance && left >= 0 && !used.has(left)) return left;
    }
    return null;
  }

  // A picture dropped on the rail lands at the drop frame, or the nearest free one, and the
  // files after it take the next free frames to the right.
  async addImageFilesAtRail(files, startFrame) {
    const epoch = this.captureInputEpoch();
    if (!this.canCommitInput(epoch)) return;
    let next = startFrame;
    let firstId = null;
    for (const file of files) {
      if (!this.canCommitInput(epoch)) return;
      if (this.maxReferences !== null && this.imageReferences.length >= this.maxReferences) {
        this.setError(this.maxReferences === 0
          ? t('video.reference.none')
          : plural(this.maxReferences, t('video.reference.max')));
        return;
      }
      if (this.lockedFrame !== null && this.referencesUseFrame(this.lockedFrame, null)) {
        this.setError(t('video.reference.taken', {
          frame: this.lockedFrame, time: formatTime(this.referenceTime(this.lockedFrame)),
        }));
        return;
      }
      const frame = this.lockedFrame !== null ? this.lockedFrame : this.freeReferenceFrame(next);
      if (frame === null) {
        this.setError(t('video.reference.noRoom'));
        return;
      }
      try {
        const imported = await this.importImage(file);
        if (!this.canCommitInput(epoch)) return;
        if (!imported) continue;
        const src = studioImageDataUrl(imported.b64);
        const id = 'video-ref-' + nextClipId++;
        this.addImageReference({
          id: id,
          name: file.name,
          src: src,
          base64: imported.b64,
          frameIndex: frame,
        }, epoch);
        if (!this.imageReferences.some((reference) => reference.id === id)) continue;
        if (firstId === null) firstId = id;
        next = frame + 1;
      } catch (error) {
        if (!this.canCommitInput(epoch)) return;
        this.setError(t('video.error.imageAdd', {error: error.message}));
        return;
      }
    }
    if (firstId) {
      // The picture just dropped is the one in hand, so its frame is on the caption.
      this.selectedReferenceId = firstId;
      this.renderImageReferences();
    }
  }

  droppedImages(event) {
    return Array.from(event.dataTransfer?.files || []).filter(isImageFile);
  }

  onRailDragOver(event) {
    // A drag carries no file list until the drop, so the claim reads the types.
    if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return;
    event.preventDefault();
    this.referencesPanel?.classList.add('drop-over');
  }

  onRailDragLeave(event) {
    if (event.relatedTarget instanceof Node && this.referencesPanel?.contains(event.relatedTarget)) return;
    this.referencesPanel?.classList.remove('drop-over');
  }

  onRailDrop(event) {
    const images = this.droppedImages(event);
    if (!images.length) return;
    event.preventDefault();
    this.referencesPanel?.classList.remove('drop-over');
    const rail = this.referencesPanel?.querySelector('.video-keyframe-rail');
    if (!rail) return;
    const rect = rail.getBoundingClientRect();
    const frame = this.frameAtCenter(event.clientX - rect.left, rect.width);
    this.addImageFilesAtRail(images, this.lockedFrame !== null ? this.lockedFrame : frame);
  }

  onRailResize() {
    if (!this.referencesPanel || !this.imageReferences.length) return;
    const rail = this.referencesPanel.querySelector('.video-keyframe-rail');
    if (rail && rail.clientWidth === this.railWidth) return;
    this.renderImageReferences();
  }

  onReferencePointerDown(event) {
    if (event.button !== 0 || this.lockedFrame !== null) return;
    const chip = event.target instanceof Element ? event.target.closest('.video-reference') : null;
    if (!chip || event.target.closest('.video-reference-remove')) return;
    if (!this.canCommitInput(this.captureInputEpoch())) return;
    const rail = chip.closest('.video-keyframe-rail');
    const reference = this.imageReferences.find((item) => item.id === chip.dataset.referenceId);
    if (!rail || !reference) return;
    const width = rail.clientWidth;
    const rect = rail.getBoundingClientRect();
    const center = rect.left + this.railX(reference.frameIndex, width) + 15;
    event.preventDefault();
    chip.classList.add('dragging');
    this.referenceDrag = {
      id: reference.id,
      origin: reference.frameIndex,
      frame: reference.frameIndex,
      grab: event.clientX - center,
      left: rect.left,
      width,
    };
    chip.setPointerCapture?.(event.pointerId);
  }

  onReferencePointerMove(event) {
    const drag = this.referenceDrag;
    if (!drag) return;
    const frame = this.frameAtCenter(event.clientX - drag.left - drag.grab, drag.width);
    drag.frame = frame;
    const slot = this.referenceSlotFor(drag.id);
    if (slot) slot.style.left = this.railX(frame, drag.width) + 'px';
    this.setRailCaption(drag.id, frame);
  }

  onReferencePointerUp() {
    const drag = this.referenceDrag;
    if (!drag) return;
    this.referenceDrag = null;
    const slot = this.referenceSlotFor(drag.id);
    slot?.querySelector('.video-reference')?.classList.remove('dragging');
    if (drag.frame === drag.origin) {
      // A press without a move picks the picture. Doing it here keeps the pick off the
      // click, which can land on a chip a redraw has already replaced.
      this.selectReference(drag.id);
      this.focusReference(drag.id);
      return;
    }
    // A refused move leaves the picture where it was; the rail is redrawn to say so.
    if (!this.assignReferenceFrame(drag.id, drag.frame)) this.renderImageReferences();
    this.focusReference(drag.id);
  }

  // Arrow keys step one frame, eight with Shift. Home and End jump to the ends. The page's
  // global handler steps the clip on an arrow, so this one must answer before it.
  onReferenceKeydown(event) {
    const chip = event.target instanceof Element ? event.target.closest('.video-reference') : null;
    if (!chip || this.lockedFrame !== null) return;
    const reference = this.imageReferences.find((item) => item.id === chip.dataset.referenceId);
    if (!reference) return;
    const step = event.shiftKey ? 8 : 1;
    let frame = null;
    if (this.keyframesAtEnds && event.key === 'ArrowLeft') frame = 0;
    else if (this.keyframesAtEnds && event.key === 'ArrowRight') frame = this.railLimit() - 1;
    else if (event.key === 'ArrowLeft') frame = reference.frameIndex - step;
    else if (event.key === 'ArrowRight') frame = reference.frameIndex + step;
    else if (event.key === 'Home') frame = 0;
    else if (event.key === 'End') frame = this.railLimit() - 1;
    else return;
    event.preventDefault();
    this.assignReferenceFrame(reference.id, frame);
    this.focusReference(reference.id);
  }

  // A mode that pins its look image (Layout to Render pins frame 0) holds every picture on
  // that frame. Leaving such a mode unlocks the rail and keeps the picture where it is.
  lockReferenceFrame(value) {
    const locked = Number.isInteger(value) ? value : null;
    if (locked === this.lockedFrame) return;
    this.lockedFrame = locked;
    if (locked !== null) {
      const last = this.railLimit() - 1;
      const target = Math.min(last, Math.max(0, locked));
      this.imageReferences = this.imageReferences.map((reference) => ({...reference, frameIndex: target}));
    }
    this.renderImageReferences();
  }

  renderSourceVideos() {
    const list = document.getElementById('video-source-list');
    const count = document.getElementById('video-source-count');
    if (!list || !count) return;
    // An explicit edit target can be an upload or a generated clip from the gallery.
    const sources = this.shownClips();
    count.textContent = plural(sources.length, t('video.source.count'));
    list.replaceChildren();
    if (!sources.length) {
      this.renderMediaEmptyState();
      return;
    }
    sources.forEach((clip) => {
      const item = document.createElement('div');
      item.className = 'video-source-item';
      // The highlight covers the whole row, the delete button included. It sat on the
      // select alone, and that button is a column beside it, so the colour stopped short.
      if (clip.id === this.selectedClipId) item.classList.add('selected');
      const select = document.createElement('button');
      select.type = 'button';
      select.className = 'video-source';
      select.dataset.action = 'select-clip';
      select.dataset.clipId = clip.id;
      select.setAttribute('aria-label', t('video.source.select', {name: clip.name}));
      select.setAttribute('aria-pressed', String(clip.id === this.selectedClipId));
      const thumbnail = document.createElement('span');
      thumbnail.className = 'video-source-thumb';
      if (clip.thumbnailUrl) {
        const picture = document.createElement('img');
        picture.src = clip.thumbnailUrl;
        picture.alt = '';
        thumbnail.append(picture);
      } else {
        thumbnail.textContent = t('video.mark.video');
      }
      const name = document.createElement('span');
      name.className = 'video-source-name';
      name.textContent = clip.name;
      const duration = document.createElement('span');
      duration.className = 'video-source-duration';
      duration.textContent = clip.duration ? formatTime(clip.duration) : t('video.source.loading');
      const picture = document.createElement('span');
      picture.className = 'video-source-picture';
      picture.append(thumbnail);
      select.append(picture, name, duration);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'video-source-remove';
      remove.dataset.action = 'clear-edit-target';
      remove.dataset.clipId = clip.id;
      remove.setAttribute('aria-label', t('video.source.remove', {name: clip.name}));
      remove.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-x"/></svg>';
      item.append(select, remove);
      list.append(item);
      // The first frame of an added video, once its metadata lets the element seek.
      if (!clip.thumbnailUrl && !clip.thumbnailError) this.createThumbnail(clip);
      // Whether the source carries sound decides the plan's labels on a mode that names it.
      if (clip.hasAudio === undefined && (clip.file || clip.mp4Blob)) this.readSourceSound(clip);
    });
    // A mode that names its source clip in the prompt offers the name, as it does a picture's.
    if (this.sourceLabel) list.append(this.sourceLabels(sources[0]));
    this.renderMediaEmptyState();
  }

  readSourceSound(clip) {
    clip.hasAudio = null;
    clipHasSound(clip.file || clip.mp4Blob).then((sound) => {
      clip.hasAudio = sound;
      this.inputsChanged();
    }).catch(() => { clip.hasAudio = null; });
  }

  sourceLabels(clip) {
    const row = document.createElement('div');
    row.className = 'video-source-labels';
    // The plan's names for the source: <Video 1>, and <Audio 1> before it where the run hands
    // the model the source's sound.
    (this.planLabels.get(SOURCE_ENTRY) || []).forEach((label) => row.append(labelButton(label, clip.name)));
    return row;
  }

  // What the slot lists: every source clip in Generate, and the edit's one target in Edit.
  // The empty state is drawn from this same list, because the two must agree: it used to ask
  // for a source clip, so an edit whose target was a generated clip drew its row into a group
  // this function then hid, and the panel said Add the clip to edit over a clip in hand.
  shownClips() {
    // Generate takes images; a clip is an edit input and nothing else. The clip panel exists
    // only where the mode reads it.
    if (!this.needsClip) return [];
    return this.clips.filter((clip) => clip.id === this.editTargetId);
  }

  renderMediaEmptyState() {
    const sourceGroup = document.getElementById('video-source-group');
    const referenceTray = document.getElementById('video-reference-tray');
    const emptyState = document.getElementById('video-media-empty');
    if (!sourceGroup || !referenceTray || !emptyState) return;
    const hasClips = this.shownClips().length > 0;
    // An edit takes no image references, so one left from Generate stays out of its panel.
    // Keyframes show wherever they are held, so a mode that takes none shows them marked.
    const hasReferences = this.imageReferences.length > 0 || Boolean(this.importingImage);
    const hasAudio = !this.needsClip && Boolean(this.audio);
    // The tray shows wherever it holds entries, so an entry the mode does not use stays in sight.
    const hasPictures = this.trayEntries.length > 0 || Boolean(this.importingPicture);
    sourceGroup.hidden = !hasClips;
    referenceTray.hidden = !hasReferences;
    emptyState.hidden = hasClips || hasReferences || hasAudio || hasPictures;
    this.renderKindChoice();
  }

  requestPayload(settings) {
    return {
      // Which mode the form is in, and what an edit carries: the adapter, how hard it is
      // applied, and the clip it changes. A generate run sends the mode alone.
      mode: settings.mode || 'generate',
      adapter: settings.adapter || '',
      adapter_strength: settings.adapterStrength,
      clip: settings.clip,
      audio: settings.audio,
      prompt: settings.prompt,
      backend: settings.backend,
      request_id: settings.requestId,
      width: settings.width,
      height: settings.height,
      num_frames: settings.numFrames,
      frame_rate: settings.frameRate,
      seed: settings.seed,
      // The backend enhances new prompts and recognizes exact native Rewrite outputs.
      enhance: true,
      fast_mode: Boolean(settings.fastMode),
      include_audio: (settings.mode || 'generate') !== 'generate' || settings.includeAudio !== false,
      loras: Array.isArray(settings.loras) ? settings.loras : [],
      // A mode that takes no image references sends none, whatever the generate form left
      // behind: references are a generate input, and the clip is the edit's.
      references: settings.maxReferences > 0 ? this.imageReferences.map(function (reference) {
        const media = reference.resultId ? resultFields(reference) : {name: reference.name, image: reference.base64};
        return {...media, frame_index: reference.frameIndex, strength: reference.strength};
      }) : [],
      // In the tray's order, which is the order the prompt numbers them.
      pictures: settings.maxPictures > 0 && !this.listsClipsOrSounds()
        ? this.sentEntries().filter((entry) => entry.kind === 'picture')
          .map((picture) => (picture.resultId ? resultFields(picture) : {name: picture.name, image: picture.base64})) : [],
    };
  }

  // Whether the run lists a clip or a sound beside the pictures. Then every tray entry goes in
  // `references`, in the tray's order, which is the order the model numbers them. A tray of
  // pictures alone keeps the `pictures` field it always sent.
  listsClipsOrSounds() {
    return this.listsMedia && this.sentEntries().some((entry) => entry.kind !== 'picture');
  }

  // The tray's entries as the run's `references` entries, with their bytes read now. A clip or a
  // sound the studio made goes by its result id while the studio holds it.
  async listedReferences() {
    if (!this.listsClipsOrSounds()) return [];
    return Promise.all(this.sentEntries().map(async (entry) => {
      if (entry.kind === 'picture') {
        return entry.resultId ? {kind: 'picture', ...resultFields(entry)} : {kind: 'picture', name: entry.name, image: entry.base64};
      }
      // A result goes by its id, with no name or bytes, and the studio reads it.
      const body = entry.resultId ? {kind: entry.kind, ...resultFields(entry)}
        : {kind: entry.kind, name: entry.name, data: base64OfBytes(new Uint8Array(await entry.file.arrayBuffer()))};
      if (entry.kind === 'video') body.with_sound = Boolean(entry.withSound && this.takesClipSound());
      return body;
    }));
  }

  // The same entries as a plan reads them: their kind and what the page knows of them, no bytes.
  plannedReferences() {
    if (!this.listsClipsOrSounds()) return [];
    return this.sentEntries().map((entry) => {
      const facts = {kind: entry.kind};
      // The plan counts the bytes of what the run will send; a result is read on the server.
      if (entry.resultId) facts.result_id = entry.resultId;
      else if (entry.size) facts.bytes = entry.size;
      if (entry.seconds) facts.seconds = Number(entry.seconds.toFixed(3));
      if (entry.kind !== 'audio' && entry.width && entry.height) Object.assign(facts, {width: entry.width, height: entry.height});
      if (entry.kind === 'video') {
        facts.with_sound = Boolean(entry.withSound && this.takesClipSound());
        if (entry.hasAudio !== null && entry.hasAudio !== undefined) facts.has_audio = entry.hasAudio;
      }
      return facts;
    });
  }

  clearError() {
    this.error = '';
  }

  // A failure goes to the toast host, the page's one surface for it: the inline paragraph in
  // the strip was below the preview and behind the gallery, and nobody reads it there.
  setError(message) {
    this.error = message;
    this.dispatchEvent(new CustomEvent('video-error', { detail: { message }, bubbles: true, composed: true }));
  }

  async addGeneratedClip(blob, settings) {
    const id = settings.operationId ? 'video-operation-' + settings.operationId : 'video-' + uuid();
    const createdAt = settings.createdAt || Date.now();
    if (this.galleryStore?.videoWasRemoved?.({id, createdAt})) return false;
    const existing = this.clips.find((clip) => clip.id === id);
    if (existing) {
      if (settings.nativeMetadata && !existing.nativeMetadata) {
        Object.assign(existing, {metadata: videoMetadata(settings), nativeMetadata: true});
        await this.persistVideo(existing);
        this.renderOutputDetails();
      }
      return existing;
    }
    const metadata = videoMetadata(settings);
    const clip = {
      id,
      kind: 'generated',
      name: metadata.modelName + ' ' + Math.round(settings.duration) + 's',
      url: URL.createObjectURL(blob),
      objectUrl: true,
      mp4Blob: blob,
      thumbnailBlob: null,
      duration: clipSeconds(metadata),
      metadata: metadata,
      createdAt,
      nativeMetadata: settings.nativeMetadata === true,
    };
    this.addClip(clip);
    const saved = await this.persistVideo(clip);
    this.renderVideoGallery();
    this.createThumbnail(clip);
    this.playArrival(clip);
    return saved;
  }

  // A finished clip plays once, when the page's Media menu allows it. A browser that
  // blocks the sound leaves it paused: the policy is not a failure.
  async playArrival(clip) {
    if (!this.autoplay?.() || !clip?.url) return;
    if (!this.querySelector('#video-preview')?.getAttribute('src')) this.renderPreview();
    await this.updateComplete;
    const video = this.querySelector('#video-preview-root video');
    if (!video) return;
    // A short clip that autoplayed can sit at its end, where the play button does nothing
    // until a seek. Rewind it so the button starts the clip again.
    video.addEventListener('ended', () => { video.currentTime = 0; }, {once: true});
    if (video.paused) await video.play().catch(() => {});
  }

  addStubClip(result, settings) {
    const id = settings.operationId ? 'video-operation-' + settings.operationId : 'clip-' + nextClipId++;
    const createdAt = settings.createdAt || Date.now();
    if (this.galleryStore?.videoWasRemoved?.({id, createdAt})) return false;
    const existing = this.clips.find((clip) => clip.id === id);
    if (existing) {
      if (settings.nativeMetadata && !existing.nativeMetadata) {
        Object.assign(existing, {metadata: videoMetadata(settings, result), nativeMetadata: true});
        this.renderOutputDetails();
      }
      return existing;
    }
    const metadata = videoMetadata(settings, result);
    const duration = clipSeconds(metadata);
    this.addClip({
      id,
      kind: 'generated',
      name: metadata.modelName + ' stub ' + Math.round(duration) + 's',
      url: null,
      objectUrl: false,
      duration: duration,
      stub: true,
      metadata: metadata,
      createdAt,
      nativeMetadata: settings.nativeMetadata === true,
    });
  }

  addClip(clip) {
    this.clips = this.clips.concat(clip);
    this.selectedClipId = clip.id;
    this.previewResume = null;
    this.currentTime = 0;
    this.duration = clip.duration || 0;
    this.pendingRender = null;
    this.error = '';
    this.renderSourceVideos();
    this.renderSelectedClip();
    // No announcement: a finished run shows its clip, and showing is not picking. The edit
    // target comes from an upload or Edit this clip.
  }

  onComponentClick(event) {
    if (!(event.target instanceof Element)) return;
    const control = event.target.closest('[data-action]');
    if (!control) return;
    const action = control.dataset.action;
    if (action === 'open-output-details') {
      const clip = this.selectedClip();
      const metadata = clip?.metadata || {};
      const preview = this.querySelector('#video-preview');
      openResultSheet({kind: 'video', model: metadata.modelName, mode: metadata.mode,
        request: {...metadata, prompt: metadata.prompt || clip?.name,
          width: metadata.width || preview?.videoWidth, height: metadata.height || preview?.videoHeight,
          duration: clipSeconds(metadata) || clip?.duration},
        elapsed: metadata.elapsedSeconds, trigger: control});
    }
    if (action === 'open-output-prompt') this.openOutputPromptSheet();
    if (action === 'close-output-prompt') this.closeOutputPromptSheet();
    if (action === 'toggle-output-menu') {
      const menu = this.querySelector('#video-output-menu');
      if (menu) toggleMenu(menu);
    }
    if (action === 'add-media') this.openMediaChooser();
    if (action === 'choose-image-kind') this.chooseImageKind(control.dataset.kind);
    if (action === 'picture-to-keyframe') this.switchImageKind(control.dataset.pictureId, false);
    if (action === 'keyframe-to-picture') this.switchImageKind(control.dataset.referenceId, true);
    if (action === 'remove-picture') this.removeTrayEntry(control.dataset.pictureId);
    if (action === 'remove-tray-entry') this.removeTrayEntry(control.dataset.entryId);
    if (action === 'move-tray-entry') this.moveTrayEntry(control.dataset.entryId, Number(control.dataset.step));
    if (action === 'toggle-tray-sound') this.toggleTraySound(control.dataset.entryId);
    if (action === 'preview-tray-entry') this.previewTrayEntry(control.dataset.entryId);
    if (action === 'sound-to-drive' || action === 'drive-to-sound') {
      if (control.getAttribute('aria-disabled') === 'true') this.setError(control.title);
      else if (action === 'sound-to-drive') this.useSoundAsDrive(control.dataset.entryId);
      else this.useDriveAsSound();
    }
    if (action === 'remove-unused-inputs') this.removeUnusedInputs();
    if (action === 'insert-picture-label') insertLabel(document.getElementById('video-prompt'), control.dataset.label);
    if (action === 'browse-video-templates') {
      // The click would reach the document and close the menu it just opened.
      event.stopPropagation();
      this.dispatchEvent(new CustomEvent('video-templates-open', {bubbles: true, composed: true}));
    }
    if (action === 'remove-reference') this.removeImageReference(control.dataset.referenceId);
    if (action === 'select-reference') this.selectReference(control.dataset.referenceId);
    if (action === 'remove-clip') this.removeClip(control.dataset.clipId);
    if (action === 'clear-edit-target') this.clearEditTarget();
    if (action === 'remove-audio') this.clearAudio();
    if (action === 'play-audio') this.toggleSlotPlayback();
    if (action === 'download-all-videos') this.downloadAllVideos();
    if (action === 'clear-video-gallery') this.clearVideoGallery();
    if (action === 'select-clip') this.selectClip(control.dataset.clipId);
    if (action === 'show-render') this.showRenderMonitor();
    if (action === 'capture-video-frame') this.captureFrameForVideo();
    if (action === 'toggle-video-playback') this.togglePlayback();
    if (action === 'edit-this-clip') this.editThisClip(control.dataset.clipId);
    if (action === 'capture-image-frame') this.captureFrameForImage();
  }

  onOutputKeydown(event) {
    if (event.key === 'Escape' && this.querySelector('#video-prompt-sheet')) {
      event.preventDefault();
      event.stopPropagation();
      this.closeOutputPromptSheet();
      return;
    }
    const prompt = event.target instanceof Element
      ? event.target.closest('.video-output-prompt[role="button"]') : null;
    if (!prompt || (event.key !== 'Enter' && event.key !== ' ')) return;
    event.preventDefault();
    this.openOutputPromptSheet();
  }

  openOutputPromptSheet() {
    const prompt = this.querySelector('.video-output-prompt');
    if (!prompt || !prompt.hasAttribute('role') || this.promptSheet) return;
    const list = document.createElement('dl');
    const label = document.createElement('dt');
    label.textContent = t('video.sheet.prompt');
    const fullPrompt = document.createElement('dd');
    fullPrompt.textContent = prompt.textContent;
    list.append(label, fullPrompt);
    this.promptSheet = openSheet({
      id: 'video-prompt-sheet',
      title: t('video.sheet.title'),
      body: list,
      onClose: () => {
        const quiet = this.promptQuiet;
        this.promptQuiet = false;
        this.promptSheet = null;
        const open = this.querySelector('.video-output-prompt');
        if (!open) return;
        open.removeAttribute('aria-controls');
        this.markOutputPrompt(open);
        if (!quiet) open.focus();
      },
    });
    prompt.setAttribute('aria-controls', 'video-prompt-sheet');
    this.markOutputPrompt(prompt);
  }

  closeOutputPromptSheet(restoreFocus = true) {
    if (!this.promptSheet) return;
    this.promptQuiet = !restoreFocus;
    dismissSheet(this.promptSheet);
  }

  observeOutputPrompt(prompt) {
    if (this.observedOutputPrompt && this.observedOutputPrompt !== prompt) {
      this.outputPromptResizeObserver.unobserve(this.observedOutputPrompt);
    }
    this.observedOutputPrompt = prompt;
    if (!prompt) return;
    this.outputPromptResizeObserver.observe(prompt);
    this.markOutputPrompt(prompt);
  }

  markOutputPrompt(prompt) {
    const open = Boolean(this.querySelector('#video-prompt-sheet'));
    const cut = prompt.scrollHeight > prompt.clientHeight + 1;
    if (open || cut) {
      prompt.dataset.action = 'open-output-prompt';
      prompt.setAttribute('role', 'button');
      prompt.tabIndex = 0;
      prompt.setAttribute('aria-expanded', String(open));
      return;
    }
    prompt.removeAttribute('data-action');
    prompt.removeAttribute('role');
    prompt.removeAttribute('tabindex');
    prompt.removeAttribute('aria-expanded');
    prompt.removeAttribute('aria-controls');
  }

  onComponentChange(event) {
    const control = event.target;
    if (!(control instanceof HTMLInputElement)) return;
    if (control.id === 'video-media-upload') {
      // The chooser takes both kinds, so it is emptied here: picking the same file twice
      // raises no change event while the input still holds it.
      const files = Array.from(control.files || []);
      control.value = '';
      const importing = this.addMediaFiles(files);
      event.detail?.waitUntil?.(importing);
    }
  }

  // The zone's own door, beside the drop the panel already takes and the paste the document
  // takes. All three hand their files to `addMediaFiles`, which reads the type of each one.
  openMediaChooser() {
    const chooser = document.getElementById('video-media-upload');
    if (chooser) chooser.click();
  }

  // A role of button answers a key as well as a press, the way the image form's zone does.
  onSourceKeydown(event) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    if (!event.target.closest('#video-media-empty')) return;
    event.preventDefault();
    this.openMediaChooser();
  }

  onComponentInput(event) {
    const control = event.target;
    if (!(control instanceof HTMLInputElement)) return;
    if (control.dataset.action === 'reference-strength') {
      this.setReferenceStrength(control.dataset.referenceId, control);
    }
  }

  // Where a clip goes: the source slot of a mode that works on one, until it holds its clip,
  // then the tray where the mode takes reference clips. Generate's clips are references.
  async addVideoFiles(files, epoch = this.captureInputEpoch()) {
    if (!this.canCommitInput(epoch)) return false;
    const toTray = this.trayKinds.video && (!this.needsClip || this.editTargetId);
    if (toTray) {
      let added = true;
      for (const file of Array.from(files)) {
        if (!isVideoFile(file)) {
          this.setError(t('video.media.chooseVideo'));
          return false;
        }
        added = (await this.addClipEntry(file, epoch)) && added;
        if (!added) return false;
      }
      return added;
    }
    // An edit changes one clip. A second one would sit in a list the mode does not use as a
    // list, so it is refused with the way out named: the row's own remove button.
    if (!this.needsClip) {
      this.setError(t('video.media.generateImages'));
      return false;
    }
    const chosen = Array.from(files).filter(isVideoFile);
    // A source clip is decoded whole, so the model's own cap refuses it before the upload.
    const oversized = chosen.map((file) => this.clipSizeBlock(file)).find(Boolean);
    if (oversized) {
      this.setError(oversized);
      return false;
    }
    // The same file twice is a mistake in both modes, and its own identity says so: a name
    // alone would refuse two different clips that happen to share one.
    const duplicate = chosen.find((file) => this.clips.some((clip) =>
      clip.kind === 'source' && clip.name === file.name && clip.size === file.size));
    if (duplicate) {
      this.setError(t('video.media.clipDuplicate'));
      return false;
    }
    // An edit changes one clip. Generate may hold several, because a source clip is also how a
    // frame is picked there.
    if (this.needsClip) {
      if (this.editTargetId) {
        this.setError(t('video.media.editOneRemove'));
        return false;
      }
      if (chosen.length > 1) {
        this.setError(t('video.media.editOneChoose'));
        return false;
      }
    }
    const videos = chosen;
    const hasUnsupported = videos.length !== files.length;
    if (!videos.length) {
      this.setError(t('video.media.chooseVideo'));
      return;
    }
    videos.forEach((file, index) => {
      const clip = {
        id: 'clip-' + nextClipId++,
        kind: 'source',
        name: file.name,
        size: file.size,
        file: file,
        url: URL.createObjectURL(file),
        objectUrl: true,
        duration: 0,
        // An added clip downloads under its own name too, so it carries its moment.
        createdAt: Date.now(),
      };
      this.clips = this.clips.concat(clip);
      if (index === 0) this.selectedClipId = clip.id;
    });
    if (hasUnsupported) this.setError(t('video.media.chooseVideo'));
    else this.clearError();
    // An upload is a choice, so it becomes the edit's target too. Without this the form
    // stayed dead until the row was clicked, which read as a clip that had not landed.
    this.editTargetId = this.selectedClipId;
    this.renderSourceVideos();
    this.renderSelectedClip();
    this.announceSelection();
    return true;
  }

  // A plain add goes to the zone already in use, and to the timeline while both are empty. A
  // mode with pictures and no keyframes has one zone.
  async addImageFiles(files, epoch = this.captureInputEpoch()) {
    if (!this.canCommitInput(epoch)) return;
    if (this.addsAsPicture()) {
      await this.addPictureFiles(files, epoch);
      return;
    }
    for (const file of files) {
      if (!this.canCommitInput(epoch)) return;
      if (!isImageFile(file)) {
        this.setError(t('video.media.chooseImage'));
        continue;
      }
      try {
        const imported = await this.importImage(file);
        if (!this.canCommitInput(epoch)) return;
        if (!imported) continue;
        const src = studioImageDataUrl(imported.b64);
        this.addImageReference({
          id: 'video-ref-' + nextClipId++,
          name: file.name,
          src: src,
          base64: imported.b64,
        });
      } catch (error) {
        if (!this.canCommitInput(epoch)) return;
        this.setError(t('video.error.imageAdd', {error: error.message}));
      }
    }
  }

  async addMediaFiles(files, epoch = this.captureInputEpoch()) {
    if (!this.canCommitInput(epoch)) return;
    // An edit changes one clip. The page sets this from the mode, and it covers the chooser,
    // a drop and a paste: an image is not an edit input, and taking none of the batch is the
    // honest answer when one arrives beside a clip.
    if (this.needsClip && Array.from(files).some((file) => (isImageFile(file) && !this.maxReferences && !this.maxPictures)
      || (isAudioFile(file) && !this.trayKinds.audio))) {
      this.setError(t('video.media.editChooseVideo'));
      return;
    }
    const images = Array.from(files).filter(isImageFile);
    const videos = Array.from(files).filter(isVideoFile);
    const audios = Array.from(files).filter(isAudioFile);
    const unsupported = Array.from(files).filter((file) =>
      !isImageFile(file) && !isVideoFile(file) && !isAudioFile(file));
    if (images.length) await this.addImageFiles(images, epoch);
    if (!this.canCommitInput(epoch)) return;
    // A refused intake keeps its own message: clearing it here made the refusal silent.
    if (videos.length && !(await this.addVideoFiles(videos, epoch))) return;
    // Audio references are a list; a soundtrack is one track.
    if (audios.length > 1 && this.audioDestination() !== 'tray') {
      this.setError(t('video.audio.oneAtATime'));
      return;
    }
    for (const audio of audios) {
      if (!(await this.addAudioFile(audio, epoch))) return;
    }
    if (unsupported.length) this.setError(t('video.media.chooseAny'));
    else if (images.length || videos.length || audios.length) this.clearError();
  }

  clipboardFiles(event) {
    const clipboard = event.clipboardData;
    if (!clipboard) return [];
    const files = Array.from(clipboard.files || []);
    if (files.length) return files;
    return Array.from(clipboard.items || []).filter((item) => item.kind === 'file')
      .map((item) => item.getAsFile()).filter(Boolean);
  }

  onPaste(event) {
    if (this.hidden) return;
    const files = this.clipboardFiles(event);
    const media = files.filter((file) => isImageFile(file) || isVideoFile(file));
    if (!media.length) return;
    event.preventDefault();
    if (this.generationProgress) return;
    this.addMediaFiles(media);
  }

  onShortcutPaste(event) {
    if (this.hidden || event.defaultPrevented || event.altKey
        || !(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'p') return;
    event.preventDefault();
    if (this.generationProgress) return;
    this.pasteMediaFromClipboard();
  }

  async pasteMediaFromClipboard() {
    const epoch = this.captureInputEpoch();
    if (!this.canCommitInput(epoch)) return;
    if (!navigator.clipboard || typeof navigator.clipboard.read !== 'function') {
      this.setError(t('video.media.clipboardUnavailable'));
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      if (!this.canCommitInput(epoch)) return;
      const files = [];
      for (const item of items) {
        const mediaType = item.types.find((type) => type.startsWith('image/') || type.startsWith('video/'));
        if (!mediaType) continue;
        const blob = await item.getType(mediaType);
        if (!this.canCommitInput(epoch)) return;
        const extension = mediaType.split('/')[1].replace('jpeg', 'jpg');
        const name = item.name || 'pasted-' + (mediaType.startsWith('image/') ? 'image' : 'video') + '.' + extension;
        files.push(new File([blob], name, {type: mediaType}));
      }
      if (!files.length) {
        this.setError(t('video.media.clipboardEmpty'));
        return;
      }
      await this.addMediaFiles(files, epoch);
    } catch (error) {
      if (!this.canCommitInput(epoch)) return;
      this.setError(t('video.error.clipboardRead', {error: error.message}));
    }
  }

  onSourceDragOver(event) {
    if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return;
    event.preventDefault();
    this.sourcePanel.classList.add('drop-over');
  }

  onSourceDragLeave(event) {
    if (event.relatedTarget instanceof Node && this.sourcePanel.contains(event.relatedTarget)) return;
    this.sourcePanel.classList.remove('drop-over');
  }

  onSourceDrop(event) {
    // The rail claims a drop of pictures before it reaches the panel. The panel still
    // clears its own highlight, then leaves the files where the rail put them.
    const handled = event.defaultPrevented;
    event.preventDefault();
    this.sourcePanel.classList.remove('drop-over');
    if (handled) return;
    const files = Array.from(event.dataTransfer?.files || []);
    if (files.length) this.addMediaFiles(files);
  }

  selectedClip() {
    return this.clips.find((clip) => clip.id === this.selectedClipId) || null;
  }

  videoSerial(clip) {
    const videos = this.clips.filter((item) => item.kind === clip.kind);
    const index = videos.findIndex((item) => item.id === clip.id);
    const prefix = clip.kind === 'source' ? 'S' : '';
    return prefix + String(Math.max(0, index + 1)).padStart(2, '0');
  }

  nextVideoSerial() {
    const count = this.clips.filter((clip) => clip.kind === 'generated').length + 1;
    return String(count).padStart(2, '0');
  }

  renderMonitor(content, modelName, serial, ratio, elapsed = '') {
    const mediaRatio = Number.isFinite(ratio) && ratio > 0 ? ratio : 16 / 9;
    return html`
      <div class="video-tv-frame" data-media-ratio=${mediaRatio}>
        <div class="video-tv-screen">${content}</div>
        <div class="video-tv-edge" role="group" aria-label=${elapsed
          ? t('video.monitor.labelWithTime', {model: modelName, serial, elapsed})
          : t('video.monitor.label', {model: modelName, serial})}>
          <span class="video-tv-model">${modelName}</span>
          <span class="video-tv-readout">
            ${elapsed ? html`<span class="video-tv-elapsed">${elapsed}</span>` : nothing}
            <span class="video-tv-serial">${serial}</span>
          </span>
        </div>
      </div>`;
  }

  // The form needs to know which clip is in hand: an edit changes its explicit target, and the
  // run button is dead until there is one.
  announceSelection() {
    const clip = this.clips.find((one) => one.id === this.editTargetId) || null;
    this.dispatchEvent(
      new CustomEvent('video-clip-selected', {
        detail: {
          id: clip ? clip.id : '',
          name: clip ? clip.name : '',
          stub: clip ? Boolean(clip.stub) : false,
          kind: clip ? clip.kind : '',
        },
        bubbles: true,
        composed: true,
      }),
    );
    this.inputsChanged();
  }

  async retainMedia() {
    this.retainingMedia = true;
    try {
      for (const clip of this.clips) if (clip.kind === 'generated' && !clip.stub) await this.ensureClip(clip);
      for (const clip of this.clips) delete clip.loadMedia;
    } finally { this.retainingMedia = false; }
  }

  trimClipMedia() {
    if (this.retainingMedia || this.forgettingMedia || !this.keepEnabled) return;
    const loaded = this.clips.filter(clip => clip.keptInBrowser && clip.url && clip.loadMedia)
      .sort((a, b) => (b.mediaUsed || 0) - (a.mediaUsed || 0));
    let spare = 0;
    for (const clip of loaded) {
      if (clip.id === this.selectedClipId || clip.id === this.editTargetId) continue;
      if (spare++ < 1) continue;
      releaseClipUrls(clip);
      clip.url = null; clip.objectUrl = false; clip.mp4Blob = null;
      clip.thumbnailUrl = null; clip.thumbnailBlob = null;
    }
  }

  async ensureClip(clip) {
    if (!clip || clip.stub || clip.url) return clip;
    if (!clip.mediaLoading) clip.mediaLoading = (async () => {
      const record = await clip.loadMedia?.();
      if (!record?.mp4) throw new Error(t('video.error.videoGone'));
      if (!this.clips.includes(clip)) return clip;
      clip.mp4Blob = record.mp4; clip.url = URL.createObjectURL(record.mp4); clip.objectUrl = true;
      clip.mediaUsed = performance.now(); this.trimClipMedia();
      return clip;
    })().finally(() => { delete clip.mediaLoading; });
    return clip.mediaLoading;
  }

  async selectClip(id) {
    this.closeOutputPromptSheet(false);
    // Preview navigation must preserve the input selected for an edit.
    this.selectedClipId = id;
    this.showRender = false;
    this.previewResume = null;
    this.currentTime = 0;
    const clip = this.selectedClip();
    this.duration = clip ? clip.duration || 0 : 0;
    this.error = '';
    this.renderSelectedClip();
    try { await this.ensureClip(clip); }
    catch (error) { if (this.selectedClipId === id) this.setError(error.message); return; }
    if (this.selectedClipId !== id || !this.clips.includes(clip)) return;
    this.trimClipMedia();
    this.renderSourceVideos(); this.renderSelectedClip(); this.announceSelection();
  }

  clearEditTarget() {
    const target = this.clips.find((clip) => clip.id === this.editTargetId);
    this.editTargetId = null;
    if (target?.kind === 'source') {
      this.removeClip(target.id);
      return;
    }
    this.renderSourceVideos();
    this.announceSelection();
  }

  showRenderMonitor() {
    if (!this.generationProgress) return;
    this.closeOutputPromptSheet(false);
    this.showRender = true;
    this.currentTime = 0;
    this.duration = 0;
    this.renderPreview();
    this.renderVideoGallery();
    this.renderOutputDetails();
  }

  stepClip(delta) {
    const gallery = this.querySelector('#video-gallery');
    // The strip draws the render in flight ahead of the clips, and this walks it in the
    // order it draws, so the arrow keys move the way the frames do. The placeholder is
    // a null entry: it has no clip id, and picking it puts the render back on screen.
    const outputs = this.clips.filter((clip) => clip.kind === 'generated').reverse();
    const pending = Boolean(this.pendingRender);
    const items = pending ? [null, ...outputs] : outputs;
    const selected = outputs.findIndex((clip) => clip.id === this.selectedClipId);
    const current = pending && this.showRender ? 0 : selected < 0 ? -1 : selected + (pending ? 1 : 0);
    const index = galleryStepIndex(items.length, current, delta);
    const next = items[index];
    if (next === undefined || index === current) return false;
    const keepFocus = Boolean(gallery?.contains(document.activeElement));
    if (next === null) this.showRenderMonitor();
    else this.selectClip(next.id);
    // The strip is a Lit child: its buttons still carry the previous selection until it
    // redraws. Wait for that frame, then move and focus the one that is selected now.
    const settle = async () => {
      const window = this.querySelector('#video-gallery gallery-window');
      if (window) await window.updateComplete;
      const picked = this.querySelector(
        '#video-gallery .video-clip.selected, #video-gallery .video-gallery-pending.selected');
      if (!picked) return;
      picked.scrollIntoView({block: 'nearest', inline: 'nearest'});
      if (keepFocus) picked.focus();
    };
    settle();
    return true;
  }

  pausePlayback() {
    this.querySelectorAll('video, audio').forEach(media => media.pause());
  }

  async togglePlayback() {
    const clip = this.selectedClip();
    try { await this.ensureClip(clip); } catch (error) { this.setError(error.message); return; }
    if (this.selectedClip() !== clip) return;
    if (!this.querySelector('#video-preview')?.getAttribute('src') && clip?.url) this.renderPreview();
    const video = this.querySelector('#video-preview-root video');
    if (!video) return;
    if (!video.paused) video.pause();
    else {
      // A clip that ended needs the playhead at the start before it will play again.
      if (atEnd(video)) {
        video.currentTime = 0;
      }
      try { await video.play(); }
      catch (error) {
        if (error.name !== 'AbortError' && video.isConnected && video === this.querySelector('#video-preview-root video')) {
          this.setError(t('video.error.playback', {error: error.message}));
        }
      }
    }
  }

  // Gallery deletion removes the media. Clearing an edit input uses clearEditTarget instead.
  async removeClip(id, persist = true) {
    const removed = this.clips.find(function (clip) { return clip.id === id; });
    if (!removed) return;
    if (this.selectedClipId === id) this.closeOutputPromptSheet(false);
    if (persist && removed.kind === 'generated' && this.galleryStore) {
      const deleted = await this.galleryStore.removeVideo(id);
      if (!deleted) return;
    }
    if (removed) releaseClipUrls(removed);
    const neighbour = neighbourOf(this.clips.filter(clip => clip.kind === removed.kind).reverse().map(clip => clip.id), id);
    this.clips = this.clips.filter(function (clip) { return clip.id !== id; });
    if (this.editTargetId === id) {
      // Removing the target leaves no target. The monitor may show another clip, and showing
      // is not picking.
      this.editTargetId = null;
    }
    if (this.selectedClipId === id) {
      this.selectedClipId = neighbour ?? (this.clips.length ? this.clips[0].id : null);
      this.previewResume = null;
      this.currentTime = 0;
      const selected = this.selectedClip();
      this.duration = selected ? selected.duration || 0 : 0;
      this.renderSelectedClip();
    }
    this.renderSourceVideos();
    this.renderVideoGallery();
    this.announceSelection();
  }

  async downloadAllVideos(ids = null) {
    const outputs = this.clips.filter((clip) => clip.kind === 'generated' && !clip.stub && (clip.url || clip.loadMedia)
      && (!ids || ids.includes(clip.id))).reverse();
    if (!outputs.length) return;
    const progress = window.studioProgress?.(t('gallery.saving'));
    try {
      const files = [];
      const details = [];
      let index = 0;
      for (const clip of outputs) {
        await this.ensureClip(clip);
        const name = videoDownloadName(clip);
        files.push({name, blob: await (await fetch(clip.url)).blob()});
        details.push(videoExportMetadata(clip, name));
        index += 1;
        progress?.set({done: index, total: outputs.length, index, count: outputs.length});
      }
      if (files.length) {
        files.push({name: mediaDownloadName({kind: 'video', text: 'metadata', at: Date.now(), extension: 'json'}),
          blob: new Blob([JSON.stringify(details, null, 2)], {type: 'application/json'})});
        saveBundle(await encodeFiles(files, Date.now(), step => progress?.set(step)), filesName('clips'));
      }
      progress?.close();
    } catch (error) {
      progress?.close();
      this.setError(t(ids ? 'video.gallery.downloadSelectedStopped' : 'video.gallery.downloadAllStopped',
        {error: error.message}));
    }
  }

  async setStarred(id, starred, persist = true) {
    const clip = this.clips.find(item => item.id === id);
    if (!clip) return false;
    const was = Boolean(clip.starred);
    clip.starred = Boolean(starred);
    this.renderVideoGallery();
    if (!persist) return true;
    if (!this.keepEnabled || !this.galleryStore) {
      clip.starred = was;
      this.renderVideoGallery();
      return false;
    }
    const ok = await this.galleryStore.setVideoStarred(id, starred);
    if (!ok) {
      clip.starred = was;
      this.renderVideoGallery();
    }
    return ok;
  }

  async clearVideoGallery(persist = true) {
    const outputs = this.clips.filter((clip) => clip.kind === 'generated'
      && (persist ? !clip.starred
        : (!this.galleryStore?.videoWasRemoved || this.galleryStore.videoWasRemoved(clip))));
    const keep = persist
      ? this.clips.filter((clip) => clip.kind === 'generated' && clip.starred).map(clip => clip.id)
      : [];
    if (!outputs.length) return;
    // One press next to Download all must not wipe the session. The image strip
    // asks the same question before it clears.
    let question = plural(outputs.length, t('video.gallery.clearConfirm'));
    if (keep.length) question += '\n\n' + plural(keep.length, t('video.gallery.clearStarred'));
    if (persist && !confirm(question)) return;
    if (persist && this.galleryStore) {
      const cleared = await this.galleryStore.clearVideos(outputs.map(clip => clip.id), keep);
      if (!cleared) return;
    }
    const selectedWasRemoved = outputs.some((clip) => clip.id === this.selectedClipId);
    this.clips = this.clips.filter((clip) => !outputs.includes(clip));
    if (outputs.some((clip) => clip.id === this.editTargetId)) this.editTargetId = null;
    outputs.forEach(releaseClipUrls);
    if (selectedWasRemoved) {
      this.closeOutputPromptSheet(false);
      this.selectedClipId = this.clips.find((clip) => clip.kind === 'source')?.id || null;
      this.previewResume = null;
      this.currentTime = 0;
      const selected = this.selectedClip();
      this.duration = selected ? selected.duration || 0 : 0;
      this.renderSelectedClip();
    }
    this.renderSourceVideos();
    this.renderVideoGallery();
    this.announceSelection();
  }

  onMetadata(event) {
    const clip = this.selectedClip();
    if (!clip) return;
    const video = event.target;
    clip.duration = Number.isFinite(video.duration) ? video.duration : 0;
    clip.width = video.videoWidth;
    clip.height = video.videoHeight;
    if (this.previewResume?.clipId === clip.id) {
      video.currentTime = Math.min(this.previewResume.time, clip.duration);
      this.previewResume = null;
    }
    this.duration = clip.duration;
    this.currentTime = video.currentTime || 0;
    this.renderSourceVideos();
    this.renderVideoGallery();
    this.renderOutputDetails();
    const monitor = this.querySelector('.video-tv-frame');
    if (monitor && video.videoWidth && video.videoHeight) {
      monitor.dataset.mediaRatio = String(video.videoWidth / video.videoHeight);
      this.fitVideoMonitor();
    }
  }

  onTimeUpdate(event) {
    this.currentTime = event.target.currentTime || 0;
  }

  // A clip whose bytes cannot be decoded used to leave a blank monitor with every action
  // still offered. The failure belongs on the page when the clip is selected, not only
  // when someone presses Play.
  onMediaError(event) {
    const preview = this.querySelector('#video-preview');
    if (!preview || event.target !== preview) return;
    this.setError(t('video.error.preview'));
  }

  captureFrameForImage() {
    return this.captureFrame('image');
  }

  captureFrameForVideo() {
    return this.captureFrame('video');
  }

  async captureFrame(target) {
    const epoch = this.captureInputEpoch();
    if (!this.canCommitInput(epoch)) return;
    const video = this.querySelector('#video-preview');
    const clip = this.selectedClip();
    if (!video || !clip || video.readyState < 2 || !video.videoWidth || !video.videoHeight) {
      this.setError(t('video.error.waitForFrame'));
      return;
    }
    try {
      const frameTime = video.currentTime;
      const canvas = document.createElement('canvas');
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise(function (resolve, reject) {
        canvas.toBlob(function (image) {
          if (image) resolve(image);
          else reject(new Error(t('video.error.frameCapturePlain')));
        }, 'image/png');
      });
      if (!this.canCommitInput(epoch)) return;
      this.dispatchEvent(new CustomEvent('video-frame-captured', {
        detail: {
          blob: blob,
          name: clip.name + ' frame ' + formatTime(frameTime),
          target: target,
          epoch: epoch,
          frameIndex: target === 'video'
            ? Math.round(frameTime / Math.max(video.duration, 0.01) * Math.max(0, (this.frameLimit || 1) - 1))
            : Math.round(frameTime * this.outputFrameRate),
        },
        bubbles: true,
        composed: true,
      }));
      this.clearError();
    } catch (error) {
      if (!this.canCommitInput(epoch)) return;
      this.setError(t('video.error.frameCapture', {error: error.message}));
    }
  }

  renderSelectedClip() {
    const clip = this.selectedClip();
    if (clip?.loadMedia && !clip.url && !clip.mediaLoading && !clip.mediaError) {
      this.ensureClip(clip).then(() => {
        if (this.selectedClipId === clip.id) this.renderSelectedClip();
      }).catch(error => { clip.mediaError = error.message; if (this.selectedClipId === clip.id) this.setError(error.message); });
    }
    if (clip?.kind === 'generated') rememberGalleryView('video', {selected: clip.id}, this.keepEnabled);
    this.renderPreview();
    this.renderVideoGallery();
    this.renderOutputDetails();
  }

  renderOutputDetails() {
    const root = this.querySelector('#video-output-details-root');
    if (!root) return;
    const clip = this.selectedClip();
    const pending = Boolean(this.generationProgress && this.pendingRender && this.showRender);
    const metadata = pending ? videoMetadata(this.pendingRender) : clip?.metadata;
    if (!pending && !clip) {
      renderTemplate('', root);
      this.observeOutputPrompt(null);
      return;
    }
    const isSource = !pending && clip.kind === 'source';
    const generated = pending || (!isSource && clip?.kind === 'generated');
    const references = metadata?.references || [];
    const duration = clipSeconds(metadata || {}) || Number(clip?.duration) || 0;
    const seed = Number.isInteger(metadata?.seed) ? metadata.seed : null;
    const timeLabel = pending ? ''
      : clip.stub ? t('video.output.requestTime', {time: formatTime(metadata.elapsedSeconds)})
        : metadata ? t('video.output.took', {time: formatTime(metadata.elapsedSeconds)}) : '';
    const preview = this.querySelector('#video-preview');
    const facts = [];
    if (metadata) {
      if (duration) facts.push(formatTime(duration));
      if (metadata.width && metadata.height) facts.push(metadata.width + ' × ' + metadata.height);
      if (metadata.numFrames) facts.push(plural(metadata.numFrames, t('video.output.frames')));
      if (metadata.fastMode) facts.push(t('video.output.fastMode'));
      if (metadata.loras) facts.push(t('video.output.addons', {loras: metadata.loras}));
      for (const skip of metadata.loraSkips || []) {
        const blocks = (skip.blocks || []).join(', ');
        facts.push(t(blocks ? 'video.output.loraSkip' : 'video.output.loraSkipNoBlocks',
          {id: skip.id, skipped: skip.skipped, total: skip.total, blocks}));
      }
      facts.push(...(metadata.loraCredits || []));
      facts.push(seed === null ? t('video.output.randomSeed') : t('video.output.seed', {seed}));
      if (timeLabel) facts.push(timeLabel);
      if (references.length) {
        facts.push(plural(references.length, t('video.output.imageReferences')));
      }
    } else {
      // The chip before these facts already says Source clip.
      if (duration) facts.push(t('video.output.duration', {time: formatTime(duration)}));
      if (preview?.videoWidth && preview?.videoHeight) {
        facts.push(preview.videoWidth + ' × ' + preview.videoHeight);
      }
    }
    const prompt = metadata?.prompt || clip?.name || t('video.output.rendering');
    const canCapture = Boolean(!pending && clip && !clip.stub);
    const canDownload = Boolean(!pending && generated && clip && !clip.stub && clip.url);
    const canRemove = Boolean(!pending && clip);
    const canShowMore = Boolean(!pending && (generated || canCapture));
    const renderLabel = isSource ? t('video.output.sourceClip') : '';
    renderTemplate(html`
      <section class="stage-bar video-stage-bar video-output-details" id="video-output-details"
        aria-label=${t('video.output.previewDetails')}>
        <div class="about">
          <p class="prompt-line video-output-prompt">${prompt}</p>
          <div class="facts num video-output-facts" aria-label=${t('video.output.metadata')}>
            ${renderLabel ? html`<span class="made">${renderLabel}</span>` : nothing}
            ${facts.map((fact) => html`<span>${fact}</span>`)}
          </div>
        </div>
        <div class="actions video-output-actions preview-actions">
          <button type="button" class="btn quiet preview-details-toggle labeled-action" data-action="open-output-details">
            <svg class="icon" aria-hidden="true"><use href="#i-info"></use></svg><span class="control-label">${t('run.details')}</span></button>
          ${canCapture && !this.needsClip ? html`
            <button class="btn quiet preview-primary-action labeled-action" type="button" data-action="capture-video-frame"
              aria-label=${t('video.reference.add')}>
              <svg class="icon" aria-hidden="true"><use href="#i-image-in"></use></svg><span class="control-label">${t('ui.action.reference')}</span></button>` : nothing}
          ${canCapture && this.needsClip ? html`
            <button class="btn quiet preview-primary-action labeled-action" type="button" data-action="edit-this-clip" data-clip-id=${clip.id}
              aria-label=${this.clipActionLabel ? t('video.output.useAsSource', {mode: this.clipActionLabel}) : t('video.output.editClip')}>
              <svg class="icon" aria-hidden="true"><use href="#i-brush"></use></svg><span class="control-label">${this.clipActionLabel || t('ui.action.edit')}</span></button>` : nothing}
          ${canShowMore ? html`
            <div class="menu-anchor">
              <button class="icon-btn labeled-action icon-only" type="button" data-action="toggle-output-menu"
                aria-label=${t('video.output.more')} aria-controls="video-output-menu" aria-expanded="false">
                <svg class="icon" aria-hidden="true"><use href="#i-more"></use></svg><span class="control-label">${t('ui.action.more')}</span>
              </button>
              <div class="menu up" id="video-output-menu" role="menu" hidden></div>
            </div>` : nothing}
          ${canShowMore ? html`<span class="rule" aria-hidden="true"></span>` : nothing}
          ${canDownload ? html`
            <a class="icon-btn preview-secondary-action labeled-action icon-only" href=${clip.url} download=${videoDownloadName(clip)}
              aria-label=${t('video.output.download')}>
              <svg class="icon" aria-hidden="true"><use href="#i-download"></use></svg><span class="control-label">${t('ui.action.download')}</span>
            </a>` : nothing}
          ${canRemove ? html`
            <button class="icon-btn danger preview-secondary-action labeled-action icon-only" type="button" data-action="remove-clip" data-clip-id=${clip.id}
              aria-label=${t('video.output.remove', {name: clip.name})}>
              <svg class="icon" aria-hidden="true"><use href="#i-trash"></use></svg><span class="control-label">${t('ui.action.remove')}</span>
            </button>` : nothing}
        </div>
      </section>`, root);
    this.observeOutputPrompt(root.querySelector('.video-output-prompt'));
    const menu = root.querySelector('#video-output-menu');
    if (!menu || !clip) return;
    menu.replaceChildren();
    // Generate keeps its frame actions: Add reference sits on the bar, and the menu offers the
    // image workspace and the door into Edit. Edit's menu carries neither, because an edit
    // takes no references and its bar is already the edit door.
    if (canCapture) {
      // The clip lives in Edit now, so the actions that read its frame live there too. Edit's
      // bar carries Edit this clip, so the frame capture sits in this menu.
      menu.append(menuItem('image-in', t('video.output.useFrameInImage'), () => this.captureFrameForImage()));
      if (this.needsClip) {
        menu.append(menuItem('image-in', t('video.reference.addFrame'), () => this.captureFrameForVideo()));
      } else {
        if (this.trayKinds.video) {
          menu.append(menuItem('video', t('video.output.useAsReference'), () => this.useClipAsReference(clip.id)));
        }

        // One door per mode that reads a clip. A model whose only such mode is Edit keeps the
        // words it always had.
        this.clipModes.forEach((mode) => menu.append(menuItem('brush',
          mode.source ? t('video.output.useAsSource', {mode: mode.label}) : t('video.output.editClip'),
          () => this.editThisClip(clip.id, mode.id))));
      }
    }
    if (this.supportsSeed && seed !== null) {
      menu.append(menuItem('hash', t('video.output.reuseSeed', {seed}), () => this.reuseOutput({seed})));
    }
    if (metadata?.prompt) {
      menu.append(menuItem('text', t('video.output.reusePrompt'), () => this.reuseOutput({prompt: metadata.prompt})));
    }
    // A run the studio made keeps a record of its media while it keeps the result. The door shows
    // only while that record can be there; the clip need not play.
    if (clip.kind !== 'source' && metadata?.operationId && metadata.keptMedia
        && Date.now() - clip.createdAt < RESULT_KEPT_MS) {
      menu.append(menuItem('image-in', t('video.output.restoreReferences'), () => this.restoreReferences(metadata.operationId)));
    }
    if (canDownload) {
      const download = menuItem('download', t('video.output.download'), () => root.querySelector('a[download]').click());
      download.className = 'mobile-preview-action';
      menu.append(download);
    }
    if (canRemove) {
      const remove = menuItem('trash', t('video.output.removeTitle'), () => this.removeClip(clip.id));
      remove.className = 'mobile-preview-action';
      menu.append(remove);
    }
  }

  // A finished clip into the tray as a reference clip. A clip the studio made goes by its
  // operation id, so the run reads it on the server and the request carries no bytes.
  async useClipAsReference(clipId) {
    closeMenus();
    const clip = this.clips.find((one) => one.id === clipId);
    if (!clip?.url) return;
    const epoch = this.captureInputEpoch();
    let blob;
    try {
      blob = await (await fetch(clip.url)).blob();
    } catch (error) {
      this.setError(t('video.tray.unreadable', {name: clip.name}));
      return;
    }
    const resultId = clip.kind === 'source' ? '' : (clip.metadata?.operationId || '');
    const file = new File([blob], `${clip.name}.mp4`, {type: blob.type || 'video/mp4'});
    const origin = resultId ? {resultId, madeAt: clip.createdAt} : {};
    if (await this.addClipEntry(file, epoch, origin)) navigate('controls', 'video-prompt');
  }

  // The media an earlier run read, from the `references` record the studio keeps on a public
  // operation. A medium named by a result comes back by its id, so the next run reads it on the
  // server again. An upload's bytes were never kept, so it cannot come back, and the toast says
  // how many stayed out. The form's own media give way to the run's, and only once one of them
  // is in hand: a run whose media are all gone leaves the form as it was.
  async restoreReferences(operationId) {
    closeMenus();
    const epoch = this.captureInputEpoch();
    let record;
    try {
      const answer = await fetch('/api/v1/operations/' + encodeURIComponent(operationId), {cache: 'no-store'});
      if (!answer.ok) throw new Error(String(answer.status));
      record = (await answer.json()).references;
    } catch (error) {
      this.setError(t('video.restore.unreadable'));
      return;
    }
    if (!Array.isArray(record) || !record.length) {
      this.setError(t('video.restore.none'));
      return;
    }
    const media = await Promise.all(record.map((entry) => this.readRecorded(entry)));
    if (!this.canCommitInput(epoch)) return;
    const found = media.filter(Boolean);
    let missed = record.length - found.length;
    let replaced = 0;
    if (found.length) {
      replaced = this.trayEntries.length + this.imageReferences.length + (this.audio ? 1 : 0);
      this.clearRestorable();
      for (const medium of found) {
        if (!this.canCommitInput(epoch)) return;
        if (!(await this.placeRecorded(medium, epoch))) missed += 1;
      }
    }
    const said = [replaced ? plural(replaced, t('video.restore.replaced')) : '',
      missed ? plural(missed, t('video.restore.missed')) : ''].filter(Boolean).join(' ');
    if (said) this.setError(said);
    else this.clearError();
    navigate('controls', 'video-prompt');
  }

  // Before a plan and before a run. A medium named by an earlier result goes by its id while
  // the studio holds that result. One older than five minutes, or of unknown age, is checked
  // first, and one the studio no longer holds goes as the bytes the page has, so neither the
  // plan nor the run fails on it. A result that expires between the check and the run fails
  // that run, and its 400 names it. Returns whether a medium changed to its bytes.
  async settleResults(now = Date.now()) {
    const media = [...this.trayEntries, ...this.imageReferences, ...(this.audio ? [this.audio] : [])];
    const doubtful = new Set(media.filter((medium) => medium.resultId
      && !(medium.madeAt && now - medium.madeAt < RESULT_FRESH_MS)).map((medium) => medium.resultId));
    const gone = new Set();
    await Promise.all([...doubtful].map(async (id) => {
      if (await resultGone(id, now)) gone.add(id);
    }));
    if (!gone.size) return false;
    const asBytes = (medium) => (gone.has(medium.resultId) ? {...medium, resultId: '', item: null, madeAt: null} : medium);
    this.trayEntries = this.trayEntries.map(asBytes);
    this.imageReferences = this.imageReferences.map(asBytes);
    if (this.audio) this.audio = asBytes(this.audio);
    return true;
  }

  // Takes the form's keyframes, tray and soundtrack off before a restore puts the run's back.
  clearRestorable() {
    [...this.trayEntries].forEach((entry) => this.removeTrayEntry(entry.id));
    [...this.imageReferences].forEach((reference) => this.removeImageReference(reference.id));
    this.clearAudio();
  }

  // One medium of the record, read back by its result id, or null when it cannot come back: an
  // upload, a source, or a result the studio no longer holds.
  async readRecorded(entry) {
    if (!entry || typeof entry !== 'object' || entry.origin !== 'result' || !entry.id || !['picture', 'keyframe', 'video', 'audio'].includes(entry.kind)) {
      return null;
    }
    try {
      const read = await readResult(entry.id, entry.item);
      if (!read) return null;
      if (entry.kind === 'picture' || entry.kind === 'keyframe') {
        const image = await restoredImage(read.answer, read.image);
        return image ? {entry, image} : null;
      }
      const blob = await read.answer.blob();
      const [extension, type] = entry.kind === 'video' ? ['mp4', 'video/mp4'] : ['wav', 'audio/wav'];
      return {entry, file: new File([blob], `${entry.id}.${extension}`, {type: blob.type || type})};
    } catch (error) {
      // A network fault reads as a medium that did not come back; the toast counts it.
      return null;
    }
  }

  // Puts one medium that came back into the form, in its recorded place. Returns whether it
  // joined: the form in force refuses what its mode does not take, with its own reason.
  async placeRecorded({entry, image, file}, epoch) {
    const origin = {resultId: entry.id, item: entry.item || null};
    if (image) {
      const reference = {id: 'restored-' + nextClipId++, name: t('video.restore.name', {id: entry.id}), src: image.src,
        base64: image.base64, ...origin};
      if (entry.kind === 'keyframe') {
        const before = this.imageReferences.length;
        this.addImageReference({...reference, frameIndex: entry.frame_index, strength: entry.strength}, epoch);
        return this.imageReferences.length > before;
      }
      const before = this.pictures.length;
      this.addPicture(reference, epoch);
      return this.pictures.length > before;
    }
    if (entry.kind === 'video') {
      return this.addClipEntry(file, epoch, {...origin, withSound: Boolean(entry.with_sound) && this.takesClipSound()});
    }
    const role = entry.field === 'audio' ? (entry.role || 'drive') : 'reference';
    const added = await this.addAudioFile(file, epoch, role, origin);
    if (added && role === 'drive' && entry.start_seconds) this.audioStart = entry.start_seconds;
    return added;
  }

  // The menu's door into Edit: the clip is in hand, and the page owns the mode switch.
  async editThisClip(clipId, mode = '') {
    const previous = this.clips.find((clip) => clip.id === this.editTargetId);
    await this.selectClip(clipId);
    if (!this.clips.find(clip => clip.id === clipId)?.url) return;
    this.editTargetId = clipId;
    if (previous?.kind === 'source' && previous.id !== clipId) this.removeClip(previous.id);
    this.renderSourceVideos();
    this.announceSelection();
    this.dispatchEvent(new CustomEvent('video-edit-clip', { detail: {mode}, bubbles: true, composed: true }));
    navigate('controls', 'video-prompt');
  }

  reuseOutput(detail) {
    closeMenus();
    this.dispatchEvent(new CustomEvent('video-output-reuse', {
      detail: detail,
      bubbles: true,
      composed: true,
    }));
  }

  // The empty stage asks for what the mode starts from: a clip for a mode that reads one, and
  // a prompt for a Generate, which has no source to select.
  setTakesClip(takes) {
    const next = Boolean(takes);
    if (this.takesClip === next) return;
    this.takesClip = next;
    this.renderPreview();
  }

  // The empty stage's template shortcut follows the mode, so the page sets it the way it
  // sets needsClip, and the stage redraws when the answer changes.
  setTemplateShortcut(offered) {
    const next = Boolean(offered);
    if (this.templateShortcut === next) return;
    this.templateShortcut = next;
    this.renderPreview();
  }

  renderPreview() {
    const preview = this.querySelector('#video-preview-content-root');
    if (!preview) return;
    const content = this.generationProgress && this.showRender
      ? this.renderProgressPlaceholder(this.generationProgress)
      : this.renderClip(this.selectedClip());
    renderTemplate(content, preview);
    this.fitVideoMonitor();
    this.syncPlayOverlay();
  }

  // The preview's own play button shows on every paused clip, and page.css hides the one a
  // phone WebView draws in the middle. The WebView's button did not answer on a clip autoplay
  // left at its end, and its control bar has no play button of its own, so the page's button is
  // the only one that works in every state.
  syncPlayOverlay() {
    const video = this.querySelector('#video-preview');
    const overlay = this.querySelector('.video-play-overlay');
    if (!video || !overlay) return;
    const sync = () => { overlay.hidden = !video.paused; };
    if (video.dataset.overlaySync !== 'yes') {
      video.dataset.overlaySync = 'yes';
      for (const event of ['play', 'pause', 'ended', 'loadedmetadata', 'seeked']) video.addEventListener(event, sync);
    }
    sync();
  }

  fitVideoMonitor() {
    const monitor = this.querySelector('.video-tv-frame');
    const preview = this.querySelector('#video-preview-content-root');
    if (!monitor || !preview || !preview.clientWidth || !preview.clientHeight) return;
    const ratio = Number(monitor.dataset.mediaRatio) || 16 / 9;
    // Include the screen borders and the actual footer row, which collapses on phones.
    const screen = monitor.querySelector('.video-tv-screen');
    const insetX = monitor.offsetWidth - screen.clientWidth;
    const insetY = monitor.offsetHeight - screen.clientHeight;
    const width = Math.min(1180, preview.clientWidth - insetX, (preview.clientHeight - insetY) * ratio);
    if (width <= 0) return;
    monitor.style.width = Math.floor(width + insetX) + 'px';
    monitor.style.height = Math.floor(width / ratio + insetY) + 'px';
  }

  // Sampler steps cover denoising. Decoding and saving still follow the last step,
  // so an active render cannot claim 100%. The returned clip replaces this status.
  generationProgressDetails(progress) {
    if (progress.queued) {
      const label = progress.position
        ? t('page.queue.waiting', {position: progress.position})
        : t('page.queue.waitingUnknown');
      return {name: label, label: label, elapsed: '', percent: null, readout: label};
    }
    const elapsed = formatTime(Math.floor(progress.elapsedSeconds || 0));
    const total = Number(progress.total) || 0;
    const step = Number(progress.step) || 0;
    const percent = total > 0 ? Math.max(0, Math.min(99, Math.floor(step / total * 100))) : null;
    // The progress bar keeps one name for the whole render: a name that changes under a
    // screen reader is read twice. The headline under it names the moment instead.
    const name = progress.stopping ? t('video.progress.stopping') : t('video.progress.generating');
    return {
      name,
      label: this.progressHeadline(progress, step, total),
      elapsed: t('video.progress.elapsed', {elapsed}),
      percent,
      readout: percent === null ? t('video.progress.elapsed', {elapsed})
        : t('video.progress.readout', {percent, elapsed}),
    };
  }

  progressHeadline(progress, step, total) {
    if (progress.stopping) return t('video.progress.stopping');
    if (!step) return t('video.progress.preparing');
    if (total > 0 && step >= total) return t('video.progress.finishing');
    return total > 0 ? t('video.progress.denoisingOf', {step, total})
      : t('video.progress.denoising', {step});
  }

  renderProgressPlaceholder(progress) {
    const details = this.generationProgressDetails(progress);
    const status = html`
      <section id="video-render-status" class="video-render-placeholder" role="status"
        aria-label=${details.name}>
        <div class="video-render-content">
          <strong>${details.label}</strong>
          <div id="video-render-progress"
            class=${details.percent === null ? 'video-render-progress is-indeterminate' : 'video-render-progress'}
            role="progressbar" aria-label=${details.name} aria-valuemin="0" aria-valuemax="100"
            aria-valuenow=${details.percent === null ? nothing : details.percent}
            aria-valuetext=${details.readout}
            style=${details.percent === null ? nothing : '--rendered: ' + details.percent + '%'}></div>
          ${details.percent === null ? nothing : html`
            <span id="video-render-percent" class="video-render-percent">${details.percent}%</span>`}
          ${progress.queued ? html`
            <button type="button" class="text-btn video-queue-cancel" ?disabled=${this.queueCancelling}
              @click=${() => this.cancelQueued()}>${t(this.queueCancelling ? 'page.action.stopping' : 'page.action.cancel')}</button>
            ${this.queueCancelError ? html`<span class="caption" role="alert">${this.queueCancelError}</span>` : nothing}` : nothing}
        </div>
      </section>`;
    return this.renderMonitor(
      status,
      this.outputModelName,
      this.nextVideoSerial(),
      this.outputWidth / this.outputHeight,
      details.elapsed,
    );
  }

  renderVideoGallery() {
    const gallery = this.querySelector('#video-gallery-root');
    if (!gallery) return;
    const outputs = this.clips.filter((clip) => clip.kind === 'generated');
    this.classList.toggle('has-video-gallery', Boolean(outputs.length || this.pendingRender));
    renderTemplate(this.renderGallery(), gallery);
  }

  async galleryMedia(clip) {
    const record = clip.loadMedia ? await clip.loadMedia() : {mp4: clip.mp4Blob, thumbnail: clip.thumbnailBlob};
    return {blob: record?.mp4, poster: record?.thumbnail};
  }

  renderGallery() {
    const outputs = this.clips.filter((clip) => clip.kind === 'generated');
    // One thing is current: the render while it owns the screen, and a clip otherwise.
    // That is the same rule the image strip draws with, where the waiting frame and the
    // image frames cannot both read as selected.
    const renderOnScreen = Boolean(this.pendingRender && this.showRender);
    // The strip reads newest first, so this is the order it draws in, and the order the
    // arrow keys walk. The number stays the clip's own: it counts from the first clip of
    // the session and it is the one the preview edge carries.
    const newestFirst = outputs.slice().reverse();
    const downloadable = outputs.filter((clip) => !clip.stub && (clip.url || clip.loadMedia));
    const kept = outputs.filter((clip) => clip.keptInBrowser).length;
    const note = !outputs.length
      ? this.keepEnabled ? t('video.gallery.keptHint') : t('video.gallery.tabOnly')
      : kept === outputs.length
        ? plural(outputs.length, t('video.gallery.keptAll'))
          + (this.storagePersisted === false ? ' ' + t('video.gallery.mayClear') : '')
        : downloadable.length ? plural(outputs.length, t('video.gallery.someDownloadable'))
          : plural(outputs.length, t('video.gallery.stubResults'));
    return html`
      <section class="video-gallery strip-wrap" id="video-gallery" aria-label=${t('video.gallery.label')}
        ?hidden=${!outputs.length && !this.pendingRender}>
        <div class="strip-head video-gallery-head">
          <span id="video-gallery-note">${note}</span>
          <gallery-browser workspace="video" .items=${newestFirst.map(clip => ({id: clip.id,
            number: outputs.indexOf(clip) + 1, text: clip.metadata?.prompt, name: clip.name,
            model: clip.metadata?.modelName, mode: clip.metadata?.mode, seed: clip.metadata?.seed,
            starred: Boolean(clip.starred),
            at: clip.createdAt, batch: galleryBatch(clip.metadata?.operationId, true),
            thumbnail: clip.thumbnailUrl, video: clip.stub ? null : clip.url,
            loadMedia: clip.stub ? null : () => this.galleryMedia(clip),
            duration: clip.duration, downloadable: !clip.stub && Boolean(clip.url || clip.loadMedia)}))}
            .selectedId=${this.selectedClipId} .keeping=${this.keepEnabled}
            .pending=${Boolean(this.pendingRender)} .pendingSelected=${renderOnScreen}
            .showPending=${() => this.showRenderMonitor()} .choose=${id => this.selectClip(id)}
            .removeItem=${async id => { await this.removeClip(id); return !this.clips.some(clip => clip.id === id); }}
            .starItem=${(id, starred) => this.setStarred(id, starred)}
            .download=${ids => this.downloadAllVideos(ids)} .playback=${() => this.togglePlayback()}></gallery-browser>
          <span class="strip-actions">
            <button class="text-btn" type="button" id="video-gallery-download" aria-describedby="video-gallery-download-help"
              data-action="download-all-videos"
              ?hidden=${!downloadable.length}>${t('video.gallery.downloadAll')}</button>
            <button class="text-btn" type="button" id="video-gallery-clear" aria-describedby="video-gallery-clear-help"
              data-action="clear-video-gallery"
              ?hidden=${!outputs.some(clip => !clip.starred)}>${t('video.gallery.clearAll')}</button>
          </span>
        </div>
        <p class="caption control-help gallery-action-help"><span id="video-gallery-download-help">${t('gallery.downloadAll.title')}</span> <span id="video-gallery-clear-help">${t('gallery.clearAll.title')}</span></p>
        <div class="strip video-clips" role="group" aria-label=${t('video.gallery.generated')}>
          ${this.pendingRender ? html`
            <div class="video-gallery-item pending">
              <gallery-tile extra="video-gallery-item video-gallery-pending" ?pending=${true}
                ?selected=${renderOnScreen} label=${t('video.gallery.showRender')}
                .footer=${() => String(outputs.length + 1).padStart(2, '0')}
                .mark=${() => pencilLoop()}
                .onPick=${() => this.showRenderMonitor()}
                .content=${() => nothing}
                .overlay=${() => html`<span class="video-pending-indicator"></span><span>${t('video.gallery.rendering')}</span>`}></gallery-tile>
            </div>` : ''}
          <gallery-window .items=${newestFirst} .selected=${this.selectedClipId} .renderItem=${(clip, position) => html`
            <div class="video-gallery-item">
              <gallery-tile extra="video-clip" stillClass="video-clip-thumb"
                ?selected=${clip.id === this.selectedClipId && !renderOnScreen}
                label=${t('video.gallery.select', {name: clip.name})}
                action="select-clip" .clipId=${clip.id}
                .footer=${() => String(outputs.length - position).padStart(2, '0')}
                .mark=${() => pencilLoop(true)}
                .onPick=${() => this.selectClip(clip.id)}
                .content=${() => html`${!clip.stub ? html`<gallery-media .identity=${'video-' + clip.id} .video=${true}
                    .blocked=${Boolean(this.pendingRender)} .load=${() => this.galleryMedia(clip)}></gallery-media>` : nothing}
                  ${clip.starred ? starMark() : ''}`}
                .overlay=${() => html`${clip.stub ? html`<span class="video-clip-placeholder">${t('video.mark.stub')}</span>` : nothing}
                  <span class="video-clip-duration">${formatTime(clip.duration || 0)}</span>`}></gallery-tile>
            </div>`}></gallery-window>
        </div>
      </section>`;
  }

  renderClip(clip) {
    if (clip && !clip.stub && !clip.url) return html`<div class="video-empty" role="status">${t('video.empty.loading')}<video id="video-preview" hidden preload="none"></video></div>`;
    if (!clip) {
      return html`<div class="video-empty empty">
        <div class="video-empty-mark">${t('video.mark.video')}</div>
        <strong>${t('video.empty.preview')}</strong>
        <span>${this.takesClip ? t('video.empty.select') : t('video.empty.generate')}</span>
        ${this.templateShortcut ? html`<button type="button" class="btn" data-action="browse-video-templates">
          <svg class="icon" aria-hidden="true"><use href="#i-layout"/></svg>${t('video.empty.browseTemplates')}</button>` : ''}
      </div>`;
    }
    const preview = html`<div class="video-preview-pane">
      <video id="video-preview" src=${clip.url} poster=${clip.thumbnailUrl || ''} ?hidden=${clip.stub} controls
        controlslist=${phonePlayer.matches ? PHONE_CONTROLS : 'nofullscreen'} ?disablepictureinpicture=${phonePlayer.matches}
        playsinline preload="metadata"></video>
      <button type="button" class="video-play-overlay labeled-action icon-only" data-action="toggle-video-playback"
        aria-label=${t('video.action.play')} ?hidden=${clip.stub}>
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m8 5 11 7-11 7z"/></svg><span class="control-label">${t('ui.action.play')}</span>
      </button>
      <div class="video-preview-stub" ?hidden=${!clip.stub}>
        <div class="video-empty-mark">${t('video.mark.stub')}</div>
        <strong>${t('video.empty.stubTitle')}</strong>
        <span>${t('video.empty.stubBody')}</span>
      </div>
    </div>`;
    const width = Number(clip.metadata?.width || clip.width) || 16;
    const height = Number(clip.metadata?.height || clip.height) || 9;
    const modelName = clip.kind === 'generated' ? clip.metadata?.modelName || t('video.monitor.video')
      : t('video.monitor.sourceVideo');
    return this.renderMonitor(preview, modelName, this.videoSerial(clip), width / height);
  }

  render() {
    return html`
      <div class="video-studio-shell">
        <div class="video-preview-area stage" id="video-preview-root">
          <div id="video-preview-content-root"></div>
          <div id="video-output-details-root"></div>
        </div>
        <div class="video-editing-area">
          <div id="video-gallery-root"></div>
        </div>
      </div>
    `;
  }
}

customElements.define('video-studio', VideoStudio);
// The phone layout's player drops its overflow menu: with no download, speed, cast or
// picture-in-picture item left, the browser draws no menu button. A Fold that opens or closes
// crosses the width, so the preview is drawn again.
phonePlayer.addEventListener('change', () => {
  for (const studio of document.querySelectorAll('video-studio')) studio.renderPreview();
});
