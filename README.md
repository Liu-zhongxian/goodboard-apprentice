# 好板学徒：跟着好板子学布局布线的嘉立创 EDA AI 画板 Skill

> 参赛赛道：AI Agent 赛道（Skill）。开发中，记录从立项开始连续提交，见 [开发日志](开发日志.md)。

## 要解决的问题

用 AI 画 PCB，最费时间的不是画线，而是**布完线才发现布局不对，再回头返工**。

作者用一个开源 AI 画板 skill 画自己的 ESP32-S3 机器人主板（V1.1，2 层，62 个器件），一共走了 33 步，其中大半是返工：
- 布到一半才发现模组引脚顺序和摄像头插座反了，全板 40 多处交叉，只好重排引脚。
- 去耦电容挡住了扇出。
- 开关电源回路太长。
- 总线把一个电阻圈在中间出不去。

这些问题在布局阶段其实都能算出来（见 [资料/V1.1实战经验总结.md](资料/V1.1实战经验总结.md)）。

另一个问题是：现有 skill 的规则大多是写检查器的人定的，不一定是好板子实际的做法。死守这些规则，会把板子布得又空又大。

## 思路

1. **规则从好板子里学。** 收集别人已经做出实物、被大量复刻的板子，从嘉立创 EDA 里读出坐标，统计它们实际怎么布。只有电气上有依据的才算硬规则，其他按"密度档位"给默认值。
2. **布局阶段就检查能不能布通。** 每改一版布局，先在网格上粗布一遍，算交叉、拥堵、绕远。超过阈值就改布局，不进入正式布线。
3. **AI 用代码算坐标，写进嘉立创 EDA。** 不手画，不交给自动布线器。写入之前，先在本地沙盘把新加的线和所有已有对象两两查间距，检查没通过就不写入。
4. **用三种考试验证规则。**
   - 好板子不该报错（测误报）。
   - 要能查出 V1.1 初版的已知问题。
   - 只给原理图和板框，让流程自己复现一块好板子，再和原板对比。

## 整体流程

```
0 需求 → 1 方案 → 2 原理图 → 3 布局 → 4 布线 → 5 收尾
  ①        ②        ③         ④        ⑤        ⑥     ← 每个阶段用户看图回"确认"
                               ↑        │
                               └ 布不通，带着原因退回 ┘
```

各阶段详情见 [整体流程草稿.md](整体流程草稿.md)。规则分四层（输入准备 / 布局期可布线性 / 生成规则 / 验收），见 [布线规则框架.md](布线规则框架.md)。

## 当前进度

| 部分 | 状态 |
|---|---|
| 布线规则框架 | v0.1，已用好板分析修订 |
| 好板分析 | ESP-SparkBot 4 个专题（摄像头扇出、DC-DC/USB、音频 AGND、成束线），见 [好板分析-01](好板分析-01-SparkBot与实战派.md)；另有 6 块 2 层板的密度档位统计，见 [好板分析-02](好板分析-02-六块2层板与密度档位.md)；第三批 98 块分 8 类逐组学，第 1a 组（无线整机 10 块）学了板边器件、天线、安装孔、布线方向，见 [好板分析-03](好板分析-03-第三批分类与第1类无线整机.md) |
| 粗布检查 `coarse_route.py` | v0.1，考试 1、2 已通过，见 [粗布工具-考试01](粗布工具-考试01.md) |
| 引脚交叉检查 `cross_all.py` | v0.1，能查出 V1.1 初版的问题 |
| 布局检查 `layout_checks.py`（R1-3 扇出预留、R1-5 扇出顺序、R1-6 去耦就近、R1-7 开关回路、R1-9 差分线切板） | v0.1，好板 0 误报，能查出 V1.1 第 15、19、23 步的问题 |
| 被圈住检查 `coarse_route.py --seq`（R1-4） | v0.1，能查出 V1.1 第 26 步的 I2C 多次打孔 |
| R1-8 分区（天线净空、开关节点远离敏感电路） | v0.1 |
| **第 1 层总入口 `layer1_check.py`** | 一条命令跑完 R1-1…R1-9，给出“能否进入布线”；**第 1 层完成** |
| **布线生成 `route_gen.py`（第 2 层）** | v0.1：顶竖底横、135° 拐角、出线走廊对准焊盘中心、本地间距检查后才写入。V1.1 副本（C8 左移 0.5 mm）布通 120/120 写进 EDA，EDA DRC 0 条，寻呼机布通 104/107，本地间距问题 0；布不通会列出挡路的器件 |
| 原理图生成、布局 | 未开始 |

完整目标和验收标准见 [目标验收表.md](目标验收表.md)。

## 目录

