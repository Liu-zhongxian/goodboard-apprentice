# 布局期检查（第 1 层）：R1-7 开关电源回路、R1-3 扇出预留区、R1-5 扇出顺序（侧向进入一排焊盘）
# 只看器件位置和网络，不看走线。usage: layout_checks.py data.json [--tier=high|low] [--remap=x.json] [--json=out.json]
import json, sys, pathlib, math, collections, itertools, re
M = 0.0254
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
TIER = opt.get('tier', 'high')
# 按档位的距离阈值（mm）。高密度：SparkBot/实战派；低密度：掌机、寻呼机、插件小智、觉之瞳（2026-12-04 标定）
#   好板实测 低密度：开关脚↔电感 2.6–4.5；芯片电源脚↔电容 3.4–3.7（掌机 IP5306 VOUT 7.2 是离群）；电感另一端 5.0–5.5；去耦 4.1–4.4
TIER_TH = {'high': dict(sw_gap=2.5, cap_gap=2.0, lend=4.0, decap=2.5),
           'low':  dict(sw_gap=5.0, cap_gap=4.0, lend=6.0, decap=5.0)}   # sw_gap：第三批 22 个开关电源 0.1–7.0 mm，6 个在 6–7 mm（整块铜皮、不打孔）；放宽到 7 待用户决定（好板与手册不一致记录 #2）
