---
name: crossborder-product-selection
description: 跨境电商双层趋势选品 Skill（不跟热款，只看趋势）：先由上层通过海关双边增长与国情/人均GDP驱动量折算发现高潜力「市场×方向」，拆成需求与产品样子词表，再由下层久线(40%)/早线(30%)/深线(30%)并行量化打分、叠加合规硬门槛与独立爆卖概率回测，生成 Top N 选品确认台，并通过 14/28 天事后结账校准方法与权重。
---

# 跨境电商双层趋势选品 Skill

用于指导 AI Agent 与选品负责人从零搭建、运行并迭代一套「数据驱动、统计防误判、可结账验证」的跨境趋势选品工作流。

## 核心思想与两条路径

**核心原则**：热销榜是滞后的结果，追热款容易扎堆价格战；真正的机会藏在**宏观供需缺口、刚起势的早期曲线、以及差评里可工程化改进的产品痛点**中。

1. **完整双层路径（适合寻找新市场或新大类方向）**：
   上层发现方向（海关双边增长 → 国情驱动量折算 → 能不能卖） → 中间拆方向（需求 + 产品样子词表） → 下层三线并行（久线 + 早线 + 深线） → 合并打分 + 硬门槛 + 爆卖概率 → Top N 确认台 → 事后结账。
2. **快速日榜路径（适合轻启动个人卖家或已锁定垂直品类）**：
   先建立该品类的需求/样子词表 → 连续采集 7 天以上短视频/电商日榜（盯近 7 天在榜 ≥ 4 天、近 3 天续涨、评论 ≤ 50 的刚露头款）→ 去主流电商平台采集 1–3 星差评并打标 → 直接跑早线 + 深线 + 合并打分与硬门槛拦截。

## 环境与目录约定

- **工作数据根**：通过环境变量 `SELECT_HOME` 指定，缺省为 `~/crossborder-select`（严禁将真实商业数据放进 Skill 仓库目录）。目录结构如下：
  - `customs/`：导出国海关按月出口 CSV（如 `cn-export-*.csv`）
  - `upper/raw/comtrade-ag2/` 与 `comtrade-mirror/`：UN Comtrade 公开贸易 JSON
  - `layer2-input/`：目标国各二级类目销量 CSV、跨站点类目对照表 `l2_crosswalk.json` 与国情参数 `country_profile.json`
  - `taxonomy/`：`needs.json`（需求表）、`forms.json`（产品样子与正反正则规则）、`form-assign.json`、`forms-add.jsonl`、`gates.json`（硬门槛）、`flaws-<样子ID>.json`（毛病清单）
  - `snapshots/<YYYY-MM-DD>/`：每日榜单 `daily-rank.jsonl` 与结构化差评打标 `review-tags.jsonl`
  - `jiu/input/`：各需求 24 个月以上逐月销量 JSON（支持多源互核）及 `reasons.json`
  - `boom/pool.jsonl`：回测类目池逐月销量
  - `confirm/decisions.jsonl`：负责人在确认台点击「做 / 不做 / 撤回」的记录
  - `layer1/`, `layer2/`, `jiu/`, `early/`, `deep/`, `merge/`, `boom/`, `settle/`：各阶段自动产出的 `.json` 与 `.md` 报告
- **运行脚本**：全部位于 `scripts/` 下，统一用 `python3 -I scripts/<脚本名>` 运行（带 STL 季节分解的脚本需环境中已安装 `numpy` 与 `statsmodels`）。
- **参考文档**（按需加载）：
  - 算法公式与参数出处：[references/methodology.md](references/methodology.md)
  - 全链路数据契约与外部平台接入法：[references/data-schemas.md](references/data-schemas.md)
  - 12 项国情底表模板：[references/country-profile-template.md](references/country-profile-template.md)
  - 深线毛病起草与三选一判定卡：[references/flaw-judging-guide.md](references/flaw-judging-guide.md)
  - 多平台合规硬门槛清单：[references/compliance-gates.md](references/compliance-gates.md)

## 七步标准执行流程

以下命令在技能安装目录下执行，或写成 `<skill_dir>/scripts/...`。

