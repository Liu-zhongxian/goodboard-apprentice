# 粗布检查（第 1 层，布局期可布线性）
# 只用器件摆放和网络（忽略板上已有的线和孔），在网格上用"协商拥堵"(PathFinder) 迷宫布线粗布一遍，
# 输出：布不通的连接、拥堵热点(R1-2)、绕远的连接和被圈住的器件(R1-4)、过孔数、总线长；以及与实际走线的线长对比。
# usage: coarse_route.py data.json out_prefix [--tier=high|low] [--grid=mm] [--remap=remap.json] [--iters=8] [--skip=GND,AGND]
import json, sys, math, heapq, collections, time
PWRK = ('3V3', 'VDD', 'VBAT', '5V', 'VBUS', '2V8', '1V5', '1V2', 'VCC', 'VIN', 'VOUT', 'VSYS', 'BAT', 'PW_', '3.9V', '3R3', '4R2', '3.3V', '1.8V', '2.8V', '1.2V', '5.0V')
from shapely.geometry import Polygon as SPoly, Point
from shapely.ops import unary_union
sys.path.insert(0, __file__.rsplit('/', 1)[0])
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
TIER = opt.get('tier', 'high')
P = {  # 档位参数（初值，待考试标定）
    'high': dict(grid=0.30, clear=0.10, via_cost=1.0, bot_cost=1.0),
    'low':  dict(grid=0.50, clear=0.25, via_cost=1.0, bot_cost=1.0),   # 2026-12-04 用 4 块低密度好板标定：底层占比 粗布 41–58% ≈ 实物 33–60%（原值 3/3 只估出 1%）
}[TIER]
P['via_cost'] = float(opt.get('via_cost', P['via_cost']))
G = float(opt.get('grid', P['grid'])); ITERS = int(opt.get('iters', 8))
SKIP = set(opt.get('skip', 'GND,AGND,GND1,GND2,GND3').split(','))
r = json.load(open(argv[0]))['result']; OUT = argv[1]

def seg_poly(pg):
    pts = []; i = 0
    while i < len(pg):
        t = pg[i]
        if isinstance(t, str):
            if t == 'L':
                i += 1
                while i+1 < len(pg) and not isinstance(pg[i], str):
                    pts.append((pg[i], pg[i+1])); i += 2
                continue
            if t in ('ARC', 'CARC'): pts.append((pg[i+2], pg[i+3])); i += 4; continue
            if t == 'CIRCLE':   # 圆：CIRCLE 圆心x 圆心y 半径
                cx, cy, rr = pg[i+1:i+4]; pts += [(cx+rr*math.cos(a/32*math.pi), cy+rr*math.sin(a/32*math.pi)) for a in range(64)]; i += 4; continue
            if t == 'R':   # 矩形：R 左上x 左上y 宽 高 旋转 圆角
                x, y, w, h = pg[i+1:i+5]; a_ = math.radians(pg[i+5] if len(pg) > i+5 and isinstance(pg[i+5], (int, float)) else 0); pts += [(x+u*math.cos(a_)-v*math.sin(a_), y+u*math.sin(a_)+v*math.cos(a_)) for u, v in ((0, 0), (w, 0), (w, -h), (0, -h))]; i += 7; continue   # 绕左上角旋转（逆时针为正）
            i += 1; continue
        if i+1 < len(pg): pts.append((pg[i], pg[i+1]))
        i += 2
    return pts

# ---------- 可布区域：所有铺铜外形的并集（已避开天线净空和板边） ----------
polys = []
for p in r['pours']:
    pts = [(x*M, y*M) for x, y in seg_poly(p[2]['polygon'] if isinstance(p[2], dict) else p[2])]
    if len(pts) >= 3:
        pg = SPoly(pts).buffer(0)
        if pg.area > 1: polys.append(pg)
if not polys:   # 没铺铜的板（第三批紫外线检测板）：用板框当可布区域
    for p in r['polys']:
        if p[0] != 11: continue
        pts = [(x*M, y*M) for x, y in seg_poly(p[2]['polygon'] if isinstance(p[2], dict) else p[2])]
        if len(pts) >= 3 and SPoly(pts).buffer(0).area > 1: polys.append(SPoly(pts).buffer(0))
