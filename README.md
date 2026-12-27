# Bear

Type one sentence. Bear writes, draws, voices and films a coloured manhwa on your own computer, and remembers it for the next episode. Free, no API key, and offline after setup.

![Webtoon panels made by Bear](docs/sample.jpg)

## Install
**Windows** (PowerShell):
```powershell
irm https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.ps1 | iex
bear
```
**Linux or macOS** (needs Node and FFmpeg):
```bash
curl -fsSL https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.sh | bash
bear
```
The first setup downloads about 2 GB, or about 7.5 GB with a graphics card, because the painted art comes with it. `bear` opens the studio in your browser.

With a graphics card (Windows or Linux) new series are **painted**: a hidden 3D scene only sets pose, camera and layout, and a small local image model inks and paints the panel over it. Without one, Bear uses the simpler 3D look, because painting takes minutes per panel on a processor (`bear setup --paint` and `--art painted` still allow it). `bear setup --light` skips the painter. A series keeps the look it started with, so use a new `--project` name to change it. The style is set in `config/style_presets.yaml`: `gritty` or `clean`.

## Use it from the terminal
```bash
bear make "Jin returns to the rooftop to face Min" --panels 24
bear make "Hana shows them the notebook"      # continues the same series
bear ideas "deep sea"                         # story ideas from real facts (goes online)
bear book                                     # PDF, EPUB and a page-turn reader with the video inside
bear resume                                   # carries on after a stop or crash
bear clone me my_voice.wav --speaker "My name" --i-have-permission
bear make "Jin tells the truth" --voice '*=me' # your voice plays every role
```
Clone only your own voice, or one you have permission to use. Voices stay on your computer.

## What you get
`episode.mp4` with chapters, a scrolling webtoon strip per clip, YouTube timestamps, and a book (PDF, EPUB and an offline reader that also plays the video), all in `projects/`.

Every clip opens in the middle of trouble, raises a question, overturns something you believed and stops on a cliffhanger. Later clips answer an older question first. Short clips use fewer of these parts.

## How it works
Seven small workers share one SQLite board. See [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Honest limits
- Every new story gets its own two to five people, clothes, voices and world, built on five 3D bodies and seven places. The painter changes how they look; the body shapes repeat. Somebody you name in a later clip joins the cast.
- The painter has been tested on a processor only. Speed and memory on real graphics cards are not measured yet.
- Dialogue comes from a small 2B model: usually on topic, sometimes plain or odd. Read it before you publish.
- Full-page pictures in the book print at well under 300 dpi.
- Voice cloning is English only.
- Videos carry an "AI-generated" note in the file details.

Third-party parts and licences: [THIRD_PARTY.md](THIRD_PARTY.md).
