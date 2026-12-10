# -*- coding: utf-8 -*-
"""由行级数据生成日报：summary.json / xlsx / 两张图 / markdown"""
import collections
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
from matplotlib import font_manager
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

for _name in ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC",
              "WenQuanYi Zen Hei", "Source Han Sans SC", "DengXian", "DejaVu Sans"]:
    try:
        font_manager.findfont(_name, fallback_to_default=False)
        plt.rcParams["font.sans-serif"] = [_name]
        break
    except Exception:
        continue
plt.rcParams["axes.unicode_minus"] = False

BLUE, ORANGE, GREEN = "#1F6FEB", "#F59E0B", "#10B981"


def build(rows, start, end, outdir, tag=None, uni=None):
    tag = tag or "%s-%s" % (start[5:].replace("-", ""), end[5:].replace("-", ""))
    rows = [r for r in rows if r["cost"] > 0]

    total_cost = sum(r["cost"] for r in rows)
    total_conv = sum(r["conv"] for r in rows)
    avg_cost = total_cost / total_conv if total_conv else 0
    roi0 = sum(r["cost"] * r["roi0"] for r in rows) / total_cost if total_cost else 0
    roi7 = sum(r["cost"] * r["roi7"] for r in rows) / total_cost if total_cost else 0

    byday = collections.defaultdict(lambda: {"c": 0.0, "v": 0.0, "s": 0.0, "s7": 0.0})
    mat = collections.defaultdict(lambda: {"c": 0.0, "v": 0.0, "s": 0.0, "s7": 0.0, "d": set(), "a": set()})
    acc = collections.defaultdict(lambda: {"c": 0.0, "v": 0.0, "s": 0.0, "s7": 0.0})
    for r in rows:
        d = byday[r["date"]]
        d["c"] += r["cost"]; d["v"] += r["conv"]
        d["s"] += r["cost"] * r["roi0"]; d["s7"] += r["cost"] * r["roi7"]
        m = mat[r["title"]]
        m["c"] += r["cost"]; m["v"] += r["conv"]
        m["s"] += r["cost"] * r["roi0"]; m["s7"] += r["cost"] * r["roi7"]
        m["d"].add(r["date"]); m["a"].add(r["adv"])
        a = acc[r["adv"]]
        a["c"] += r["cost"]; a["v"] += r["conv"]
        a["s"] += r["cost"] * r["roi0"]; a["s7"] += r["cost"] * r["roi7"]

    days = []
    for k in sorted(byday):
        v = byday[k]
        days.append({"date": k, "spend": round(v["c"], 2), "conv": int(round(v["v"])),
                     "avg_cost": round(v["c"] / v["v"], 4) if v["v"] else 0,
                     "roi1": round(v["s"] / v["c"], 4) if v["c"] else 0,
                     "roi7": round(v["s7"] / v["c"], 4) if v["c"] else 0})

    top_materials = [{"material": t, "spend": round(m["c"], 2), "conv": int(round(m["v"])),
                      "avg_cost": round(m["c"] / m["v"], 4) if m["v"] else 0,
                      "roi1": round(m["s"] / m["c"], 4) if m["c"] else 0,
                      "roi7": round(m["s7"] / m["c"], 4) if m["c"] else 0,
                      "days": len(m["d"]), "accs": len(m["a"])}
                     for t, m in sorted(mat.items(), key=lambda x: -x[1]["c"])]
    account_rows = [{"account_id": k, "spend": round(a["c"], 2), "conv": int(round(a["v"])),
                     "roi1": round(a["s"] / a["c"], 4) if a["c"] else 0,
                     "roi7": round(a["s7"] / a["c"], 4) if a["c"] else 0}
                    for k, a in sorted(acc.items(), key=lambda x: -x[1]["c"])]

    summary = {"range": "%s 至 %s" % (start, end),
               "total_spend": round(total_cost, 2), "total_conv": int(round(total_conv)),
               "avg_cost": round(avg_cost, 4), "roi1": round(roi0, 4), "roi7": round(roi7, 4),
               "material_count": len(mat), "account_count": len(acc),
               "days": days, "top_materials": top_materials, "accounts": account_rows}

    # ---------- 图1 ----------
    labels = [x["date"][5:] for x in days]
    spend = [x["spend"] for x in days]
    roi1 = [x["roi1"] for x in days]
    roi7 = [x["roi7"] for x in days]
    fig, ax1 = plt.subplots(figsize=(11, 5.2), dpi=170)
    fig.patch.set_facecolor("white")
    bars = ax1.bar(labels, spend, color=BLUE, width=0.55, alpha=0.9, zorder=3, label="消耗(元)")
    ax1.set_ylabel("消耗（元）", fontsize=11, color="#374151")
    ax1.tick_params(labelsize=10, colors="#374151")
    ax1.grid(axis="y", color="#E5E7EB", linewidth=0.8, zorder=0)
    ax1.set_axisbelow(True)
    for b, v in zip(bars, spend):
        ax1.text(b.get_x() + b.get_width() / 2, v - (max(spend) * 0.045 if spend else 0),
                 "{:,.0f}".format(v), ha="center", va="top", fontsize=8.5,
                 color="white", fontweight="bold", zorder=6)
    ax1.set_ylim(0, max(spend) * 1.18 if spend else 1)

    ax2 = ax1.twinx()
    ax2.plot(labels, roi1, color=ORANGE, marker="o", markersize=5, linewidth=2,
             label="当日变现ROI", zorder=5)
    ax2.plot(labels, roi7, color=GREEN, marker="s", markersize=4.5, linewidth=2,
             linestyle="--", label="7日变现ROI", zorder=5)
    ax2.set_ylabel("ROI", fontsize=11, color="#374151")
    ax2.tick_params(labelsize=10, colors="#374151")
    ax2.set_ylim(0, max(max(roi1), max(roi7)) * 1.35 if roi1 else 1)
    ax2.yaxis.set_major_formatter(mtick.FormatStrFormatter("%.1f"))

    last = len(roi1) - 1
    pk = roi1.index(max(roi1))
    for i, (x, y) in enumerate(zip(labels, roi1)):
        if i == pk:
            ax2.annotate("%.2f" % y, (x, y), textcoords="offset points", xytext=(0, 15),
                         ha="center", fontsize=8.5, color=ORANGE, fontweight="bold",
                         bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.95))
        elif i == last:
            ax2.annotate("%.2f" % y, (x, y), textcoords="offset points", xytext=(34, -3),
                         ha="left", va="center", fontsize=8.5, color=ORANGE, fontweight="bold",
                         bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.95))
    for i, (x, y) in enumerate(zip(labels, roi7)):
        if i == pk:
            ax2.annotate("%.2f" % y, (x, y), textcoords="offset points", xytext=(0, -22),
                         ha="center", fontsize=8.5, color=GREEN, fontweight="bold",
                         bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.95))
        elif i == last:
            ax2.annotate("%.2f" % y, (x, y), textcoords="offset points", xytext=(34, 14),
                         ha="left", va="center", fontsize=8.5, color=GREEN, fontweight="bold",
                         bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.95))

    ax1.set_title("近7天消耗与ROI走势（%s ~ %s）" % (start, end), fontsize=14,
                  fontweight="bold", color="#111827", pad=14)
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=9.5, frameon=False, ncol=3)
    ax1.spines["top"].set_visible(False)
    ax2.spines["top"].set_visible(False)
    plt.tight_layout()
    p_trend = os.path.join(outdir, "chart_trend_%s.png" % tag)
    plt.savefig(p_trend, facecolor="white"); plt.close()

    # ---------- 图2 ----------
    top = top_materials[:10]
    names = [(m["material"][:20] + "…" if len(m["material"]) > 20 else m["material"])
             for m in top][::-1]
    vals = [m["spend"] for m in top][::-1]
    r7s = [m["roi7"] for m in top][::-1]
    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=170)
    fig.patch.set_facecolor("white")
    bars = ax.barh(names, vals, color=BLUE, height=0.62, alpha=0.9, zorder=3)
    ax.set_xlabel("消耗（元）", fontsize=11, color="#374151")
    ax.tick_params(labelsize=9.5, colors="#374151")
    ax.grid(axis="x", color="#E5E7EB", linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    mx = max(vals) if vals else 1
    for b, v, r in zip(bars, vals, r7s):
        ax.text(v + mx * 0.012, b.get_y() + b.get_height() / 2,
                "{:,.0f} 元   7日ROI {:.2f}".format(v, r),
                va="center", fontsize=8.8, color="#374151")
    ax.set_xlim(0, mx * 1.34)
    ax.set_title("消耗 Top10 素材（%s ~ %s）" % (start, end), fontsize=14,
                 fontweight="bold", color="#111827", pad=14)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    plt.tight_layout()
    p_top = os.path.join(outdir, "chart_top_%s.png" % tag)
    plt.savefig(p_top, facecolor="white"); plt.close()

    # ---------- xlsx ----------
    wb = Workbook()
    hf = PatternFill("solid", fgColor="1F6FEB")
    hfont = Font(color="FFFFFF", bold=True, size=10.5)
    thin = Side(style="thin", color="D1D5DB")
    bd = Border(left=thin, right=thin, top=thin, bottom=thin)

    def style(ws, widths):
        for c in range(1, ws.max_column + 1):
            cell = ws.cell(row=1, column=c)
            cell.fill = hf; cell.font = hfont
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.column_dimensions[get_column_letter(c)].width = widths[c - 1]
        ws.freeze_panes = "A2"
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
            for cell in row:
                cell.border = bd
                if cell.row > 1:
                    cell.font = Font(size=10)

    ws = wb.active; ws.title = "汇总"
    ws.append(["巨量引擎素材数据日报"]); ws.merge_cells("A1:B1")
    ws["A1"].font = Font(size=14, bold=True, color="1F6FEB")
    ws.append(["统计区间：%s 至 %s（近7天，数据已去重）" % (start, end)]); ws.merge_cells("A2:B2")
    ws["A2"].font = Font(size=10, color="6B7280")
    ws.append([])
    for k, v in [("总消耗(元)", "{:,.2f}".format(summary["total_spend"])),
                 ("总转化数", "{:,}".format(summary["total_conv"])),
                 ("平均转化成本(元)", "%.4f" % summary["avg_cost"]),
                 ("当日变现ROI", "%.4f" % summary["roi1"]),
                 ("7日变现ROI", "%.4f" % summary["roi7"]),
                 ("有消耗素材数", summary["material_count"]),
                 ("有消耗账户数", summary["account_count"])]:
        ws.append([k, v])
    for row in ws.iter_rows(min_row=4, max_row=ws.max_row, max_col=2):
        row[0].font = Font(size=10.5, bold=True)
        row[1].font = Font(size=11, bold=True, color="1F6FEB")
        row[1].alignment = Alignment(horizontal="right")
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 22

    ws = wb.create_sheet("每日趋势")
    ws.append(["日期", "消耗(元)", "转化数", "平均转化成本(元)", "当日变现ROI", "7日变现ROI"])
    for d in days:
        ws.append([d["date"], d["spend"], d["conv"], d["avg_cost"], d["roi1"], d["roi7"]])
    style(ws, [14, 14, 12, 18, 15, 15])
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=2).number_format = "#,##0.00"
        ws.cell(row=r, column=3).number_format = "#,##0"
        for c in (4, 5, 6):
            ws.cell(row=r, column=c).number_format = "0.0000"

    ws = wb.create_sheet("素材Top30")
    ws.append(["排名", "素材标题", "消耗(元)", "转化数", "平均转化成本(元)",
               "当日变现ROI", "7日变现ROI", "投放天数", "账户数"])
    for i, m in enumerate(top_materials[:30], 1):
        ws.append([i, m["material"], m["spend"], m["conv"], m["avg_cost"],
                   m["roi1"], m["roi7"], m["days"], m["accs"]])
    style(ws, [7, 60, 14, 12, 18, 14, 14, 11, 9])
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=2).alignment = Alignment(horizontal="left")
        ws.cell(row=r, column=3).number_format = "#,##0.00"
        for c in (5, 6, 7):
            ws.cell(row=r, column=c).number_format = "0.0000"

    ws = wb.create_sheet("账户汇总")
    ws.append(["账户ID", "消耗(元)", "转化数", "当日变现ROI", "7日变现ROI"])
    for a in account_rows:
        ws.append([a["account_id"], a["spend"], a["conv"], a["roi1"], a["roi7"]])
    style(ws, [22, 14, 12, 15, 15])
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=1).alignment = Alignment(horizontal="left")
        ws.cell(row=r, column=2).number_format = "#,##0.00"
        ws.cell(row=r, column=3).number_format = "#,##0"
        for c in (4, 5):
            ws.cell(row=r, column=c).number_format = "0.0000"

    p_xlsx = os.path.join(outdir, "巨量素材数据日报_%s.xlsx" % tag)
    wb.save(p_xlsx)

    std_cost = summary["total_spend"]
    has_uni = bool(uni) and uni.get("cost", 0) > 0.005
    if has_uni:
        tot = std_cost + uni["cost"]
        tr1 = (std_cost * summary["roi1"] + uni["w0"]) / tot if tot else 0
        tr7 = (std_cost * summary["roi7"] + uni["w7"]) / tot if tot else 0
        md = (
            f"**巨量素材数据日报｜{start} ~ {end}**\n\n"
            f"■ **合计（标准投放 + 全域推广）**\n"
            f"- 总消耗：**{tot:,.2f} 元**（标准 {std_cost:,.2f} + 全域 {uni['cost']:,.2f}）\n"
            f"- 当日ROI：**{tr1:.4f}**　｜　7日ROI：**{tr7:.4f}**\n\n"
            f"■ **标准投放（素材报表）**\n"
            f"- 总消耗：**{std_cost:,.2f} 元**\n"
            f"- 总转化数：**{summary['total_conv']:,}**\n"
            f"- 平均转化成本：**{summary['avg_cost']:.4f} 元**\n"
            f"- 当日变现ROI：**{summary['roi1']:.4f}**\n"
            f"- 7日变现ROI：**{summary['roi7']:.4f}**\n"
            f"- 有消耗素材数：**{summary['material_count']}**\n"
            f"- 有消耗账户数：**{summary['account_count']}**\n\n"
            f"■ **全域推广**\n"
            f"- 消耗：**{uni['cost']:,.2f} 元**（{uni.get('accs', 1)} 个账户）\n"
            f"- 当日ROI：**{uni['roi0']:.4f}**　｜　7日ROI：**{uni['roi7']:.4f}**\n\n"
            f"_数据已去重（同一素材按标题口径合并，剔除URL重复行）；ROI 均为消耗加权口径；"
            f"全域无转化口径，转化与CPA仅统计标准投放。_"
        )
    else:
        md = (
            f"**巨量素材数据日报｜{start} ~ {end}**\n\n"
            f"- 总消耗：**{std_cost:,.2f} 元**\n"
            f"- 总转化数：**{summary['total_conv']:,}**\n"
            f"- 平均转化成本：**{summary['avg_cost']:.4f} 元**\n"
            f"- 当日变现ROI：**{summary['roi1']:.4f}**\n"
            f"- 7日变现ROI：**{summary['roi7']:.4f}**\n"
            f"- 有消耗素材数：**{summary['material_count']}**\n"
            f"- 有消耗账户数：**{summary['account_count']}**\n\n"
            f"_数据已去重（同一素材按标题口径合并，剔除URL重复行）；ROI 为消耗加权口径。_"
        )

    return {"summary": summary, "xlsx": p_xlsx, "trend": p_trend, "top": p_top, "markdown": md}