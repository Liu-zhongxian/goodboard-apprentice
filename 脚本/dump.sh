#!/bin/zsh
# usage: dump.sh <pcbUuid> <out.json>   打开 PCB 并导出几何数据
K=${0:A:h}; B="$K"
T=$(mktemp); { echo "await eda.dmt_EditorControl.openDocument(\"$1\"); await new Promise(r=>setTimeout(r,4000));"; cat "$K/dump_pcb.js"; } > $T
"$B/eda.sh" $T > "$2"; rm $T
python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));r=d.get("result") or {};print(d.get("success"), {k:len(v) for k,v in r.items() if isinstance(v,list)})' "$2"
