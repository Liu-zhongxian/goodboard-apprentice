# 布局期检查（第 1 层）：R1-7 开关电源回路、R1-3 扇出预留区、R1-5 扇出顺序（侧向进入一排焊盘）
# 只看器件位置和网络，不看走线。usage: layout_checks.py data.json [--tier=high|low] [--remap=x.json] [--json=out.json]
import json, sys, math, collections, itertools, re
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
TIER = opt.get('tier', 'high')
TH = {  # 阈值草案（好板统计 + 踩坑，待更多好板标定）
    'sw_gap': 2.5,        # 开关脚焊盘边 ↔ 电感焊盘边（mm）
    'cap_gap': 2.0,       # 开关芯片每个电源脚 ↔ 最近的对地电容焊盘边（mm）
    'fan_depth_min': 2.0, 'fan_depth_k': 0.3,  # 扇出预留深度 = max(2, 0.3 × 排长)
    'order_ratio': 0.2,   # 侧向进入时线序颠倒比例
    'decap': 2.5,         # 芯片电源脚 ↔ 最近对地电容焊盘边（mm），SparkBot 编解码器 1.4–2.5
}
r = json.load(open(argv[0]))['result']
remap = json.load(open(opt['remap'])) if 'remap' in opt else {}
PWR = ('GND', '3V3', 'VDD', 'VBAT', '5V', 'VBUS', '2V8', '1V5', '1V2', 'VCC', 'VIN', 'VOUT', 'VSYS', 'AVDD', 'DVDD')
ispwr = lambda n: any(k in n.upper() for k in PWR)
isgnd = lambda n: 'GND' in n.upper()

cid = {c['id']: c for c in r['comps']}
comp = {c['ref']: c for c in r['comps']}
pads = collections.defaultdict(list); netp = collections.defaultdict(list)
seen = set()
for p in r['pads']:
    if p[0] not in cid: continue
    ref = cid[p[0]]['ref']; net = p[2] or ''
    if ref in remap and p[1] in remap[ref]: net = remap[ref][p[1]]
    k = (ref, p[1], round(p[4]), round(p[5]))
    if k in seen: continue
    seen.add(k)
    sh = p[7] if isinstance(p[7], list) else ['RECT', 20, 20]
    w, h = (sh[1]*M, sh[2]*M) if len(sh) >= 3 else (0.5, 0.5)
    if round(p[6] or 0) % 180 == 90: w, h = h, w
    d = dict(ref=ref, num=p[1], net=net, x=p[4]*M, y=p[5]*M, w=w, h=h, layer=p[3])
    pads[ref].append(d); netp[net].append(d)
def gap(a, b):  # 两个焊盘矩形边到边距离
    dx = max(0, abs(a['x']-b['x']) - (a['w']+b['w'])/2); dy = max(0, abs(a['y']-b['y']) - (a['h']+b['h'])/2)
    return math.hypot(dx, dy)
iscap = lambda ref: ref.startswith('C') and len(pads[ref]) == 2
findings = []
def report(rule, level, where, msg, val=None):
    findings.append(dict(rule=rule, level=level, where=where, msg=msg, val=val))

# ---------------- R1-7 开关电源回路 ----------------
sw_rows = []
for ref, ps in pads.items():
    if not ref.startswith('L') or len(ps) != 2 or 'LED' in comp[ref]['fp'].upper(): continue
    for lp in ps:
        on = [q for q in netp[lp['net']] if q['ref'] != ref]
        ics = {q['ref'] for q in on if re.match(r'U\d', q['ref'])}
        if len(ics) != 1 or not lp['net'] or ispwr(lp['net']): continue
        others = {q['ref'] for q in on} - ics
        if len(others) > 1: continue        # 开关节点只接芯片和电感（最多再挂一个吸收件）
        u = ics.pop()
        g = min(gap(lp, q) for q in on if q['ref'] == u)
        sw_rows.append((u, ref, lp['net'], g))
        lvl = 'P0' if g > 2*TH['sw_gap'] else ('P1' if g > TH['sw_gap'] else 'OK')
        report('R1-7', lvl, f"{u}↔{ref}", f"开关节点 {lp['net']}：芯片脚到电感焊盘 {g:.1f} mm（≤ {TH['sw_gap']}）", round(g, 2))
