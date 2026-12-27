import sys,shutil
from swarm.__main__ import downloads,fetch,unpack
from swarm import MODELS
from swarm.hardware_profiler import probe
for u,t in downloads(probe()):
    if t.name.startswith(('llama','Qwen3')):
        if t.name.startswith('Qwen3') and sys.argv[1]=='q4':
            import urllib.request; t.parent.mkdir(parents=True,exist_ok=True); urllib.request.urlretrieve('https://huggingface.co/unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf',t); continue
        fetch(u,t)
        if t.parent.name=='packs': unpack(t,MODELS/'llama'/t.name)