if not polys:   # 板框由几段圆弧拼成、拼不成闭合图形（嘉立创小熊）：用布局统计里的板框拼法（拼不上退回凸包）
    import pathlib
    _ns = {'__file__': str(pathlib.Path(__file__).with_name('layout_stats.py'))}
    exec(open(_ns['__file__']).read().split("# 器件分类")[0].replace("argv = [", "_argv = [").replace("opt = dict(", "_opt = dict("), _ns)
    _ol = _ns['outline_of'](r)
    if _ol is not None: polys.append(_ol.buffer(0))
area = unary_union(polys).buffer(-0.2)
x0, y0, x1, y1 = area.bounds
NX, NY = int((x1-x0)/G)+1, int((y1-y0)/G)+1; N = NX*NY
cell = lambda x, y: (min(NX-1, max(0, int((x-x0)/G))), min(NY-1, max(0, int((y-y0)/G))))
inside = bytearray(N)
for j in range(NY):
    for i in range(NX):
        if area.contains(Point(x0+(i+.5)*G, y0+(j+.5)*G)): inside[j*NX+i] = 1

# ---------- 焊盘 ----------
cid = {c['id']: c for c in r['comps']}
remap = json.load(open(opt['remap'])) if 'remap' in opt else {}
pads, seen = [], set()
for p in sorted(r['pads'], key=lambda p: p[0] not in cid):
    k = (round(p[4], 1), round(p[5], 1), p[3], p[1])
    if k in seen: continue
    seen.add(k)
    ref = cid[p[0]]['ref'] if p[0] in cid else ''
    net = p[2] or ''
    if ref in remap and p[1] in remap[ref]: net = remap[ref][p[1]]
    sh = p[7] if isinstance(p[7], list) else ['RECT', 20, 20]
    w, h = (sh[1]*M, sh[2]*M) if len(sh) >= 3 else (0.5, 0.5)
    if round(p[6] or 0) % 180 == 90: w, h = h, w
    lays = (0, 1) if p[3] == 12 else ((0,) if p[3] == 1 else (1,))
    pads.append(dict(ref=ref, num=p[1], net=net, x=p[4]*M, y=p[5]*M, w=w, h=h, lays=lays))
if 'skip' not in opt: SKIP |= {p['net'] for p in pads if p['net'] and 'GND' in p['net'].upper()}   # 1SYS_GND 这类带前缀的地也走铺铜（照相机板）
nets = sorted({p['net'] for p in pads if p['net'] and p['net'] not in SKIP})
nid = {n: i for i, n in enumerate(nets)}
# owner[layer][cell]: -1 空，-2 禁止（无网络焊盘、跳过的网络焊盘），>=0 该网络的焊盘
owner = [[-1]*N for _ in range(2)]
cdist = [dict(), dict()]   # 格子归离它最近的焊盘（细间距焊盘间距 = 网格时，中间格不再判成冲突）
padcells = []
for p in pads:
    o = nid.get(p['net'], -2)
    cl = float(opt.get('ring', 0))   # 间隙环：网格本身≈线距，默认不再外扩，免得细间距焊盘互相堵死
    i0, j0 = cell(p['x']-p['w']/2-cl, p['y']-p['h']/2-cl); i1, j1 = cell(p['x']+p['w']/2+cl, p['y']+p['h']/2+cl)
    core = set()
    for L in p['lays']:
        for j in range(j0, j1+1):
            for i in range(i0, i1+1):
                c = j*NX+i
                cx, cy = x0+(i+.5)*G, y0+(j+.5)*G
                incore = abs(cx-p['x']) <= max(p['w']/2, G/2) and abs(cy-p['y']) <= max(p['h']/2, G/2)
                if incore: core.add(L*N+c)
                cur = owner[L][c]
                dd = math.hypot(cx-p['x'], cy-p['y'])
                if incore and o >= 0:
                    if cur in (-1, o) or cur <= -3: owner[L][c] = o; cdist[L][c] = dd
                    elif cur >= 0 and dd < cdist[L].get(c, 1e9) - 1e-6: owner[L][c] = o; cdist[L][c] = dd
                    elif cur >= 0 and abs(dd - cdist[L].get(c, 1e9)) <= 1e-6: owner[L][c] = -2   # 真正等距才算冲突
                    continue
                elif cur == -1: owner[L][c] = -2 if o < 0 else -3 - o   # 焊盘的间隙环：只有本网络能进
                elif cur != o and cur != -3 - o: owner[L][c] = -2
    if o >= 0:   # 每个有网络的焊盘至少占住中心所在的格（细间距时可能一格都没分到）
        i, j = cell(p['x'], p['y'])
        for L in p['lays']:
            c = j*NX+i
            if owner[L][c] != o: owner[L][c] = o; cdist[L][c] = 0.0
            core.add(L*N+c)
    if not core:
        i, j = cell(p['x'], p['y']); core = {L*N+j*NX+i for L in p['lays']}
    for s_ in core:   # 焊盘和周围一格总是可布：板边连接器的焊盘常落在铺铜框外
        c_ = s_ % N; ci, cj = c_ % NX, c_ // NX
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if 0 <= ci+di < NX and 0 <= cj+dj < NY: inside[(cj+dj)*NX+ci+di] = 1
    p['cells'] = core
    if o >= 0: padcells.append(p)
