// Safari before 17.5 and other older browsers do not know light-dark(), and drop every colour that uses it. For them only, the
// stylesheets are read again with each pair written as two switches: one of them is empty, the other gives its colour.
if (!CSS.supports('color', 'light-dark(#000, #fff)')) {
  const root = document.documentElement, on = 'initial', off = ' ';
  const pick = (light, dark) => `--is-light:${light};--is-dark:${dark};`;
  const colours = text => {
    let out = '', at = 0;
    for (;;) {
      const from = text.indexOf('light-dark(', at);
      if (from < 0) return out + text.slice(at);
      let depth = 1, comma = -1, end = from + 11;
      for (; depth; end++) { const one = text[end]; if (one === '(') depth++; else if (one === ')') depth--; else if (one === ',' && depth === 1 && comma < 0) comma = end; }
      out += `${text.slice(at, from)}var(--is-light,${colours(text.slice(from + 11, comma))}) var(--is-dark,${colours(text.slice(comma + 1, end - 1))})`;
      at = end;
    }
  };
  root.style.visibility = 'hidden';   // not a flash of a page without colours
  const links = [...document.querySelectorAll('link[rel=stylesheet]')];
  Promise.all(links.map(async link => {
    const text = await (await fetch(link.href)).text(), sheet = document.createElement('style');
    sheet.textContent = colours(text).replace(/url\((["']?)(?!data:|["'])([^)"']+)\1\)/g, (all, quote, path) => `url("${new URL(path, link.href)}")`);
    link.after(sheet);
    link.disabled = true;
  })).catch(error => console.error('The colours could not be prepared', error)).finally(() => { root.style.visibility = ''; dispatchEvent(new Event('resize')); });
  const first = document.createElement('style');
  first.textContent = `:root{${pick(on, off)}}@media (prefers-color-scheme:dark){:root:not([data-theme=light]){${pick(off, on)}}}:root[data-theme=dark]{${pick(off, on)}}`;
  document.head.append(first);
}
