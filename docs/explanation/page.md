# The page

The page at `/` has one box and one gallery for all four kinds of work. The files are in
`studio/l4_frameworks_and_drivers/web/app/`. They are plain modules and stylesheets, with no
build step. The server hands them out as they are, from the root.

The page before this one stands at `/old` for a while. Settings has a link in both directions.
When it goes, `earlier.js` must stay: it brings over the works that a browser kept there.

This document records the rules that the code alone does not show.

## Data

- Work stays in the browser, in the IndexedDB database `open-imagine-library`. A run goes to the
  API with a private key, so the public state never shows its prompt.
- `earlier.js` reads the four databases of the old page and copies each work once. Only
  **Erase all** changes them: it empties them, with the old page's drafts. `localStorage.brought`
  keeps a removed work from coming back. The copy takes space a second time. The before picture of an edit and unfinished drafts stay behind.
- `earlier.js` also reads a backup file of the old page, for a browser at another address.
- A change to a stored format needs an upgrade step, for both pages.

## The film editor

The film editor stands at `/film/`. Nothing on the page links to it yet, on purpose: work on it
is paused. Its files are in `web/app/film/`, and it uses the modules, themes and Chinese words of
the page.

- It opens a project folder on the user's own disk, the same folder that the video skill makes.
  This needs Chrome or Edge, at `https` or on the same machine.
- It is made for a window of 1000 px or wider. On a phone the desk is wider than the screen.
- `film/demo/` is a small film to try it with. The browser keeps its copy apart from real films.
- `film/parts/` shows every part of the editor on one page.

## Models

- `USUAL` in `models.js` names the default model of each kind. It comes first in every list.
  Models that are ready follow, then the ones that still need a download.
- `setup.js` asks what a person wants to make when no offered model is ready. It sends one
  prepare at a time, so other work can run in between. The line waits in `localStorage.setup`,
  so the next download starts only while a page is open.
- A model whose weights no prepare fetches, such as MiniMax H3 on the Mac, carries `setup` in
  `GET /api/v1/models`. The page marks it "By hand" and never offers its download.
- `SIZES` in `setup.js` holds measured download sizes, because the API reports no total. Update
  it when a model changes.
- "Feeling lucky" builds an idea from the word lists in `examples/luck.js` and
  `examples/luck-zh.js`. No model takes part.

## What the page adds to a request

- **Marked areas**: `marked.js` tells the model that the colours only show places. With "the
  orange area" alone, Qwen-Image-2.1-Turbo drew an orange elephant in 3 of 3 runs. With the
  longer sentence, 12 of 12 runs kept natural or named colours, and one of them drew an extra
  elephant.
- **Songs without lyrics**: `make.js` adds "Instrumental, no vocals." to the style, except for
  YuE2, whose engine adds it. In two styles with one run each, one of the two songs without the
  words had a voice in 6 of 59 seconds, and none of the songs with them did.
- **Drama-3 directions**: `cues.js` offers the directions that worked in a real run. "Pause" is
  not offered. Traditional Chinese text came out with wrong words, and Simplified Chinese text did
  not, in two runs each. The page does not convert the text yet.
- **Rewrite**: the writer cannot see marks, so the page refuses words that name a marked area.

## Look and motion

- There is one bright and one dark theme. `themes.css` sets every base colour with
  `light-dark()`. `schemes.js` rewrites the stylesheets for a browser without it.
- Motion only shows a change. It uses transform and opacity.
- A phone gets no blur, no grain, no wide shadow, and at most two moving clips.
- `wall.js` draws only the works near the view. Ask `stacks()` for what exists, and never read
  the children of the wall.
- A clip that plays aloud in Firefox can stand still for 15 seconds, so `stage.js` plays its
  sound in an `<audio>` element beside a silent clip.
- `i18n.js` translates a button just after it is drawn. Measure a button after a microtask.
- Every new sentence needs a line in `zh-TW.json`.

## Check it

```sh
uv run studio --stub --backend qwen_image_2_1 --all-backends --port 8801
uv run --with playwright python tests/e2e/verify_app.py 8801
```

The check makes a picture on the stub, so it uses no GPU. The stub has no engine: it cannot show
what a real model does with the words.
