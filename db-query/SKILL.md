---
name: db-query
description: 数据库直连查询工具（查表结构、跑 SQL、看数据、连通性检查）。涉及查库验证、排查数据不一致、核对线上写入内容、验证 SQL 逻辑时加载。支持 PostgreSQL / MySQL / SQLite / 达梦 / Oracle。所有查库操作走本 skill，不要临时拼 JDBC、psql、pip 装驱动。
---

# 数据库查询

统一通过 `scripts/db_query.py` 走 Python 驱动直连数据库，输出对齐的文本表格。
不用 psql / JDBC / 临时装客户端 —— 本 skill 已封装好。

## 连接配置

别名和凭据只放在本机 `~/.db-connections.json`，**不要写进仓库、git、记忆文件或本 SKILL.md**。

```json
{
  "dmp-pg": {
    "type": "postgresql",
    "host": "<host>",
    "port": 5432,
    "user": "<user>",
    "password": "<password>",
    "database": "mapgis-dmp",
    "schema": "public",
    "description": "MapGIS DMP 主库"
  }
}
```

别名按环境自行配置，常见命名示例（具体主机 / 口令以本机配置为准）：

| 别名 | 库 | 用途 |
|---|---|---|
| `dmp-pg` | mapgis-dmp | DMP 主库（质检任务、结果、规则） |
| `dolphin-pg` | mapgis-dolphinscheduler | DolphinScheduler 调度库 |
| `datavines-pg` | mapgis-datavines | DataVines 质检引擎库 |
| `kettle-pg` | mapgis-kettle | Kettle 元数据库 |
| `datastore-pg` | mapgis-datastore | 数据汇聚库 |
| `pg-admin` | postgres | 管理库，可 `select datname from pg_database` 探全库 |

新增连接就往这个文件加一条别名。凭据**不要写进仓库、git、记忆文件**。

支持类型与驱动：

| type | 驱动 | 备注 |
|---|---|---|
| `postgresql` | psycopg2 | 需已安装 |
| `mysql` / `mariadb` | pymysql | 需已安装 |
| `sqlite` | 标准库 | 配置项用 `path` 指向 .db 文件 |
| `dm` / `dameng` | pyodbc | 主机需装达梦 ODBC 驱动，配置项含 `driver` |
| `oracle` | pyodbc | 主机需装 Oracle ODBC 驱动，配置项含 `driver` |

## 用法

脚本路径：本 skill 目录下的 `scripts/db_query.py`。Python 用当前环境可用的解释器（需已安装对应驱动）。

下面 `$PY` 为 python 可执行文件，`$S` 为本 skill 的 `scripts/db_query.py`。

### 列出已配置连接

```bash
$PY $S dbs
```

### 连通性检查

```bash
$PY $S ping dmp-pg
```

### 执行 SQL

```bash
$PY $S query dmp-pg "select task_instance_id, check_result from dg_data_quality_result order by create_time desc limit 10"
```

可选参数：

- `--limit N` 最多显示 N 行（SQL 里没写 limit 时用它截断显示）
- `--max-width N` 单元格最大显示宽度，默认 60
- `--allow-write` 允许写操作（默认只读保护，见下）

**只读保护**：语句不是 `SELECT` / `SHOW` / `DESCRIBE` / `EXPLAIN` / `WITH` 开头就直接拒绝，
不会连库。要写操作必须显式加 `--allow-write`，且加之前先跟用户确认。

### 列表

```bash
$PY $S tables dmp-pg --pattern "quality"
$PY $S tables dmp-pg --schema public
```

### 查表结构

```bash
$PY $S schema dmp-pg dg_data_quality_result
```

`describe` 是 `schema` 的别名。

## 排错要点

- **本机没有 psql / mysql 客户端时**，用本 skill 即可，不要临时拼 JDBC / psql。
- **pip 装包建议走国内镜像**（直连 pypi 可能 SSL 失败）：
  ```
  pip install --index-url http://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com <包名>
  ```
- 驱动需装在当前 Python 环境。换解释器时确认该环境已有 `psycopg2` / `pymysql` / `pyodbc`。
- **达梦 / Oracle 走 ODBC**，主机上必须装对应 ODBC 驱动，否则连不上。
- 查远程库时在本机直连配置里的端口，不要假设远端装了 `psql`。

## 常用库速查

- DMP 质检结果表：`dg_data_quality_result`（`check_result` / `check_param` 是核心列）
- DMP 质检规则表：`dg_data_quality_rules`
- DMP 质检关联表：`dg_data_quality_related`
- DMP 任务表：`dg_task` / `dg_task_instance`
- 元数据实例表：`dg_meta_entity_instance`
