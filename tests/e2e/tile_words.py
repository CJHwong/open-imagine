"""Find gallery words that sit inside a button, or that are not drawn in place.

A strip tile's button and a gallery card's button are named for what a press does, such as
"Select audio 2". A speech user says the words they see, so each draws its words outside the
button, in the layer right after it, over invisible copies the button keeps (gallery-tile.js).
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
  // Start from the buttons, so a button with no layer after it still reports its words.
  const buttons = document.querySelectorAll('gallery-tile > button, .gallery-card-pick');
  return [...buttons].filter(button => button.checkVisibility()).flatMap(button => {
    const next = button.nextElementSibling;
    const drawn = next?.matches('.tile-words') ? next : null;
    const name = button.getAttribute('aria-label') + ': ';
    const inside = words(button, true).map(word => name + 'inside the button: ' + word.text);
    const shown = drawn ? words(drawn, true) : [];
    const missing = words(button, false).filter(spot => !shown.some(word => word.text === spot.text && near(word.box, spot.box)))
      .map(spot => name + 'not drawn in place: ' + spot.text);
    return inside.concat(missing);
  });
}"""


def tile_word_faults(page):
    """Return one line per word inside a gallery button, or kept but not drawn over its spot."""
    return page.evaluate(FAULTS)
