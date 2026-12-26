#!/usr/bin/env bash
# Bear installer for Linux and macOS:  curl -fsSL https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.sh | bash
set -euo pipefail
home="${BEAR_HOME:-$HOME/.bear}"; app="$home/app"
src="${BEAR_SOURCE:-https://github.com/dhruvpurohitvit/manwha-agents/archive/refs/heads/main.tar.gz}"
missing=(); for c in node npm ffmpeg curl tar; do command -v "$c" >/dev/null || missing+=("$c"); done
if ((${#missing[@]})); then echo "Please install first: ${missing[*]}  (for example: sudo apt install nodejs npm ffmpeg, or: brew install node ffmpeg)"; exit 1; fi
if ! command -v uv >/dev/null; then echo "Installing uv"; curl -LsSf https://astral.sh/uv/install.sh | sh; export PATH="$HOME/.local/bin:$PATH"; fi
mkdir -p "$app"; tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
if [[ -f "$src" ]]; then cp "$src" "$tmp/b.tgz"; else curl -fsSL "$src" -o "$tmp/b.tgz"; fi
tar -xzf "$tmp/b.tgz" -C "$app" --strip-components=1   # keeps projects, voices and models from an earlier install
cd "$app"
[[ -d .venv ]] || uv venv -q --python 3.12 .venv
uv pip install -q --python .venv/bin/python -r requirements.txt
npm ci --prefix renderer --silent --no-audit --no-fund
mkdir -p "$HOME/.local/bin"
printf '#!/usr/bin/env bash\ncd "%s" && exec .venv/bin/python -m swarm "$@"\n' "$app" > "$HOME/.local/bin/bear"; chmod +x "$HOME/.local/bin/bear"
[[ -n "${BEAR_NO_MODELS:-}" ]] || .venv/bin/python -m swarm setup --clone
echo; echo "Ready. Type:  bear"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "(first add $HOME/.local/bin to your PATH)";; esac