TH = {  # 阈值草案（好板统计 + 踩坑，待更多好板标定）
    'sw_gap': 2.5,        # 开关脚焊盘边 ↔ 电感焊盘边（mm）
    'cap_gap': 2.0,       # 开关芯片每个电源脚 ↔ 最近的对地电容焊盘边（mm）
    'fan_depth_min': 2.0, 'fan_depth_k': 0.3,  # 扇出预留深度 = max(2, 0.3 × 排长)
    'order_ratio': 0.6,   # 侧向进入时线序颠倒比例：第三批好板 33–73%（≥ 4 根时），V1.1 初版 70–83%，两者重叠，只作 P1 提示
    'ant_depth': 6.5,     # 模组天线段长度（WROOM-1 约 6.5 mm）
    'ant_front': 5.0,     # 天线外侧净空（好板 8 mm 内无铜、无件、无线）
    'sw_victim': 5.0,     # 开关节点 ↔ 晶振、模拟信号、天线（好板 5.9–8.6 mm）
    'decap': 2.5,         # 芯片电源脚 ↔ 最近对地电容焊盘边（mm），SparkBot 编解码器 1.4–2.5
}
TH.update(TIER_TH.get(TIER, TIER_TH['high']))
r = json.load(open(argv[0]))['result']
remap = json.load(open(opt['remap'])) if 'remap' in opt else {}
PWR = ('GND', '3V3', 'VDD', 'VBAT', '5V', 'VBUS', '2V8', '1V5', '1V2', 'VCC', 'VIN', 'VOUT', 'VSYS', 'AVDD', 'DVDD')
# 数字电压前面不能紧挨数字或小数点：1.25V 不是 5V（第三批铂电阻板 +1.25V 基准被当成电源）；补上 3.3V、1.8V 写法（+3.3V 原来没被当成电源）
PWR_RE = re.compile(r'(?<![0-9.])(3V3|3\.3V|5V|2V8|2\.8V|1V5|1V2|1V8|1\.8V|12V|9V)|GND|VDD|VBAT|VBUS|VCC|VIN|VOUT|VSYS|AVDD|DVDD')
ispwr = lambda n: bool(PWR_RE.search(n.upper()))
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
DIFF_RE = r'(^|_)D[+-](_|$)|(^|_)D[PMN]\d*$|_D[PMN]$|SS[TR]X\d*[+-]$|^UD\d+_[PN]$|USB\w*[PN][+-]?$|USB\w*[+-]$'
def pairkey(n):   # 差分对两根线映射到同一个键：末尾 +/-、_P/_N 且板上有对应的另一根；或 USB 类命名
    for x, y in (('+', '-'), ('-', '+'), ('_P', '_N'), ('_N', '_P')):
        if n.endswith(x) and n[:-len(x)] + y in netp: return n[:-len(x)] + '±'
    u = n.upper()
    if not re.search(DIFF_RE, u): return n
    return re.sub(r'D[+-](?=_|$)|D[PMN](?=\d*$)', 'D', u)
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
        # 有意义名字、又不像开关节点的网络（HSO/VSO 视频同步、AVC33 模拟电源、CAMV）是 LC 滤波，不是开关电源（第 7 类成图样题）
        if not lp['net'].startswith('$') and not re.search(r'SW|LX|PH|BST|(^|_)L\d|VO[NP]', lp['net'].upper()): continue
        others = {q['ref'] for q in on} - ics
        # 开关节点只接芯片和电感；同步整流最多再挂一个吸收件，异步降压再挂续流二极管 + 自举电容（第三批电源类：MP4560 等）
        if len(others) > 2 or len(others) == 2 and not all(re.match(r'[DC]\d', o) for o in others): continue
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
        # 检测脚：网络上只有 芯片脚 + 对地电容 + 一个串联电阻（另一端接电源），没有电感和别的芯片 → RC 滤波的电压检测，不走大电流
        on = {q['ref'] for q in netp[net]} - {u}
        res = [rf for rf in on if rf.startswith('R') and len(pads[rf]) == 2 and any(ispwr(o['net']) and o['net'] != net for o in pads[rf])]
        sense = len(res) == 1 and all(iscap(rf) or rf in res for rf in on)
        if sense:   # 例：IP5306 BAT 脚 = VBAT→R→BAT 脚→C→地（手册典型应用），距离不是硬要求
            lvl = 'P2' if g > TH['cap_gap'] else 'OK'
            report('R1-7', lvl, f"{u}.{net}", f"检测脚 {net}（经 {res[0]} 的 RC 滤波）最近的对地电容 {best['ref']} {g:.1f} mm；不走大电流，建议下一版靠近（≤ {TH['cap_gap']}）", round(g, 2))
            continue
        lvl = 'P0' if g > 2*TH['cap_gap'] else ('P1' if g > TH['cap_gap'] else 'OK')
        report('R1-7', lvl, f"{u}.{net}", f"电源脚 {net} 最近的对地电容 {best['ref']} {g:.1f} mm（≤ {TH['cap_gap']}）", round(g, 2))
    # 电感另一端（降压的输出 / 升压的输入）也要有电容就近
    for lp in pads[L]:
        if lp['net'] in {s[2] for s in sw_rows} or not lp['net']: continue
        caps = [q for q in netp[lp['net']] if iscap(q['ref']) and any(isgnd(o['net']) for o in pads[q['ref']] if o is not q)]
        if not caps: continue
        g = min(gap(lp, c) for c in caps); best = min(caps, key=lambda c: gap(lp, c))
        lvl = 'P0' if g > 2*TH['lend'] else ('P1' if g > TH['lend'] else 'OK')
        report('R1-7', lvl, f"{L}.{lp['net']}", f"电感另一端 {lp['net']} 最近的对地电容 {best['ref']} {g:.1f} mm（≤ {TH['lend']}）", round(g, 2))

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
            # 一对差分线并排走，算一根（第三批 USB 类：KVM 的 OUT_D2+×OUT_D2-、USB3 集线器被误报）
            grp = collections.defaultdict(list)
            for p, q in prs: grp[pairkey(p['net'])].append((p, q))
            prs = list(grp.values())
            if len(prs) < 3: continue
            s_ = [sum(d*p[axis] for p, _ in g)/len(g) for g in prs]                # 越大越靠近来线一端
            t_ = [sum(sgn*(q[other] - edge) for _, q in g)/len(g) for g in prs]    # 对端偏离排的距离，越大越"外"
            prs = [g[0] for g in prs]
            if len(prs) < 4: continue   # 3 根里一处交叉就 33%，好板（RP2040、激光测量仪、频率计）常见；V1.1 第 23 步是 4 根
            inv = [(prs[i][0]['net'], prs[j][0]['net']) for i, j in itertools.combinations(range(len(prs)), 2) if (s_[i]-s_[j])*(t_[i]-t_[j]) > 0 and abs(t_[i]-t_[j]) > 0.3]
            n = len(prs)*(len(prs)-1)/2; ratio = len(inv)/n
            lvl = ('P1' if len(r['layers']) < 4 else 'INFO') if ratio > TH['order_ratio'] else 'OK'   # 4 层板交叉靠换层化解，只提示（KVM）
            where = f"{ref} 的 {'横' if axis == 'x' else '竖'}排 {ps[0]['num']}–{ps[-1]['num']}（从{'+' if d > 0 else '-'}{axis}端进）"
            report('R1-5', lvl, where, f"侧向进来 {len(prs)} 根（{', '.join(p['net'] for p, _ in prs)}），去最远焊盘的应在最外侧；顺序颠倒 {len(inv)}/{int(n)} = {ratio:.0%}" + (f"，如 {inv[0][0]}×{inv[0][1]}" if inv else ''), round(ratio, 2))

