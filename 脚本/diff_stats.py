# 好板差分线统计（学差分线用）：自动配对、长度差、线宽/间距、耦合比例、过孔、换层、参考地完整度。
# usage: diff_stats.py a.json b.json ... [--json=out.json]
import json, sys, math, re, collections, pathlib
from shapely.geometry import Polygon, LineString, Point
from shapely.ops import unary_union
M = 0.0254
ARGV = sys.argv[:]; sys.argv = sys.argv[:1]
exec(open(pathlib.Path(__file__).with_name('layout_stats.py')).read().split("# 器件分类")[0])   # seg_poly、outline_of
argv = [a for a in ARGV[1:] if not a.startswith('--')]
opt = dict((a[2:].split('=', 1) + [''])[:2] for a in ARGV[1:] if a.startswith('--'))

# 差分对配对：两个网络名只差一处 +/-、P/N、DP/DM、D+/D-
SW = [('D+', 'D-'), ('DP', 'DM'), ('DP', 'DN'), ('_P', '_N'), ('P', 'N'), ('+', '-')]
def pairs_of(nets, usb_nets=()):
    S = set(nets); out = []
    # STM32 直接用引脚名：PA11=D-、PA12=D+，两个都接在 USB 口上才算（DAPLink）
    if {'PA11', 'PA12'} <= set(usb_nets): out.append(('PA12', 'PA11'))
    base = lambda n: re.sub(r'_PA\d+$', '', n)      # USB_D+_PA12 / USB_D-_PA11（地阔星 DAPLink）
    B = collections.defaultdict(list)
    for n in S: B[base(n)].append(n)
    for a in sorted(S):
        for p, n in SW:
            for m in re.finditer(re.escape(p), a):
                b = a[:m.start()] + n + a[m.end():]
                if b not in S and base(a) != a and len(B[base(b)]) == 1: b = B[base(b)][0]
                if b in S and b != a and not any(a in x or b in x for x in out):
                    # P/N 只在末尾或分隔符旁才算（避免 VPP/VPN 这类）
                    if p in ('P',) and not (m.end() == len(a) or not a[m.end()].isalpha()) : continue
                    out.append((a, b))
    return out
def plane_of(r, layer):
    gs = []
    for q in r.get('poured') or []:
        if q.get('Layer') != layer: continue
        for f in q.get('PourFills') or []:
            if not f.get('fill'): continue
            rings = [[(x*10, y*10) for x, y in seg_poly(rg)] for rg in f['path']['complexPolygon']]   # 铺铜填充的坐标单位是 10 mil（和 DRC 位置一样）
            rings = [rg for rg in rings if len(rg) >= 3]
            if not rings: continue
            try: gs.append(Polygon(rings[0], rings[1:]).buffer(0))
            except Exception: gs.append(Polygon(rings[0]).buffer(0))
    return unary_union(gs) if gs else None

def analyse(f):
    r = json.load(open(f))['result']
    nets = {p[2] for p in r['pads'] if p[2]}
    cid = {c['id']: c for c in r['comps']}
    usb_nets = {p[2] for p in r['pads'] if p[0] in cid and re.search(r'USB|TYPE-?C', cid[p[0]].get('fp') or '', re.I)}
    P = pairs_of(nets, usb_nets)
    if not P: return dict(board=pathlib.Path(f).stem, pairs=[])
    nlay = len(r.get('layers') or [])
    planes = {L: plane_of(r, L) for L in (1, 2)}
    has_ref = nlay == 2 and bool(r.get('poured')) and all(q.get('Layer') is not None for q in r['poured'])   # 早期导出的铺铜没记层
    segs = collections.defaultdict(list)
    for l in r['lines']:
        if l[1] in nets: segs[l[1]].append((l[0], LineString([(l[2]*M, l[3]*M), (l[4]*M, l[5]*M)]), l[6]*M))
    for a in r.get('arcs') or []:
        try: segs[a['Net']].append((a['Layer'], LineString([(a['StartX']*M, a['StartY']*M), (a['EndX']*M, a['EndY']*M)]), a['LineWidth']*M))
        except Exception: pass
    vias = collections.Counter(v[0] for v in r['vias'])
    rows = []
    for a, b in P:
        la = sum(s.length for _, s, _ in segs[a]); lb = sum(s.length for _, s, _ in segs[b])
        if la < 1 or lb < 1: continue
        w = sorted(round(x, 3) for _, _, x in segs[a] + segs[b])
        wmed = w[len(w)//2]
        # 间距：在 a 的线上每 0.2 mm 取点，量到 b 同层最近线的中心距；中心距 < 线宽×4+0.5 算"并行段"
        cc, coupled, tot = [], 0.0, 0.0
        for L, s, wa in segs[a]:
            bs = [t for Lb, t, _ in segs[b] if Lb == L]
            n = max(1, int(s.length/0.2))
            for k in range(n):
                pt = s.interpolate((k+0.5)/n, normalized=True); tot += s.length/n
                if not bs: continue
                d = min(t.distance(pt) for t in bs)
                if d < wa*4 + 0.5: coupled += s.length/n; cc.append(d)
        gap = round(sorted(cc)[len(cc)//2] - wmed, 3) if cc else None
        # 参考地：对层（2 层板）在这根线正下方是不是实心铜
        ref = tot_ref = 0.0
        for L, s, _ in segs[a] + segs[b]:
            other = planes.get(3 - L) if nlay == 2 else None
            tot_ref += s.length
            if other is not None: ref += s.intersection(other).length
        lays = sorted({str(L) for L, _, _ in segs[a] + segs[b]})
        rows.append(dict(pair=f'{a}/{b}', len=round((la+lb)/2, 1), skew=round(abs(la-lb), 2), w=wmed, gap=gap,
                         coupled=round(coupled/max(tot, 1e-9), 2), vias=vias[a]+vias[b], layers=lays,
                         ref=round(ref/max(tot_ref, 1e-9), 2) if has_ref else None))
    return dict(board=pathlib.Path(f).stem, layers=nlay, pairs=rows)

res = [analyse(f) for f in argv]
print('| 板 | 差分对 | 平均长 mm | 长度差 mm | 线宽 mm | 间距 mm | 并行段占比 | 过孔 | 层 | 对层是地（2 层板） |')
print('|---|---|---|---|---|---|---|---|---|---|')
for a in res:
    for p in a['pairs']:
        print(f"| {a['board']} | {p['pair']} | {p['len']} | {p['skew']} | {p['w']} | {p['gap']} | {p['coupled']:.0%} | {p['vias']} | {','.join(p['layers'])} | {'无数据' if p['ref'] is None else format(p['ref'], '.0%')} |")
if opt.get('json'): json.dump(res, open(opt['json'], 'w'), ensure_ascii=False, indent=1)
