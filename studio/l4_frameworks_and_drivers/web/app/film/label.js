// The colour label of an exported film. The browser labels what it draws as sRGB, the clips say BT.709, and a player shows
// the two at different brightness. The pictures are the same, so the film carries the clips' label and looks like the editor.
const SRGB = [1, 13, 1], CLIPS = [1, 1, 1];   // primaries, transfer, matrix, a byte each, somewhere in the bits of the H.264 header

const bitsOf = bytes => [...bytes].map(byte => byte.toString(2).padStart(8, '0')).join('');
const escaped = bytes => bytes.some((byte, at) => at > 1 && !bytes[at - 1] && !bytes[at - 2] && byte < 3);   // three bytes a header may not hold

/** The header with the clips' label, or the same header when the label is not found exactly once. */
export function relabel(description) {
  const bytes = new Uint8Array(ArrayBuffer.isView(description) ? description.buffer.slice(description.byteOffset, description.byteOffset + description.byteLength) : description.slice(0));
  const size = bytes[6] << 8 | bytes[7], header = bytes.subarray(8, 8 + size), bits = bitsOf(header), was = bitsOf(SRGB), at = bits.indexOf(was);
  if ((bytes[5] & 31) !== 1 || at < 0 || bits.indexOf(was, at + 1) >= 0) return description;
  const fresh = Uint8Array.from((bits.slice(0, at) + bitsOf(CLIPS) + bits.slice(at + was.length)).match(/.{8}/g), byte => parseInt(byte, 2));
  if (escaped(fresh)) return description;
  header.set(fresh);
  return bytes;
}
/** What the file says about its pictures, in the clips' words. Both labels change, or neither. */
export function likeClips(config) {
  const description = config.description && relabel(config.description);
  return !description || description === config.description ? config : {...config, description, colorSpace: {...config.colorSpace, transfer: 'bt709'}};
}
