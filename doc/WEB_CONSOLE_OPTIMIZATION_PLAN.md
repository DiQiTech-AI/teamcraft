# TeamCraft Web 运行台优化方案

> **文档状态**：已确认核心口径 · 方案落盘版（待启动排期）  
> **基准基线**：`main @ 383bca6`（2026-12-24）  
> **主改造界面**：Next 项目运行台（`teamcraft/api/web/next/`）；经典控制台（`teamcraft/api/web/`）保持只读/兼容稳定，不重绘。

---

## 一、需求确认与口径锁定

结合前期讨论，本轮 Web 运行台优化已确认以下 4 项核心口径：

1. **界面风格专业化**：以成熟企业级研发运维后台标准重构 Next 项目运行台的视觉系统、布局骨架与核心交互组件。
2. **首页大盘图形化实时监控**：在首页总览通过交互式实时图形（纯内联 SVG 拓扑）展示当前成员的运行状态及成员之间的派工/任务依赖关系，并接入 SSE 实时状态联动。
3. **配置可视化与读写管理**：
   - **「efficient」口径锁定**：明确指模型的 **推理强度（`reasoning_effort`）**，如 `low` / `medium` / `high` / `xhigh`（未知或未配置时如实显示 `unconfigured / unavailable`，绝不伪造）。
   - **可选模型列表**：直接读写项目级 `.teamcraft/routes.json`，严格复用既有 `model-prices` 的只读模式隔离、乐观锁与幂等原子写契约。
   - **角色默认模型与推理强度预设**：支持为 **6 个标准角色（含新增产品化设计角色 `Design`）** 维护默认模型与 `reasoning_effort` 预设（落地 `.teamcraft/role_presets.json`）。
4. **成员角色标识名称统一**：消除当前 `developer / designer / tester`（带 `-er`）与 `ceo / cto / doc`（不带 `-er`）混用导致的视觉不齐，在 UI 与配置层统一采用无 `-er` 的简短职能标识，同时对历史 SQLite 记录与 CLI 参数保持 100% 向后兼容。

---

## 二、成员角色标识统一规范（零破坏兼容设计）

### 2.1 统一后的 6 大标准角色（+ `custom` 兜底）

现有 `teamctl.py` 的内置角色为 `("ceo", "cto", "developer", "designer", "tester", "custom")`，其中 `designer` 已有 `.opencode/agents/herdr-designer.md`，但命名上存在“有的带 `-er`、有的不带 `-er`”的不一致，且文档角色此前只能临时挂在 `custom` 下。

本方案统一为 **无 `-er`、等宽感强的 6 个标准职能标识**：

| 统一标识（Canonical / 配置 Key） | UI 英文徽标 | UI 中文名 | 核心职责定位 | 历史 DB / CLI 兼容映射 | 对应 OpenCode Profile |
| --- | --- | --- | --- | --- | --- |
| `ceo` | **CEO** | 项目总控 | 需求分析、规划拆分、派工协调、审核与最终交付决策 | `ceo` | `herdr-ceo.md` |
| `cto` | **CTO** | 架构设计 | 架构方案、技术风险、安全红线与边界评审 | `cto` | `herdr-cto.md` |
| `dev` | **Dev** | 研发实现 | 归属范围内的代码实现、修复与单元测试 | `developer` ↔ `dev` | `herdr-developer.md` |
| `design` | **Design** | 产品设计 | 界面风格、交互流程、视觉规范、信息架构与设计资产 | `designer` ↔ `design` | `herdr-designer.md` |
| `test` | **Test** | 测试验收 | 独立只读审计、回归测试、复现与验证证据 | `tester` ↔ `test` | `herdr-tester.md` |
| `doc` | **Doc** | 文档同步 | `PROGRESS`、`CHANGELOG`、评审报告与验收文档同步 | 新增标准角色（兼容历史文档型 `custom`） | `herdr-custom.md`（或新增 `herdr-doc.md`） |
| `custom` | **Custom** | 自定义 | 临时专项自定义角色（需显式指定 `--responsibility`） | `custom` | `herdr-custom.md` |

### 2.2 零破坏向后兼容原则

