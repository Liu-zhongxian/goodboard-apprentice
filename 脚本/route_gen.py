# 第 2 层：布线生成器 v0.1（代码算坐标布线）
# 输入：器件已摆好的 PCB 导出数据（dump.sh），默认忽略板上已有的线和孔。
# 做法：细网格（默认 0.1 mm）上逐根 A*，障碍按真实线宽 + 间距算；
#   - 线只走八个方向，拐角只用 135°（状态里带方向，不允许直接 90°/锐角转弯）；
#   - 低密度档默认"顶层主要走竖线、底层主要走横线"（掌机做法，2026-12-04 用户确认），交叉处打孔换层；
#   - 顺序：差分线 → 电源（加粗、锁定）→ 一般信号；差分线只走一层；
#   - 从焊盘沿长轴引出；线的端点吸到焊盘中心；粗线接细脚时在脚附近收细；
#   - 布不通时拆掉挡路的一般信号线重布（最多 2 次），已锁定的线不动；
#   - 晶振、开关电感下方的底层不走线；天线净空区两层都不走线。
# 写入 EDA 之前，本地把新加的线、孔和所有已有对象两两查间距（第 2e 条）；没通过就不写。
# usage: route_gen.py data.json out_prefix [--tier=low|high] [--grid=0.1] [--only=diff|power|signal] [--nets=A,B]
#        [--keep] 板上已有的线和孔当作锁定障碍保留  [--widths=w.json] {"网络名": 线宽mm}
#        [--remap=x.json]  [--write] 通过本地检查后写入 EDA 当前打开的 PCB
import json, sys, math, heapq, collections, re, time, subprocess, pathlib
import numpy as np
from shapely.geometry import Polygon, LineString, Point, MultiPoint, box
from shapely.ops import unary_union, polygonize
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict((a[2:].split('=', 1) + [''])[:2] for a in sys.argv[1:] if a.startswith('--'))
TIER = opt.get('tier', 'low')
P = {  # 档位默认值（mm）。线宽、间距取好板子常用值；代价是相对线长（mm）的惩罚
    'low':  dict(grid=0.1, sig_w=0.254, pwr_w=0.5, big_w=0.8, clear=0.2, via_d=0.6, via_h=0.3, edge=0.3,
                 wrong_dir=1.0, diag=1.0, turn=0.3, via_cost=3.0, pad_side=2.0, rip_cost=2.0),
    'high': dict(grid=0.1, sig_w=0.2, pwr_w=0.4, big_w=0.6, clear=0.127, via_d=0.45, via_h=0.2, edge=0.25,
                 wrong_dir=0.0, diag=0.05, turn=0.2, via_cost=0.8, pad_side=0.3, rip_cost=2.0),
}[TIER]
for k in list(P):
    if k in opt: P[k] = float(opt[k])
G = P['grid']; CL = P['clear']; RV = P['via_d']/2
MG = 0.3*G   # 斜线在两格中心之间会比中心更贴近圆角，严格间距多留一点
PWRK = ('3V3', 'VDD', 'VBAT', '5V', 'VBUS', '2V8', '1V5', '1V2', 'VCC', 'VIN', 'VOUT', 'VSYS', 'BAT', 'PW_', '3.9V', '3R3', '4R2', '3.3V', '1.8V', '2.8V', '1.2V', '5.0V')
BIGK = ('VBUS', 'VBAT', 'BAT', 'VSYS', '5V', 'VIN', 'VOUT', '_SW', 'SW_', 'LX')
SKIP = set(opt.get('skip', 'GND,AGND,GND1,GND2,GND3').split(','))
r = json.load(open(argv[0]))['result']; OUT = argv[1]
t0 = time.time()

def seg_poly(pg):
    pts = []; i = 0
    while i < len(pg):
        t = pg[i]
        if isinstance(t, str):
            if t == 'L':
                i += 1
                while i+1 < len(pg) and not isinstance(pg[i], str): pts.append((pg[i]*M, pg[i+1]*M)); i += 2
                continue
            if t in ('ARC', 'CARC'): pts.append((pg[i+2]*M, pg[i+3]*M)); i += 4; continue
            if t == 'CIRCLE':
                cx, cy, rr = [v*M for v in pg[i+1:i+4]]; pts += [(cx+rr*math.cos(a/32*math.pi), cy+rr*math.sin(a/32*math.pi)) for a in range(64)]; i += 4; continue
            if t == 'R':
                x, y, w, h = [v*M for v in pg[i+1:i+5]]; a_ = math.radians(pg[i+5] if len(pg) > i+5 and isinstance(pg[i+5], (int, float)) else 0); pts += [(x+u*math.cos(a_)-v*math.sin(a_), y+u*math.sin(a_)+v*math.cos(a_)) for u, v in ((0, 0), (w, 0), (w, -h), (0, -h))]; i += 7; continue   # 绕左上角旋转（逆时针为正）
            i += 1; continue
        if i+1 < len(pg): pts.append((pg[i]*M, pg[i+1]*M))
        i += 2
    return pts

# ---------- 板框（板框线拼多边形，再和铺铜外形取交；同 tier_stats） ----------
segs_, closed = [], []
for p in r['polys']:
    if p[0] != 11: continue
    raw = p[2]['polygon'] if isinstance(p[2], dict) else p[2]
    pts = [(round(x/0.05)*0.05, round(y/0.05)*0.05) for x, y in seg_poly(raw)]
    if raw and raw[0] in ('R', 'CIRCLE') and len(pts) >= 3: closed.append(Polygon(pts).buffer(0)); continue
    segs_ += [LineString([a, b]) for a, b in zip(pts, pts[1:]) if a != b]
cands = closed + (list(polygonize(unary_union(segs_))) if segs_ else [])
outline = max(cands, key=lambda g: g.area) if cands else None
pg_ = [Polygon(q).buffer(0) for q in (seg_poly(p[2]['polygon'] if isinstance(p[2], dict) else p[2]) for p in r['pours']) if len(q) >= 3]
pour = unary_union([g for g in pg_ if g.area > 1]) if pg_ else None
if outline is None: outline = pour
elif pour is not None and outline.intersection(pour).area > 1: outline = outline.intersection(pour)
area = outline.buffer(-P['edge'])

# ---------- 网络和焊盘 ----------
cid = {c['id']: c for c in r['comps']}
remap = json.load(open(opt['remap'])) if opt.get('remap') else {}
pads, seen = [], set()
for p in sorted(r['pads'], key=lambda p: p[0] not in cid):
    k = (round(p[4], 1), round(p[5], 1), p[3], p[1])
    if k in seen: continue
    seen.add(k)
    ref = cid[p[0]]['ref'] if p[0] in cid else ''
    net = p[2] or ''
    if ref in remap and p[1] in remap[ref]: net = remap[ref][p[1]]
    sh = p[7] if isinstance(p[7], list) else ['RECT', 20, 20]
    px, py = p[4]*M, p[5]*M
    if sh and sh[0] == 'POLYGON':     # 多边形焊盘（QFN 散热焊盘等）：按外接矩形算（偏保守），坐标是绝对 mil
        q = seg_poly(sh[1]) if isinstance(sh[1], list) else []
        if len(q) >= 3:
            xs, ys = [a for a, _ in q], [b for _, b in q]
            px, py = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
            pads.append(dict(ref=ref, num=p[1], net=net, x=px, y=py, w=max(xs)-min(xs), h=max(ys)-min(ys), lays=(0, 1) if p[3] == 12 else ((0,) if p[3] == 1 else (1,))))
            continue
    w, h = (sh[1]*M, sh[2]*M) if len(sh) >= 3 else (0.5, 0.5)
    rot = (p[6] or 0) % 180
    if abs(rot-90) < 1: w, h = h, w
    elif min(rot, 180-rot) > 1:
        a = math.radians(rot); w, h = abs(w*math.cos(a))+abs(h*math.sin(a)), abs(w*math.sin(a))+abs(h*math.cos(a))
    lays = (0, 1) if p[3] == 12 else ((0,) if p[3] == 1 else (1,))
    hole = p[8][1]*M if isinstance(p[8], list) and len(p[8]) > 1 and isinstance(p[8][1], (int, float)) else 0
    pads.append(dict(ref=ref, num=p[1], net=net, x=px, y=py, w=w, h=h, lays=lays, hole=hole))
nets = sorted({p['net'] for p in pads if p['net']})
nid = {n: i for i, n in enumerate(nets)}
# 开关电源的开关节点（按连接关系认，和布局检查 R1-7 一致）：芯片脚 ↔ 电感，最多再挂续流二极管 / 自举电容。
# 名字不一定带 SW（V1.1 的 TPS_L1/L2 曾被当成信号线，只布了 0.254 mm 还换层，2026-12-05）
_on = collections.defaultdict(set)
for p in pads:
    if p['net'] and p['ref']: _on[p['net']].add(p['ref'])
SWNETS = set()
for c in r['comps']:
    ref_ = c['ref']
    if not ref_.startswith('L') or 'LED' in (c.get('fp') or '').upper(): continue
    lns = {p['net'] for p in pads if p['ref'] == ref_ and p['net']}
    if len(lns) != 2: continue
    for ln_ in lns:
        others = _on[ln_]-{ref_}; ics = {o for o in others if re.match(r'U\d', o)}; rest = others-ics
        if len(ics) != 1 or len(rest) > 2 or rest and not all(re.match(r'[DC]\d', o) for o in rest): continue
        if re.search(r'GND|VCC|VDD|VBUS|VBAT|VIN|VOUT|3V3|5V', ln_.upper()): continue
        if not ln_.startswith('$') and not re.search(r'SW|LX|PH|BST|(^|_)L\d|VO[NP]', ln_.upper()): continue   # 有名字又不像开关节点的是 LC 滤波
        SWNETS.add(ln_)
def ncls(name):
    if name in SWNETS: return 1
    u = name.upper()
    if re.search(r'(^|_)D[+-](_|$)|(^|_)D[PMN]\d*$|_D[PMN]$|SS[TR]X\d*[+-]$|^UD\d+_[PN]$|USB\w*[PN][+-]?$|USB\w*[+-]$', u): return 0
    if any(k in u for k in PWRK) or any(k in u for k in BIGK): return 1
    return 2
WOVR = json.load(open(opt['widths'])) if opt.get('widths') else {}
def width(name):
    if name in WOVR: return WOVR[name]
    if name in SWNETS: return P['big_w']
    if ncls(name) == 1: return P['big_w'] if any(k in name.upper() for k in BIGK) else P['pwr_w']
    return P['sig_w']

# ---------- 差分对：两根配对，成对布线（好板分析 05：USB 2.0 两根贴着走，间距 0.152 mm，长度差 ≤ 0.1 mm） ----------
# 中心距取 0.4 mm（= 4 格），线宽 0.254 时对内间距 0.146 mm；两根中心正好在格中心上（直走时）
PITCH = float(opt.get('pair_pitch', 0.4)); PAIR_GAP = PITCH-P['sig_w']; S2 = PITCH/2
def _partner(name):
    for a_, b_ in (('D+', 'D-'), ('D-', 'D+'), ('DP', 'DM'), ('DM', 'DP'), ('DP', 'DN'), ('DN', 'DP'), ('_P', '_N'), ('_N', '_P'), ('+', '-'), ('-', '+')):
        k = name.rfind(a_)
        if k >= 0:
            o_ = name[:k]+b_+name[k+len(a_):]
            if o_ in nets and ncls(o_) == 0: return o_
    return None
PNAME = {n: _partner(n) for n in nets if ncls(n) == 0}
PARTNER = {nets.index(a_): nets.index(b_) for a_, b_ in PNAME.items() if b_}

