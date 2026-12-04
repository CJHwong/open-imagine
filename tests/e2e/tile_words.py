"""Find gallery tile words that sit inside the button, or that are not drawn in place.

A tile's button is named for what a press selects, such as "Select audio 2". A speech user
says the words they see, so the tile draws its words outside the button, over invisible
copies the button keeps in place (gallery-tile.js).
"""

FAULTS = """() => {
  const words = (root, visible) => {
    const found = [], walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (!node.textContent.trim()) continue;
      if (node.parentElement.checkVisibility({visibilityProperty: true}) !== visible) continue;
      const range = document.createRange(); range.selectNodeContents(node);
      found.push({text: node.textContent.trim(), box: range.getBoundingClientRect()});
    }
    return found;
  };
  const near = (one, two) => ['left', 'top', 'width', 'height'].every(side => Math.abs(one[side] - two[side]) <= 1);
  return [...document.querySelectorAll('gallery-tile')].filter(tile => tile.checkVisibility()).flatMap(tile => {
    const button = tile.querySelector(':scope > button'), drawn = tile.querySelector(':scope > .tile-words');
    const name = button.getAttribute('aria-label') + ': ';
    const inside = words(button, true).map(word => name + 'inside the button: ' + word.text);
    const shown = drawn ? words(drawn, true) : [];
    const missing = words(button, false).filter(spot => !shown.some(word => word.text === spot.text && near(word.box, spot.box)))
      .map(spot => name + 'not drawn in place: ' + spot.text);
    return inside.concat(missing);
  });
}"""


def tile_word_faults(page):
    """Return one line per word inside a tile's button, or kept but not drawn over its spot."""
    return page.evaluate(FAULTS)