1. **历史数据零改写**：SQLite `members.role` 与历史事件中的 `developer / designer / tester` 原样保留，不执行破坏性表迁移。
2. **查询层归一化投影**：`teamcraft/query.py` 在 `project_roster` 中同时返回：
   - `role`：保持原始持久值（兼容既有 API 消费者与单测）；
   - `role_key`：归一化统一标识（`developer → dev`、`designer → design`、`tester → test`，其余原值），供 Next 界面徽标、拓扑分组与角色预设匹配。
3. **CLI 别名兼容**：`teamctl.py` 扩展支持 `--role dev | design | test | doc`，同时继续接受历史 `--role developer | designer | tester`，内部自动归一并复用既有权限/profile 映射，确保全部历史脚本与 2,500+ 自动化测试零破坏。

---

## 三、现状诊断与工程红线

| 维度 | 当前现状（`main @ 383bca6`） | 必须遵守的工程红线 |
| --- | --- | --- |
| **前端架构** | `teamcraft/api/web/next/` 为零依赖纯原生 JS/CSS（`style.css` 65 行、`relationships.js` 81 行、`app.js` 1,640 行），支持中英双语（`I18N`） | **零外部 CDN / 离线打包**（无 Google Fonts、无远程 JS/CSS），全部静态资源受 `teamcraft/api/static.py` 路径边界约束，必须通过 CI `node --check` 语法检查 |
| **实时能力** | 已有 SSE 事件流（`teamcraft/api/stream.py`）与 `roster` / `graph` / `capabilities` / `usage` / `model-prices` 接口 | 严禁前端伪造状态或将未知值渲染为 `0`；SSE 断线必须平滑降级与重连提示 |
| **配置写入安全** | `teamcraft/api/model_prices.py` 已建立成熟的只读隔离 + 乐观锁 + 幂等写范式 | 新增写 API **仅在同时提供 Query 与 Command 服务时注册**（只读模式绝不暴露写路由，遵循 §12.84 门禁）；强校验 Bearer + Origin + CSRF + `Idempotency-Key` + `expected_revision`；原子写（临时文件 + `fsync` + `os.replace`）；错误不回显路径/密钥/原始文件内容 |
| **运行态隔离** | 已运行的 Attempt 路由与模型被冻结在事件账本中 | Web 修改 `.teamcraft/routes.json` 或 `.teamcraft/role_presets.json` **绝不篡改已运行 Attempt**，仅作用于后续新路由与派发；绝不绕过云端审批、预算门禁或版本白名单 |

---

## 四、总体架构与三大核心模块设计

```text
Next 项目运行台 (teamcraft/api/web/next/)
├── 1. 专业后台设计体系 (tokens.css / style.css / layout / components)
│    ├── 暗色默认 + 浅色切换、4 级表面层级、语义状态色阶
│    ├── 左侧分组导航（监控运行 / 治理审计 / 系统配置）+ 折叠侧栏
│    ├── 顶部固定工具栏（面包屑 / 项目切换 / SSE 状态胶囊 / 刷新 / 主题 / 中英 / 令牌）
│    └── 标准化组件（紧凑 KPI、粘性筛选表格、右侧滑出详情抽屉 Drawer、Toast）
│
├── 2. 首页总览大盘 (Overview + topology.js / topology.css)
│    ├── 顶部 KPI 概览条（活跃成员 / 进行中任务 / 阻塞告警 / 今日云本地占比）
│    ├── 主画布：纯内联 SVG 实时成员状态与关系拓扑图
│    │    ├── 分层有向布局（L0 CEO → L1 核心角色 → L2+ 下游协作）
│    │    ├── 节点视觉编码（统一角色徽标 + 成员名 + 状态脉冲环 + 框架/模型/Effort 标签 + 当前任务）
│    │    ├── 双语义连线（实线=派工/pane 血缘，虚线=任务 depends_on 依赖）
│    │    └── 交互控制（默认仅活跃/切换含历史、缩放拖拽、一键适应、点击滑出抽屉、列表无障碍视图）
│    └── 辅助面板：右侧实时事件/阻塞告警流 + 底部活跃成员与关键任务速览
│
└── 3. 配置中心 (Config Center — 3 Tab 整合)
     ├── Tab 1：成员当前配置矩阵（只读事实：角色 / 状态 / 框架 / 模型 / 推理强度 Effort / 实际用量模型一致性）
     ├── Tab 2：可选模型列表 & 角色默认预设（读写：.teamcraft/routes.json + .teamcraft/role_presets.json）
     └── Tab 3：模型费用费率（整合升级既有 model-prices，维持 estimated 与严格账单 NULL 口径）
```

