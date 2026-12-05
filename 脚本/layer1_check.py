# 第 1 层总检查：布局交给布线之前一条命令跑完 R1-1…R1-9，给出"能不能进入布线"。
# usage: layer1_check.py data.json out_dir [--tier=high|low] [--remap=x.json] [--layers=2]
import json, sys, subprocess, pathlib, collections
argv = [a for a in sys.argv[1:] if not a.startswith('--')]
opt = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
S = pathlib.Path(__file__).resolve().parent
src, out = argv[0], pathlib.Path(argv[1]); out.mkdir(parents=True, exist_ok=True)
tier = opt.get('tier', 'high'); extra = [f'--remap={opt["remap"]}'] if 'remap' in opt else []
def run(*a):
    p = subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True)
    if p.returncode: sys.exit(p.stderr)
    return p.stdout
run(S/'cross_all.py', src, f'--json={out/"cross.json"}', *extra)
run(S/'coarse_route.py', src, out/'coarse', f'--tier={tier}', '--iters=8', *extra)
run(S/'coarse_route.py', src, out/'seq', f'--tier={tier}', '--seq', '--iters=1', *extra)
run(S/'layout_checks.py', src, f'--tier={tier}', f'--json={out/"checks.json"}', *extra)
cx, co, sq, ck = (json.load(open(out/f)) for f in ('cross.json', 'coarse.json', 'seq.json', 'checks.json'))
# 网格 ≈ 线距，脚距和网格一样大的连接器会出假失败：布不通的线用半格网格复核，两次都布不通才算
if co['fails']:
    run(S/'coarse_route.py', src, out/'fine', f'--tier={tier}', f"--grid={co['grid']/2}", '--iters=4', *extra)
    fine = set(json.load(open(out/'fine.json'))['fails'])
    co['fake'] = [f for f in co['fails'] if f not in fine]
    co['fails'] = [f for f in co['fails'] if f in fine]

rows = []  # (规则, 结论, 说明)
TWO = int(opt.get('layers', 2)) <= 2
bad = [p for p in cx['pairs'] if p['links'] >= 10 and p['ratio'] > (0.10 if TWO else 0.2)]
rows.append(('R1-1 引脚顺序交叉', 'P1' if bad else 'OK', '；'.join(f"{p['a']}↔{p['b']} {p['cross']}/{p['links']}根 {p['ratio']:.0%}" for p in bad) or f"同一器件对内交叉 {cx['same']} 处，均在阈值内"))
big = [h for h in co['overflow'] if h['cells'] >= 3]
rows.append(('R1-2 通道容量', 'P1' if big or co['fails'] else 'OK', f"布不通 {len(co['fails'])}" + (f"（{'；'.join(co['fails'][:3])}）" if co['fails'] else '') + (f"，另有 {len(co['fake'])} 条是网格太粗的假失败，细网格复核能通" if co.get('fake') else '') + f"，成团拥堵 {len(big)} 处" + (''.join(f"；({h['x']},{h['y']}) {','.join(h['nets'][:4])}" for h in big[:3]))))
vh = sq.get('via_heavy', [])
rows.append(('R1-4 器件被圈住', 'P1' if vh else 'OK', '；'.join(f"{c[1]} 整网要打 {c[0]} 孔" for c in vh[:5]) or '没有要多次打孔才连得上的信号线'))
by = collections.defaultdict(list)
for f in ck: by[f['rule']].append(f)
names = {'R1-3': 'R1-3 扇出预留', 'R1-5': 'R1-5 扇出顺序', 'R1-6': 'R1-6 去耦就近', 'R1-7': 'R1-7 开关回路', 'R1-8': 'R1-8 分区', 'R1-9': 'R1-9 差分线切板', 'R1-10': 'R1-10 板边器件', 'R1-11': 'R1-11 安装孔', 'R1-12': 'R1-12 晶振'}
for k, nm in names.items():
    fs = by.get(k, [])
    lv = next((l for l in ('P0', 'P1', 'P2', 'INFO') if any(f['level'] == l for f in fs)), 'OK')
    msg = '；'.join(f"[{f['level']}] {f['where']} {f['msg']}" for f in sorted(fs, key=lambda f: f['level']) if f['level'] in ('P0', 'P1', 'P2', 'INFO'))[:400] or (f"{len(fs)} 项通过" if fs else '不适用')
    rows.append((nm, lv, msg))
rows.sort(key=lambda r: int(r[0].split()[0].split('-')[1]))   # R1-10 排在 R1-9 后面
icon = {'P0': '❌', 'P1': '⚠️', 'P2': '💡', 'INFO': 'ℹ️', 'OK': '✅'}
md = [f"# 第 1 层检查报告：{pathlib.Path(src).name}（{tier} 档）", '', '| 规则 | 结论 | 说明 |', '|---|---|---|']
md += [f"| {a} | {icon[b]} {b} | {c} |" for a, b, c in rows]
n0 = sum(b == 'P0' for _, b, _ in rows); n1 = sum(b == 'P1' for _, b, _ in rows)
verdict = '❌ 要改布局（有 P0）' if n0 else ('⚠️ 建议改布局，或由用户确认后保留' if n1 else '✅ 可以进入布线')   # P2 是下一版的优化项，不影响结论
md += ['', f"**结论：{verdict}**（P0 {n0} 项，P1 {n1} 项）", '', f"粗布图：`{out/'coarse.png'}`；按顺序粗布图：`{out/'seq.png'}`"]
(out/'report.md').write_text('\n'.join(md))
print('\n'.join(md))
