---
name: fix-mr-comments
description: 处理 GitLab MR 中未回复的讨论（fetch 清单 → 用户确认 → 修复代码 → 等用户验证确认 → GitLab 条件回复/resolve → 输出结果 MD）。This skill should be used when the user wants to process unresolved review comments on a GitLab merge request, batch-reply "已修复/已拒绝" with reasons only after user verification approval, skip OpenCodeReview result summaries, and resolve only eligible threads.
agent_created: true
---

# fix-mr-comments — GitLab MR 讨论批量处理

一次性处理一个 GitLab MR 的所有未回复讨论：拉清单 → 等用户确认处理方案 → 改代码 → 等用户验证并确认回复方案 → 在 GitLab 上批量回复「已修复：xxx / 已拒绝：xxx」→ 按规则 resolve 可关闭项 → 输出结果 MD。

本技能跨工程可用。Cookie / CSRF 只存在会话环境变量里，不要写入仓库或本文件。

## 输入与时机

用户在调用此 skill 的**第一条消息**里**直接给出**以下三项，agent 在收到后立即设置到本会话 shell 进程环境变量：

| 输入 | 说明 | 示例 |
|---|---|---|
| `MR_URL` | 完整 GitLab MR 地址 | `https://<gitlab-host>/<group>/<project>/-/merge_requests/<iid>` |
| `GITLAB_COOKIE` | 浏览器 `_gitlab_session` cookie 值 | `_gitlab_session=<session>` |
| `GITLAB_CSRF` | 页面里的 `x-csrf-token` | `<csrf-token>` |

**缺失处理**：若用户消息中缺任意一项，agent **立即停下**向用户索取三项，**不要**在缺凭据情况下跑 fetch。

**凭据安全**：
- cookie / csrf **只**存于本会话 shell 进程环境变量
- **不**写入文件、**不** git 提交、**不**出现在对话输出 / MD 文档 / 日志 / 记忆文件
- agent 设置环境变量时**不要**反复在命令参数里写明文值；一次性设置后，后续命令只读取环境变量
- helper 脚本只读这两个变量，**不**打印、**不**持久化

**凭据 export 最佳实践**：

```bash
# 正确：从用户消息中提取值后，用变量拼接，避免明文反复出现在 shell 命令里
read -r GC <<< "$USER_PROVIDED_COOKIE"
read -r GT <<< "$USER_PROVIDED_CSRF"
export GITLAB_COOKIE="$GC" GITLAB_CSRF="$GT"
```

> 实际操作中，agent 可能仍需在环境变量设置命令里写明文值。此时 agent 应**一次性设置**，后续所有 `mr_tool.py` 调用都不再重复写值。

**会话生命周期**：
- 这两个 env var 随本 shell 会话结束而消失，下个会话需要用户重新提供（cookie 也会自然过期）
- 若用户希望复用同一份凭据，**不要**建议写 `.env` 或 shell rc，由用户自行决定

## 回复 / resolve 判定规则

Agent 与 `mr_tool.py reply` 都必须遵守以下规则：

1. **已拒绝项不 resolve**：`action=reject` 或回复以「已拒绝」开头的讨论，发送回复后不标记 resolved。
2. **严重级别 critical/high 不 resolve**：严重级别为 `critical` 或 `high` 的讨论，发送回复后不标记 resolved。
3. **冲突优先级**：若同一条同时命中多条规则，按「不回复」优先于「回复不 resolve」，「已拒绝不 resolve」优先于严重级别判断；只要命中任意不 resolve 条件，就不 resolve。
4. **OpenCodeReview 审查结果不回复**：标题或正文为「OpenCodeReview 审查结果」的汇总项属于信息项，不进入修复 plan，不回复，不 resolve。
5. **OpenCodeReview 降级评论不 resolve**：标题或正文包含「OpenCodeReview 降级评论」/「降级评论」的讨论，按内容回复，但不标记 resolved。

默认行为：只有 `action=accept` 且未命中 critical/high、OpenCodeReview 降级评论等不 resolve 条件的讨论，才在回复后 resolve。

