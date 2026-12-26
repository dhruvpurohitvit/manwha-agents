import sys,time,tempfile; sys.path.insert(0,'.')
from swarm.storyboard import Writer,SERVER,write_segment; from swarm.lore import Lore; import httpx; from swarm.blackboard import Blackboard
Q=["Two rival noodle chefs, Mei and grandpa Oskar, are forced to share one tiny kitchen in a cooking contest judged by a food critic who cannot taste",
"Priya the florist and Dana the firefighter keep pretending they are not in love while their town prepares for the flower festival",
"Captain Ilya, his sister Vera, the robot cook Bolt and a stowaway named Finn are stuck on a frozen moon with one working engine",
"A lighthouse keeper in 1890s Norway hears her drowned husband knocking every night",
"A street cat named Biscuit leads a lonely boy to a hidden library under the subway"]
pick=[int(x) for x in sys.argv[1:]] or range(len(Q))
for i in pick:
  q=Q[i]; t=time.time(); l=Lore(Blackboard(tempfile.mkdtemp()+'/b.db')); w=Writer('qwen3.5-2b',4096,False)
  try:
    l.ensure_bible(w,q); a=l.about(); print('\n##',q,'\n  ',round(time.time()-t),'s',a['title'],'|',a['genre'],'|',a['world'],'today='+a['today'],'|',l.open_threads())
    for c in l.characters().values(): print('  -',c.name,c.gender,c.role,'|',c.look,'|',c.outfit,'|',c.traits,'|',c.want,'|',c.voice,c.model)
    ps,h,st=write_segment(w,l.brief(1,q),12,101)
    for b in st['beats']: print('   BEAT',b)
    for p in ps: print('  ',p.framing[:5],p.place,'/',p.location,p.mood,'+'.join(c.id for c in p.cast),'::',(p.speaker or '-'),p.line)
    q2="Then a customs officer called Marta Kovacs arrives and searches everyone"
    from swarm.storyboard import extract
    l.save_handoff(h); l.learn(1,extract(w,l,1,ps,h,st['beats'],q)); print('  JOINED',l.join(w,2,q2),[ (c.name,c.gender,c.role,c.look,c.outfit) for c in l.characters().values()][-1])
    ps,h,st=write_segment(w,l.brief(2,q2),6,102)
    for b in st['beats']: print('   BEAT2',b)
    for p in ps: print('  ',p.framing[:5],p.place,'/',p.location,p.mood,'+'.join(c.id for c in p.cast),'::',(p.speaker or '-'),p.line)
    print('   total',round(time.time()-t),'s',st['calls'],'calls',flush=True)
  except Exception as e: print('FAILED',type(e).__name__,str(e)[:300],flush=True)
SERVER.stop()
