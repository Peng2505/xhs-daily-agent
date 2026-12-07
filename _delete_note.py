"""Delete one note from the Xiaohongshu creator backend, by exact title.

用法：
    python _delete_note.py "12月1日AI速览：5件事"

为什么写成脚本：删除按钮和发布按钮一样，**坐标点击无效**（`Input.dispatchMouseEvent`
发过去页面毫无反应），必须走 `DOM.resolveNode` → `Runtime.callFunctionOn(this.click())`。
另外弹窗里的「确定」要按按钮索引取（文本恰为「确定」，排除正文里的「确定要删除」）。

安全约束：
- 只删标题**完全相等**的那一张卡片，不做模糊匹配
- 点「确定」之前必须确认弹窗文案里包含 `确定要删除《<title>》`
- 删完回读列表，确认卡片确实消失，才返回 deleted=true
"""
import json
import sys
import time

from _cdp import CDP

MANAGER = "https://creator.xiaohongshu.com/new/note-manager"


def js_find_and_tag(c, title):
    return c.js(r"""
(() => {
  document.querySelectorAll('[data-hermes-del]').forEach(e => e.removeAttribute('data-hermes-del'));
  const cards = Array.from(document.querySelectorAll('.note-card'));
  const card = cards.find(e => ((e.querySelector('.note-card__title') || {}).innerText || '').trim() === %s);
  if (!card) return 'CARD_NOT_FOUND';
  const btn = card.querySelector('.note-card__action-btn--del');
  if (!btn) return 'DEL_BTN_NOT_FOUND';
  btn.setAttribute('data-hermes-del', '1');
  return 'TAGGED';
})()
""" % json.dumps(title), timeout=30)


def click_marked(c, attr_value):
    doc = c.send("DOM.getDocument", depth=-1)
    sel = '[%s="1"]' % attr_value
    q = c.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector=sel)
    nid = q.get("nodeId")
    if not nid:
        return False
    desc = c.send("DOM.describeNode", nodeId=nid)
    obj = c.send("DOM.resolveNode", backendNodeId=desc["node"]["backendNodeId"])["object"]["objectId"]
    res = c.send("Runtime.callFunctionOn", objectId=obj,
                 functionDeclaration="function(){ this.click(); return 'clicked'; }",
                 returnByValue=True)
    return res.get("result", {}).get("value") == "clicked"


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"deleted": False, "reason": "usage: _delete_note.py <exact title>"}))
        return 2
    title = sys.argv[1]

    c = CDP(url_contains="creator.xiaohongshu.com")
    c.send("Page.enable")
    c.navigate(MANAGER, wait=7)

    tag = js_find_and_tag(c, title)
    if tag != "TAGGED":
        c.close()
        print(json.dumps({"deleted": False, "reason": tag, "title": title}, ensure_ascii=False))
        return 1

    if not click_marked(c, "data-hermes-del"):
        c.close()
        print(json.dumps({"deleted": False, "reason": "CLICK_FAILED", "title": title}, ensure_ascii=False))
        return 1
    time.sleep(2.5)

    # 弹窗必须确认是在删这一篇
    dlg = c.js("""
(() => (document.body.innerText || '').includes('删除后将无法恢复')
       ? (document.body.innerText.match(/确定要删除《[^》]*》/) || [''])[0] : '')()
""", timeout=20)
    print("dialog:", dlg, file=sys.stderr)
    # 弹窗里的小红书会截断长标题（实测「12月7日AI速览：5件事」显示成「12月7日AI速览：」），
    # 所以用前 8 个字符做前缀校验，够唯一区分日期，又不会被截断坑到。
    if not dlg or title[:8] not in dlg:
        # 不是这一篇 → 取消，绝不硬点
        c.js("""
(() => {
  const b = Array.from(document.querySelectorAll('button'))
    .find(e => (e.innerText || '').trim() === '取消');
  if (b) b.click();
  return 'cancelled';
})()
""", timeout=20)
        c.close()
        print(json.dumps({"deleted": False, "reason": "DIALOG_MISMATCH", "dialog": dlg, "title": title},
                         ensure_ascii=False))
        return 1

    # 取按钮列表里文本恰为「确定」的最后一个（排除正文里的「确定要删除」）
    btns = c.js(r"""
JSON.stringify(Array.from(document.querySelectorAll('button')).map((e, i) => {
  const r = e.getBoundingClientRect();
  return {i: i, t: (e.innerText || '').trim(), w: Math.round(r.width)};
}))
""", timeout=30)
    blist = json.loads(btns) if btns else []
    pick = [b for b in blist if b["t"] == "确定" and b["w"] > 0]
    if not pick:
        c.close()
        print(json.dumps({"deleted": False, "reason": "NO_CONFIRM_BTN", "buttons": blist}, ensure_ascii=False))
        return 1
    idx = pick[-1]["i"]

    doc = c.send("DOM.getDocument", depth=-1)
    nids = c.send("DOM.querySelectorAll", nodeId=doc["root"]["nodeId"], selector="button")["nodeIds"]
    if idx >= len(nids):
        c.close()
        print(json.dumps({"deleted": False, "reason": "INDEX_OUT_OF_RANGE"}, ensure_ascii=False))
        return 1

    desc = c.send("DOM.describeNode", nodeId=nids[idx])
    obj = c.send("DOM.resolveNode", backendNodeId=desc["node"]["backendNodeId"])["object"]["objectId"]
    c.send("Runtime.callFunctionOn", objectId=obj,
           functionDeclaration="function(){ this.click(); return 'clicked'; }", returnByValue=True)
    time.sleep(3.5)

    still = c.js(r"""
(() => {
  const titles = Array.from(document.querySelectorAll('.note-card__title')).map(e => e.innerText.trim());
  return JSON.stringify({still_there: titles.includes(%s),
                         dialog_open: (document.body.innerText || '').includes('删除后将无法恢复')});
})()
""" % json.dumps(title), timeout=30)
    state = json.loads(still) if still else {}
    c.close()

    deleted = (not state.get("still_there")) and (not state.get("dialog_open"))
    print(json.dumps({"deleted": deleted, "title": title, **state}, ensure_ascii=False))
    return 0 if deleted else 1


if __name__ == "__main__":
    sys.exit(main())
