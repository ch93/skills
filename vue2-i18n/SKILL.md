---
name: vue2-i18n
description: Vue 2 前端国际化助手。处理 Vue 2 + Vue I18n 项目的国际化、i18n、多语言、翻译、中英文、繁体中文与统查相关任务；默认同步维护 zh-CN、en-US、zh-TW，其中 zh-TW 必须通过 Python OpenCC 从 zh-CN 批量派生。
---

# Vue 2 国际化助手

适用于 Vue 2 + Vue I18n 项目。默认先完成 zh-CN 的 key 建模与代码替换，再同步补齐 en-US，并通过脚本从 zh-CN 批量派生 zh-TW。

## 默认原则

1. 每次新增或修改面向用户的代码文案时，同轮维护 `zh-CN`、`en-US`、`zh-TW` 三语，任何语言不得留作后续待办。
2. 先完成 zh-CN 的 key 建模与代码替换，再补齐 en-US；三语 key、嵌套结构和参数名必须完全一致。
3. zh-TW 必须通过 Python OpenCC 脚本从本轮更新后的 zh-CN 一键批量派生，不手工并行维护。
4. 每次 zh-CN 变更后都要重新生成 zh-TW，并执行三语统查。
5. 所有 key 先满足模块归属、语义清晰、路径对齐，再考虑多语言补齐。
6. 最小改动优先：只修改为达成 i18n 所必需的代码行，避免对注释、样式注释/样式中文、或与功能无关的代码块做变更；若发现非必要改动，应还原为原始代码块。
7. 不要默认把英文内容做国际化：只有明确面向用户展示、且确实需要本地化的文案才纳入 i18n；专业名称、技术缩写、枚举值、字段代号和业务约定值通常保持原样。
8. 对语言切换组件（如 `components/SelectLang/index.jsx`）中的语言名称映射，默认保持字面量，不做国际化替换。
9. 代码中仅用于业务逻辑判断、兼容分支、协议约定或数据解析的中文字面量，默认不做国际化。

## 目录结构规范

```text
src/locales/
├── index.js
├── lang/
│   ├── zh-CN.js
│   ├── en-US.js
│   ├── zh-TW.js
│   ├── zh-CN/
│   │   ├── global.js
│   │   ├── components.js
│   │   ├── [module].js
│   │   ├── components/[component].js
│   │   └── [module]/[subModule].js
│   └── en-US/
│       └── ...
│   └── zh-TW/
│       └── ...
```

规则：

1. `src/locales/lang/{lang}` 下最多 1 级子目录，只允许 `[module]/[subModule].js` 或 `components/[component].js`。
2. 目录名和文件名必须为英文，且与模块命名一致。
3. 路径与命名空间必须一一对应：`security/user.js` 只能承载 `security.user`；`resource/navigationMenu.js` 只能承载 `resource.navigationMenu`。
4. `zh-CN.js`、`en-US.js` 等入口文件只做 import / spread 汇总，不承载正式业务 key。
5. `global.js` 用于跨模块或无明确业务归属的通用词条；`components.js` 用于公共组件共享词条；这两类文件不强制使用 `global.*` 或 `components.*` 前缀。
6. 公共组件默认先收口到 `components.js`；只有单组件 key 超过 100 条时，才拆到 `components/[component].js`。
7. 业务模块默认先收口到 `[module].js`；只有单模块 key 超过 100 条时，才拆到 `[module]/[subModule].js`。
8. `components/[component].js` 中 `[component]` 必须与组件目录名一致，文件名使用 js 小写开头。
9. 默认维护 `src/locales/lang/zh-TW/` 与 `src/locales/lang/zh-TW.js`；两者均由 zh-CN 通过 OpenCC 脚本派生。

## Key 命名规范

格式：`模块.子模块.功能.语义`

硬性规则：

1. key 只能由英文段名组成，禁止中文、拼音、无意义缩写和无意义数字。
2. 第一段必须是模块名，并与语言文件路径前缀对齐。
3. key 段数上限为 6 段，推荐优先控制在 3 到 5 段。
4. 每段只允许使用小驼峰或单个英文单词，推荐正则：`^[a-z][A-Za-z0-9]*$`。
5. 禁止纯数字段，如 `security.user.1.title`。
6. 禁止无语义数字后缀段，如 `item1`、`key2`、`value3`。
7. 除 `global.js`、`components.js` 外，同一文件中的 key 前缀必须与文件路径完全对齐。
8. 语言包推荐使用树形对象，但兼容历史扁平 key。
9. 单个 js 语言文件中只能选择树形或扁平其中一种，禁止混用。

允许特例：

- `exception.{httpStatus}`：允许 HTTP 状态码作为数字段，例如 `exception.403`、`exception.404`、`exception.500`。

推荐示例：

