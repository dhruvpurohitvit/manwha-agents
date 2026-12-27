"""The real program, with the paintings shared out over many machines."""
import json,shutil,sys,threading,time
from pathlib import Path
from swarm import visual
from swarm.hardware_profiler import probe
from swarm.schemas import PanelBlueprint
from swarm.swarm_runner import Swarm
step,D=sys.argv[1],Path('projects/proof'); s=Swarm(D,probe(),(1280,720)); q=s.b.con.execute
if step=='write':
    s.plan('page',Path('lab/song.txt').read_text())
    th=threading.Thread(target=s._worker,args=(['lore','board'],),daemon=True); th.start()
    while q("select count(*) from tasks where kind in ('lore','board') and status not in ('done','dead')").fetchone()[0]: time.sleep(1)
    s.stop.set(); th.join(); s.gpu.close(); q('pragma wal_checkpoint(truncate)')
    for x in s.b.dead(): sys.exit(x['error'])
    for r in q("select key,result from tasks where kind='board' order by key"):
        for p in json.loads(r['result'])['panels']: print(p['framing'],'|',p['action'],'|',p['speaker'],':',p['line'])
    for c in s.lore.characters().values(): print(c.name,c.look,c.outfit)
elif step=='card':
    c=sorted(s.lore.characters().values(),key=lambda c:c.id)
    if int(sys.argv[2])<len(c): s.art.card(c[int(sys.argv[2])])
    s.art.close()
elif step=='panel':
    a=sorted((r['key'],r['payload']) for r in q("select key,payload from tasks where kind='art'"))[int(sys.argv[2])]
    p=PanelBlueprint(**json.loads(a[1])['panel']); out=Path('art')/str(p.seed); t=time.time()
    r=s.art.draw(p,s.w,s.h,out,sheets=s.lore.characters(),world=s.lore.about()['world']); s.art.close()
    (out/'result.json').write_text(json.dumps(r)); print(a[0],round(time.time()-t),'s',r)
else:
    real=visual.Artist.draw
    def draw(self,p,w,h,out,sheets,world=''):
        d=Path('art')/str(p.seed)
        if not (d/'result.json').is_file(): return real(self,p,w,h,out,sheets,world)
        shutil.copytree(d,out,dirs_exist_ok=True); r=json.loads((d/'result.json').read_text())
        return r|{k:str(out/Path(r[k]).name) for k in ('picture','talk','blink') if r.get(k)}
    visual.Artist.draw=draw; ok=s.run(); print(ok,s.episode(s.lore.about()['title']))
    for x in s.b.dead(): print(x['key'],x['error'][-400:])
    for r in q("select key,result from tasks where kind='check' order by key"): print(r['key'],r['result'])
    sys.exit(not ok)