## 工作流

### Step 1 — 拉取所有讨论（自动去重）

Agent 收到三项输入后，先设置到本会话环境变量，再调 helper 脚本 `fetch` 子命令。脚本位于本 skill 目录的 `scripts/mr_tool.py`。Windows 优先用当前环境可用的 Python。

```bash
export GITLAB_COOKIE='_gitlab_session=<session>'
export GITLAB_CSRF='<csrf-token>'
python scripts/mr_tool.py fetch "<MR_URL>" \
  -o mr_<iid>_discussions.json --summary
```

`fetch` 完成以下工作：
- 拉取该 MR 全部讨论（自动分页，`per_page=100` + 翻页，上限 200 页）
- **自动去重**：按 `(file, line, root_body[:80])` 对「未回复 + 未 resolved + 非系统」讨论去重，输出 `unique_discussions` 列表 + `dedup_groups` 映射
- 输出结构化 JSON，字段：
  - `id`（完整 SHA-1）、`short_id`（前 10 字符）、`resolved`、`note_count`、`root_author`、`reply_authors`、`file`、`line`、`is_system`、`root_body`（截断 500 字）
  - `unique_unreplied_count` / `duplicate_count` / `dedup_groups` / `unique_discussions`
- `--summary` 标志同时输出 Markdown 摘要表到 stdout（agent 可直接展示给用户）

输出 JSON 顶层还带 `by_status` 计数和 `system_count`，便于 Step 2 编排清单。

**去重说明**：OpenCodeReview 等工具会对同一 MR 多轮审查，每次都生成相同/相似的评论，导致同一问题在 GitLab 上出现几十甚至上百条「重复讨论」。`fetch` 内置按 `(file, line, root_body[:80])` 去重，将重复讨论归到 `dedup_groups[representative_id]` 下。后续 `reply` 子命令会自动展开 dedup groups，对同一组的所有 ID 发送相同回复。

### Step 2 — 输出状态清单和初步修改建议

基于 fetch 输出的 JSON（尤其是 `unique_discussions` + `by_status`）生成 Markdown 清单。

若 fetch 时已用 `--summary`，stdout 已包含 Markdown 表格，agent 可直接引用或补充。

分组维度（**不**在此步骤对 MR 做任何写入）：

| 分组 | 条件 | 处理方式 |
|---|---|---|
| 已回复 + 已 resolved | `note_count > 1` 且 `resolved` | 无需处理 |
| 已回复 + 未 resolved | `note_count > 1` 且未 `resolved` | 列出但**不**自动处理 |
| **未回复 + 未 resolved**（去重后） | `unique_discussions` 中的项 | **本次目标** |
| 未回复 + 已 resolved | `note_count == 1` 且 `resolved` | 列出但无需处理 |
| **系统通知** | `is_system == true` | **完全跳过**——不写入 plan、不回复、不 resolve |
| **OpenCodeReview 审查结果** | `root_body` / 标题包含 `OpenCodeReview 审查结果` | **完全跳过**——不写入修复项、不回复、不 resolve |
| **OpenCodeReview 降级评论** | `root_body` / 标题包含 `OpenCodeReview 降级评论` 或 `降级评论` | 可回复，但回复后**不 resolve** |

清单格式（每个讨论一行）。**必须含「影响」列**，写法见下方「影响列规则」。

```
| # | short_id | 文件:行 | 类型 | 根作者 | 问题摘要 | 影响 | 初步建议 |
|---|---|---|---|---|---|---|---|
| 1 | c32e82a72c | authmanager/.../ApiServiceFilter.vue:L57 | 行级 | chenhao | 按钮标题写死中文 | 用户把界面切成英文后，筛选面板按钮仍显示中文 | 修：标题走多语言 |
| 2 | 2b10a04033 | (general) | 降级 | chenhao | OpenCodeReview 降级（3子项） | 见子项 | 拆分处理：1/2 建议修，3 建议拒绝并说明原因 |
```

