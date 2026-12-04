# 在导出数据上挪器件（不动 EDA），用来先试布局改动再决定要不要真改。
# usage: move_layout.py data.json out.json "REF:dx,dy[;REF:dx,dy...]"   （单位 mm，dx 向右、dy 向上）
#        额外检查：挪完后器件外框和别的器件、板框有没有压上，压上就报错退出（返回码 2）
import json, sys
from shapely.geometry import box

M = 0.0254
src, dst, spec = sys.argv[1], sys.argv[2], sys.argv[3]
raw = json.load(open(src)); r = raw.get('result', raw)
def overlaps(r, refs):
    out = set()
    for ref in refs:
        c = next((c for c in r['comps'] if c['ref'] == ref), None)
        if not c: sys.exit(f'找不到器件 {ref}')
        if not c.get('bbox'): continue
        a = box(*[v*M for v in c['bbox']]).buffer(-0.05)
        for o in r['comps']:
            if o is c or not o.get('bbox') or o.get('layer') != c.get('layer'): continue
            if a.intersects(box(*[v*M for v in o['bbox']]).buffer(-0.05)): out.add((ref, o['ref']))
    return out
moves = {}
for it in filter(None, spec.split(';')):
    ref, d = it.split(':'); dx, dy = map(float, d.split(','))
    moves[ref] = (dx/M, dy/M)          # 转成 mil
BEFORE = overlaps(r, moves)
byid = {c['id']: c for c in r['comps']}
for c in r['comps']:
    if c['ref'] not in moves: continue
    dx, dy = moves[c['ref']]
    c['x'] += dx; c['y'] += dy
    if c.get('bbox'): c['bbox'] = [c['bbox'][0]+dx, c['bbox'][1]+dy, c['bbox'][2]+dx, c['bbox'][3]+dy]
# 导出里有一批不挂在器件上的重复焊盘（compId 对不上，坐标和器件焊盘完全重合），要跟着一起挪
owner = {}
for p in r['pads']:
    c = byid.get(p[0])
    if c and c['ref'] in moves: owner[(p[1], round(p[4], 2), round(p[5], 2))] = c['ref']
for p in r['pads']:
    c = byid.get(p[0])
    ref = c['ref'] if c else owner.get((p[1], round(p[4], 2), round(p[5], 2)))
    if ref not in moves: continue
    dx, dy = moves[ref]
    p[4] += dx; p[5] += dy
    sh = p[7]
    if isinstance(sh, list) and sh and sh[0] == 'POLYGON' and isinstance(sh[1], list):   # 多边形焊盘是绝对坐标
        q = sh[1]; out = []; i = 0
        while i < len(q):
            if isinstance(q[i], (int, float)) and i+1 < len(q) and isinstance(q[i+1], (int, float)):
                out += [q[i]+dx, q[i+1]+dy]; i += 2
            else: out.append(q[i]); i += 1
        sh[1] = out
for sl in r.get('slots', []) or []:
    if sl[0] in moves:
        dx, dy = moves[sl[0]]; sl[1] += dx; sl[2] += dy; sl[3] += dx; sl[4] += dy
# 重叠检查：只报挪动后新出现的压叠（原来就压着的不算，外框含丝印）
bad = sorted(overlaps(r, moves) - BEFORE)
bad = [f'{a} 压到 {b}' for a, b in bad]
# 焊盘间距：挪动器件的焊盘和别的器件焊盘（同一面或通孔）边距 ≥ 0.25 mm（外框压叠不一定真撞，焊盘撞了一定不行）
def pbox(p):
    sh = p[7] if isinstance(p[7], list) and len(p[7]) >= 3 and p[7][0] != 'POLYGON' else ['R', 20, 20]
    w, h = sh[1]*M, sh[2]*M
    if abs(((p[6] or 0) % 180)-90) < 1: w, h = h, w
    return box(p[4]*M-w/2, p[5]*M-h/2, p[4]*M+w/2, p[5]*M+h/2)
mv = [p for p in r['pads'] if byid.get(p[0], {}).get('ref') in moves]
for p in mv:
    a = pbox(p)
    for q in r['pads']:
        if q[0] == p[0] or q[0] not in byid or not (p[3] == q[3] or 12 in (p[3], q[3])): continue
        if abs(q[4]-p[4])*M > 5 or abs(q[5]-p[5])*M > 5: continue
        if a.distance(pbox(q)) < 0.25: bad.append(f"{byid[p[0]]['ref']}.{p[1]} 太靠近 {byid.get(q[0], {}).get('ref')}.{q[1]}")
bad = sorted(set(bad))
json.dump(raw, open(dst, 'w'), ensure_ascii=False)
if bad: print('重叠：', '；'.join(bad)); sys.exit(2)
print('已挪：', spec)
