# 可运行的测试案例。usage: python 测试/run_tests.py [--eda]
# 依赖：python3 + shapely + matplotlib（见 README）。--eda 时额外跑"真实接入"案例（需要嘉立创 EDA 和桥接已启动）。
import subprocess, sys, re, json, os, pathlib, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
S, D = ROOT/'脚本', ROOT/'好板数据'
PY = sys.executable
OUT = pathlib.Path(tempfile.mkdtemp(prefix='goodboard-test-'))
results = []

def run(*a):
    p = subprocess.run([PY, *map(str, a)], capture_output=True, text=True, cwd=ROOT)
    if p.returncode: raise RuntimeError(p.stderr[-800:])
    return p.stdout

def case(name):
    def deco(fn):
        try:
            msg = fn(); results.append((name, 'PASS', msg))
        except SkipTest as e: results.append((name, 'SKIP', str(e)))
        except Exception as e: results.append((name, 'FAIL', str(e)))
        return fn
    return deco
class SkipTest(Exception): pass

def ratio(out, pair):
    m = re.search(re.escape(pair) + r": (\d+) 根，交叉 (\d+)，比例 (\d+)%", out)
    return int(m.group(3)) if m else 0

V11 = D/'xiaozhike-v1.1.json'; REMAP = ROOT/'粗布结果/v11-初版引脚.json'

@case("T1 R1-1 引脚交叉：能查出 V1.1 初版的引脚顺序问题（第 18 步）")
def _():
    a = ratio(run(S/'cross_all.py', V11, f'--remap={REMAP}'), 'J10↔U1')
    b = ratio(run(S/'cross_all.py', V11), 'J10↔U1')
    assert a > 10 >= b, f"初版 {a}%，定稿 {b}%（期望 初版 > 10% ≥ 定稿）"
    return f"摄像头↔模组交叉比例：初版 {a}%（报警），定稿 {b}%（通过）"

@case("T2 R1-2 粗布：V1.1 定稿（低密度档）应全部布通")
def _():
    run(S/'coarse_route.py', V11, OUT/'v11', '--tier=low', '--iters=6')
    r = json.load(open(OUT/'v11.json'))
    assert not r['fails'], f"布不通 {len(r['fails'])} 条：{r['fails'][:3]}"
    return f"连接 {r['conns']} 条全部布通，过孔 {r['vias']}，底层占比 {r['len'][1]/sum(r['len']):.0%}；图 {OUT/'v11.png'}"

@case("T3 成束与长斜线统计：能找出 V1.1 USB 的 30 mm 长斜线（lint 提示）")
def _():
    out = run(S/'bundle_pcb.py', V11)
    m = re.findall(r"层\d (USB_D[NP]) +([\d.]+) mm", out)
    assert m and max(float(x[1]) for x in m) > 25, "没找到 USB 长斜线"
    return "长斜线：" + "，".join(f"{n} {l} mm" for n, l in m)

@case("T4 粗布 + 档位：SparkBot（高密度档）全部布通，底层占比与实物一致（需要自行导出数据）")
def _():
    f = D/'sparkbot-main-v1.2.json'
    if not f.exists(): raise SkipTest("第三方板子数据不随仓库发布：在嘉立创 EDA 克隆 ESP-SparkBot 后用 脚本/dump.sh 导出到 好板数据/sparkbot-main-v1.2.json")
    run(S/'coarse_route.py', f, OUT/'sb', '--iters=8')
    r = json.load(open(OUT/'sb.json')); share = r['len'][1]/sum(r['len'])
    assert not r['fails'] and 0.4 < share < 0.6, f"布不通 {len(r['fails'])}，底层 {share:.0%}"
    return f"全部布通，粗布底层占比 {share:.0%}（实物 51%）"

V11I = D/'xiaozhike-v1.1-初版布局.json'
def checks(f, *extra):
    out = OUT/f'lc-{abs(hash((str(f),)+extra))}.json'
    run(S/'layout_checks.py', f, '--tier=low', f'--json={out}', *extra)
    return json.load(open(out))

