# 好板统计：线宽、层占比、过孔、角度、拐角、电源线宽。usage: stats_pcb.py data.json
import json, sys, math, collections
M = 0.0254
r = json.load(open(sys.argv[1]))['result']
L = [(l[0], l[1] or '', l[2]*M, l[3]*M, l[4]*M, l[5]*M, round(l[6]*M, 3)) for l in r['lines']]
L = [l for l in L if math.hypot(l[4]-l[2], l[5]-l[3]) > 1e-4]
ln = lambda l: math.hypot(l[4]-l[2], l[5]-l[3])
tot = collections.Counter(); 
for l in L: tot[l[0]] += ln(l)
print(f"线段 {len(L)}，总长 顶层 {tot[1]:.0f} mm，底层 {tot[2]:.0f} mm，底层占比 {tot[2]/(tot[1]+tot[2]):.0%}")
# 线宽分布（按长度）
wd = collections.Counter()
for l in L: wd[l[6]] += ln(l)
print("线宽分布(按长度):", ", ".join(f"{w:.3f}mm:{v/sum(wd.values()):.0%}" for w, v in sorted(wd.items(), key=lambda x: -x[1])[:10]))
# 角度
ang = collections.Counter()
for l in L:
    a = math.degrees(math.atan2(l[5]-l[3], l[4]-l[2])) % 180
    k = min((0, 45, 90, 135, 180), key=lambda t: abs(a-t))
    ang['八方向' if abs(a-k) < 0.5 else '任意角'] += ln(l)
print("角度(按长度):", {k: f"{v/sum(ang.values()):.1%}" for k, v in ang.items()})
# 拐角：同网同层同宽、端点重合的两段
ends = collections.defaultdict(list)
for i, l in enumerate(L):
    ends[(l[0], l[1], round(l[2], 3), round(l[3], 3))].append((i, 0)); ends[(l[0], l[1], round(l[4], 3), round(l[5], 3))].append((i, 1))
corner = collections.Counter()
for k, v in ends.items():
    if len(v) != 2: continue
    (i, a), (j, b) = v
    li, lj = L[i], L[j]
    def vec(l, e):  # 从公共点指向外的方向
        return (l[4]-l[2], l[5]-l[3]) if e == 0 else (l[2]-l[4], l[3]-l[5])
    u, w = vec(li, a), vec(lj, b)
    c = (u[0]*w[0]+u[1]*w[1]) / (math.hypot(*u)*math.hypot(*w))
    inner = round(math.degrees(math.acos(max(-1, min(1, c)))))
    if inner >= 179: continue
    corner[inner if inner in (45, 90, 135) else ('<90' if inner < 90 else '其他钝角')] += 1
print("拐角内角计数:", dict(corner))
# 过孔
V = r['vias']; vc = collections.Counter(v[0] or '' for v in V)
gnd = sum(n for k, n in vc.items() if 'GND' in k.upper())
print(f"过孔 {len(V)}：地 {gnd}，其他 {len(V)-gnd}；尺寸(外径/孔 mm):", collections.Counter((round(v[3]*M, 2), round(v[4]*M, 2)) for v in V).most_common(4))
print("非地过孔最多的网络:", [(k, n) for k, n in vc.most_common() if 'GND' not in k.upper()][:15])
# 每网线宽
nw = collections.defaultdict(collections.Counter)
for l in L: nw[l[1]][l[6]] += ln(l)
big = [(n, dict(c)) for n, c in nw.items() if max(c) >= 0.3]
print("用了 ≥0.3mm 线宽的网络:")
for n, c in sorted(big): print("  ", n, {k: round(v, 1) for k, v in sorted(c.items())})
# 器件
comps = r['comps']
print("器件数", len(comps), "；底面器件", sum(1 for c in comps if c['layer'] == 2))