# ---------- 铜对象：焊盘 / 线段 / 过孔 ----------
objs = []   # dict(k, net(-2=无网络), lays, 几何, lock)
HOLE_CL = float(opt.get('hole_clear', 0.32))   # 孔到线（嘉立创规则约 0.3 mm），带孔焊盘按"孔边到线 ≥ 0.3"补间距
for p in pads:
    xc = max(0.0, HOLE_CL-(min(p['w'], p['h'])-p.get('hole', 0))/2-CL) if p.get('hole') else 0.0
    objs.append(dict(k='pad', net=nid.get(p['net'], -2), lays=p['lays'], cx=p['x'], cy=p['y'], hw=p['w']/2, hh=p['h']/2, lock=True, pad=p, xc=xc))
if '--keep' in sys.argv:
    for l in r['lines']:
        if l[0] in (1, 2):
            objs.append(dict(k='seg', net=nid.get(l[1] or '', -2), lays=(l[0]-1,), a=(l[2]*M, l[3]*M), b=(l[4]*M, l[5]*M), hw=l[6]*M/2, lock=True, old=True))
    for v in r['vias']:
        objs.append(dict(k='via', net=nid.get(v[0] or '', -2), lays=(0, 1), cx=v[1]*M, cy=v[2]*M, r=v[3]*M/2, lock=True, old=True))

# ---------- 网格 ----------
bx0, by0, bx1, by1 = outline.bounds
x0, y0 = bx0-1, by0-1
NX, NY = int((bx1-bx0+2)/G)+1, int((by1-by0+2)/G)+1; N = NX*NY
XS = x0+(np.arange(NX)+.5)*G; YS = y0+(np.arange(NY)+.5)*G
import shapely
XX, YY = np.meshgrid(XS, YS)
INS = shapely.contains_xy(area, XX, YY)                       # 线中心可走的区域
INSV = shapely.contains_xy(area.buffer(-RV+P['edge']*0), XX, YY)

def stamp(o, infl):
    """返回 (j0, j1, i0, i1, mask)：网格中心到该铜对象的距离 < infl 的格"""
    infl += o.get('xc', 0.0)
    if o['k'] == 'seg':
        (ax, ay), (bx, by) = o['a'], o['b']; R = o['hw']+infl
        lo_x, hi_x, lo_y, hi_y = min(ax, bx)-R, max(ax, bx)+R, min(ay, by)-R, max(ay, by)+R
    elif o['k'] == 'pad':
        R = infl; lo_x, hi_x, lo_y, hi_y = o['cx']-o['hw']-R, o['cx']+o['hw']+R, o['cy']-o['hh']-R, o['cy']+o['hh']+R
    else:
        R = o['r']+infl; lo_x, hi_x, lo_y, hi_y = o['cx']-R, o['cx']+R, o['cy']-R, o['cy']+R
    i0 = max(0, int((lo_x-x0)/G)); i1 = min(NX, int((hi_x-x0)/G)+2)
    j0 = max(0, int((lo_y-y0)/G)); j1 = min(NY, int((hi_y-y0)/G)+2)
    if i0 >= i1 or j0 >= j1: return None
    X = XS[None, i0:i1]; Y = YS[j0:j1, None]
    if o['k'] == 'seg':
        dx, dy = bx-ax, by-ay; L2 = dx*dx+dy*dy or 1e-12
        t = np.clip(((X-ax)*dx+(Y-ay)*dy)/L2, 0, 1)
        m = np.hypot(X-ax-t*dx, Y-ay-t*dy) < R-1e-6
    elif o['k'] == 'pad':
        m = np.hypot(np.maximum(abs(X-o['cx'])-o['hw'], 0), np.maximum(abs(Y-o['cy'])-o['hh'], 0)) < R-1e-6
    else:
        m = np.hypot(X-o['cx'], Y-o['cy']) < R-1e-6
    return j0, j1, i0, i1, m

# ---------- 禁布区：天线净空（两层）、晶振和开关电感下方（底层） ----------
KEEP = [np.zeros((NY, NX), bool), np.zeros((NY, NX), bool)]
keepouts = []
pbyref = collections.defaultdict(list)
for p in pads: pbyref[p['ref']].append(p)
for c in r['comps']:
    if not c.get('bbox'): continue
    bb = [v*M for v in c['bbox']]
    if re.search(r'WROOM|WIFIM|WIRELM|MINI-1|ESP32-C\d', (c['fp'] or '').upper()):
        ps = pbyref[c['ref']]
        near = {'top': sum(bb[3]-p['y'] < 3 for p in ps), 'bot': sum(p['y']-bb[1] < 3 for p in ps),
                'left': sum(p['x']-bb[0] < 3 for p in ps), 'right': sum(bb[2]-p['x'] < 3 for p in ps)}
        side = min(near, key=near.get)
        if near[side]: continue
        D, F = 6.5, 5.0
        g = {'top': box(bb[0], bb[3]-D, bb[2], bb[3]+F), 'bot': box(bb[0], bb[1]-F, bb[2], bb[1]+D),
             'left': box(bb[0]-F, bb[1], bb[0]+D, bb[3]), 'right': box(bb[2]-D, bb[1], bb[2]+F, bb[3])}[side]
        keepouts.append(('天线净空', (0, 1), g))
    elif re.match(r'Y\d', c['ref']) or (re.match(r'L\d', c['ref']) and (bb[2]-bb[0])*(bb[3]-bb[1]) > 9):
        keepouts.append((f"{c['ref']} 下方", (1,), box(*bb).buffer(0.3)))
for rg in r.get('regions', []) or []:
    poly = rg.get('ComplexPolygon') or {}
    q = seg_poly(poly['polygon'] if isinstance(poly, dict) else poly)
    if len(q) < 3: continue
    lays = {1: (0,), 2: (1,)}.get(rg.get('Layer'), (0, 1))
    keepouts.append((f"禁布区 {rg.get('RegionName') or ''}".strip(), lays, Polygon(q).buffer(0).buffer(CL)))
for sl in r.get('slots', []) or []:       # 封装里的开槽 / NPTH 孔：两层都禁，按孔到线间距外扩
    keepouts.append((f"{sl[0]} 开槽", (0, 1), box(*[v*M for v in sl[1:5]]).buffer(HOLE_CL+P["sig_w"]/2+MG)))
for _, lays, g in keepouts:
    m = shapely.contains_xy(g, XX, YY)
    for L in lays: KEEP[L] |= m

# ---------- 每个网络的障碍图 ----------
def obstacles(n, hw, hw_neck, rip_mode, own2=None):
    """本网的障碍图。返回 blk[L]（1=不能走）、vblk（1=不能打孔）、corr[L]（出线走廊）、pax[L]（本网焊盘长轴）、soft 标签
    三种区域：严格（全宽）、收细区（比线窄的本网焊盘 1 mm 内，按收细线宽）、出线走廊（焊盘长轴延长线 ±半格：
    对相邻焊盘放宽半格——出线后会平移到中心线；对线和孔反而多留半格——平移可能靠近它们）"""
    tol = G/2
    Z = lambda: [np.zeros((NY, NX), bool) for _ in range(2)]
    strict, strictN, corrF, corrN, zF, zN, nz = Z(), Z(), Z(), Z(), Z(), Z(), Z()
    vb = np.zeros((NY, NX), bool)
    pax = [np.zeros((NY, NX), np.uint8) for _ in range(2)]
    soft = [np.full((NY, NX), -1, np.int32) for _ in range(2)] if rip_mode else None
    neck = hw_neck < hw-1e-9
    vb_l = Z(); corrs = []
    def put(arr, o, infl):
        st = stamp(o, infl)
        if st:
            j0, j1, i0, i1, m = st
            for L in o['lays']: arr[L][j0:j1, i0:i1] |= m
    sig = ncls(nets[n]) == 2
    pn = PARTNER.get(n)
    for o in objs:
        if sig and o.get('resv'): continue         # 出线预留只挡先布的电源 / 差分线
        if own2 is not None and o['net'] in (n, own2):   # 成对布线的胖线：两根自己的焊盘也当障碍（两头短线另接），线段不挡
            if o['k'] != 'pad': continue
            put(strict, o, hw+CL+MG); put(corrF, o, hw+CL+MG); put(vb_l, o, RV+CL+MG)
            if neck: put(strictN, o, hw_neck+CL+MG); put(corrN, o, hw_neck+CL+MG)
            continue
        if o['net'] == n:
            if o['k'] != 'pad': continue
            sm = 2*min(o['hw'], o['hh']) < 2*hw-1e-6 or (2*min(o['hw'], o['hh']) <= 0.35 and hw_neck < hw-1e-9)   # 细脚：比信号线粗就收细
            if sm: put(nz, o, 1.0)
            st = stamp(o, 1e-3)              # 焊盘自身（阈值不能是 0：stamp 用的是严格小于）
            if st:
                j0, j1, i0, i1, m = st
                ax_ = 3 if abs(o['hw']-o['hh']) < 0.05 else (1 if o['hw'] > o['hh'] else 2)
                for L in o['lays']: pax[L][j0:j1, i0:i1][m] = ax_
                vb[j0:j1, i0:i1] |= m        # 不在焊盘上打孔
            for horiz in ((True,) if o['hw'] > o['hh']+0.05 else (False,) if o['hh'] > o['hw']+0.05 else (True, False)):
                if horiz: ii = np.nonzero(abs(XS-o['cx']) <= o['hw']+0.6)[0]; jj = np.nonzero(abs(YS-o['cy']) <= tol+5e-3)[0]
                else: ii = np.nonzero(abs(XS-o['cx']) <= tol+5e-3)[0]; jj = np.nonzero(abs(YS-o['cy']) <= o['hh']+0.6)[0]
                if len(ii) and len(jj):
                    for L in o['lays']: (zN if sm else zF)[L][jj[0]:jj[-1]+1, ii[0]:ii[-1]+1] = True
                    corrs.append((o, horiz, ii, jj, sm))
            continue
        put(vb_l, o, RV+CL+MG)
        if rip_mode and o['k'] != 'pad' and not o['lock']:
            st = stamp(o, hw+CL+MG)
            if st:
                j0, j1, i0, i1, m = st
                for L in o['lays']: soft[L][j0:j1, i0:i1][m] = o['net']
            continue
        ct = -tol if o['k'] == 'pad' else tol+MG
        if pn is not None and o['net'] == pn and o['k'] == 'seg':     # 同一对的另一根线：只按对内间距挡（不加斜线余量）
            put(strict, o, hw+PAIR_GAP-0.005); put(corrF, o, hw+PAIR_GAP-0.005)
            if neck: put(strictN, o, hw_neck+PAIR_GAP-0.005); put(corrN, o, hw_neck+PAIR_GAP-0.005)
            continue
        put(strict, o, hw+CL+MG); put(corrF, o, hw+CL+ct)
        if neck: put(strictN, o, hw_neck+CL+MG); put(corrN, o, hw_neck+CL+ct)
    # 出线走廊：离焊盘 ≤ 0.2 mm 的一段线会被吸到焊盘中心线上，按中心线上的点精确算间距（不再加半格余量）；
    # 0.2–0.25 mm 是 45° 错位段，中心线和格中心都要查；再往外线就在格中心上，按严格图。
    # 0.5 mm 脚距的连接器，相邻脚的出线正好也在中心线上，加余量会把出口堵死（USB-C 的 D−，2026-12-04）。
    exZ, exB = Z(), Z()
    for o, horiz, ii, jj, sm in corrs:
        hwe = hw_neck if (sm and neck) else hw
        if horiz: e = np.abs(XS[ii]-o['cx'])-o['hw']; px, py = XS[ii], np.full(len(ii), o['cy'])
        else: e = np.abs(YS[jj]-o['cy'])-o['hh']; px, py = np.full(len(jj), o['cx']), YS[jj]
        keep_ = e <= 0.25                      # 0.2 mm 处 45° 错位到格中心，错位段（≤ 半格）两头都要查
        far = ~keep_; jog = (e > 0.2) & keep_
        for L in o['lays']:
            sref = strictN[L] if (sm and neck) else strict[L]
            if horiz:
                for sel in (far, jog):
                    cols = ii[sel]
                    if len(cols): exZ[L][jj[0]:jj[-1]+1, cols] = True; exB[L][jj[0]:jj[-1]+1, cols] |= sref[jj[0]:jj[-1]+1, cols]
            else:
                for sel in (far, jog):
                    rows = jj[sel]
                    if len(rows): exZ[L][rows, ii[0]:ii[-1]+1] = True; exB[L][rows, ii[0]:ii[-1]+1] |= sref[rows, ii[0]:ii[-1]+1]
        if not keep_.any(): continue
        px, py = px[keep_], py[keep_]; R = hwe+CL+1e-3
        lo_x, hi_x, lo_y, hi_y = px.min()-R-3, px.max()+R+3, py.min()-R-3, py.max()+R+3
        hit = {L: np.zeros(len(px), bool) for L in o['lays']}
        for q in objs:
            if q['net'] == n or not set(q['lays']) & set(o['lays']) or sig and q.get('resv'): continue
            if q['k'] == 'seg':
                if max(q['a'][0], q['b'][0]) < lo_x or min(q['a'][0], q['b'][0]) > hi_x or max(q['a'][1], q['b'][1]) < lo_y or min(q['a'][1], q['b'][1]) > hi_y: continue
                (ax, ay), (bx, by) = q['a'], q['b']; dx, dy = bx-ax, by-ay; L2 = dx*dx+dy*dy or 1e-12
                t = np.clip(((px-ax)*dx+(py-ay)*dy)/L2, 0, 1); d = np.hypot(px-ax-t*dx, py-ay-t*dy)-q['hw']
            elif q['k'] == 'pad':
                if q['cx']+q['hw'] < lo_x or q['cx']-q['hw'] > hi_x or q['cy']+q['hh'] < lo_y or q['cy']-q['hh'] > hi_y: continue
                d = np.hypot(np.maximum(abs(px-q['cx'])-q['hw'], 0), np.maximum(abs(py-q['cy'])-q['hh'], 0))
            else:
                if not (lo_x < q['cx'] < hi_x and lo_y < q['cy'] < hi_y): continue
                d = np.hypot(px-q['cx'], py-q['cy'])-q['r']
            d = d-q.get('xc', 0.0)
            for L in hit:
                if L in q['lays']: hit[L] |= d < R
        for L, hm in hit.items():
            if horiz:
                cols = ii[keep_]
                exZ[L][jj[0]:jj[-1]+1, cols] = True; exB[L][jj[0]:jj[-1]+1, cols] |= hm[None, :]
            else:
                rows = jj[keep_]
                exZ[L][rows, ii[0]:ii[-1]+1] = True; exB[L][rows, ii[0]:ii[-1]+1] |= hm[:, None]
    blk, corr = [], []
    for L in (0, 1):
        b = np.where(nz[L], strictN[L], strict[L]) if neck else strict[L]
        b = np.where(zF[L], corrF[L], b)
        b = np.where(zN[L], corrN[L] if neck else corrF[L], b)
        b = np.where(exZ[L], exB[L], b)
        b = b | KEEP[L] | ~(INS | zF[L] | zN[L] | nz[L])
        blk.append(b.ravel().tobytes()); corr.append((zF[L] | zN[L]).ravel().tobytes())
    v = vb | vb_l[0] | vb_l[1] | KEEP[0] | KEEP[1] | ~INSV
    return blk, v.ravel().tobytes(), corr, [a.ravel().tobytes() for a in pax], \
        ([s_.ravel().tolist() for s_ in soft] if rip_mode else None), [z.ravel().tobytes() for z in nz]