@case("T6 R1-7 开关回路：V1.1 初版布局报警 ≥ 5 条（第 15 步），定稿 ≤ 1 条")
def _():
    if not V11I.exists():
        run(S/'make_v11_initial.py', V11, ROOT/'资料/v11-初版布局-project.json', ROOT/'资料/v11-位号重编对照.json', V11I)
    a = [f for f in checks(V11I) if f['rule'] == 'R1-7' and f['level'] in ('P0', 'P1')]
    b = [f for f in checks(V11) if f['rule'] == 'R1-7' and f['level'] in ('P0', 'P1')]
    assert len(a) >= 5 and len(b) <= 1, f"初版 {len(a)}，定稿 {len(b)}"
    sw = [f for f in a if '开关节点' in f['msg']]
    return f"初版 P0/P1 {len(a)} 条（如 {sw[0]['where']} {sw[0]['msg']}），定稿 {len(b)} 条"

@case("T7 R1-5 侧向进线顺序：查出 V1.1 初版 J10 电源线顺序颠倒（第 23 步）")
def _():
    a = [f for f in checks(V11I) if f['rule'] == 'R1-5' and f['level'] != 'OK' and f['where'].startswith('J10')]
    b = [f for f in checks(V11) if f['rule'] == 'R1-5' and f['level'] != 'OK']
    assert a and not b, f"初版 {len(a)} 条，定稿 {len(b)} 条"
    return f"初版：{a[0]['msg']}；定稿 0 条"

@case("T8 R1-3 扇出预留：把 J10 去耦电容挪到信号脚正前方应报警（模拟第 19 步）")
def _():
    d = json.load(open(V11)); r = d['result']
    c = [c for c in r['comps'] if c['ref'] == 'C13'][0]
    dx, dy = (46.0/0.0254 - c['x']), (34.8/0.0254 - c['y'])
    for p in r['pads']:
        if p[0] == c['id']: p[4] += dx; p[5] += dy
    f = OUT/'v11-c13.json'; json.dump(d, open(f, 'w'))
    a = [x for x in checks(f) if x['rule'] == 'R1-3' and x['level'] != 'OK']
    b = [x for x in checks(V11) if x['rule'] == 'R1-3' and x['level'] != 'OK']
    assert a and not b, f"挪后 {len(a)} 条，原样 {len(b)} 条"
    return f"挪后：{a[0]['where']} {a[0]['msg']}；原样 0 条"

@case("T9 好板子不误报：SparkBot、实战派的 R1-3/5/6/7/8/9 都不报（需要自行导出数据）")
def _():
    fs = [D/'sparkbot-main-v1.2.json', D/'shizhanpai-v1.0.1.json']
    if not all(f.exists() for f in fs): raise SkipTest("第三方板子数据不随仓库发布，导出方法见 T4")
    bad = [(f.stem, x['where']) for f in fs for x in checks(f, '--tier=high') if x['level'] in ('P0', 'P1')]
    assert not bad, f"误报 {bad}"
    return "两块好板 0 条误报"

@case("T10 R1-4 被圈住：粗布（差分/电源先布锁定、信号线协商），V1.1 定稿报出 I2C 要多次打孔（第 26 步），初版更多")
def _():
    if not V11I.exists(): raise SkipTest("先跑 T6 生成初版布局")
    run(S/'coarse_route.py', V11, OUT/'seqf', '--tier=low', '--seq', '--iters=1')
    run(S/'coarse_route.py', V11I, OUT/'seqi', '--tier=low', '--seq', '--iters=1', f'--remap={REMAP}')
    f, i = json.load(open(OUT/'seqf.json')), json.load(open(OUT/'seqi.json'))
    hf, hi = f['via_heavy'], i['via_heavy']
    assert any(c[1].startswith('I2C_') for c in hf), f"定稿没报 I2C：{hf}"
    assert len(hi) >= 2*len(hf) and i['vias'] > f['vias'], f"初版 {len(hi)} 根 / {i['vias']} 孔，定稿 {len(hf)} 根 / {f['vias']} 孔"
    return f"定稿：{len(hf)} 根要打 ≥5 孔（{'; '.join(f'{c[1]} {c[0]} 孔' for c in hf)}），共 {f['vias']} 孔；初版：{len(hi)} 根，共 {i['vias']} 孔"

@case("T11 R1-6 去耦就近：V1.1 初版报出电容偏远，定稿通过")
def _():
    a = [x for x in checks(V11I) if x['rule'] == 'R1-6' and x['level'] != 'OK']
    b = [x for x in checks(V11) if x['rule'] == 'R1-6' and x['level'] != 'OK']
    assert len(a) >= 1 and not b, f"初版 {len(a)}，定稿 {len(b)}"
    return "初版：" + "；".join(x['msg'] for x in a) + "；定稿 0 条"

