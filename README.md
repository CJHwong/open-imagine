<h1 align="center"><img src="docs/images/logo.svg" width="120" alt=""><br>Open Imagine</h1>

A local Image, Video, Voice, and Music studio for Apple Silicon and selected NVIDIA CUDA hosts.
Both platforms share the page and API. The available modes depend on the backend.

- **Image:** generate and edit with Qwen Image Turbo, references, and region marking.
- **Video:** opens on [MiniMax H3 Flash](studio/l3_interface_adapters/gateways/video/mlx/minimax_h3/README.md), with sound and clips up to 7.3 seconds on Mac or 14.4 seconds on CUDA. [Reference support](docs/reference/models.md#h3) depends on installed packs. It also extends a clip, adds sound to a clip, and edits a clip. Both setups offer Base H3 beside Flash, and Flash stays the default.
  LTX-2.5 stays one pick away: clips from text, keyframes, and audio, editing effects, or a layout animation and look image turned into a rendered shot.
- **Voice:** design, clone and edit speech with AuK Flash (default) or optional AuK Base. Drama-3 generates and clones speech, and is Built with [Fish Audio](https://fish.audio).
- **Music:** create songs and instrumentals, compose and edit scores, transcribe audio and cover reference recordings with YuE2 on Apple Silicon or CUDA. [ACE Music](https://acemusic.ai) v1 Flash is also offered on MLX and CUDA and adds Generate, Compose, live streaming preview, retake, FLAC export, score transpose and mashup, 200 example prompts, plan JSON and loop depth with a plan and an optional ABC score. [Set up Music](docs/how-to/music.md).
  Repeated covers reuse a transcription. See the [measured comparison](docs/how-to/music.md#why-it-looks-like-this). ACE Music weights use the [ACE Music v1 Flash Community License](docs/reference/model-licenses.md#ace-music-v1-flash).
- **Prompt (opt-in proof of concept):** Enhance or Refine a prompt with a local language model on MLX or CUDA. Run `uv run studio --prepare` once on a new machine, then use `/api/v1/prompts`. Qwen3 4B is the fast default; Gemma 3 12B reads pictures and keeps quoted dialogue. On CUDA, Gemma 4 E4B reads pictures and writes only the sections that change. On CUDA each model runs in its own pinned child. [Prompt Assistant](docs/reference/prompt-assistant.md).

Run ordered batches through the API. The page at `/` shows that another job runs, and the old page at `/old` shows its progress and results.

![Words typed into the box become a picture in the gallery, which then opens](docs/images/demo.webp)

## Quick start

Requires an Apple Silicon Mac and [uv](https://docs.astral.sh/uv/). Development and model checks use 64 GB of unified memory.

```sh
git clone https://github.com/CJHwong/open-imagine.git
cd open-imagine
uv run studio
```

Open **http://127.0.0.1:8765**. Describe what you want and press **Make**. A model whose files are not on disk downloads first, with its progress and a Stop on its card, and the run starts when it is ready. `uv run studio --prepare` downloads every configured model ahead of time instead, plus the configured language model and the pinned prompt guide. The default Image model downloads about 32.5 GB;
Video needs [ffmpeg and the model terms](docs/how-to/set-up-models.md#video-ltx-25). On a Mac, H3 Flash, the default Video model, [downloads about 50 GB](docs/how-to/set-up-models.md#default-video-minimax-h3-flash-and-h3) and converts it on its first run. Use `uv run studio --stub` to explore without models. On an NVIDIA machine, see [Run on an NVIDIA machine](docs/how-to/set-up-models.md#run-on-an-nvidia-machine).

LTX-2.5 on CUDA supports Generate with text, keyframes, an audio track, and optional generated sound.
A track drives the mouth. With sound enabled, the clip encodes the track as AAC.
Edit offers the tested effects after the [adapter setup](docs/how-to/set-up-models.md#run-on-an-nvidia-machine).
LTX Fast mode is available only on MLX.

MiniMax H3 and H3 Flash on CUDA support Generate with text, keyframes on any frame, pictures, up to three reference clips and three sounds, and a drive track.
Both models edit, extend and add sound to clips. CUDA Edit accepts an extra clip and sound alongside pictures. That combination still needs hardware validation. Base H3 runs Viggle Remake.
Generate and Edit take [LoRAs](studio/l3_interface_adapters/gateways/video/cuda/minimax_h3/README.md#loras). Extend and Video to audio take none.

## Android app

The [phone app](apps/phone/README.md) opens the same studio page through an encrypted connection.
It adds Android microphone access, file selection, clipboard import, and downloads.
Phone access starts off. Open **Settings → Phone → Pair a phone**, scan the code and approve the fingerprint.

The app source lives in `apps/phone`. Its Flutter and Rust builds run separately from the Python studio.

## Documentation

| I want to… | Read |
|---|---|
| Learn the workflow | [Generate and edit a first image](docs/tutorials/first-image.md) |
| Complete a task | [Set up models](docs/how-to/set-up-models.md) · [Work with media](docs/how-to/work-with-media.md) · [Use the API](docs/how-to/use-the-api.md) · [Open from another device](docs/how-to/open-from-another-device.md) · [Add a model plugin](docs/how-to/add-a-model-plugin.md) |
| Look up a setting or contract | [CLI and configuration](docs/reference/configuration.md) · [Models](docs/reference/models.md) · [API](API.md) |
| Understand the design | [Shared operations](docs/explanation/operations-and-storage.md) · [Measurements](docs/explanation/design-decisions.md) · [Architecture](studio/ARCHITECTURE.md) |

[All documentation](docs/README.md) · [Model licenses](docs/reference/model-licenses.md)

The rendered API reference with request examples is at **http://127.0.0.1:8765/api/docs**.

## License

The code is under the [MIT License](LICENSE). Each model's weights have their own license: see [model licenses](docs/reference/model-licenses.md).

### Settings and model storage

Open **Settings** in the header for theme previews and language, shared generation policy,
and browser gallery preferences. **Model storage** lists downloaded built-in models,
including optional models hidden from the picker. Select models, review the files and
estimated space to reclaim, then choose **Remove files**. Dedicated runtimes are opt-in;
shared assets stay until every owning model is selected. Studio must be idle to remove
files. Generated results and configured user LoRAs are preserved. Downloads can be restored
by running the model again or following its weight setup recipe. See [API.md](API.md#model-storage-and-cleanup)
for cleanup scope and protected locations.
