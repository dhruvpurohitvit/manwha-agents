#!/usr/bin/env bash
# Bear for Linux and macOS:  curl -fsSL https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.sh | bash
# Everything goes into ~/.bear. Run it again to update; your stories, voices and models stay.
set -euo pipefail
home="${BEAR_HOME:-$HOME/.bear}"; app="$home/app"
source="${BEAR_SOURCE:-https://github.com/dhruvpurohitvit/manwha-agents/archive/refs/heads/main.tar.gz}"
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
  if command -v brew >/dev/null; then echo "Getting FFmpeg"; brew install -q ffmpeg </dev/null
  else echo "Bear needs FFmpeg. Install it with your package manager, for example:  sudo apt install ffmpeg   Then run this again."; exit 1; fi
fi
if ! command -v uv >/dev/null; then
  echo "Getting uv, which looks after Python"; curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null; export PATH="$HOME/.local/bin:$PATH"
fi
mkdir -p "$app" "$HOME/.local/bin"; tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo "Getting Bear"
if [[ -f "$source" ]]; then cp "$source" "$tmp/bear.tgz"; else curl -fsSL --retry 4 "$source" -o "$tmp/bear.tgz"; fi
tar -xzf "$tmp/bear.tgz" -C "$app" --strip-components=1
echo "Preparing Python and its parts"
uv sync -q --project "$app" --locked --no-dev --no-install-project --managed-python --python 3.12  # some Macs ship a Python that cannot load the memory search
printf '#!/usr/bin/env bash\ncd "%s" && exec .venv/bin/python -m swarm "$@"\n' "$app" > "$HOME/.local/bin/bear"; chmod +x "$HOME/.local/bin/bear"
if [[ -n "${BEAR_NO_MODELS:-}" ]]; then "$HOME/.local/bin/bear" setup --check
else echo "Looking at this computer, then downloading what it needs (about 8 GB, once; a stopped download carries on)"; "$HOME/.local/bin/bear" setup --clone --listen; fi
echo; echo "Ready. Next time type:  bear"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "(first add $HOME/.local/bin to your PATH)";; esac
[[ -n "${BEAR_NO_OPEN:-}" ]] || exec "$HOME/.local/bin/bear" </dev/null