done_ic = set()
for u, L, swnet, _ in sw_rows:
    if u in done_ic: continue
    done_ic.add(u)
    # 芯片的电源脚（不是开关节点、不是地，且网络上挂着对地电容）→ 最近电容距离
    for net in sorted({p['net'] for p in pads[u] if p['net'] and not isgnd(p['net'])}):
        if net in {s[2] for s in sw_rows}: continue
        caps = [q for q in netp[net] if iscap(q['ref']) and any(isgnd(o['net']) for o in pads[q['ref']] if o is not q)]
        if not caps or not ispwr(net) and len(caps) < 1: continue
        if not ispwr(net) and not any(k in net.upper() for k in ('IN', 'OUT', 'BAT', 'SYS', 'BUS')): continue
        g = min(gap(p, c) for p in pads[u] if p['net'] == net for c in caps)
        best = min(caps, key=lambda c: min(gap(p, c) for p in pads[u] if p['net'] == net))
        lvl = 'P0' if g > 2*TH['cap_gap'] else ('P1' if g > TH['cap_gap'] else 'OK')
        report('R1-7', lvl, f"{u}.{net}", f"电源脚 {net} 最近的对地电容 {best['ref']} {g:.1f} mm（≤ {TH['cap_gap']}）", round(g, 2))
    # 电感另一端（降压的输出 / 升压的输入）也要有电容就近
    for lp in pads[L]:
        if lp['net'] in {s[2] for s in sw_rows} or not lp['net']: continue
        caps = [q for q in netp[lp['net']] if iscap(q['ref']) and any(isgnd(o['net']) for o in pads[q['ref']] if o is not q)]
        if not caps: continue
        g = min(gap(lp, c) for c in caps); best = min(caps, key=lambda c: gap(lp, c))
        lvl = 'P0' if g > 2*TH['cap_gap']*2 else ('P1' if g > TH['cap_gap']*2 else 'OK')
        report('R1-7', lvl, f"{L}.{lp['net']}", f"电感另一端 {lp['net']} 最近的对地电容 {best['ref']} {g:.1f} mm（≤ {TH['cap_gap']*2}）", round(g, 2))

