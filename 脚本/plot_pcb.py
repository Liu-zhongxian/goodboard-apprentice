# 画 dump_pcb.js 导出的板子：顶层红、底层蓝、焊盘灰、过孔黑、板框黄、位号。单位换成 mm。
# usage: python3 plot_pcb.py data.json out.png [xmin ymin xmax ymax(mm)] [--layer top|bottom|both]
import json, sys, math
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Circle
M = 0.0254
a = [x for x in sys.argv[1:] if not x.startswith('--')]
lay = 'both'
hl = None
for x in sys.argv:
    if x.startswith('--layer='): lay = x.split('=')[1]
    if x.startswith('--nets='): hl = set(x.split('=',1)[1].split(','))
r = json.load(open(a[0]))['result']; out = a[1]
win = list(map(float, a[2:6])) if len(a) >= 6 else None
fig, ax = plt.subplots(figsize=(14, 14) if not win else (12, 12 * (win[3]-win[1]) / (win[2]-win[0])))
ax.set_facecolor('#111')
def seg_poly(pg):
    pts = []; i = 0; cur = None
    while i < len(pg):
        t = pg[i]
        if isinstance(t, str):
            if t == 'L':
                i += 1
                while i+1 < len(pg) and not isinstance(pg[i], str):
                    pts.append((pg[i], pg[i+1])); i += 2
                continue
            if t in ('ARC', 'CARC'):
                ex, ey = pg[i+2], pg[i+3]; pts.append((ex, ey)); i += 4; continue
            if t == 'R':   # 矩形：左上 x y 宽 高
                x, y, w, h = pg[i+1:i+5]; a_ = math.radians(pg[i+5] if len(pg) > i+5 and isinstance(pg[i+5], (int, float)) else 0); pts += [(x+u*math.cos(a_)-v*math.sin(a_), y+u*math.sin(a_)+v*math.cos(a_)) for u, v in ((0, 0), (w, 0), (w, -h), (0, -h), (0, 0))]; i += 7; continue   # 绕左上角旋转（逆时针为正）
            if t == 'CIRCLE':
                cx, cy, rr = pg[i+1:i+4]; pts += [(cx+rr*math.cos(a/32*math.pi), cy+rr*math.sin(a/32*math.pi)) for a in range(65)]; i += 4; continue
            i += 1; continue
        if i+1 < len(pg): pts.append((pg[i], pg[i+1]))
        i += 2
    return pts
for p in r['polys']:
    if p[0] == 11:
        pts = seg_poly(p[2]['polygon'] if isinstance(p[2], dict) else p[2])
        if len(pts) > 1: ax.plot([x*M for x, y in pts], [y*M for x, y in pts], color='gold', lw=1)
order = {'top': [1], 'bottom': [2], 'both': [2, 1]}[lay]
col = {1: '#e33', 2: '#39f'}
seen = set()
for L in order:
    for l in r['lines']:
        if l[0] != L: continue
        dim = hl is not None and l[1] not in hl
        ax.plot([l[2]*M, l[4]*M], [l[3]*M, l[5]*M], color='#444' if dim else col[L], lw=max(l[6]*M*72/25.4*(1 if not win else 3), 0.4), solid_capstyle='round', alpha=0.85, zorder=1 if dim else 3)
    for c in r['arcs']:
        if c.get('Layer') == L: ax.plot([c['StartX']*M, c['EndX']*M], [c['StartY']*M, c['EndY']*M], color=col[L], lw=1)
for p in r['pads']:
    k = (p[4], p[5], p[1], p[3])
    if k in seen: continue
    seen.add(k)
    sh = p[7]
    if not isinstance(sh, list): continue
    w = h = 0
    if sh[0] in ('RECT', 'OVAL', 'ELLIPSE', 'ROUNDRECT') or len(sh) >= 3: w, h = sh[1]*M, sh[2]*M
    if p[3] == 2 and lay == 'top': continue
    if p[3] == 1 and lay == 'bottom': continue
    ang = math.radians(p[6] or 0); cx, cy = p[4]*M, p[5]*M
    pts = [(cx + dx*math.cos(ang) - dy*math.sin(ang), cy + dx*math.sin(ang) + dy*math.cos(ang)) for dx, dy in ((-w/2, -h/2), (w/2, -h/2), (w/2, h/2), (-w/2, h/2))]
    ax.add_patch(Polygon(pts, closed=True, fc='#bbb' if p[3] != 12 else '#da5', ec='none', alpha=0.7))
for v in r['vias']:
    ax.add_patch(Circle((v[1]*M, v[2]*M), v[3]*M/2, fc='#ff0' if (hl and v[0] in hl) else '#ddd', ec='k', lw=0.3, zorder=4))
for c in r['comps']:
    ax.text(c['x']*M, c['y']*M, c['ref'], color='w', fontsize=5 if not win else 8, ha='center', va='center', clip_on=True)
ax.set_aspect('equal')
if win: ax.set_xlim(win[0], win[2]); ax.set_ylim(win[1], win[3])
ax.tick_params(colors='#888', labelsize=7)
plt.tight_layout(); plt.savefig(out, dpi=150, facecolor='#111')
