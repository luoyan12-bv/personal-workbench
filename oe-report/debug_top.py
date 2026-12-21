# -*- coding: utf-8 -*-
"""排查 12-20 大额消耗的单元明细（只读）"""
import base64
import datetime
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oe_api import OceanEngine, clean_rows  # noqa: E402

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
    log("refresh_token 已回写 Secret")


def main():
    oe = OceanEngine(os.environ["OE_APP_ID"], os.environ["OE_APP_SECRET"], os.environ["OE_REFRESH_TOKEN"])
    oe.refresh()
    save_rt(oe.new_refresh_token)

    day = "2026-12-20"
    start, end = "2026-12-01", "2026-12-20"

    for adv in ["1882070703974408", "1882980640471451", "1882980524076104"]:
        log("=" * 20 + " " + adv + " 12-20 原始行 " + "=" * 20)
        raw = oe.material_rows(adv, day, day)
        log("raw 行数 %d" % len(raw))
        for r in raw:
            dims = r.get("dimensions") or {}
            m = r.get("metrics") or {}
            content = dims.get("ad_platform_material_content") or ""
            try:
                obj = json.loads(content)
                obj_keys = ",".join(obj.keys())
                title = obj.get("material_title")
                vid = obj.get("material_id") or obj.get("video_id") or obj.get("image_id")
            except Exception:
                obj_keys, title, vid = "ERR", None, None
            log("  date=%s promo=%r cost=%s conv=%s roi0=%s roi7=%s keys=[%s] title=%r id=%r"
                % (dims.get("stat_time_day"), dims.get("cdp_promotion_name"),
                   m.get("stat_cost"), m.get("convert_cnt"),
                   m.get("attribution_micro_game_0d_roi"), m.get("attribution_micro_game_7d_roi"),
                   obj_keys, (title or "")[:40], vid))

        rows = clean_rows(raw, adv)
        log("clean 行数 %d 合计 %.2f" % (len(rows), sum(r["cost"] for r in rows)))
        for r in rows:
            log("  CLEAN date=%s promo=%r title=%r cost=%.2f conv=%s roi0=%s roi7=%s"
                % (r["date"], r["promo"], (r["title"] or "")[:50], r["cost"], r["conv"], r["roi0"], r["roi7"]))

    # 本月该账户按 promo 聚合
    for adv in ["1882070703974408"]:
        rows = clean_rows(oe.material_rows(adv, start, end), adv)
        agg = {}
        for r in rows:
            k = r["promo"] or r["title"] or "-"
            agg.setdefault(k, 0.0)
            agg[k] += r["cost"]
        log("=" * 20 + " " + adv + " 本月按 promo 聚合 " + "=" * 20)
        for k, v in sorted(agg.items(), key=lambda x: -x[1]):
            log("  %s | %.2f" % (k, v))


if __name__ == "__main__":
    main()