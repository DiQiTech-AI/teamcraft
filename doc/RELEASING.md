# 发布流程（Releasing）

本文档定义 TeamCraft 的版本策略、发布门禁、构建步骤和撤回方式。发布是**人工**操作：仓库中的 Agent 可以准备版本号、CHANGELOG 和构建验证，但不得自动创建/推送 tag，不得上传到包索引，也不得替人类 release manager 做发布决定。

## 1. 责任边界

- **人类 release manager**：最终决定发布哪个版本、是否打 tag、是否推送、是否上传、是否撤回。
- **Agent / 贡献者**：更新版本元数据和 CHANGELOG、运行门禁、构建并检查产物，向 release manager 提交证据。
- Agent **不得**执行：`git tag`、`git push`、`twine upload`、`gh release create`，以及其他对外发布或不可逆操作。
- 所有发布动作都在干净的工作副本上执行；构建前工作区不得包含未提交改动（见第 4 节）。

## 2. 版本策略

**已发布**：0.2.0 于 2026-11-30 以本地 tag v0.2.0 标记（未上传公共索引）；下一开发版本从 0.2.1.dev0 起。

采用 [Semantic Versioning 2.0.0](https://semver.org/lang/zh-CN/)：

| 形式 | 含义 | 示例 |
| --- | --- | --- |
| `X.Y.Z` | 正式发布 | `0.2.0` |
| `X.Y.Z.devN` | 开发版本，不对外发布 | `0.2.0.dev0` |
| `X.Y.ZrcN` / `X.Y.Z-rc.N` | 预发布（release candidate），按 PEP 440 写作 `rcN`，对外说明可用 `-rc.N` | `0.2.0rc1` |
| `X.Y.Z+local` | 本地构建标记，不上传到公共索引 | 不用于正式发布 |

规则：

1. 当前 `pyproject.toml` 中的 `0.2.0.dev0` 是**开发版本**。
2. 首个正式发布目标是 **`0.2.0`**；发布时把 `version` 从 `0.2.0.dev0` 改为 `0.2.0`，不要提前修改。
3. 预发布使用 `-rc.N` 语义（PEP 440 形式 `0.2.0rc1`、`0.2.0rc2`……），只在需要外部试用或提前验证安装产物时使用。
4. Git tag 使用带 `v` 前缀的注解 tag：`vX.Y.Z`（预发布为 `vX.Y.ZrcN`）。
5. 已发布的 tag 和版本号**不重写**。补丁修复通过新的 `X.Y.Z+1` 版本发布。
6. 版本号只在一处维护：`pyproject.toml` 的 `[project].version`。发布前用第 3 节的解析检查确认没有偏差。

## 3. 发布门禁

以下门禁全部通过才可进入构建和发布决策。任何一项失败都阻止发布，不得用“稍后补”绕过。

```bash
# 1) 全量核心测试（CI 的强制项）
python3 -B -m unittest discover -s tests

# 2) Skill 契约套件
python3 -B -m unittest discover -s .agents/skills/teamcraft/tests

# 3) 空白/冲突标记检查
git diff --check

# 4) 配置可解析
python3 -c "import tomllib; tomllib.load(open('pyproject.toml','rb'))"

# 5) 干净工作区（构建前必须无输出）
git status --porcelain
```

补充要求：

- **真实 CI**：`.github/workflows/ci.yml` 的 Linux + Python 3.10 强制项与 `.github/workflows/macos-baseline.yml` 的 macOS + Python 3.13 基线项（可在发布前手动 `workflow_dispatch` 触发）均应通过；本地无法覆盖的平台以 CI 结果为准。
- **可选但推荐**：`python3 -m pip install '.[test]'` 后在隔离目录做一次安装冒烟，确认 `import teamcraft` 与入口点可用。
- 测试必须覆盖发布提交本身的改动（例如版本号和 CHANGELOG），而不是更早的提交。

## 4. 发布步骤

以下步骤由人类 release manager 执行，Agent 只准备第 1–2 步并给出证据。

1. **决定版本**：根据变更性质选择 `0.2.0`、`0.2.1`、`0.3.0` 或预发布 `0.2.0rcN`；确认没有未合并的必要修复。
2. **更新版本与 CHANGELOG**：
   - 修改 `pyproject.toml` 的 `[project].version`；
   - 在 `CHANGELOG.md` 中把 `[Unreleased]` 的内容整理到新版本小节；正式发布时填写真实日期，未发布时保留“未发布”；
   - 不改动无关依赖、entry points 或 package-data。
3. **提交**：只提交版本元数据和 CHANGELOG 等发布相关文件，提交信息建议为 `release: vX.Y.Z`。
4. **创建注解 tag**（人类执行）：
   ```bash
   git tag -a vX.Y.Z -m "TeamCraft vX.Y.Z"
   ```
5. **构建产物**（人类执行，建议在干净检出中）：
   ```bash
   python3 -m pip install --upgrade build
   python3 -m build
   ```
   产物位于 `dist/`：`teamcraft-X.Y.Z-py3-none-any.whl` 与 `teamcraft-X.Y.Z.tar.gz`。
6. **校验 dist**（见第 5 节）。校验失败则删除本次产物、修复后重新构建；不得用有问题的产物发布。
7. **人工决定是否上传/推送**：
   - 上传（如选择 PyPI）：`twine check dist/*` 后由人类执行上传；
   - 推送 tag：由人类执行 `git push origin vX.Y.Z`；
   - 创建托管平台 Release：由人类执行。
   - 是否上传、上传到哪个索引、是否推送 tag，均由 release manager 决定。

## 5. dist 内容检查

构建后至少确认：

- wheel 的 `METADATA` 中 `License: Apache-2.0` 或等价的 `License-Expression`/classifier 信息存在，且 `License :: OSI Approved :: Apache Software License` classifier 在列。
- wheel 与 sdist 均包含根目录 `LICENSE`；sdist 中还包含 `pyproject.toml`、`README.md` 和 `doc/RELEASING.md`（如打包配置包含文档）。
- wheel 包含 Web 控制台资产：`teamcraft/api/web/` 下的 `index.html`、`app.js`、`style.css`、`config.js`、`relationships.js`、`relationships.css`、`topology.js`、`topology.css`、`logo.png`。
- 安装 wheel 后 `import teamcraft` 成功，`teamcraft-api` 入口点可用。
- 版本号在 wheel/sdist 文件名、`METADATA` 和 tag 中一致。
- `twine check dist/*` 通过（若已安装 `twine`）。

示例检查命令：

```bash
python3 -m zipfile -l dist/teamcraft-X.Y.Z-py3-none-any.whl | grep -E 'LICENSE|api/web'
tar -tzf dist/teamcraft-X.Y.Z.tar.gz | grep -E 'LICENSE|pyproject.toml'
python3 -c "import zipfile,sys; z=zipfile.ZipFile(sys.argv[1]); print(z.read([n for n in z.namelist() if n.endswith('METADATA')][0]).decode())" dist/teamcraft-X.Y.Z-py3-none-any.whl
```

## 6. 人工控制声明

- **Agent 不自动 tag、不 push、不上传。**
- 发布由人类 release manager 执行；Agent 只能准备文件、运行门禁、构建并汇报证据。
- 任何自动化脚本或 CI 都不得在未获人工批准时发布产物或推送 tag。

## 7. 回滚与撤回

发布后发现问题时，按以下顺序处理：

1. **停止扩散**：暂停后续发布，保留现场证据（tag、dist、测试日志）。
2. **包索引撤回**：若平台支持 yank，由人类对问题版本执行 yank；yank 只影响新解析，不删除已有下载。若不支持 yank 或需要立即替代，直接发布新的补丁版本 `X.Y.Z+1`。
3. **不重写历史**：已推送的 tag 不删除、不移动、不强制覆盖；修正通过新版本和新 tag 完成。
4. **文档说明**：在 `CHANGELOG.md` 的新补丁版本中说明撤回原因和修复内容；必要时更新 README/发布说明。
5. **重新走门禁**：补丁版本必须重新通过第 3 节全部门禁和第 5 节产物检查。

## 8. 发布检查清单

- [ ] 版本号已决定，且与 tag 计划一致
- [ ] `pyproject.toml` 可解析，版本已更新（正式发布不再是 `.dev0`）
- [ ] `CHANGELOG.md` 已整理，未编造日期或历史
- [ ] 核心 unittest 全量通过
- [ ] Skill 契约套件通过
- [ ] `git diff --check` 无输出
- [ ] 工作区干净，发布提交已就绪
- [ ] `python3 -m build` 成功，`dist/` 内容检查通过（LICENSE、Web 资产、METADATA）
- [ ] 真实 CI（Linux/3.10 强制项）通过
- [ ] 人类 release manager 已审阅证据并明确批准 tag/push/上传