@case("T12 R1-9 差分线切板：列出 V1.1 必须跨过 USB 的网络（第 17、21 步）")
def _():
    x = [x for x in checks(V11) if x['rule'] == 'R1-9'][0]
    assert '+5V' in x['msg'] and 'VBUS' in x['msg'], x['msg']
    return x['msg']

def moved(src, moves, name):
    """把器件挪到新中心（mm），只改焊盘和器件坐标，返回新 JSON 路径"""
    d = json.load(open(src)); r = d['result']
    for ref, (x, y) in moves.items():
        c = [c for c in r['comps'] if c['ref'] == ref][0]
        dx, dy = x/0.0254 - c['x'], y/0.0254 - c['y']
        for p in r['pads']:
            if p[0] == c['id']: p[4] += dx; p[5] += dy
        c['x'] += dx; c['y'] += dy
        if c.get('bbox'): c['bbox'] = [c['bbox'][0]+dx, c['bbox'][1]+dy, c['bbox'][2]+dx, c['bbox'][3]+dy]
    f = OUT/f'{name}.json'; json.dump(d, open(f, 'w')); return f

@case("T13 R1-8 分区：电容放到天线下面报 P0，电感挪到 BAT_ADC 旁边报 P1；原板通过")
def _():
    base = [x for x in checks(V11) if x['rule'] == 'R1-8' and x['level'] in ('P0', 'P1')]
    a = [x for x in checks(moved(V11, {'C3': (45.0, 67.0)}, 'ant')) if x['rule'] == 'R1-8' and x['level'] == 'P0']
    b = [x for x in checks(moved(V11, {'L1': (32.4, 44.0)}, 'swadc')) if x['rule'] == 'R1-8' and x['level'] == 'P1' and 'BAT_ADC' in x['where']]
    assert not base and a and b, f"原板 {len(base)}，天线 {len(a)}，开关节点 {len(b)}"
    return f"天线：{a[0]['msg']}；开关节点：{b[0]['where']} {b[0]['msg']}；原板 0 条"

@case("T14 第 1 层总检查：V1.1 初版判“要改布局”且 ≥ 5 条规则报警；SparkBot 判“可以进入布线”")
def _():
    o = run(S/'layer1_check.py', V11I, OUT/'l1i', '--tier=low', f'--remap={REMAP}')
    nbad = sum(1 for line in o.splitlines() if line.startswith('| R1-') and ('P0' in line or 'P1' in line))
    assert '要改布局' in o and nbad >= 5, f"初版报警 {nbad} 条规则"
    msg = f"V1.1 初版：{nbad} 条规则报警，结论“要改布局”"
    f = D/'sparkbot-main-v1.2.json'
    if f.exists():
        o2 = run(S/'layer1_check.py', f, OUT/'l1s')
        assert '可以进入布线' in o2, "SparkBot 没通过"
        msg += "；SparkBot：可以进入布线"
    return msg

@case("T15 档位标定：3 块低密度好板，粗布估的底层占比与实物相差 ≤ 15 个百分点（需要自行导出数据）")
def _():
    fs = {'zhangji-s3': None, 'eda-pager': None, 'xiaozhi-chajian-v1.4': None}
    if not all((D/f'{k}.json').exists() for k in fs): raise SkipTest("第三方板子数据不随仓库发布：在嘉立创 EDA 克隆后用 脚本/dump.sh 导出")
    out = []
    for k in fs:
        f = D/f'{k}.json'; r = json.load(open(f))['result']
        real = [0.0, 0.0]
        for l in r['lines']: real[l[0]-1] += ((l[4]-l[2])**2 + (l[5]-l[3])**2) ** .5
        rs = real[1]/sum(real)
        run(S/'coarse_route.py', f, OUT/f'cal-{k}', '--tier=low', '--iters=6')
        c = json.load(open(OUT/f'cal-{k}.json')); cs = c['len'][1]/sum(c['len'])
        assert abs(cs-rs) <= 0.15, f"{k}：粗布 {cs:.0%}，实物 {rs:.0%}"
        out.append(f"{k} 粗布 {cs:.0%} / 实物 {rs:.0%}")
    return "；".join(out)

