# 两个器件之间的连线分析：引脚顺序交叉数、每根线的层/长度/过孔。
# usage: fanout_pcb.py data.json 主器件 对端器件
import json, sys, math, collections, itertools
M = 0.0254
r = json.load(open(sys.argv[1]))['result']; A, B = sys.argv[2], sys.argv[3]
cid = {c['id']: c for c in r['comps']}
pads = collections.defaultdict(list)
for p in r['pads']:
    if p[0] in cid: pads[cid[p[0]]['ref']].append((p[1], p[2], p[4]*M, p[5]*M))
def dedup(lst): return list({(a, b): (a, b, x, y) for a, b, x, y in lst}.values())
pa, pb = dedup(pads[A]), dedup(pads[B])
skip = lambda n: (not n) or 'GND' in n.upper() or n.upper().startswith(('VDD', 'AVDD', 'ESP_3V3', '3V3', '+3V3', 'VBAT', '+5V'))
nb = {}
for num, n, x, y in pb:
    if not skip(n): nb.setdefault(n, (num, x, y))
links = []
for num, n, x, y in pa:
    if n in nb: links.append((n, num, x, y, *nb[n]))
key = lambda s: int(''.join(c for c in s if c.isdigit()) or 0)
links.sort(key=lambda l: key(l[1]))
print(f"{A} ↔ {B} 信号连线 {len(links)} 根（不含电源地）")
inv = sum(1 for a, b in itertools.combinations(links, 2) if (key(a[1]) - key(b[1])) * (key(a[4]) - key(b[4])) < 0)
inv2 = sum(1 for a, b in itertools.combinations(links, 2) if (key(a[1]) - key(b[1])) * (key(a[4]) - key(b[4])) > 0)
print(f"引脚顺序交叉对数：{min(inv, inv2)}（按两边引脚号顺序；同向或反向取小的）")
segs = collections.defaultdict(list)
for l in r['lines']: segs[l[1]].append(l)
vias = collections.Counter(v[0] for v in r['vias'])
print(f"{'网络':12s} {A}脚 {B}脚  直线mm  走线mm  绕行  顶mm  底mm  过孔")
for n, na, xa, ya, nbn, xb, yb in links:
    d = math.hypot(xa-xb, ya-yb)
    t = sum(math.hypot(s[4]-s[2], s[5]-s[3])*M for s in segs[n] if s[0] == 1)
    b = sum(math.hypot(s[4]-s[2], s[5]-s[3])*M for s in segs[n] if s[0] == 2)
    print(f"{n:12s} {na:>4s} {nbn:>4s}  {d:6.1f}  {t+b:6.1f}  {(t+b)/d if d else 0:4.1f}  {t:5.1f} {b:5.1f}  {vias[n]}")
