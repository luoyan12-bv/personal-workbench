# -*- coding: utf-8 -*-
"""巨量素材日报 · GitHub Actions 主流程

环境变量（GitHub Secrets）:
  OE_APP_ID / OE_APP_SECRET / OE_REFRESH_TOKEN
  FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_CHAT_ID
  GH_PAT（用于把轮换后的 refresh_token 写回 Secret）

行为:
  1. 北京时间去重：同一天只推一次（GitHub repository variable OE_LAST_RUN）
  2. 用 refresh_token 换 access_token，并立即把新 refresh_token 写回 Secret
  3. 拉近 7 天素材数据 → 清洗 → 汇总/出图/出表
  4. 发飞书：汇总文本 + 趋势图 + Top10 图 + xlsx
"""
import base64
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oe_api import OceanEngine, clean_rows
import auto_scan
import month_report
from feishu import Feishu

D = os.path.dirname(os.path.abspath(__file__))
FORCE = os.environ.get("FORCE_PUSH", "0") == "1"
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")

try:
    from zoneinfo import ZoneInfo
    BJT = ZoneInfo("Asia/Shanghai")
except Exception:
    BJT = datetime.timezone(datetime.timedelta(hours=8))


def bj_now():
    return datetime.datetime.now(BJT)


def log(msg):
    print("[%s] %s" % (bj_now().strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


def wait_until_send_time(hour=9, minute=30, max_hours=6.0):
    """GitHub 的 schedule 经常延迟数小时，这里提前触发、等到 09:30 再发。
    当前时间已过目标时刻（延迟太久）则立即发；距离超过 max_hours 则不等待。
    """
    now = bj_now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now >= target:
        log("当前 %s 已过 %02d:%02d，立即发送" % (now.strftime("%H:%M"), hour, minute))
        return
    secs = int((target - now).total_seconds())
    if secs > max_hours * 3600:
        log("距 %02d:%02d 还有 %.1f 小时，超过等待上限 %.0f 小时，不等待"
            % (hour, minute, secs / 3600.0, max_hours))
        return
    log("等待至 %02d:%02d（还有 %.0f 分钟）" % (hour, minute, secs / 60.0))
    time.sleep(secs)
    log("已到 %02d:%02d，开始取数" % (hour, minute))


# ---------------- GitHub 辅助 ----------------
def gh_api(method, path, payload=None):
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
        if e.code == 404 and method == "GET":
            return None
        raise RuntimeError("GitHub %s %s -> %s %s" % (method, path, e.code, e.read().decode()[:200]))


def update_secret(name, value):
    """把明文写进仓库 Actions Secret（libsodium sealed box）"""
    from nacl import encoding, public
    pk = gh_api("GET", "/repos/%s/actions/secrets/public-key" % GH_REPO)
    pub = public.PublicKey(pk["key"].encode(), encoding.Base64Encoder())
    sealed = public.SealedBox(pub).encrypt(value.encode("utf-8"))
    gh_api("PUT", "/repos/%s/actions/secrets/%s" % (GH_REPO, name), {
        "encrypted_value": base64.b64encode(sealed).decode(),
        "key_id": pk["key_id"],
    })


# 去重状态存在仓库文件里（actions/variables 接口需要额外权限，PAT 没有会 404 导致整个 job 失败）
STATE_PATH = "oe-report/state/last_run.txt"


def get_last_run():
    try:
        r = gh_api("GET", "/repos/%s/contents/%s" % (GH_REPO, STATE_PATH))
        if not r or not r.get("content"):
            return None
        return base64.b64decode(r["content"]).decode("utf-8").strip()
    except Exception as e:
        log("读去重标记失败（按未发处理）: %s" % str(e)[:90])
        return None


def set_last_run(value):
    try:
        r = gh_api("GET", "/repos/%s/contents/%s" % (GH_REPO, STATE_PATH))
        payload = {
            "message": "chore(state): 记录日报运行日期 " + value,
            "content": base64.b64encode((value + "\n").encode("utf-8")).decode(),
            "branch": "main",
        }
        if r and r.get("sha"):
            payload["sha"] = r["sha"]
        gh_api("PUT", "/repos/%s/contents/%s" % (GH_REPO, STATE_PATH), payload)
        log("去重标记已写: " + value)
    except Exception as e:
        log("写去重标记失败（不影响已发送的日报）: %s" % str(e)[:90])


# ---------------- 主流程 ----------------
def main():
    today_bj = bj_now().strftime("%Y-%m-%d")
    end = (bj_now().date() - datetime.timedelta(days=1)).isoformat()
    start = datetime.date.fromisoformat(end).replace(day=1).isoformat()
    log("本月区间 %s ~ %s（北京时间，昨日=%s）" % (start, end, end))

    # 1. 去重
    if GH_REPO and GH_PAT and not FORCE:
        last = get_last_run()
        if last == today_bj:
            log("今天（%s）已推送过，跳过。需要重发请手动触发并勾选 force。" % today_bj)
            return 0
    elif FORCE:
        log("FORCE_PUSH=1，跳过去重")

    # 2. 定时触发时，若还没到 09:30 就等到 09:30 再发（抵消 GitHub 调度延迟）
    if os.environ.get("WAIT_SEND") == "1" and os.environ.get("SKIP_SEND") != "1":
        wait_until_send_time(9, 30)

    # 3. 换 token
    oe = OceanEngine(os.environ["OE_APP_ID"], os.environ["OE_APP_SECRET"],
                     os.environ["OE_REFRESH_TOKEN"])
    oe.refresh()
    log("access_token 获取成功")
    if oe.new_refresh_token:
        if GH_REPO and GH_PAT:
            update_secret("OE_REFRESH_TOKEN", oe.new_refresh_token)
            log("新 refresh_token 已写回 Secret")
        else:
            log("本地模式：未回写 Secret（新 refresh_token 已更新到本地文件）")
            with open(os.path.join(D, "refresh_token.local.txt"), "w", encoding="utf-8") as f:
                f.write(oe.new_refresh_token)

    # 3. 拉数
    accs = [x.strip().lstrip("\ufeff") for x in
            open(os.path.join(D, "accounts.txt"), encoding="utf-8-sig") if x.strip()]
    log("白名单账户 %d 个" % len(accs))

    uni_file = os.path.join(D, "uni_accounts.txt")
    uaccs = []
    if os.path.exists(uni_file):
        uaccs = [x.strip().lstrip("\ufeff") for x in
                 open(uni_file, encoding="utf-8-sig") if x.strip() and not x.strip().startswith("#")]

    # 3.0 每日自动巡检：全量扫描 EBP 组织账户，把「有消耗但不在名单」的账户自动补进来
    #     （标准投放查 BASIC_DATA，全域推广查 UNI_PROJECT_DATA；新增会自动提交回仓库，当次生效）
    if os.environ.get("AUTO_SCAN", "1") == "1":
        try:
            accs, uaccs = auto_scan.discover(oe, start, end, accs, uaccs)
            log("自动巡检后：标准名单 %d 个｜全域名单 %d 个" % (len(accs), len(uaccs)))
        except Exception as e:
            log("自动巡检失败（继续用现有名单出报表）: %s" % str(e)[:120])
    rows = []
    ok, failed = 0, []
    t0 = time.time()
    for i, adv in enumerate(accs, 1):
        try:
            rows.extend(clean_rows(oe.material_rows(adv, start, end), adv))
            ok += 1
        except Exception as e:
            failed.append("%s:%s" % (adv, str(e)[:60]))
            log("FAIL %s %s" % (adv, str(e)[:100]))
        if i % 20 == 0:
            log("  %d/%d ok=%d rows=%d %.0fs" % (i, len(accs), ok, len(rows), time.time() - t0))

    log("取数完成 ok=%d fail=%d rows=%d 用时 %.0fs" % (ok, len(failed), len(rows), time.time() - t0))
    if not rows:
        raise RuntimeError("没有取到任何素材数据，终止（failures=%s）" % failed[:3])

    # 3.5 全域推广（UNI_PROJECT_DATA，独立口径，不在素材报表内）
    uni_rows = []
    if uaccs:
        log("全域账户 %d 个" % len(uaccs))
        for adv in uaccs:
            try:
                for r in oe.uni_daily(adv, start, end):
                    r["adv"] = adv
                    uni_rows.append(r)
            except Exception as e:
                log("UNI FAIL %s %s" % (adv, str(e)[:90]))
        uc = sum(r["cost"] for r in uni_rows)
        log("全域汇总 消耗=%.2f" % uc)

    # 4. 出报表（本月累计 + 昨日单日，含全域拆分）
    outdir = os.path.join(D, "out")
    os.makedirs(outdir, exist_ok=True)
    res = month_report.build(rows, uni_rows, uaccs, start, end, end, outdir,
                             len({r["adv"] for r in rows}))
    d = res["data"]
    log("本月 消耗=%.2f（标准 %.2f + 全域 %.2f）当日ROI=%.4f 7日ROI=%.4f"
        % (d["month"]["cost"], d["month"]["std"], d["month"]["uni"],
           d["month"]["roi0"], d["month"]["roi7"]))
    log("昨日 消耗=%.2f（标准 %.2f + 全域 %.2f）当日ROI=%.4f 7日ROI=%.4f"
        % (d["yday"]["cost"], d["yday"]["std"], d["yday"]["uni"],
           d["yday"]["roi0"], d["yday"]["roi7"]))

    # 5. 发飞书
    if os.environ.get("SKIP_SEND") == "1":
        log("SKIP_SEND=1，跳过飞书发送（仅验证取数与出图）")
        log("文本预览:\n" + res["text"])
        log("图片: %s | %s | %s" % (res["kpi"], res["trend"], res["top"]))
        print(json.dumps({"ok": True, "range": [start, end], "sent": 0,
                          "month_cost": round(d["month"]["cost"], 2),
                          "yday_cost": round(d["yday"]["cost"], 2),
                          "uni_cost": round(d["month"]["uni"], 2)},
                         ensure_ascii=False))
        return 0

    fs = Feishu({"feishu_app_id": os.environ["FEISHU_APP_ID"],
                 "feishu_app_secret": os.environ["FEISHU_APP_SECRET"],
                 "chat_id": os.environ["FEISHU_CHAT_ID"]})
    fs.send_image(res["kpi"]); log("KPI 卡片图已发")
    fs.send_image(res["trend"]); log("月度趋势图已发")
    fs.send_image(res["top"]); log("Top10 单元图已发")

    # 6. 记录去重标记
    if GH_REPO and GH_PAT:
        set_last_run(today_bj)

    print(json.dumps({"ok": True, "range": [start, end],
                      "month_cost": round(d["month"]["cost"], 2),
                      "yday_cost": round(d["yday"]["cost"], 2),
                      "uni_cost": round(d["month"]["uni"], 2)},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log("FATAL: " + str(e))
        import traceback
        traceback.print_exc()
        try:
            Feishu({"feishu_app_id": os.environ.get("FEISHU_APP_ID", ""),
                    "feishu_app_secret": os.environ.get("FEISHU_APP_SECRET", ""),
                    "chat_id": os.environ.get("FEISHU_CHAT_ID", "")}).send_text(
                "【巨量素材日报】执行失败：%s" % str(e)[:200])
        except Exception:
            pass
        sys.exit(1)