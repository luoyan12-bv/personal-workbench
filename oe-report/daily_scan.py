# -*- coding: utf-8 -*-
"""每日账户巡检（凌晨 02:00 跑，在 04:00 日报之前完成）

- 标准投放：扫 EBP 组织全部账户中不在 accounts.txt 的账户 → 查 BASIC_DATA（本月1日~昨天）→
  有消耗就补进 accounts.txt 并提交回仓库，当天 04:00 的日报即按新名单取数
- 全域推广：每周一（北京）额外扫一遍不在 uni_accounts.txt 的账户的 UNI_PROJECT_DATA

环境变量：OE_APP_ID / OE_APP_SECRET / OE_REFRESH_TOKEN / GH_PAT / GH_REPO
"""
import base64
import datetime
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oe_api import OceanEngine  # noqa: E402
import auto_scan  # noqa: E402

D = os.path.dirname(os.path.abspath(__file__))
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")
ORG = os.environ.get("OE_ORG_ID", "1859327397009412")


def log(m):
    print("[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), m), flush=True)


def gh(method, path, payload=None):
    url = "https://api.github.com" + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + GH_PAT)
    req.add_header("Accept", "application/vnd.github+json")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            body = r.read().decode()
            return json.loads(body) if body.strip() else {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def load(fn):
    p = os.path.join(D, fn)
    out = []
    if os.path.exists(p):
        for x in open(p, encoding="utf-8-sig"):
            x = x.strip()
            if x and not x.startswith("#"):
                out.append(x)
    return out


def main():
    bj = datetime.datetime.utcnow() + datetime.timedelta(hours=8)
    end = (bj.date() - datetime.timedelta(days=1)).isoformat()
    start = datetime.date.fromisoformat(end).replace(day=1).isoformat()
    log("巡检区间 %s ~ %s（北京 %s）" % (start, end, bj.strftime("%Y-%m-%d %H:%M")))

    oe = OceanEngine(os.environ["OE_APP_ID"], os.environ["OE_APP_SECRET"],
                     os.environ["OE_REFRESH_TOKEN"])
    oe.refresh()
    log("token ok")
    if oe.new_refresh_token and GH_REPO and GH_PAT:
        from nacl import encoding, public
        pk = gh("GET", "/repos/%s/actions/secrets/public-key" % GH_REPO)
        pub = public.PublicKey(pk["key"].encode(), encoding.Base64Encoder())
        sealed = public.SealedBox(pub).encrypt(oe.new_refresh_token.encode("utf-8"))
        gh("PUT", "/repos/%s/actions/secrets/OE_REFRESH_TOKEN" % GH_REPO, {
            "encrypted_value": base64.b64encode(sealed).decode(), "key_id": pk["key_id"]})
        log("refresh_token 已回写 Secret")

    std = load("accounts.txt")
    uni = load("uni_accounts.txt")
    accounts = oe.ebp_accounts(ORG)
    ids = [a for a, _ in accounts]
    log("组织账户 %d 个｜标准名单 %d｜全域名单 %d" % (len(accounts), len(std), len(uni)))

    # 1) 标准投放巡检：只查 BASIC_DATA（把 uni 名单传全部账户 id，跳过 UNI 查询）
    std, _ = auto_scan.discover(oe, start, end, std, ids)
    log("标准巡检完成：标准名单 %d 个" % len(std))

    # 2) 周一（北京）顺带做全域巡检
    if bj.weekday() == 0:
        log("周一：全域推广巡检（UNI_PROJECT_DATA）")
        _, uni2 = auto_scan.discover(oe, start, end, ids, uni)
        log("全域巡检完成：全域名单 %d 个" % len(uni2))
    else:
        log("非周一，跳过全域巡检")

    print(json.dumps({"ok": True, "std": len(std)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log("FATAL: " + str(e))
        import traceback
        traceback.print_exc()
        sys.exit(1)