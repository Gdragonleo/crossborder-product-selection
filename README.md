# crossborder-product-selection

**不跟热款，只看趋势**：一套面向 AI Agent 与跨境选品团队的开源双层趋势选品 Skill（方法论 + 确定性统计脚本 + 结账自进化闭环）。

热销榜是滞后的结果——等你看到一款商品冲上榜单前排时，往往已经挤满了同质化卖家。本 Skill 把选品拆解为**「宏观找趋势方向 → 中间拆需求与产品形态 → 微观三线量化打分 → 硬门槛合规拦截 → 独立爆卖概率回测 → 事后结账迭代」**的工程化流水线，让 AI Agent 负责语义归类、差评打标与国情研判，把趋势检验、置信区间与加权排序交给可复现的确定性脚本完成。

## 架构总览

```mermaid
flowchart TD
    A["输入：目标市场池 + 贸易/平台数据"] --> B

    subgraph L1["上层：发现趋势方向（不看成本，只看需求与缺口）"]
        B["第一层 · 海关双边增长<br/>导出国出口 + 目标国总进口（含镜像）<br/>STL 去季节 + Mann-Kendall + 12月同比"]
        C["第二层 · 国情与人均GDP折算<br/>平台销量 ÷ 平台份额 ÷ 驱动量 ÷ 人均GDP比<br/>对比参照国 < 0.5 → 标「会长候选」"]
        D["国情底表（12项）+ 能不能卖判定<br/>还没人来(能卖) / 来不了 / 人家不要 / 说不清"]
        B --> C --> D
    end

    D --> E["中间桥 · 拆方向<br/>Direction → Need(需求) → Form(产品样子)<br/>建立 taxonomy/{needs,forms}.json"]

    subgraph L2["下层：三线并行量化筛选（40 / 30 / 30）"]
        F["久线 40% · 能卖多久<br/>24月+ STL+MK<br/>常青(2) / 季节·太新(1) / 衰退·一阵风(0)"]
        G["早线 30% · 谁刚冒头<br/>剔降价冲量 + 7日对数坡度/MK/连续确认<br/>+ 新品判定 + 拥挤度 → 2 / 1 / 0"]
        H["深线 30% · 痛点机会<br/>1-3星差评去物流 + Wilson 95% 区间<br/>集中能改(2) / 都好·说不清(1) / 改不了(0)"]
        E --> F & G & H
    end

    F & G & H --> I["合并打分 + 合规硬门槛一票否决<br/>总分 = 久×20 + 早×15 + 深×15<br/>硬门槛：IP / 禁售 / 认证 / 3倍毛利比"]
    E -.-> J["独立爆卖概率模型<br/>相对同比连续3月≥2 → 先兆回测<br/>高 / 中 / 低三档 + 漏判清单"]
    I & J --> K["Top N 选品确认台<br/>单需求限3卡 · 否决30天冷却"]
    K --> L["闭环结账（14天 / 28天 / 月度）<br/>Wilson区间检验准度 · 两期不达标自动退版"]
    L -.->|校准权重与方法卡| L2
```

> **轻启动快路径**：如果你只想快速验证小品类，可以直接跳过上层，走「盯海外短视频/电商日榜（近 7 天在榜 ≥ 4 天 + 近 3 天续涨 + 评论 ≤ 50）→ 回主流电商平台翻 1–3 星差评 → 跑早线/深线/合并」的轻量路径。

## 它做什么，不做什么

**做的**

- 提供可直接供 Claude Code、Codex、Cursor、Antigravity 等 AI Agent 学习的 `SKILL.md` 与 5 份方法参考卡。
- 提供纯 Python / 标准统计栈脚本：涵盖海关双边趋势、国情驱动量缺口、词表归类、久线、早线、深线、合并打分、爆卖概率回测与结账验证。
- 内置 `init_demo.py`，不依赖任何付费账号即可生成一套完整脱敏合成数据，一键跑通全部 9 个模块。
- 用统计置信区间（Mann-Kendall、Theil-Sen、Wilson 95% 区间）替代拍脑袋阈值，并用事后结账机制验证方法本身准不准。

**不做的**

