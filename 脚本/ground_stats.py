# 好板地平面统计（学地和分区用）：两层各铺了多少地、地孔密度、地有没有分开、分开的地怎么连。
# usage: ground_stats.py a.json b.json ... [--json=out.json]
import json, sys, math, re, collections, pathlib
ARGV = sys.argv[:]; sys.argv = sys.argv[:1]
from shapely.geometry import Polygon
from shapely.ops import unary_union
exec(open(pathlib.Path(__file__).with_name('layout_stats.py')).read().split("# 器件分类")[0])                                   # seg_poly、outline_of
src = open(pathlib.Path(__file__).with_name('diff_stats.py')).read()
exec(src[src.index('def plane_of'):src.index('def analyse')])                                                                   # plane_of
argv = [a for a in ARGV[1:] if not a.startswith('--')]
opt = dict((a[2:].split('=', 1) + [''])[:2] for a in ARGV[1:] if a.startswith('--'))
M = 0.0254

def analyse(f):
    r = json.load(open(f))['result']
    ol = outline_of(r)
    if ol is None: return None
    cid = {c['id']: c for c in r['comps']}
    pour_nets = {p[1] for p in r['pours'] if p[1]}
    gnds = sorted({p[2] for p in r['pads'] if p[2] and re.search(r'GND|^VSS', p[2].upper())} | {n for n in pour_nets if re.search(r'GND|^BAT-$|VSS', n.upper())})   # 循迹小车的地叫 BAT-
    has_layer = bool(r.get('poured')) and all(q.get('Layer') is not None for q in r['poured'])
    cov = {}
    for L in (1, 2):
        g = plane_of(r, L) if has_layer else None
        cov[L] = round(g.intersection(ol).area/ol.area, 2) if g is not None else None
    area = ol.area/100
    gv = sum(1 for v in r['vias'] if v[0] in gnds)
    # 分开的地：哪些器件同时接两种地（0 Ω、磁珠、网络短接）
    links = []
    if len(gnds) > 1:
        for c in r['comps']:
            ns = {p[2] for p in r['pads'] if p[0] == c['id']}
            if len(ns & set(gnds)) >= 2: links.append(f"{c['ref']}({(c.get('fp') or '')[:14]},{c.get('val') or ''})")
    return dict(board=pathlib.Path(f).stem, area=round(area, 1), gnds=gnds, top=cov[1], bot=cov[2], gvia=round(gv/area, 2), links=links)

res = [a for a in map(analyse, argv) if a]
print('| 板 | 面积 cm² | 地网络 | 顶层铺地 | 底层铺地 | 地孔 /cm² | 分开的地怎么连 |')
print('|---|---|---|---|---|---|---|')
f_ = lambda x: '无数据' if x is None else f'{x:.0%}'
for a in res:
    print(f"| {a['board']} | {a['area']} | {','.join(a['gnds'])} | {f_(a['top'])} | {f_(a['bot'])} | {a['gvia']} | {'；'.join(a['links']) if a['links'] else ('—' if len(a['gnds']) < 2 else '没有器件连（可能在别处/直接同网）')} |")
if opt.get('json'): json.dump(res, open(opt['json'], 'w'), ensure_ascii=False, indent=1)
