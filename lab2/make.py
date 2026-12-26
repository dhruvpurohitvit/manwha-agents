# Builds composite inputs and prompts for the painting test.
import json,subprocess,sys,pathlib
from PIL import Image
root=pathlib.Path(__file__).resolve().parent; T=pathlib.Path(sys.argv[1])
LOOK={'jin':'a young Korean man with short black hair, wearing a dark charcoal hoodie','min':'a young Korean man with ash-blond hair, wearing a white shirt, navy school vest and orange tie','hana':'a young Korean woman with long dark navy-blue hair, wearing a white short-sleeved shirt, navy vest and blue bow tie'}
FEEL={'calm':'calm cold stare, mouth closed','angry':'furious, brows pulled down, teeth clenched','smug':'cruel confident smirk','shocked':'eyes wide with shock, mouth open','determined':'determined, jaw set','afraid':'afraid, eyes wide'}
def c(i,pose,emo): return {'id':i,'pose':pose,'emotion':emo}
P={'jin':[('ref','close','day','street','eye',[c('jin','stand','calm')]),('1','close','night','alley','low',[c('jin','stand','angry')]),('2','medium','night','street','eye',[c('jin','guard','determined')]),('3','wide','dusk','rooftop','low',[c('jin','stand','determined')])],
 'min':[('ref','close','day','street','eye',[c('min','stand','calm')]),('1','close','menace','alley','low',[c('min','stand','smug')]),('2','medium','day','corridor','eye',[c('min','point','angry')]),('3','wide','night','alley','low',[c('min','punch','angry')])],
 'hana':[('ref','close','day','street','eye',[c('hana','stand','calm')]),('1','close','dusk','rooftop','eye',[c('hana','stand','afraid')]),('2','medium','dusk','classroom','eye',[c('hana','arms_crossed','determined')])],
 'duo':[('1','medium','dusk','rooftop','eye',[c('min','stand','angry'),c('jin','stand','determined')]),('2','clash','night','street','eye',[c('jin','punch','angry'),c('min','guard','shocked')]),('open','close','night','alley','low',[c('jin','stand','angry')])]}
LIGHT={'night':'cold moonlight, cyan rim light, deep navy shadows','dusk':'orange sunset rim light, violet shadows','day':'bright daylight, crisp shadows','menace':'face almost entirely in black shadow with glowing eyes, blood-red light'}
q=[];n=0
for g,l in P.items():
  for name,f,m,loc,a,cast in l:
    n+=1; q.append((g,name,{'framing':f,'mood':m,'location':loc,'angle':a,'seed':n if name!='open' else 2,'speaker':cast[0]['id'],'cast':cast,'w':1024,'h':576,'out':str(T/f'{g}-{name}')}))
r=subprocess.run(['node',str(root.parent/'renderer/server.mjs')],input='\n'.join(json.dumps(x[2]) for x in q)+'\n',text=True,capture_output=True).stdout.splitlines()[1:]
for (g,name,p),l in zip(q,r):
  L=json.loads(l)['layers']; im=Image.open(L['bg']).convert('RGBA')
  for k in ('env','ch_open' if name=='open' and 'ch_open' in L else 'ch','fx'):
    if k in L: im.alpha_composite(Image.open(L[k]).convert('RGBA'))
  im.convert('RGB').save(root/f'{g}-{name}.png')
  who=' and '.join(f"{LOOK[x['id']]}, {FEEL[x['emotion']]}" for x in p['cast'])
  t=f"Repaint the first image as a finished panel of a high-budget Korean action manhwa. It shows {who}. Keep the exact pose, camera angle, hairstyle, hair colour, clothes, colours and composition of the first image. "+('Give the character the same face as in the second image. ' if name!='ref' and g!='duo' else '')+f"Semi-realistic adult faces: long sharp jaw, straight nose, small narrow intense eyes with heavy black upper lashes, strong neck. Crisp black ink lines of varying weight, glossy hair with fine highlight strands, hard-edged cel shadows with soft airbrushed gradients, tense fabric folds. Lighting: {LIGHT[p['mood']]}. No text."
  (root/f'{g}-{name}.txt').write_text(t)
