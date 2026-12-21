# -*- coding: utf-8 -*-
"""每日自动巡检：出报表前全量扫描 EBP 组织账户，把「有消耗但不在名单」的账户自动补进白名单

在 run.py 每天出报表前调用（同一个 OceanEngine 实例，避免 token 二次轮换）：
  1. 标准投放：对不在 accounts.txt 里的账户查 BASIC_DATA（本月 1 日 ~ 昨天）→ 有消耗就补进 accounts.txt
  2. 全域推广：对不在 uni_accounts.txt 里的账户查 UNI_PROJECT_DATA（本月 1 日 ~ 昨天）→ 有消耗就补进 uni_accounts.txt
发现新增会写本地文件 + 提交回仓库（contents API），当次报表即生效。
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

D = os.path.dirname(os.path.abspath(__file__))
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")
ORG = os.environ.get("OE_ORG_ID", "1859327397009412")
WORKERS = int(os.environ.get("SCAN_WORKERS", "5"))

STD_FILE = os.path.join(D, "accounts.txt")
UNI_FILE = os.path.join(D, "uni_accounts.txt")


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


def basic_cost(oe, adv, start, end):
    """BASIC_DATA 按日 stat_cost"""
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
    total = 0.0
    for r in (j.get("data") or {}).get("rows") or []:
        try:
            total += float(str((r.get("metrics") or {}).get("stat_cost", 0)).replace(",", "") or 0)
        except Exception:
            pass
    return total


def _commit(rel_path, local_path, message):
    """把本地文件提交回仓库（不存在则创建）"""
    if not (GH_REPO and GH_PAT):
        return False
    path = "/repos/%s/contents/%s" % (GH_REPO, rel_path)
    cur = gh("GET", path)
    sha = (cur or {}).get("sha")
    body = open(local_path, "rb").read()
    payload = {"message": message,
               "content": base64.b64encode(body).decode(),
               "branch": "main"}
    if sha:
        payload["sha"] = sha
    gh("PUT", path, payload)
    return True


def discover(oe, start, end, std_list, uni_list):
    """全量扫描组织账户，返回 (std_list, uni_list, added_std, added_uni)"""
    accounts = oe.ebp_accounts(ORG)
    log("[自动巡检] 组织账户 %d 个｜标准名单 %d｜全域名单 %d" % (len(accounts), len(std_list), len(uni_list)))

    std_set, uni_set = set(std_list), set(uni_list)
    todo = [(a, n) for a, n in accounts if a not in std_set or a not in uni_set]
    log("[自动巡检] 待检账户 %d 个（区间 %s ~ %s）" % (len(todo), start, end))

    q = queue.Queue()
    for a in todo:
        q.put(a)

    lock = threading.Lock()
    new_std, new_uni = {}, {}
    errs = []
    cnt = [0]
    t0 = time.time()

    def one(adv, name):
        """返回 (std_total, uni_total)；任何一步失败抛异常"""
        st = ut = None
        if adv not in std_set:
            st = basic_cost(oe, adv, start, end)
        if adv not in uni_set:
            rows = oe.uni_daily(adv, start, end)
            ut = sum(r["cost"] for r in rows)
        return st, ut

    def worker():
        while True:
            try:
                adv, name = q.get_nowait()
            except queue.Empty:
                return
            ok = False
            last = ""
            for attempt in range(3):
                try:
                    st, ut = one(adv, name)
                    ok = True
                    break
                except Exception as e:
                    last = str(e)[:90]
                    # 40130=投放账户频控限额，等久一点再试
                    time.sleep(6.0 * (attempt + 1) if "40130" in last else 1.0 * (attempt + 1))
            if ok:
                with lock:
                    if st is not None and st > 0.005:
                        new_std[adv] = (name, round(st, 2))
                        log("[自动巡检] 新增标准账户 %s %s %.2f" % (adv, name, st))
                    if ut is not None and ut > 0.005:
                        new_uni[adv] = (name, round(ut, 2))
                        log("[自动巡检] 新增全域账户 %s %s %.2f" % (adv, name, ut))
            else:
                with lock:
                    errs.append((adv, name, last))
            with lock:
                cnt[0] += 1
                if cnt[0] % 500 == 0:
                    log("  [自动巡检] %d/%d 新增标准=%d 新增全域=%d 失败=%d %.0fs"
                        % (cnt[0], len(todo), len(new_std), len(new_uni), len(errs), time.time() - t0))
            time.sleep(0.35)

    ths = [threading.Thread(target=worker) for _ in range(WORKERS)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()

    log("[自动巡检] 第一轮完成 %d/%d，新增标准 %d 个，新增全域 %d 个，失败 %d 个，用时 %.0fs"
        % (cnt[0], len(todo), len(new_std), len(new_uni), len(errs), time.time() - t0))

    # 第二轮：失败的账户单线程慢速重试（多为 40130 频控/瞬时超时）
    still = []
    if errs:
        log("[自动巡检] 第二轮慢速重试 %d 个" % len(errs))
        for adv, name, last in errs:
            ok = False
            for attempt in range(3):
                try:
                    st, ut = one(adv, name)
                    ok = True
                    break
                except Exception as e:
                    last = str(e)[:90]
                    time.sleep(8.0 * (attempt + 1))
            if ok:
                if st is not None and st > 0.005:
                    new_std[adv] = (name, round(st, 2))
                    log("[自动巡检] 新增标准账户 %s %s %.2f" % (adv, name, st))
                if ut is not None and ut > 0.005:
                    new_uni[adv] = (name, round(ut, 2))
                    log("[自动巡检] 新增全域账户 %s %s %.2f" % (adv, name, ut))
            else:
                still.append("%s:%s" % (adv, last))
            time.sleep(1.2)
        log("[自动巡检] 第二轮结束，仍失败 %d 个" % len(still))
        if still:
            log("[自动巡检] 仍失败示例: %s" % still[:5])

    added_std = sorted(a for a in new_std if a not in std_set)
    added_uni = sorted(a for a in new_uni if a not in uni_set)

    if added_std:
        merged = list(std_list) + added_std
        with open(STD_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(merged) + "\n")
        std_list = merged
        try:
            _commit("oe-report/accounts.txt", STD_FILE,
                    "chore(std): 自动巡检新增 %d 个标准投放账户 %s" % (len(added_std), ",".join(added_std)))
            log("[自动巡检] accounts.txt 已提交（共 %d 个）" % len(merged))
        except Exception as e:
            log("[自动巡检] accounts.txt 提交失败（当次仍生效）: %s" % str(e)[:90])

    if added_uni:
        # 保留原文件里的注释行，把新 ID 追加到末尾
        raw = open(UNI_FILE, encoding="utf-8").read().rstrip("\n").split("\n") if os.path.exists(UNI_FILE) else []
        merged_lines = raw + added_uni
        with open(UNI_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(merged_lines) + "\n")
        uni_list = list(uni_list) + added_uni
        try:
            _commit("oe-report/uni_accounts.txt", UNI_FILE,
                    "chore(uni): 自动巡检新增 %d 个全域账户 %s" % (len(added_uni), ",".join(added_uni)))
            log("[自动巡检] uni_accounts.txt 已提交（共 %d 个）" % len(uni_list))
        except Exception as e:
            log("[自动巡检] uni_accounts.txt 提交失败（当次仍生效）: %s" % str(e)[:90])

    return std_list, uni_list