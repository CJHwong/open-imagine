// The icons live in the page of the editor. Pages that only show parts borrow them from there.
const page = new DOMParser().parseFromString(await (await fetch(new URL('../index.html', import.meta.url))).text(), 'text/html');
const icons = document.importNode(page.querySelector('symbol').closest('svg'), true);
icons.style.display = 'none';   // "hidden" does not hide a drawing
document.body.prepend(icons);
