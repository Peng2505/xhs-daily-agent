#!/usr/bin/env python
"""Build the daily Xiaohongshu (小红书) 图文 assets from a content JSON spec.

Usage:
    python build_publish.py <spec.json>

Spec shape:
    {
      "date": "2026-09-14",
      "title": "9月14日AI速览：5件事",        # <= 20 chars (小红书 hard limit)
      "hook": "90秒看完，不废话",
      "bullets": ["...", "...", "...", "...", "..."],
      "tags": ["AI日报", "大模型", "人工智能"],
      "body_extra": "可选：结尾一句话",
      "sources": [                            # 可选但强烈建议：每条要点对应的已核实原文
        {"name": "Anthropic", "url": "https://www.anthropic.com/news/..."},
      ]
    }

sources 会在正文末尾渲染成一行「来源：名称 URL / …」；缺 url 的条目会告警，
全部缺 url 时不计入。没给 sources 就退回用 body_extra 里手写的那行（向后兼容）。

Writes to out/<date>/:
    cover.html   -> 1080x1440 cover card      (screenshot this with browser_exec)
    points.html  -> 1080x1440 5-bullet card   (screenshot this with browser_exec)
    body.txt     -> exact 标题/正文 to paste into the 小红书 editor
Also prints the body so the agent can copy it straight into the editor.
"""
import html
import json
import os
import re
import sys
from difflib import SequenceMatcher

import datetime as _dt

BASE = os.path.dirname(os.path.abspath(__file__))

PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>
  html,body{{margin:0;padding:0;}}
  body{{width:1080px;height:1440px;box-sizing:border-box;
    background:linear-gradient(150deg,#0b1020 0%,#1b1f4b 55%,#3b1d5e 100%);
    font-family:"Microsoft YaHei","PingFang SC",sans-serif;color:#fff;
    padding:88px 80px;display:flex;flex-direction:column;justify-content:space-between;
    overflow:hidden;}}
  .tag{{display:inline-block;font-size:34px;letter-spacing:2px;
    border:3px solid rgba(255,255,255,.55);border-radius:999px;padding:14px 34px;opacity:.85;}}
  h1{{font-size:{h1size}px;line-height:1.22;margin:52px 0 0;font-weight:900;letter-spacing:2px;}}
  h1 em{{font-style:normal;background:linear-gradient(90deg,#7ef0d0,#7aa2ff);
    -webkit-background-clip:text;background-clip:text;color:transparent;}}
  .sub{{font-size:38px;line-height:1.5;opacity:.8;margin-top:40px;}}
  ul{{list-style:none;padding:0;margin:0;font-size:{lisize}px;line-height:1.6;}}
  li{{margin-bottom:{ligap}px;display:flex;gap:20px;align-items:flex-start;}}
  li b{{color:#7ef0d0;font-weight:900;flex:0 0 auto;}}
  li span{{flex:1 1 auto;}}
  li strong.hl{{color:#ffdd77;font-weight:900;border-radius:3px;padding:0 3px;
    background:linear-gradient(180deg,transparent 60%,rgba(255,221,119,.28) 60%);}}
  .foot{{display:flex;justify-content:space-between;align-items:flex-end;font-size:30px;opacity:.55;}}
</style></head><body>
{content}
</body></html>
"""


_TITLE_OLD = re.compile(r"^\d{1,2}月\d{1,2}日AI速览")
_TITLE_NEW = re.compile(r"^.+｜\d{1,2}/\d{1,2} AI速览$")
_TITLE_RE = re.compile(r"^(?:\d{1,2}月\d{1,2}日AI速览.*|.+｜\d{1,2}/\d{1,2} AI速览)$")

# 标题党用词一律拦掉（2026-12-08 起标题带钩子，但不能变成营销号）
BANNED_TITLE_WORDS = ("震惊", "炸了", "必看", "封神", "崩了", "逆天", "爆了", "惊呆", "吓人", "泪目")
MAX_PREFIX = 10          # 钩子最多 10 字，保证「钩子｜M/D AI速览」≤20 字


def compose_title(spec):
    """标题 = {钩子}｜{M/D} AI速览；没有 title_prefix 时回退到 spec['title']。"""
    prefix = (spec.get("title_prefix") or "").strip()
    if not prefix:
        return (spec.get("title") or "").strip(), ""
    stamp = ""
    try:
        d = _dt.date.fromisoformat(spec.get("date", ""))
        stamp = f"{d.month}/{d.day}"
    except Exception:
        pass
    return (f"{prefix}｜{stamp} AI速览" if stamp else prefix), prefix


def _visual_width(text):
    """粗略估算渲染宽度：中文 1.0，英文/数字 0.55，标点 0.5。"""
    w = 0.0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            w += 1.0
        elif ch in "｜|：:，,。.、（）()":
            w += 0.5
        else:
            w += 0.55
    return w


def _title_size(title):
    """标题字号按**视觉宽度**自适应（可用宽度 ~900px），避免断成两行或缩得太小。"""
    w = _visual_width(title) + len(title) * 0.08    # 给 letter-spacing 留余量
    if w <= 0:
        return 92
    return max(44, min(92, int(900 / w)))


def cover_html(spec):
    content = f"""  <div><span class="tag">AI 日报 · DAILY</span></div>
  <div>
    <h1>{html.escape(spec['title'])}</h1>
    <div class="sub">{html.escape(spec.get('hook', ''))}</div>
  </div>
  <div class="foot"><span>{html.escape(spec.get('handle', ''))}</span><span>{html.escape(spec['date'])}</span></div>"""
    return PAGE.format(h1size=_title_size(spec['title']), lisize=36, ligap=18, content=content)


# 只剥「序号 + 分隔符」形式（1. / 1、/ 1️⃣），不能剥裸数字——
# 否则 "381 个 AI 智能体…" 会被吃成 "个 AI 智能体…"（2026-11-27 已踩）。
_LEAD = re.compile(r"^\s*(?:\d{1,2}\s*[\.\、\)．:：]\s*|[0-9]\ufe0f?\u20e3\s*|\u2b50\ufe0f\s*)")


def _strip_lead(text):
    """Drop a leading '1' / '1️⃣' / '1. ' marker — the card numbers the list itself."""
    return _LEAD.sub("", text).strip()


# ── 重点高亮 ────────────────────────────────────────────────────────────
# spec 里用 **…** 标出重点，卡片渲染成荧光笔效果，笔记正文里剥掉标记。
# 硬约束：每条要点最多 2 处、每处最多 14 字——卡片空间有限，标多了等于没标。
_HL = re.compile(r"\*\*(.+?)\*\*")
MAX_HL_PER_BULLET = 2
MAX_HL_CHARS = 14

# 正文序号：要点用 emoji 数字、来源用圈号，两种形式要能一眼分开（2026-12-08 起）
_BODY_NUM = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣"]
_BODY_SRC = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧"]


def highlight_stats(text):
    """(count, longest) of highlight marks in one bullet, for validation."""
    marks = _HL.findall(text)
    return len(marks), (max(len(m) for m in marks) if marks else 0)


def bullet_html(text):
    """Escape and turn **…** into <strong class="hl">, keeping at most 2 marks."""
    esc = html.escape(text)
    kept = [0]

    def repl(m):
        kept[0] += 1
        if kept[0] > MAX_HL_PER_BULLET:
            return m.group(1)              # 超出上限：只留文字，不加亮
        return f'<strong class="hl">{m.group(1)}</strong>'

    return _HL.sub(repl, esc)


def bullet_plain(text):
    """Same bullet with highlight markers stripped, for the note body."""
    return _HL.sub(r"\1", text)


# ── 时效检查 ────────────────────────────────────────────────────────────
# 2026-12-08 起：优先只用「1 天内」的事件（发布日 −1）；凑不齐才放宽到 2 天，
# 再不够才逐天往后（3 天、4 天…）。脚本按 bullet 末尾的「（M/D）」算天数。
FRESH_MAX_HARD = 3          # 超过这个天数直接 CHECK FAIL（明显超纲）
FRESH_MAX_PREFERRED = 1     # 理想上限：1 天
_DATE_MARK = re.compile(r"[（(](\d{1,2})/(\d{1,2})[）)]\s*$")


def bullet_age(bullet, publish_date):
    """该条要点的事件日期距发布日几天；解析不到日期返回 None。"""
    m = _DATE_MARK.search(bullet.strip())
    if not m:
        return None
    try:
        mm, dd = int(m.group(1)), int(m.group(2))
        pub = _dt.date.fromisoformat(publish_date)
        d = _dt.date(pub.year, mm, dd)
        if d > pub:                     # 事件写成了"未来" → 按去年算（跨年场景）
            d = _dt.date(pub.year - 1, mm, dd)
        return (pub - d).days
    except Exception:
        return None


def check_freshness(spec):
    """返回 [(index, age)]，并就地打印时效诊断。"""
    pub = spec.get("date", "")
    rows = []
    for i, b in enumerate(spec.get("bullets") or [], 1):
        rows.append((i, bullet_age(b, pub)))
    known = [(i, a) for i, a in rows if a is not None]
    if known:
        print("freshness: " + ", ".join(f"b{i}={a}d" for i, a in known))
    for i, a in known:
        if a > FRESH_MAX_HARD:
            print(f"CHECK FAIL: bullet[{i}] 是 {a} 天前的事件，超出时效上限（最多放宽到 {FRESH_MAX_HARD} 天）")
        elif a > FRESH_MAX_PREFERRED:
            print(f"WARN: bullet[{i}] 是 {a} 天前的事件 —— 只有在 {a-1} 天内凑不齐时才允许放宽")
    missing = [i for i, a in rows if a is None]
    if missing:
        print(f"WARN: bullet{missing} 末尾没有「（M/D）」日期标记，无法校验时效")
    return known


# ── 跨天去重 ────────────────────────────────────────────────────────────
# 2026-12-07 事故：第 1 条与 12-05 的第 1 条是同一条新闻（Qwen4-35B-A3B），
# 数字还写得不一样（3B vs 3.8B），只能删了重发。
MAX_SIM = 0.72


def check_history(spec, lookback=3):
    """与前 N 天的 spec 比对每条要点，返回 [(i, date, j, ratio, head), ...]。"""
    import glob

    cur = spec.get("date", "")
    cands = []
    for f in glob.glob(os.path.join(BASE, "specs", "*.json")):
        name = os.path.basename(f)[:-5]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", name) or name >= cur:
            continue
        cands.append((name, f))
    problems = []
    for name, f in sorted(cands)[-lookback:]:
        try:
            with open(f, encoding="utf-8") as fh:
                old = json.load(fh)
        except Exception:
            continue
        for i, b in enumerate(spec.get("bullets") or [], 1):
            a = bullet_plain(_strip_lead(b))
            for j, ob in enumerate(old.get("bullets") or [], 1):
                o = bullet_plain(_strip_lead(ob))
                r = SequenceMatcher(None, a, o).ratio()
                if r >= MAX_SIM:
                    problems.append((i, name, j, round(r, 2), a[:20]))
    return problems


def points_html(spec):
    items = "".join(
        f'<li><b>{i}</b><span>{bullet_html(_strip_lead(b))}</span></li>'
        for i, b in enumerate(spec["bullets"], 1)
    )
    content = f"""  <div><span class="tag">{html.escape(spec['date'])} · AI 速览</span></div>
  <ul>{items}</ul>
  <div class="foot"><span>{html.escape(spec.get('handle', ''))}</span><span>{(spec.get('tags') or [''])[0]}</span></div>"""
    return PAGE.format(h1size=80, lisize=40, ligap=34, content=content)


def source_line(spec):
    """Render {'sources': [{'name','url'}]} into a numbered 来源 block.

    Entries without a url are dropped with a warning — a source name alone
    can't be re-verified later, which is exactly how the 2026-09-14 run lost
    its links. Returns '' when nothing usable is present.

    每条来源单独一行、带圈号（①），与正文的 emoji 序号（1️⃣）区分开。
    """
    parts = []
    for i, s in enumerate(spec.get("sources") or []):
        if isinstance(s, dict):
            name = str(s.get("name") or "").strip()
            url = str(s.get("url") or "").strip()
        else:
            name, url = str(s).strip(), ""
        if not url:
            print(f"WARN: sources[{i}] {name!r} 缺 url，已丢弃（来源名无法回溯核实）")
            continue
        if not url.startswith("http"):
            print(f"WARN: sources[{i}] url 不是 http(s)，已丢弃: {url}")
            continue
        n = len(parts)
        mark = _BODY_SRC[n] if n < len(_BODY_SRC) else f"{n + 1}."
        parts.append(f"{mark} {name} {url}".strip())
    return "来源：\n" + "\n".join(parts) if parts else ""


def build_body(spec):
    # 正文序号：要点用 emoji 数字，来源用圈号，两种形式一眼能分开（2026-12-08 起）
    lines = []
    for i, b in enumerate(spec["bullets"]):
        mark = _BODY_NUM[i] if i < len(_BODY_NUM) else f"{i + 1}."
        lines.append(f"{mark} {bullet_plain(b)}")
    bullets = "\n\n".join(lines)
    tags = " ".join("#" + t.strip("#") + "#" for t in spec.get("tags", []))
    tail = spec.get("body_extra", "").strip()
    body = f"{bullets}"
    for extra in (tail, source_line(spec)):
        if extra:
            body += f"\n\n{extra}"
    if tags:
        body += f"\n\n{tags}"
    return body


def main():
    if len(sys.argv) < 2:
        print("usage: build_publish.py <spec.json>")
        return 2
    with open(sys.argv[1], encoding="utf-8") as fh:
        spec = json.load(fh)

    title, prefix = compose_title(spec)
    if not title:
        print("CHECK FAIL: spec 里既没有 title_prefix 也没有 title")
    if len(title) > 20:
        print(f"WARN: 标题 {len(title)} 字，超过小红书 20 字上限，已截断")
        title = title[:20]
    if prefix:
        if len(prefix) > MAX_PREFIX:
            print(f"CHECK FAIL: title_prefix「{prefix}」{len(prefix)} 字，超过 {MAX_PREFIX} 字上限（钩子+日期要 ≤20）")
        for w in BANNED_TITLE_WORDS:
            if w in prefix:
                print(f"CHECK FAIL: title_prefix 含标题党用词「{w}」，换一种说法")

    body = build_body(spec)
    if len(body) > 1000:
        print(f"WARN: 正文 {len(body)} 字，超过 1000 字上限")

    # 高亮校验：每条 ≤2 处、每处 ≤14 字（卡片空间有限，标多了等于没标）
    total_hl = 0
    for i, b in enumerate(spec["bullets"], 1):
        n, longest = highlight_stats(_strip_lead(b))
        total_hl += n
        if n > MAX_HL_PER_BULLET:
            print(f"WARN: bullet[{i}] 有 {n} 处高亮，超过上限 {MAX_HL_PER_BULLET}，多余的不加亮")
        if longest > MAX_HL_CHARS:
            print(f"WARN: bullet[{i}] 最长一处 {longest} 字，超过 {MAX_HL_CHARS} 字建议值")
        if n == 0:
            print(f"INFO: bullet[{i}] 没有高亮")
    print(f"highlights: {total_hl} 处 / {len(spec['bullets'])} 条")

    # 自检：剥序号不能误伤内容，正文不能残留标记（2026-11-27 的 381 事故）
    for i, b in enumerate(spec["bullets"], 1):
        stripped = _strip_lead(b)
        if not b.strip().endswith(stripped):
            print(f"CHECK FAIL: bullet[{i}] 剥序号后与原文不一致，可能误伤内容 → {stripped[:24]!r}")
    if "**" in body:
        print("CHECK FAIL: 正文里残留 ** 标记，会把星号发出去")

    # 自检：标题必须是「X月X日AI速览…」（2026-12-01 被写成了「AI速览：集体踩刹车」）
    if not _TITLE_RE.match(title):
        print(f"CHECK FAIL: 标题不符合惯例「X月X日AI速览：5件事」，当前 {title!r}")

    # 自检：与前 3 天的 spec 比对，防止同一条新闻连着几天发（2026-12-07 与 12-05 撞车）
    for i, d, j, r, head in check_history(spec):
        print(f"CHECK FAIL: bullet[{i}] 与 {d} 的第 {j} 条高度重复（相似度 {r}）→ {head}…")

    # 自检：时效（优先 1 天内，凑不齐才逐天放宽；超过 3 天直接报错）
    check_freshness(spec)

    outdir = os.path.join(BASE, "out", spec["date"])
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "cover.html"), "w", encoding="utf-8") as fh:
        fh.write(cover_html(dict(spec, title=title)))
    with open(os.path.join(outdir, "points.html"), "w", encoding="utf-8") as fh:
        fh.write(points_html(spec))
    with open(os.path.join(outdir, "body.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"标题（{len(title)}字）: {title}\n\n{body}\n")

    print(f"title[{len(title)}]: {title}")
    print(f"body[{len(body)} chars]:")
    print(body)
    print(f"\nfiles -> {outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
