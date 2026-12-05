# 好板布局统计（学布局用）：板边器件、伸出板外、安装孔、模组天线朝向、器件朝向。
# usage: layout_stats.py a.json b.json ... [--json=out.json] [--detail]
import json, sys, math, re, collections, pathlib
from shapely.geometry import Polygon, LineString, MultiPoint, box, Point
from shapely.ops import polygonize, unary_union
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict((a[2:].split('=', 1) + [''])[:2] for a in sys.argv[1:] if a.startswith('--'))

def seg_poly(pg):   # 同 tier_stats.seg_poly（含旋转矩形）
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
                x, y, w, h = [v*M for v in pg[i+1:i+5]]
                a_ = math.radians(pg[i+5] if len(pg) > i+5 and isinstance(pg[i+5], (int, float)) else 0)
                pts += [(x+u*math.cos(a_)-v*math.sin(a_), y+u*math.sin(a_)+v*math.cos(a_)) for u, v in ((0, 0), (w, 0), (w, -h), (0, -h))]; i += 7; continue
            i += 1; continue
        if i+1 < len(pg): pts.append((pg[i]*M, pg[i+1]*M))
        i += 2
    return pts

def outline_of(r):
    segs, closed = [], []
    for p in r['polys']:
        if p[0] != 11: continue
        raw = p[2]['polygon'] if isinstance(p[2], dict) else p[2]
        pts = [(round(x/0.05)*0.05, round(y/0.05)*0.05) for x, y in seg_poly(raw)]
        if raw and raw[0] in ('R', 'CIRCLE') and len(pts) >= 3: closed.append(Polygon(pts).buffer(0)); continue
        segs += [LineString([a, b]) for a, b in zip(pts, pts[1:]) if a != b]
    polys_ = closed + (list(polygonize(unary_union(segs))) if segs else [])
    ol = max(polys_, key=lambda g: g.area) if polys_ else None
    pxs = [p[4]*M for p in r['pads']]; pys = [p[5]*M for p in r['pads']]
    padbox = (max(pxs)-min(pxs))*(max(pys)-min(pys)) if pxs else 0
    if ol is None or ol.area < 0.5*padbox:      # 拼不成闭合板框，退回板框点的凸包（同 tier_stats）
        allp = [c for g in segs for c in g.coords] + [c for g in closed for c in g.exterior.coords]
        ol = MultiPoint(allp).convex_hull if allp else None
    return ol

# 器件分类（按封装名和位号，先匹配先得）
KIND = [
    ('安装孔', r'^(SCREW|MH|MOUNT|HOLE)|^M[23](\.5)?$|螺丝|MOUNT|HOLE'),
    ('立式USB', r'USB.*(AF180|立式|VERT)'),   # 开口朝上的立式口，不靠板边（拓展坞 KH-AF180）
    ('USB', r'USB|TYPE-?C'),
    ('侧拨开关', r'拨动开关|SK-?\d|SS-?12|SS12|TSX|SW-SMD_SK|MSK|SW-TH_SW-18010|SW-TH_3P|侧'),
    ('电池座', r'^BT\d|BAT-|14500|18650|电池'),
    ('线对板连接器', r'CONN|HX|SM0\d|PH2|ZH1|GH1|HC-?1\.25|XH2'),
    ('按键', r'KEY|SW-TH_4P|SW-SMD_4P|SW-SMD_L|TS-'),
    ('喇叭/麦克风', r'SPK|MIC|BUZ|INMP|MAX98357|功放'),
    ('模组', r'WIRELM|WIFIM|ESP32|ESP-12|DIP-40|M18|泰山派|模块|MODULE|BLE|BT-'),
    ('屏幕', r'LCD|OLED|ILI9|TFT'),
    ('排针', r'HDR|HEADER|PIN'),
]
def kind(c):
    s = f"{c['ref']} {c.get('fp') or ''} {c.get('val') or ''}"
    for k, pat in KIND:
        if re.search(pat, s, re.I): return k
    return None