# ---------------- 找"一排细间距焊盘" ----------------
def rows_of(ref):
    out = []
    for axis in ('x', 'y'):          # axis = 排的方向
        other = 'y' if axis == 'x' else 'x'
        grp = collections.defaultdict(list)
        for p in pads[ref]: grp[round(p[other]/0.1)].append(p)
        for ps in grp.values():
            if len(ps) < 6: continue
            ps = sorted(ps, key=lambda p: p[axis])
            pitch = sorted(b[axis]-a[axis] for a, b in zip(ps, ps[1:]))[len(ps)//2-1]
            if 0.2 < pitch <= 0.8: out.append((axis, ps, pitch))
    return out
def dest(p):
    o = [q for q in netp[p['net']] if q['ref'] != p['ref']]
    return (sum(q['x'] for q in o)/len(o), sum(q['y'] for q in o)/len(o), o) if o else None

for ref in sorted(pads):
    for axis, ps, pitch in rows_of(ref):
        other = 'y' if axis == 'x' else 'x'
        sig = [p for p in ps if p['net'] and not ispwr(p['net']) and dest(p)]
        if not sig: continue
        side = sum(dest(p)[1 if other == 'y' else 0] - p[other] for p in sig)
        sgn = 1 if side > 0 else -1
        span = ps[-1][axis] - ps[0][axis]
        depth = 1.0 if TIER == 'high' else max(TH['fan_depth_min'], TH['fan_depth_k']*span)   # 高密度档出脚就打孔
        do13 = len(ps) >= 10 and len(sig) >= 6           # 扇出预留只管长排连接器
        edge = max(p[other] + sgn*(p['h' if other == 'y' else 'w'])/2 for p in ps) if sgn > 0 else min(p[other] - (p['h' if other == 'y' else 'w'])/2 for p in ps)
        lo, hi = sorted((edge, edge + sgn*depth))
        a0, a1 = ps[0][axis] - 0.3, ps[-1][axis] + 0.3
        lay = ps[0]['layer']
        def ext(q, ax): return (q['w'] if ax == 'x' else q['h'])/2
        blocked = collections.defaultdict(list)
        for p in sig:
            c0, c1 = p[axis] - pitch/2, p[axis] + pitch/2     # 这根线正前方的通道
            for rf, qs in pads.items():
                if rf == ref: continue
                for q in qs:
                    if q['net'] == p['net'] or not (q['layer'] == lay or 12 in (q['layer'], lay)): continue
                    if q[axis]+ext(q, axis) > c0 and q[axis]-ext(q, axis) < c1 and q[other]+ext(q, other) > lo and q[other]-ext(q, other) < hi:
                        blocked[rf].append(p['net'])
        # 串在这根信号线上的件（串联电阻、ESD）本来就是扇出的一部分，不算挡路
        # 连接器自己的卫星件（ESD、CC 电阻、VBUS 磁珠）按模板就该贴着放，也不算；只有电容挡在信号脚前面才报（第 19 步）
        mine = {q['net'] for q in pads[ref] if q['net'] and not isgnd(q['net'])}
        block = {rf: sorted(set(ns)) for rf, ns in blocked.items()
                 if not ({q['net'] for q in pads[rf]} & set(ns)) and (iscap(rf) or not ({q['net'] for q in pads[rf]} & mine))}
        where = f"{ref} 的 {'横' if axis == 'x' else '竖'}排 {ps[0]['num']}–{ps[-1]['num']}"
        if not do13: pass
        elif block:
            nb = len({n for ns in block.values() for n in ns})
            report('R1-3', 'P1', where, f"扇出预留区（深 {depth:.1f} mm）里，{nb} 根信号线的正前方被挡：" + "；".join(f"{rf} 挡 {','.join(ns)}" for rf, ns in sorted(block.items())), nb)
        else:
            report('R1-3', 'OK', where, f"扇出预留区（深 {depth:.1f} mm）通畅", 0)
        # ---------------- R1-5 侧向进入时的线序 ----------------
        cx = sum(p['x'] for p in ps)/len(ps)
        ends = collections.defaultdict(list)
        for p in ps:
            if not p['net'] or isgnd(p['net']): continue
            o = [q for q in netp[p['net']] if q['ref'] != ref]
            if not o: continue
            q = min(o, key=lambda q: math.hypot(q['x']-p['x'], q['y']-p['y']))
            va, vo = q[axis] - (ps[-1][axis] if q[axis] > ps[-1][axis] else ps[0][axis]), sgn*(q[other] - edge)
            if not (q[axis] > ps[-1][axis] or q[axis] < ps[0][axis]): continue   # 对端在排的正前方，归 R1-1 管
            if math.degrees(math.atan2(abs(vo), abs(va))) > 35: continue
            ends[1 if q[axis] > ps[-1][axis] else -1].append((p, q))
        for d, prs in ends.items():
            prs = {p['net']: (p, q) for p, q in prs}.values()   # 同一网络只算一根
            prs = list(prs)
            if len(prs) < 3: continue
            s_ = [d*p[axis] for p, _ in prs]                  # 越大越靠近来线一端
            t_ = [sgn*(q[other] - edge) for _, q in prs]      # 对端偏离排的距离，越大越"外"
            inv = [(prs[i][0]['net'], prs[j][0]['net']) for i, j in itertools.combinations(range(len(prs)), 2) if (s_[i]-s_[j])*(t_[i]-t_[j]) > 0 and abs(t_[i]-t_[j]) > 0.3]
            n = len(prs)*(len(prs)-1)/2; ratio = len(inv)/n
            lvl = 'P1' if ratio > TH['order_ratio'] else 'OK'
            where = f"{ref} 的 {'横' if axis == 'x' else '竖'}排 {ps[0]['num']}–{ps[-1]['num']}（从{'+' if d > 0 else '-'}{axis}端进）"
            report('R1-5', lvl, where, f"侧向进来 {len(prs)} 根（{', '.join(p['net'] for p, _ in prs)}），去最远焊盘的应在最外侧；顺序颠倒 {len(inv)}/{int(n)} = {ratio:.0%}" + (f"，如 {inv[0][0]}×{inv[0][1]}" if inv else ''), round(ratio, 2))

# ---------------- R1-6 去耦电容就近（开关电源芯片已在 R1-7 查过） ----------------
isdiff = lambda n: bool(re.search(r'(^|_)D[+-]$|_D[PN]$|^D[PN]$', n.upper()))
isesd = lambda ref: len(pads[ref]) <= 6 and sum(isdiff(p['net']) for p in pads[ref]) >= 2   # USBLC6 这类防静电阵列，VBUS 脚只是参考
isconn = lambda ref: bool(re.search(r'HDR|HEADER|FPC|CONN|USB|TYPE-C|座|排针|PH2|XH', comp[ref]['fp'].upper()))   # 位号是 U 的连接器
for u in sorted(r_ for r_ in pads if re.match(r'U\d', r_) and r_ not in done_ic and not isconn(r_) and not isesd(r_)):
    for net in sorted({p['net'] for p in pads[u] if p['net'] and ispwr(p['net']) and not isgnd(p['net'])}):
        caps = [q for q in netp[net] if iscap(q['ref']) and any(isgnd(o['net']) for o in pads[q['ref']] if o is not q)]
        if not caps: report('R1-6', 'P1', f"{u}.{net}", f"电源脚 {net} 网络上没有对地电容", None); continue
        g, best = min((gap(p, c), c['ref']) for p in pads[u] if p['net'] == net for c in caps)
        lvl = 'P0' if g > 3*TH['decap'] else ('P1' if g > TH['decap'] else 'OK')
        report('R1-6', lvl, f"{u}.{net}", f"电源脚 {net} 最近的对地电容 {best} {g:.1f} mm（≤ {TH['decap']}）", round(g, 2))

# ---------------- R1-9 差分线切板：列出必须跨过差分线的网络（提前告诉用户） ----------------
def mst(net):
    ps = [p for p in netp[net]]
    if len(ps) < 2: return []
    done, es = [ps[0]], []
    rest = ps[1:]
    while rest:
        a, b = min(((a, b) for a in done for b in rest), key=lambda e: math.hypot(e[0]['x']-e[1]['x'], e[0]['y']-e[1]['y']))
        done.append(b); rest.remove(b)
        if a['ref'] != b['ref']: es.append((a, b))
    return es
def xing(a, b, c, d):
    f = lambda p, q, r_: (q['x']-p['x'])*(r_['y']-p['y']) - (q['y']-p['y'])*(r_['x']-p['x'])
    return f(a, b, c)*f(a, b, d) < 0 and f(c, d, a)*f(c, d, b) < 0
dnets = sorted(n for n in netp if n and isdiff(n))
if dnets:
    de = [e for n in dnets for e in mst(n)]
    cross = collections.Counter()
    for n in netp:
        if not n or isgnd(n) or n in dnets: continue
        for a, b in mst(n):
            if any(xing(a, b, c, d) for c, d in de): cross[n] += 1
    lvl = 'INFO' if TIER == 'high' or len(cross) <= 3 else 'P1'
    report('R1-9', lvl, '/'.join(dnets), f"必须跨过差分线的网络 {len(cross)} 个" + (f"：{', '.join(sorted(cross))}" if cross else '') + ("；低密度档每个都要一段底层跳线" if TIER == 'low' and cross else ''), len(cross))

# ---------------- 输出 ----------------
order = {'P0': 0, 'P1': 1, 'INFO': 2, 'OK': 3}
findings.sort(key=lambda f: (f['rule'], order[f['level']]))
cnt = collections.Counter((f['rule'], f['level']) for f in findings)
print(f"布局检查（{TIER} 档）：" + "，".join(f"{rl} P0 {cnt[(rl,'P0')]} / P1 {cnt[(rl,'P1')]} / 通过 {cnt[(rl,'OK')]}" for rl in ('R1-7', 'R1-6', 'R1-3', 'R1-5', 'R1-9')))
for f in findings:
    if f['level'] != 'OK' or '--all' in sys.argv: print(f"  [{f['level']}] {f['rule']} {f['where']}：{f['msg']}")
if 'json' in opt: json.dump(findings, open(opt['json'], 'w'), ensure_ascii=False, indent=1)