# ---------------- R1-6 去耦电容就近（开关电源芯片已在 R1-7 查过） ----------------
def isdiff(n):
    u = n.upper()
    if not re.search(r'(^|_)D[+-](_|$)|(^|_)D[PMN]\d*$|_D[PMN]$|SS[TR]X\d*[+-]$|^UD\d+_[PN]$|USB\w*[PN][+-]?$|USB\w*[+-]$', u): return False
    # DP/DM 这类短名：板上要有对应的另一根，否则多半是数码管小数点段 DP（第 7 类蓝桥杯 13 届国赛）
    m = re.search(r'D([PMN])(\d*)$', u)
    if m and not re.search(r'USB|_D[PMN]$', u):
        others = {'P': 'MN', 'M': 'P', 'N': 'P'}[m.group(1)]
        return any(u[:m.start()] + 'D' + o + m.group(2) in {x.upper() for x in netp} for o in others)
    return True
isesd = lambda ref: len(pads[ref]) <= 6 and sum(isdiff(p['net']) for p in pads[ref]) >= 2   # USBLC6 这类防静电阵列，VBUS 脚只是参考
isconn = lambda ref: bool(re.search(r'HDR|HEADER|FPC|CONN|USB|TYPE-C|座|排针|PH2|XH', comp[ref]['fp'].upper()))   # 位号是 U 的连接器
# 位号是 U 但不是裸芯片：插接的开发板/模块（自带去耦）、屏、开关按键（第三批好板：照相机 DIP-40 开发板、OV2640 模块、音箱 SS12 开关被误报）
ismod = lambda ref: bool(re.search(r'DIP-40_L20|OPTO-TH|VS1838|最小系统|LCKFB|-CARD|SENSOR-|HC-SR04|模块|MODULE|[-_]MOD\b|泰山派|OV\d{4}|OLED|LCD|TFT|INMP|MAX98357|^SW-|KEY|拨动', comp[ref]['fp'] or '', re.I)
                         or re.search(r'^LED', comp[ref]['fp'] or '', re.I) and not re.search(r'WS28|SK68|APA10', comp[ref]['fp'] or '', re.I))   # 1b 组：BK7258-MOD 模组、位号 U 的普通 LED
