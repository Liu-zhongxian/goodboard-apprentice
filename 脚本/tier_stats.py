# 密度档位统计（R0-6）：多块板放一张表。usage: tier_stats.py a.json b.json ...
import json, sys, math, collections, pathlib
from shapely.geometry import Polygon, LineString, MultiPoint
from shapely.ops import polygonize
from shapely.ops import unary_union
M = 0.0254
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
rows = []
for f in sys.argv[1:]:
    r = json.load(open(f))['result']
    # 板面积：板框线段拼成多边形（圆弧按弦近似）；拼不成就用板框点的凸包。再和铺铜外形取交（铺铜框常画得比板大）
    segs, closed = [], []
    for p in r['polys']:
        if p[0] != 11: continue
        raw = p[2]['polygon'] if isinstance(p[2], dict) else p[2]
        pts = [(round(x/0.05)*0.05, round(y/0.05)*0.05) for x, y in seg_poly(raw)]   # 吸附到 0.05 mm，圆弧弦端点才能接上
        if raw and raw[0] in ('R', 'CIRCLE') and len(pts) >= 3: closed.append(Polygon(pts).buffer(0)); continue
        segs += [LineString([a, b]) for a, b in zip(pts, pts[1:]) if a != b]
    polys_ = closed + (list(polygonize(unary_union(segs))) if segs else [])
    outline = max(polys_, key=lambda g: g.area) if polys_ else None
    pxs = [p[4]*M for p in r['pads']]; pys = [p[5]*M for p in r['pads']]
    padbox = (max(pxs)-min(pxs))*(max(pys)-min(pys)) if pxs else 0
    if outline is None or outline.area < 0.5*padbox:      # 拼不成闭合板框，退回板框点的凸包
        allp = [c for g in segs for c in g.coords] + [c for g in closed for c in g.exterior.coords]
        outline = MultiPoint(allp).convex_hull if allp else None
    pg = [Polygon(q).buffer(0) for q in (seg_poly(p[2]['polygon'] if isinstance(p[2], dict) else p[2]) for p in r['pours']) if len(q) >= 3]
    pour = unary_union([g for g in pg if g.area > 1]) if pg else None
    shape = outline.intersection(pour) if outline is not None and pour is not None and outline.intersection(pour).area > 1 else (outline or pour)
    area = shape.area / 100 if shape is not None else 0   # cm²
    cid = {c['id'] for c in r['comps']}
    pads = {(round(p[4]), round(p[5]), p[3]) for p in r['pads'] if p[0] in cid}
    side = collections.Counter(c['layer'] for c in r['comps'])
    L = [(l[0], l[1] or '', math.hypot(l[4]-l[2], l[5]-l[3])*M, round(l[6]*M, 3)) for l in r['lines']]
    tot = collections.Counter()
    for l in L: tot[l[0]] += l[2]
    sig = [l for l in L if l[3] < 0.3]
    wd = collections.Counter()
    for l in sig: wd[l[3]] += l[2]
    gv = sum(1 for v in r['vias'] if 'GND' in (v[0] or '').upper())
    sv = len(r['vias']) - gv
    bot_cnt = side.get(2, 0)
    rows.append(dict(板=pathlib.Path(f).stem, 层=len(r['layers']), 面积cm2=round(area, 1), 器件=len(r['comps']),
                     底面器件=f"{bot_cnt}（{bot_cnt/max(1,len(r['comps'])):.0%}）", 焊盘密度=round(len(pads)/max(area, .1), 1),
                     底层走线=f"{tot[2]/max(1,tot[1]+tot[2]):.0%}", 信号过孔每cm2=round(sv/max(area, .1), 2), 地过孔每cm2=round(gv/max(area, .1), 2),
                     主线宽=max(wd, key=wd.get) if wd else '-', 最粗线=max((l[3] for l in L), default=0)))
keys = list(rows[0])
print('| ' + ' | '.join(keys) + ' |'); print('|' + '---|'*len(keys))
for r_ in sorted(rows, key=lambda x: x['焊盘密度']): print('| ' + ' | '.join(str(r_[k]) for k in keys) + ' |')
