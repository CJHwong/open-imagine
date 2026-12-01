---
tags: [models, templates]
max_turns: 12
allowed_tools: [Skill, Read, Glob, Grep]
disallowed_tools: [Bash, WebFetch]
---

Use Open Imagine to plan one square gouache study of a pear on a blue plate. I want a custom
prompt that stays focused on the two objects. My server is offline. Use this saved discovery
record to draft a request and tell me what you would check before you submitted it.

The active Image model is `atlas_image`. Its `generate` mode offers `512x512` at six steps.
Its only template is `Studio portrait`. The template puts a person against a neutral background.
