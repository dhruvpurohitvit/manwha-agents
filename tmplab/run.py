import sys,time,tempfile,json,copy; sys.path.insert(0,'.')
from pathlib import Path
from swarm.storyboard import Writer,SERVER,write_segment,extract,_obj; from swarm.lore import Lore,CARRY_ON; from swarm.blackboard import Blackboard
LOG=[]; _a=Writer.ask; EXTRA=False
def ask(self,u,sch,seed,limit,*h):
    t=time.time(); o=_a(self,u,sch,seed,limit,*h); LOG.append((round(time.time()-t),len(u)//4))
    ln=lambda x:[f"{p['who']}: {p.get('line') or p.get('thought')}" for p in x['panels'] if 'line' in p or 'thought' in p]
    if 'names' in o: print('   PEOPLE',o)
    if 'beats' in o: print('   PLAN',{x:o.get(x) for x in ('answer','truth')},[b.get('event','')[:60] for b in o['beats'].values()])
    if 'panels' in o:
        print('   D1',json.dumps(ln(o),ensure_ascii=False))
        if EXTRA:
            b=_a(self,u,sch,seed+777,limit,*h); print('   D2',json.dumps(ln(b),ensure_ascii=False))
            j=_a(self,u.rsplit('\n\n',1)[0]+'\nSCRIPT A:\n'+'\n'.join(ln(o))+'\nSCRIPT B:\n'+'\n'.join(ln(b))+'\n\nWhich script has the better talk: people answer each other, hide what they want, and sound different?',_obj(better={"enum":["A","B"]}),1,20,.1); print('   JUDGE',j)
    if 'script doctor' in u: print('   R ',json.dumps([f"{k.split(' ',1)[1]}: {v}" for k,v in o.items()],ensure_ascii=False)); print('   FAULTS',[x for x in u.split('DRAFT:')[1].split('\n\nYou are')[0].splitlines() if '[' in x])
    return o
Writer.ask=ask
Q=[("A disgraced bodyguard has one night to bring a stolen prototype across a city where every gang wants it","The gang leader offers the bodyguard a deal inside a moving night train"),
("Two divorced pastry chefs must bake the wedding cake for their own daughter and discover they still love each other","The daughter finds an old love letter hidden in the recipe book"),
("A night nurse notices that every patient in room 9 describes the same woman standing behind her","The nurse checks the hospital cameras and sees who the woman is"),
("A clumsy wizard accidentally turns the king into a goose one hour before a royal speech","The goose escapes into the crowded market"),
("The clockmaker of a small island is found dead and all the clocks stop at a time that has not happened yet","The clockmaker's apprentice opens the locked workshop"),
("Aarav, his grandmother Leela and a runaway drone called Pip race across the desert to reach the last water tower before the raider Kesh","Kesh captures Pip and asks Aarav for the map"),("A night bus driver in Busan finds that the same passenger gets on at every stop.",CARRY_ON)]
i=int(sys.argv[1]); a,b=Q[i]; t0=time.time(); l=Lore(Blackboard(tempfile.mkdtemp()+'/b.db')); w=Writer('qwen3.5-2b',4096,False)
w.path=Path('models/Qwen3.5-2B-Q4_K_M.gguf' if sys.argv[2]=='2b' else '/tmp/big.gguf').resolve(); assert w.path.is_file()
print('## MODEL',sys.argv[2],'|',a)
l.ensure_bible(w,a); s=l.about(); print('CAST',round(time.time()-t0),'s |',s['title'],'|',s['genre'],'|',s['logline'],'|',s['world'],'|',l.open_threads())
for c in l.characters().values(): print('  -',c.name,c.gender,c.role,'|',c.traits,'|',c.want,'|',c.talks,'|',c.look,'|',c.body,'|',c.face,'|',c.outfit)
for n,q,size in (((1,a,22),(2,b,5)) if i<6 else ((1,a,5),(2,b,22))):
    t=time.time(); j=l.join(w,n,q)
    ps,h,st=write_segment(w,l.brief(n,q),size,100+n)
    print(f'\n# PART {n} ({size}):',q,'|',round(time.time()-t),'s | joined',j,'| answered:',h.answered,'| question:',h.question,'\nSUMMARY',h.summary)
    for p_,e in zip(st['parts'],st['beats']): print('  BEAT',p_,':',e)
    for p in ps: print('  ',p.framing,p.angle,p.camera,p.mood,p.delivery,p.noise,p.sfx,'PEAK' if p.peak else '','|',p.place,'|',p.action,'|','+'.join(f'{c.id}:{c.emotion}' for c in p.cast),'::',(p.speaker or '-'),p.line)
    t=time.time(); l.save_handoff(h); l.remember(n,h.summary); l.learn(n,extract(w,l,n,ps,h,st['beats'],q)); print('FACTS',round(time.time()-t),'s',[f'{f.subject} {f.predicate} {f.object}' for f in l.facts(n+1)],flush=True)
print('CALLS',LOG); print('total',round(time.time()-t0),st['calls'],'calls'); SERVER.stop()
import re; print('MEMORY',w.path.stat().st_size//2**20,'MB file',re.findall(r'.*(?:buffer size|KV self size).*',Path('models/llama-server.log').read_text())[:8])