@case("T16 第 2 层布线生成：V1.1 定稿布局从零布线，布通 ≥ 95%、本地间距 0、低密度档顶竖底横")
def _():
    run(S/'route_gen.py', V11, OUT/'rg', '--tier=low', '--passes=1')
    d = json.load(open(OUT/'rg.json'))
    ok = (d['conns']-len(d['fails']))/d['conns']
    assert ok >= 0.95, f"布通 {ok:.0%}"
    assert not d['drc'], f"本地间距问题 {len(d['drc'])} 处"
    assert d['bot_share'] >= 0.3, f"底层只占 {d['bot_share']:.0%}（低密度好板 33–60%）"
    assert d['dir_top'].get('竖', 0) >= 0.6 and d['dir_bot'].get('横', 0) >= 0.6, f"方向：顶 {d['dir_top']} 底 {d['dir_bot']}"
    return f"布通 {ok:.0%}（{d['conns']-len(d['fails'])}/{d['conns']}），间距问题 0，底层 {d['bot_share']:.0%}，顶层竖 {d['dir_top'].get('竖', 0):.0%}，底层横 {d['dir_bot'].get('横', 0):.0%}，过孔 {d['vias']}"

@case("T17 写入闸门：板上已有走线却没当障碍时，拒绝写入 EDA（判断在脚本里，不连 EDA）")
def _():
    p = subprocess.run([PY, str(S/'route_gen.py'), str(V11), str(OUT/'gate'), '--tier=low', '--nets=IR_L', '--passes=1', '--write'],
                       capture_output=True, text=True, cwd=ROOT)
    assert p.returncode != 0 and '不写入 EDA' in p.stderr, f"没有拒绝：{p.stdout[-200:]} {p.stderr[-200:]}"
    js = (OUT/'gate-写入.js').read_text()
    assert 'getCurrentDocumentInfo' in js and '和导出时不一致' in js, "写入脚本缺少文档和对象数核对"
    return "拒绝写入；写入脚本会先核对当前文档和线/孔数量"

@case("T18 第三批好板（已学的各类，≥ 30 块）：布局检查 0 个 P0；USB 口、侧拨开关多数伸出板外（需要自行导出数据）")
def _():
    fs = sorted(f for f in D.glob('第*类-*/*.json') if '练习板' not in f.parent.name)   # 练习板没布线，不算
    if len(fs) < 30: raise SkipTest("第三方板子数据不随仓库发布，导出方法见 好板分析-03")
    # 用户 2026-12-05 定：这 3 个好板违反手册的做法仍报 P0（模组、LDO 去耦远；降压芯片输入电容远），算已知
    KNOWN = {('screen-lock', 'U2.3.3V'), ('tv-lite', 'U11.3.3V'), ('lq14-mo2', 'U2.+5V')}
    def known(f, x): return (f.stem, x['where']) in KNOWN
    allp0 = [(f, x) for f in fs for x in checks(f) if x['level'] == 'P0']
    p0 = [(f.stem, x['where']) for f, x in allp0 if known(f, x)]
    bad = [(f.stem, x['where']) for f, x in allp0 if not known(f, x)]
    assert not bad, f"好板被判 P0：{bad}"
    js = OUT/'ls.json'; run(S/'layout_stats.py', *fs, f'--json={js}')
    e = [x for a in json.load(open(js)) for x in a['edge']]
    usb = [x for x in e if x['kind'] == 'USB']; sw = [x for x in e if x['kind'] == '侧拨开关']
    pu = sum(x['prot'] > 0 or x['dist'] <= 0.5 for x in usb); ps = sum(x['prot'] > 0 for x in sw)   # USB：伸出或齐平（USB3 集线器齐平 0.04 mm）
    assert pu >= 0.8*len(usb) and ps >= 0.5*len(sw), f"USB 伸出 {pu}/{len(usb)}，侧拨开关伸出 {ps}/{len(sw)}"
    return f"{len(fs)} 块好板除用户定为按手册报的 {len(set(p0))} 条外 0 个 P0；USB 伸出或齐平 {pu}/{len(usb)}（立式口不算），侧拨开关伸出 {ps}/{len(sw)}"

@case("T19 差分线统计：USB 集线器类 2 层好板自动配对（含 PA11/PA12、USB_D+_PA12 写法），绝大多数对不换层、长度差 ≤ 0.1 mm（需要自行导出数据）")
def _():
    fs = sorted((D/'第3类-USB').glob('*.json'))
    if len(fs) < 6: raise SkipTest("第三方板子数据不随仓库发布，导出方法见 好板分析-03")
    js = OUT/'diff.json'; run(S/'diff_stats.py', *[f for f in fs if f.stem != 'kvm'], f'--json={js}')
    P = [(a['board'], p) for a in json.load(open(js)) for p in a['pairs']]
    names = {p['pair'] for _, p in P}
    assert 'PA12/PA11' in names and 'USB_D+_PA12/USB_D-_PA11' in names and 'DP1/DM1' in names, f"配对漏了：{sorted(names)[:10]}"
    v0 = sum(p['vias'] == 0 for _, p in P); sk = sum(p['skew'] <= 0.1 for _, p in P)
    assert v0 >= 0.9*len(P) and sk >= 0.8*len(P), f"不换层 {v0}/{len(P)}，长度差 ≤0.1 {sk}/{len(P)}"
    return f"{len(P)} 对：不换层 {v0}，长度差 ≤ 0.1 mm {sk}"

