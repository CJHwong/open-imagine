// The smallest ZIP that every system opens: files stored as they are, since media is already packed.
const TABLE = Uint32Array.from({length: 256}, (_, index) => { let value = index; for (let bit = 0; bit < 8; bit++) value = value & 1 ? value >>> 1 ^ 0xedb88320 : value >>> 1; return value; });
async function check(blob) {
  let sum = ~0;
  const reader = blob.stream().getReader();
  for (;;) { const {done, value} = await reader.read(); if (done) return ~sum >>> 0; for (const byte of value) sum = sum >>> 8 ^ TABLE[(sum ^ byte) & 255]; }
}
function head(size, fields) { const view = new DataView(new ArrayBuffer(size)); let at = 0; for (const [bytes, value] of fields) { bytes === 4 ? view.setUint32(at, value, true) : view.setUint16(at, value, true); at += bytes; } return view.buffer; }
/** files: [name, blob] pairs. */
export async function zip(files) {
  const body = [], index = [];
  let at = 0;
  for (const [name, blob] of files) {
    const title = new TextEncoder().encode(name), sum = await check(blob), same = [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 0x21], [4, sum], [4, blob.size], [4, blob.size], [2, title.length], [2, 0]];
    body.push(head(30, [[4, 0x04034b50], ...same]), title, blob);
    index.push(head(46, [[4, 0x02014b50], [2, 20], ...same, [2, 0], [2, 0], [2, 0], [4, 0], [4, at]]), title);
    at += 30 + title.length + blob.size;
  }
  const size = index.reduce((sum, part) => sum + part.byteLength, 0);
  return new Blob([...body, ...index, head(22, [[4, 0x06054b50], [2, 0], [2, 0], [2, files.length], [2, files.length], [4, size], [4, at], [2, 0]])], {type: 'application/zip'});
}
const BIG = 0xffffffff;
/** The sizes and place of a file over 4 GB, in the order they were left out of its short record. */
function longer(index, at, extra, values) {
  for (let here = at; here + 4 <= at + extra; here += 4 + index.getUint16(here + 2, true)) {
    if (index.getUint16(here, true) !== 1) continue;
    let next = here + 4;
    return values.map(value => { if (value !== BIG) return value; next += 8; return Number(index.getBigUint64(next - 8, true)); });
  }
  return values;
}
export async function unzip(file) {
  const bytes = async (from, to) => new DataView(await file.slice(from, to).arrayBuffer()), start = Math.max(0, file.size - 65558), tail = await bytes(start, file.size), wrong = () => new Error(`${file.name} is not a ZIP file this page can read.`);
  let end = tail.byteLength - 22;
  while (end >= 0 && tail.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw wrong();
  let count = tail.getUint16(end + 10, true), from = tail.getUint32(end + 16, true), span = tail.getUint32(end + 12, true);
  if (count === 0xffff || from === BIG || span === BIG) {   // over 4 GB: the real numbers are in a longer record before this one
    const at = Number((await bytes(start + end - 20, start + end)).getBigUint64(8, true)), long = await bytes(at, at + 56);
    if (long.getUint32(0, true) !== 0x06064b50) throw wrong();
    [count, span, from] = [32, 40, 48].map(place => Number(long.getBigUint64(place, true)));
  }
  const index = await bytes(from, from + span), found = [];
  for (let entry = 0, at = 0; entry < count; entry++) {
    if (index.getUint32(at, true) !== 0x02014b50) throw wrong();
    const packed = index.getUint16(at + 10, true), [long, extra, note] = [28, 30, 32].map(place => index.getUint16(at + place, true));
    const [, size, place] = longer(index, at + 46 + long, extra, [24, 20, 42].map(place => index.getUint32(at + place, true)));
    const name = new TextDecoder().decode(new Uint8Array(index.buffer, at + 46, long)).split('/').pop(), local = await bytes(place, place + 30), data = place + 30 + local.getUint16(26, true) + local.getUint16(28, true);
    at += 46 + long + extra + note;
    if (!name || name.startsWith('.')) continue;
    let blob = file.slice(data, data + size);
    if (packed === 8) blob = await new Response(blob.stream().pipeThrough(new DecompressionStream('deflate-raw'))).blob();   // re-zipped by a person's own tool
    else if (packed) throw wrong();
    found.push([name, blob]);
  }
  return found;
}
