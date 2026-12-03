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
    assert r['len'][1] / sum(r['len']) < 0.15, "低密度档底层占比应很小"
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

for n, s, m in results: print(f"[{s}] {n}\n       {m}")
print(f"\n通过 {sum(s == 'PASS' for _, s, _ in results)}，失败 {sum(s == 'FAIL' for _, s, _ in results)}，跳过 {sum(s == 'SKIP' for _, s, _ in results)}")
sys.exit(1 if any(s == 'FAIL' for _, s, _ in results) else 0)