---

### 模块 1：界面风格专业化（成熟系统后台设计体系）

1. **Design Tokens 分层**（新建 `teamcraft/api/web/next/tokens.css`）：
   - **表面层级（Surface Hierarchy）**：`--surface-canvas`（画布底色）、`--surface-sider`（导航底色）、`--surface-card`（主卡片）、`--surface-elevated`（表头/输入框/抽屉浮层）、`--border-subtle` / `--border-strong`。
   - **状态语义色阶（Status Semantics）**：每个状态定义 `fg / bg / border` 三元组：
     - `working / active`（执行中）：青蓝脉冲
     - `idle / ready`（空闲/就绪）：中性青灰
     - `blocked / needs_human`（阻塞/需人工）：琥珀告警
     - `failed / error`（失败）：柔红
     - `completed / done`（已完成）：低饱和翠绿
     - `local` vs `cloud`：翡翠绿 vs 蔚蓝标签
   - **主题切换**：默认专业深色控制台主题，支持一键切换高对比浅色主题，持久化至 `localStorage`（仅存主题偏好，绝不存令牌）。
   - **字体与数字排版**：无衬线正文 + 等宽代码/数字（`font-variant-numeric: tabular-nums`），保障表格列宽稳定、不跳动。

2. **后台布局骨架重构**：
   - **左侧分组导航（可折叠为图标条）**：
     - **监控运行**：`总览大盘`、`成员与关系`、`里程碑与依赖`
     - **治理审计**：`事件与通知`、`用量与成本`
     - **系统配置**：`配置中心`（内含成员配置 / 可选模型与角色预设 / 模型费用；原 `prices` 路由平滑重定向至配置中心 Tab 3）
   - 侧栏底部常驻：服务模式徽标（只读 / 可写）、SSE 连接指示灯、`经典控制台 ↗`。
   - **顶部固定工具栏**：面包屑（项目名 / 页面名）+ 项目切换下拉 + SSE 状态与最后同步时间胶囊 + 刷新 + 主题切换 + 中英切换 + 连接令牌按钮。
   - **右侧滑出抽屉（Detail Drawer）**：取代当前居中 `<dialog>`，在查看成员详情、任务详情、模型编辑表单时保留主画布上下文；同时支持键盘 `Esc` 关闭与焦点管理。

---

### 模块 2：首页大盘实时图形化展示（成员运行状态与关系拓扑）

1. **首页大盘信息布局**：
   - **Row 1（KPI 状态条）**：4 张紧凑指标卡——① 活跃成员（`working / idle / blocked` 分项计数）② 任务进度（`running / ready / verifying / done`）③ 待处理告警（`needs_human + blocked + failed`，>0 高亮琥珀/红）④ 本地/云端调度概览（关联最新用量本地占比）。
   - **Row 2（核心主视图，约 70% / 30% 双栏，窄屏自动堆叠）**：
     - **左侧主画布**：**实时成员状态与关系拓扑图**（纯内联 SVG，新建 `topology.js` + `topology.css`）；
     - **右侧实时侧栏**：**实时活动与告警流**（最近 10 条关键事件 / Wake / 阻塞告警，点击可聚焦对应成员节点）。
   - **Row 3（底部速览）**：当前活跃成员精简表（直出 `角色 / 状态 / 模型 / Effort / 当前任务`）。

