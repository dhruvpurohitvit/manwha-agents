---
name: bear
description: Turn one sentence into a painted, voiced manhwa (film, print PDF, e-book and reader) on the user's own computer, and continue it with memory. Use when someone asks for a manhwa, webtoon, comic or motion comic made locally, or wants the next part of one made with Bear.
---

# Bear

Bear runs on the user's computer. Nothing is uploaded and no paid key is needed. An NVIDIA card with 6 GB or more is strongly advised: without one, a painted panel takes many minutes.

## Install once

Windows PowerShell:

    irm https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.ps1 | iex

Linux or macOS:

    curl -fsSL https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.sh | bash

This downloads several gigabytes of models. Ask the user before running it.

## Use

| The user wants | Command |
|---|---|
| a few panels to try an idea | `bear make "<their sentence>" --mode page` |
| a film of about a minute | `bear make "<their sentence>" --mode clip` |
| a full book chapter | `bear make "<their sentence>" --mode chapter` |
| about 30 minutes | `bear make "<their sentence>" --mode arc` |
| the next part, with or without a twist | `bear make ["<twist>"] --mode <any>` in the same `--project` |
| print PDF, e-book and reader | `bear book` |
| carry on after a stop | `bear resume` |
| see what the computer can do | `bear doctor` |

Give each series its own folder: `--project projects/<short-name>`. Keep the user's sentence as they wrote it: Bear invents the people, the places and the plot. A run can take a long time, so start it in the background and report from its output. Results: `episode.mp4` and `book/` inside the project folder.

## As MCP tools

`bear mcp` serves `make_story`, `continue_story`, `story_status` and `make_book` over standard input and output:

    claude mcp add bear -- bear mcp

## Rules

- Only clone a voice that belongs to the user, or to a person who agreed.
- Report failed panels that Bear lists. Do not hide them.