# ---------- A*：状态 = (层, 格, 来时方向)；方向 0..7 逆时针，8 = 起点/刚换层 ----------
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
SQ2 = math.sqrt(2)
def dfac(L, d):
    if d % 2: return SQ2*(1+P['diag'])
    horiz = d % 4 == 0
    return 1+P['wrong_dir'] if (L == 0 and horiz) or (L == 1 and not horiz) else 1.0

DF = [[dfac(L, d)*G for d in range(8)] for L in (0, 1)]
DF1 = [[(SQ2*(1+P['diag']) if d % 2 else 1.0)*G for d in range(8)] for L in (0, 1)]   # 只走一层（差分线）：不分方向
def astar(src, dst, ob, layers, allow_via, box_, g0=None):
    blk, vb, zone, pax, soft = ob[:5]
    bi0, bj0, bi1, bj1 = box_
    dset = set(dst)
    tx = [c % N % NX for c in dst]; ty = [c % N // NX for c in dst]
    tx0, tx1, ty0, ty1 = min(tx), max(tx), min(ty), max(ty)
    def h(c):
        i, j = c % NX, c // NX
        dx = max(tx0-i, 0, i-tx1); dy = max(ty0-j, 0, j-ty1)
        return (max(dx, dy)+HK*min(dx, dy))*G
    HK = min(SQ2*(1+P['diag']), 2.0)-1       # 估价和代价一致：斜线比横+竖还贵时按横+竖估（更紧，搜得更少）
    g = {}; prev = {}; pq = []
    for s in src:
        if s // N not in layers: continue
        gs = (g0 or {}).get(s, 0.0)
        st = s*9+8; g[st] = gs; heapq.heappush(pq, (h(s % N)+gs, gs, st))
    turn, side, vcost, rcost = P['turn'], P['pad_side'], P['via_cost'], P['rip_cost']
    DFx = DF if len(layers) > 1 else DF1
    pops = 0
    while pq:
        f, gc, st = heapq.heappop(pq)
        if gc > g.get(st, 1e18): continue
        s, d = divmod(st, 9)
        if s in dset:
            path = [s]
            while st in prev: st = prev[st]; path.append(st // 9)
            return path[::-1]
        pops += 1
        if pops > 2000000: return None
        L, c = divmod(s, N); i, j = c % NX, c // NX
        pa = pax[L][c]
        for nd in range(8):
            if d != 8:
                t = abs(nd-d); t = min(t, 8-t)
                if t > 1: continue
            di, dj = DIRS[nd]; ii, jj = i+di, j+dj
            if not (bi0 <= ii <= bi1 and bj0 <= jj <= bj1): continue
            cc = jj*NX+ii; t_ = L*N+cc
            if blk[L][cc]:
                if t_ not in dset: continue
                ax2 = pax[L][cc]          # 压线进入终点焊盘：只能沿焊盘长轴、不能斜进
                if nd % 2 or (ax2 == 1 and nd % 4 != 0) or (ax2 == 2 and nd % 4 != 2): continue
            if nd % 2 and blk[L][j*NX+ii] and blk[L][jj*NX+i]: continue
            cost = DFx[L][nd]
            if d != 8 and nd != d:
                if zone[L][c] and not pa and nd % 2: continue   # 出线走廊里不往斜线拐（拐点会随平移偏掉）；拐成横 / 竖可以，偏了由本地间距检查兜底
                cost += turn
            pb = pax[L][cc]
            if (pa and not pb) or (pb and not pa):          # 出焊盘 / 进焊盘：沿长轴
                ax_ = pa or pb
                if (ax_ == 1 and nd % 4 != 0) or (ax_ == 2 and nd % 4 != 2) or (ax_ == 3 and nd % 2): cost += side
            if soft is not None and soft[L][cc] >= 0: cost += rcost
            ns = t_*9+nd; ng = gc+cost
            if ng < g.get(ns, 1e18): g[ns] = ng; prev[ns] = st; heapq.heappush(pq, (ng+h(cc), ng, ns))
        if allow_via and not vb[c] and not blk[1-L][c] and (1-L) in layers:   # 换层后的落点也要按线宽检查
            ns = ((1-L)*N+c)*9+8; ng = gc+vcost
            if ng < g.get(ns, 1e18): g[ns] = ng; prev[ns] = st; heapq.heappush(pq, (ng+h(c), ng, ns))
    return None

# ---------- 路径 → 线段和过孔（端点吸到焊盘中心） ----------
def cxy(c): return (XS[c % NX], YS[c // NX])
def in_pad(pt, p, tol=1e-6): return abs(pt[0]-p['x']) <= p['w']/2+tol and abs(pt[1]-p['y']) <= p['h']/2+tol
def simplify(pts):
    out = [pts[0]]
    for k in range(1, len(pts)-1):
        a, b, c = out[-1], pts[k], pts[k+1]
        if abs((b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])) > 1e-9: out.append(b)
    if len(pts) > 1: out.append(pts[-1])
    return out
def isect(p, d, q, e):
    den = d[0]*e[1]-d[1]*e[0]
    if abs(den) < 1e-12: return None
    t = ((q[0]-p[0])*e[1]-(q[1]-p[1])*e[0])/den
    return (p[0]+t*d[0], p[1]+t*d[1])
def snap(pts, p):
    """线端点吸到焊盘中心（只动出线走廊里的部分，走廊之外寻路时检查过的点一概不动）：
    - 沿长轴出线、和中心线有偏移：在焊盘外 0.2 mm 处用一个 45° 小错位并回原线；出线段太短时把它整段平移到中心线
    - 斜着进出：端点留在寻路检查过的焊盘内格子上"""
    k = 0
    while k < len(pts) and in_pad(pts[k], p): k += 1
    if k == 0 or k == len(pts): return pts
    pts = pts[k-1:]
    C = (p['x'], p['y']); d = (pts[1][0]-pts[0][0], pts[1][1]-pts[0][1]); L2 = d[0]**2+d[1]**2
    along = (abs(d[1]) < 1e-9 and p['w'] >= p['h']) or (abs(d[0]) < 1e-9 and p['h'] >= p['w'])
    if L2 == 0 or not along: return pts
    Ld = math.sqrt(L2); u = (d[0]/Ld, d[1]/Ld)
    off = (pts[0][0]-C[0])*(-u[1])+(pts[0][1]-C[1])*u[0]          # 原线相对中心线的偏移（带符号）
    if abs(off) < 1e-6: pts[0] = C; return pts
    if abs(off) > G/2+5e-3:        # 宽焊盘上从偏心的一列出线（不在出线走廊里）：只把端点沿原线伸到焊盘中心那一排
        t = (C[0]-pts[0][0])*u[0]+(C[1]-pts[0][1])*u[1]
        pts[0] = (pts[0][0]+u[0]*t, pts[0][1]+u[1]*t); return pts
    half = p['h']/2 if abs(u[0]) < 1e-9 else p['w']/2
    ext = half+0.2; reach = (pts[1][0]-C[0])*u[0]+(pts[1][1]-C[1])*u[1]
    if reach > ext+abs(off)+0.05:
        A = (C[0]+u[0]*ext, C[1]+u[1]*ext)
        B = (A[0]+u[0]*abs(off)-u[1]*off, A[1]+u[1]*abs(off)+u[0]*off)
        return [C, A, B]+pts[1:]
    if len(pts) > 2:
        q = isect(C, d, pts[1], (pts[2][0]-pts[1][0], pts[2][1]-pts[1][1]))
        if q is not None and math.dist(q, pts[1]) <= 1.5*G: pts[1] = q; pts[0] = C
    return pts
def to_geom(path, n, w, mypads):
    runs = [[path[0]]]
    for u, v in zip(path, path[1:]):
        if u // N != v // N: runs.append([v])
        else: runs[-1].append(v)
    segs, vias = [], []
    for ri, run in enumerate(runs):
        L = run[0] // N
        pts = simplify([cxy(c % N) for c in run])
        for p in mypads:
            if L in p['lays'] and in_pad(pts[0], p): pts = snap(pts, p); break
        pts = pts[::-1]
        for p in mypads:
            if L in p['lays'] and in_pad(pts[0], p): pts = snap(pts, p); break
        pts = pts[::-1]
        small = [p for p in mypads if L in p['lays'] and (min(p['w'], p['h']) < w-1e-6 or min(p['w'], p['h']) <= 0.35 and w > P['sig_w'])]
        nw = P['sig_w'] if any(min(p['w'], p['h']) <= 0.35 for p in small) else max(P['sig_w'], min([w]+[min(p['w'], p['h']) for p in small]))
        def innz(q): return any(math.hypot(max(abs(q[0]-p['x'])-p['w']/2, 0), max(abs(q[1]-p['y'])-p['h']/2, 0)) < 1.0+G for p in small)
        for a, b in zip(pts, pts[1:]):
            ln = math.dist(a, b)
            if ln < 1e-6: continue
            if not small: segs.append(dict(k='seg', net=n, lays=(L,), a=a, b=b, hw=w/2, lock=ncls(nets[n]) < 2)); continue
            K = max(1, int(ln/0.05)); fl = [innz((a[0]+(b[0]-a[0])*t/K, a[1]+(b[1]-a[1])*t/K)) for t in range(K+1)]
            st_ = 0                    # 粗线接细脚：细焊盘 1 mm 内的部分收细（和障碍图的收细区一致）
            for t in range(1, K+2):
                if t == K+1 or fl[t] != fl[st_]:
                    e = min(t, K)
                    pa_ = (a[0]+(b[0]-a[0])*st_/K, a[1]+(b[1]-a[1])*st_/K); pb_ = (a[0]+(b[0]-a[0])*e/K, a[1]+(b[1]-a[1])*e/K)
                    if math.dist(pa_, pb_) > 1e-6:
                        segs.append(dict(k='seg', net=n, lays=(L,), a=pa_, b=pb_, hw=(nw if fl[st_] else w)/2, lock=ncls(nets[n]) < 2))
                    st_ = e
        if ri < len(runs)-1: vias.append(dict(k='via', net=n, lays=(0, 1), cx=pts[-1][0], cy=pts[-1][1], r=RV, lock=ncls(nets[n]) < 2))
    return segs, vias

# ---------- 本地间距检查（第 2e 条） ----------
def shp(o):
    if 'g' not in o:
        if o['k'] == 'pad': o['g'] = box(o['cx']-o['hw'], o['cy']-o['hh'], o['cx']+o['hw'], o['cy']+o['hh'])
        elif o['k'] == 'seg': o['g'] = LineString([o['a'], o['b']]).buffer(o['hw'], 8) if o['a'] != o['b'] else Point(o['a']).buffer(o['hw'], 8)
        else: o['g'] = Point(o['cx'], o['cy']).buffer(o['r'], 16)
    return o['g']
def drc(new, pool):
    bad = []
    for a in new:
        ga = shp(a); ax0, ay0, ax1, ay1 = ga.bounds
        for b in pool:
            if b is a: continue
            if b.get('resv') and a['net'] >= 0 and ncls(nets[a['net']]) == 2: continue
            if a['k'] == 'via' and b['k'] == 'via' and math.hypot(a['cx']-b['cx'], a['cy']-b['cy']) < P['via_h']+0.3-0.005:
                bad.append((a, b, math.hypot(a['cx']-b['cx'], a['cy']-b['cy'])-P['via_h'])); continue   # 孔到孔，同网络也算
            if b['net'] == a['net'] and a['net'] >= 0: continue
            if not set(a['lays']) & set(b['lays']): continue
            gb = shp(b); bx0_, by0_, bx1_, by1_ = gb.bounds
            if bx0_ > ax1+CL or bx1_ < ax0-CL or by0_ > ay1+CL or by1_ < ay0-CL: continue
            dd = ga.distance(gb)
            cl_ = PAIR_GAP if a['net'] >= 0 and PARTNER.get(a['net']) == b['net'] and a['k'] == 'seg' and b['k'] == 'seg' else CL
            if dd < cl_+a.get('xc', 0)+b.get('xc', 0)-0.005: bad.append((a, b, dd))
    return bad

# ---------- 主循环 ----------
padcells = collections.defaultdict(list)   # 网络 → [(焊盘, 格集合)]
for p in pads:
    if p['net'] not in nid or p['net'] in SKIP: continue
    i0, i1 = int((p['x']-p['w']/2-x0)/G), int((p['x']+p['w']/2-x0)/G)
    j0, j1 = int((p['y']-p['h']/2-y0)/G), int((p['y']+p['h']/2-y0)/G)
    cells = {L*N+j*NX+i for L in p['lays'] for j in range(j0, j1+1) for i in range(i0, i1+1)
             if 0 <= i < NX and 0 <= j < NY and in_pad((XS[i], YS[j]), p)}
    if not cells:
        i, j = int((p['x']-x0)/G), int((p['y']-y0)/G); cells = {L*N+j*NX+i for L in p['lays']}
    padcells[nid[p['net']]].append((p, cells))
ONLY = opt.get('only'); NETS = set(opt['nets'].split(',')) if opt.get('nets') else None
todo = [n for n, ps in padcells.items() if len(ps) >= 2
        and (ONLY is None or ['diff', 'power', 'signal'][ncls(nets[n])] == ONLY) and (NETS is None or nets[n] in NETS)]
mstlen = lambda n: sum(math.dist((a['x'], a['y']), (b['x'], b['y'])) for (a, _), (b, _) in zip(padcells[n], padcells[n][1:]))
FIRST = set(opt['first'].split(',')) if opt.get('first') else set()      # 人工指定先布的网络
todo.sort(key=lambda n: (-1 if nets[n] in FIRST else (-0.5 if nets[n] in SWNETS else ncls(nets[n])), mstlen(n)))   # 开关节点最先布（比差分线、提前的信号线都早：它最短也最要紧）
REJ = []

def route_net(n, anchors=None):
    ps = list(padcells[n]); w = width(nets[n]); cls = ncls(nets[n])
    anc = []
    for (ax_, ay_), L_ in (anchors or []):     # 锚点：成对布线段的端点，当作已连好的"焊盘"
        i_, j_ = int((ax_-x0)/G), int((ay_-y0)/G); c_ = L_*N+j_*NX+i_
        anc.append(c_); ps.append((dict(ref='', num='成对段端', net=nets[n], x=ax_, y=ay_, w=1e-3, h=1e-3, lays=(L_,), anchor=(ax_, ay_)), {c_}))
    # 粗线接细脚：焊盘附近收细。收到信号线宽（不是焊盘宽）——0.5 mm 脚距相邻两根 0.3 mm 的电源线正好只剩 0.2 mm，
    # 一点余量都没有（V1.1 J10.10 / J10.11，2026-12-04）
    mp = min(min(p['w'], p['h']) for p, _ in ps)
    neck = w if w <= P['sig_w'] else P['sig_w'] if mp <= 0.35 else max(P['sig_w'], min(w, mp))
    layer_opts = [(0,), (1,), (0, 1)] if cls == 0 or nets[n] in SWNETS else [(0, 1)]   # 差分线、开关节点先试只走一层，都不通再允许换层（报告里提示）
    myp = [p for p, _ in ps if 'anchor' not in p]
    ai = [k for k, (p, _) in enumerate(ps) if 'anchor' in p]
    # 同一器件上相邻、对齐、中心距 ≤ 1 mm 的同网脚（QFN 的成对电源 / 开关脚）：先直接连一小段，当一个焊盘
    # （V1.1 的 TPS_L1 是 U4.8/U4.9，分开连时两脚之间穿不过去，绕到底层打了 2 个孔，2026-12-05）
    grp = list(range(len(ps))); bridges = []
    def fnd(k):
        while grp[k] != k: k = grp[k]
        return k
    for i_ in range(len(ps)):
        for j_ in range(i_+1, len(ps)):
            pa_, pb_ = ps[i_][0], ps[j_][0]
            if 'anchor' in pa_ or 'anchor' in pb_ or not pa_['ref'] or pa_['ref'] != pb_['ref'] or not set(pa_['lays']) & set(pb_['lays']): continue
            if math.dist((pa_['x'], pa_['y']), (pb_['x'], pb_['y'])) > 1.0 or min(abs(pa_['x']-pb_['x']), abs(pa_['y']-pb_['y'])) > 0.01: continue
            L_ = min(set(pa_['lays']) & set(pb_['lays']))
            bw = min(w, min(pa_['w'], pa_['h'], pb_['w'], pb_['h']))
            sg_ = dict(k='seg', net=n, lays=(L_,), a=(pa_['x'], pa_['y']), b=(pb_['x'], pb_['y']), hw=bw/2, lock=cls < 2)
            if drc([sg_], objs): continue
            bridges.append(sg_); grp[fnd(j_)] = fnd(i_)
    objs.extend(bridges)
    def with_group(k): return [q for q in range(len(ps)) if fnd(q) == fnd(k)]
    for lays in layer_opts:
        ob = obstacles(n, w/2, neck/2, False)
        start = ai if ai else with_group(0)
        tree = set().union(*[ps[k][1] for k in start]); done = set(start); new = list(bridges); nfail = []
        while len(done) < len(ps):
            best = min((k for k in range(len(ps)) if k not in done),
                       key=lambda k: min(math.dist((ps[k][0]['x'], ps[k][0]['y']), (ps[d][0]['x'], ps[d][0]['y'])) for d in done))
            near = min(done, key=lambda d: math.dist((ps[best][0]['x'], ps[best][0]['y']), (ps[d][0]['x'], ps[d][0]['y'])))
            a, b = ps[near][0], ps[best][0]
            path = None
            for mg in (3, 10, 1e9):
                bb_ = (int((min(a['x'], b['x'])-mg-x0)/G), int((min(a['y'], b['y'])-mg-y0)/G),
                       int((max(a['x'], b['x'])+mg-x0)/G), int((max(a['y'], b['y'])+mg-y0)/G))
                bb_ = (max(0, bb_[0]), max(0, bb_[1]), min(NX-1, bb_[2]), min(NY-1, bb_[3]))
                path = astar(tree, ps[best][1], ob, lays, len(lays) > 1, bb_)
                if path: break
            if path:
                sg, vs = to_geom(path, n, w, myp)
                for k in ai:                       # 从锚点格出发：补一小段到成对段的精确端点
                    if path[0] in ps[k][1]:
                        A_ = ps[k][0]['anchor']; B_ = cxy(path[0] % N)
                        if math.dist(A_, B_) > 1e-6: sg.append(dict(k='seg', net=n, lays=(path[0]//N,), a=A_, b=B_, hw=w/2, lock=cls < 2))
                bad = drc(sg+vs, objs)
                if bad and '--debug' in sys.argv:
                    a_, b_, dd_ = bad[0]
                    print('  [调试] 新段', a_['k'], [round(v, 3) for v in (a_.get('a', (0, 0))+a_.get('b', (0, 0)))], 'hw', round(a_.get('hw', 0), 3),
                          '撞', desc(b_), [round(v, 3) for v in (b_.get('a', (0, 0))+b_.get('b', (0, 0)))] if b_['k'] == 'seg' else (round(b_['cx'], 3), round(b_['cy'], 3)), 'hw', round(b_.get('hw', 0), 3), 'd', round(dd_, 3))
                    for c in path:
                        L_, cc_ = divmod(c, N); q = (XS[cc_ % NX], YS[cc_ // NX])
                        if shp(b_).distance(Point(q)) < 1.0: print('    格', L_, round(q[0], 2), round(q[1], 2), '挡', ob[0][L_][cc_], '走廊', ob[2][L_][cc_], '收细', ob[5][L_][cc_], '离对象', round(shp(b_).distance(Point(q)), 3))
                if bad: path = None; nfail.append((a, b, f"间距不足 {bad[0][2]:.3f} mm（{desc(bad[0][1])}）")); REJ.extend(sg+vs)
                else:
                    new += sg+vs; objs.extend(sg+vs); tree |= set(path) | set().union(*[ps[q][1] for q in with_group(best)])
            else:
                nfail.append((a, b, '找不到路'))
            done |= set(with_group(best))
            if not path: tree |= set().union(*[ps[q][1] for q in with_group(best)])
        if not nfail or lays == layer_opts[-1]: return new, nfail
        for o in new:                    # 差分线：顶层不通，整对换到底层再试（桥接段保留）
            if o not in bridges: objs.remove(o)
    return new, nfail

PAIRINFO = {}   # 成对布线结果：网络 → dict(len, coupled)
def mst_edges(n):
    ps = [p for p, _ in padcells[n]]
    if len(ps) < 2: return []
    done, es = [ps[0]], []; rest = ps[1:]
    while rest:
        a, b = min(((a, b) for a in done for b in rest), key=lambda e: math.dist((e[0]['x'], e[0]['y']), (e[1]['x'], e[1]['y'])))
        es.append((a, b, math.dist((a['x'], a['y']), (b['x'], b['y'])))); done.append(b); rest.remove(b)
    return es
def route_pair(n, m):
    """差分对成对布线：取两根各自最长的一段（两头都挨着），当一根"胖线"（宽 = 2×线宽 + 对内间距）只走一层寻路，
    中心线往两边各偏 PITCH/2 得到两根平行线；两头剩下的短线回到 route_net 逐根接（锚点）。失败返回 None。"""
    eP, eN = mst_edges(n), mst_edges(m)
    if not eP or not eN: return None
    a, b, lp = max(eP, key=lambda e: e[2]); c, d, ln = max(eN, key=lambda e: e[2])
    D = lambda p, q: math.dist((p['x'], p['y']), (q['x'], q['y']))
    if D(a, c)+D(b, d) > D(a, d)+D(b, c): c, d = d, c
    if min(lp, ln) < 5 or D(a, c) > 3 or D(b, d) > 3: return None
    w = width(nets[n]); hwf = S2+w/2
    mA = ((a['x']+c['x'])/2, (a['y']+c['y'])/2); mB = ((b['x']+d['x'])/2, (b['y']+d['y'])/2)
    for L in (0, 1):
        if L not in a['lays'] or L not in b['lays'] or L not in c['lays'] or L not in d['lays']: continue
        ob = obstacles(n, hwf, hwf, False, own2=m)
        def near(mid):
            out = {}
            i0, i1 = int((mid[0]-2.5-x0)/G), int((mid[0]+2.5-x0)/G); j0, j1 = int((mid[1]-2.5-y0)/G), int((mid[1]+2.5-y0)/G)
            for j in range(max(0, j0), min(NY, j1+1)):
                for i in range(max(0, i0), min(NX, i1+1)):
                    dd = math.hypot(XS[i]-mid[0], YS[j]-mid[1])
                    if dd <= 2.5 and not ob[0][L][j*NX+i]: out[L*N+j*NX+i] = 3.0*dd   # 离两焊盘中点越远，两头单独走的短线越长
            return out
        src, dst = near(mA), near(mB)
        if '--debug' in sys.argv: print(f'  [成对] 层 {L} 起点 {len(src)} 格 终点 {len(dst)} 格')
        if not src or not dst: continue
        bb_ = (max(0, int((min(mA[0], mB[0])-10-x0)/G)), max(0, int((min(mA[1], mB[1])-10-y0)/G)),
               min(NX-1, int((max(mA[0], mB[0])+10-x0)/G)), min(NY-1, int((max(mA[1], mB[1])+10-y0)/G)))
        path = astar(src, list(dst), ob, (L,), False, bb_, g0=src)
        if '--debug' in sys.argv: print(f'  [成对] 寻路 {"成" if path else "败"}')
        if not path or len(path) < 3: continue
        pts = simplify([cxy(q % N) for q in path])
        cl = LineString(pts)
        sides = [cl.offset_curve(S2, join_style='mitre', mitre_limit=5.0), cl.offset_curve(-S2, join_style='mitre', mitre_limit=5.0)]
        if any(g.geom_type != 'LineString' for g in sides): continue
        sides = [list(g.coords) if math.dist(g.coords[0], pts[0]) < math.dist(g.coords[-1], pts[0]) else list(g.coords)[::-1] for g in sides]
        # 哪一侧是 n：起点离 n 的焊盘近的那侧
        if math.dist(sides[0][0], (a['x'], a['y'])) > math.dist(sides[1][0], (a['x'], a['y'])): sides = sides[::-1]
        new = []
        for net_, line in ((n, sides[0]), (m, sides[1])):
            for u, v in zip(line, line[1:]):
                if math.dist(u, v) > 1e-6: new.append(dict(k='seg', net=net_, lays=(L,), a=tuple(u), b=tuple(v), hw=w/2, lock=True, pair=True))
        bad_ = drc(new, objs)
        if bad_ and '--debug' in sys.argv: print('  [成对] 间距不过', len(bad_), [(desc(x[1]), round(x[2], 3)) for x in bad_[:5]])
        if bad_: continue
        objs.extend(new)
        PAIRINFO[n] = PAIRINFO[m] = dict(coupled=round(cl.length, 1), ends=((a, b), (c, d)))
        return new, {n: [(tuple(sides[0][0]), L), (tuple(sides[0][-1]), L)], m: [(tuple(sides[1][0]), L), (tuple(sides[1][-1]), L)]}
    return None

def path_len(n, a, z):
    """本网铜线上，从焊盘 a 到焊盘 z 的最短路径长度（T 形接头处把线段切开，0.02 mm 内的点合并）"""
    S_ = [(o['a'], o['b']) for o in objs if o['net'] == n and o['k'] == 'seg']
    if not S_: return None
    ends = [q for sg in S_ for q in sg]; K = lambda q: (round(q[0]/0.02), round(q[1]/0.02))
    E = collections.defaultdict(list)
    for u, v in S_:
        L = math.dist(u, v) or 1e-9; dx, dy = v[0]-u[0], v[1]-u[1]
        ts = sorted({0.0, 1.0} | {((q[0]-u[0])*dx+(q[1]-u[1])*dy)/L/L for q in ends if 0 < ((q[0]-u[0])*dx+(q[1]-u[1])*dy)/L/L < 1 and abs((q[0]-u[0])*dy-(q[1]-u[1])*dx)/L < 0.02})
        P_ = [(u[0]+dx*t, u[1]+dy*t) for t in ts]
        for x_, y_ in zip(P_, P_[1:]): d_ = math.dist(x_, y_); E[K(x_)].append((K(y_), d_)); E[K(y_)].append((K(x_), d_))
    for k_ in list(E):                     # 落在相邻 0.02 mm 格子里的点也算同一点（取整边界两侧）
        if k_[0] == 'pad': continue
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                q_ = (k_[0]+di, k_[1]+dj)
                if (di or dj) and q_ in E: E[k_].append((q_, 0.0))
    # 焊盘也是节点：端点落在本网焊盘里的线段，经焊盘连通（按到焊盘中心的距离计长）
    for k_, (pp, _) in enumerate(padcells[n]):
        pk = ('pad', k_)
        for q_ in list(E):
            if q_[0] == 'pad': continue
            xy = (q_[0]*0.02, q_[1]*0.02)
            if in_pad(xy, pp, 0.03):
                d_ = math.hypot(xy[0]-pp['x'], xy[1]-pp['y']); E[pk].append((q_, d_)); E[q_].append((pk, d_))
    def near(p):
        for k_, (pp, _) in enumerate(padcells[n]):
            if pp is p: return ('pad', k_)
        return min((t for t in E if t[0] != 'pad'), key=lambda t: math.hypot(t[0]*0.02-p['x'], t[1]*0.02-p['y']))
    A, Z = near(a), near(z); dist = {A: 0.0}; pq = [(0.0, A)]
    while pq:
        d_, u = heapq.heappop(pq)
        if u == Z: return d_
        if d_ > dist.get(u, 1e18): continue
        for v, w_ in E[u]:
            if d_+w_ < dist.get(v, 1e18): dist[v] = d_+w_; heapq.heappush(pq, (d_+w_, v))
    return None

def tune_pair(n, m, ends):
    """等长：在短的那根的成对直线段上加 45° 梯形凸起（往远离另一根的一侧），补到长度差 ≤ 0.1 mm（好板 44/49 对）。"""
    (a, b), (c, d) = ends
    la, lb = path_len(n, a, b), path_len(m, c, d)
    if la is None or lb is None: return None
    sk = abs(la-lb)
    # 门槛按信号类型（用户 2026-12-05 问"必须这样吗"）：USB 2.0 D+/D-（ESP32 是全速 12 Mbps，一位 83 ns）差 3 mm 只有约 20 ps，不加凸起；
    # USB 3.0 SS、HDMI、以太网等高速线补到 0.1 mm（好板 USB 集线器类 44/49 对 ≤ 0.1）。--pair_skew 可强制
    hs = re.search(r'SS[TR]X|TMDS|HDMI|_D\d[+-]$|CLK[+-]$|ETH|MIPI|LVDS|PCIE', nets[n].upper())
    tol = float(opt.get('pair_skew', 0.1 if hs else 3.0))
    if sk <= tol: return dict(skew=round(sk, 2), bumps=0, tol=tol)
    short = n if la < lb else m; other = m if short == n else n
    need = sk
    w = width(nets[short]); F = 0.4; GAPB = 0.4        # 凸起顶部平段、两个凸起之间的间距
    segs_ = sorted([o for o in objs if o['net'] == short and o.get('pair')], key=lambda o: -math.dist(o['a'], o['b']))
    partner_segs = [o for o in objs if o['net'] == other and o.get('pair')]
    added = 0.0; nb = 0
    for sg in segs_:
        if need-added <= 0.05: break
        A_, B_ = sg['a'], sg['b']; Lg = math.dist(A_, B_)
        u = ((B_[0]-A_[0])/Lg, (B_[1]-A_[1])/Lg); nrm = (-u[1], u[0])
        mid = ((A_[0]+B_[0])/2, (A_[1]+B_[1])/2)
        q = min(partner_segs, key=lambda o: LineString([o['a'], o['b']]).distance(Point(mid)))
        side = (q['a'][0]+q['b'][0])/2-mid[0], (q['a'][1]+q['b'][1])/2-mid[1]
        if side[0]*nrm[0]+side[1]*nrm[1] > 0: nrm = (-nrm[0], -nrm[1])    # 往远离另一根的一侧凸
        for h in (0.6, 0.45, 0.3, 0.2):
            per = 2*h*(math.sqrt(2)-1)
            k = min(int(math.ceil((need-added)/per)), int((Lg-1.0)//(2*h+F+GAPB)))
            if k <= 0: continue
            hh = min(h, (need-added)/(k*2*(math.sqrt(2)-1)))      # 最后按需要缩小高度，正好补齐
            foot = k*(2*hh+F)+(k-1)*GAPB; t0 = (Lg-foot)/2
            P = lambda t, z=0.0: (A_[0]+u[0]*t+nrm[0]*z, A_[1]+u[1]*t+nrm[1]*z)
            pts = [A_]; t = t0
            for _ in range(k):
                pts += [P(t), P(t+hh, hh), P(t+hh+F, hh), P(t+2*hh+F)]; t += 2*hh+F+GAPB
            pts.append(B_)
            new = [dict(k='seg', net=short, lays=sg['lays'], a=x_, b=y_, hw=w/2, lock=True, pair=True, tune=True) for x_, y_ in zip(pts, pts[1:]) if math.dist(x_, y_) > 1e-6]
            objs.remove(sg)
            if drc(new, objs): objs.append(sg); continue
            objs.extend(new); added += k*2*hh*(math.sqrt(2)-1); nb += k
            for o in (routed.get(short) or []):
                pass
            routed[short] = [o for o in routed.get(short, []) if o is not sg]+new
            break
    la, lb = path_len(n, a, b), path_len(m, c, d)
    return dict(skew=round(abs(la-lb), 2) if la and lb else None, bumps=nb, tol=tol)

def desc(o):
    if o['k'] == 'pad': return f"{o['pad']['ref']}.{o['pad']['num']}"
    return f"{nets[o['net']] if o['net'] >= 0 else '无网络'} 的{'线' if o['k'] == 'seg' else '孔'}"

def blockers(n, a_cells, b_cells):
    """软模式再找一次路，返回挡路的一般信号网络"""
    w = width(nets[n]); ob = obstacles(n, w/2, w/2, True)
    path = astar(a_cells, b_cells, ob, (0, 1), True, (0, 0, NX-1, NY-1))
    if not path: return set()
    soft = ob[4]
    return {soft[c // N][c % N] for c in path if soft[c // N][c % N] >= 0}

# 细脚距出线预留：细焊盘（短边 ≤ 0.35 mm）的脚，先沿长轴往器件外侧占一小段（焊盘外 0.6 mm），先布的电源 / 差分线不能压；
# 一般信号线不受它限制（相邻脚的预留互相挡会把整排出口堵死，实测布不通从 3 条变 11 条）。
# 好板子都是先扇出再布线；不预留时先布的电源线会横着盖住中间的脚（V1.1 的 VBAT 盖住 U4.12 TPS_EN，2026-12-04）
RESV = []
if '--reserve' in sys.argv:            # 默认关：实测让布不通变多，留作实验
    ctr = collections.defaultdict(list)
    for p in pads: ctr[p['ref']].append((p['x'], p['y']))
    for n, ps in padcells.items():
        if nets[n] in SKIP: continue
        for p, _ in ps:
            if min(p['w'], p['h']) > 0.35 or not p['ref'] or abs(p['w']-p['h']) < 0.05 or len(p['lays']) != 1: continue
            cx_ = sum(x for x, _ in ctr[p['ref']])/len(ctr[p['ref']]); cy_ = sum(y for _, y in ctr[p['ref']])/len(ctr[p['ref']])
            ext = 0.6
            if p['h'] > p['w']:
                sg_ = 1 if p['y'] >= cy_ else -1; a_ = (p['x'], p['y']+sg_*p['h']/2); b_ = (p['x'], p['y']+sg_*(p['h']/2+ext))
            else:
                sg_ = 1 if p['x'] >= cx_ else -1; a_ = (p['x']+sg_*p['w']/2, p['y']); b_ = (p['x']+sg_*(p['w']/2+ext), p['y'])
            RESV.append(dict(k='seg', net=n, lays=p['lays'], a=a_, b=b_, hw=min(P['sig_w'], min(p['w'], p['h']))/2, lock=True, resv=True))
    objs.extend(RESV)
    print(f"细脚距出线预留 {len(RESV)} 段")
MAIN = None
def in_main(L, x, y): return MAIN is None or MAIN[L].contains(Point(x, y))
HH_MIN = 0.3                                     # 孔到孔（嘉立创 11.8 mil），同网络也算
def via_ok(x, y): return all(math.hypot(o['cx']-x, o['cy']-y) >= P['via_h']+HH_MIN+0.02 for o in objs if o['k'] == 'via')
FRONT = None                                     # 先扇出时：别的网络细脚正前方 1 mm 不放地孔
def front_zone():
    ctr = collections.defaultdict(list)
    for q in pads: ctr[q['ref']].append((q['x'], q['y']))
    gs = []
    for q in pads:
        if q['net'] in SKIP or not q['net'] or not q['ref'] or min(q['w'], q['h']) > 0.35 or abs(q['w']-q['h']) < 0.05: continue
        cx_ = sum(x for x, _ in ctr[q['ref']])/len(ctr[q['ref']]); cy_ = sum(y for _, y in ctr[q['ref']])/len(ctr[q['ref']])
        hw_ = min(q['w'], q['h'])/2+P['sig_w']/2+CL
        if q['h'] > q['w']:
            y1 = q['y']+(1 if q['y'] >= cy_ else -1)*(q['h']/2+1.0); gs.append(box(q['x']-hw_, min(q['y'], y1), q['x']+hw_, max(q['y'], y1)))
        else:
            x1 = q['x']+(1 if q['x'] >= cx_ else -1)*(q['w']/2+1.0); gs.append(box(min(q['x'], x1), q['y']-hw_, max(q['x'], x1), q['y']+hw_))
    return prep(unary_union(gs)) if gs else None
def gnd_via(p):
    """贴片地焊盘就近打一个地孔（落点要在主地里、孔到孔够远）。成功返回 True"""
    n = nid[p['net']]; L = p['lays'][0]
    # 不共用附近的地孔：EDA 实测附近有地孔不等于连上了（C10.2 被线围住，2026-12-04）
    w = max(P['sig_w'], min(0.5, min(p['w'], p['h'])))
    blk, vb = obstacles(n, w/2, w/2, False)[:2]
    # 地网络不在 padcells 里：起点取焊盘内所有格（只取中心一格时，细脚的中心格四周都被相邻脚挡住，出不去）
    src = [L*N+j*NX+i for j in range(int((p['y']-p['h']/2-y0)/G), int((p['y']+p['h']/2-y0)/G)+1)
           for i in range(int((p['x']-p['w']/2-x0)/G), int((p['x']+p['w']/2-x0)/G)+1)
           if 0 <= i < NX and 0 <= j < NY and in_pad((XS[i], YS[j]), p)] or [L*N+int((p['y']-y0)/G)*NX+int((p['x']-x0)/G)]
    dist = {c: 0.0 for c in src}; prev = {}; pq = [(0.0, c) for c in src]; hit = None
    while pq:
        dcur, c = heapq.heappop(pq)
        if dcur > dist.get(c, 1e9): continue
        cc = c % N
        if not vb[cc] and not blk[1-L][cc] and dcur > 0 and in_main(1-L, XS[cc % NX], YS[cc // NX]) and via_ok(XS[cc % NX], YS[cc // NX]) \
                and (FRONT is None or not FRONT.intersects(Point(XS[cc % NX], YS[cc // NX]).buffer(RV))): hit = c; break
        if dcur > 2.5: continue
        i, j = cc % NX, cc // NX
        for di, dj in DIRS:
            ii, jj = i+di, j+dj
            if not (0 <= ii < NX and 0 <= jj < NY): continue
            c2 = L*N+jj*NX+ii
            if blk[L][jj*NX+ii] and c2 not in src: continue
            if di and dj and blk[L][j*NX+ii] and blk[L][jj*NX+i]: continue
            nd_ = dcur+G*(SQ2 if di and dj else 1)
            if nd_ < dist.get(c2, 1e9): dist[c2] = nd_; prev[c2] = c; heapq.heappush(pq, (nd_, c2))
    if hit is None: return False
    path = [hit]
    while path[-1] in prev: path.append(prev[path[-1]])
    path = path[::-1] + [(1-L)*N + hit % N]          # 最后换层 = 打孔
    sg, vs = to_geom(path, n, w, [p])
    if drc(sg+vs, objs): return False
    for o in sg+vs: o['lock'] = True
    objs.extend(sg+vs); return True

# 细脚距地脚先扇出：连接器 / 芯片上 ≤ 0.35 mm 的地脚，布线前就打好地孔，后面的线绕开它
# （布完再打常常已经被围死：V1.1 J10.2 上面是 I2C 孔、下面是 CAM_2V8 线，2026-12-04）
PRE_GND = set()
if '--no-gnd-vias' not in sys.argv:
    from shapely.prepared import prep
    FRONT = front_zone()
    for p in pads:
        if p['net'] in SKIP and p['net'] in nid and len(p['lays']) == 1 and p['ref'] and min(p['w'], p['h']) <= 0.35:
            if gnd_via(p): PRE_GND.add(id(p))
    print(f"细脚距地脚先打地孔 {len(PRE_GND)} 个")
    FRONT = None
BASE = list(objs)
if SWNETS: print(f"开关节点（按连接关系认）：{', '.join(sorted(SWNETS))}")
def run_pass(order):
    global queue, rips, fails, routed
    objs[:] = BASE; queue = collections.deque(order); rips = collections.Counter(); fails = {}; routed = {}
    while queue:
        n = queue.popleft()
        m = PARTNER.get(n)
        if m is not None and m in queue and '--no_pair' not in sys.argv:
            rp = route_pair(n, m)
            if rp:
                cseg, anc = rp; queue.remove(m)
                for k_ in (n, m):
                    nw, nf_k = route_net(k_, anc[k_])
                    routed[k_] = [o for o in cseg if o['net'] == k_]+nw
                    if nf_k: fails[k_] = nf_k
                    else: fails.pop(k_, None)
                    print(f"  {nets[k_]:<16} 差分（成对 {PAIRINFO[k_]['coupled']} mm）  {'✔' if not nf_k else '✘ ' + '; '.join(f'{a['ref']}.{a['num']}→{b['ref']}.{b['num']} {why}' for a, b, why in nf_k)}", flush=True)
                if n not in fails and m not in fails and '--no_tune' not in sys.argv:
                    tr = tune_pair(n, m, PAIRINFO[n]['ends'])
                    PAIRINFO[n]['tune'] = PAIRINFO[m]['tune'] = tr
                    print(f"  {nets[n]}/{nets[m]} 等长：加 {tr['bumps'] if tr else 0} 个凸起，长度差 {tr['skew'] if tr else '?'} mm（门槛 {tr['tol'] if tr else '?'} mm）", flush=True)
                continue
        new, nf = route_net(n)
        routed[n] = new
        if nf and ncls(nets[n]) == 2 or nf and ncls(nets[n]) == 1:
            # 拆掉挡路的一般信号线，重布本网
            ps = padcells[n]
            a_cells = set().union(*[c for _, c in ps[:1]]) | {L*N+int((o['a'][1]-y0)/G)*NX+int((o['a'][0]-x0)/G) for o in new if o['k'] == 'seg' for L in o['lays']}
            b_cells = set().union(*[c for p, c in ps if any(p is f[1] for f in nf)]) or ps[-1][1]
            bl = {m for m in blockers(n, a_cells, b_cells) if rips[m] < 2 and m != n}
            if bl:
                for m in bl:
                    for o in routed.pop(m, []):
                        if o in objs: objs.remove(o)
                    rips[m] += 1; queue.append(m)
                for o in new:
                    if o in objs: objs.remove(o)
                new, nf = route_net(n); routed[n] = new
        if nf: fails[n] = nf
        else: fails.pop(n, None)
        print(f"  {nets[n]:<16} {'差分' if ncls(nets[n]) == 0 else '电源' if ncls(nets[n]) == 1 else '信号'}  "
              f"{'✔' if not nf else '✘ ' + '; '.join(f'{a['ref']}.{a['num']}→{b['ref']}.{b['num']} {why}' for a, b, why in nf)}", flush=True)
    return fails

# 多遍：布不通就整板重来，取布不通最少的一遍。
# 上一遍布不通的网络排到同类最前；布不通过的一般信号线升到电源线之前（细脚距中间的脚常被先布的电源线盖住出口，
# 电源线绕路的余地比它大。V1.1 的 TPS_EN 被 VBAT 盖住，2026-12-04）
PASSES = int(opt.get('passes', 3)); best = None; order = list(todo); EVER = set()
for pi in range(PASSES):
    print(f"第 {pi+1} 遍", flush=True)
    f_ = run_pass(order)
    nf_ = sum(len(v) for v in f_.values())
    if best is None or nf_ < best[0]: best = (nf_, list(objs), dict(f_), pi+1)
    if not nf_: break
    EVER |= set(f_)
    order = sorted(order, key=lambda n: (-1 if nets[n] in FIRST else -0.5 if nets[n] in SWNETS else 0.5 if ncls(nets[n]) == 2 and n in EVER else ncls(nets[n]), n not in f_, mstlen(n)))
objs[:] = [o for o in best[1] if not o.get('resv')]; fails = best[2]

# ---------- 地孔：每个贴片地焊盘就近打一个地过孔（框架"地孔紧挨焊盘"；线把焊盘围住时铺铜进不去） ----------
# ---------- 地铺铜连通：每层铺铜减去别的网络（外扩间距），按地孔 / 通孔地焊盘把两层的块连起来，最大的一团算"主地" ----------
from shapely.prepared import prep
POUR_CL = float(opt.get('pour_clear', 0.25))
def gnd_main():
    regs = []                                    # (层, 多边形)
    for L in (0, 1):
        pp = [Polygon(seg_poly(q[2]['polygon'] if isinstance(q[2], dict) else q[2])).buffer(0) for q in r['pours']
              if str(q[0]) == str(L+1) and (q[1] or '') in SKIP]
        pp = [g for g in pp if g.area > 0]
        if not pp: continue
        other = unary_union([shp(o).buffer(POUR_CL+o.get('xc', 0)) for o in objs if L in o['lays'] and (o['net'] < 0 or nets[o['net']] not in SKIP)])
        free = unary_union(pp).intersection(area.buffer(P['edge']-0.2)).difference(other).buffer(-0.1).buffer(0.1)
        regs += [(L, g) for g in getattr(free, 'geoms', [free]) if g.area > 0.05]
    par = list(range(len(regs)))
    def fd(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    links = [Point(o['cx'], o['cy']) for o in objs if o['net'] >= 0 and nets[o['net']] in SKIP and (o['k'] == 'via' or o['k'] == 'pad' and len(o['lays']) == 2)]
    pr = [prep(g) for _, g in regs]
    for pt in links:
        hit_ = [k for k in range(len(regs)) if pr[k].contains(pt)]
        for k in hit_[1:]: par[fd(k)] = fd(hit_[0])
    tot = collections.Counter()
    for k, (_, g) in enumerate(regs): tot[fd(k)] += g.area
    if not tot: return None
    root = tot.most_common(1)[0][0]
    return [prep(unary_union([g for k, (L_, g) in enumerate(regs) if L_ == L and fd(k) == root] or [Polygon()])) for L in (0, 1)]
MAIN = gnd_main() if '--no-gnd-vias' not in sys.argv else None

gnd_added = 0; gnd_fail = []
if '--no-gnd-vias' not in sys.argv:
    for p in pads:
        if p['net'] not in SKIP or p['net'] not in nid or len(p['lays']) != 1 or not p['ref'] or id(p) in PRE_GND: continue
        if gnd_via(p): gnd_added += 1
        else: gnd_fail.append(f"{p['ref']}.{p['num']}")
    print(f"地孔：新增 {gnd_added} 个，打不下 {len(gnd_fail)} 个 {gnd_fail[:10]}")
# 布完再算一次主地，列出没连上主地的地焊盘（EDA 的 Connection Error 应该和这里对得上）
def find_iso(M2):
    out = []
    for p in pads:
        if p['net'] not in SKIP or not p['ref']: continue
        g_ = box(p['x']-p['w']/2, p['y']-p['h']/2, p['x']+p['w']/2, p['y']+p['h']/2)
        if not any(M2[L].intersects(g_) for L in p['lays']): out.append(p)
    return out
gnd_iso = []; gnd_wired = []
M2 = gnd_main() if MAIN is not None else None
if M2:
    iso = find_iso(M2)
    # 兜底：孤立的地焊盘拉一根细地线（可换层）到附近已经连上主地的地孔
    for p in iso:
        n = nid[p['net']]; w = P['sig_w']
        src = {L*N+j*NX+i for L in p['lays'] for j in range(int((p['y']-p['h']/2-y0)/G), int((p['y']+p['h']/2-y0)/G)+1)
               for i in range(int((p['x']-p['w']/2-x0)/G), int((p['x']+p['w']/2-x0)/G)+1)
               if 0 <= i < NX and 0 <= j < NY and in_pad((XS[i], YS[j]), p)} or {L*N+int((p['y']-y0)/G)*NX+int((p['x']-x0)/G) for L in p['lays']}
        dst = set()
        for o in objs:
            if o['k'] == 'via' and o['net'] == n and math.hypot(o['cx']-p['x'], o['cy']-p['y']) < 5 and M2[1].contains(Point(o['cx'], o['cy'])):
                c = int((o['cy']-y0)/G)*NX+int((o['cx']-x0)/G); dst |= {c, N+c}
        if not dst: print(f"  {p['ref']}.{p['num']} 附近没有连上主地的地孔"); continue
        ob = obstacles(n, w/2, w/2, False)
        bb_ = (max(0, int((p['x']-6-x0)/G)), max(0, int((p['y']-6-y0)/G)), min(NX-1, int((p['x']+6-x0)/G)), min(NY-1, int((p['y']+6-y0)/G)))
        path = astar(src, dst, ob, (0, 1), True, bb_)
        if not path: print(f"  {p['ref']}.{p['num']} 拉地线找不到路（{len(dst)//2} 个候选地孔）"); continue
        sg, vs = to_geom(path, n, w, [p])
        if drc(sg+vs, objs): print(f"  {p['ref']}.{p['num']} 拉地线间距不足"); continue
        objs.extend(sg+vs); gnd_wired.append(f"{p['ref']}.{p['num']}")
    if gnd_wired: M2 = gnd_main()
    gnd_iso = [f"{p['ref']}.{p['num']}" for p in find_iso(M2)]
    print(f"孤立地焊盘拉地线：{gnd_wired}；仍没连上主地：{gnd_iso}")
print(f"取第 {best[3]} 遍（布不通 {best[0]}）")

# ---------- 布不通诊断：别的铜和禁布区都当"能穿但很贵"，找穿过最少的那条路，列出它穿过了谁 ----------
def diagnose(n, a, b):
    w = width(nets[n]); hw = w/2
    lab = [np.full((NY, NX), -1, np.int32) for _ in range(2)]; LAB = []
    def mark(arr_or_mask, L, idx, sl=None):
        if sl is None: lab[L][arr_or_mask] = idx
        else: j0, j1, i0, i1, m = sl; lab[L][j0:j1, i0:i1][m] = idx
    for o in objs:
        if o['net'] == n: continue
        st = stamp(o, hw+CL+MG)
        if not st: continue
        if o['k'] == 'pad': LAB.append(('器件', o['pad']['ref'] or '?', f"{o['pad']['ref']}.{o['pad']['num']}"))
        else:
            pw = o['net'] >= 0 and ncls(nets[o['net']]) == 1
            LAB.append(('网络', nets[o['net']] if o['net'] >= 0 else '无网络', ('电源' if pw else '') + ('孔' if o['k'] == 'via' else '线')))
        for L in o['lays']: mark(None, L, len(LAB)-1, st)
    for nm, lays, g in keepouts:
        LAB.append(('禁布区', nm, nm)); m = shapely.contains_xy(g, XX, YY)
        for L in lays: mark(m, L, len(LAB)-1)
    hard = [(~INS).ravel().tobytes()] * 2
    _, _, corr, pax, _, _ = obstacles(n, hw, hw, False)
    src = next(c for p, c in padcells[n] if p is a); dst = next(c for p, c in padcells[n] if p is b)
    old = P['rip_cost']; P['rip_cost'] = 3.0
    try: path = astar(src, dst, (hard, (~INSV).ravel().tobytes(), corr, pax, [l.ravel().tolist() for l in lab]), (0, 1), True, (0, 0, NX-1, NY-1))
    finally: P['rip_cost'] = old
    if not path: return None
    hit = collections.Counter()
    for c in path:
        L, cc = divmod(c, N); k = lab[L].ravel()[cc]
        if k >= 0: hit[k] += 1
    by = collections.defaultdict(lambda: [0.0, set()])
    for k, cnt in hit.items():
        kind, who, what = LAB[k]; e = by[(kind, who)]; e[0] += cnt*G; e[1].add(what)
    return sorted(((kind, who, round(ln, 1), sorted(ws)) for (kind, who), (ln, ws) in by.items()), key=lambda t: -t[2])

DIAG = []
for n, nf in fails.items():
    for a, b, why in nf:
        d = diagnose(n, a, b)
        if d is None: DIAG.append((nets[n], a, b, '连软路线都找不到（多半在板外）', [])); continue
        comps = [f"{who}（{','.join(ws[:4])}）" for kind, who, _, ws in d if kind == '器件']
        lines = [f"{who} 的{'/'.join(ws)}" for kind, who, _, ws in d if kind == '网络']
        keeps = [who for kind, who, _, _ in d if kind == '禁布区']
        if comps: hint = f"挡路的是器件焊盘 → 回第 1 层挪 {', '.join(c.split('（')[0] for c in comps[:3])} 或改出线方向"
        elif keeps: hint = "挡路的是禁布区 → 确认禁布区是否必要，或绕开"
        elif any('电源' in l for l in lines): hint = "挡路的是先布的电源线/孔 → 调整电源走向给它留通道"
        elif not lines: hint = "软路线什么都没穿过：卡在出线规则（走廊、换层落点）上，不是布局问题，要查生成器"
        else: hint = "只被别的信号线挡住 → 换布线顺序或拆线重布可能就通"
        DIAG.append((nets[n], a, b, hint, comps + lines + keeps))
        print(f"  诊断 {nets[n]} {a['ref']}.{a['num']}→{b['ref']}.{b['num']}：{'；'.join((comps+lines+keeps)[:6])} → {hint}")

# ---------- 结果 ----------
NEW = [o for o in objs if o['k'] != 'pad' and not o.get('old')]
SEG = [o for o in NEW if o['k'] == 'seg']; VIA = [o for o in NEW if o['k'] == 'via']
SVIA = [o for o in VIA if nets[o['net']] not in SKIP]   # 不含地孔
final_bad = drc(NEW, objs)
def dir_share(segs):
    c = collections.Counter()
    for o in segs:
        (ax, ay), (bx, by) = o['a'], o['b']; ln = math.dist(o['a'], o['b'])
        c['横' if abs(by-ay) < 1e-6 else '竖' if abs(bx-ax) < 1e-6 else '斜'] += ln
    t = sum(c.values()) or 1
    return {k: round(v/t, 2) for k, v in c.items()}
lens = [sum(math.dist(o['a'], o['b']) for o in SEG if o['lays'][0] == L) for L in (0, 1)]
vpn = collections.Counter(nets[o['net']] for o in VIA)
sig_vmax = max([v for k, v in vpn.items() if ncls(k) == 2 and k not in SKIP] or [0])
nconn = sum(len(padcells[n])-1 for n in todo)
res = dict(tier=TIER, grid=G, rules=P, nets=len(todo), conns=nconn,
           fails=[f"{nets[n]}: {a['ref']}.{a['num']} → {b['ref']}.{b['num']} {why}" for n, nf in fails.items() for a, b, why in nf],
           drc=[f"{desc(a)} ↔ {desc(b)} {d:.3f} mm" for a, b, d in final_bad],
           len_top=round(lens[0]), len_bot=round(lens[1]), bot_share=round(lens[1]/max(1e-9, sum(lens)), 2),
           vias=len(SVIA), gnd_vias=len(VIA)-len(SVIA), sig_vias_max=sig_vmax, vias_per_net=dict(vpn.most_common()),
           dir_top=dir_share([o for o in SEG if o['lays'][0] == 0]), dir_bot=dir_share([o for o in SEG if o['lays'][0] == 1]),
           keepouts=[k for k, _, _ in keepouts], seconds=round(time.time()-t0),
           segments=[[o['lays'][0]+1, nets[o['net']], *[round(v/M, 3) for v in (*o['a'], *o['b'])], round(o['hw']*2/M, 3)] for o in SEG],
           via_list=[[nets[o['net']], round(o['cx']/M, 3), round(o['cy']/M, 3), round(P['via_d']/M, 3), round(P['via_h']/M, 3)] for o in VIA])
# 提示：要人看的地方（和第 1 层同一套等级）
notes = []
for net_, a_, b_, hint_, who_ in DIAG:
    notes.append(('P0', '布不通', f"{net_}: {a_['ref']}.{a_['num']} → {b_['ref']}.{b_['num']}；挡路：{'、'.join(who_[:6]) or '—'}；{hint_}"))
res['diagnose'] = [dict(net=net_, a=f"{a_['ref']}.{a_['num']}", b=f"{b_['ref']}.{b_['num']}", blockers=who_, hint=hint_) for net_, a_, b_, hint_, who_ in DIAG]
VMAX = 3 if TIER == 'low' else 5    # 低密度档：第三批 27 块好板，信号网每网最多 3 个孔
for k, v in vpn.items():
    if ncls(k) == 2 and k not in SKIP and v > VMAX: notes.append(('P1', '打孔多', f"{k} 打了 {v} 个孔（{TIER} 档好板子信号网每网最多 {VMAX} 个），多半是布局把它圈住了（R1-4）"))
    if ncls(k) == 0 and v: notes.append(('P1', '差分换层', f"{k} 单层布不通，换了 {v} 次层"))
    if k in SWNETS and v: notes.append(('P1', '开关节点换层', f"{k} 是开关电源的开关节点，单层布不通，打了 {v} 个孔（好板 22 个里 19 个不打孔）"))
for k in sorted(SWNETS):     # 开关节点要短：比焊盘间最短连线长出很多，多半是被别的线挡住绕了远路
    if k not in nid: continue
    tl = sum(math.dist(o['a'], o['b']) for o in objs if o['k'] == 'seg' and o['net'] == nid[k]); ml = mstlen(nid[k])
    if tl > 2*ml+3: notes.append(('P1', '开关节点绕远', f"{k} 是开关节点，布了 {tl:.1f} mm（焊盘间直连约 {ml:.1f} mm），回路面积大、干扰大，检查是谁挡了路"))
for f in res['drc']: notes.append(('P0', '间距', f))
for f in gnd_fail:
    if f not in gnd_iso: notes.append(('P2', '地孔', f"{f} 附近打不下地孔，按铺铜估算已连上主地"))
for f in gnd_iso: notes.append(('P0', '地孤岛', f"{f} 没连上主地（被线围住，附近也打不下能连到主地的地孔）"))
res['gnd_isolated'] = gnd_iso
notes.sort(key=lambda t: t[0]); res['notes'] = notes
# 和板上原有走线比（复现考试）
if r['lines']:
    rl = [sum(math.hypot(l[4]-l[2], l[5]-l[3])*M for l in r['lines'] if l[0] == L) for L in (1, 2)]
    sv = sum(1 for v in r['vias'] if (v[0] or '') not in SKIP)
    res['real'] = dict(len_top=round(rl[0]), len_bot=round(rl[1]), bot_share=round(rl[1]/max(1e-9, sum(rl)), 2), sig_vias=sv)
json.dump(res, open(OUT+'.json', 'w'), ensure_ascii=False, indent=1)
with open(OUT+'-报告.md', 'w') as fp:
    fp.write(f"# 布线生成报告（{TIER} 档）\n\n")
    fp.write(f"- 网络 {len(todo)}，连接 {nconn}，布通 {nconn-len(res['fails'])}（{(nconn-len(res['fails']))/max(1, nconn):.0%}），本地间距问题 {len(res['drc'])}\n")
    fp.write(f"- 线长 顶 {lens[0]:.0f} / 底 {lens[1]:.0f} mm（底层 {res['bot_share']:.0%}），过孔 {len(SVIA)}（不含地），地孔 {len(VIA)-len(SVIA)}\n")
    fp.write(f"- 方向：顶层 {res['dir_top']}，底层 {res['dir_bot']}\n")
    if 'real' in res: fp.write(f"- 原板实际：线长 顶 {res['real']['len_top']} / 底 {res['real']['len_bot']} mm（底层 {res['real']['bot_share']:.0%}），非地过孔 {res['real']['sig_vias']}\n")
    fp.write("\n| 等级 | 类型 | 内容 |\n|---|---|---|\n")
    for lv, k, m in notes: fp.write(f"| {lv} | {k} | {m} |\n")
    if not notes: fp.write("| OK | — | 全部布通，没有要人看的地方 |\n")
print(f"\n== 布线结果（{TIER} 档，网格 {G} mm，{time.time()-t0:.0f}s）==")
print(f"网络 {len(todo)}，连接 {nconn}，布不通 {len(res['fails'])}，本地间距问题 {len(res['drc'])}")
print(f"线长 顶 {lens[0]:.0f} / 底 {lens[1]:.0f} mm（底层 {res['bot_share']:.0%}），过孔 {len(SVIA)}（另有地孔 {len(VIA)-len(SVIA)}），信号网最多 {sig_vmax} 孔")
print(f"方向：顶层 {res['dir_top']}，底层 {res['dir_bot']}")
for f in res['fails'][:20]: print('  布不通:', f)
for f in res['drc'][:20]: print('  间距:', f)
for lv, k, m in notes:
    if k == '打孔多' or k == '差分换层': print(f'  {lv} {k}: {m}')
if 'real' in res: print(f"原板实际：线长 顶 {res['real']['len_top']} / 底 {res['real']['len_bot']} mm（底层 {res['real']['bot_share']:.0%}），非地过孔 {res['real']['sig_vias']}")

# ---------- 出图 ----------
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, Circle
fig, ax = plt.subplots(figsize=(13, 13*(by1-by0)/(bx1-bx0))); ax.set_facecolor('#111')
for gg in getattr(outline, 'geoms', [outline]):
    xs, ys = gg.exterior.xy; ax.plot(xs, ys, color='gold', lw=.8)
for nm, lays, gg in keepouts:
    xs, ys = gg.exterior.xy; ax.fill(xs, ys, color='#0f0' if lays == (0, 1) else '#09f', alpha=.12)
for p in pads:
    ax.add_patch(Rectangle((p['x']-p['w']/2, p['y']-p['h']/2), p['w'], p['h'], fc='#999' if 0 in p['lays'] else '#557', ec='none', alpha=.7))
for o in sorted(SEG, key=lambda o: -o['lays'][0]):
    ax.plot([o['a'][0], o['b'][0]], [o['a'][1], o['b'][1]], color=('#e33', '#39f')[o['lays'][0]], lw=max(.6, o['hw']*2*5), alpha=.85, solid_capstyle='round')
for o in VIA: ax.add_patch(Circle((o['cx'], o['cy']), RV, fc='#fd0', ec='none'))
for n, nf in fails.items():
    for a, b, _ in nf: ax.plot([a['x'], b['x']], [a['y'], b['y']], color='magenta', lw=1.5, ls='--')
for o in REJ:
    if o['k'] == 'seg': ax.plot([o['a'][0], o['b'][0]], [o['a'][1], o['b'][1]], color='#f0f', lw=max(.6, o['hw']*2*5), alpha=.6)
for a, b, d in final_bad:
    g_ = shp(a); ax.plot(g_.centroid.x, g_.centroid.y, 'wx', ms=10)
ax.set_aspect('equal')
if opt.get('zoom'):
    z = [float(v) for v in opt['zoom'].split(',')]; ax.set_xlim(z[0], z[2]); ax.set_ylim(z[1], z[3])
ax.set_title(f"布线生成 {TIER} 档：红=顶层 蓝=底层 黄=过孔 紫虚线=布不通 白×=间距问题  底层 {res['bot_share']:.0%} 过孔 {len(VIA)}", color='w', fontname='PingFang SC')
plt.savefig(OUT+'.png', dpi=120, bbox_inches='tight', facecolor='#111')

# ---------- 写入 EDA（第 2e 条：本地检查不过就不写，判断在这里，不靠命令拼接） ----------
js = ["const want=%s;" % json.dumps(r['doc'].get('uuid')),
      "const cur=await eda.dmt_SelectControl.getCurrentDocumentInfo();",
      "if(!cur||cur.uuid!==want) return {ok:false,why:'当前打开的不是导出时那块 PCB',cur:cur&&cur.uuid};",
      "const nLines=(await eda.pcb_PrimitiveLine.getAll()).length, nVias=(await eda.pcb_PrimitiveVia.getAll()).length;",
      "if(nLines!==%d||nVias!==%d) return {ok:false,why:'板上的线/孔和导出时不一致，先重新导出',nLines,nVias};" % (len(r['lines']), len(r['vias'])),
      "const S=%s, V=%s; let ns=0, nv=0;" % (json.dumps(res['segments']), json.dumps(res['via_list'])),
      "// 先打孔再画线：后放的过孔不会把已有的线连进来（2026-12-04 实测，飞线长度 0 却连不上）",
      "for(const v of V){ if(await eda.pcb_PrimitiveVia.create(v[0],v[1],v[2],v[4],v[3])) nv++; }",
      "for(const s of S){ if(await eda.pcb_PrimitiveLine.create(s[1],s[0],s[2],s[3],s[4],s[5],s[6],false)) ns++; }",
      "return {ok:true,lines:ns,vias:nv};"]
open(OUT+'-写入.js', 'w').write('\n'.join(js))
if '--write' in sys.argv:
    if res['drc']: sys.exit(f"本地间距检查有 {len(res['drc'])} 处问题，不写入 EDA")
    if r['lines'] and '--keep' not in sys.argv: sys.exit("板上已有走线，但这次没加 --keep（没把它们当障碍），不写入 EDA")
    out = subprocess.run(['zsh', str(pathlib.Path(__file__).parent/'eda.sh'), OUT+'-写入.js'], capture_output=True, text=True).stdout
    print('写入 EDA：', out.strip())
