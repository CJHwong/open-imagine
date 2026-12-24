# Open Imagine documentation

Choose a page for the task you have. The documentation follows [Diátaxis](https://diataxis.fr/): learning, doing, looking up facts, and understanding decisions.

| Need | Start here |
|---|---|
| **Tutorial — learn by completing a small project** | [Make and change your first picture](tutorials/first-image.md) |
| **How-to — complete a task** | [Set up model weights and engines](how-to/set-up-models.md) · [Work with media](how-to/work-with-media.md) · [Use the API](how-to/use-the-api.md) · [Open from another device](how-to/open-from-another-device.md) · [Add a model plugin](how-to/add-a-model-plugin.md) |
| **Reference — look up a contract or setting** | [CLI and configuration](reference/configuration.md) · [Models](reference/models.md) · [Contract review and next hardware checks](reference/cpu-review.md) · [Measured memory and time](reference/measured-memory-and-time.md) · [Platform comparison](reference/platform-comparison.md) · [Model plugin contract](reference/model-plugins.md) · [Model licenses](reference/model-licenses.md) · [API specification and recipes](../API.md) |
| **Explanation — understand how and why** | [Shared operations and storage](explanation/operations-and-storage.md) · [Design decisions and measurements](explanation/design-decisions.md) · [Apple Silicon and MLX guidance](explanation/apple-silicon-guidance.md) · [Architecture](../studio/ARCHITECTURE.md) · [The page](explanation/page.md) |

[Model integration ownership](explanation/model-integration-design.md) explains providers, model packages and external SDK boundaries.

[Use templates and Looks](how-to/use-prompt-aids.md) describes the controls.
[Test a LoRA on Qwen Turbo](how-to/test-qwen-turbo-lora.md) records a real adapter check and a repeatable setup.
[Model-specific prompt evaluations](../studio/l3_interface_adapters/gateways/PROMPTS.md) records the tested Looks and templates.

## Agent skills

The agent skills are for an assistant such as Claude Code or Codex. They have nothing to do with
[model plugins](how-to/add-a-model-plugin.md), which add models to the server.

For agent-led image work, use [Studio Image](../plugins/open-imagine/skills/studio-image/SKILL.md).
Ask your agent to read that file and use it with your running Studio URL. The skill covers
a brief-to-final flow for users new to photography and art, a style library of styles tested on
Qwen-Image-2.1-Turbo, shoot planning, photo and art directions, composition, camera and lighting cues, design and
text layouts, illustration and game assets, prompt writing and Rewrite, reference-based edits,
visual review, and saved deliverables.
The same package ships [Studio Video](../plugins/open-imagine/skills/studio-video/SKILL.md), [Studio Voice](../plugins/open-imagine/skills/studio-voice/SKILL.md) and [Studio Music](../plugins/open-imagine/skills/studio-music/SKILL.md).
Each skill agrees a brief with you before it runs more than one generation, and a video production
keeps its files in one numbered folder tree that `review.py tree` checks.
The skills install together as `open-imagine`, from the marketplace in this repository.

In Claude Code:

```sh
claude plugin marketplace add CJHwong/open-imagine
claude plugin install open-imagine@open-imagine
```

The skill then runs as `/open-imagine:studio-image`. To update, run
`claude plugin marketplace update open-imagine`.

In Codex:

```sh
codex plugin marketplace add CJHwong/open-imagine
codex plugin add open-imagine@open-imagine
```

To update, run `codex plugin marketplace upgrade open-imagine`. For an agent with no plugin
support, copy `plugins/open-imagine/skills/studio-image` into its skill folder.
