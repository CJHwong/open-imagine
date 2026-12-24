// Before the first paint, once: the choices made in the earlier page of this Studio, for someone who has made none here.
(() => {
  if (localStorage.carried) return;
  localStorage.carried = 'yes';
  const locale = /(?:^|; )studio-locale=([^;]*)/.exec(document.cookie);
  if (locale && !localStorage.language) localStorage.language = /^zh/i.test(decodeURIComponent(locale[1])) ? 'zh-TW' : 'en';
  if (localStorage.getItem('studio-autoplay') === 'off' && !localStorage.autoplay) localStorage.autoplay = 'off';
  if (localStorage.getItem('studio-keep') === 'off') localStorage.forget = 'yes';   // "do not keep my works" must stay true
})();
