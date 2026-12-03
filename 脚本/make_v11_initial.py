# 还原 V1.1 初版布局：把定稿板上的器件挪回 G3 阶段（布局网页 project.json）的位置和角度，去掉走线和过孔。
# usage: make_v11_initial.py 定稿.json project.json 位号重编对照.json 输出.json
import json, sys, math
M = 0.0254
src, proj, ren, out = sys.argv[1:5]
d = json.load(open(src)); r = d['result']
pj = json.load(open(proj)); old2new = json.load(open(ren))
init = {}
for p in pj['parts'] + pj.get('satellites', []):
    pl = p.get('placed')
    if pl: init[old2new.get(p['ref'], p['ref'])] = (pl['x'], pl['y'], pl.get('rot', 0) or 0)
moved = []
byid = {c['id']: c for c in r['comps']}
for c in r['comps']:
    if c['ref'] not in init: continue
    nx, ny, nrot = init[c['ref']]; nx, ny = nx/M, ny/M
    ox, oy = c['x'], c['y']; dr = (nrot - (c['rot'] or 0)) % 360
    if abs(nx-ox) < 1 and abs(ny-oy) < 1 and round(dr) % 360 == 0: continue
    a = math.radians(dr); ca, sa = math.cos(a), math.sin(a)
    def tf(x, y): return nx + (x-ox)*ca - (y-oy)*sa, ny + (x-ox)*sa + (y-oy)*ca
    for p in r['pads']:
        if p[0] == c['id']:
            p[4], p[5] = tf(p[4], p[5]); p[6] = ((p[6] or 0) + dr) % 360
    if c.get('bbox'):
        xs, ys = zip(*[tf(x, y) for x in c['bbox'][0::2] for y in c['bbox'][1::2]])
        c['bbox'] = [min(xs), min(ys), max(xs), max(ys)]
    moved.append(f"{c['ref']} ({ox*M:.1f},{oy*M:.1f})→({nx*M:.1f},{ny*M:.1f}) 转{round(dr)}°")
    c['x'], c['y'], c['rot'] = nx, ny, nrot
# 没有父器件的重复焊盘（getAll 那份）按坐标对不上了，直接去掉；走线、过孔清空
r['pads'] = [p for p in r['pads'] if p[0] in byid or p[0] == '' and p[2] == 'GND' and str(p[1]).startswith('H')]
r['lines'], r['vias'], r['arcs'] = [], [], []
json.dump(d, open(out, 'w'), ensure_ascii=False)
print(f"挪回初版位置 {len(moved)} 个器件：")
for m in moved: print("  ", m)
