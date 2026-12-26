import http from 'http';import fs from 'fs';import path from 'path';
import {fileURLToPath} from 'url';
const root=path.dirname(fileURLToPath(import.meta.url));
export const start=()=>new Promise(r=>{const s=http.createServer((q,a)=>{const u=decodeURIComponent(q.url.split('?')[0]);if(u==='/'){a.setHeader('content-type','text/html');return a.end('<!doctype html><body style="margin:0;background:#fff">')}
const f=path.join(root,path.normalize(u));if(!f.startsWith(root)||!fs.existsSync(f)){a.statusCode=404;return a.end()}fs.createReadStream(f).pipe(a)});s.listen(0,'127.0.0.1',()=>r(s))});
