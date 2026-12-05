# 好板主控周围统计（学主控布局用）：晶振离主控多远、负载电容、晶振下方穿线、晶振线打孔；主控电源脚去耦；主控出线打孔。
# usage: mcu_stats.py a.json b.json ... [--json=out.json]
import json, sys, math, re, collections, pathlib
from shapely.geometry import LineString, box
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict((a[2:].split('=', 1) + [''])[:2] for a in sys.argv[1:] if a.startswith('--'))
PWR = ('VCC', 'VDD', 'VIN', 'VBUS', 'VBAT', '3V3', '3.3V', '5V', '+5', '+3', 'AVDD', 'DVDD', 'IOVDD', 'VDDA', 'VREF', '1V1', '1V2', '1V8', 'VCORE')
isgnd = lambda n: 'GND' in (n or '').upper() or (n or '').upper() in ('VSS', 'VSSA')
ispwr = lambda n: bool(n) and not isgnd(n) and any(k in n.upper() for k in PWR)
ISXT = lambda c: re.match(r'(Y|X|OSC)\d', c['ref']) or re.search(r'XTAL|CRYSTAL|HC-49|OSC-|MC-306|晶振', (c.get('fp') or '') + (c.get('val') or ''), re.I)
NOTIC = r'HDR|HEADER|CONN|USB|TYPE-C|模块|MODULE|最小系统|LCD|OLED|TFT|LED-SEG|WIRELM|WIFIM|WIFI-SMD|BULETM|LCC-LGA|泰山派|DIP-40_L20|COMM-'   # DIP-40_L20.32-W51.66 是开发板，DIP-40_L52 才是芯片

def pbox(p):
    sh = p[7] if isinstance(p[7], list) and len(p[7]) >= 3 and isinstance(p[7][1], (int, float)) else ['R', 20, 20]
    w, h = sh[1]*M, sh[2]*M
    if abs(((p[6] or 0) % 180) - 90) < 1: w, h = h, w
    return box(p[4]*M-w/2, p[5]*M-h/2, p[4]*M+w/2, p[5]*M+h/2)

