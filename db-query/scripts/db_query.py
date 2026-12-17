#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨数据库查询 CLI。

支持 postgresql / mysql / sqlite / dm(达梦) / oracle。
连接配置读 ~/.db-connections.json，别名形如 dmp-pg。

子命令：
  query     执行 SQL（默认只读校验，见 --allow-write）
  tables    列出表
  schema    查看表结构
  describe  同 schema
  ping      连通性检查
  dbs       列出已配置别名

设计要点：
- 达梦/Oracle 走 ODBC（pyodbc），本机已装 DM8 ODBC DRIVER 与 Oracle ODBC。
- PostgreSQL 走 psycopg2，MySQL 走 pymysql，SQLite 走标准库。
- 只读保护：非 SELECT/SHOW/DESCRIBE/EXPLAIN/WITH 开头的语句直接拒绝，
  需要写操作显式加 --allow-write。
"""

import argparse
import json
import os
import sys

CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".db-connections.json")

# 只读语句白名单前缀
READONLY_PREFIXES = ("select", "show", "describe", "desc", "explain", "with")

# 各类型默认 schema
DEFAULT_SCHEMA = {
    "postgresql": "public",
    "mysql": None,
    "sqlite": None,
    "dm": None,
    "oracle": None,
}


def load_connections():
    if not os.path.exists(CONFIG_PATH):
        raise SystemExit(
            "未找到连接配置：{}\n"
            "请先创建该文件，格式见 SKILL.md 的「连接配置」一节。".format(CONFIG_PATH)
        )
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    # 允许 {"alias": {...}} 或 {"connections": {"alias": {...}}}
    if "connections" in data and isinstance(data["connections"], dict):
        data = data["connections"]
    if not data:
        raise SystemExit("连接配置为空：{}".format(CONFIG_PATH))
    return data


def get_connection(alias):
    conns = load_connections()
    if alias not in conns:
        raise SystemExit(
            "未找到别名 '{}'。已配置：{}\n"
            "新增请编辑 {}".format(alias, ", ".join(sorted(conns)), CONFIG_PATH)
        )
    cfg = dict(conns[alias])
    cfg.setdefault("type", "postgresql")
    return cfg


def _require(module_name, db_type):
    try:
        return __import__(module_name)
    except ImportError:
        raise SystemExit(
            "缺少 {} 驱动（数据库类型 {}）。\n"
            "安装命令：\n"
            "  pip install --index-url http://mirrors.aliyun.com/pypi/simple/ "
            "--trusted-host mirrors.aliyun.com {}".format(module_name, module_name)
        )


def connect(cfg):
    """按类型建立连接，返回 (connection, cursor)。"""
    db_type = cfg.get("type", "postgresql").lower()

    if db_type in ("postgresql", "postgres", "pg"):
        psycopg2 = _require("psycopg2", db_type)
        conn = psycopg2.connect(
            host=cfg.get("host", "127.0.0.1"),
            port=int(cfg.get("port", 5432)),
            user=cfg.get("user", "postgres"),
            password=cfg.get("password", ""),
            dbname=cfg.get("database", cfg.get("dbname", "postgres")),
            connect_timeout=int(cfg.get("timeout", 15)),
        )
        return conn, conn.cursor()

    if db_type in ("mysql", "mariadb"):
        pymysql = _require("pymysql", db_type)
        conn = pymysql.connect(
            host=cfg.get("host", "127.0.0.1"),
            port=int(cfg.get("port", 3306)),
            user=cfg.get("user", "root"),
            password=cfg.get("password", ""),
            database=cfg.get("database", cfg.get("dbname", "")),
            charset=cfg.get("charset", "utf8mb4"),
            connect_timeout=int(cfg.get("timeout", 15)),
        )
        return conn, conn.cursor()

    if db_type == "sqlite":
        sqlite3 = _require("sqlite3", db_type)
        path = cfg.get("path") or cfg.get("database")
        if not path:
            raise SystemExit("sqlite 连接需要配置 path 指向 .db 文件")
        conn = sqlite3.connect(path)
        return conn, conn.cursor()

    if db_type in ("dm", "dameng", "oracle"):
        pyodbc = _require("pyodbc", db_type)
        driver = cfg.get("driver")
        if not driver:
            driver = "DM8 ODBC DRIVER" if db_type in ("dm", "dameng") else "Oracle in OraClient12Home1"
        host = cfg.get("host", "127.0.0.1")
        port = cfg.get("port", 5236 if db_type in ("dm", "dameng") else 1521)
        uid = cfg.get("user", "")
        pwd = cfg.get("password", "")
        database = cfg.get("database", cfg.get("dbname", ""))
        if db_type in ("dm", "dameng"):
            dsn = "DRIVER={{{}}};SERVER={};PORT={};UID={};PWD={};DATABASE={}".format(
                driver, host, port, uid, pwd, database
            )
        else:
            dsn = "DRIVER={{{}}};SERVER={};PORT={};UID={};PWD={};DATABASE={}".format(
                driver, host, port, uid, pwd, database
            )
        conn = pyodbc.connect(dsn, timeout=int(cfg.get("timeout", 15)))
        return conn, conn.cursor()

    raise SystemExit("暂不支持的数据库类型：{}".format(db_type))


def fetch_all(cursor, sql, params=None):
    cursor.execute(sql, params) if params else cursor.execute(sql)
    cols = [d[0] for d in cursor.description] if cursor.description else []
    rows = cursor.fetchall()
    return cols, rows


def print_table(cols, rows, max_width=60, row_limit=None):
    """把结果打成对齐的文本表格。"""
    if not cols:
        print("(无结果)")
        return

    cells = []
    for row in rows:
        item = []
        for value in row:
            if value is None:
                text = "NULL"
            elif isinstance(value, bytes):
                text = "<bytes {}>".format(len(value))
            else:
                text = str(value)
            text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
            if len(text) > max_width:
                text = text[: max_width - 3] + "..."
            item.append(text)
        cells.append(item)

    truncated = False
    if row_limit and len(cells) > row_limit:
        cells = cells[:row_limit]
        truncated = True

    widths = [len(str(c)) for c in cols]
    for item in cells:
        for idx, text in enumerate(item):
            if len(text) > widths[idx]:
                widths[idx] = len(text)

    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    print(sep)
    print("| " + " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(cols)) + " |")
    print(sep)
    for item in cells:
        print("| " + " | ".join(text.ljust(widths[i]) for i, text in enumerate(item)) + " |")
    print(sep)
    print("共 {} 行".format(len(rows)))
    if truncated:
        print("（已截断显示前 {} 行）".format(row_limit))


def guard_readonly(sql, allow_write):
    if allow_write:
        return
    stripped = sql.strip().lstrip("(;").strip().lower()
    if not stripped.startswith(READONLY_PREFIXES):
        raise SystemExit(
            "只读保护：该语句不是 SELECT/SHOW/DESCRIBE/EXPLAIN/WITH，已拒绝。\n"
            "确需执行写操作请加 --allow-write。"
        )


def cmd_query(args):
    cfg = get_connection(args.alias)
    guard_readonly(args.sql, args.allow_write)
    conn, cursor = connect(cfg)
    try:
        cols, rows = fetch_all(cursor, args.sql)
        print_table(cols, rows, max_width=args.max_width, row_limit=args.limit)
    finally:
        try:
            cursor.close()
        except Exception:
            pass
        conn.close()


def cmd_tables(args):
    cfg = get_connection(args.alias)
    db_type = cfg.get("type", "postgresql").lower()
    schema = args.schema or DEFAULT_SCHEMA.get(db_type)

    if db_type in ("postgresql", "postgres", "pg"):
        sql = (
            "select table_name, table_type from information_schema.tables "
            "where table_schema = %s order by table_name"
        )
        params = (schema or "public",)
    elif db_type in ("mysql", "mariadb"):
        sql = "select table_name, table_type from information_schema.tables " \
              "where table_schema = %s order by table_name"
        params = (schema or cfg.get("database", ""),)
    elif db_type == "sqlite":
        sql = "select name as table_name, type as table_type from sqlite_master " \
              "where type in ('table','view') order by name"
        params = None
    else:
        # 达梦 / Oracle 走 all_tables
        sql = "select table_name, 'TABLE' as table_type from user_tables order by table_name"
        params = None

    conn, cursor = connect(cfg)
    try:
        cols, rows = fetch_all(cursor, sql, params)
        if args.pattern:
            import re
            regex = re.compile(args.pattern, re.IGNORECASE)
            rows = [r for r in rows if any(regex.search(str(v or "")) for v in r)]
        print_table(cols, rows, max_width=args.max_width)
    finally:
        try:
            cursor.close()
        except Exception:
            pass
        conn.close()


def cmd_schema(args):
    cfg = get_connection(args.alias)
    db_type = cfg.get("type", "postgresql").lower()
    schema = args.schema or DEFAULT_SCHEMA.get(db_type)

    if db_type in ("postgresql", "postgres", "pg"):
        sql = (
            "select column_name, data_type, is_nullable, column_default "
            "from information_schema.columns where table_name = %s "
            "and table_schema = %s order by ordinal_position"
        )
        params = (args.table, schema or "public")
    elif db_type in ("mysql", "mariadb"):
        sql = (
            "select column_name, column_type, is_nullable, column_default "
            "from information_schema.columns where table_name = %s "
            "and table_schema = %s order by ordinal_position"
        )
        params = (args.table, schema or cfg.get("database", ""))
    elif db_type == "sqlite":
        sql = "pragma table_info({})".format(args.table.replace('"', ""))
        params = None
    else:
        sql = (
            "select column_name, data_type, nullable, data_default "
            "from user_tab_columns where table_name = upper(:t) order by column_id"
        )
        params = {"t": args.table}

    conn, cursor = connect(cfg)
    try:
        cols, rows = fetch_all(cursor, sql, params)
        if not rows:
            print("表 {} 无字段信息（表名可能带 schema 前缀，或该表不存在）".format(args.table))
        else:
            print_table(cols, rows, max_width=args.max_width)
    finally:
        try:
            cursor.close()
        except Exception:
            pass
        conn.close()


def cmd_ping(args):
    cfg = get_connection(args.alias)
    conn, cursor = connect(cfg)
    try:
        cursor.execute("select 1")
        cursor.fetchall()
        print("OK  {} ({}) 连通".format(args.alias, cfg.get("type", "postgresql")))
    except Exception as exc:
        print("FAIL {} 连接失败：{}".format(args.alias, exc))
        raise SystemExit(1)
    finally:
        try:
            cursor.close()
        except Exception:
            pass
        conn.close()


def cmd_dbs(args):
    conns = load_connections()
    print("已配置连接（{}）：".format(CONFIG_PATH))
    for alias in sorted(conns):
        cfg = conns[alias]
        print(
            "  {:<16} {:<12} {}:{}/{}".format(
                alias,
                cfg.get("type", "postgresql"),
                cfg.get("host", "-"),
                cfg.get("port", "-"),
                cfg.get("database", cfg.get("path", "-")),
            )
        )


def build_parser():
    parser = argparse.ArgumentParser(
        prog="db_query.py",
        description="跨数据库查询工具（postgresql / mysql / sqlite / dm / oracle）",
    )
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("query", help="执行 SQL")
    p.add_argument("alias", help="连接别名")
    p.add_argument("sql", help="要执行的 SQL")
    p.add_argument("--allow-write", action="store_true", help="允许写操作（默认只读保护）")
    p.add_argument("--limit", type=int, default=0, help="最多显示多少行（0=不限）")
    p.add_argument("--max-width", type=int, default=60, help="单元格最大显示宽度")
    p.set_defaults(func=cmd_query)

    p = sub.add_parser("tables", help="列出表")
    p.add_argument("alias")
    p.add_argument("--schema", help="schema 名")
    p.add_argument("--pattern", help="正则过滤表名")
    p.add_argument("--max-width", type=int, default=60)
    p.set_defaults(func=cmd_tables)

    p = sub.add_parser("schema", help="查看表结构")
    p.add_argument("alias")
    p.add_argument("table", help="表名")
    p.add_argument("--schema", help="schema 名")
    p.add_argument("--max-width", type=int, default=60)
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("describe", help="查看表结构（schema 的别名）")
    p.add_argument("alias")
    p.add_argument("table")
    p.add_argument("--schema")
    p.add_argument("--max-width", type=int, default=60)
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("ping", help="连通性检查")
    p.add_argument("alias")
    p.set_defaults(func=cmd_ping)

    p = sub.add_parser("dbs", help="列出已配置别名")
    p.set_defaults(func=cmd_dbs)

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if not getattr(args, "command", None):
        parser.print_help()
        sys.exit(1)
    try:
        args.func(args)
    except SystemExit:
        raise
    except Exception as exc:
        # 数据库报错的可读性远好于 Python traceback，这里截成一行提示
        msg = str(exc).strip().splitlines()
        head = msg[0] if msg else exc.__class__.__name__
        print("查询失败：{}".format(head), file=sys.stderr)
        for line in msg[1:6]:
            print("  {}".format(line), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
