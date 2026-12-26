#!/usr/bin/env bash
# lab/paint.sh <engine> <panel> <variant>
set -euo pipefail
e=$1 p=$2 v=$3; mkdir -p m out; H=https://huggingface.co
get(){ [ -f "m/$2" ] || curl -sSL --retry 4 -o "m/$2" "$H/$1"; }
curl -sSL -o sd.zip https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1307-0a45f1e/sd-master-0a45f1e-bin-Linux-Ubuntu-24.04-x86_64.zip; unzip -qo sd.zip -d bin; export LD_LIBRARY_PATH=$PWD/bin
case $p in
 p000) who="a young blond man with a school vest and orange tie facing a black-haired young man in a dark hoodie, rooftop at sunset, city behind"; tags="2boys, blonde hair, black hair, sweater vest, orange necktie, black hoodie, rooftop, cityscape, sunset, cowboy shot, standoff";;
 p001) who="a blond young man in a school vest and orange tie, shocked, fist raised, close-up"; tags="1boy, solo, blonde hair, sweater vest, white shirt, orange necktie, shocked, open mouth, clenched hand, close-up";;
 p002) who="a black-haired young man in a dark hoodie, looking down, sad, close-up"; tags="1boy, solo, black hair, black hoodie, sad, looking down, close-up";;
 p004) who="a blond young man in a school vest and orange tie, furious, pointing, close-up"; tags="1boy, solo, blonde hair, sweater vest, white shirt, orange necktie, angry, clenched teeth, pointing, close-up";;
esac
s=$(date +%s)
if [ "$e" = klein ]; then
 get unsloth/FLUX.2-klein-4B-GGUF/resolve/main/flux-2-klein-4b-Q4_K_M.gguf k.gguf; get unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf q.gguf; get black-forest-labs/FLUX.2-klein-4B/resolve/main/vae/diffusion_pytorch_model.safetensors kv.safetensors
 base="Repaint this 3D render as a finished panel of a high-budget Korean action manhwa: $who. Keep the exact pose, camera angle, hair shape, clothes and composition."
 case $v in
  a) t="Semi-realistic adult Korean male faces with long sharp jawlines, straight noses, small narrow intense eyes with heavy black upper lashes, thick necks. Crisp black ink lines of varying weight, glossy hair with fine highlight strands, hard-edged cel shadows with soft airbrush gradients, bright rim light. No text.";;
  b) t="Dark dramatic version: deep black shadows covering half the face, sharp angular adult face, piercing narrow eyes with small bright catchlights, dense ink hatching, visible neck tendons, sweat, strong coloured rim light, gritty street-fight mood. No text.";;
 esac
 echo "$base $t" > prompt; ./bin/sd-cli --diffusion-model m/k.gguf --llm m/q.gguf --vae m/kv.safetensors --diffusion-fa -r lab/in_$p.png --steps 4 --cfg-scale 1 -W 1024 -H 576 -s 7 -p "$(cat prompt)" -o out/$e-$p-$v.png
else
 get SearchingMan/animagine-xl-4.0-opt-hyper4-GGUF/resolve/main/animagine-xl-4.0-opt-hyper4-Q8_0.gguf a.gguf; get madebyollin/sdxl-vae-fp16-fix/resolve/main/sdxl_vae.safetensors av.safetensors
 ./bin/sd-cli -m m/a.gguf --vae m/av.safetensors --diffusion-fa -i lab/in_$p.png --strength $v --steps 8 --cfg-scale 1 --sampling-method ddim_trailing -W 1024 -H 576 -s 7 -p "$tags, manhwa, korean webtoon, mature male, adult, sharp jawline, narrow eyes, thick eyebrows, long face, thick neck, black outline, hard shadow, rim light, glossy hair, dramatic lighting, masterpiece, best quality, high score" -o out/$e-$p-$v.png
fi 2>&1 | tr '\r' '\n' | grep -iE "error|completed|taking" | tail -8
echo "$e $p $v seconds $(( $(date +%s)-s ))"; ls -la out
