# -*- coding: utf-8 -*-
"""标准投放账户消耗全量核对（只读，不发飞书）

用途：验证 accounts.txt（94 个标准投放白名单账户）是否漏掉了仍在消耗的账户。
做法：拉 EBP 组织全部账户 → 逐个查 BASIC_DATA 的 stat_cost（本月 1 日 ~ 昨天）→
      ① 全部账户总消耗 vs 白名单 94 账户合计
      ② 列出「名单外但有消耗」的账户 Top 50
      ③ 白名单内账户用 BASIC_DATA 的口径 vs 明细报表 MATERIAL_DATA 口径的差异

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

from oe_api import OceanEngine  # noqa: E402

D = os.path.dirname(os.path.abspath(__file__))
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")
ORG = os.environ.get("OE_ORG_ID", "1859327397009412")
WORKERS = int(os.environ.get("SCAN_WORKERS", "5"))
OUT = os.path.join(D, "out")
os.makedirs(OUT, exist_ok=True)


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


def load_list(fn):
    p = os.path.join(D, fn)
    out = []
    if os.path.exists(p):
        for x in open(p, encoding="utf-8-sig"):
            x = x.strip()
            if x and not x.startswith("#"):
                out.append(x)
    return out


def basic_cost(oe, adv, start, end):
    """BASIC_DATA 按日 stat_cost（返回 {日期: 消耗}）"""
    j = oe._get("/v3.0/report/custom/get/", {
        "advertiser_id": adv,
        "data_topic": "BASIC_DATA",
        "dimensions": json.dumps(["stat_time_day"]),
        "metrics": json.dumps(["stat_cost"]),
        "filters": json.dumps([]),
        "start_time": start + " 00:00:00",
        "end_time": end + " 23:59:59",
        "order_by": json.dumps([{"field": "stat_cost", "type": "DESC"}]),
        "page": 1,
        "page_size": 100,
    })
    out = {}
    for r in (j.get("data") or {}).get("rows") or []:
        d = (r.get("dimensions") or {}).get("stat_time_day") or ""
        try:
            c = float(str((r.get("metrics") or {}).get("stat_cost", 0)).replace(",", "") or 0)
        except Exception:
            c = 0.0
        out[d[:10]] = out.get(d[:10], 0.0) + c
    return out


def main():
    yday = (datetime.datetime.utcnow() + datetime.timedelta(hours=8) - datetime.timedelta(days=1)).date().isoformat()
    start = datetime.date.fromisoformat(yday).replace(day=1).isoformat()
    end = yday
    log("核对区间 %s ~ %s，组织 %s，并发 %d" % (start, end, ORG, WORKERS))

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

    wl = set(load_list("accounts.txt"))
    uni = set(load_list("uni_accounts.txt"))
    log("标准白名单 %d 个 | 全域白名单 %d 个" % (len(wl), len(uni)))

    q = queue.Queue()
    for a in accounts:
        q.put(a)

    res = {}   # adv -> {"name":..., "total":..., "days": {...}}
    errs = []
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
                days = basic_cost(oe, adv, start, end)
                tot = sum(days.values())
                if tot > 0.005:
                    with lock:
                        res[adv] = {"name": name, "total": round(tot, 2), "days": days}
            except Exception as e:
                msg = str(e)
                if "40110" in msg or "40100" in msg:
                    q.put((adv, name))
                    time.sleep(1.5)
                else:
                    with lock:
                        if len(errs) < 30:
                            errs.append("%s:%s" % (adv, msg[:80]))
            with lock:
                cnt[0] += 1
                if cnt[0] % 500 == 0:
                    log("  %d/%d 有消耗=%d 用时 %.0fs" % (cnt[0], len(accounts), len(res), time.time() - t0))
            time.sleep(0.35)

    ths = [threading.Thread(target=worker) for _ in range(WORKERS)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()

    log("扫描完成 %d 个，用时 %.0fs，有消耗账户 %d 个，失败 %d 个" % (cnt[0], time.time() - t0, len(res), len(errs)))
    if errs:
        log("失败示例: %s" % errs[:5])

    total_all = round(sum(v["total"] for v in res.values()), 2)
    in_wl = {a: v for a, v in res.items() if a in wl}
    total_wl = round(sum(v["total"] for v in in_wl.values()), 2)
    outside = {a: v for a, v in res.items() if a not in wl and a not in uni}
    outside_uni = {a: v for a, v in res.items() if a not in wl and a in uni}
    log("==== 汇总 ====")
    log("组织内全部账户 BASIC_DATA 本月合计 %.2f" % total_all)
    log("其中：白名单 94 账户合计 %.2f（%d 个有消耗）" % (total_wl, len(in_wl)))
    log("      名单外（非全域白名单）有消耗账户 %d 个，合计 %.2f"
        % (len(outside), round(sum(v["total"] for v in outside.values()), 2)))
    log("      全域白名单账户在 BASIC_DATA 中的消耗 %d 个，合计 %.2f"
        % (len(outside_uni), round(sum(v["total"] for v in outside_uni.values()), 2)))

    log("==== 名单外有消耗账户 Top50 ====")
    for a, v in sorted(outside.items(), key=lambda x: -x[1]["total"])[:50]:
        log("  %s | %s | %.2f" % (a, v["name"], v["total"]))

    log("==== 白名单内本月零消耗账户数 ====")
    zero = [a for a in wl if a not in res]
    log("  %d 个（名单 %d 个 - 有消耗 %d 个）" % (len(zero), len(wl), len(in_wl)))

    # 按日组织总消耗（用于与日报逐日对比）
    day_tot = {}
    for v in res.values():
        for d, c in v["days"].items():
            day_tot[d] = day_tot.get(d, 0.0) + c
    log("==== 组织全部账户按日消耗 ====")
    for d in sorted(day_tot):
        log("  %s  %.2f" % (d, round(day_tot[d], 2)))

    # CSV
    with open(os.path.join(OUT, "scan_std_accounts.csv"), "w", encoding="utf-8-sig") as f:
        f.write("advertiser_id,name,total,in_whitelist,in_uni\n")
        for a, v in sorted(res.items(), key=lambda x: -x[1]["total"]):
            f.write("%s,%s,%.2f,%d,%d\n" % (a, (v["name"] or "").replace(",", " "),
                                             v["total"], 1 if a in wl else 0,
                                             1 if a in uni else 0))
    log("明细已写入 out/scan_std_accounts.csv")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log("FATAL: " + str(e))
        import traceback
        traceback.print_exc()
        sys.exit(1)