def analyse(f):
    r = json.load(open(f))['result']
    ol = outline_of(r)
    if ol is None: return None
    edge = ol.exterior
    cid = {c['id']: c for c in r['comps']}
    pads = collections.defaultdict(list)
    for p in r['pads']:
        if p[0] in cid: pads[p[0]].append(p)
    out = dict(board=pathlib.Path(f).stem, area=round(ol.area/100, 1), n=len(r['comps']), edge=[], holes=[], modules=[], rot=collections.Counter())
    bx0, by0, bx1, by1 = ol.bounds
    seen_h = set()
    for c in r['comps']:
        rot = round((c.get('rot') or 0) % 360)
        out['rot']['正交' if rot % 90 == 0 else '45°' if rot % 45 == 0 else '其他'] += 1
        k = kind(c)
        if not c.get('bbox'): continue
        b = box(*[v*M for v in c['bbox']])
        outside = b.difference(ol).area
        dist = round(b.exterior.distance(edge), 2) if outside < 1e-3 else 0.0
        # 伸出板外多少：外框超出板框外接矩形的最大距离
        prot = round(max(bx0-b.bounds[0], by0-b.bounds[1], b.bounds[2]-bx1, b.bounds[3]-by1, 0), 2) if outside > 1e-3 else 0.0
        side = min((('左', b.bounds[0]-bx0), ('下', b.bounds[1]-by0), ('右', bx1-b.bounds[2]), ('上', by1-b.bounds[3])), key=lambda t: t[1])[0]
        ps = pads[c['id']]
        hole = [p for p in ps if p[8]]
        if k == '安装孔' or (len(ps) == 1 and hole and not (ps[0][2] or '') .strip() and k is None):
            cx, cy = (ps[0][4]*M, ps[0][5]*M) if ps else (c['x']*M, c['y']*M)
            hd = None
            if hole:
                h = hole[0][8]
                if isinstance(h, list) and len(h) > 1 and isinstance(h[1], (int, float)): hd = round(h[1]*M, 2)
            corner = min(math.hypot(cx-x, cy-y) for x, y in ol.exterior.coords)
            seen_h.add((round(cx, 1), round(cy, 1)))
            out['holes'].append(dict(ref=c['ref'], hole=hd, edge=round(Point(cx, cy).distance(edge), 2), corner=round(corner, 1), net=(ps[0][2] if ps else '') or ''))
            continue
        if k == '模组' and ps and re.match(r'(U|M)\d', c['ref']):   # 位号 C/L 的滤波器名字里也可能带 BLE 之类
            # 天线侧 = 外框里离焊盘最远的一边（ESP32/ESP-12 天线那头没有焊盘）
            px0 = min(p[4] for p in ps)*M; px1 = max(p[4] for p in ps)*M; py0 = min(p[5] for p in ps)*M; py1 = max(p[5] for p in ps)*M
            gaps = dict(左=px0-b.bounds[0], 下=py0-b.bounds[1], 右=b.bounds[2]-px1, 上=b.bounds[3]-py1)
            ant = max(gaps, key=gaps.get) if max(gaps.values()) > 3 else None
            ant_edge = None
            if ant:
                bb = dict(左=b.bounds[0]-bx0, 下=b.bounds[1]-by0, 右=bx1-b.bounds[2], 上=by1-b.bounds[3])[ant]
                ant_edge = round(bb, 1)
            out['modules'].append(dict(ref=c['ref'], fp=(c.get('fp') or '')[:24], ant=ant, ant_to_edge=ant_edge, edge=dist, prot=prot))
        if k in ('USB', '侧拨开关', '电池座', '线对板连接器', '按键', '屏幕', '排针', '喇叭/麦克风'):
            out['edge'].append(dict(ref=c['ref'], kind=k, dist=dist, prot=prot, side=side, layer=c.get('layer')))
    # 不挂器件的单独焊盘：孔径 ≥ 1.9 mm 的当安装孔（V1.1 的 H1–H4 就是这样放的）
    seen = seen_h
    for p in r['pads']:
        if p[0] in cid or not (isinstance(p[8], list) and len(p[8]) > 1 and isinstance(p[8][1], (int, float)) and p[8][1]*M >= 1.9): continue
        cx, cy = p[4]*M, p[5]*M
        if (round(cx, 1), round(cy, 1)) in seen: continue
        seen.add((round(cx, 1), round(cy, 1)))
        corner = min(math.hypot(cx-x, cy-y) for x, y in ol.exterior.coords)
        out['holes'].append(dict(ref=p[1], hole=round(p[8][1]*M, 2), edge=round(Point(cx, cy).distance(edge), 2), corner=round(corner, 1), net=p[2] or ''))
    return out

res = [a for a in map(analyse, argv) if a]
# 汇总：每类板边器件离板边的距离
agg = collections.defaultdict(list)
for a in res:
    for e in a['edge']: agg[e['kind']].append((e['dist'] if not e['prot'] else -e['prot'], a['board'], e['ref']))
print('## 板边器件：外框离板边距离（负数 = 伸出板外多少 mm）')
print('| 类别 | 个数 | 伸出板外 | 贴边 ≤1 mm | 1–3 mm | >3 mm | 中位 |')
print('|---|---|---|---|---|---|---|')
for k, v in sorted(agg.items(), key=lambda t: -len(t[1])):
    ds = sorted(x[0] for x in v); med = ds[len(ds)//2]
    print(f"| {k} | {len(v)} | {sum(d < 0 for d in ds)} | {sum(0 <= d <= 1 for d in ds)} | {sum(1 < d <= 3 for d in ds)} | {sum(d > 3 for d in ds)} | {med} |")
print('\n## 安装孔')
print('| 板 | 面积 cm² | 孔数 | 孔径 mm | 孔心离板边 mm | 离最近板角 mm | 网络 |')
print('|---|---|---|---|---|---|---|')
for a in res:
    h = a['holes']
    if not h: print(f"| {a['board']} | {a['area']} | 0 | - | - | - | - |"); continue
    hs = sorted({x['hole'] for x in h if x['hole']})
    print(f"| {a['board']} | {a['area']} | {len(h)} | {','.join(map(str, hs)) or '?'} | {min(x['edge'] for x in h)}–{max(x['edge'] for x in h)} | {min(x['corner'] for x in h)}–{max(x['corner'] for x in h)} | {','.join(sorted({x['net'] or '无' for x in h}))} |")
print('\n## 模组与天线')
print('| 板 | 模组 | 封装 | 天线朝向 | 天线端离板边 mm（负 = 伸出） |')
print('|---|---|---|---|---|')
for a in res:
    for m in a['modules']: print(f"| {a['board']} | {m['ref']} | {m['fp']} | {m['ant'] or '看不出'} | {m['ant_to_edge']} |")
print('\n## 器件朝向')
for a in res: print(f"- {a['board']}：" + '，'.join(f'{k} {v}' for k, v in a['rot'].items()))
if '--detail' in sys.argv:
    for a in res:
        print(f"\n### {a['board']}")
        for e in a['edge']: print(f"  {e['ref']:10s} {e['kind']:8s} 离边 {e['dist']:5} 伸出 {e['prot']:5} {e['side']}")
if opt.get('json'): json.dump(res, open(opt['json'], 'w'), ensure_ascii=False, indent=1, default=dict)