for u in sorted(r_ for r_ in pads if re.match(r'U\d', r_) and r_ not in done_ic and not isconn(r_) and not isesd(r_) and not ismod(r_)):
    # 没有地脚的 U 不是要供电的芯片，是开关/继电器/光耦（第三批电源类：数控电源 U4 光耦继电器 VBUS→VOUT）
    if not any(isgnd(p['net']) for p in pads[u] if p['net']): continue
    rows6 = []
    for net in sorted({p['net'] for p in pads[u] if p['net'] and ispwr(p['net']) and not isgnd(p['net'])}):
        caps = [q for q in netp[net] if iscap(q['ref']) and any(isgnd(o['net']) for o in pads[q['ref']] if o is not q)]
        if not caps: rows6.append(['P1', net, f"电源脚 {net} 网络上没有对地电容", None]); continue
        g, best = min((gap(p, c), c['ref']) for p in pads[u] if p['net'] == net for c in caps)
        lvl = 'P0' if g > 3*TH['decap'] else ('P1' if g > TH['decap'] else 'OK')
        rows6.append([lvl, net, f"电源脚 {net} 最近的对地电容 {best} {g:.1f} mm（≤ {TH['decap']}）", round(g, 2)])
    # 有好几个电源名的脚、其中已有一个就近去耦：别的多半是检测/输入脚（USB 电流表 U4 的 +5V 是检测输入），最多报 P1
    if len(rows6) > 1 and any(x[0] == 'OK' for x in rows6):
        for x in rows6:
            if x[0] == 'P0': x[0] = 'P1'; x[2] += '；同芯片另有电源脚已就近去耦，这一脚可能是检测/输入脚，请确认'
    # 用户 2026-12-05 定（不一致 #5）：低速直插、小型逻辑/模拟芯片按好板放宽，最多报 P1；
    # MCU（≥ 32 脚贴片）、模组、稳压器（≤ 5 脚且有两种电源网，LDO）仍按手册报 P0
    fp_ = comp[u]['fp'] or ''
    pw_nets = {p['net'] for p in pads[u] if p['net'] and ispwr(p['net']) and not isgnd(p['net'])}
    isreg = len(pads[u]) <= 5 and len(pw_nets) >= 2
    lowspeed = bool(re.match(r'P?DIP|TO-92', fp_)) or (len(pads[u]) <= 20 and not isreg and bool(re.match(r'(SOP|SOIC|TSSOP|SSOP|MSOP)-', fp_)))   # QFN/DFN/LGA 等混合信号封装不放宽
    if lowspeed:
        for x in rows6:
            if x[0] == 'P0': x[0] = 'P1'; x[2] += '；低速/逻辑芯片，按好板放宽（不一致 #5，用户已定）'
    # 灯珠串（WS2812 等）只要求串上有一颗旁边有电容（不一致 #1，用户已定）
    if re.search(r'WS28|SK68|APA10', fp_, re.I):
        rows6 = [x for x in rows6 if x[0] != 'OK']
        if rows6:
            strip = [r_ for r_ in pads if re.search(r'WS28|SK68|APA10', comp[r_]['fp'] or '', re.I)]
            netx = rows6[0][1]
            if any(gap(p, c) <= TH['decap'] for r_ in strip for p in pads[r_] if p['net'] == netx for c in netp[netx] if iscap(c['ref'])): rows6 = []
            elif u != min(strip, key=lambda z: (len(z), z)): rows6 = []      # 整串只报一次
            else: rows6 = [['P1', netx, f"灯珠串（{len(strip)} 颗）的电源 {netx} 上，没有一颗灯旁边有电容；至少在串头放一个", None]]
    for lvl, net, msg, val in rows6: report('R1-6', lvl, f"{u}.{net}", msg, val)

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
    lvl = 'INFO'   # 只列出、提前告诉用户：低密度好板底层本来就当第二走线层，跨过去很常见
    report('R1-9', lvl, '/'.join(dnets), f"必须跨过差分线的网络 {len(cross)} 个" + (f"：{', '.join(sorted(cross))}" if cross else '') + ("；低密度档每个都要一段底层跳线" if TIER == 'low' and cross else ''), len(cross))

# ---------------- R1-8 分区：天线净空；开关节点远离晶振、模拟信号、天线 ----------------
from shapely.geometry import Point, box as sbox, Polygon as SPoly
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
            i += 1; continue
        if i+1 < len(pg): pts.append((pg[i]*M, pg[i+1]*M))
        i += 2
    return pts