2. **纯内联 SVG 实时拓扑引擎设计**：
   - **自动分层有向布局（Hierarchical Layout）**：
     - **Layer 0**：`CEO` 根节点（顶部或左侧居中，双层高亮边框）；
     - **Layer 1**：直接由 `CEO` 启动（`from_pane_id == ceo.pane_id`）的成员节点，按标准角色顺序（`CTO → Design → Dev → Test → Doc → Custom`）整齐排列；
     - **Layer 2+**：多级派生或通过任务 `depends_on` 串联的下游成员；
     - **无边孤立节点**：自动排列在独立分区，避免凌乱交叉。
   - **节点卡片内容（固定宽高、防文字溢出）**：
     - 顶部行：统一角色徽标（如 `CTO` / `Dev` / `Design` / `Test` / `Doc`）+ 成员名 + 实时状态点（`working` 带 CSS 脉冲呼吸环，`blocked` 带闪烁告警外框）；
     - 中部行：紧凑运行配置标签（`codex · gpt-6.3-astra · medium` 或 `opencode · razer/qwen4-35b-a3b` + `local/cloud` 色标）；
     - 底部行：单行截断的当前任务标题与任务状态标签。
   - **关系边（双语义、贝塞尔平滑曲线 + 箭头）**：
     - **派工/组织关系（实线）**：源自 `member.from_pane_id → member.pane_id`，标注「派工」；
     - **任务依赖关系（虚线）**：源自 `graph.nodes[].depends_on` 映射到负责成员，上游 `done` 显示绿色「已满足」，未完成显示琥珀色「等待前置」。
   - **实时更新与交互**：
     - **默认仅展示活跃成员**（`phase` 非终态或最近活跃），顶部提供开关一键切换「包含历史成员（如 `completed/released`）」，防止几十个历史成员撑爆画布；
     - **悬停/点击聚焦**：高亮选中节点的直接上下游节点与连线、淡化其余节点，点击节点直接打开右侧详情抽屉；
     - **画布工具条**：放大 / 缩小 / 适应画布（Fit）/ 拖拽平移 / 切换「图形视图 ↔ 列表视图（无障碍兼容）」。
     - **SSE 增量驱动**：监听既有 SSE 流事件，防抖拉取增量 `roster` / `graph` 后原地 diff 更新 SVG 节点的 `data-state`、状态点与任务文本，不重置用户的缩放/平移视口。

---

### 模块 3：配置可视化（成员模型/推理强度 + 可选模型列表 + 角色预设）

在侧边栏设立 **「配置中心（Config Center）」**，包含 3 个标签页：

#### 3.1 Tab 1：成员当前配置总览（只读运行态事实）
- **展示字段**：
  - 统一角色徽标（`CEO / CTO / Dev / Design / Test / Doc / Custom`）与成员名
  - 运行状态（`working / idle / blocked / completed`）
  - 运行框架（`codex / agy / opencode / claude`）
  - **配置模型（`configured_model`）** + 供应商（`provider`）+ 本地/云端标记（`local / cloud`）
  - **推理强度（`reasoning_effort`）**：直接展示为清晰色阶徽标（`low` / `medium` / `high` / `xhigh` / `未配置`）
  - **实际用量模型（`reported_model`）**：来自 `usage.recorded`，若与 `configured_model` 不一致则显示「模型偏差」警示徽标
  - 配置来源（`route.decided` 冻结路由 / 启动参数 `agent_args` / 默认）
- **后端增强（`teamcraft/query.py` `_launch_models`）**：
  - 保留既有 Codex `-c model_reasoning_effort=...` 解析；
  - 新增 `agy` 模型名后缀推理强度解析（如 `gemini-4-neon-low` / `-medium` / `-high` / `-xhigh` → 提取 `reasoning_effort`，同时保持 `configured_model` 原值不变）；
  - 新增通用 `--reasoning-effort` / `--effort` 参数解析；无法识别时保持 `None`（界面显示「未配置」，不编造默认值）；
  - 在 `project_roster` 成员 DTO 中补充 `role_key`（归一化短标识）与 `effort_source`（`explicit_arg` / `model_suffix` / `unconfigured`）。

#### 3.2 Tab 2：可选模型列表 & 角色默认预设（读写配置）

由上下两个分区组成，只读模式下自动呈现「只读提示条」并隐藏/禁用保存按钮：

