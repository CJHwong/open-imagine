# A Taiwanese accent

Read this for every Mandarin voice made with Drama-3. The short version: **the model does not obey a cue that
names the accent.** Spell the sounds sh, zh, ch and r the way people in Taiwan say them, once, in the sample.
Every clone of that sample keeps the accent on ordinary, unspelled words.

## What was measured

A curled tongue (sh, zh, ch) hisses lower than the flat tongue that most people in Taiwan use. Clones of four
people said the same ordinary sentence, 「這是什麼聲音？是誰在船上？」:

| How the sample was made | Flat tongue | People |
|---|---|---|
| The cue only: 日常的台灣國語, 咬字放鬆, 不捲舌 | 1 of 7 clones | 2 |
| Taiwanese words mixed in | 14 of 22, and 0 of 4 for an office worker from Taipei | 4 |
| **sh, zh, ch and r spelled in the sample** | **12 of 13, and every word was right** | 4 |
| **The same, with one or two Taiwanese words and acted moods** | **6 of 6, and every word was right** | 2 |

- A long cue that explains the accent sound by sound changed nothing: still not flat.
- Spelling the *line* as well made it slow (4.5 to 6.5 seconds instead of 3.5), and 是誰 broke.
- A long cue, many Taiwanese words and spelled -ng sounds together broke the words, and two of three samples
  were too long.

## Write the sample

Write what this person says at home, 33 to 45 characters. Then put a phoneme tag on each sh, zh, ch and r:

| Curled | Flat | Words |
|---|---|---|
| sh | s | 是 `si4`, 時 `si2`, 什 `sen2`, 誰 `sei2`, 說 `suo1`, 上 `sang4`, 水 `sui3` |
| zh | z | 這 `ze4`, 知 `zi1`, 真 `zen1`, 找 `zao3`, 正 `zen4` |
| ch | c | 吃 `ci1`, 出 `cu1`, 車 `ce1`, 船 `cuan2` |
| r | l | 人 `len2` |

```text
[四十五歲的台灣男生，台北上班族，講日常的台灣國語，咬字放鬆，不捲舌。聲音低，有點累，很客氣] 啊，不好意思，我<|phoneme_start|>ze4<|phoneme_end|>邊<|phoneme_start|>ce1<|phoneme_end|>子塞住了，可能<|phoneme_start|>si2<|phoneme_end|>分鐘才會到。你們先<|phoneme_start|>ci1<|phoneme_end|>，<|phoneme_start|>zen1<|phoneme_end|>的不用等我。
```

- The tag takes the place of the character. Leave every other word as it is, also 風 and words with -ng.
- `ref_text` holds the plain characters: 「啊，不好意思，我這邊車子塞住了…」. No tags and no cue.
- Keep the readable text beside the spelled one in the project.

## Add the colour

The tongue is the base. These words make it a person from here. They change who the person is, so show them:

- **For everybody:** 欸, 喔, 啦, 齁, 捏, 蛤, 「跟你講」, 「有澆水」.
- **Older, or from the south:** one or two Taiwanese words: 夭壽, 免驚, 歹勢, 有夠.
- **Not many more.** The character then speaks Taiwanese and not Mandarin. A transcriber also writes 歹勢 as 不好意思,
  so only a person can check these words.

Offer the producer two amounts for a strong character, and let them pick.

## Keep a voice that speaks another language

A clone from an English recording straight into Mandarin measured curled (14% high hiss, one line). Clone the English voice into the spelled sample
first, then clone the lines from that sample: 61%, and the producer called the accent right. Spell every sh, zh, ch and r in it. A sample with only
four spelled sounds came back curled in 4 of 4 takes.

## Write the lines

Write them in ordinary characters, with the direction in front. The clone brings the accent. Use phonemes in a
line for one wrong word only.

## Check it

You cannot hear an accent, and a transcription does not show one. Clone the test sentence with three seeds, and
measure these clones, not the sample:

```bash
python3 ../studio-video/scripts/sound_edit.py tongue test-101.wav test-102.wav test-103.wav
```

- Use 「這是什麼聲音？是誰在船上？」. It is full of sh, and it has no x, q or j, which confuse the measure. A short
  line has too few s sounds to tell.
- All three must say `flat`. If not, try the next seed for the sample before you record a line. One person's
  first sample gave one curled clone of two, and the second sample gave none.
- **Relaxed, not fully flat.** A very high share is a fault too. A producer approved a voice at 61%, and turned down voices at
  67 to 88% because 智 sounded like 自. If the share is above about 65%, leave some sh, zh and ch sounds of the sample
  unspelled, and let the producer compare. This is one producer and two films, not a fixed limit.
- This measures the tongue and nothing else: not the melody of the sentence, and not the ends of words. Only the
  producer hears whether it sounds like home, so let them listen before you record the script.