def passable(L, c, n):
    o = owner[L][c]
    return inside[c] and (o == -1 or o == n or o == -3 - n)

# ---------- 连接：每个网络按 Prim 顺序逐个接焊盘 ----------
bynet = collections.defaultdict(list)
for p in padcells: bynet[nid[p['net']]].append(p)
SQ2 = math.sqrt(2)
NB = [(1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, SQ2), (1, -1, SQ2), (-1, 1, SQ2), (-1, -1, SQ2)]
occ = [0]*(2*N); hist = [0.0]*(2*N)
lcost = (1.0, P['bot_cost'])

def astar(n, src, dst, pres, box):
    bi0, bj0, bi1, bj1 = box
    tx = [c % N % NX for c in dst]; ty = [c % N // NX for c in dst]
    tx0, tx1, ty0, ty1 = min(tx), max(tx), min(ty), max(ty)
    def h(c):
        i, j = c % N % NX, c % N // NX
        dx = max(tx0-i, 0, i-tx1); dy = max(ty0-j, 0, j-ty1)
        return (max(dx, dy) + (SQ2-1)*min(dx, dy)) * G
    g = {}; prev = {}; pq = []
    for s in src: g[s] = 0.0; heapq.heappush(pq, (h(s), 0.0, s))
    dset = set(dst)
    while pq:
        f, gc, s = heapq.heappop(pq)
        if gc > g.get(s, 1e18): continue
        if s in dset:
            path = [s]
            while path[-1] in prev: path.append(prev[path[-1]])
            return path[::-1], gc
        L, c = divmod(s, N); i, j = c % NX, c // NX
        for di, dj, d in NB:
            ii, jj = i+di, j+dj
            if not (bi0 <= ii <= bi1 and bj0 <= jj <= bj1): continue
            cc = jj*NX+ii
            if not passable(L, cc, n): continue
            if d > 1 and not (passable(L, j*NX+ii, n) or passable(L, jj*NX+i, n)): continue
            t = L*N+cc
            cost = d*G*lcost[L]*(1+hist[t])*(1+pres*occ[t])
            ng = gc+cost
            if ng < g.get(t, 1e18): g[t] = ng; prev[t] = s; heapq.heappush(pq, (ng+h(t), ng, t))
        # 过孔
        o0, o1 = owner[0][c], owner[1][c]
        if o0 < 0 and o1 < 0 and o0 != -2 and o1 != -2 and inside[c]:
            t = (1-L)*N+c
            cost = P['via_cost']*(1+hist[t])*(1+pres*(occ[t]+occ[s]))
            ng = gc+cost
            if ng < g.get(t, 1e18): g[t] = ng; prev[t] = s; heapq.heappush(pq, (ng+h(t), ng, t))
    return None, None

def route_net(n, pres):
    ps = bynet[n]
    if len(ps) < 2: return [], []
    tree = set(ps[0]['cells']); done = {0}; paths = []; fails = []
    while len(done) < len(ps):
        # 下一个：离已连部分最近的焊盘
        best = min((k for k in range(len(ps)) if k not in done),
                   key=lambda k: min(math.hypot(ps[k]['x']-ps[d]['x'], ps[k]['y']-ps[d]['y']) for d in done))
        near = min(done, key=lambda d: math.hypot(ps[best]['x']-ps[d]['x'], ps[best]['y']-ps[d]['y']))
        a, b = ps[near], ps[best]
        if a['ref'] and a['ref'] == b['ref'] and math.hypot(a['x']-b['x'], a['y']-b['y']) < 3:
            done.add(best); tree |= b['cells']; continue   # 同一器件内的并联脚（如 USB-C 的 A6/B6），粗布不细算
        path = None
        for m in (6, 15, 1e9):
            i0, j0 = cell(min(a['x'], b['x'])-m, min(a['y'], b['y'])-m); i1, j1 = cell(max(a['x'], b['x'])+m, max(a['y'], b['y'])+m)
            path, cst = astar(n, tree, b['cells'], pres, (i0, j0, i1, j1))
            if path: break
        done.add(best)
        if not path: fails.append((a, b)); tree |= b['cells']; continue
        paths.append((a, b, path)); tree |= set(path) | b['cells']
    return paths, fails

def plen(path):
    s = 0.0; v = 0
    for u, w in zip(path, path[1:]):
        if u // N != w // N: v += 1; continue
        (ui, uj), (wi, wj) = divmod(u % N, NX)[::-1], divmod(w % N, NX)[::-1]
        s += math.hypot(ui-wi, uj-wj)*G
    return s, v

order = sorted(bynet, key=lambda n: sum(math.hypot(a['x']-b['x'], a['y']-b['y']) for a in bynet[n] for b in bynet[n][:1]))
t0 = time.time(); pres = 0.5; res = {}
for it in range(ITERS):
    occ = [0]*(2*N)
    res = {}
    for n in order:
        res[n] = route_net(n, pres)
        for _, _, path in res[n][0]:
            for s in set(path): occ[s] += 1
    over = [s for s in range(2*N) if occ[s] > 1]
    print(f"第 {it+1} 轮：拥堵格 {len(over)}，用时 {time.time()-t0:.0f}s", flush=True)
    if not over: break
    for s in over: hist[s] += 0.3*(occ[s]-1)
    pres *= 1.8

# ---------- 按顺序布（--seq）：差分 → 电源 → 其他；先布的锁定、按线宽占格，后布的只能绕或打孔（模拟真实布线顺序，R1-4） ----------
import re
def ncls(n):
    u = nets[n].upper()
    if re.search(r'(^|_)D[+-](_|$)|(^|_)D[PMN]\d*$|_D[PMN]$|SS[TR]X\d*[+-]$|^UD\d+_[PN]$|USB\w*[PN][+-]?$|USB\w*[+-]$', u): return 0
    if any(k in u for k in PWRK): return 1
    return 2
if '--seq' in sys.argv:
    pw = float(opt.get('pwr_w', 0.8 if TIER == 'low' else 0.4))
    # 过孔代价按 2 mm 线长算：2 层板上人宁可多绕一点也不打孔（2026-12-06 在 113 块好板上标定，见 布线规则框架 R1-4）
    P['via_cost'] = float(opt.get('via_cost', 2.0))
    rad = max(0, round((pw/2) / G))
    order = sorted(bynet, key=lambda n: (ncls(n), sum(math.hypot(a['x']-b['x'], a['y']-b['y']) for a in bynet[n] for b in bynet[n][:1])))
    occ = [0]*(2*N); hist = [0.0]*(2*N); res = {}
    LOCK = {}
    def lock(n):   # 布好的线锁定：按线宽占格，过孔两层都占
        r_ = rad if ncls(n) == 1 else 0; got = []
        for _, _, path in res[n][0]:
            for s in path:
                L, c = divmod(s, N); i, j = c % NX, c // NX
                for di in range(-r_, r_+1):
                    for dj in range(-r_, r_+1):
                        if 0 <= i+di < NX and 0 <= j+dj < NY:
                            cc = (j+dj)*NX + i+di
                            if owner[L][cc] == -1: owner[L][cc] = n if (di, dj) == (0, 0) else -3 - n; got.append((L, cc))
            for u, w in zip(path, path[1:]):
                if u // N != w // N:
                    c = u % N
                    for L in (0, 1):
                        if owner[L][c] == -1: owner[L][c] = n; got.append((L, c))
        LOCK[n] = got
    # 差分、电源先按顺序布、按线宽锁定（人也是先布它们）；信号线之间再"协商"（PathFinder）：
    # 抢同一格的几根轮流让路，像人布线时互相挪一挪；不再是先到先得——先到先得会把后布的逼得到处打孔（好板上 26/113 块误报）
    sig = [n for n in order if ncls(n) == 2]
    for n in order:
        if ncls(n) != 2: res[n] = route_net(n, 0.0); lock(n)
    pres = 0.5; NEG = int(opt.get('neg', 8))
    for it in range(NEG):
        occ = [0]*(2*N)
        for n in sig:
            res[n] = route_net(n, pres)
            for _, _, path in res[n][0]:
                for s in set(path): occ[s] += 1
        over = [s for s in range(2*N) if occ[s] > 1]
        if not over: break
        for s in over: hist[s] += 0.3*(occ[s]-1)
        pres *= 1.8
    print(f"信号线协商 {it+1} 轮，剩拥堵格 {len(over)}")
    print(f"按顺序布完（电源线宽按 {pw} mm 占格），用时 {time.time()-t0:.0f}s")

# ---------- 指标 ----------
out = dict(tier=TIER, grid=G, conns=0, fails=[], len=[0.0, 0.0], vias=0, overflow=[], detour=[])
real = collections.defaultdict(float)
for l in r['lines']:
    if l[1]: real[l[1]] += math.hypot(l[4]-l[2], l[5]-l[3])*M
netlen = collections.defaultdict(float)
for n, (paths, fails) in res.items():
    for a, b in fails: out['fails'].append(f"{nets[n]}: {a['ref']}.{a['num']} → {b['ref']}.{b['num']}")
    for a, b, path in paths:
        out['conns'] += 1
        s, v = plen(path); out['vias'] += v; netlen[nets[n]] += s
        for u, w in zip(path, path[1:]):
            if u // N == w // N:
                ui, uj = u % N % NX, u % N // NX; wi, wj = w % N % NX, w % N // NX
                out['len'][u // N] += math.hypot(ui-wi, uj-wj)*G
        e = math.hypot(a['x']-b['x'], a['y']-b['y'])
        out.setdefault('conn_vias', []).append((v, nets[n], f"{a['ref']}.{a['num']}", f"{b['ref']}.{b['num']}", round(s, 1)))
        if e > 0.5: out['detour'].append((round(s/max(e, 1), 2), round(s, 1), round(e, 1), nets[n], f"{a['ref']}.{a['num']}", f"{b['ref']}.{b['num']}"))
# 拥堵热点：溢出格连通成团
over = {s for s in range(2*N) if occ[s] > 1}
seenc = set(); hot = []
for s in over:
    if s in seenc: continue
    st = [s]; grp = []; seenc.add(s)
    while st:
        u = st.pop(); grp.append(u); L, c = divmod(u, N); i, j = c % NX, c // NX
        for di in (-2, -1, 0, 1, 2):
            for dj in (-2, -1, 0, 1, 2):
                v = L*N + (j+dj)*NX + (i+di)
                if 0 <= i+di < NX and 0 <= j+dj < NY and v in over and v not in seenc: seenc.add(v); st.append(v)
    xs = [x0+(u % N % NX+.5)*G for u in grp]; ys = [y0+(u % N // NX+.5)*G for u in grp]
    nn = sorted({nets[k] for k, (pp, _) in res.items() for _, _, path in pp if set(path) & set(grp)})
    hot.append(dict(cells=len(grp), layer=grp[0]//N+1, x=round(sum(xs)/len(xs), 1), y=round(sum(ys)/len(ys), 1), nets=nn))
hot.sort(key=lambda h: -h['cells']); out['overflow'] = hot
out['detour'].sort(reverse=True)
# 被圈住的器件：该器件的连接里，绕远比 > 2.5 且长度 > 5 mm 的占一半以上
byref = collections.defaultdict(list)
for d in out['detour']:
    for rf in (d[4].split('.')[0], d[5].split('.')[0]): byref[rf].append(d)
out['enclosed'] = sorted([rf for rf, ds in byref.items() if rf and sum(1 for d in ds if d[0] > 2.5 and d[1] > 5) >= max(1, len(ds)/2)])
# 低密度档：一个信号网合计要打 ≥ 5 个孔才连得上，就算被圈住（2026-12-06 标定：差分/电源先布锁定、信号线协商、过孔代价 2 mm；
# 实物信号网最多 ≤ 3 孔的 93 块 2 层好板里只 3 块估到 ≥ 5，原先先到先得要 14 块；V1.1 定稿、初版的 I2C 仍报）
# 好板实测（2026-12-04，6 块 2 层板）：信号网络每网过孔最多 4–5 个；电源网络为过电流常打 10–19 个，属正常
VMAX = int(opt.get('vmax', 5 if TIER == 'low' else 99))   # 高密度档本来就靠打孔走线，不报
pernet = collections.defaultdict(lambda: [0, []])
for v, net, a, b, ln in out.get('conn_vias', []):
    if any(k in net.upper() for k in PWRK) or 'GND' in net.upper(): continue
    pernet[net][0] += v; pernet[net][1].append(f"{a}→{b}")
out['via_heavy'] = sorted([(v, net, lst[0], lst[-1].split('→')[-1], 0) for net, (v, lst) in pernet.items() if v >= VMAX], reverse=True)
cmp = [(n, round(netlen[n], 1), round(real[n], 1)) for n in netlen if real.get(n)]
out['len_vs_real'] = dict(coarse=round(sum(c[1] for c in cmp)), real=round(sum(c[2] for c in cmp)), nets=len(cmp))
json.dump(out, open(OUT+'.json', 'w'), ensure_ascii=False, indent=1)

print(f"\n== 粗布结果（{TIER} 档，网格 {G} mm，{NX}×{NY}×2）==")
print(f"连接 {out['conns']}，布不通 {len(out['fails'])}，过孔 {out['vias']}，线长 顶 {out['len'][0]:.0f} / 底 {out['len'][1]:.0f} mm（底层 {out['len'][1]/max(1, sum(out['len'])):.0%}）")
if cmp: print(f"和实际走线比（{len(cmp)} 个网络）：粗布 {out['len_vs_real']['coarse']} mm，实际 {out['len_vs_real']['real']} mm")
for f in out['fails'][:15]: print("  布不通:", f)
print(f"拥堵热点 {len(hot)} 处，溢出格合计 {len(over)}")
for h in hot[:10]: print(f"  层{h['layer']} ({h['x']},{h['y']}) {h['cells']} 格：{', '.join(h['nets'][:8])}")
print("绕远最多的连接（绕远比、粗布长、直线距离）：")
for d in out['detour'][:10]: print("  ", d)
print("疑似被圈住的器件:", out['enclosed'])
if out['via_heavy']: print(f"整网打孔 ≥ {VMAX} 个才连得上的信号线（R1-4 被圈住）:", "; ".join(f"{c[1]} {c[2]}→{c[3]} {c[0]} 孔" for c in out['via_heavy'][:10]))

# ---------- 出图 ----------
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
fig, ax = plt.subplots(figsize=(12, 12*(y1-y0)/(x1-x0))); ax.set_facecolor('#111')
for pg in getattr(area, 'geoms', [area]):
    xs, ys = pg.exterior.xy; ax.plot(xs, ys, color='gold', lw=.8)
for p in pads:
    for L in p['lays']:
        ax.add_patch(Rectangle((p['x']-p['w']/2, p['y']-p['h']/2), p['w'], p['h'], fc='#888' if L == 0 else '#556', ec='none', alpha=.6))
col = ('#e33', '#39f')
for n, (paths, _) in res.items():
    for _, _, path in paths:
        for u, w in zip(path, path[1:]):
            ui, uj = u % N % NX, u % N // NX; wi, wj = w % N % NX, w % N // NX
            if u // N != w // N: ax.plot(x0+(ui+.5)*G, y0+(uj+.5)*G, 'o', color='yellow', ms=3); continue
            ax.plot([x0+(ui+.5)*G, x0+(wi+.5)*G], [y0+(uj+.5)*G, y0+(wj+.5)*G], color=col[u//N], lw=1, alpha=.8)
for s in over:
    ax.plot(x0+(s % N % NX+.5)*G, y0+(s % N // NX+.5)*G, 'x', color='white', ms=4)
for a, b in [fb for _, (_, fl) in res.items() for fb in fl]:
    ax.plot([a['x'], b['x']], [a['y'], b['y']], color='magenta', lw=1.5, ls='--')
ax.set_aspect('equal'); ax.set_title(f"粗布 {TIER} 档：红=顶层 蓝=底层 黄=过孔 白×=拥堵 紫虚线=布不通", color='w', fontname='PingFang SC')
plt.savefig(OUT+'.png', dpi=110, bbox_inches='tight', facecolor='#111')
