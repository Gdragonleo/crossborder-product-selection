# 标准数据契约与外部平台接入指南

本 Skill 与任何具体付费软件解耦。无论你使用免费官方接口，还是合规导出的第三方选品工具数据，只需整理成以下标准 JSON / CSV 放到 `$SELECT_HOME`（默认 `~/crossborder-select`）对应路径即可驱动全套脚本。

## 1. 第一层：海关月度数据

### 1.1 导出国月度出口 CSV（`$SELECT_HOME/customs/cn-export-*.csv`）

支持 UTF-8（含 BOM）或 GBK 编码，至少 6 列（表头可中英文）：

| 列序 | 含义 | 示例 |
| --- | --- | --- |
| 0 | 年月（`YYYYMM`） | `202510` |
| 1 | 2 位 HS 章编码 | `85` |
| 2 | 商品章名（仅展示） | `电机、电气设备` |
| 3 | 贸易伙伴编码（在脚本 `CN_CODE` 或 `customs_map.json` 映射） | `502` |
| 4 | 伙伴名称（仅展示） | `美国` |
| 5 | 出口金额（美元，可带逗号） | `128540000` |

### 1.2 目标国总进口（`$SELECT_HOME/upper/raw/comtrade-ag2/*.json`）

- 直接运行 `python3 -I scripts/layer1_customs.py fetch-imports --start 202401` 即可从 UN Comtrade 公开预览接口拉取（无需账号）。
- 不向联合国报关的市场可运行 `fetch-mirror` 自动拉取主要供货国出口拼接镜像。

---

## 2. 第二层：跨国二级销量与国情参数

放置在 `$SELECT_HOME/layer2-input/`：

1. **`country_profile.json`**：各国驱动量、平台网购份额、人均 GDP、渠道失真列表、参照国列表（可直接从 `examples/` 拷贝后按最新数据维护）。
2. **`l2_crosswalk.json`**：将不同国家站点的二级类目英文/本地名归并到统一分析组：
   ```json
   {
     "l1_alias": {"Auto & Moto": "Automotive"},
     "groups": {
       "Automotive": {
         "车内收纳": {"美国": ["Organizers"], "英国": ["Car Organizers"], "墨西哥": ["Organizadores"]}
       }
     }
   }
   ```
3. **各站月度销量 CSV（`$SELECT_HOME/layer2-input/monthly-<YYYY-MM>/l2-<市场>.csv`）**：
   必备列：`l1`（一级类目）、`l2`（二级类目）、`units`（月销量，`<5` 自动按 0 处理）。

---

## 3. 中间桥：需求与样子词表（`$SELECT_HOME/taxonomy/`）

- **`needs.json`**：
  ```json
  {
    "needs": [
      {"id": "N01", "name_zh": "户外便携照明", "category_ref": "cat_outdoor_light"}
    ]
  }
  ```
- **`forms.json`**：
  ```json
  {
    "exclude_patterns": ["\\bbattery only\\b", "\\breplacement bulb\\b"],
    "forms": [
      {
        "id": "F01",
        "need": "N01",
        "name_zh": "磁吸露营灯",
        "all": ["\\bcamp", "\\b(magnetic|magnet)\\b"],
        "none": ["\\bstring light\\b"]
      }
    ]
  }
  ```
- **`forms-add.jsonl`**（人工或 Agent 覆写归类，后写生效）：
  ```json
  {"id": "SKU-1001", "form": "F01", "by": "reviewer"}
  ```
- **`gates.json`**（合规与商业硬门槛）：
  ```json
  {
    "F01": {
      "ip": "过",
      "banned": "过",
      "cert": "待核",
      "price_ratio": "过",
      "why": {"cert": "含锂电池需核 UN38.3 与 MSDS"}
    }
  }
  ```

---

## 4. 下层三线输入

### 4.1 久线输入（`$SELECT_HOME/jiu/input/<需求ID>-<来源>.json`）

```json
{
  "need": "N01",
  "source": "platform_a",
  "fetched_at": "2026-10-31",
  "monthly": [
    {"month": "2024-10", "sales": 42000},
    {"month": "2024-11", "sales": 43800}
  ],
  "old_products": [
    {"id": "P001", "listed": "2024-03-10", "last_month_sales": 1250}
  ]
}
```
可选 `$SELECT_HOME/jiu/reasons.json`：`{"N01": "会持续", "N02": "一时的"}`。

### 4.2 早线每日榜单（`$SELECT_HOME/snapshots/<YYYY-MM-DD>/daily-rank.jsonl`）

每行一条商品快照（JSONL）：
```json
{"period_date": "2026-10-20", "product_id": "SKU-1001", "title": "Magnetic Camping Lantern Rechargeable", "shop_name": "CampHub", "sales": 320, "price": "$19.99", "rating": 4.2, "review_count": 28, "fetched_at": "2026-10-20T22:00:00"}
```

### 4.3 深线差评打标与毛病清单

- **每日打标（`$SELECT_HOME/snapshots/<YYYY-MM-DD>/review-tags.jsonl`）**：
  ```json
  {"product_id": "SKU-1001", "title": "Magnetic Camping Lantern", "stars": 2, "who": "露营新手", "scene": "夜间帐篷内", "why_buy": "轻便磁吸", "complaint_code": "F01-01", "complaint": "Magnet slides off steel pole easily", "wish": "更强磁铁或带挂钩"}
  ```
- **毛病清单（`$SELECT_HOME/taxonomy/flaws-<样子ID>.json`）**：
  ```json
  {
    "form": "F01",
    "items": [
      {
        "code": "F01-01",
        "name": "磁吸吸力不足易滑落",
        "how_to_spot": "买家抱怨吸附不牢、容易滑掉",
        "fix": "能改",
        "fix_why": "更换 N52 钕磁铁并增加防滑硅胶垫，小厂贴牌可直接改配",
        "multi_sku": false,
        "quotes": ["...", "...", "..."]
      }
    ]
  }
  ```

---

## 5. 爆卖回测池（`$SELECT_HOME/boom/pool.jsonl`）

每行一个细分品类及其逐月销量：
```json
{"id": "C001", "en": "Camping Lanterns", "zh": "露营灯", "group": "outdoor", "monthly": [["2024-01", 12000], ["2024-02", 12500]]}
```

---

## 6. 确认台决策记录（`$SELECT_HOME/confirm/decisions.jsonl`）

```json
{"at": "2026-10-25T10:00:00", "form": "F02", "decision": "不做", "levels": {"jiu": 1, "early": 1, "deep": 1}, "note": "同质化高"}
```
支持 `做`（移入已选）、`不做`（30 天冷却，除非期间某线升级）、`撤回`（恢复待选）。