1. **分区 A：可选模型列表（直接读写 `.teamcraft/routes.json`）**
   - **字段**：
     - `harness`（下拉：`opencode` / `codex` / `claude` / `agy`）
     - `provider`（如 `razer` / `omlx` / `deepseek` / `openai` / `anthropic` / `google`）
     - `model`（精确模型 ID，强正则与防密钥校验）
     - `locality`（`local` 本地 / `cloud` 云端）
     - `assurance`（安全等级 `1` / `2` / `3`，界面注明 `high` 风险任务要求 `>= 2`）
     - `cost_rank`（成本优先级整数，越小越优先）
     - **实时探针状态列（只读联动）**：实时关联 `GET /api/v1/projects/{id}/capabilities` 快照，直观展示每条候选模型当前是 `健康（剩余 TTL）` / `已过期` / `未探针`。
   - **关键交互**：
     - 新增 / 编辑 / 删除候选模型（右侧抽屉表单，提交前实时校验，写入后自动重新核验 `dispatch_routing.load_catalog` 合法性）；
     - **「从已探针本地服务导入」快捷按钮**：自动列出健康本地探针（如 `razer` / `omlx`）发现的模型，一键勾选添加至 `.teamcraft/routes.json`，避免手拼出错。
   - **注意兼容 `catalog_digest`**：`.teamcraft/routes.json` 保持 TeamCraft 现有规范字段集合（`harness / provider / model / locality / assurance / cost_rank`），**不向 `routes.json` 混入非标字段**，确保既有 `dispatch_routing.load_catalog` 与 `catalog_digest` 100% 兼容！

2. **分区 B：角色默认模型与推理强度预设（读写 `.teamcraft/role_presets.json`）**
   - 为 6 个标准角色（`ceo` / `cto` / `dev` / `design` / `test` / `doc`）分别配置默认启动预设：
     ```json
     {
       "schema_version": 1,
       "roles": {
         "ceo":    { "harness": "agy",      "provider": "google",   "model": "gemini-4-neon-high",   "reasoning_effort": "high" },
         "cto":    { "harness": "codex",    "provider": "openai",   "model": "gpt-6.3-astra",        "reasoning_effort": "medium" },
         "dev":    { "harness": "agy",      "provider": "google",   "model": "gemini-4-neon-medium", "reasoning_effort": "medium" },
         "design": { "harness": "agy",      "provider": "google",   "model": "gemini-4-neon-medium", "reasoning_effort": "medium" },
         "test":   { "harness": "opencode", "provider": "razer",    "model": "qwen4-35b-a3b",        "reasoning_effort": null },
         "doc":    { "harness": "codex",    "provider": "openai",   "model": "gpt-6.3-astra",        "reasoning_effort": "medium" }
       }
     }
     ```
   - 界面上每个角色提供一行直观卡片/表格行：从「可选模型列表」中选择模型（或自由输入受校验模型 ID）+ 下拉选择推理强度（`未指定 / low / medium / high / xhigh`）+ 一键恢复默认 / 清空。
   - **与成员配置联动**：Tab 1 成员配置可对照该角色当前预设，清晰标出「符合预设」或「本次运行已自定义覆盖」。
   - **安全与治理边界**：角色预设为项目级推荐配置，派发云端模型仍必须走既有云端审批/预算/版本门禁，绝不绕过任何既有安全校验。

#### 3.3 Tab 3：模型费用费率（整合既有 `model-prices`）
- 复用现有 `GET/POST /api/v1/projects/{id}/model-prices`，纳入统一 Design System 视觉风格，保持默认 `openrouter-2026-12-18` 费率与严格账单 `NULL` 口径不变。

---

## 五、后端新增 API 契约设计

严格复刻 `teamcraft/api/model_prices.py` 的安全设计，新增 `teamcraft/api/model_catalog.py` 与核心持久化助手 `teamcraft/role_presets.py`（或归入配置模块）：