**影响列规则（强制）**：
- 写「什么操作 → 出现什么问题」，面向使用产品的人，不要写代码、函数名、字段名、类名。
- 必须点明：**谁**（用户/任务/页面）、**做了哪一步**（选图层、创建增量任务、点任务名回显、执行任务）、**看到什么失败或错结果**（报错文案、错表名、写到错误位置、任务创建失败）。
- 用完整场景句，不要只写「列表看不到任务」「预览 500」这类结果词。
- 反例：「`getCleanTableName` 未剥查询串，会把 Beijing 当表名」——这是代码。正例：「编辑已创建的增量任务时，目标表名变成要素集名，保存后任务打不开原来的图层。」
- 跳过项（审查结果、系统通知）可写「无业务影响」。

初步建议生成规则：
- **必须给每条未回复 + 未 resolved 独立问题输出建议**，不要只列问题列表。
- **必须给每条写「影响」**：严格按「影响列规则」。跳过项可写「无业务影响」。
- 建议分为 `修` / `拒绝` / `需确认` 三类，并用一句话说明原因或预期改法。
- 行级评论：结合 `root_body` 和当前仓库 `file:line` 附近代码判断；不要只照抄评论。
- 降级 / general 评论：解析其中的子项，逐项给出 `修` / `拒绝` / `需确认` 建议。
- 若当前代码已经修复，建议写为 `已修，后续仅回复并按规则 resolve`，并说明已满足点。
- 若评审意见与项目约束冲突或属于误报，建议写为 `拒绝`，并给出具体原因。
- 若建议为 `拒绝`，清单中标注「回复后不 resolve」。
- 若严重级别为 `critical` / `high`，清单中标注「回复后不 resolve」。
- 若为 OpenCodeReview 降级评论，清单中标注「回复后不 resolve」。
- 若为 OpenCodeReview 审查结果汇总项，清单中标注「跳过：不回复、不 resolve」，不要拆成修复项。
- 模糊、可能影响契约、或需要产品判断的项写为 `需确认`，不要擅自修。

最后给出 **TL;DR**：总数、去重后独立问题数、重复数、系统通知数、需用户决策项数。

**Step 2 结束后自然停下**，等用户在下一轮对话里：
- 直接说「按这份清单处理」→ 全自动按默认方案执行
- 或逐条覆盖（例：「#1/#5/#8/#10 修，#7/#11/#13/#15 拒」）
- 或全拒 / 全修 / 混合方案

### Step 3 — 修复代码并等待验证确认

**没有普适规则**。Agent 必须：

1. **读评审建议**：从 fetch 输出的 `root_body` 读评审建议全文（`root_body` 截断到 500 字符，若不够则需用完整 `all_discussions` 中的对应条目）
2. **读实际代码**：用 `file` + `line` 定位到当前仓库 HEAD 的代码，**不要**假设 MR diff 上的代码就是当前状态
3. **综合判断**：
   - 评审建议是否切中要害？是否与项目 `CLAUDE.md` / `AGENTS.md` / `.claude/rules/` 冲突？
   - 修复是否会影响其他功能（grep 仓库内同模式 / 同名组件）
   - 是真 bug 还是风格偏好？真 bug 必修，风格偏好可与用户讨论
   - **i18n 键名拼写错误**（如 `caeatetime` / `seeting` / `cornexpression`）：这类是真实 bug，**必须修**——键名拼错会导致 `$t()` 找不到翻译、显示 key 本身而非译文。修时须同步改 zh-CN / en-US + 所有 `$t()` 引用
