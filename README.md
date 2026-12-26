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
The first setup downloads about 2 GB. `bear` opens the studio in your browser.

## Use it from the terminal
```bash
bear make "Jin returns to the rooftop to face Min" --panels 24
bear make "Hana shows them the notebook"      # continues the same series
bear resume                                   # carries on after a stop or crash
bear clone me my_voice.wav --speaker "My name" --i-have-permission
bear make "Jin tells the truth" --voice '*=me' # your voice plays every role
```
Clone only your own voice, or one you have permission to use. Voices stay on your computer.

## What you get
`episode.mp4` with chapters, a scrolling webtoon strip per clip, and YouTube timestamps, all in `projects/`.

## How it works
Seven small workers share one SQLite board. See [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Honest limits
- Three characters and two places so far. The look is stylised 3D, not hand-painted.
- Dialogue comes from a small 2B model: coherent, sometimes plain.
- Voice cloning is English only.
- Videos carry an "AI-generated" note in the file details.

Third-party parts and licences: [THIRD_PARTY.md](THIRD_PARTY.md).
