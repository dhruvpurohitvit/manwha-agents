#!/usr/bin/env bash
# tmp_time/run.sh <id> <size> <panels>
id=$1 size=$2 n=$3; out=$PWD/res/$id; mkdir -p "$out"
case $id in
 dragon) a="A shy baker's daughter in a mountain kingdom hides a wounded young dragon from the king's hunter"; b="The hunter finds burnt bread in the snow and follows the trail to the bakery";;
 heist) a="Three night-shift cleaners at a Mumbai bank discover the vault was robbed before they arrived"; b="One of them admits she kept the vault key, and the manager calls them all in";;
 office) a="Two rival chefs in Busan are forced to run one tiny restaurant together after their teacher disappears"; b="A letter from the missing teacher arrives hidden inside a fish";;
 hd) a="A retired boxer in Seoul searches for the gambler who ruined his little sister"; b="";;
esac
git archive --format=tar.gz --prefix=bear/ -o /tmp/src.tgz HEAD
t=$(date +%s); BEAR_SOURCE=/tmp/src.tgz bash install.sh > "$out/install.log" 2>&1; echo "install exit $? seconds $(( $(date +%s)-t ))" | tee "$out/summary.txt"
export PATH="$HOME/.local/bin:$PATH"; app=$HOME/.bear/app
base=$(free -m | awk '/Mem/{print $3}'); echo $base > /tmp/peak
( while sleep 1; do u=$(free -m | awk '/Mem/{print $3}'); [ "$u" -gt "$(cat /tmp/peak)" ] && echo $u > /tmp/peak; done ) & w=$!
i=0; for s in "$a" "$b"; do [ -n "$s" ] || continue; i=$((i+1)); t=$(date +%s)
 timeout 1500 bear make "$s" --art toon3d --size $size --panels $n --project projects/$id > "$out/make$i.log" 2>&1; echo "make$i exit $? wall $(( $(date +%s)-t ))" | tee -a "$out/summary.txt"; done
kill $w; echo "memory before $base peak $(cat /tmp/peak) MB" | tee -a "$out/summary.txt"
cd "$app"; cp projects/$id/episode.mp4 "$out/" ; for c in projects/$id/clips/s*; do cp $c/strip.jpg "$out/strip-$(basename $c).jpg"; done
.venv/bin/python - projects/$id/board.db > "$out/timing.txt" <<'P'
import sqlite3,sys,json
c=sqlite3.connect(sys.argv[1])
print("clip kind count sum mean first last_end retries")
for r in c.execute("SELECT segment,kind,count(*),round(sum(seconds),1),round(avg(seconds),1),min(started),max(started+seconds),sum(attempts-1) FROM tasks GROUP BY 1,2 ORDER BY 1,6"):
    t0=c.execute("SELECT min(started) FROM tasks WHERE segment=?",(r[0],)).fetchone()[0]; print(*r[:5],round((r[5] or t0)-t0),round((r[6] or t0)-t0),r[7])
for k,s,e in c.execute("SELECT key,status,error FROM tasks WHERE status<>'done' OR error IS NOT NULL"): print("BAD",k,s,(e or "")[-600:])
for r in c.execute("SELECT * FROM log"): print("LOG",*r[1:])
for k,v in c.execute("SELECT k,v FROM about"): print("ABOUT",k,v)
for k,v in c.execute("SELECT id,sheet FROM characters"): print("CAST",v)
for k,r in c.execute("SELECT key,result FROM tasks WHERE kind='board' AND result NOT NULL ORDER BY key"):
    d=json.loads(r); print(k,{x:y for x,y in d["stats"].items() if x!="beats"},"learned",d.get("learned"),"\nBEATS",d["stats"]["beats"],"\nSUMMARY",d["summary"])
    for p in d["panels"]: print(" ",p["index"],p["framing"],p["location"],p["mood"],[(m["id"],m["pose"],m["emotion"]) for m in p["cast"]],p["speaker"],"|",p["line"])
P
ffprobe -v error -show_entries format=duration -of csv=p=0 "$out/episode.mp4" | sed 's/^/video seconds /' | tee -a "$out/summary.txt"
cat "$out/timing.txt"; tail -5 "$out"/make*.log
