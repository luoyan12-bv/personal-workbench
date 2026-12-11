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
import make_report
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
    start = (datetime.date.fromisoformat(end) - datetime.timedelta(days=6)).isoformat()
    log("目标区间 %s ~ %s（北京时间）" % (start, end))

    # 1. 去重
    if GH_REPO and GH_PAT and not FORCE:
        last = get_last_run()
        if last == today_bj:
            log("今天（%s）已推送过，跳过。需要重发请手动触发并勾选 force。" % today_bj)
            return 0
    elif FORCE:
        log("FORCE_PUSH=1，跳过去重")

    # 2. 换 token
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
    uni = None
    uni_file = os.path.join(D, "uni_accounts.txt")
    if os.path.exists(uni_file):
        uaccs = [x.strip().lstrip("\ufeff") for x in
                 open(uni_file, encoding="utf-8-sig") if x.strip() and not x.strip().startswith("#")]
        log("全域账户 %d 个" % len(uaccs))
        uc, uw0, uw7 = 0.0, 0.0, 0.0
        for adv in uaccs:
            try:
                for r in oe.uni_daily(adv, start, end):
                    uc += r["cost"]
                    uw0 += r["cost"] * r["roi0"]
                    uw7 += r["cost"] * r["roi7"]
            except Exception as e:
                log("UNI FAIL %s %s" % (adv, str(e)[:90]))
        if uc > 0.005:
            uni = {"cost": uc, "w0": uw0, "w7": uw7, "roi0": uw0 / uc,
                   "roi7": uw7 / uc, "accs": len(uaccs)}
            log("全域汇总 消耗=%.2f 当日ROI=%.4f 7日ROI=%.4f" % (uc, uni["roi0"], uni["roi7"]))
        else:
            log("全域账户无消耗，按无全域处理")

    # 4. 出报表
    outdir = os.path.join(D, "out")
    os.makedirs(outdir, exist_ok=True)
    res = make_report.build(rows, start, end, outdir, uni=uni)
    s = res["summary"]
    log("汇总 消耗=%.2f 转化=%d 当日ROI=%.4f 7日ROI=%.4f 素材=%d 账户=%d"
        % (s["total_spend"], s["total_conv"], s["roi1"], s["roi7"],
           s["material_count"], s["account_count"]))

    # 5. 发飞书
    if os.environ.get("SKIP_SEND") == "1":
        log("SKIP_SEND=1，跳过飞书发送（仅验证取数与出表）")
        log("MARKDOWN 预览:\n" + res["markdown"])
        print(json.dumps({"ok": True, "range": [start, end], "sent": 0,
                          "total_spend": s["total_spend"], "total_conv": s["total_conv"],
                          "uni_cost": round(uni["cost"], 2) if uni else 0,
                          "mats": s["material_count"], "accs": s["account_count"]},
                         ensure_ascii=False))
        return 0

    fs = Feishu({"feishu_app_id": os.environ["FEISHU_APP_ID"],
                 "feishu_app_secret": os.environ["FEISHU_APP_SECRET"],
                 "chat_id": os.environ["FEISHU_CHAT_ID"]})
    fs.send_text(res["markdown"]); log("汇总文本已发")
    fs.send_image(res["trend"]); log("趋势图已发")
    fs.send_image(res["top"]); log("Top10 图已发")
    fs.send_file(res["xlsx"]); log("xlsx 已发")

    # 6. 记录去重标记
    if GH_REPO and GH_PAT:
        set_last_run(today_bj)

    print(json.dumps({"ok": True, "range": [start, end],
                      "total_spend": s["total_spend"], "total_conv": s["total_conv"],
                      "uni_cost": round(uni["cost"], 2) if uni else 0},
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