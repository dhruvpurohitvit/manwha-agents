#!/usr/bin/env bash
set -euo pipefail
g=$1; mkdir -p m out; H=https://huggingface.co; get(){ curl -sSL --retry 4 -o "m/$2" "$H/$1"; }
curl -sSL -o sd.zip https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1307-0a45f1e/sd-master-0a45f1e-bin-Linux-Ubuntu-24.04-x86_64.zip; unzip -qo sd.zip -d bin; export LD_LIBRARY_PATH=$PWD/bin
get unsloth/FLUX.2-klein-4B-GGUF/resolve/main/flux-2-klein-4b-Q4_K_M.gguf k.gguf & get unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf q.gguf & get black-forest-labs/FLUX.2-klein-4B/resolve/main/vae/diffusion_pytorch_model.safetensors kv.safetensors & wait
for f in lab2/$g-ref.png lab2/$g-[0-9o]*.png; do [ -f "$f" ] || continue; b=$(basename $f .png); r=(); [ -f out/$g-ref.png ] && r=(-r out/$g-ref.png); s=$(date +%s)
 ./bin/sd-cli --diffusion-model m/k.gguf --llm m/q.gguf --vae m/kv.safetensors --diffusion-fa -r $f "${r[@]}" --steps 4 --cfg-scale 1 -W 1024 -H 576 -s 7 -p "$(cat lab2/$b.txt)" -o out/$b.png > log 2>&1 || tail -5 log; echo "$b $(( $(date +%s)-s )) seconds" | tee -a out/$g.log; done