| 步骤 | 做什么（人机分工） | 关键命令 / 产物 |
| --- | --- | --- |
| **Step 0 演示热身** | 首次使用时用合成数据跑通全链路，核对环境与报告格式 | `python3 -I scripts/init_demo.py --run-all` |
| **Step 1 上层·第一层（海关双边增长）** | 拉取目标国 UN Comtrade 2 位章月度总进口（不报关国拼镜像），结合导出国按月出口 CSV，满 24 月做 STL 去季节 + Mann-Kendall（`p<0.10`）+ 12 月同比 `>0`，筛出「双边同涨信号」 | `python3 -I scripts/layer1_customs.py fetch-imports --start 202401`<br>`python3 -I scripts/layer1_customs.py analyze` |
| **Step 2 上层·第二层（国情与人均 GDP 折算）** | 将目标国各二级类目销量换算到全国口径、除以驱动量（保有量/宠物数/人口）并按人均 GDP 折算为基准国水平；比所有参照国都 `< 0.5` 且非渠道失真品类 → 标「会长（候选）」，并填 12 项国情底表判「能不能卖」 | `python3 -I scripts/layer2_gap.py analyze --month 2026-10 --base 2025-10` |
| **Step 3 中间桥·拆方向** | 定好「市场 × 方向」后，由 Agent 与负责人把大类拆成 ≤20 个核心需求（Need）和若干产品样子（Form），编写 `taxonomy/needs.json` 与 `forms.json`，对每日榜单商品执行自动归类与待补复核 | `python3 -I scripts/taxonomy_forms.py init`<br>`python3 -I scripts/taxonomy_forms.py missing`<br>`python3 -I scripts/taxonomy_forms.py stats` |
| **Step 4 下层·三线并行筛选** | **久线（40%）**：24 月+ 逐月销量判常青/季节性/衰退/一阵风（多源不一致取低档）；<br>**早线（30%）**：剔除降价冲量（跌价 ≥20%），用 7 日对数 Theil-Sen（≥5%/天）+ MK（`p<0.10`）+ 5/7 天连续确认 + 新品/拥挤度定级；<br>**深线（30%）**：差评去物流，用 Wilson 95% 区间对照 60% 线找集中毛病，按「能改=2、都好/说不清=1、改不了=0」定级 | `python3 -I scripts/jiu_line.py`<br>`python3 -I scripts/early_line.py`<br>`python3 -I scripts/deep_line.py` |
| **Step 5 合并打分 + 合规硬门槛** | 总分 = `久×20 + 早×15 + 深×15`（满分 100，缺项记 0 并标缺）；硬门槛（IP/禁售/认证/售价≥拿货价 3 倍）任一「不过」直接拦截，查不到标「待核」不挡；同需求限 3 卡，否决款 30 天冷却；输出 Top N 确认台 | `python3 -I scripts/merge_score.py` |
| **Step 6 爆卖概率预测（独立方法卡）** | 基于大类目池定义「爆卖线」（相对同比连续 3 个月 ≥2），用先兆（如 S1 动量：近 2 月相对同比 ≥1.5）回测未来 3 个月爆卖概率与基础概率，输出高/中/低三档及月度漏判清单 | `python3 -I scripts/boom_forecast.py events`<br>`python3 -I scripts/boom_forecast.py tiers`<br>`python3 -I scripts/boom_forecast.py misses` |
| **Step 7 闭环结账与迭代** | 早线在 14/28 天后、合并打分在 28 天后，用 Wilson 95% 置信区间回测「判涨/高分 vs 判不涨/低分」真实表现；区间不重叠才认显著；连续 2 期不达标回退方法卡，调权每次 ≤5 分并由负责人确认 | `python3 -I scripts/settle.py early --asof YYYY-MM-DD --horizon 14`<br>`python3 -I scripts/settle.py merge --asof YYYY-MM-DD --horizon 28` |

## Agent 扮演的精确角色

1. **AI 做什么（语义与综合判断）**：
   - 将异构平台类目对齐到统一 `l2_crosswalk.json`，标注置信度供负责人复核。
   - 依据真实商品标题起草 `needs.json` 与 `forms.json` 正则词表，归类 `missing` 列表中的待定商品。
   - 阅读 1–3 星差评原话，剥离物流/售后问题，提炼「谁用、何场景、为何买、不满代码、希望改进」写入 `review-tags.jsonl`。
   - 对跨 ≥2 个商品、≥5 条差评的高频痛点起草 `flaws-<form>.json`，并按 [references/flaw-judging-guide.md](references/flaw-judging-guide.md) 给出「能改 / 改不了 / 说过头」判断与工程改法。
   - 填报 12 项国情底表，对机会格给出「还没人来 / 来不了 / 人家不要 / 说不清」定性与出处链接。
2. **脚本做什么（确定性计算与统计检验）**：
   - 所有趋势检验（STL + Mann-Kendall + Theil-Sen）、置信区间（Wilson 95%）、人均 GDP 折算、降价冲量剔除、加权排序、冷却去重与结账验证一律由 `scripts/*.py` 执行，**禁止 Agent 凭感觉心算或手编分数**。

## 验收判据

- **数据可追溯**：所有判断均有对应的 `SELECT_HOME` 输入快照路径、抓取日期和来源标注；缺数据的项统一标 `缺` 或 `UNKNOWN`，绝不编造。
- **反作弊校验**：早线必须先剔除降价冲量款；深线进清单的毛病必须来自 ≥2 个不同商品且 0 物流差评；久线多源冲突时从严取低档。
- **门槛分离**：合规硬门槛（IP、禁售、认证、3 倍售价比）严禁折算进打分公式，只作拦截门。
- **闭环可验证**：确认台输出前，脚本退出码均为 `0`；达到结账窗口后必须跑 `settle.py` 输出新旧方法对照区间。

## 已知局限

- 海关 2 位 HS 章颗粒度较粗，跨多个一级类目的章节会标注「混」，需进一步核查 4 位/6 位 HS 码。
- 各国平台网购份额与部分驱动量指标常含行业估算值，输出会显式标注「估」，仅用于跨国相对排序，不可当作绝对市场规模。
- 爆卖概率在历史起爆事件极少（<10 次）时置信区间较宽，仅支持单先兆观察，不可强行拟合多因子黑盒模型。
- 初始阈值（如早线日涨 5%、深线 60% 集中线、久线 40% 季节回落）均为经验初值，必须依靠 `settle.py` 随业务数据逐步校准。

## 规矩

1. **只用合规数据源**：严禁绕过平台反爬机制、破解接口或保存他人明文账号密码；需要登录查看的平台由负责人或合规导出工具导出标准 CSV/JSON 后交脚本分析。
2. **数据与代码分离**：所有商业选品数据、毛病库、决策记录只放 `SELECT_HOME`，不进 Git 仓库。
3. **结论前先亮短处**：向负责人汇报选品结果时，必须同步列出缺失数据、估算项与待核硬门槛。
4. **最终决策归人**：AI 只出候选取舍依据与待审确认台，开品、打样、备货、资质办理与广告预算必须由负责人最终确认。
