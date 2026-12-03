# R1-1 引脚顺序交叉：全板信号网络飞线（每个网络按最小生成树连焊盘）两两求交，按器件对汇总。
# usage: cross_all.py data.json [--remap=remap.json] [--top=12]
import json, sys, math, collections, itertools
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
r = json.load(open(argv[0]))['result']
remap = json.load(open(opt['remap'])) if 'remap' in opt else {}
cid = {c['id']: c for c in r['comps']}
PWR = ('GND', '3V3', 'VDD', 'VBAT', '5V', 'VBUS', '2V8', '1V5', '1V2', 'VCC', 'VIN', 'VOUT', 'VSYS')
bad = lambda n: not n or any(k in n.upper() for k in PWR)
pads = collections.defaultdict(dict)   # net -> {(ref,num): (x,y)}
for p in r['pads']:
    if p[0] not in cid: continue
    ref = cid[p[0]]['ref']; net = p[2] or ''
    if ref in remap and p[1] in remap[ref]: net = remap[ref][p[1]]
    if not bad(net): pads[net].setdefault((ref, p[1]), (p[4]*M, p[5]*M))
edges = []
for net, ps in pads.items():
    ks = list(ps)
    if len(ks) < 2: continue
    done = {ks[0]}
    while len(done) < len(ks):
        a, b = min(((a, b) for a in done for b in ks if b not in done), key=lambda e: math.dist(ps[e[0]], ps[e[1]]))
        done.add(b)
        if a[0] != b[0]: edges.append((net, a, b, ps[a], ps[b]))
def cross(p1, p2, p3, p4):
    d = lambda a, b, c: (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    return d(p1, p2, p3)*d(p1, p2, p4) < 0 and d(p3, p4, p1)*d(p3, p4, p2) < 0
X = [(e, f) for e, f in itertools.combinations(edges, 2) if cross(e[3], e[4], f[3], f[4])]
# 同一器件对之间的交叉 = 引脚顺序问题（R1-1 的核心）；不同器件对之间的交叉 = 走线要换层或绕开
pair = lambda e: tuple(sorted((e[1][0], e[2][0])))
same = collections.Counter(pair(e) for e, f in X if pair(e) == pair(f))
diff = collections.Counter(tuple(sorted((pair(e), pair(f)))) for e, f in X if pair(e) != pair(f))
print(f"信号飞线 {len(edges)} 根，交叉 {len(X)} 处：同一器件对内 {sum(same.values())}，不同器件对之间 {sum(diff.values())}")
k = int(opt.get('top', 12))
print("同一器件对内（引脚顺序反了）:", ", ".join(f"{a}↔{b}:{v}" for (a, b), v in same.most_common(k)) or "无")
print("不同器件对之间最多:", "; ".join(f"{p}×{q}:{v}" for (p, q), v in diff.most_common(k)))
nlink = collections.Counter(pair(e) for e in edges)
print("器件对内交叉比例（交叉数 / 两两组合数，只列 ≥ 4 根线的器件对）:")
for pr, n in sorted(nlink.items(), key=lambda x: -same.get(x[0], 0)/max(1, x[1]*(x[1]-1)/2)):
    if n >= 4 and same.get(pr): print(f"  {pr[0]}↔{pr[1]}: {n} 根，交叉 {same[pr]}，比例 {same[pr]/(n*(n-1)/2):.0%}")
if 'json' in opt:
    pairs = [dict(a=pr[0], b=pr[1], links=n, cross=same.get(pr, 0), ratio=round(same.get(pr, 0)/(n*(n-1)/2), 3)) for pr, n in nlink.items() if n >= 2]
    json.dump(dict(total=len(X), same=sum(same.values()), pairs=pairs), open(opt['json'], 'w'), ensure_ascii=False, indent=1)
