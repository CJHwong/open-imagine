# Make and change your first picture

In this tutorial you make an elevator that opens onto a beach. Then you change the view to snow.
You need an Apple Silicon Mac, [uv](https://docs.astral.sh/uv/), and space for the default picture model (about 32.5 GB).
Development and model checks use a Mac with 64 GB of unified memory.

## Start Open Imagine

```sh
git clone https://github.com/CJHwong/open-imagine.git
cd open-imagine
uv run studio
```

Open **http://127.0.0.1:8765** when the terminal says Ready.
The first time, the page asks what you want to make. Choose pictures, and it downloads Qwen-Image-2.1-Turbo.
You can also skip that. Then the first **Make** downloads the model and shows its progress on a card in the gallery.

## Make a scene

1. Paste this into the box:

   > A realistic photograph from inside an old office elevator. Beige walls, scratched stainless-steel doors, fluorescent ceiling light. The open doors reveal a sunny tropical beach directly outside, with sand starting at the elevator threshold. Wide-angle lens, neutral exposure, realistic materials.

2. Press **Settings** under the box and choose **16:9**.
3. Press **Make**. The estimated time stands beside the button.

The picture appears at the top of the gallery. Press it to open it.
Your scene will vary. Look for the elevator and the beach.

![An elevator that opens onto a beach, open in the page](../images/generate.jpg)

## Change the view

1. With the picture open, choose **Change it** under the picture.
2. Press **Clear** to take out the old words, then paste this:

   > Keep the elevator interior unchanged. Replace the beach with snowy mountains during a mild snowstorm. Add windblown snow just inside the threshold. Match the cold outdoor light while preserving the fluorescent lighting inside.

3. Press **Make**. The page goes back to the gallery, and the new picture appears there.
4. Open the new picture and press **Compare**. Drag the line to see before and after.
5. Press **Save** to keep a copy as a file.

![The changed picture beside the first one, with the line between them](../images/hero.jpg)

You made a picture, changed it and saved the result. The first picture is still in the gallery.
Next, [work with media](../how-to/work-with-media.md) or [send the same jobs through the API](../how-to/use-the-api.md).