```javascript
security.user.form.title
security.user.msg.resetSuccess
resource.navigationMenu.visibleDescription
monitor.alertRule.form.levelLabel
```

推荐树形示例：

```javascript
export default {
   security: {
      user: {
         form: {
            title: '用户标题'
         }
      }
   }
}
```

兼容扁平示例：

```javascript
export default {
   'security.user.form.title': '用户标题'
}
```

禁止示例：

```javascript
security.user.tongYi
security.user.1.title
security.user.item1
anQuan.yongHu.title
resource.navigation.menu.type.default.visible.description.extra
```

禁止混用示例：

```javascript
export default {
   security: {
      user: {
         form: {
            title: '用户标题'
         }
      }
   },
   'security.user.form.submit': '提交'
}
```

## 任务类型

### 1. scan - 扫描中文

扫描源码文本中的硬编码中文，重点覆盖：

- 模板纯文本：`<div>中文</div>`
- 属性值：`placeholder="中文"`、`title="中文"`
- JS 调用：`this.$message.success('中文')`
- confirm：`this.$confirm('确定删除吗？')`

默认策略：

1. 最小后缀集：`.vue`、`.js`、`.jsx`。
2. 推荐补充：`.ts`、`.tsx`、`.mjs`、`.cjs`。
3. 如担心遗漏，可先在源码目录内不限定后缀扫描所有文本文件，再由用户决定是否纳入改造。
4. 默认排除 `src/locales`、构建产物、依赖目录、图片字体等二进制资源。

无需国际化：

- 注释中的中文，包括 HTML 注释 `<!-- -->` 和 JS 注释 `//`
 - 样式（CSS/LESS/SCSS）中的注释与样式中出现的展示性中文（例如注释内说明、样式类内的中文说明），不作为 i18n 目标。
- 控制台日志：`console.log`、`console.error` 等仅为开发或调试用途的控制台输出，不计入国际化目标。
- 语言切换组件内用于语言映射的字面量（如 `简体中文`、`English`）默认不纳入 i18n。
- 仅用于业务逻辑处理的中文字面量（例如兼容旧数据前缀、协议标记、解析锚点）默认不纳入 i18n。
- 仅用于业务含义或技术含义的英文术语，例如 `UTF-8`、`GBK`、`X`、`Y`、`WKT`、`EPSG`，通常不作为国际化目标。
- 默认呈现为英文且不面向用户翻译的文本，例如字段码、内部枚举名、调试信息、技术参数名和接口约定值。
- 资源文件名称中的中文，如图片名、接口路径
- 专有名称或品牌名，例如“九州”

### 2. add - 新模块三语改造

1. 根据文件路径和业务上下文确定模块与子模块。
2. 生成符合规范的 zh-CN key。
3. 创建或更新 `zh-CN`、`en-US` 语言文件。
4. 将硬编码中文替换为 `$t()` 调用。
5. 使用 Python OpenCC 脚本从 zh-CN 批量生成或覆盖 zh-TW 文件与入口文件。

### 3. sync-en - 补齐 en-US

1. 以 zh-CN 为基线找出 en-US 缺失 key。
2. 只补 key 集合，不改已稳定的 zh-CN 结构。
3. 英文可先占位，后续再润色。
4. en-US 与 zh-CN key 必须完全同名。

### 4. check - 检查缺失与违规

1. 默认扫描 `.vue`、`.js`、`.jsx`、`.ts`、`.tsx`、`.mjs`、`.cjs` 中所有 `$t()`、`$tc()`、`i18n.t()`、`i18nRender()` 引用；必要时可切到不限后缀模式。
2. 对比语言包文件，列出缺失 key。
3. 校验目录结构、路径前缀和 key 命名是否合规。

### 5. fix - 自动修复

1. 执行 `check` 获取缺失 key 和违规项。
2. 优先修复代码引用缺失、三语不一致和结构违规。
3. 修复 zh-CN 或 en-US 后，补齐缺失项并从 zh-CN 重新生成 zh-TW。

### 6. sync-zh-tw - 生成 zh-TW

1. 每次 zh-CN 语言包变更后执行 Python OpenCC 脚本。
2. 脚本从 `zh-CN/` 复制目录结构到 `zh-TW/`，并批量转换文案值。
3. 同步生成 `zh-TW.js` 入口文件。
4. zh-TW 是 zh-CN 的派生语言，纳入新模块改造和验收，但不手工维护。

### 7. audit - 全面统查

用于多工程全量检核与修复，例如 `mapgis-manager`、`mapgis-portal`。默认基线语言为 `zh-CN`、`en-US`、`zh-TW`。

检核顺序：

