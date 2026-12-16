# -*- coding: utf-8 -*-
"""账户与数据自检：拉本月数据，按账户汇总消耗，找出 0 消耗 / 异常账户

本地运行：从 refresh_token.local.txt 读 token，跑完写回本地与 Secret
云端运行：从 OE_REFRESH_TOKEN 读 token，跑完写回 Secret
"""
import base64
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

from oe_api import OceanEngine, clean_rows  # noqa: E402

APP_ID = os.environ.get("OE_APP_ID", "1882253411879435")
APP_SECRET = os.environ.get("OE_APP_SECRET", "eb63bc2a4ab10d8f9cde99eca3c12ec501c5c1a5")
GH_PAT = os.environ.get("GH_PAT", "")
GH_REPO = os.environ.get("GH_REPO", "")

RT = os.environ.get("OE_REFRESH_TOKEN", "").strip()
if not RT:
    RT = open(os.path.join(HERE, "refresh_token.local.txt"), encoding="utf-8").read().strip()

YDAY = (datetime.datetime.utcnow() + datetime.timedelta(hours=8) - datetime.timedelta(days=1)).date().isoformat()
START = datetime.date.fromisoformat(YDAY).replace(day=1).isoformat()
END = YDAY


def gh_api(method, path, payload=None):
    url = "https://api.github.com" + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + GH_PAT)
    req.add_header("Accept", "application/vnd.github+json")
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=40) as r:
        body = r.read().decode()
        return json.loads(body) if body.strip() else {}


def update_secret(name, value):
    from nacl import encoding, public
    pk = gh_api("GET", "/repos/%s/actions/secrets/public-key" % GH_REPO)
    pub = public.PublicKey(pk["key"].encode(), encoding.Base64Encoder())
    sealed = public.SealedBox(pub).encrypt(value.encode("utf-8"))
    gh_api("PUT", "/repos/%s/actions/secrets/%s" % (GH_REPO, name), {
        "encrypted_value": base64.b64encode(sealed).decode(),
        "key_id": pk["key_id"],
    })


accs = [x.strip().lstrip("\ufeff") for x in
        open(os.path.join(HERE, "accounts.txt"), encoding="utf-8-sig") if x.strip()]
uni = [x.strip().lstrip("\ufeff") for x in
       open(os.path.join(HERE, "uni_accounts.txt"), encoding="utf-8-sig")
       if x.strip() and not x.strip().startswith("#")]

print("区间 %s ~ %s | 标准账户 %d 个 | 全域账户 %d 个" % (START, END, len(accs), len(uni)))

oe = OceanEngine(APP_ID, APP_SECRET, RT)
oe.refresh()
print("token ok")
if oe.new_refresh_token:
    if GH_PAT and GH_REPO:
        update_secret("OE_REFRESH_TOKEN", oe.new_refresh_token)
        print("新 refresh_token 已回写 Secret")
    else:
        with open(os.path.join(HERE, "refresh_token.local.txt"), "w", encoding="utf-8") as f:
            f.write(oe.new_refresh_token)
        print("新 refresh_token 已写本地文件（本地模式，Secret 未动）")

per = {}
fail = []
t0 = time.time()
for i, a in enumerate(accs, 1):
    try:
        rows = clean_rows(oe.material_rows(a, START, END), a)
        per[a] = {"cost": round(sum(r["cost"] for r in rows), 2),
                  "yday": round(sum(r["cost"] for r in rows if r["date"] == YDAY), 2),
                  "rows": len(rows)}
    except Exception as e:
        fail.append((a, str(e)[:70]))
        per[a] = {"cost": 0.0, "yday": 0.0, "rows": 0}
    if i % 25 == 0:
        print("  进度 %d/%d 用时 %.0fs" % (i, len(accs), time.time() - t0))

total = round(sum(v["cost"] for v in per.values()), 2)
total_y = round(sum(v["yday"] for v in per.values()), 2)
zero_m = [a for a, v in per.items() if v["cost"] <= 0]
zero_y = [a for a, v in per.items() if v["yday"] <= 0]

print("\n==== 标准投放汇总 ====")
print("本月合计 %.2f | 昨日合计 %.2f" % (total, total_y))
print("取数失败 %d 个: %s" % (len(fail), fail[:5]))
print("本月零消耗 %d/%d 个 | 昨日零消耗 %d/%d 个"
      % (len(zero_m), len(accs), len(zero_y), len(accs)))

print("\n==== 昨日有消耗的账户 ====")
for a, v in sorted(per.items(), key=lambda x: -x[1]["yday"]):
    if v["yday"] > 0:
        print("  %s  昨日 %.2f  本月 %.2f" % (a, v["yday"], v["cost"]))

print("\n==== 本月消耗 Top15 ====")
for a, v in sorted(per.items(), key=lambda x: -x[1]["cost"])[:15]:
    print("  %s  本月 %.2f  昨日 %.2f" % (a, v["cost"], v["yday"]))

print("\n==== 本月零消耗账户 ====")
print(", ".join(zero_m) if zero_m else "无")

print("\n==== 全域账户 ====")
uc = 0.0
uc_y = 0.0
for a in uni:
    try:
        rs = oe.uni_daily(a, START, END)
        c = round(sum(r["cost"] for r in rs), 2)
        cy = round(sum(r["cost"] for r in rs if str(r.get("date", ""))[:10] == YDAY), 2)
        uc += c
        uc_y += cy
        print("  %s  本月 %.2f  昨日 %.2f  有数天数 %d" % (a, c, cy, len(rs)))
    except Exception as e:
        print("  %s  全域取数失败 %s" % (a, str(e)[:80]))
print("全域本月 %.2f | 全域昨日 %.2f" % (uc, uc_y))
print("\n==== 总计 ====")
print("本月 %.2f（标准 %.2f + 全域 %.2f）" % (total + uc, total, uc))
print("昨日 %.2f（标准 %.2f + 全域 %.2f）" % (total_y + uc_y, total_y, uc_y))

out = os.path.join(HERE, "out")
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "self_check_accounts.csv"), "w", encoding="utf-8-sig") as f:
    f.write("advertiser_id,month_cost,yday_cost,rows\n")
    for a, v in sorted(per.items(), key=lambda x: -x[1]["cost"]):
        f.write("%s,%.2f,%.2f,%d\n" % (a, v["cost"], v["yday"], v["rows"]))
print("\n明细已写入 out/self_check_accounts.csv")