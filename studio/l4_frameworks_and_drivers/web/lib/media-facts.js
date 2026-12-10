// What the page can read off a clip or a track before it is sent: its length, its size, and
// whether a clip carries sound. These feed the tray and the plan only. A run reads the media
// itself, so a fact the browser got wrong costs a figure, never a wrong run.

const CHUNK = 4 * 1024 * 1024;
const HANDLER = [0x68, 0x64, 0x6c, 0x72]; // "hdlr"
const SOUND = [0x73, 0x6f, 0x75, 0x6e]; // "soun"

function matchesAt(bytes, offset, pattern) {
  return pattern.every((value, index) => bytes[offset + index] === value);
}

// An MP4 or a MOV names each track's kind in a handler box: "hdlr", four bytes of version and
// flags, four predefined, then the type, which is "soun" for sound. The box can sit at either
// end of the file, so the whole file is read in chunks that overlap by one box head.
async function isoHasSound(file) {
  const span = HANDLER.length + 8 + SOUND.length;
  for (let start = 0; start < file.size; start += CHUNK) {
    const bytes = new Uint8Array(await file.slice(start, Math.min(file.size, start + CHUNK + span)).arrayBuffer());
    for (let offset = 0; offset + span <= bytes.length; offset += 1) {
      if (bytes[offset] === HANDLER[0] && matchesAt(bytes, offset, HANDLER) && matchesAt(bytes, offset + 12, SOUND)) {
        return true;
      }
    }
  }
  return false;
}

// True or false for an MP4 or a MOV, and null where the page cannot tell, such as a WebM.
export async function clipHasSound(file) {
  const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const isIso = head.length >= 8 && head[4] === 0x66 && head[5] === 0x74 && head[6] === 0x79 && head[7] === 0x70; // "ftyp"
  return isIso ? isoHasSound(file) : null;
}

function mediaMetadata(element, url) {
  return new Promise((resolve, reject) => {
    element.preload = 'metadata';
    element.muted = true;
    element.addEventListener('loadedmetadata', () => resolve(element), {once: true});
    element.addEventListener('error', () => reject(new Error('The browser could not read this file.')), {once: true});
    element.src = url;
  });
}

// The clip's length in seconds and its size in pixels, with whether it has sound.
export async function clipFacts(file) {
  const url = URL.createObjectURL(file);
  try {
    const video = await mediaMetadata(document.createElement('video'), url);
    const seconds = Number.isFinite(video.duration) ? video.duration : 0;
    return {seconds, width: video.videoWidth || 0, height: video.videoHeight || 0, hasAudio: await clipHasSound(file)};
  } finally {
    URL.revokeObjectURL(url);
  }
}

// The track's length in seconds.
export async function trackSeconds(file) {
  const url = URL.createObjectURL(file);
  try {
    const audio = await mediaMetadata(document.createElement('audio'), url);
    return Number.isFinite(audio.duration) ? audio.duration : 0;
  } finally {
    URL.revokeObjectURL(url);
  }
}
