# Deadpan lines and voices on a radio

Read this for a voice that stays serious while something silly happens, and for a voice that comes out of a radio, a telephone
or a loudspeaker: police calls, an announcer, a dispatcher, a tannoy. For a line that carries a feeling, read
[acted lines](acted-lines.md) instead.

The recipe comes from three police calls in one approved 44-second game trailer, made with Drama-3.

## Keep the face straight

The joke is in the words. The voice does not know that it is funny.

- **Write it like a real call.** Use the order of a real one: who is called, who is wanted, what they wear, what they carry.
  Only the last item is silly: 「各單位注意，嫌犯身穿紫色西裝，手上有一包鹹酥雞。」
- **Short.** The three calls lasted 5.2, 2.9 and 2.2 seconds. Shorter each time also tells the story.
- **Never ask for "funny".** Ask for "very serious, reads quickly" (非常嚴肅，語速快).
- **Give each call one small change**, or three calls sound like one: serious and quick; the second time harder; tired, with a pause
  before the words.

## Make the voice once

1. Design one sample with `generate`: age, job, "talks on a radio", low, flat, very serious, a little fast, and the accent. Its text is an
   ordinary call of 35 to 48 characters that is **not** in the script. The sample of the trailer lasted 8.4 seconds.
2. For Mandarin, spell sh, zh, ch and r in this sample: [a Taiwanese accent](taiwanese-accent.md).
3. Check the length before you go on. One sample with 35 spoken characters came back as 26 seconds, with strange words in front and a long gap. Keep a
   take of 6 to 14.8 seconds. If it is longer, take the next seed, up to four. Transcribe it: `ref_text` must match what it really says.
4. Clone every call from it, one call per request, with only the delivery in the cue. `ref_text` holds the exact words of the sample.

A deadpan voice is flat on purpose, so the rule "put three moods into the sample" does not apply here.

## Put it on the radio

Do not ask the model for a radio sound. Record it clean and filter a copy, so the words stay exact and you can change the effect
later.

```bash
ffmpeg -i call.wav -filter_complex "[0:a]aresample=48000,highpass=f=380,highpass=f=380,lowpass=f=3300,lowpass=f=3300,\
acompressor=threshold=-24dB:ratio=6:makeup=4,volume=5dB,asoftclip=type=tanh[v];\
anoisesrc=r=48000:a=0.012:c=white:seed=7[n];[v][n]amix=inputs=2:duration=first:normalize=0,volume=-3dB" call-radio.wav
```

- **380 to 3,300 Hz**, each filter twice, is a hand radio. A telephone line carries about 300 to 3,400 Hz: start there,
  because that one was not tried here.
- The compressor and the soft clip make it sound pressed. Transcribe again after each change of them.
- The noise runs only while somebody speaks. It starts and stops with the call, and that is what a real set does.
- Noise that plays all the time sounds like a fault. A producer took it for a broken speaker.

## Lay it over music

- Lower the music to about 40 % (8 dB) during the call. Go down in 0.1 seconds just before it, and come back in 0.2 seconds.
- Start a call 0.25 to 0.5 seconds after the cut, so the eye arrives first.
- Transcribe the **finished mix**, not the clean take. In the trailer all three calls came back right over the music, except for one character.
- Say what you did not hear. A person has to judge if it is funny.
