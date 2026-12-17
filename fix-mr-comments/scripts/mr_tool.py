#!/usr/bin/env python3
"""GitLab MR discussion tool for fix-mr-comments skill.

Subcommands:
  fetch   - Pull all discussions, deduplicate, output JSON + optional Markdown summary
  plan    - Generate plan.json template from fetch output (agent fills accept/reject)
  reply   - Post replies + resolve discussions per a plan JSON (auto-expands dedup groups)
  delete-note - Delete a single note (utility)

Auth: GITLAB_COOKIE + GITLAB_CSRF env vars (never log/persist).
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

# ---------------------------------------------------------------------------
# Windows / locale fix: ensure stdout/stderr use UTF-8
# ---------------------------------------------------------------------------
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def http(method, url, cookie, csrf, data=None, want_json=True, timeout=60):
    """HTTP request with cookie + CSRF. Returns (status, parsed|raw_text)."""
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Cookie", cookie)
    req.add_header("x-csrf-token", csrf)
    req.add_header("Accept", "application/json")
    if body is not None:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if want_json and raw:
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, raw
            return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        if want_json and raw:
            try:
                return e.code, json.loads(raw)
            except json.JSONDecodeError:
                return e.code, raw
        return e.code, raw


def parse_mr_url(url):
    """Extract (base, project_path, mr_iid) from a GitLab MR URL."""
    url = url.strip().rstrip("/")
    m = re.match(r"(https?://[^/]+)/(.+?)/merge_requests/(\d+)(?:[/?#].*)?$", url)
    if not m:
        raise ValueError(f"Invalid MR URL: {url}")
    return m.group(1), m.group(2), int(m.group(3))


def get_project_id(base, project_path, mr_iid, cookie, csrf):
    """Resolve project_id (int) from project path + MR iid."""
    encoded = urllib.parse.quote(project_path, safe="")
    url = f"{base}/api/v4/projects/{encoded}/merge_requests/{mr_iid}"
    code, data = http("GET", url, cookie, csrf)
    if code != 200 or not isinstance(data, dict):
        raise RuntimeError(f"Cannot resolve project_id: HTTP {code}, body={str(data)[:200]}")
    pid = data.get("project_id")
    if not pid:
        raise RuntimeError("MR response missing project_id")
    return int(pid)


# ---------------------------------------------------------------------------
# fetch (with built-in dedup + summary)
# ---------------------------------------------------------------------------

def fetch_discussions(args):
    base, project_path, mr_iid = parse_mr_url(args.mr_url)
    cookie = os.environ.get("GITLAB_COOKIE", "")
    csrf = os.environ.get("GITLAB_CSRF", "")
    if not cookie or not csrf:
        print("Error: GITLAB_COOKIE and GITLAB_CSRF env vars required", file=sys.stderr)
        return 2

    # Fetch all pages
    all_discs = []
    page = 1
    base_url = f"{base}/{project_path}/merge_requests/{mr_iid}/discussions.json"
    while True:
        url = f"{base_url}?per_page=100&page={page}"
        code, data = http("GET", url, cookie, csrf)
        if code != 200 or not isinstance(data, list):
            print(f"Error fetching page {page}: HTTP {code}", file=sys.stderr)
            return 1
        all_discs.extend(data)
        if len(data) < 100:
            break
        page += 1
        if page > 200:
            print("Warning: stopped at 200 pages", file=sys.stderr)
            break

    # Parse raw discussions
    raw_items = []
    for d in all_discs:
        notes = d.get("notes", []) or []
        if not notes:
            continue
        first = notes[0]
        pos = first.get("position") or {}
        raw_items.append({
            "id": d.get("id"),
            "short_id": (d.get("id") or "")[:10],
            "resolved": bool(d.get("resolved")),
            "note_count": len(notes),
            "root_author": (first.get("author") or {}).get("username"),
            "root_author_name": (first.get("author") or {}).get("name"),
            "is_system": bool(first.get("system")),
            "reply_authors": [(n.get("author") or {}).get("username") for n in notes[1:]],
            "file": pos.get("new_path") or pos.get("old_path") or "(general)",
            "line": pos.get("new_line") or pos.get("old_line"),
            "root_body": ((first.get("body") or first.get("note") or "") or "").strip()[:500],
            "created_at": first.get("created_at"),
        })

    # Deduplicate: OpenCodeReview often creates identical comments across runs.
    # Key = (file, line, root_body[:80]); value = representative + all dup IDs
    dedup_seen = {}
    unique = []
    dedup_groups = {}

    for item in raw_items:
        if item["is_system"] or item["note_count"] > 1 or item["resolved"]:
            continue
        dedup_key = (item["file"], item["line"], item["root_body"][:80])
        if dedup_key not in dedup_seen:
            dedup_seen[dedup_key] = len(unique)
            unique.append(item)
            dedup_groups[item["id"]] = [item["id"]]
        else:
            rep_idx = dedup_seen[dedup_key]
            rep_id = unique[rep_idx]["id"]
            dedup_groups[rep_id].append(item["id"])

    target = [r for r in raw_items
              if r["note_count"] == 1 and not r["resolved"] and not r["is_system"]]

    summary = {
        "mr_url": args.mr_url,
        "mr_iid": mr_iid,
        "fetched_pages": page,
        "total_discussions": len(raw_items),
        "by_status": {
            "replied_resolved": sum(1 for r in raw_items if r["note_count"] > 1 and r["resolved"]),
            "replied_unresolved": sum(1 for r in raw_items if r["note_count"] > 1 and not r["resolved"]),
            "unreplied_unresolved": sum(1 for r in raw_items if r["note_count"] == 1 and not r["resolved"] and not r["is_system"]),
            "unreplied_resolved": sum(1 for r in raw_items if r["note_count"] == 1 and r["resolved"] and not r["is_system"]),
        },
        "system_count": sum(1 for r in raw_items if r["is_system"]),
        "system_unresolved": sum(1 for r in raw_items if r["is_system"] and not r["resolved"]),
        "unique_unreplied_count": len(unique),
        "duplicate_count": max(0, len(target) - len(unique)),
        "dedup_groups": dedup_groups,
        "unique_discussions": unique,
        "all_discussions": raw_items,
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f"Fetched {len(raw_items)} discussions ({page} pages)")
    print(f"  Unreplied+unresolved (non-system): {len(target)} raw -> {len(unique)} unique")
    print(f"  System notifications (skipped): {summary['system_unresolved']}")
    print(f"  Dedup groups: {len(dedup_groups)}")
    print(f"Output: {args.output}")

    if args.summary:
        _print_summary_md(unique, summary)

    return 0


def _print_summary_md(unique, summary):
    """Print a Markdown summary table of unique unreplied discussions."""
    print("\n## Unreplied + Unresolved Discussions (deduplicated)\n")
    print("| # | short_id | file:line | type | author | body_preview |")
    print("|---|---|---|---|---|---|")
    for i, d in enumerate(unique, 1):
        line_info = f":L{d['line']}" if d['line'] and d['file'] != '(general)' else ''
        dtype = "line" if d['file'] != '(general)' else "degraded"
        body = d['root_body'][:80].replace('\n', ' ').replace('|', '\\|')
        print(f"| {i} | `{d['short_id']}` | `{d['file']}{line_info}` | {dtype} | {d['root_author']} | {body} |")

    print(f"\n**TL;DR**: {len(unique)} unique issues, {summary['duplicate_count']} duplicates, "
          f"{summary['system_unresolved']} system notifications (skipped)")


def _item_text(item):
    """Join plan/fetch fields used for local policy classification."""
    parts = []
    for key in ("root_body", "reply", "body", "title", "summary"):
        value = item.get(key)
        if value:
            parts.append(str(value))
    return "\n".join(parts)


def classify_item(item):
    """Classify review item kind and severity for reply/resolve policy."""
    text = _item_text(item)
    lower = text.lower()

    if "opencodereview 审查结果" in lower:
        kind = "opencode_review_result"
    elif "opencodereview 降级评论" in lower or "降级评论" in text:
        kind = "opencode_review_downgrade"
    else:
        kind = "normal"

    severity = str(item.get("severity") or item.get("level") or "").strip().lower()
    if not severity:
        severity_patterns = [
            r"(?:severity|严重级别|级别)\s*[:：]?\s*(critical|high)",
            r"\b(critical|high)\b",
            r"(高危|严重)"
        ]
        for pattern in severity_patterns:
            match = re.search(pattern, lower if pattern != r"(高危|严重)" else text, re.IGNORECASE)
            if match:
                severity = match.group(1).lower()
                break
    if severity == "高危":
        severity = "critical"
    elif severity == "严重":
        severity = "high"

    return kind, severity


def should_skip_reply(item):
    """OpenCodeReview result summaries are informational and must not be replied."""
    kind, _ = classify_item(item)
    return kind == "opencode_review_result"


def should_resolve_after_reply(item):
    """Return whether a replied discussion should be resolved."""
    action = str(item.get("action", "")).lower()
    reply = str(item.get("reply", ""))
    kind, severity = classify_item(item)

    # Priority 1: rejected items are replied but never resolved.
    if action == "reject" or reply.startswith("已拒绝"):
        return False

    # Priority 2: critical/high comments remain unresolved after reply.
    if severity in ("critical", "high"):
        return False

    # Priority 3: OpenCodeReview downgrade comments are replied but not resolved.
    if kind == "opencode_review_downgrade":
        return False

    return True


# ---------------------------------------------------------------------------
# plan (generate plan.json template from fetch output)
# ---------------------------------------------------------------------------

def generate_plan(args):
    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)

    unique = data.get("unique_discussions", [])
    dedup_groups = data.get("dedup_groups", {})

    plan = {}
    for d in unique:
        disc_id = d["id"]
        kind, severity = classify_item(d)
        action = "skip" if kind == "opencode_review_result" else "reject"
        plan[disc_id] = {
            "action": action,
            "reply": "",
            "file": d.get("file"),
            "line": d.get("line"),
            "root_body": d.get("root_body"),
            "severity": severity,
            "discussion_kind": kind
        }

    plan_meta = {
        "mr_url": data.get("mr_url"),
        "mr_iid": data.get("mr_iid"),
        "dedup_groups": dedup_groups,
        "plan": plan,
    }

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(plan_meta, f, ensure_ascii=False, indent=2)

    print(f"Generated plan template with {len(plan)} entries -> {args.output}")
    print("Agent should: 1) set action=accept|reject|skip, 2) fill reply text, "
          "3) run `mr_tool.py reply --plan <file>`")
    return 0


# ---------------------------------------------------------------------------
# reply (post replies + resolve per plan, auto-expand dedup groups)
# ---------------------------------------------------------------------------

def post_replies(args):
    base, project_path, mr_iid = parse_mr_url(args.mr_url)
    cookie = os.environ.get("GITLAB_COOKIE", "")
    csrf = os.environ.get("GITLAB_CSRF", "")
    if not cookie or not csrf:
        print("Error: GITLAB_COOKIE and GITLAB_CSRF env vars required", file=sys.stderr)
        return 2

    with open(args.plan, "r", encoding="utf-8") as f:
        plan_data = json.load(f)

    # Support two plan formats:
    # 1. Flat: {disc_id: {action, reply}}
    # 2. With dedup: {plan: {disc_id: ...}, dedup_groups: {...}}
    if "plan" in plan_data and isinstance(plan_data["plan"], dict):
        plan = plan_data["plan"]
        dedup_groups = plan_data.get("dedup_groups", {})
    else:
        plan = plan_data
        dedup_groups = {}

    if not isinstance(plan, dict):
        print("Error: plan must be an object {disc_id: {action, reply}}", file=sys.stderr)
        return 1

    # Expand dedup groups
    expanded = {}
    for rep_id, item in plan.items():
        group_ids = dedup_groups.get(rep_id, [])
        if not group_ids:
            for gid, ids in dedup_groups.items():
                if gid[:10] == rep_id[:10] or rep_id[:10] == gid[:10]:
                    group_ids = ids
                    break
        if not group_ids:
            group_ids = [rep_id]
        for did in group_ids:
            expanded[did] = item

    project_id = get_project_id(base, project_path, mr_iid, cookie, csrf)
    print(f"project_id={project_id}, mr_iid={mr_iid}", file=sys.stderr)
    print(f"Plan: {len(plan)} entries -> {len(expanded)} expanded (dedup)", file=sys.stderr)

    results = []
    for disc_id, item in expanded.items():
        action = item.get("action", "").lower()
        reply_body = item.get("reply", "")
        if action in ("skip", "ignore", "no_reply"):
            print(f"  [{disc_id[:10]}] SKIP: action={action} (no reply, no resolve)", file=sys.stderr)
            results.append({"id": disc_id, "action": action, "ok": True,
                            "skipped": True, "resolve_http": None})
            continue

        if should_skip_reply(item):
            print(f"  [{disc_id[:10]}] SKIP: OpenCodeReview result (no reply, no resolve)", file=sys.stderr)
            results.append({"id": disc_id, "action": action, "ok": True,
                            "skipped": True, "skip_reason": "opencode_review_result",
                            "resolve_http": None})
            continue

        if action not in ("accept", "reject"):
            print(f"  [{disc_id[:10]}] SKIP: unknown action '{action}'", file=sys.stderr)
            results.append({"id": disc_id, "action": action, "ok": False,
                            "error": "unknown action"})
            continue
        if not reply_body:
            print(f"  [{disc_id[:10]}] SKIP: empty reply body", file=sys.stderr)
            results.append({"id": disc_id, "action": action, "ok": False,
                            "error": "empty reply"})
            continue

        # 1) POST note
        note_url = (f"{base}/api/v4/projects/{project_id}/merge_requests/{mr_iid}"
                    f"/discussions/{disc_id}/notes")
        rcode, rdata = http("POST", note_url, cookie, csrf,
                            data={"body": reply_body})
        reply_ok = 200 <= rcode < 300
        note_id = rdata.get("id") if isinstance(rdata, dict) else None

        # 2) PUT resolve only for eligible comments and only after POST success.
        should_resolve = reply_ok and should_resolve_after_reply(item)
        if should_resolve:
            res_url = (f"{base}/api/v4/projects/{project_id}/merge_requests/{mr_iid}"
                       f"/discussions/{disc_id}")
            recode, redata = http("PUT", res_url, cookie, csrf,
                                  data={"resolved": "true"})
            resolve_ok = 200 <= recode < 300
        else:
            recode = None
            resolve_ok = True

        ok = reply_ok and resolve_ok
        status = "OK" if ok else "FAIL"
        print(f"  [{disc_id[:10]}] action={action:6s} {status:4s} "
              f"reply={rcode} resolve={recode} note_id={note_id}", file=sys.stderr)

        results.append({
            "id": disc_id,
            "action": action,
            "reply_body": reply_body,
            "reply_http": rcode,
            "note_id": note_id,
            "resolve_http": recode,
            "resolved": bool(should_resolve and resolve_ok),
            "ok": ok,
        })

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump({"mr_url": args.mr_url, "project_id": project_id,
                   "results": results}, f, ensure_ascii=False, indent=2)

    success = sum(1 for r in results if r["ok"])
    total = len(results)
    print(f"\nReply+resolve done: {success}/{total} succeeded", file=sys.stderr)
    return 0 if success == total else 3


# ---------------------------------------------------------------------------
# delete-note (utility)
# ---------------------------------------------------------------------------

def delete_note(args):
    base, project_path, mr_iid = parse_mr_url(args.mr_url)
    cookie = os.environ.get("GITLAB_COOKIE", "")
    csrf = os.environ.get("GITLAB_CSRF", "")
    project_id = get_project_id(base, project_path, mr_iid, cookie, csrf)
    url = f"{base}/api/v4/projects/{project_id}/merge_requests/{mr_iid}/notes/{args.note_id}"
    code, _ = http("DELETE", url, cookie, csrf, want_json=False)
    print(f"DELETE note {args.note_id}: HTTP {code}")
    return 0 if 200 <= code < 300 else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="GitLab MR discussion tool (fix-mr-comments skill)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch all discussions, deduplicate, output JSON")
    p_fetch.add_argument("mr_url", help="GitLab MR URL")
    p_fetch.add_argument("-o", "--output", required=True, help="Output JSON file")
    p_fetch.add_argument("--summary", action="store_true",
                         help="Also print Markdown summary table to stdout")
    p_fetch.set_defaults(func=fetch_discussions)

    p_plan = sub.add_parser("plan", help="Generate plan.json template from fetch output")
    p_plan.add_argument("-i", "--input", required=True, help="Fetch output JSON")
    p_plan.add_argument("-o", "--output", required=True, help="Plan output JSON")
    p_plan.set_defaults(func=generate_plan)

    p_reply = sub.add_parser("reply", help="Post replies + resolve per plan")
    p_reply.add_argument("mr_url", help="GitLab MR URL")
    p_reply.add_argument("--plan", required=True, help="Plan JSON file")
    p_reply.add_argument("-o", "--output", default="mr_reply_results.json",
                         help="Output results JSON")
    p_reply.set_defaults(func=post_replies)

    p_del = sub.add_parser("delete-note", help="Delete a note (utility)")
    p_del.add_argument("mr_url", help="GitLab MR URL")
    p_del.add_argument("note_id", type=int, help="Note ID to delete")
    p_del.set_defaults(func=delete_note)

    args = parser.parse_args()
    try:
        return args.func(args)
    except (ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
