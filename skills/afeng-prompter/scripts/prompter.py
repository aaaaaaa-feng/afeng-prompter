#!/usr/bin/env python3
"""CLI for the local prompter or SSH tunnel. All writes are explicit."""
import argparse
import os
import datetime
import http.client
import json
import re
import sys
from pathlib import Path

PORT = int(os.environ.get("AFENG_PORT","8716"))


class Error(Exception):
    pass


def request(path, payload=None):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=6)
    try:
        connection.request("POST", "/api/" + path, json.dumps(payload or {}, ensure_ascii=False).encode("utf8"),
                           {"Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json", "X-Afeng": "editor"})
        response = connection.getresponse()
        body = json.loads(response.read())
        if not isinstance(body, dict):
            raise Error("服务返回格式不符。")
        if response.status != 200:
            raise Error(body.get("error", f"HTTP {response.status}"))
        return body
    finally:
        connection.close()


def state():
    value = request("state")
    if value.get("service") != "afeng-prompter/1" or not isinstance(value.get("docs"), list):
        raise Error("未连接到预期的阿峰提词器，停止操作。")
    return value


def read_text(path):
    buf = sys.stdin.buffer.read(400001) if path == "-" else Path(path).expanduser().read_bytes()
    if len(buf) > 400000:
        raise Error("文件过大，请传入纯文本稿。")
    return buf.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def lines(raw):
    return [line.strip() for line in raw.splitlines() if line.strip()]


def parts(raw):
    return [line.replace("｜", "") for line in lines(raw)]


def review(raw, source=None):
    rows = lines(raw)
    clean = parts(raw)
    if not rows or "\x00" in raw:
        raise Error("需要非空 UTF-8 纯文本。")
    if len(raw) > 60000 or len(rows) > 1200 or max(map(len, clean)) > 5000:
        raise Error("每篇最多 6 万字、1200 段，单段最多 5000 字。")
    if source is not None and clean != lines(source):
        raise Error("去掉标记后的正文与原稿不同，请逐段核对文字、标点和换行。")
    marks = []
    long_groups = []
    for i, line in enumerate(rows, 1):
        current = {"soft": [], "force": []}
        skipped = 0
        for m in re.finditer("｜+", line):
            a, b = m.span()
            if (b-a>2 or a==0 or b==len(line) or line[a-1].isspace() or line[a-1] in "「『“‘（《【〔(["
                    or line[b] in "，。！？：；、…,.!?;:）》」』”’】〕％%)]" or not line[b:].strip()):
                raise Error(f"第 {i} 段的标记应放在两组正文之间，标点之后。")
            if line[a-1].isascii() and line[a-1].isalnum() and line[b].isascii() and line[b].isalnum():
                raise Error(f"第 {i} 段的标记可能拆开了英文单词或数字。")
            current["force" if b-a==2 else "soft"].append(a-skipped)
            skipped += b-a
        marks.append(current)
        # Highlight long spans that still need a human or agent to choose a breath.
        longest = max(len(x) for x in re.split(r"[｜。！？!?；，、：;]+", line))
        if longest > 32:
            long_groups.append({"paragraph": i, "characters": longest})
    report = dict(paragraphs=len(rows), characters=sum(map(len, clean)), source_verified=source is not None,
                  pauses=sum(len(m["soft"]) for m in marks), page_turns=sum(len(m["force"]) for m in marks),
                  long_phrases=long_groups)
    return report, marks if "｜" in raw else None


def summary(doc):
    if not doc:
        return None
    data = dict(id=doc["id"], title=doc["title"], paragraphs=len(doc["parts"] if "parts" in doc else parts(doc["text"])))
    data["updated"] = datetime.datetime.fromtimestamp(doc["updated"] / 1000000).astimezone().isoformat(timespec="seconds")
    return data


def status(s):
    return dict(mode=s.get("mode"), font_px=s.get("fontSize"), page=s.get("page"),
                live=summary(s["live"]), paragraph=s["idx"] + 1 if s["live"] else 0,
                playing=bool(s["started"]), library=len(s["docs"]), reader_url=s["readerURL"],
                lan_readers=s["screens"], rendered=s["shown"], simple_requests=s["simple"])


def submit(args):
    if args.op in ("check", "save", "push"):
        if args.file == "-" and args.source == "-":
            raise Error("正文和对照稿不能同时从标准输入读取。")
        raw = read_text(args.file)
        report, cues = review(raw, read_text(args.source) if args.source else None)
        if args.op == "check":
            return report
    s = state()
    docs = sorted(s["docs"], key=lambda d: d["updated"], reverse=True)
    if args.op == "status":
        return status(s)
    if args.op == "list":
        return [summary(d) for d in docs if args.query.casefold() in d["title"].casefold()]
    if args.op == "recall":
        doc = next((d for d in docs if d["id"] == args.id), None)
        if not doc:
            raise Error("找不到这篇稿件，请先 list。")
        raw, title = doc["text"], doc["title"]
        _, cues = review(raw)
    else:
        title = (args.title or "").strip() or parts(raw)[0][:20]
        if len(title)>80:
            raise Error("标题最多 80 字。")
        doc = next((d for d in docs if d["text"] == raw and d["title"] == title), None)
    if cues and s.get("cueFormat") != 1:
        raise Error("此服务尚未支持停顿标记，请先升级提词器。")
    if doc:
        uid = doc["id"]
        live = s["live"] or {}
        unchanged = live.get("id") == uid and live.get("updated") == doc["updated"]
        if args.op == "recall" or (args.op == "push" and not unchanged):
            payload = dict(action="recall", id=uid, updated=doc["updated"], rev=s["rev"])
        else:
            payload = None
    else:
        payload = dict(action=args.op, title=title, text=raw, rev=s["rev"])
    if payload:
        try:
            uid = request("action", payload)["id"]
        except (OSError, ValueError, http.client.HTTPException) as ex:
            raise Error("提交结果暂不确定，请先查 status 和 list，勿重复提交。") from ex
    fresh = state()
    found = next((d for d in fresh["docs"] if d["id"] == uid), None)
    if not found or found["text"] != raw or found["title"] != title:
        raise Error("独立回读与稿件不一致，请检查稿库。")
    if args.op != "save":
        live = fresh["live"] or {}
        if (live.get("id") != uid or live.get("updated") != found["updated"]
                or live.get("parts") != parts(raw) or live.get("cues") != cues):
            raise Error("稿件已保存，上屏可能已被其他操作切换，请检查 status。")
    return dict(operation=args.op, changed=bool(payload), verified=summary(found), **status(fresh))


def main(argv=None):
    parser = argparse.ArgumentParser(description="阿峰提词器 · 稿件与上屏")
    ops = parser.add_subparsers(required=True, dest="op")
    ops.add_parser("status")
    ops.add_parser("list").add_argument("query", nargs="?", default="")
    for action in ("check", "push", "save"):
        sub = ops.add_parser(action)
        sub.add_argument("file", help="UTF-8 纯文本文件，或 - 从标准输入读取")
        sub.add_argument("--source", help="核对未加标记的纯口播稿，保留段落和标点")
        if action != "check":
            sub.add_argument("--title")
    ops.add_parser("recall").add_argument("id")
    try:
        print(json.dumps(submit(parser.parse_args(argv)), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, http.client.HTTPException, Error) as exc:
        print(f"阿峰提词器 · {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