4. **提出修复方案**：将方案告诉用户（简述改什么、改哪个文件），**对每一条 accept 项**都明确「我打算这样改」，用户可调整
5. **实施修复**：按当前工程文件编辑规范改文件；改既有代码须按仓库约定在改处加修改注释；改 i18n 时**必须** zh-CN / en-US 两边同步
6. **本地验证**：运行与改动范围匹配的 lint / test / build / 静态检查；若验证失败，先判断是否由本次改动引入，能修则继续修，不能修则记录阻塞原因
7. **输出待验证清单**：列出代码修改点、每条讨论的拟定 `action`、拟回复正文、预计是否 resolve、验证结果和仍需人工检查的页面 / 场景
8. **强制等待用户确认**：Step 3 结束后必须停下，等待用户明确说明页面 / 功能验证 OK，并确认可以执行 GitLab 回复 / resolve；在用户确认前禁止生成最终 plan、禁止运行 `reply`、禁止对 GitLab 写入任何回复或 resolve
9. **问题回滚到修复循环**：若用户反馈“修改后有问题 / 验证不通过 / 页面异常”，必须继续调整代码，并同步更新拟回复正文、`action`、是否 resolve 的判断；调整后再次执行本地验证并等待用户确认。只有用户明确确认“验证 OK，可以回复/resolve”后，才能进入 Step 4
10. **不要自作主张**：对模糊或可能误改的项，先停下来与用户确认

参考用的项目规则（已硬编码在仓库里，agent 应当自动应用）：

- `.claude/rules/` 下 Java/Vue 安全与编码风格规则
- `docs/CODE_RULES.md`（Java `CODE_RULES_JAVA.md` / Vue `CODE_RULES_VUE.md`）
- `mapgis-dmp/CLAUDE.md` 中的 i18n 强制规则（所有用户可见文字必须 `$t()`，中英同步）
- `mapgis-boot/CLAUDE.md` 中的后端开发约定

### Step 4 — 用户确认后构造 plan 并执行 GitLab 回复 + 条件 resolve

**进入条件（强制）**：
- 用户已经确认本轮代码修改经过人工或业务场景验证 OK
- 用户已经确认可按当前拟回复内容执行 GitLab 回复 / resolve
- 若中途发生过返工，plan 必须反映最新代码结果、最新拒绝 / 同意判断、最新是否 resolve 判断
- 不满足以上任一条件时，停留在 Step 3，继续调整或等待确认，严禁执行本步骤

Agent 先调 `plan` 子命令生成模板，再手动填充 accept/reply：

```bash
# 4a. 生成 plan 模板（含 dedup_groups 映射）
python scripts/mr_tool.py plan \
  -i mr_<iid>_discussions.json \
  -o mr_<iid>_plan.json

# 4b. Agent 按用户确认后的最新版方案填充 mr_<iid>_plan.json 中每条的 action + reply
#     （plan 格式见下方）

# 4c. 执行回复 + 条件 resolve（自动展开 dedup groups）
python scripts/mr_tool.py reply "<MR_URL>" \
  --plan mr_<iid>_plan.json \
  -o mr_<iid>_results.json
```

`plan.json` 结构（由 `plan` 子命令生成，含 `dedup_groups` 供 `reply` 自动展开）：

```json
{
  "mr_url": "http://...",
  "mr_iid": 168,
  "dedup_groups": {
    "c32e82a72c...": ["c32e82a72c...", "a1b2c3d4e5..."],
    "ffa2802152...": ["ffa2802152..."]
  },
  "plan": {
    "c32e82a72c7bff222d57dd5f0313f97c834e1f88": {
      "action": "accept",
      "reply": "已修复：xxx（具体修复项）"
    },
    "ffa28021520b3165067fedff80eb4c0e3bf67967": {
      "action": "reject",
      "reply": "已拒绝：xxx（具体原因）"
    },
    "0abc8021520b3165067fedff80eb4c0e3bf67967": {
      "action": "skip",
      "reply": ""
    }
  }
}
```

Agent 只需填充 `plan` 对象中每条的 `action`（`accept`/`reject`）和 `reply`。`reply` 子命令会自动把每条 plan 展开到 dedup_groups 中所有 ID。

**plan 填充要求**：
- `action` 与 `reply` 必须对应最终验证后的实际代码结果，不能沿用已被用户反馈否定的旧方案
- 若某条原计划 accept 但验证后发现修复不可行，应改为 `reject` 或 `skip`，并写清具体原因
- 若某条原计划 reject 但后续已修复，应改为 `accept` 并说明真实修复文件 / 行为
- 若严重级别、降级评论、OpenCodeReview 汇总等保护条件变化或识别有误，必须同步更新是否 resolve 的预期说明

