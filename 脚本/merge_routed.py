# 把 route_gen 的布线结果（segments / via_list）套回导出数据，生成一份"布好线的板"，好用评估好板的脚本（diff_stats 等）按同一口径量。
# usage: merge_routed.py board.json routed.json out.json
import json, sys
d = json.load(open(sys.argv[1])); r = d.get('result', d); g = json.load(open(sys.argv[2]))
r['lines'] = [list(s) for s in g['segments']]; r['arcs'] = []
r['vias'] = [[v[0], v[1], v[2], v[3], v[4]] for v in g['via_list']]
r['poured'] = []
json.dump(d, open(sys.argv[3], 'w'), ensure_ascii=False)
