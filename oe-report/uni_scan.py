# -*- coding: utf-8 -*-
"""全域推广账户巡检

每周跑一次：拉 EBP 组织下全部账户，逐个查 UNI_PROJECT_DATA 是否近期有消耗，
把有消耗的账户追加进 uni_accounts.txt（供每日 run.py 使用），并提交回仓库。

环境变量：OE_APP_ID / OE_APP_SECRET / OE_REFRESH_TOKEN / GH_PAT / GH_REPO
"""
import base64
import datetime
import json
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oe_api import OceanEngine

D = os.path.dirname(os.path.abspath(__file__))
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")
ORG = os.environ.get("OE_ORG_ID", "1859327397009412")
LOOKBACK = int(os.environ.get("UNI_LOOKBACK_DAYS", "14"))
WORKERS = int(os.environ.get("UNI_WORKERS", "3"))
FILE = os.path.join(D, "uni_accounts.txt")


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


def load_known():
    if not os.path.exists(FILE):
        return []
    out = []
    for x in open(FILE, encoding="utf-8-sig"):
        x = x.strip()
        if x and not x.startswith("#"):
            out.append(x)
    return out


def main():
    end = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    start = (datetime.date.fromisoformat(end) - datetime.timedelta(days=LOOKBACK - 1)).isoformat()
    log("巡检区间 %s ~ %s，组织 %s" % (start, end, ORG))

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

    accounts = oe.ebp_accounts(ORG)
    log("组织账户 %d 个" % len(accounts))

    q = queue.Queue()
    for a in accounts:
        q.put(a)
    hits = {}
    lock = threading.Lock()
    cnt = [0]
    t0 = time.time()

    def worker():
        while True:
            try:
                adv, name = q.get_nowait()
            except queue.Empty:
                return
            try:
                rows = oe.uni_daily(adv, start, end)
                tot = sum(r["cost"] for r in rows)
                if tot > 0.005:
                    with lock:
                        hits[adv] = (name, round(tot, 2))
                        log("  HIT %s %s %.2f" % (adv, name, tot))
            except Exception as e:
                msg = str(e)
                if "40110" in msg or "40100" in msg:
                    q.put((adv, name))
                    time.sleep(1.5)
            with lock:
                cnt[0] += 1
                if cnt[0] % 500 == 0:
                    log("  %d/%d hits=%d %.0fs" % (cnt[0], len(accounts), len(hits), time.time() - t0))
            time.sleep(0.60)

    ths = [threading.Thread(target=worker) for _ in range(WORKERS)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()

    log("扫描完成 %d 个，命中 %d 个，用时 %.0fs" % (cnt[0], len(hits), time.time() - t0))

    known = load_known()
    merged = list(known)
    added = []
    for adv in hits:
        if adv not in merged:
            merged.append(adv)
            added.append(adv)
    # 已知账户本次没消耗也保留（避免停投一段时间后被误删）
    log("新增 %d 个：%s" % (len(added), added))

    if not added:
        log("无新增，结束")
        return 0

    body = ("# 全域推广（UNI_PROJECT_DATA）账户白名单\n"
            "# 由 uni_scan.py 自动维护：每周全量扫描 EBP 组织账户，发现新的全域账户会自动追加到本文件\n"
            "# 格式：每行一个广告主 ID，# 开头为注释\n" + "\n".join(merged) + "\n")
    with open(FILE, "w", encoding="utf-8") as f:
        f.write(body)

    if GH_REPO and GH_PAT:
        path = "/repos/%s/contents/oe-report/uni_accounts.txt" % GH_REPO
        cur = gh("GET", path)
        sha = (cur or {}).get("sha")
        payload = {"message": "chore(uni): 巡检发现 %d 个全域账户 %s" % (len(added), ",".join(added)),
                   "content": base64.b64encode(body.encode("utf-8")).decode(),
                   "branch": "main"}
        if sha:
            payload["sha"] = sha
        gh("PUT", path, payload)
        log("uni_accounts.txt 已提交（%d 个账户）" % len(merged))
    else:
        log("本地模式，未提交（已写本地文件）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log("FATAL: " + str(e))
        import traceback
        traceback.print_exc()
        sys.exit(1)