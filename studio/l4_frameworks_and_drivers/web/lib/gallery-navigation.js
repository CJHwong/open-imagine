// Every result strip uses the displayed order, including its pending preview.
// Return -1 when there is nothing to select; otherwise stop at either end.
export function galleryStepIndex(length, current, delta) {
  if (!length) return -1;
  if (current < 0) return delta < 0 ? length - 1 : 0;
  return Math.max(0, Math.min(length - 1, current + delta));
}
