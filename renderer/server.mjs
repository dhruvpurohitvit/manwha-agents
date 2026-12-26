// Local-only drawing service. Reads one JSON panel per line on stdin, writes layers to disk, answers one JSON line.
import {createRequire} from 'module';import {start} from './serve.js';import {buildSync} from 'esbuild';import fs from 'fs';import path from 'path';import readline from 'readline';import {fileURLToPath} from 'url';
const here=path.dirname(fileURLToPath(import.meta.url));process.chdir(here);
let pw;for(const f of[()=>createRequire(import.meta.url)('playwright'),()=>createRequire('/')('playwright'),()=>createRequire(import.meta.url)('playwright-core')])try{pw=f();break}catch{}
// Use a matching Chromium if there is one, otherwise the Edge or Chrome already on the computer.
const launch=async args=>{let e;for(const channel of[process.env.BEAR_BROWSER,undefined,'msedge','chrome'].filter((c,i)=>c||i===1))try{return await pw.chromium.launch({channel,args})}catch(x){e=x}throw e};
fs.mkdirSync('out',{recursive:true});buildSync({absWorkingDir:here,entryPoints:['src/main.js'],bundle:true,outfile:'out/main.js',format:'iife',logLevel:'error'});
const s=await start(),gpu=process.env.BEAR_GPU==='1',b=await launch(gpu?['--ignore-gpu-blocklist','--enable-gpu']:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']);
const p=await b.newPage();await p.goto(`http://127.0.0.1:${s.address().port}/`);await p.addScriptTag({path:'out/main.js'});await p.evaluate(()=>init());const gl=await p.evaluate(()=>{const g=document.createElement('canvas').getContext('webgl2'),d=g?.getExtension('WEBGL_debug_renderer_info');return d?g.getParameter(d.UNMASKED_RENDERER_WEBGL):'unknown'});console.error('drawing on:',gl);console.log('{"ready":true}');
for await(const l of readline.createInterface({input:process.stdin})){try{const q=JSON.parse(l),r=await p.evaluate(q=>panel(q),q);fs.mkdirSync(q.out,{recursive:true});for(const[k,v]of Object.entries(r.layers)){const f=path.join(q.out,k+'.png');fs.writeFileSync(f+'.tmp',Buffer.from(v.split(',')[1],'base64'));fs.renameSync(f+'.tmp',f);r.layers[k]=f}console.log(JSON.stringify({ok:true,...r}))}catch(e){console.log(JSON.stringify({ok:false,error:String(e.message||e).slice(0,500)}))}}
await b.close();s.close();