| 接口 | 方法 | 注册条件 | 核心能力与安全约束 |
| --- | --- | --- | --- |
| `/api/v1/projects/{project_id}/model-catalog` | `GET` | Query 服务开启即可 | 返回 `.teamcraft/routes.json` 候选条目、探针健康对照状态、合法枚举值、以及 `revision`（`sha256:...`） |
| `/api/v1/projects/{project_id}/model-catalog` | `POST` | **仅 Query + Command 同时开启时注册** | 支持 `action`: `upsert` / `delete` / `replace_all`；强制 Bearer + Origin + CSRF + `Idempotency-Key` + `expected_revision`（冲突返回 `409 CATALOG_REVISION_CONFLICT`）；原子写 `.teamcraft/routes.json` 并通过 `dispatch_routing.CatalogEntry` 强校验 |
| `/api/v1/projects/{project_id}/role-presets` | `GET` | Query 服务开启即可 | 返回 6 标准角色（`ceo / cto / dev / design / test / doc`）当前默认模型与 `reasoning_effort` 预设、默认推荐与 `revision` |
| `/api/v1/projects/{project_id}/role-presets` | `POST` | **仅 Query + Command 同时开启时注册** | 支持 `action`: `set_role` / `clear_role`；同等级安全校验、乐观锁 `409` 与原子写 `.teamcraft/role_presets.json` |

---

## 六、分阶段实施计划与分工

遵循 TeamCraft 团队协作协议（先设计后实现，每阶段经独立只读 `Test` 审核 + 自动化测试 + CI 核验后再推进）：

### Phase 1：设计定稿与后台视觉体系重构（Next UI）
- **建议分工**：`Design`（输出页面布局与交互细节规范）→ `Dev`（实现 `tokens.css`、重构 `next/index.html` / `next/style.css` / `next/app.js` 壳层、分组侧栏、顶部工具栏、主题切换、Drawer 抽屉、筛选表格、中英双语同步）→ `Test`（只读审计 + `node --check` + 既有 Web 测试 + Headless Chrome 桌面/窄屏截图核验）。
- **核心交付**：Next 运行台整体视觉升级为专业系统后台；零外部 CDN 请求；所有既有页面功能零回归。

### Phase 2：首页大盘实时图形化成员状态与关系拓扑
- **建议分工**：`Dev`（在 `teamcraft/query.py` 补 `role_key` 归一化与 `effort` 解析增强；在 `teamcraft/api/web/next/` 新增 `topology.js` + `topology.css` 并重构首页 `overview` 与「成员」页拓扑联动，接入 SSE 增量更新）→ `Test`（只读审计 + 多成员/多依赖/阻塞态/历史折叠/缩放拖拽的隔离 Chrome E2E 验收）。
- **核心交付**：打开首页即可通过实时图形一眼看清全部活跃成员运行状态、角色、模型/Effort、派工血缘与任务依赖，点击节点滑出详情抽屉。

### Phase 3：配置中心与可选模型/角色预设读写 API + 角色标识统一
- **建议分工**：
  1. `CTO`（安全评审 `model_catalog.py` / `role_presets` 写边界、只读隔离、乐观锁与 `teamctl.py` 角色别名兼容）；
  2. `Dev`（实现 `model-catalog` & `role-presets` 读写 API、`teamctl.py` 兼容 `dev / design / test / doc` 角色别名 + bundled core 同步、Next「配置中心」3-Tab 界面与探针一键导入、补齐 API 与 Chrome E2E 测试）；
  3. `Test`（只读审计 + 全套单测 + 只读模式 404/405 门禁测试 + 409 乐观锁冲突测试 + 隔离浏览器端到端增删改验收）；
  4. `Doc`（同步 `PROGRESS.md`、`CHANGELOG.md`、M0 评审记录与验收总结）。
- **核心交付**：可视化查看每个成员的模型与推理强度、可视化增删改 `.teamcraft/routes.json` 与 6 角色默认预设（含 `Design`），且全链路通过 CI 门禁。

---

## 七、风险与验收底线

1. **安全底线**：任何新增写 API 必须具备只读应用不注册路由的单测证明；所有写请求必须校验 `expected_revision` 与 `Idempotency-Key`；严禁向前端或错误响应泄露文件路径、会话令牌或模型 API Key。
2. **协议与账本底线**：修改 `.teamcraft/routes.json` 与 `.teamcraft/role_presets.json` 绝不影响历史 Attempt、绝不绕过云端预算/审批/版本门禁、绝不将未知推理强度或未知成本显示为 `0`。
3. **测试与兼容性底线**：保留经典控制台及全部 2,500+ 既有测试通过；每个 Phase 均须通过 `node --check`、核心单测、Skill 契约测试（含 `test_vendored_core_staleness.py`）以及隔离项目 Headless Chrome 实机验收。