| 路径 | 内容 |
|---|---|
| `布线规则框架.md` | 四层规则框架；每条规则标明来源（电气依据 / 好板统计 / 踩坑） |
| `整体流程草稿.md` | 6 阶段流程和用户已定的决定 |
| `好板子候选清单.md` | 训练用的好板子（立创开源广场、芯片厂商官方板） |
| `好板分析-01-…md` | SparkBot 与实战派的数据分析 |
| `好板分析-03-…md` | 第三批 98 块的分类和第 1 类无线整机结论 |
| `好板分析-04-…md` | 第 2 类电源与电池：开关节点、散热焊盘、电源线宽 |
| `好板分析-05-…md` | 第 3 类 USB：差分线线宽间距、等长、ESD |
| `好板分析-06-…md` | 第 4 类单片机：晶振、主控去耦、主控出线 |
| `好板分析-07-…md` | 第 5 类模拟；全部好板的地平面、模拟地怎么分 |
| `好板分析-08-…md` | 第 6 类入门数字：极低密度板、直插芯片去耦 |
| `好板分析-09-…md` | 第 7 类比赛题：USB 差分线不严格等长 |
| `好板分析-10-…md` | 第 8 类异形与工艺板；全部好板的走线离板边 |
| `好板学习问题汇总.md` | 每组学到的遗留问题，学完全部分类后统一解决 |
| `好板与手册不一致记录.md` | 好板做法和手册要求不一样的地方，先记录，等用户决定 |
| `粗布工具-考试01.md` | 粗布工具说明和第一次考试结果 |
| `脚本/` | EDA 桥接、数据导出、统计、出图、检查工具 |
| `好板数据/` | 分析截图；作者自己的 V1.1 板子数据（`xiaozhike-v1.1.json`） |
| `粗布结果/` | 粗布输出图和数据 |
| `布线结果/` | 布线生成器的输出图、数据、报告和 EDA 写入脚本 |
| `测试/run_tests.py` | 可运行的测试案例 |
| `资料/` | 立项前的 V1.1 实战经验总结 |

## 快速开始

需要 Python 3.10+：

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install shapely matplotlib numpy

# 测试案例（T1–T3、T6–T8 用仓库自带的 V1.1 数据，离线可跑；T4、T9 需要自行导出第三方好板）
python 测试/run_tests.py
# 加上真实接入嘉立创 EDA 的案例（T5）
python 测试/run_tests.py --eda

# 第 1 层总检查（布局交给布线前跑这一条）
python 脚本/layer1_check.py 好板数据/xiaozhike-v1.1-初版布局.json out/l1 --tier=low --remap=粗布结果/v11-初版引脚.json

# 单独使用
python 脚本/cross_all.py 好板数据/xiaozhike-v1.1.json --remap=粗布结果/v11-初版引脚.json   # 引脚交叉
python 脚本/coarse_route.py 好板数据/xiaozhike-v1.1.json out/v11 --tier=low                 # 粗布，出 out/v11.png
python 脚本/bundle_pcb.py 好板数据/xiaozhike-v1.1.json                                     # 斜线、成束统计
python 脚本/layout_checks.py 好板数据/xiaozhike-v1.1-初版布局.json --tier=low                # 开关回路、扇出预留、扇出顺序
python 脚本/route_gen.py 好板数据/xiaozhike-v1.1.json out/v11-布线 --tier=low                # 第 2 层：从零布线，出图和报告（加 --write 才写入 EDA）
```

## 怎么接入嘉立创 EDA

- 用的是嘉立创 EDA 专业版。通过 [easyeda-api-skill](https://github.com/easyeda/easyeda-api-skill) skill 自带的 WebSocket 桥接扩展，在 EDA 宿主里执行 JS，调用官方扩展 API（`eda.pcb_Primitive*`、`eda.dmt_*`）读写工程。
- `脚本/eda.sh`：把一段 JS 发给桥接（本机 `localhost:49620/execute`）。
- `脚本/dump.sh <pcbUuid> <out.json>`：打开指定 PCB，运行 `dump_pcb.js`，导出线、圆弧、过孔、焊盘、器件、铺铜和网络类。单位是 mil，脚本里统一换成 mm。
- 学习别人的板子：先在立创开源广场把工程克隆进自己的账号，再用 `dump.sh` 导出。

## 数据和版权

- 第三方开源板子（ESP-SparkBot、立创·实战派）的原始坐标数据**不随仓库发布**，版权归原作者。仓库里只有我们的统计结果和分析截图，并注明了来源。要复现，请在嘉立创 EDA 里克隆原工程后自行导出。
- 来源链接见 [好板子候选清单.md](好板子候选清单.md)。

## 致谢

- [ESP-SparkBot](https://oshwhub.com/esp-college/esp-sparkbot)（乐鑫）
- [立创·实战派 ESP32-S3](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-shi-zhan-pai-esp32-s3-kai-fa-ban)（立创）
- [Moji 2.0](https://oshwhub.com/movecall/moji2)、[ESP32-S3 游戏掌机](https://oshwhub.com/chaeng/project_jofcnupz)、[EDA-Pager](https://oshwhub.com/course-examples/eda-pager)、[立创插件版小智](https://oshwhub.com/li-chuang-kai-fa-ban/ji-yu-li-chuang-kai-yuan-lan-ya-mo-zu-de-xiao-zhi-ai-dui-hua-ji-qi-ren)、[觉之瞳](https://oshwhub.com/flanker-e/jue-zhi-tong-esp32)
- 参考 skill：`low-power-iot-hardware-design`（MIT）
- 嘉立创 EDA 桥接：[easyeda-api-skill](https://github.com/easyeda/easyeda-api-skill)
