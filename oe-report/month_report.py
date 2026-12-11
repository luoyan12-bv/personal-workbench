# -*- coding: utf-8 -*-
"""月度口径日报：本月累计（1 日 ~ 昨天）+ 昨日单日，含全域推广拆分

产出：
  - 文字（三段式，与既有飞书模板一致）
  - KPI 双卡片图 chart_kpi.png
  - 本月每日消耗与 ROI 堆叠图 chart_month_trend.png
  - 本月消耗 Top10 素材图 chart_month_top10.png
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib.ticker import FuncFormatter


def _font():
    names = {f.name for f in fm.fontManager.ttflist}
    for cand in ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Source Han Sans SC",
                 "WenQuanYi Micro Hei", "Arial Unicode MS"]:
        if cand in names:
            plt.rcParams["font.sans-serif"] = [cand]
            break
    plt.rcParams["axes.unicode_minus"] = False


def agg_std(items):
    cost = sum(r["cost"] for r in items)
    conv = sum(r["conv"] for r in items)
    w0 = sum(r["cost"] * r["roi0"] for r in items)
    w7 = sum(r["cost"] * r["roi7"] for r in items)
    return {"cost": cost, "conv": conv,
            "roi0": (w0 / cost) if cost else 0.0,
            "roi7": (w7 / cost) if cost else 0.0,
            "cpa": (cost / conv) if conv else 0.0}


def agg_uni(items):
    cost = sum(r["cost"] for r in items)
    w0 = sum(r["cost"] * r["roi0"] for r in items)
    w7 = sum(r["cost"] * r["roi7"] for r in items)
    return {"cost": cost,
            "roi0": (w0 / cost) if cost else 0.0,
            "roi7": (w7 / cost) if cost else 0.0}


def combine(std, uni):
    tot = std["cost"] + uni["cost"]
    if not tot:
        return {"cost": 0.0, "roi0": 0.0, "roi7": 0.0}
    return {"cost": tot,
            "roi0": (std["cost"] * std["roi0"] + uni["cost"] * uni["roi0"]) / tot,
            "roi7": (std["cost"] * std["roi7"] + uni["cost"] * uni["roi7"]) / tot}


def days_between(start, end):
    import datetime
    a = datetime.date.fromisoformat(start)
    b = datetime.date.fromisoformat(end)
    out = []
    while a <= b:
        out.append(a.isoformat())
        a += datetime.timedelta(days=1)
    return out


# ---------------- 图 1：KPI 双卡片 ----------------
def draw_kpi(data, outdir):
    _font()
    fig = plt.figure(figsize=(12.8, 8.8), dpi=180)
    fig.patch.set_facecolor("#f1f5f9")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")

    ax.text(5, 95.5, "巨量素材数据总览", fontsize=26, weight="bold", color="#0f172a")
    ax.text(5, 90.3, "%s ~ %s　｜　标准投放 %d 个账户 + 全域推广 %d 个账户"
            % (data["start"], data["end"][5:], data["std_accs"], data["uni_accs"]),
            fontsize=12, color="#64748b")

    cards = []
    for tag, title, color in (("month", data["month_title"], "#1d4ed8"),
                              ("yday", data["yday_title"], "#0d9488")):
        d = data[tag]
        cards.append((title, color,
                      "标准 %s  +  全域 %s" % (format(d["std"], ",.2f"), format(d["uni"], ",.2f")), [
                          ("总消耗（元，含全域）", "{:,.2f}".format(d["cost"])),
                          ("当日ROI（合计）", "{:.4f}".format(d["roi0"])),
                          ("7日ROI（合计）", "{:.4f}".format(d["roi7"])),
                          ("标准投放转化（个）", "{:,.0f}".format(d["conv"])),
                          ("标准投放CPA（元）", "{:.4f}".format(d["cpa"])),
                      ]))

    for idx, (title, color, sub, items) in enumerate(cards):
        x0 = 4.5 + idx * 47
        w, h, y0 = 44, 52, 30
        ax.add_patch(FancyBboxPatch((x0, y0), w, h, boxstyle="round,pad=0.6,rounding_size=1.6",
                                    linewidth=0, facecolor="white", zorder=1))
        ax.add_patch(FancyBboxPatch((x0, y0 + h - 11), w, 11,
                                    boxstyle="round,pad=0.6,rounding_size=1.6",
                                    linewidth=0, facecolor=color, zorder=2, alpha=0.10))
        ax.text(x0 + 2.0, y0 + h - 4.4, title, fontsize=13.5, weight="bold", color=color, zorder=3)
        ax.text(x0 + 2.0, y0 + h - 9.0, sub, fontsize=9.0, color="#94a3b8", zorder=3)
        for i, (label, value) in enumerate(items):
            yy = y0 + h - 16.4 - i * 7.4
            ax.text(x0 + 3.0, yy + 0.7, label, fontsize=9.6, color="#64748b", zorder=3)
            ax.text(x0 + 3.0, yy - 2.6, value, fontsize=16.5, weight="bold",
                    color="#0f172a", zorder=3)

    # 全域推广条
    u = data["uni"]
    ax.add_patch(FancyBboxPatch((4.5, 10.5), 91, 16,
                                boxstyle="round,pad=0.6,rounding_size=1.6",
                                linewidth=0, facecolor="#ecfdf5", zorder=1))
    ax.text(7.0, 22.4, "全域推广", fontsize=12.5, weight="bold", color="#0f766e", zorder=3)
    ax.text(19.0, 22.3, "账户 %s" % "、".join(u["ids"]), fontsize=10.2,
            color="#0f766e", zorder=3)
    ax.text(7.0, 18.2, "本月累计 %s 元　｜　当日ROI %.2f　｜　7日ROI %.2f"
            % (format(u["cost"], ",.2f"), u["roi0"], u["roi7"]),
            fontsize=12.2, weight="bold", color="#0f172a", zorder=3)
    ax.text(7.0, 13.8, "昨日单日 %s 元　｜　本月其余 %d 天合计 %s 元　｜　每周一自动巡检全组织"
            % (format(u["yday"], ",.2f"), u["rest_days"], format(u["rest"], ",.2f")),
            fontsize=10.0, color="#475569", zorder=3)

    ax.text(4.5, 5.4,
            "口径：ROI 按消耗加权合并（全域用全域当日/7日ROI）；转化与CPA仅素材报表口径，全域无转化口径；单位：元",
            fontsize=9.2, color="#94a3b8")

    p = os.path.join(outdir, "chart_kpi.png")
    plt.savefig(p, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close()
    return p


# ---------------- 图 2：本月每日消耗与 ROI ----------------
def draw_trend(data, outdir):
    _font()
    days = data["days"]
    labels = [d["date"][5:] for d in days]
    std = [d["std"] for d in days]
    uni = [d["uni"] for d in days]
    costs = [d["cost"] for d in days]
    r0 = [d["roi0"] for d in days]
    r7 = [d["roi7"] for d in days]
    x = list(range(len(days)))
    MX = max(costs) if costs else 1.0

    fig, ax = plt.subplots(figsize=(11.8, 5.9), dpi=170)
    fig.patch.set_facecolor("white")
    ax.bar(x, std, color="#3b82f6", width=0.58, label="标准投放消耗", zorder=2)
    ax.bar(x, uni, bottom=std, color="#22b8cf", width=0.58, label="全域推广消耗", zorder=2)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)

    for i, c in zip(x, costs):
        if c <= 0:
            continue
        if uni[i] > 1:
            ax.text(i, c + MX * 0.028, "{:,.0f}".format(c), ha="center", va="bottom",
                    fontsize=10.2, color="#0c8599", weight="bold", zorder=8,
                    path_effects=[pe.withStroke(linewidth=3.0, foreground="white")])
        elif c >= MX * 0.28:
            ax.text(i, c - MX * 0.05, "{:,.0f}".format(c), ha="center", va="center",
                    fontsize=9.6, color="white", weight="bold", zorder=6)
        else:
            ax.text(i, c + MX * 0.022, "{:,.0f}".format(c), ha="center", va="bottom",
                    fontsize=8.8, color="#1e40af", zorder=6,
                    path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])

    last = len(days) - 1
    if uni[last] > 1:
        ax.text(last + 0.36, costs[last] * 0.52, "其中\n全域\n%s" % format(uni[last], ",.0f"),
                ha="left", va="center", fontsize=8.0, color="#0c8599", weight="bold", zorder=7,
                path_effects=[pe.withStroke(linewidth=2.8, foreground="white")])

    ax.set_ylabel("消耗 (元)", color="#1e3a8a", fontsize=11)
    ax.tick_params(axis="y", labelcolor="#1e3a8a")
    ax.set_ylim(0, MX * 1.24)
    ax.set_xlim(-0.65, len(days) - 0.35 + (1.35 if uni[last] > 1 else 0.4))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, p: "{:,.0f}".format(v)))
    ax.grid(axis="y", ls="--", alpha=0.3, zorder=0)

    ax2 = ax.twinx()
    ax2.plot(x, r0, color="#ef4444", marker="o", ms=5, lw=2.1, label="当日ROI（合计）", zorder=5)
    ax2.plot(x, r7, color="#f59e0b", marker="s", ms=5, lw=2.1, ls="--", label="7日ROI（合计）", zorder=5)
    ax2.set_ylabel("ROI", color="#b45309", fontsize=11)
    ax2.set_ylim(0, max(1.34, max(r7 + r0) * 1.3))

    peak = max(range(len(r7)), key=lambda i: r7[i])
    ax2.annotate("峰值 %.2f" % r7[peak], (peak, r7[peak]), textcoords="offset points",
                 xytext=(-4, 16), ha="center", fontsize=9, color="#b45309", weight="bold",
                 path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])
    ax2.annotate("末日\n当日%.2f\n7日%.2f" % (r0[last], r7[last]), (last, r7[last]),
                 textcoords="offset points", xytext=(50, 4), ha="left", va="center",
                 fontsize=8.8, color="#b45309",
                 path_effects=[pe.withStroke(linewidth=2.6, foreground="white")])

    ax.set_title("本月每日消耗与 ROI（%s ~ %s）· 含全域推广"
                 % (data["start"], data["end"][5:]), fontsize=14.5, pad=14, weight="bold")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=9.2, framealpha=0.92)
    plt.tight_layout()
    p = os.path.join(outdir, "chart_month_trend.png")
    plt.savefig(p, facecolor="white", bbox_inches="tight")
    plt.close()
    return p


# ---------------- 图 3：Top10 素材 ----------------
def draw_top(rows, start, end, outdir, limit=10):
    _font()
    agg = {}
    for r in rows:
        t = r.get("promo") or r.get("title") or "-"
        d = agg.setdefault(t, {"cost": 0.0, "w7": 0.0})
        d["cost"] += r["cost"]
        d["w7"] += r["cost"] * r["roi7"]
    top = sorted(agg.items(), key=lambda kv: kv[1]["cost"], reverse=True)[:limit]
    top = top[::-1]

    names, costs, rois = [], [], []
    for name, d in top:
        names.append(name if len(name) <= 44 else name[:43] + "…")
        costs.append(d["cost"])
        rois.append(d["w7"] / d["cost"] if d["cost"] else 0)

    fig, ax = plt.subplots(figsize=(12.6, 7.0), dpi=170)
    fig.patch.set_facecolor("white")
    y = range(len(names))
    ax.barh(list(y), costs, color="#3b82f6", height=0.62, zorder=2)
    ax.set_yticks(list(y))
    ax.set_yticklabels(names, fontsize=9.6)
    mx = max(costs) if costs else 1
    for i, (c, r) in zip(y, zip(costs, rois)):
        ax.text(c + mx * 0.012, i, "{:,.0f} 元 ｜ 7日ROI {:.2f}".format(c, r),
                va="center", fontsize=9.4, color="#1e3a8a")
    ax.set_xlim(0, mx * 1.34)
    ax.set_xlabel("本月消耗（元）", fontsize=11)
    ax.grid(axis="x", ls="--", alpha=0.3, zorder=0)
    ax.set_title("本月消耗 Top10 单元 · 标准投放（%s ~ %s）" % (start, end[5:]),
                 fontsize=14, pad=12, weight="bold")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    plt.tight_layout()
    p = os.path.join(outdir, "chart_month_top10.png")
    plt.savefig(p, facecolor="white", bbox_inches="tight")
    plt.close()
    return p


# ---------------- 主入口 ----------------
def build(rows, uni_rows, uni_ids, start, end, yday, outdir, std_accs):
    os.makedirs(outdir, exist_ok=True)

    y_rows = [r for r in rows if r["date"] == yday]
    y_uni = [r for r in uni_rows if r["date"] == yday]
    rest_uni = [r for r in uni_rows if r["date"] != yday]

    m_std = agg_std(rows)
    m_uni = agg_uni(uni_rows)
    m_all = combine(m_std, m_uni)

    y_std = agg_std(y_rows)
    y_uni_a = agg_uni(y_uni)
    y_all = combine(y_std, y_uni_a)

    # 每日序列
    by_day = {d: [] for d in days_between(start, end)}
    for r in rows:
        by_day.setdefault(r["date"], []).append(r)
    uni_by_day = {}
    for r in uni_rows:
        d = uni_by_day.setdefault(r["date"], {"cost": 0.0, "w0": 0.0, "w7": 0.0})
        d["cost"] += r["cost"]
        d["w0"] += r["cost"] * r["roi0"]
        d["w7"] += r["cost"] * r["roi7"]

    days = []
    for d in days_between(start, end):
        s = agg_std(by_day.get(d, []))
        uu = uni_by_day.get(d, {"cost": 0.0, "roi0": 0.0, "roi7": 0.0,
                                "w0": 0.0, "w7": 0.0})
        u = {"cost": uu["cost"],
             "roi0": (uu["w0"] / uu["cost"]) if uu["cost"] else 0.0,
             "roi7": (uu["w7"] / uu["cost"]) if uu["cost"] else 0.0}
        c = combine(s, u)
        days.append({"date": d, "std": s["cost"], "uni": u["cost"], "cost": c["cost"],
                     "roi0": c["roi0"], "roi7": c["roi7"]})

    rest_cost = sum(r["cost"] for r in rest_uni)
    data = {
        "start": start, "end": end,
        "month_title": "本月累计  %s ~ %s" % (start, end[5:]),
        "yday_title": "昨日  %s" % yday,
        "month": {"cost": m_all["cost"], "std": m_std["cost"], "uni": m_uni["cost"],
                  "roi0": m_all["roi0"], "roi7": m_all["roi7"],
                  "conv": m_std["conv"], "cpa": m_std["cpa"]},
        "yday": {"cost": y_all["cost"], "std": y_std["cost"], "uni": y_uni_a["cost"],
                 "roi0": y_all["roi0"], "roi7": y_all["roi7"],
                 "conv": y_std["conv"], "cpa": y_std["cpa"]},
        "uni_ids": uni_ids, "uni_accs": len(uni_ids), "std_accs": std_accs,
        "days": days,
        "uni": {"ids": uni_ids, "cost": m_uni["cost"], "roi0": m_uni["roi0"],
                "roi7": m_uni["roi7"], "yday": y_uni_a["cost"], "rest": rest_cost,
                "rest_days": max(len(days_between(start, end)) - 1, 0)},
    }
    for k in ("month", "yday"):
        data[k]["cost"] = data[k]["cost"]
    data["month"]["conv"] = m_std["conv"]
    data["yday"]["conv"] = y_std["conv"]

    # 文字（仅供日志/预览，飞书侧只发图片）
    text = "\n".join([
        "【巨量素材数据 · %s ~ %s｜已并入全域推广】" % (start, end[5:]),
        "",
        "■ 本月累计",
        "总消耗 %s 元（标准 %s + 全域 %s）" % (
            format(m_all["cost"], ",.2f"), format(m_std["cost"], ",.2f"),
            format(m_uni["cost"], ",.2f")),
        "当日ROI %.4f｜7日ROI %.4f" % (m_all["roi0"], m_all["roi7"]),
        "标准投放转化 %s｜标准投放CPA %.4f 元" % (format(m_std["conv"], ",.1f"), m_std["cpa"]),
        "",
        "■ 昨日 %s" % yday[5:],
        "总消耗 %s 元（标准 %s + 全域 %s）" % (
            format(y_all["cost"], ",.2f"), format(y_std["cost"], ",.2f"),
            format(y_uni_a["cost"], ",.2f")),
        "当日ROI %.4f｜7日ROI %.4f" % (y_all["roi0"], y_all["roi7"]),
        "标准投放转化 %s｜标准投放CPA %.4f 元" % (format(y_std["conv"], ",.1f"), y_std["cpa"]),
        "",
        "■ 全域推广",
        "账户 %s，本月累计 %s 元（当日ROI %.2f / 7日ROI %.2f）" % (
            "、".join(uni_ids) or "-", format(m_uni["cost"], ",.2f"),
            m_uni["roi0"], m_uni["roi7"]),
        "其中 %s 单日 %s 元，%s~%s 合计 %s 元" % (
            yday[5:], format(y_uni_a["cost"], ",.2f"),
            start[5:], (days_between(start, yday)[-2][5:] if len(days_between(start, yday)) > 1 else start[5:]),
            format(rest_cost, ",.2f")),
        "全域账户 %d 个（每周一自动巡检全组织，新增账户自动并入）" % len(uni_ids),
    ])

    p1 = draw_kpi(data, outdir)
    p2 = draw_trend(data, outdir)
    p3 = draw_top(rows, start, end, outdir)

    return {"text": text, "kpi": p1, "trend": p2, "top": p3, "data": data}