@case("T20 新规则：V1.1 的 USB 口、ESD 通过；把 USB 口往板内挪 6 mm，R1-10 报警")
def _():
    ok = {x['rule']: x['level'] for x in checks(V11) if x['rule'] in ('R1-10',) or 'ESD' in x['where']}
    assert ok and all(v == 'OK' for v in ok.values()), f"原板不该报：{ok}"
    c = [c for c in json.load(open(V11))['result']['comps'] if c['ref'] == 'J11'][0]
    f = moved(V11, {'J11': (c['x']*0.0254, c['y']*0.0254 + 6)}, 'v11_usb_in')
    bad = [x for x in checks(f) if x['rule'] == 'R1-10' and x['level'] == 'P1']
    assert bad, "挪进去 6 mm 没报"
    return f"原板通过；挪后：{bad[0]['msg'][:40]}"

@case("T21 差分线成对布线：V1.1 的 USB 两根并排走（并行段 ≥ 90%、对内间距 0.146 mm）；USB 2.0 默认不加凸起，要求 0.1 mm 时 U6→U1 长度差 ≤ 0.1 mm")
def _():
    src = D/'xiaozhike-v1.1-副本测试-C8左移-空板.json'
    out0 = run(S/'route_gen.py', src, OUT/'pair0', '--tier=low', '--nets=USB_DP,USB_DN', '--passes=1')
    assert '加 0 个凸起' in out0, "USB 2.0 默认门槛 3 mm，不该加凸起"
    out = run(S/'route_gen.py', src, OUT/'pair', '--tier=low', '--nets=USB_DP,USB_DN', '--passes=1', '--pair_skew=0.1')
    assert '成对' in out and '本地间距问题 0' in out, out[-300:]
    import re as _re
    m = _re.search(r'等长：加 (\d+) 个凸起，长度差 ([\d.]+) mm', out)
    assert m and float(m.group(2)) <= 0.1, f"等长没做到：{m and m.group(0)}"
    run(S/'merge_routed.py', src, OUT/'pair.json', OUT/'pair-board.json')
    js = OUT/'pair-diff.json'; run(S/'diff_stats.py', OUT/'pair-board.json', f'--json={js}')
    p = [q for a in json.load(open(js)) for q in a['pairs'] if q['pair'] == 'USB_DP/USB_DN'][0]
    assert p['coupled'] >= 0.9 and abs(p['gap']-0.146) < 0.01, p
    return f"并行段 {p['coupled']:.0%}，对内间距 {p['gap']} mm；{m.group(0)}"

@case("T22 开关节点：按连接关系认出 V1.1 的 IP_SW、TPS_L1、TPS_L2，线宽 0.8 mm、不打孔、不绕远（TPS_L1/L2 曾被当成信号线）")
def _():
    src = D/'xiaozhike-v1.1-副本测试-C8左移-空板.json'
    out = run(S/'route_gen.py', src, OUT/'sw', '--tier=low', '--nets=IP_SW,TPS_L1,TPS_L2', '--passes=1')
    assert '开关节点（按连接关系认）：IP_SW, TPS_L1, TPS_L2' in out, out[:300]
    g = json.load(open(OUT/'sw.json'))
    assert not [v for v in g['via_list'] if v[0] in ('IP_SW', 'TPS_L1', 'TPS_L2')], "开关节点打了孔"
    import collections as _c
    L = _c.defaultdict(float); W = _c.defaultdict(float)
    for s_ in g['segments']:
        if s_[1] in ('IP_SW', 'TPS_L1', 'TPS_L2'):
            L[s_[1]] += ((s_[4]-s_[2])**2+(s_[5]-s_[3])**2)**.5*0.0254; W[s_[1]] = max(W[s_[1]], s_[6]*0.0254)
    assert all(v < 10 for v in L.values()) and all(w_ >= 0.79 for w_ in W.values()), (dict(L), dict(W))
    return '；'.join(f"{k} {L[k]:.1f} mm / {W[k]:.2f} mm 宽" for k in sorted(L))