`action` 支持：

| action | 行为 |
|---|---|
| `accept` | 发送「已修复」回复；若未命中不 resolve 条件，则 resolve |
| `reject` | 发送「已拒绝」回复；**不 resolve** |
| `skip` / `ignore` / `no_reply` | 不回复、不 resolve |

`reply` 子命令会自动执行保护策略：
- `action=reject` 或回复以「已拒绝」开头：不 resolve
- 严重级别 `critical` / `high`：不 resolve
- OpenCodeReview 降级评论：不 resolve
- OpenCodeReview 审查结果：不回复、不 resolve
- 只有普通 `accept` 项才回复后 resolve

回复正文规范：
- **accept**：`已修复：<一句话说明改了什么、文件位置>`
- **reject**：`已拒绝：<具体原因 + 反例>`

### Step 5 — 输出结果 MD

文件名建议 `mr<iid>_unresolved_final.md`，结构：

```markdown
# MR !<iid> 未处理讨论修复结果

- 仓库 / MR 链接 / 处理时间 / 处理人
- 原状态：X 个 unresolved（Y 已回复 / Z 未回复，去重后 N 个独立问题）
- 最终状态：按规则回复 / resolve；已拒绝、critical/high、OpenCodeReview 降级评论保留未 resolved；OpenCodeReview 审查结果跳过

## TL;DR
| 维度 | 数量 |
| 已修复（accept） | ... |
| 已拒绝（reject） | ... |
| 已 resolve | ... |
| 回复后保留未 resolved | ... |
| 跳过不回复 | ... |
| 系统通知（已跳过） | Y |

## N 个讨论处理结果一览
（行级 / 降级 两组表格）

## 代码修改清单
（新增 i18n key、修改文件清单）

## 拒绝条目汇总（带具体原因）
（表格：# / 涉及项 / 拒绝原因）

## 保留未 resolved 条目
（表格：# / short_id / 原因：已拒绝、critical/high、OpenCodeReview 降级评论）

## GitLab 侧执行细节
（API 路径、认证方式、HTTP 状态码、结果 JSON 文件路径）
```

## 工具说明

`scripts/mr_tool.py` 提供子命令：

| 子命令 | 作用 | 必填参数 |
|---|---|---|
| `fetch` | 拉所有讨论，去重，输出 JSON + 可选 Markdown 摘要 | `mr_url`、`-o output.json`、可选 `--summary` |
| `plan` | 从 fetch 输出生成 plan.json 模板 | `-i input.json`、`-o plan.json` |
| `reply` | 按 plan 批量回复并按规则 resolve（自动展开 dedup groups） | `mr_url`、`--plan plan.json`、可选 `-o results.json` |
| `delete-note` | 删除单条 note（误发修复用） | `mr_url`、`note_id` |

环境变量（**只读不写**）：

| 变量 | 用途 |
|---|---|
| `GITLAB_COOKIE` | `_gitlab_session=...` 值（脚本不打印、不写文件） |
| `GITLAB_CSRF` | `x-csrf-token` header 值 |

`reply` 内部自动用 `api/v4` 路径（先 GET MR 详情拿 `project_id`），并自动展开 `dedup_groups`。

## 注意事项

