"""Real writer, long plan, no pictures: does the story follow what the user wrote?"""
import sys,time
from pathlib import Path
from swarm.storyboard import Writer
import swarm.storyboard as sb
from swarm.swarm_runner import Swarm
from swarm.hardware_profiler import probe
if len(sys.argv)>3: sb.MODELS  # the text model may be swapped below
s=Swarm(Path(sys.argv[1]),probe(),(1280,720)); t=time.time(); u=s.plan(sys.argv[3] if len(sys.argv)>3 else 'page',Path(sys.argv[2]).read_text())
import json
for n in range(1,int(u['last'])+1):
    for kind in ('lore','board'):
        r=s.b.con.execute("select key,payload,segment from tasks where key=?",(f's{n:04d}/{kind}',)).fetchone()
        task={'key':r[0],'payload':json.loads(r[1]),'segment':r[2],'kind':kind,'attempts':1,'max_attempts':3}
        out,_=getattr(s,'do_'+kind)(task); s.b.con.execute("update tasks set status='done',result=? where key=?",(json.dumps(out),r[0])); s.b.con.commit()
    if n==1:
        print(s.lore.about()); [print('*',c.name,'|',c.look,'|',c.body,'|',c.face,'|',c.outfit) for c in s.lore.characters().values()]
    print(f'--- part {n} ({round(time.time()-t)} s)'); [print(f"  {p['framing']:14} {p['action'][:150]} || {p['speaker'] or ''}: {p['line']}") for p in out['panels']]; print('  NEXT?',s.lore.handoff(n).question,flush=True)
Writer.unload()
