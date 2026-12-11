// The page writes time in two forms: a length or a run time ("8.3 s", "4 min 45 s"), and a
// player's position as a clock ("0:03"). Both live in page.html's classic i18n block, because
// the page's inline script needs them before any module runs; this module hands them on.

import {t} from './i18n.js';

export const {seconds, clock} = window.studioI18n;

// A run-time estimate, rounded to a step a reader can act on.
export function spell(seconds) {
  if (seconds < 90) return t('form.time.seconds', {seconds: Math.max(5, Math.round(seconds / 5) * 5)});
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round((seconds % 60) / 15) * 15;
  if (rest && rest < 60) return t('form.time.minutesSeconds', {minutes: minutes, seconds: rest});
  return t('form.time.minutes', {minutes: minutes + (rest ? 1 : 0)});
}