- **凭据安全**（同上文）
- **分页**：`fetch` 自动按 `per_page=100` 翻页，上限 200 页
- **去重**：OpenCodeReview 多轮审查会产生大量重复讨论，`fetch` 内置按 `(file, line, root_body[:80])` 去重，`reply` 自动展开 dedup groups 对所有重复 ID 发送相同回复
- **系统通知**：`is_system=true` 的讨论（OpenCodeReview 汇总、push 通知）**完全跳过**——不进 plan、不发 reply、不 resolve
- **OpenCodeReview 审查结果**：完全跳过——不回复、不 resolve
- **OpenCodeReview 降级评论**：回复时逐项说明，但回复后不 resolve
- **降级评论**：含多个子项，回复时**逐项**说明 accept / reject（用换行 / 编号）
- **已拒绝不 resolve**：所有 `action=reject` 或「已拒绝」回复项均保留未 resolved
- **critical/high 不 resolve**：严重级别为 `critical` / `high` 的讨论回复后保留未 resolved
- **resolve 副作用**：GitLab 在 resolve 讨论时会衍生「resolved all discussions」系统通知，且**会循环产生**——这不计入处理统计，看到即可，无需追平
- **DELETE 慎用**：若回复后发现严重错误，用 helper 脚本的 `delete-note` 子命令撤回，**不要**再发一遍「更正」
- **Windows 编码**：脚本内置 `sys.stdout.reconfigure(encoding='utf-8')`，无需手动处理
- **i18n 键名拼写错误**：这类是真实 bug（`$t()` 找不到翻译 → 显示 key 而非译文），**必须修**。修时须同步改 zh-CN / en-US + 所有 `$t()` 引用处

## 已知陷阱与规避

| 陷阱 | 规避方式 |
|---|---|
| OpenCodeReview 多轮审查产生大量重复讨论，手动去重容易遗漏或出错 | `fetch` 内置去重 + `dedup_groups` 映射；`reply` 自动展开 |
| 手写 plan.json 时漏写 dedup 展开，导致只回复了代表 ID 而重复 ID 未处理 | `plan` 子命令生成含 `dedup_groups` 的模板；`reply` 自动展开 |
| 误把已拒绝、critical/high、OpenCodeReview 降级评论 resolve | `reply` 子命令按 plan 字段和正文自动保护；不要手工补 resolve |
| 误回复 OpenCodeReview 审查结果汇总项 | `plan` 默认生成 `action=skip`，`reply` 二次识别后跳过 |
| Windows 下 Python stdout 默认 GBK 编码，中文输出报 `UnicodeEncodeError` | 脚本启动时 `sys.stdout.reconfigure(encoding='utf-8')` |
| 凭据明文出现在环境变量设置命令中，对话日志可见 | 一次性设置后不再重复；agent 不 echo/print 这两个变量 |
| resolve 操作衍生「resolved all discussions」系统通知，尝试追平会无限循环 | 系统通知**完全跳过**，看到即忽略 |
| `discussion_id` 使用短前缀（10 字符）调用 API 返回 404 | plan 里**必须**用完整 40 字符 SHA-1 ID |
| i18n 键名拼错（`caeatetime` / `cornexpression`）看似「拼写偏好」实为 bug | 修键名时 grep 全仓库所有 `$t()` 引用一并更新，不能只改 i18n 文件 |
| 手动写 Python 脚本做去重/plan构建/清单格式化，每次都重写 | `fetch --summary` / `plan` / `reply` 三个子命令覆盖完整流程，agent 不再需要临时写脚本 |

## 失败 / 边界情况

| 现象 | 处理 |
|---|---|
| `fetch` HTTP 401/403 | Cookie 过期，要求用户重新提供浏览器 cookie |
| `fetch` HTTP 404 | 项目路径或 MR iid 解析失败，检查 URL 格式 |
| `reply` HTTP 404 on notes | discussion_id 用了短前缀，改用完整 SHA-1 |
| `reply` HTTP 403 on resolve | 讨论已 resolve 或无权限，标记 `ok=False` 后继续 |
| 用户想修改 plan | 重新编辑 plan.json 再跑 `reply`（脚本幂等：重复发 note 不会覆盖，但会多一条 note） |
| 用户漏给凭据 | 立即停下，列明缺失项，索取后再继续 |
| 去重后仍有大量独立问题（>50） | 建议用户分批处理，或在 Step 2 清单中按文件聚合展示 |

## 依赖

- Python 3.8+（仅标准库 `urllib`，无第三方依赖）
- 网络可访问 GitLab 实例
- Windows 优先使用当前环境可用的 Python

## 资源

- `scripts/mr_tool.py` — fetch / plan / reply / delete-note
