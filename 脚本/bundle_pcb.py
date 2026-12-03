# 长斜线与成束线统计。usage: bundle_pcb.py data.json [--long=5] [--maxpitch=0.8] [--minov=2]
# 输出：各方向线段长度分布；长斜线清单；成束（同层、同方向、不同网络、相邻平行段）的中心距分布、束大小、束长
import json, sys, math, collections
M = 0.0254
args = dict(a[2:].split('=') for a in sys.argv[2:] if a.startswith('--'))
LONG = float(args.get('long', 5)); MAXP = float(args.get('maxpitch', 0.8)); MINOV = float(args.get('minov', 2))
r = json.load(open(sys.argv[1]))['result']
L = []
for l in r['lines']:
    sx, sy, ex, ey = l[2]*M, l[3]*M, l[4]*M, l[5]*M
    n = math.hypot(ex-sx, ey-sy)
    if n < 1e-4: continue
    a = math.degrees(math.atan2(ey-sy, ex-sx)) % 180
    k = min((0, 45, 90, 135, 180), key=lambda t: abs(a-t)) % 180
    if abs(a - k) > 0.5 and abs(a-180) > 0.5: k = None
    L.append(dict(layer=l[0], net=l[1] or '', s=(sx, sy), e=(ex, ey), w=round(l[6]*M, 3), len=n, dir=k))
name = {0: '横', 90: '竖', 45: '斜', 135: '斜', None: '任意'}

def q(xs, ps=(0.1, 0.5, 0.9)):
    xs = sorted(xs)
    return '/'.join(f"{xs[min(len(xs)-1, int(p*len(xs)))]:.2f}" for p in ps) if xs else '-'

print("== 方向占比（按长度）与线段长度 P10/P50/P90 (mm) ==")
for lay in (1, 2):
    S = [s for s in L if s['layer'] == lay]
    tot = sum(s['len'] for s in S) or 1
    by = collections.defaultdict(list)
    for s in S: by[name[s['dir']]].append(s['len'])
    print(f"层{lay}: " + "；".join(f"{k} {sum(v)/tot:.0%} 段长{q(v)} 最长{max(v):.1f}" for k, v in by.items()))

print(f"\n== 长斜线（≥{LONG} mm）==")
LD = [s for s in L if s['dir'] in (45, 135) and s['len'] >= LONG and s['w'] < 0.3]
dsum = sum(s['len'] for s in L if s['dir'] in (45, 135) and s['w'] < 0.3) or 1
print(f"信号线中长斜线 {len(LD)} 段，占全部斜线长度 {sum(s['len'] for s in LD)/dsum:.0%}")
for s in sorted(LD, key=lambda s: -s['len'])[:25]:
    print(f"  层{s['layer']} {s['net']:<22} {s['len']:5.1f} mm  ({s['s'][0]:.1f},{s['s'][1]:.1f})→({s['e'][0]:.1f},{s['e'][1]:.1f}) w={s['w']}")

# 成束：同层同方向不同网络，垂直距离 ≤ MAXP，投影重叠 ≥ MINOV
def frame(s):
    d = math.radians(s['dir']); u = (math.cos(d), math.sin(d)); nrm = (-u[1], u[0])
    t0 = s['s'][0]*u[0]+s['s'][1]*u[1]; t1 = s['e'][0]*u[0]+s['e'][1]*u[1]
    return min(t0, t1), max(t0, t1), s['s'][0]*nrm[0]+s['s'][1]*nrm[1]
grp = collections.defaultdict(list)
for i, s in enumerate(L):
    if s['dir'] is None or s['w'] >= 0.3 or s['net'] in ('', 'GND', 'AGND'): continue
    grp[(s['layer'], s['dir'])].append((i, *frame(s)))
pairs = []
for (lay, d), G in grp.items():
    G.sort(key=lambda g: g[3])
    for a in range(len(G)):
        for b in range(a+1, len(G)):
            i, a0, a1, an = G[a]; j, b0, b1, bn = G[b]
            if bn - an > MAXP: break
            if L[i]['net'] == L[j]['net']: continue
            ov = min(a1, b1) - max(a0, b0)
            if ov >= MINOV and bn - an > 0.05:
                pairs.append((i, j, bn-an, ov, lay, d))
# 只保留每段在每一侧最近的邻居（避免隔一根也算）
best = {}
for i, j, p, ov, lay, d in pairs:
    for x, y in ((i, j), (j, i)):
        key = (x, 1 if (x == i) else -1)
        if key not in best or p < best[key][2]: best[key] = (x, y, p, ov, lay, d)
adj = {(min(x, y), max(x, y)): (p, ov, lay, d) for x, y, p, ov, lay, d in best.values()}
print(f"\n== 相邻平行信号线（中心距 ≤ {MAXP} mm，重叠 ≥ {MINOV} mm）==")
for lay in (1, 2):
    for dd, nm in ((0, '横'), (90, '竖'), (45, '斜45'), (135, '斜135')):
        ps = [v[0] for v in adj.values() if v[2] == lay and v[3] == dd]
        if ps: print(f"层{lay} {nm}: {len(ps)} 对，中心距 P10/P50/P90 = {q(ps)} mm，重叠长 P50 {q([v[1] for v in adj.values() if v[2]==lay and v[3]==dd], (0.5,))} mm")
allp = [v[0] for v in adj.values()]
hist = collections.Counter(round(p, 2) for p in allp)
gaps = [v[0] - (L[x]['w']+L[y]['w'])/2 for (x, y), v in adj.items()]
print(f"边到边间隙 P10/P50/P90 = {q(gaps)} mm；间隙最常见:", ", ".join(f"{k}:{v}" for k, v in collections.Counter(round(g, 2) for g in gaps).most_common(5)))
wpair = collections.Counter(tuple(sorted((L[x]['w'], L[y]['w']))) for (x, y) in adj)
print("成对线宽最常见:", ", ".join(f"{k}:{v}" for k, v in wpair.most_common(4)))
print("中心距最常见:", ", ".join(f"{k}:{v}" for k, v in hist.most_common(8)))
# 束：并查集
par = {}
def f(x):
    while par.setdefault(x, x) != x: x = par[x]
    return x
for (x, y) in adj: par[f(x)] = f(y)
B = collections.defaultdict(set)
for x in par: B[f(x)].add(x)
bund = []
for segs in B.values():
    nets = {L[i]['net'] for i in segs}
    if len(nets) < 3: continue
    bund.append((len(nets), sum(L[i]['len'] for i in segs), nets, segs))
bund.sort(key=lambda b: -b[0])
tot_sig = sum(s['len'] for s in L if s['w'] < 0.3 and s['net'] not in ('', 'GND', 'AGND'))
print(f"\n== 束（≥3 根不同网络连成一组）：{len(bund)} 束，所含线段长度占信号线 {sum(b[1] for b in bund)/tot_sig:.0%} ==")
for n, ln, nets, segs in bund[:12]:
    lay = collections.Counter(L[i]['layer'] for i in segs).most_common(1)[0][0]
    dirs = collections.Counter(name[L[i]['dir']] for i in segs)
    xs = [c for i in segs for c in (L[i]['s'][0], L[i]['e'][0])]; ys = [c for i in segs for c in (L[i]['s'][1], L[i]['e'][1])]
    print(f"  {n} 根，层{lay}，段长合计 {ln:.0f} mm，方向 {dict(dirs)}，范围 x[{min(xs):.0f},{max(xs):.0f}] y[{min(ys):.0f},{max(ys):.0f}]：{', '.join(sorted(nets))[:110]}")