- 不内置任何付费电商选品工具的爬虫、账号、Cookie 或破解脚本。数据源采用开放标准 JSON/CSV 契约，你可接入 UN Comtrade 免费接口，或将自己合规导出的表格/快照喂给脚本。
- 不替你自动下单、自动发询盘、自动上架或做法律合规担保。最终定品、知识产权排查与认证审核必须由负责人拍板。
- 不把业务数据写进仓库目录；所有原始快照与输出报告默认隔离在仓库外的 `SELECT_HOME`（缺省 `~/crossborder-select`）。

## 安装（让你的 Agent 学会并使用）

本仓库本身就是一个符合开放 Agent Skills 规范的技能包（入口为 `SKILL.md`）。

### 方式一：运行安装脚本（推荐）

```bash
git clone https://github.com/Gdragonleo/crossborder-product-selection.git
cd crossborder-product-selection
chmod +x install.sh

# 安装到当前用户的 Claude Code + 通用 .agents/skills（支持 Codex / Antigravity 等）
./install.sh --target all

# 或仅安装到指定 Agent / 指定项目目录
./install.sh --target claude
./install.sh --target codex
./install.sh --target cursor --project /path/to/your-project
```

### 方式二：手动克隆到 Agent 的 skills 目录

| AI 编程助手 / Agent | 全局安装路径 | 项目级路径 |
|---|---|---|
| Claude Code | `~/.claude/skills/crossborder-product-selection/` | `<repo>/.claude/skills/crossborder-product-selection/` |
| Codex / Antigravity / 通用 Agents | `~/.agents/skills/crossborder-product-selection/` | `<repo>/.agents/skills/crossborder-product-selection/` |
| Cursor | 克隆至 `<repo>/.agents/skills/...` 并配合 `.cursor/rules/` | 同左 |

```bash
git clone https://github.com/Gdragonleo/crossborder-product-selection.git \
  ~/.claude/skills/crossborder-product-selection
```

> 手动克隆到 skills 目录后不用再跑 `install.sh`。

安装完成后，直接对你的 Agent 说：
> 「学习 `crossborder-product-selection` 技能，先用合成数据跑一遍演示，再帮我给 `<目标品类>` 搭建 `<目标市场>` 的趋势选品表。」

## 运行依赖

- Python 3.10+
- 核心统计模块（`stats_lite.py`、`layer2_gap.py`、`early_line.py`、`deep_line.py`、`merge_score.py`、`boom_forecast.py`、`settle.py`）仅需标准库。
- `layer1_customs.py` 与 `jiu_line.py` 在处理满 24 个月的逐月数据时，需要 `numpy` 与 `statsmodels` 执行 STL 季节分解（未安装时会自动降级提示）：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

> 所有脚本均推荐使用 `python3 -I`（隔离模式）执行，请将依赖安装在对应虚拟环境中，不要使用 `pip install --user`。

## 1 分钟快速体验（脱敏合成演示）

无需任何外部账号，直接用合成数据一键跑通全部 9 个模块并输出 Markdown 报告：

```bash
export SELECT_HOME=~/crossborder-select-demo
python3 -I scripts/init_demo.py --run-all
```

跑完后查看 `$SELECT_HOME/` 下生成的各类分析报告：
- `layer1/`：海关双边趋势报告
- `layer2/`：国情 × 人均 GDP 折算「会长」机会表
- `jiu/`、`early/`、`deep/`：三条线独立分级报告
- `merge/`：综合排序 Top N 确认台与硬门槛拦截状态
- `boom/`：爆卖概率三档回测与漏判清单
- `settle/`：早线事后结账检验报告（合并打分结账需 28 天后另跑）

完整步骤、数据格式与命令见 [SKILL.md](SKILL.md) 及 `references/` 目录。

## 数据存放与隐私边界

- 所有业务输入、原始快照与输出报告统一存放在 `SELECT_HOME`（默认 `~/crossborder-select`），权限设为仅当前用户读写（`0700`/`0600`），不会污染代码仓库。
- 接入第三方商业数据时，请遵守对应平台服务条款，避免越权高频抓取。

## 免责声明

本工具仅提供统计分析与选品决策辅助。跨境贸易涉及知识产权（专利/商标/版权）、目标国产品安全认证、税务与海关法规，实际立项、采购与上架前请结合官方规则与专业顾问进行核验。

## 许可证

[MIT](LICENSE)
