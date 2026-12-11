# -*- coding: utf-8 -*-
"""巨量引擎开放平台 API（GitHub Actions 版）
token 全部走环境变量，不落盘；refresh_token 用完回写 GitHub Secret。
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.oceanengine.com/open_api"

DIMS = ["stat_time_day", "ad_platform_material_content", "cdp_promotion_name"]
METS = ["stat_cost", "convert_cnt", "conversion_cost",
        "attribution_micro_game_0d_roi", "attribution_micro_game_7d_roi"]

# 全域推广（UNI_PROJECT_DATA）指标
UNI_METS = ["all_stat_cost_trend", "all_roi_trend",
            "all_roi_0day_trend", "all_roi_7days_trend"]


class OceanEngine(object):
    def __init__(self, app_id, app_secret, refresh_token, gap=0.75):
        self.app_id = app_id
        self.app_secret = app_secret
        self.refresh_token = refresh_token
        self.gap = gap
        self.access_token = None
        self.new_refresh_token = None

    # ---------- token ----------
    def refresh(self):
        payload = {"app_id": self.app_id, "secret": self.app_secret,
                   "grant_type": "refresh_token", "refresh_token": self.refresh_token}
        req = urllib.request.Request(BASE + "/oauth2/refresh_token/",
                                     data=json.dumps(payload).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=40) as r:
            j = json.loads(r.read().decode("utf-8"))
        if j.get("code") != 0:
            raise RuntimeError("refresh_token 失败: %s %s" % (j.get("code"), j.get("message")))
        d = j["data"]
        self.access_token = d["access_token"]
        rt = d.get("refresh_token")
        if rt and rt != self.refresh_token:
            self.new_refresh_token = rt
        return self.access_token

    # ---------- http ----------
    def _get(self, path, params, retry=6):
        last = ""
        for i in range(retry):
            try:
                q = urllib.parse.urlencode(params, doseq=True)
                req = urllib.request.Request(BASE + path + "?" + q)
                req.add_header("Access-Token", self.access_token)
                with urllib.request.urlopen(req, timeout=45) as r:
                    j = json.loads(r.read().decode("utf-8"))
                code = j.get("code")
                if code == 0:
                    return j
                if code in (40110, 40100, 40105, 50000, 50002):
                    last = "%s:%s" % (code, j.get("message"))
                    time.sleep(1.5 * (i + 1))
                    continue
                raise RuntimeError("%s:%s" % (code, j.get("message")))
            except RuntimeError:
                raise
            except Exception as e:
                last = str(e)
                time.sleep(1.5 * (i + 1))
        raise RuntimeError("retry exhausted: " + last)

    def material_rows(self, advertiser_id, start, end):
        rows = []
        page = 1
        while True:
            j = self._get("/v3.0/report/custom/get/", {
                "advertiser_id": advertiser_id,
                "data_topic": "MATERIAL_DATA",
                "dimensions": json.dumps(DIMS),
                "metrics": json.dumps(METS),
                "filters": json.dumps([]),
                "start_time": start + " 00:00:00",
                "end_time": end + " 23:59:59",
                "order_by": json.dumps([{"field": "stat_cost", "type": "DESC"}]),
                "page": page,
                "page_size": 100,
            })
            data = j.get("data") or {}
            rows.extend(data.get("rows") or [])
            if page >= ((data.get("page_info") or {}).get("total_page") or 1):
                break
            page += 1
            time.sleep(self.gap)
        time.sleep(self.gap)
        return rows

    def uni_daily(self, advertiser_id, start, end):
        """全域推广（UNI_PROJECT_DATA）按日汇总，单次请求即可（9 天量很小）"""
        j = self._get("/v3.0/report/custom/get/", {
            "advertiser_id": advertiser_id,
            "data_topic": "UNI_PROJECT_DATA",
            "dimensions": json.dumps(["stat_time_day"]),
            "metrics": json.dumps(UNI_METS),
            "filters": json.dumps([]),
            "start_time": start + " 00:00:00",
            "end_time": end + " 23:59:59",
            "order_by": json.dumps([{"field": "all_stat_cost_trend", "type": "DESC"}]),
            "page": 1,
            "page_size": 60,
        })
        out = []

        def f(x):
            try:
                return float(str(x).replace(",", "") or 0)
            except Exception:
                return 0.0

        for r in (j.get("data") or {}).get("rows") or []:
            d = (r.get("dimensions") or {}).get("stat_time_day") or ""
            m = r.get("metrics") or {}
            out.append({"date": d[:10],
                        "cost": f(m.get("all_stat_cost_trend")),
                        "roi0": f(m.get("all_roi_0day_trend")),
                        "roi7": f(m.get("all_roi_7days_trend")),
                        "roi": f(m.get("all_roi_trend"))})
        return out

    def ebp_accounts(self, org_id):
        """拉 EBP 组织下全部账户 [(account_id, account_name)]"""
        out, page = [], 1
        while True:
            j = self._get("/2/ebp/advertiser/list/", {
                "enterprise_organization_id": org_id,
                "account_source": "AD",
                "page": page,
                "page_size": 100,
            })
            d = j.get("data") or {}
            for it in d.get("account_list") or []:
                out.append((str(it.get("account_id")), it.get("account_name") or ""))
            pi = d.get("page_info") or {}
            if page >= (pi.get("total_page") or 1):
                break
            page += 1
            time.sleep(0.5)
        return out


def clean_rows(raw_rows, advertiser_id):
    """只保留 material_title 行（丢弃 video_info / image_info 重复侧）"""
    out = []
    for r in raw_rows:
        dims = r.get("dimensions") or {}
        content = dims.get("ad_platform_material_content")
        if not content:
            continue
        try:
            obj = json.loads(content)
        except Exception:
            continue
        title = obj.get("material_title") if isinstance(obj, dict) else None
        if not title:
            continue
        m = r.get("metrics") or {}

        def f(x):
            try:
                return float(str(x).replace(",", "") or 0)
            except Exception:
                return 0.0

        out.append({"date": (dims.get("stat_time_day") or "")[:10],
                    "adv": str(advertiser_id), "title": title,
                    "promo": (dims.get("cdp_promotion_name") or "").strip(),
                    "cost": f(m.get("stat_cost")), "conv": f(m.get("convert_cnt")),
                    "roi0": f(m.get("attribution_micro_game_0d_roi")),
                    "roi7": f(m.get("attribution_micro_game_7d_roi"))})
    return out