ants = []
for c in r['comps']:
    if not re.search(r'WROOM|WIFIM|WIRELM|MINI-1|ESP32-C\d', c['fp'].upper()) or not c.get('bbox'): continue
    bx = [v*M for v in c['bbox']]; ps = pads[c['ref']]
    near = {'top': sum(bx[3]-p['y'] < 3 for p in ps), 'bot': sum(p['y']-bx[1] < 3 for p in ps),
            'left': sum(p['x']-bx[0] < 3 for p in ps), 'right': sum(bx[2]-p['x'] < 3 for p in ps)}
    side = min(near, key=near.get)
    if near[side]: continue
    D, F = TH['ant_depth'], TH['ant_front']
    # 横向范围按模组焊盘取（bbox 是外框，比本体宽约 1 mm）
    if side in ('top', 'bot'): bx[0], bx[2] = min(p['x'] for p in ps), max(p['x'] for p in ps)
    else: bx[1], bx[3] = min(p['y'] for p in ps), max(p['y'] for p in ps)
    ant = {'top': sbox(bx[0], bx[3]-D, bx[2], bx[3]+F), 'bot': sbox(bx[0], bx[1]-F, bx[2], bx[1]+D),
           'left': sbox(bx[0]-F, bx[1], bx[0]+D, bx[3]), 'right': sbox(bx[2]-D, bx[1], bx[2]+F, bx[3])}[side]
    ants.append((c['ref'], ant))
    bad = sorted({rf for rf, qs in pads.items() if rf != c['ref'] for q in qs if ant.intersects(sbox(q['x']-q['w']/2, q['y']-q['h']/2, q['x']+q['w']/2, q['y']+q['h']/2))})
    nl = sum(1 for l in r['lines'] if ant.contains(Point(l[2]*M, l[3]*M)) or ant.contains(Point(l[4]*M, l[5]*M)))
    nv = sum(1 for v in r['vias'] if ant.contains(Point(v[1]*M, v[2]*M)))
    cu = 0.0
    for pp in r.get('poured', []):
        for fl in pp.get('PourFills', []):
            rings = [g for g in (seg_poly(rg) for rg in fl['path']['complexPolygon']) if len(g) >= 3]
            if rings:
                pg = SPoly(rings[0]).buffer(0)
                for h in rings[1:]: pg = pg.difference(SPoly(h).buffer(0))
                cu += pg.intersection(ant).area
    msg = f"天线在{ {'top':'上','bot':'下','left':'左','right':'右'}[side]}边；天线下方和外侧 {F:.0f} mm 内："
    msg += f"器件 {', '.join(bad) or '无'}，走线 {nl} 段，过孔 {nv} 个，铺铜 {cu:.1f} mm²"
    report('R1-8', 'P0' if bad or nl or nv or cu > 0.5 else 'OK', f"{c['ref']} 天线净空", msg, len(bad)+nl+nv)
# 开关节点 → 敏感对象
ANA = re.compile(r'ADC|VREF|MIC\d?[PN]$|MIC[PN]|MICBIAS|AIN\d|LINE_?IN|HP_?[LR]|PA_IN', re.I)
swp = []
for u, L, net, _ in sw_rows: swp += [p for p in netp[net]]
victims = [(f"晶振 {rf}", q) for rf, qs in pads.items() if re.match(r'[XY]\d', rf) or re.search(r'XTAL|OSC|CRYSTAL', comp[rf]['fp'].upper()) for q in qs]
victims += [(f"模拟信号 {q['net']}", q) for n, qs in netp.items() if n and ANA.search(n) and not ispwr(n) for q in qs]
if swp:
    for name, poly in ants: victims.append((f"{name} 天线", dict(x=poly.centroid.x, y=poly.centroid.y, poly=poly)))
    worst = {}
    for vn, q in victims:
        for p in swp:
            d = q['poly'].distance(Point(p['x'], p['y'])) if 'poly' in q else gap(p, q)
            if vn not in worst or d < worst[vn][0]: worst[vn] = (d, p['net'])
    for vn, (d, net) in sorted(worst.items(), key=lambda x: x[1][0]):
        lim = TH['sw_victim'] * (0.6 if len(r['layers']) >= 4 else 1)   # 4 层板有内层地屏蔽，放宽（只作参考）
        lvl = 'P1' if d < lim else 'OK'
        report('R1-8', lvl, f"开关节点 {net} ↔ {vn}", f"距离 {d:.1f} mm（≥ {lim:.1f}）", round(d, 2))
