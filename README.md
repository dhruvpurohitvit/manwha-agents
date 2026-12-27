# Bear

Type an idea, from one line to a full chapter plan. Bear writes, draws, voices and films a coloured manhwa on your own computer, and remembers it for the next episode. Free, no API key, and offline after setup.

![A thriller page made by Bear](docs/sample.jpg)

[Watch the 19-second film](docs/teaser.mp4). Bear painted, voiced, lettered and filmed it. The panels came from painting tests, so this short script was written by hand to fit them.

## Install
**Windows** (PowerShell):
```powershell
irm https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.ps1 | iex
bear
```
No administrator rights are needed. Everything goes into `%LOCALAPPDATA%\Bear`: Python, FFmpeg, and the free models that suit your graphics card (about 5.5 GB, once).

**Linux or macOS** (needs FFmpeg):
```bash
curl -fsSL https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.sh | bash
bear
```
**With [uv](https://docs.astral.sh/uv)**, without installing: `uvx --managed-python --from git+https://github.com/dhruvpurohitvit/manwha-agents bear`

`bear` opens the studio in your browser. Type your idea or hold the button and speak. An NVIDIA card with 6 GB or more is strongly advised: without one Bear still works, but painting a single panel takes many minutes.

## Use it from the terminal
```bash
bear make "A night bus driver finds that the same passenger gets on at every stop"   # about a minute of film
bear make                                      # the next part, from the last moment
bear make "She was dead all along" --mode page # one page, with your twist
bear book                                      # print PDF, EPUB and an offline reader, with the film inside
bear resume                                    # carries on after a stop or crash
bear bench                                     # makes one real clip and prints this computer's speed and memory
bear ideas "deep sea"                          # story ideas from real facts (goes online)
bear clone me my_voice.wav --speaker "My name" --i-have-permission
```
| `--mode` | Makes |
|---|---|
| `page` | 5 panels |
| `clip` | 22 panels, about a minute |
| `chapter` | 6 parts, 132 panels, 30 to 60 book pages |
| `arc` | 33 parts, about 30 minutes |

**Short or long, both work.** Say as little as "a werewolf drama, be creative", or write a plan in a text file and run `bear make plan.txt --mode page`:
```
A dark werewolf drama. Kai is 19, tall and strong, with white hair and a scar over one eye.
Chapter 1: Kai wakes in the forest with blood on his hands. His sister Mina is missing.
Chapter 2: Mina's phone rings inside the police station.
```
Bear keeps your people, looks and events, makes the size you chose for each chapter, and invents what you leave open. The general part can hold 3,000 letters, and each part of a chapter 2,000. Every part is built to pull the reader on: a hook, an open question, a reversal and a cliffhanger.

Any size can follow any other in the same series: people, voices and memory carry over. Give each series its own folder with `--project projects/name`.

Clone only your own voice, or one you have permission to use. Voices stay on your computer.

## What you get
`episode.mp4` with chapters, a scrolling webtoon strip per clip, YouTube timestamps, and a book (PDF, EPUB and an offline reader that also plays the video), all in `projects/`.

Every clip opens in the middle of trouble, raises a question, overturns something you believed and stops on a cliffhanger. Later clips answer an older question first. Short clips use fewer of these parts.

## From an AI assistant
[SKILL.md](SKILL.md) teaches Claude Code and other agents to use Bear. `bear mcp` offers the same as tools:
```bash
claude mcp add bear -- bear mcp
```

## How it works
Seven small workers share one SQLite board. See [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Honest limits
- Every person, outfit and place is invented for the story and painted in 2D. Each person gets one reference drawing, and every panel is painted from it. A panel with a wrong face is painted once more, and the better one is kept, so small differences remain. Faces in far shots are too small to check.
- The painter has been tested on a processor only. Speed and memory on real graphics cards are not measured yet.
- Dialogue comes from a small 2B model: usually on topic, sometimes plain or odd. Read it before you publish.
- Full-page pictures in the book print at well under 300 dpi.
- Voice cloning is English only.
- Videos carry an "AI-generated" note in the file details.

Third-party parts and licences: [THIRD_PARTY.md](THIRD_PARTY.md).
