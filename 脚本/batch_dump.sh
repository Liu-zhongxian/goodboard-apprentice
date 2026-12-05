#!/bin/zsh
# usage: batch_dump.sh outdir "uuid|slug" ...
K=${0:A:h}; S=$(mktemp -d)
out=$1; shift
for it in "$@"; do
  u=${it%%|*}; slug=${it##*|}
  cat > $S/_op.js <<JS
await eda.dmt_Project.openProject("$u"); await new Promise(r=>setTimeout(r,5000));
return (await eda.dmt_Pcb.getAllPcbsInfo()).map(p=>p.name+'|'+p.uuid);
JS
  pcbs=$("$K/eda.sh" $S/_op.js | python3 -c 'import json,sys;print("\n".join(json.load(sys.stdin).get("result") or []))')
  n=0
  for p in ${(f)pcbs}; do
    n=$((n+1)); pu=${p##*|}; f="$out/$slug.json"; [ $n -gt 1 ] && f="$out/$slug-$n.json"
    echo "== $slug ${p%%|*}"; "$K/dump.sh" $pu "$f"
  done
done