# 有模拟音频编解码器时，提醒用户在两种地的做法里选
codec = sorted({u for n in netp if re.search(r'MIC\d?[PN]$|MIC[PN]|ADC_MIC', n, re.I) for q in netp[n] for u in [q['ref']] if re.match(r'U\d', u)})
if codec:
    has_agnd = any('AGND' in n.upper() or n.upper().startswith('AU_GND') for n in netp)
    report('R1-8', 'INFO', '模拟音频', f"有模拟音频芯片 {', '.join(codec)}：请用户在 ① 完整地 + 分区 / ② AGND 区 + 0Ω 单点 中选；本板{'已有' if has_agnd else '没有'}单独的模拟地网络", None)

# ---------------- R1-9 补充：USB 口的 ESD（不一致 #4，用户已定：不强制；手插拔产品建议放，放了要靠近口） ----------------
for c in r['comps']:
    if not re.search(r'USB|TYPE-?C', c['fp'] or '', re.I) or re.search(r'AF180|立式|VERT', c['fp'] or '', re.I): continue
    dn = {p['net'] for p in pads[c['ref']] if p['net'] and isdiff(p['net'])}
    if not dn: continue
    esd = [(gap(p, q), q['ref']) for n in dn for q in netp[n] if q['ref'] != c['ref'] and not isconn(q['ref']) and not re.match(r'(SW|K|J|USB)\d', q['ref']) and (re.match(r'(ESD|TVS)', q['ref']) or isesd(q['ref']) or re.search(r'ESD|TVS|USBLC', comp[q['ref']]['fp'] or '', re.I)) for p in pads[c['ref']] if p['net'] == n]
    if not esd: report('R1-9', 'INFO', f"{c['ref']} ESD", "USB 差分线上没有 ESD：好板 24 块里只有 5 块放了，不强制；会被手插拔的产品建议在口旁 ≤ 3 mm 放一颗", None)
    else:
        d, e = min(esd)
        report('R1-9', 'P1' if d > 9 else 'OK', f"{c['ref']} ESD", f"ESD {e} 离口 {d:.1f} mm（好板多为 1.4–2.8 mm，最远 8.7 mm；≤ 9）", round(d, 2))

# ---------------- R1-10 板边器件、R1-11 安装孔、R1-12 晶振（第三批 113 块好板，好板分析 03–10） ----------------
_ns = {'__file__': str(pathlib.Path(__file__).with_name('layout_stats.py'))}
exec(open(_ns['__file__']).read().split("# 器件分类")[0].replace("argv = [", "_argv = [").replace("opt = dict(", "_opt = dict("), _ns)
OL = _ns['outline_of'](r)
if OL is not None:
    from shapely.geometry import box as _box
    for c in r['comps']:
        if not c.get('bbox') or not re.search(r'USB|TYPE-?C', c['fp'] or '', re.I) or re.search(r'AF180|立式|VERT', c['fp'] or '', re.I): continue
        if not any(p['net'] and isdiff(p['net']) or p['net'] and re.search(r'VBUS|5V', p['net'].upper()) for p in pads[c['ref']]): continue
        b = _box(*[v*M for v in c['bbox']])
        d = 0.0 if b.difference(OL).area > 1e-3 else b.exterior.distance(OL.exterior)
        report('R1-10', 'P1' if d > 3 else 'OK', f"{c['ref']} 板边", f"USB 口外框离板边 {d:.1f} mm（好板 104 个里 98 个伸出或齐平，最远 1.8 mm；立式口除外）", round(d, 2))
    holes = [p for p in r['pads'] if isinstance(p[8], list) and len(p[8]) > 1 and isinstance(p[8][1], (int, float)) and p[8][1]*M >= 1.9]
    if not holes and OL.area/100 > 30:
        report('R1-11', 'INFO', '安装孔', f"板子 {OL.area/100:.0f} cm² 没有 ≥ 1.9 mm 的安装孔：确认外壳怎么固定（好板有孔的都是四角各 1 个，M2 离边 1.4–5 mm、M3 离边 3–3.7 mm）", None)