1. 语言包完备性：三语目录结构、文件集合是否一致。
2. key 一致性：同一路径语言文件内 key 集是否一致。
3. 引用存在性：代码中的 `$t/$tc/i18n.t/i18nRender` key 是否存在于语言包。
4. 结构合规性：模块目录层级、文件名、key 前缀是否符合规范。
5. key 质量：是否存在非英文段、纯数字段、无意义数字后缀或超长 key。
6. 缺失补齐：补齐 zh-CN / en-US 缺失项，并从 zh-CN 重新生成 zh-TW。
7. 未使用清理：仅在前述问题清零后再清理未使用 key。

执行策略：

1. 先修“代码引用缺失 key”“三语不一致”“结构违规”“非法 key”，再做未使用清理。
2. 对动态拼接 key，如 `prefix + value`，先识别前缀，避免误删。
3. 新模块改造阶段必须同步处理 en-US，并从 zh-CN 生成 zh-TW。
4. zh-TW 每次均由 zh-CN 覆盖生成后参与验收。
5. 删除未使用 key 时采用保守清理：可静态证明无引用的直接删除；疑似动态引用的保留，并在报告中标记为动态候选。

验收标准：

1. `MISSING_FILES = 0`
2. `KEY_MISMATCH = 0`
3. `MISSING_IN_LOCALE = 0`，动态前缀类除外但需单独说明
4. `INVALID_STRUCTURE = 0`
5. `INVALID_KEYS = 0`
6. 所有改动文件至少无新增语法错误

## 代码替换规则

1. 遇到“整句文案 + 中间插入变量”的场景，必须使用单个完整 key 配合参数插值；不要拆成前缀 key + 变量 + 后缀 key，也不要在代码中拼接多段 `$t()`。
2. 只有在 UI 上本来就是独立词块、可单独复用且不会组合成完整自然语言句子的场景，才允许分别翻译。
3. 删除确认、成功失败提示、带名称/数量/时间的完整说明文案，默认都按“单 key + params”处理。
4. 支持 `$t('key', { param: value })` 语法。

推荐示例：

```javascript
this.$confirm({
   content: this.$t('account.credential.confirm.delete', { name: credentialName })
})
```

禁止示例：

```javascript
this.$confirm({
   content: `${this.$t('account.credential.confirm.deletePrefix')}【${credentialName}】${this.$t('account.credential.confirm.deleteSuffix')}`
})
```

```vue
<!-- 模板 -->
<a-button>提交</a-button>
→ <a-button>{{ $t('module.form.button.submit') }}</a-button>

<!-- 属性 -->
<a-input placeholder="请输入用户名" />
→ <a-input :placeholder="$t('module.form.username.placeholder')" />

<!-- 脚本 -->
this.$message.success('操作成功')
→ this.$message.success(this.$t('module.msg.operation.success'))

this.$confirm('确定删除吗？', '提示')
→ this.$confirm(
    this.$t('module.confirm.delete.content'),
    this.$t('module.confirm.delete.title')
  )

this.$confirm(`确定要删除凭据【${credentialName}】吗？`)
→ this.$confirm(
      this.$t('account.credential.confirm.delete', { name: credentialName })
   )
```

## 模块命名对照表

| 模块目录 | 模块名 | 说明 |
|----------|--------|------|
| `user` | user | 用户相关（登录、注册、个人中心） |
| `account` | account | 账号设置 |
| `security` | security | 权限安全（部门、角色、用户组、菜单） |
| `config` | config | 系统配置 |
| `monitor` | monitor | 系统监控（在线用户、缓存、性能） |
| `log` | log | 日志管理（登录、操作、系统） |
| `schedule` | schedule | 定时任务 |
| `msg` | msg | 消息通知 |
| `dev` | dev | 开发工具（字典、代码生成、路由） |
| `gdb` | gdb | 地理数据库 |
| `backup` | backup | 备份恢复 |
| `serviceHub` | serviceHub | 服务中心 |
| `setting` | setting | 系统设置 |
| `components` | components | 通用组件 |

## 执行流程

### 常规改造流程

1. 扫描阶段：默认在 `.vue`、`.js`、`.jsx`、`.ts`、`.tsx`、`.mjs`、`.cjs` 中用 Grep 搜索中文字符 `/[\u4e00-\u9fa5]+/`；必要时切换到源码文本全量扫描。
2. 建模阶段：先基于 zh-CN 生成规范 key，并检查路径前缀。
3. 更新阶段：更新 zh-CN、en-US 语言包与代码引用。
4. 派生阶段：使用 Python OpenCC 脚本批量执行 zh-CN → zh-TW 转换。
5. 验证阶段：运行统查脚本，验证三语一致。

### 全量统查 SOP

