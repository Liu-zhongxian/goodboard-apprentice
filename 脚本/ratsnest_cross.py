# 飞线交叉数：两个器件之间信号网络的焊盘直连线段，两两求交。usage: ratsnest_cross.py data.json A B
import json, sys, collections, itertools
M = 0.0254
r = json.load(open(sys.argv[1]))['result']; A, B = sys.argv[2], sys.argv[3]
cid = {c['id']: c for c in r['comps']}
P = collections.defaultdict(dict)
for p in r['pads']:
    if p[0] in cid and p[2]: P[cid[p[0]]['ref']].setdefault(p[2], (p[4]*M, p[5]*M))
bad = lambda n: 'GND' in n.upper() or any(k in n.upper() for k in ('3V3', 'VDD', 'VBAT', '5V', 'VBUS', '2V8', '1V5', '1V2'))
nets = [n for n in P[A] if n in P[B] and not bad(n)]
def cross(p1, p2, p3, p4):
    d = lambda a, b, c: (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    return d(p1, p2, p3)*d(p1, p2, p4) < 0 and d(p3, p4, p1)*d(p3, p4, p2) < 0
segs = [(n, P[A][n], P[B][n]) for n in nets]
x = [(a[0], b[0]) for a, b in itertools.combinations(segs, 2) if cross(a[1], a[2], b[1], b[2])]
print(f"{A}↔{B}：信号网络 {len(nets)} 根，飞线交叉 {len(x)} 处")
for a, b in x: print("  ", a, "×", b)