# 晶振：贴片 ≤ 7.5 mm、直插 ≤ 10.5 mm 离主控对应脚；负载电容 ≤ 3.5 mm；晶振线打孔、下方穿线只提示
for c in r['comps']:
    if not (re.match(r'(Y|X|OSC)\d', c['ref']) or re.search(r'XTAL|CRYSTAL|HC-49|OSC-|MC-306', c['fp'] or '', re.I)): continue
    xp = pads[c['ref']]; xn = sorted({p['net'] for p in xp if p['net'] and not isgnd(p['net']) and not ispwr(p['net'])})
    ics = collections.Counter(q['ref'] for n in xn for q in netp[n] if re.match(r'U\d', q['ref']) and q['ref'] != c['ref'])
    if not ics: continue
    u = ics.most_common(1)[0][0]
    th = re.search(r'HC-49|-TH|MC-306', c['fp'] or '', re.I)
    d = min(gap(a, b_) for a in xp if a['net'] in xn for b_ in pads[u] if b_['net'] in xn)
    lim = 10.5 if th else 7.5
    report('R1-12', 'P1' if d > lim else 'OK', f"{c['ref']}↔{u}", f"晶振脚到主控对应脚 {d:.1f} mm（{'直插' if th else '贴片'}晶振 ≤ {lim}；好板贴片多为 1.3–3.0）", round(d, 2))
    caps = {q['ref'] for n in xn for q in netp[n] if iscap(q['ref']) and any(isgnd(o['net']) for o in pads[q['ref']])}
    if caps:
        dc = max(min(gap(a, b_) for a in xp for b_ in pads[cc]) for cc in caps)
        report('R1-12', 'P1' if dc > 3.5 else 'OK', f"{c['ref']} 负载电容", f"负载电容离晶振最远 {dc:.1f} mm（好板 ≤ 3.4）", round(dc, 2))
    nv = sum(1 for v in r['vias'] if (v[0] or '') in xn)
    if nv: report('R1-12', 'INFO', f"{c['ref']} 晶振线", f"晶振线打了 {nv} 个孔（好板 41 个里 37 个不打）", nv)

# ---------------- 输出 ----------------
order = {'P0': 0, 'P1': 1, 'P2': 2, 'INFO': 3, 'OK': 4}
findings.sort(key=lambda f: (f['rule'], order[f['level']]))
cnt = collections.Counter((f['rule'], f['level']) for f in findings)
print(f"布局检查（{TIER} 档）：" + "，".join(f"{rl} P0 {cnt[(rl,'P0')]} / P1 {cnt[(rl,'P1')]} / P2 {cnt[(rl,'P2')]} / 通过 {cnt[(rl,'OK')]}" for rl in ('R1-7', 'R1-6', 'R1-3', 'R1-5', 'R1-8', 'R1-9', 'R1-10', 'R1-11', 'R1-12')))
for f in findings:
    if f['level'] != 'OK' or '--all' in sys.argv: print(f"  [{f['level']}] {f['rule']} {f['where']}：{f['msg']}")
if 'json' in opt: json.dump(findings, open(opt['json'], 'w'), ensure_ascii=False, indent=1)
