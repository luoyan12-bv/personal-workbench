# -*- coding: utf-8 -*-
"""名单外有消耗账户的逐日明细 + MATERIAL_DATA 可见性检查（只读）"""
import base64
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oe_api import OceanEngine, clean_rows  # noqa: E402
from scan_std import basic_cost, log  # noqa: E402

D = os.path.dirname(os.path.abspath(__file__))
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")


def save_rt(new_rt):
    if not (new_rt and GH_REPO and GH_PAT):
        return
    from nacl import encoding, public
    url = "https://api.github.com/repos/%s/actions/secrets/public-key" % GH_REPO
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + GH_PAT)
    req.add_header("Accept", "application/vnd.github+json")
    pk = json.loads(urllib.request.urlopen(req, timeout=40).read().decode())
    pub = public.PublicKey(pk["key"].encode(), encoding.Base64Encoder())
    sealed = public.SealedBox(pub).encrypt(new_rt.encode("utf-8"))
    body = json.dumps({"encrypted_value": base64.b64encode(sealed).decode(),
                       "key_id": pk["key_id"]}).encode()
    req = urllib.request.Request(
        "https://api.github.com/repos/%s/actions/secrets/OE_REFRESH_TOKEN" % GH_REPO,
        data=body, method="PUT")
    req.add_header("Authorization", "Bearer " + GH_PAT)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    urllib.request.urlopen(req, timeout=40).read()
    log("refresh_token 已回写 Secret")

OUTSIDE = """1882070703974408 1882980640471451 1882980083611035 1882980084185098 1882980607094796
1882980012406091 1882980639960074 1882980190355907 1882980604722188 1882980606349575
1882924500240643 1882980012986377 1882980011849818 1882980191196503 1882980383603075
1882980382859731 1882980307684362 1882980306578714 1882980307153305 1882980305772873
1882980305222795 1882980303918089 1882980092704772 1882980085927945 1882980093470023
1882980091975112 1882980022533399 1882924501030084 1882980189627528 1882980605512844
1882980524076104 1882980638877723 1882980625272843 1882070221134985 1882980510934116
1882924485869571 1882070215755139 1882980562104660 1882980726889481 1882924545131531""".split()

FAILED = ["1882980578357575", "1879627210987849", "1860602440949000"]


def main():
    yday = (datetime.datetime.utcnow() + datetime.timedelta(hours=8) - datetime.timedelta(days=1)).date().isoformat()
    start = datetime.date.fromisoformat(yday).replace(day=1).isoformat()
    end = yday
    oe = OceanEngine(os.environ["OE_APP_ID"], os.environ["OE_APP_SECRET"],
                     os.environ["OE_REFRESH_TOKEN"])
    oe.refresh()
    save_rt(oe.new_refresh_token)
    log("token ok, 区间 %s ~ %s" % (start, end))

    log("==== 失败重试 3 个 ====")
    for adv in FAILED:
        try:
            days = basic_cost(oe, adv, start, end)
            log("  %s 合计 %.2f  有数天数 %d" % (adv, sum(days.values()), len(days)))
            for d in sorted(days):
                if days[d] > 0.005:
                    log("     %s %.2f" % (d, days[d]))
        except Exception as e:
            log("  %s ERR %s" % (adv, str(e)[:100]))

    log("==== 名单外 40 个账户逐日 ====")
    day_tot = {}
    for adv in OUTSIDE:
        try:
            days = basic_cost(oe, adv, start, end)
        except Exception as e:
            log("  %s ERR %s" % (adv, str(e)[:100]))
            continue
        for d, c in days.items():
            day_tot[d] = day_tot.get(d, 0.0) + c
        nz = ["%s:%.2f" % (d[5:], c) for d, c in sorted(days.items()) if c > 0.005]
        log("  %s 合计 %.2f | %s" % (adv, sum(days.values()), " ".join(nz)))
        time.sleep(0.3)

    log("==== 名单外账户按日合计 ====")
    for d in sorted(day_tot):
        log("  %s  %.2f" % (d, round(day_tot[d], 2)))

    log("==== MATERIAL_DATA 可见性（前 6 大账户）====")
    for adv in OUTSIDE[:6]:
        try:
            raw = oe.material_rows(adv, start, end)
            rows = clean_rows(raw, adv)
            raw_cost = 0.0
            for r in raw:
                try:
                    raw_cost += float(str((r.get("metrics") or {}).get("stat_cost", 0)).replace(",", "") or 0)
                except Exception:
                    pass
            log("  %s raw行=%d raw_cost=%.2f clean行=%d clean_cost=%.2f"
                % (adv, len(raw), raw_cost, len(rows), sum(r["cost"] for r in rows)))
        except Exception as e:
            log("  %s MD ERR %s" % (adv, str(e)[:100]))
        time.sleep(0.3)


if __name__ == "__main__":
    main()