# How Bear works

```mermaid
flowchart LR
  U[Your sentence] --> L[Scout<br/>memory, facts] --> S[Showrunner<br/>plans the beats] --> D1[Script-Doctor<br/>checks and rewrites lines] --> D2[Director<br/>shots, light, sounds]
  D2 --> A1[Painter] & V1[Voice]
  A1 & V1 --> M[Publisher: motion] --> C{Checks}
  C -- only the faulty panel --> A1
  C --> J[Publisher] --> E[Film, strip, book]
  D2 -- handoff --> L
  B[(board.db<br/>SQLite WAL)] --- L & S & A1 & V1 & M & C & J
```

Agents never message each other. Each one takes a task from the board, does it, and saves the result, the follow-up tasks and the "scent" in one transaction.

## The board
| Table | Holds |
|---|---|
| `tasks` | unique key, kind, payload, status (ready, leased, done, dead), priority, scent, attempts, lease token and expiry, result, error |
| `needs` | which task waits for which |
| `facts` | who, what, value, first clip, last clip |
| `threads`, `handoffs`, `memories` | open questions, state between clips, everything said (word search and vector search, combined) |
| `log` | retries, recoveries, redone panels |

- **Order:** `priority + fading scent + waiting time`. Finishing a step adds scent to what it feeds, so nearly finished panels are finished first. Waiting time prevents starvation.
- **Crash:** a lease expires and the task becomes ready again. A slow, replaced worker cannot save, because its token no longer matches.
- **Failure:** wait and retry, then `dead`. `bear resume` revives dead tasks and keeps all finished ones.

## Sharing the graphics card
`wait -> hold the computer-wide lock -> load -> work -> unload -> next stage -> release`

The story model is a separate program (`llama-server`), so stopping it returns all its memory. The lock is taken over only if its owner process is gone.

| Tier | Graphics memory | Card slots | Processor workers | Video |
|---|---|---|---|---|
| `TIER_CPU` | under 3.5 GB or none | 0 | up to 2 | 1280x720 |
| `TIER_6GB` | 3.5 to 7 GB (RTX 4050) | 1, stages take turns | up to 3 | 1280x720 |
| `TIER_8GB` | 7 to 11 GB (RTX 4060) | 1, stages take turns | up to 4 | 1920x1080 |
| `TIER_12GB_PLUS` | over 11 GB | 2, in parallel | up to 6 | 1920x1080 |

## Painted art
There are no 3D models and no body templates. FLUX.2 Klein 4B draws everything in 4 steps:

1. **Reference:** each person is drawn once, from the words the story invented for body, face, hair and clothes.
2. **Panel:** the shot, the action and the place are painted from words, with the references of the people in it.
3. **Check:** a small model finds the faces, another measures how alike each one is to its reference. A wrong or missing face means one more try with a new seed, and the better picture is kept.
4. **Detail:** small faces are painted again at a higher size. Eyes-only shots are cut in and painted again.
5. **Life:** only the mouth and the eyes are painted again, for talking and blinking.

The likeness limit is 0.78. On seven test panels of four people, the same person scored 0.85 to 0.95 and different people 0.73 at most. Faces under 60 pixels are not judged.

For the film, BiRefNet cuts the figure out, LaMa paints what was behind it, and Depth Anything gives the distances. A shader moves the camera between these layers.

Text never goes through the image model: bubbles and sound words are drawn afterwards.

## Models and memory
| Stage | File | Size on disk |
|---|---|---|
| Story | `Qwen3.5-2B-Q4_K_M.gguf` | 1.28 GB |
| Painter, picture | `flux-2-klein-4b-Q4_K_M.gguf` | 2.60 GB |
| Painter, reads the prompt | `Qwen3-4B-Q4_K_M.gguf` | 2.50 GB |
| Painter, pixels | `vae/diffusion_pytorch_model.safetensors` | 0.17 GB |
| Voices | `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` | 0.12 GB |
| Faces, cut-out, background, depth | `face`, `matte`, `fill`, `depth` | 0.50 GB |
| Voice cloning | Chatterbox Turbo ONNX, q4 | 0.70 GB |

On one card only one stage is loaded at a time. The painter keeps its weights in normal memory (`--offload-to-cpu`) and moves each part to the card when needed, so the largest single part is 2.6 GB plus working space. That is the plan for 6 and 8 GB cards; **it has not been measured on a real card yet**. Set `BEAR_VRAM=5` to cap it.

## Why a small model is enough
Code decides the shot rhythm, camera and timing. The model only fills a strict form: who acts, how they feel, what they say. A grammar makes any other output impossible. The writer reads a fixed-size packet, so clip 300 costs the same as clip 5.

## Does the memory work?
`tests/memory_bench.py` writes 20 clips with planted traps (a death, a lost key, a secret) and counts contradictions, with the same small model. Three runs each, made with an earlier version of the story engine:

| | Bear | Rolling summary |
|---|---|---|
| Contradictions | 2, 0, 3 | 17, 13, 13 |

It still used the lost key three times and forgot the secret in two of three runs. It costs about 17% more prompt tokens.

## Long episodes
The picture is copied, never re-encoded, so transitions are short fades built into the panels. Sound is joined from lossless files and encoded once, which stops it drifting.

`tests/long_run.py` really builds one: 33.75 minutes from 429 shots, killed on the way and resumed. All 60,756 frames decoded, the picture was bit for bit the same as in the clips, the sound was 0 ms late at the start, middle and end, and memory peaked at 1.9 GB. The voices and the encoding were real; pictures and lines repeated.
