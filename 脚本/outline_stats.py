# 好板板框统计（学板框、开孔、丝印用）：异形程度、板框线段/圆弧数、板内挖空、开槽、安装孔、丝印图形；铜到板边最近距离。
# usage: outline_stats.py a.json b.json ... [--json=out.json]
import json, sys, math, re, collections, pathlib
from shapely.geometry import Polygon, LineString, Point, box
from shapely.ops import polygonize, unary_union
ARGV = sys.argv[:]; sys.argv = sys.argv[:1]
exec(open(pathlib.Path(__file__).with_name('layout_stats.py')).read().split("# 器件分类")[0])   # seg_poly、outline_of
argv = [a for a in ARGV[1:] if not a.startswith('--')]
opt = dict((a[2:].split('=', 1) + [''])[:2] for a in ARGV[1:] if a.startswith('--'))
M = 0.0254

def analyse(f):
    r = json.load(open(f))['result']
    ol = outline_of(r)
    if ol is None or ol.area < 1: return None
    raw = [p[2]['polygon'] if isinstance(p[2], dict) else p[2] for p in r['polys'] if p[0] == 11]
    narc = sum(sum(1 for t in g if t in ('ARC', 'CARC')) for g in raw) + sum(1 for g in raw if g and g[0] == 'CIRCLE')
    nseg = sum(sum(1 for t in g if isinstance(t, (int, float)))//2 for g in raw)
    # 板内挖空：板框层里，完全落在外轮廓里面的闭合图形
    inner = []
    for g in raw:
        pts = seg_poly(g)
        if len(pts) >= 3:
            pg = Polygon(pts).buffer(0)
            if pg.area > 0.5 and pg.area < 0.9*ol.area and ol.buffer(0.01).contains(pg): inner.append(pg.area)
    x0, y0, x1, y1 = ol.bounds
    fill = ol.area/((x1-x0)*(y1-y0))
    # 铜到板边：走线边缘、贴片焊盘边缘到板框外轮廓的最近距离
    edge = ol.exterior
    dl = [edge.distance(LineString([(l[2]*M, l[3]*M), (l[4]*M, l[5]*M)])) - l[6]*M/2 for l in r['lines'] if l[0] in (1, 2) and (l[2], l[3]) != (l[4], l[5])]
    cid = {c['id']: c for c in r['comps']}
    nh = sum(1 for p in r['pads'] if isinstance(p[8], list) and len(p[8]) > 1 and isinstance(p[8][1], (int, float)) and p[8][1]*M >= 1.9 and not (p[2] or '').strip())
    silk = collections.Counter(p[0] for p in r['polys'] if p[0] in (3, 4))
    return dict(board=pathlib.Path(f).stem, area=round(ol.area/100, 1), fill=round(fill, 2), seg=nseg, arc=narc, inner=len(inner),
                slots=len(r.get('slots') or []), holes=nh, silk_top=silk[3], silk_bot=silk[4],
                comps=len(r['comps']), lines=len(r['lines']), trk_edge=round(min(dl), 2) if dl else None)

res = [a for a in map(analyse, argv) if a]
print('| 板 | 面积 cm² | 占外接矩形 | 板框直线/圆弧段 | 板内挖空 | 开槽 | 无网络大孔 | 丝印图形 顶/底 | 器件 | 走线离板边最近 mm |')
print('|---|---|---|---|---|---|---|---|---|---|')
for a in res:
    print(f"| {a['board']} | {a['area']} | {a['fill']:.0%} | {a['seg']}/{a['arc']} | {a['inner']} | {a['slots']} | {a['holes']} | {a['silk_top']}/{a['silk_bot']} | {a['comps']} | {a['trk_edge']} |")
if opt.get('json'): json.dump(res, open(opt['json'], 'w'), ensure_ascii=False, indent=1)
