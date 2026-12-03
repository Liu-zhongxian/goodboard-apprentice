# 网络明细：每根网络的层、线宽、长度、过孔位置，及指定焊盘间距离。
# usage: netinfo.py data.json NET1,NET2 [REF.PIN-REF.PIN ...]
import json, sys, math, collections
M = 0.0254
r = json.load(open(sys.argv[1]))['result']
nets = sys.argv[2].split(',')
cid = {c['id']: c for c in r['comps']}
pad = {}
for p in r['pads']:
    if p[0] in cid: pad.setdefault((cid[p[0]]['ref'], p[1]), (p[4]*M, p[5]*M, p[3], p[2]))
for n in nets:
    ls = [l for l in r['lines'] if l[1] == n]
    by = collections.defaultdict(float); w = collections.Counter()
    for l in ls:
        d = math.hypot(l[4]-l[2], l[5]-l[3])*M; by['顶' if l[0] == 1 else '底'] += d; w[round(l[6]*M, 3)] += d
    vs = [(round(v[1]*M, 1), round(v[2]*M, 1), round(v[3]*M, 2)) for v in r['vias'] if v[0] == n]
    ps = sorted(f"{k[0]}.{k[1]}" for k, v in pad.items() if v[3] == n)
    print(f"{n}: 走线 {dict((k, round(v, 1)) for k, v in by.items())} mm，线宽 {dict((k, round(v, 1)) for k, v in w.items())}，过孔 {len(vs)} {vs[:8]}")
    print(f"   焊盘: {' '.join(ps[:20])}{' …' if len(ps) > 20 else ''}")
for q in sys.argv[3:]:
    a, b = q.split('-'); ra, pa = a.split('.'); rb, pb = b.split('.')
    A, B = pad[(ra, pa)], pad[(rb, pb)]
    print(f"{q}: {math.hypot(A[0]-B[0], A[1]-B[1]):.2f} mm（{'顶' if A[2]==1 else '底'}→{'顶' if B[2]==1 else '底'}）")
