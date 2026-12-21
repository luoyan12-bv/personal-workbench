# -*- coding: utf-8 -*-
"""核对 Top10 图：本月 & 昨日 的单元（promo）排行（只读）"""
import base64
import datetime
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oe_api import OceanEngine, clean_rows  # noqa: E402

D = os.path.dirname(os.path.abspath(__file__))
GH_REPO = os.environ.get("GH_REPO", "")
GH_PAT = os.environ.get("GH_PAT", "")


def log(m):
    print("[%s] %s" % (datetime.datetime.now().strftime("%H:%M:%S"), m), flush=True)


def save_rt(new_rt):
    if not (new_rt and GH_REPO and GH_PAT):
        return
    from nacl import encoding, public
    req = urllib.request.Request("https://api.github.com/repos/%s/actions/secrets/public-key" % GH_REPO)
    req.add_header("Authorization", "Bearer " + GH_PAT)
    req.add_header("Accept", "application/vnd.github+json")
    pk = json.loads(urllib.request.urlopen(req, timeout=40).read().decode())
    pub = public.PublicKey(pk["key"].encode(), encoding.Base64Encoder())
    sealed = public.SealedBox(pub).encrypt(new_rt.encode("utf-8"))
    body = json.dumps({"encrypted_value": base64.b64encode(sealed).decode(), "key_id": pk["key_id"]}).encode()
    req = urllib.request.Request("https://api.github.com/repos/%s/actions/secrets/OE_REFRESH_TOKEN" % GH_REPO,
                                 data=body, method="PUT")
    req.add_header("Authorization", "Bearer " + GH_PAT)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    urllib.request.urlopen(req, timeout=40).read()


def main():
    start, end, yday = "2026-12-01", "2026-12-20", "2026-12-20"
    oe = OceanEngine(os.environ["OE_APP_ID"], os.environ["OE_APP_SECRET"], os.environ["OE_REFRESH_TOKEN"])
    oe.refresh()
    save_rt(oe.new_refresh_token)

    accs = [x.strip().lstrip("\ufeff") for x in
            open(os.path.join(D, "accounts.txt"), encoding="utf-8-sig") if x.strip()]
    log("账户 %d 个" % len(accs))

    rows = []
    for i, adv in enumerate(accs, 1):
        try:
            rows.extend(clean_rows(oe.material_rows(adv, start, end), adv))
        except Exception as e:
            log("FAIL %s %s" % (adv, str(e)[:80]))
        if i % 30 == 0:
            log("  %d/%d rows=%d" % (i, len(accs), len(rows)))

    def agg(rs):
        a = {}
        for r in rs:
            k = r["promo"] or r["title"] or "-"
            d = a.setdefault(k, {"cost": 0.0, "w7": 0.0, "conv": 0.0, "adv": set()})
            d["cost"] += r["cost"]
            d["w7"] += r["cost"] * r["roi7"]
            d["conv"] += r["conv"]
            d["adv"].add(r["adv"])
        return a

    month = agg(rows)
    log("==== 本月 %s~%s 合计 %.2f，单元数 %d ====" % (start, end, sum(r["cost"] for r in rows), len(month)))
    for k, v in sorted(month.items(), key=lambda x: -x[1]["cost"])[:15]:
        log("  %8.2f | 7日ROI %.2f | 账户 %s | %s" % (v["cost"], v["w7"] / v["cost"] if v["cost"] else 0,
                                                   ",".join(sorted(v["adv"])), k))

    yr = [r for r in rows if r["date"] == yday]
    day = agg(yr)
    log("==== 昨日 %s 合计 %.2f，单元数 %d ====" % (yday, sum(r["cost"] for r in yr), len(day)))
    for k, v in sorted(day.items(), key=lambda x: -x[1]["cost"])[:15]:
        if v["cost"] < 0.01:
            continue
        log("  %8.2f | 7日ROI %.2f | 账户 %s | %s" % (v["cost"], v["w7"] / v["cost"] if v["cost"] else 0,
                                                   ",".join(sorted(v["adv"])), k))


if __name__ == "__main__":
    main()