1. 收集工程范围：明确要检核的前端工程目录。
2. 解析语言包：默认解析 `src/locales/lang/{zh-CN,en-US,zh-TW}`；审计时统一扁平化 key，并允许嵌套对象与扁平 key 二选一。
3. 扫描代码引用：提取 `$t('...')`、`$tc('...')`、`i18n.t('...')`、`i18nRender('...')`，并识别动态 key 前缀，例如 `monitor.alerting.level.`。
4. 计算差异：统计 missing files、missing/extra keys、missing in locale、目录结构与 key 质量差异、unused in locale。
5. 自动修复：优先修正错误引用 key、补齐 zh-CN / en-US 缺失 key、重新生成 zh-TW、清理可确认未使用 key，并避免动态误删。
6. zh-TW 派生：每次 zh-CN 变更后运行 OpenCC 转换脚本，再执行三语统查。
7. 最终复核：重新执行第 2 到 5 步，输出最终统计与残留风险。

## 自动化脚本（推荐）

默认三语统查：

```bash
python scripts/check_i18n_audit.py \
  --workspace-root ../../.. \
  --projects mapgis-manager mapgis-portal \
  --json-output temp/i18n_audit_report.json
```

扩展后缀扫描：

```bash
python scripts/check_i18n_audit.py \
   --workspace-root ../../.. \
   --projects mapgis-manager mapgis-portal \
   --extra-extensions .mdx .sfc \
   --json-output temp/i18n_audit_report.json
```

不限定后缀扫描源码文本文件：

```bash
python scripts/check_i18n_audit.py \
   --workspace-root ../../.. \
   --projects mapgis-manager mapgis-portal \
   --scan-all-text-files \
   --json-output temp/i18n_audit_report.json
```

生成 zh-TW：

```bash
uv run --with opencc-python-reimplemented python scripts/sync_zh_tw_from_zh_cn.py \
  --workspace-root ../../.. \
  --projects mapgis-manager mapgis-portal \
  --json-output temp/zh_tw_sync_report.json
```

显式三语复核：

```bash
python scripts/check_i18n_audit.py \
  --workspace-root ../../.. \
  --projects mapgis-manager mapgis-portal \
  --langs zh-CN en-US zh-TW \
  --json-output temp/i18n_audit_with_tw_report.json
```

说明：

1. 统查脚本路径：`scripts/check_i18n_audit.py`。
2. zh-TW 转换脚本路径：`scripts/sync_zh_tw_from_zh_cn.py`，每次 zh-CN 变更后执行。
3. 统查脚本默认基线语言为 `zh-CN`、`en-US`、`zh-TW`。
4. 如项目存在额外源码后缀，可通过 `--extra-extensions` 追加扫描后缀。
5. 如需先不限定后缀做兜底扫描，可使用 `--scan-all-text-files`，再决定是否固化新的扫描后缀。
6. 如需严格模式，可追加 `--fail-on-unused`。
7. 如需跳过新增的结构或 key 质量检查，可显式传入对应 skip 参数，但不建议作为常态。

## 输出格式

扫描结果：

```text
[文件路径]
行号 | 中文内容 | 建议key
```

操作结果：

```text
✓ 已创建/更新 [语言包路径]
✓ 已更新 [代码文件] (替换 N 处)
```

统查结果：

```text
[工程名]
MISSING_FILES=0
KEY_MISMATCH=0
MISSING_IN_LOCALE=0
INVALID_STRUCTURE=0
INVALID_KEYS=0
UNUSED_IN_LOCALE=123

动态候选 key 前缀:
- monitor.alerting.level.
- monitor.alerting.type.

已处理:
- ✓ 补齐缺失 key: 31
- ✓ 修正错误引用: 8
- ✓ 清理未使用 key: 56
```

## 大模块拆分策略

当单个公共组件或单个业务模块的语言 key 超过 100 条时，才按一层子模块拆分；默认优先保留在 `components.js` 或 `[module].js`，避免过度拆分。拆分后仍必须满足“目录最多 1 级”和“文件路径前缀 = key 前缀”：

```text
src/locales/lang/zh-CN/
├── components.js
├── components/
│   └── tableSetting.js
├── security.js
└── security/
    └── user.js
```

```javascript
// zh-CN/components.js
export default {
   'components.selectLang.language': '语言'
}

// zh-CN/components/tableSetting.js
export default {
   'components.tableSetting.columns': '列设置'
}

// zh-CN/security.js
export default {
   'security.role.title': '角色管理'
}

// zh-CN/security/user.js
export default {
   'security.user.form.title': '用户标题'
}
```

## 补充约束

1. 注释中的中文不处理。
2. 动态前缀保护：出现 `xxx.` 形式前缀调用时，不得按未使用直接删除对应命名空间 key。
3. 未使用 key 清理必须在缺失 key、三语不一致、结构违规和非法 key 清零后执行。
4. 统计未使用 key 时忽略 `menu.js` 和 `enums.js`，避免误删枚举或菜单映射。