def analyse(f):
    r = json.load(open(f))['result']
    cid = {c['id']: c for c in r['comps']}
    pads = collections.defaultdict(list); netp = collections.defaultdict(list)
    for p in r['pads']:
        if p[0] in cid: pads[cid[p[0]]['ref']].append(p); netp[p[2]].append(p)
    ref = lambda p: cid[p[0]]['ref']
    lines = [(l[0], l[1] or '', LineString([(l[2]*M, l[3]*M), (l[4]*M, l[5]*M)]), l[6]*M) for l in r['lines'] if (l[2], l[3]) != (l[4], l[5])]
    vias = [(v[0] or '', v[1]*M, v[2]*M) for v in r['vias']]
    out = dict(board=pathlib.Path(f).stem, xtal=[], mcu=[])
    # ---- 晶振 ----
    for c in r['comps']:
        if not ISXT(c): continue
        xp = pads[c['ref']]
        xn = sorted({p[2] for p in xp if p[2] and not isgnd(p[2]) and not ispwr(p[2])})
        if not xn: continue
        ics = collections.Counter(ref(q) for n in xn for q in netp[n] if re.match(r'U\d', ref(q)))
        if not ics: continue
        u = ics.most_common(1)[0][0]
        d_mcu = min(pbox(a).distance(pbox(b)) for a in xp if a[2] in xn for b in pads[u] if b[2] in xn)
        caps = {ref(q) for n in xn for q in netp[n] if ref(q).startswith('C') and any(isgnd(o[2]) for o in pads[ref(q)])}
        d_cap = max((min(pbox(a).distance(pbox(b)) for a in xp for b in pads[cc]) for cc in caps), default=None)
        ln = sum(s.length for _, n, s, _ in lines if n in xn)
        nv = sum(1 for n, _, _ in vias if n in xn)
        bb = box(*[v*M for v in c['bbox']]) if c.get('bbox') else None
        under = sorted({n for _, n, s, _ in lines if bb is not None and n not in xn and not isgnd(n) and s.intersects(bb)}) if bb is not None else []
        out['xtal'].append(dict(ref=c['ref'], fp=(c.get('fp') or '')[:22], mcu=u, mcu_fp=(cid_ref(r, u) or '')[:20], d_mcu=round(d_mcu, 2), caps=len(caps),
                                d_cap=None if d_cap is None else round(d_cap, 2), len=round(ln, 1), vias=nv, under=under, smd=all(p[3] != 12 for p in xp)))
    # ---- 裸主控：≥ 32 脚、不是模块/连接器 ----
    for u, ps in pads.items():
        c = next(c for c in r['comps'] if c['ref'] == u)
        if not re.match(r'U\d', u) or len(ps) < 32 or re.search(NOTIC, c.get('fp') or '', re.I): continue
        pw = [p for p in ps if ispwr(p[2])]
        gaps = []
        for p in pw:
            cs = [q for q in netp[p[2]] if ref(q).startswith('C') and any(isgnd(o[2]) for o in pads[ref(q)] if o is not q)]
            gaps.append(min((pbox(p).distance(pbox(q)) for q in cs), default=None))
        g_ok = [g for g in gaps if g is not None]
        sig = {p[2] for p in ps if p[2] and not isgnd(p[2]) and not ispwr(p[2])}
        cx = sum(p[4] for p in ps)/len(ps)*M; cy = sum(p[5] for p in ps)/len(ps)*M
        hw = (max(p[4] for p in ps)-min(p[4] for p in ps))*M/2 + 3; hh = (max(p[5] for p in ps)-min(p[5] for p in ps))*M/2 + 3
        esc = {n for n, x, y in vias if n in sig and abs(x-cx) <= hw and abs(y-cy) <= hh}
        caps_near = {ref(q) for p in pw for q in netp[p[2]] if ref(q).startswith('C') and min(pbox(p).distance(pbox(o)) for o in pads[ref(q)]) <= 3}
        out['mcu'].append(dict(ref=u, fp=(c.get('fp') or '')[:22], pins=len(ps), pwr_pins=len(pw), caps_3mm=len(caps_near),
                               gap_med=round(sorted(g_ok)[len(g_ok)//2], 2) if g_ok else None, gap_max=round(max(g_ok), 2) if g_ok else None,
                               no_cap=sum(g is None for g in gaps), sig=len(sig), esc_via=len(esc), side=c.get('layer')))
    return out
def cid_ref(r, u):
    return next((c.get('fp') for c in r['comps'] if c['ref'] == u), '')

res = [analyse(f) for f in argv]
print('## 晶振')
print('| 板 | 晶振 | 封装 | 主控 | 晶振脚↔主控脚 mm | 负载电容 | 电容↔晶振 mm（最远） | 晶振线长 mm | 晶振线过孔 | 晶振下方穿过的别的线 |')
print('|---|---|---|---|---|---|---|---|---|---|')
for a in res:
    for x in a['xtal']:
        print(f"| {a['board']} | {x['ref']} | {x['fp']} | {x['mcu']} | {x['d_mcu']} | {x['caps']} | {x['d_cap']} | {x['len']} | {x['vias']} | {len(x['under'])}{'：'+','.join(x['under'][:4]) if x['under'] else ''} |")
print('\n## 裸主控')
print('| 板 | 主控 | 封装 | 脚数 | 电源脚 | 3 mm 内去耦电容 | 电源脚↔最近电容 中位/最大 mm | 没电容的电源脚 | 信号网 | 主控旁 3 mm 内打孔的信号网 |')
print('|---|---|---|---|---|---|---|---|---|---|')
for a in res:
    for m in a['mcu']:
        print(f"| {a['board']} | {m['ref']} | {m['fp']} | {m['pins']} | {m['pwr_pins']} | {m['caps_3mm']} | {m['gap_med']} / {m['gap_max']} | {m['no_cap']} | {m['sig']} | {m['esc_via']}（{m['esc_via']/max(m['sig'],1):.0%}） |")
if opt.get('json'): json.dump(res, open(opt['json'], 'w'), ensure_ascii=False, indent=1)