@case("T5 真实接入：经桥接从当前打开的嘉立创 EDA 工程读出 PCB（--eda）")
def _():
    if '--eda' not in sys.argv: raise SkipTest("加 --eda 运行；需要嘉立创 EDA 专业版 + easyeda-api 桥接（端口 49620）")
    js = OUT/'probe.js'
    js.write_text("const _p = await eda.dmt_Pcb.getAllPcbsInfo(); if (!_p.length) throw new Error('当前工程没有 PCB');\n"
                  "await eda.dmt_EditorControl.openDocument(_p[0].uuid); await new Promise(r => setTimeout(r, 4000));\n"
                  + (S/'dump_pcb.js').read_text())
    p = subprocess.run(['zsh', str(S/'eda.sh'), str(js)], capture_output=True, text=True)
    d = json.loads(p.stdout or '{}')
    assert d.get('success'), f"桥接返回失败：{d.get('error') or p.stderr[-300:]}"
    r = d['result']
    assert all(k in r for k in ('pads', 'lines', 'vias', 'comps', 'pours')), "导出数据缺字段"
    return f"工程 {d.get('windowId', '')[:8]}… 读取成功：焊盘 {len(r['pads'])}、线 {len(r['lines'])}、器件 {len(r['comps'])}"

@case("T23 R1-4 好板误报：原先先到先得粗布误报的 21 块 2 层好板，实物信号网都 ≤ 3 孔的，改成信号线协商后 ≤ 3 块还报（需要自行导出数据）")
def _():
    names = ['1b/bk7258-net', '1/camera', '3/dikuoxing-daplink', '1b/esp32-min', '1/espressif-ball-lamp-2', '1/espressif-ball-lamp', '4/gd-scope',
             '4/hk32f103-core', '1b/keypad', '5/line-car', '5/logic-gates', '7/lq13-guo-mcu', '7/lq14-guo', '7/lq15-guo', '7/lq15-sheng1', '5/multimeter',
             '8/nju-building', '1b/screen-lock', '6/th-meter', '8/fpc-butterfly', '6/seg-clock']
    fs = []
    for k in names:
        c, n = k.split('/'); g = list(D.glob(f"第{c[0]}类-*{'-1b' if c == '1b' else ''}/{n}.json"))
        g = [f for f in g if (c == '1b') == f.parent.name.endswith('-1b')]
        if g: fs.append(g[0])
    if len(fs) < 15: raise SkipTest("第三方板子数据不随仓库发布，导出方法见 好板分析-03")
    from concurrent.futures import ThreadPoolExecutor
    def one(f):
        run(S/'coarse_route.py', f, OUT/f'r14-{f.stem}', '--tier=low', '--seq', '--iters=1')
        o = json.load(open(OUT/f'r14-{f.stem}.json')); r = json.load(open(f))['result']
        rv = {}
        for v in r['vias']: rv[v[0]] = rv.get(v[0], 0) + 1
        pw = re.compile(r'GND|3V3|VDD|VBAT|5V|VBUS|VCC|VIN|VOUT|VSYS|BAT|3\.3V|1V8|1\.8V|12V')
        rmax = max([v for n, v in rv.items() if n and not pw.search(n.upper())] or [0])   # 实物信号网最多几孔：> 3 的板本身就密，报了不算误报
        return f.stem, rmax, [(c[1], c[0], rv.get(c[1], 0)) for c in o['via_heavy']]
    with ThreadPoolExecutor(8) as ex: got = list(ex.map(one, fs))
    fp = [(b, h) for b, rmax, hs in got for h in hs if rmax <= 3]
    fpb = sorted({b for b, _ in fp})
    assert len(fpb) <= 3, f"实物 ≤ 3 孔却报的：{fp}"
    return f"{len(fs)} 块里实物 ≤ 3 孔却报的 {len(fpb)} 块：" + '；'.join(f"{b} {h[0]} 估 {h[1]} / 实 {h[2]}" for b, h in fp)

for n, s, m in results: print(f"[{s}] {n}\n       {m}")
print(f"\n通过 {sum(s == 'PASS' for _, s, _ in results)}，失败 {sum(s == 'FAIL' for _, s, _ in results)}，跳过 {sum(s == 'SKIP' for _, s, _ in results)}")
sys.exit(1 if any(s == 'FAIL' for _, s, _ in results) else 0)
