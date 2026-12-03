#!/bin/zsh
# usage: eda.sh <file.js>   runs JS body on EasyEDA via bridge
python3 -c 'import json,sys;print(json.dumps({"code":open(sys.argv[1]).read()}))' "$1" | curl -s -m 120 -X POST http://localhost:49620/execute -H "Content-Type: application/json" -d @-
echo
