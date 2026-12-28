# Work with media

The page at `/` has one box and one gallery for pictures, clips, voices and songs.
**Settings → Help** in the page answers the first questions and lists every action the installed models can do.

## Make something

1. Write what you want in the box, or press an example.
2. Check the action above the words: **Picture**, **Clip**, **Voice** or **Song**. The page guesses it from your words, and a press on another one wins.
3. Press **Settings** for the shape, the length, the number of results and the model.
4. Press **Make**.

A job gets a card in the gallery. The card shows its progress, and **Stop** ends it.
You can send the next job while one runs. Jobs run one after another, because one GPU serves everyone.
A model that is not on the server downloads first, on the same card.
If other people or programs use the server, the top bar says so. A stop there asks first, because it ends their job.

## Work from something you have

Open a work, or press **Reference** to add a file, a recent work or a recording from the microphone.
You can also paste a file or drop it on the page. The page then offers what fits:

| You have | You can |
|---|---|
| A picture | Change it, make it move, make it talk, make a variation |
| Several pictures | Combine them, or use them as moments of one clip |
| A picture and a voice | Make the person say that line |
| A clip | Continue it, change it, redo a part, trim it, give it sound |
| Several clips | Join them |
| A voice | Say new words in the same voice, edit the recording, trim it |
| A song | Cover it, write out the notes, trim it, make a new song from its notes |

An action shows only when a model on this server can do it. The original always stays as it is.
**Start from scratch** takes the reference away again.

- **One part of a picture:** press **Mark an area** and paint over it. Then say what must be there. The rest can still shift a little.
- **Pictures in a clip:** each one has a job, such as the first frame, the last frame or a likeness. Drag a picture along the time line to move its moment.
- **Large pictures:** the page offers a smaller copy above 2,048 pixels. A file can have 400 MB, and a picture 64 MB.
- **Long clips and recordings:** when a model takes only a part, handles show under the box with the longest part it takes. Drag them to pick the part.
  A clip to follow, or a sound for a new clip, is used from its start, and the page says how many seconds of it.
- **Other formats:** the browser converts clips and sounds such as MOV or FLAC. The server converts a picture that the
  browser cannot read, such as HEIC in Chrome. It works in memory and keeps nothing.

## Find your way in the gallery

- The bar at the top shows one kind, searches words, and filters by model, action or favourites.
- The slider changes the size of the pictures. The date jumps to another time.
- **Select** marks several works, to save, remove or use them together.
- A right click, or a long press on a phone, shows everything you can do with a work.
- Several results of one job lie together as takes. Open the work to choose between them.
- **Remove** offers an Undo for a moment.

The keys are in **Settings → Help**. The most useful are Enter to make, `/` to go to the box, the arrows to move, and Esc to close.

## Read how something was made

**Details** shows the words, the settings, the seed and what a work was made from.
**Make it again** puts all of that back in the box. **Use this seed** keeps only the seed.
The same seed, words and settings make the same result. An empty seed gives something new each time.

## Listen

A sound that plays goes on after you close it. It stops when you pause it or open another work with sound.
**Settings → This browser** turns off "Play when opened" and the moving clips in the gallery.

## Keep, save and erase

Works stay in this browser, on this device. The server deletes its copy after the result arrives.
Another browser, another device or another address of the same server does not show them.

- **Save** gives one work as a file. A song also saves as MP3 or FLAC, and its notes as ABC or MIDI.
- **Settings → This browser → Save all as a ZIP** makes a backup. A large library becomes several ZIP files.
  Allow the browser to save more than one file.
- **Bring back a backup** reads those files again, and also a backup of the old page.
- **Forget everything when I close this page** keeps works in the tab only. Use it on a shared computer.
- **Erase all** removes everything from this browser, also what the old page keeps there. You cannot undo it.
  A job that is under way goes on.

Clear the browser's own data and the works go too, so make a backup of what matters.

## Use it on a phone

The page fits a phone. **Make** and **Library** stand at the foot of the screen, and settings open as a sheet.
See [Open from another device](open-from-another-device.md) and the [phone app](../../apps/phone/README.md).

## The old page

The page before this one stands at `/old` for a while. Its works come over by themselves, once, in the same browser at the same address.
Things you make in the new page do not show there. Scripts and other programs that use the API without a private key still show their results only there.
