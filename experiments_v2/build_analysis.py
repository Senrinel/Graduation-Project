"""
把 results/E1–E5 的 CSV 寫成分析活頁簿 results/E?/E?_分析.xlsx。
所有統計值都是 Excel 公式（由試算表軟體計算），本腳本只搬資料、排版、放公式與圖表。
寫完後用 LibreOffice 重算：python <xlsx skill>/scripts/recalc.py <檔案>
"""

from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference, ScatterChart, Series
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter as L

RES = Path(__file__).resolve().parent / "results"
FONT = Font(name="Arial", size=10)
BOLD = Font(name="Arial", size=10, bold=True)
HEAD_FILL = PatternFill("solid", start_color="DDDDDD")
LEVELS = ["easy", "medium", "hard"]


def read(path: Path) -> list:
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except ValueError:
        return v


def style(ws):
    for row in ws.iter_rows():
        for c in row:
            if c.font != BOLD:
                c.font = FONT
    ws.column_dimensions["A"].width = 16


def head(ws, r, c, text):
    cell = ws.cell(r, c, text)
    cell.font = BOLD
    cell.fill = HEAD_FILL
    return cell


def raw_sheet(wb, title, rows, extra=None):
    """原始資料表。extra: {新欄名: 函式(row)->值}（只做字串組合，不做計算）。"""
    ws = wb.create_sheet(title)
    cols = list(rows[0].keys()) + list((extra or {}).keys())
    for j, c in enumerate(cols, 1):
        head(ws, 1, j, c)
    for i, r in enumerate(rows, 2):
        for j, c in enumerate(cols, 1):
            v = extra[c](r) if extra and c in extra else num(r[c])
            ws.cell(i, j, v)
    ws.freeze_panes = "A2"
    style(ws)
    return ws, {c: L(j) for j, c in enumerate(cols, 1)}, len(rows) + 1


def matrix(ws, top, left, title, raw, colmap, n, keys, key_col, value_col, videos, fmt="0.000",
           key_labels=None):
    """
    影片 × 條件矩陣（SUMIFS 取值，每格唯一一筆），下方接統計列。
    回傳 {"first": 第一列資料列, "last": 最後資料列, "cols": {key: 欄字母}, "stat": {名稱: 列}}
    """
    head(ws, top, left, title)
    head(ws, top + 1, left, "video")
    head(ws, top + 1, left + 1, "level")
    cols = {}
    for j, k in enumerate(keys):
        head(ws, top + 1, left + 2 + j, key_labels[j] if key_labels else k)
        cols[k] = L(left + 2 + j)
    first = top + 2
    for i, (vid, lv) in enumerate(videos):
        r = first + i
        ws.cell(r, left, vid)
        ws.cell(r, left + 1, lv)
        for j, k in enumerate(keys):
            kc = f'"{k}"' if isinstance(k, str) else k
            f = (f"=SUMIFS('{raw}'!${value_col}$2:${value_col}${n},'{raw}'!$A$2:$A${n},${L(left)}{r},"
                 f"'{raw}'!${key_col}$2:${key_col}${n},{kc})")
            ws.cell(r, left + 2 + j, f).number_format = fmt
    last = first + len(videos) - 1
    stat = {}
    rows = [("平均", "AVERAGE({})"), ("標準差", "STDEV({})"), ("最小", "MIN({})"), ("最大", "MAX({})")]
    rows += [(f"平均（{lv}）", f'AVERAGEIF(${L(left + 1)}${first}:${L(left + 1)}${last},"{lv}",{{}})')
             for lv in LEVELS]
    for i, (name, tpl) in enumerate(rows):
        r = last + 1 + i
        ws.cell(r, left + 1, name).font = BOLD
        stat[name] = r
        for j in range(len(keys)):
            c = L(left + 2 + j)
            ws.cell(r, left + 2 + j, "=" + tpl.format(f"{c}{first}:{c}{last}")).number_format = fmt
    return {"first": first, "last": last, "cols": cols, "stat": stat, "left": left}


def paired(ws, top, left, m, base, others, better_is_lower=True, fmt="0.000", label="指標"):
    """與基準條件的成對比較：平均差、成對 t 檢定 p 值（雙尾）、變好的影片數。"""
    head(ws, top, left, f"成對比較（基準 {base}，{label}）")
    for j, h in enumerate(["條件", "平均差（條件−基準）", "成對 t 檢定 p 值", "變好的影片數", "影片數"]):
        head(ws, top + 1, left + j, h)
    b = m["cols"][base]
    br = f"{b}{m['first']}:{b}{m['last']}"
    op = "<" if better_is_lower else ">"
    for i, k in enumerate(others):
        r = top + 2 + i
        c = m["cols"][k]
        cr = f"{c}{m['first']}:{c}{m['last']}"
        ws.cell(r, left, k)
        ws.cell(r, left + 1, f"=AVERAGE({cr})-AVERAGE({br})").number_format = fmt
        ws.cell(r, left + 2, f"=TTEST({cr},{br},2,1)").number_format = "0.0000"
        ws.cell(r, left + 3, f"=SUMPRODUCT(--({cr}{op}{br}))")
        ws.cell(r, left + 4, f"=COUNT({cr})")
    return top + 2, top + 1 + len(others)


def level_bar(ws, m, keys, anchor, title, ytitle, key_labels=None):
    """依難度的分組長條圖（資料取矩陣下方的分級平均列）。"""
    ch = BarChart()
    ch.type = "col"
    ch.title = title
    ch.y_axis.title = ytitle
    r0 = m["stat"]["平均（easy）"]
    lc = m["left"] + 2
    data = Reference(ws, min_col=lc, max_col=lc + len(keys) - 1, min_row=r0, max_row=r0 + 2)
    ch.add_data(data, from_rows=False, titles_from_data=False)
    ch.set_categories(Reference(ws, min_col=m["left"] + 1, min_row=r0, max_row=r0 + 2))
    for s, k in zip(ch.series, key_labels or keys):
        from openpyxl.chart.series import SeriesLabel
        s.tx = SeriesLabel(v=str(k))
    finish(ch)
    ws.add_chart(ch, anchor)


def finish(ch, w=16, h=8):
    ch.roundedCorners = False
    ch.width, ch.height = w, h
    if ch.legend is not None:
        ch.legend.overlay = False
        ch.legend.position = "b"
    try:
        ch.x_axis.delete = False
        ch.y_axis.delete = False
    except AttributeError:
        pass


def video_list(rows):
    seen = []
    for r in rows:
        if (r["video"], r["level"]) not in seen:
            seen.append((r["video"], r["level"]))
    return seen


def notes_sheet(wb):
    ws = wb.create_sheet("判讀", 0)
    head(ws, 1, 1, "判讀（數值皆引用「統計」工作表的公式結果）")
    ws.column_dimensions["A"].width = 120
    return ws


# ---------------------------------------------------------------- E1
def build_e1():
    rows = read(RES / "E1" / "per_video.csv")
    vids = video_list(rows)
    modes = ["P0", "P1", "P2", "P3", "P4"]
    names = ["P0 原始", "P1 灰階", "P2 CLAHE", "P3 CLAHE+去雜訊", "P4 Otsu"]
    wb = Workbook()
    wb.remove(wb.active)
    notes_sheet(wb)
    _, cm, n = raw_sheet(wb, "原始資料", rows)
    raw_sheet(wb, "bootstrap（腳本輸出）", read(RES / "E1" / "bootstrap.csv"))
    ws = wb.create_sheet("統計", 1)
    cer = matrix(ws, 1, 1, "CER（每支影片 1 FPS 全部影格平均）", "原始資料", cm, n, modes, cm["mode"], cm["cer"],
                 vids, "0.0%", names)
    matrix(ws, 1, 9, "多餘文字比例", "原始資料", cm, n, modes, cm["mode"], cm["extra_ratio"], vids, "0.0%",
                 names)
    t0 = cer["stat"]["平均（hard）"] + 3
    pre = matrix(ws, t0, 1, "前處理耗時（ms／張）", "原始資料", cm, n, modes, cm["mode"], cm["pre_ms"], vids,
                 "0.00", names)
    ocr = matrix(ws, t0, 9, "OCR 耗時（ms／張）", "原始資料", cm, n, modes, cm["mode"], cm["ocr_ms"], vids, "0.0",
                 names)
    t1 = pre["stat"]["平均（hard）"] + 3
    head(ws, t1, 1, "每張總耗時（前處理＋OCR，ms）與相對 P0")
    for j, k in enumerate(modes):
        ws.cell(t1 + 1, 2 + j, names[j]).font = BOLD
        p, o = pre["cols"][k], ocr["cols"][k]
        ws.cell(t1 + 2, 2 + j, f"={p}{pre['stat']['平均']}+{o}{ocr['stat']['平均']}").number_format = "0.0"
        ws.cell(t1 + 3, 2 + j, f"={L(2 + j)}{t1 + 2}/$B${t1 + 2}").number_format = "0.00\"x\""
    ws.cell(t1 + 2, 1, "總耗時").font = BOLD
    ws.cell(t1 + 3, 1, "相對 P0").font = BOLD
    t2 = t1 + 6
    paired(ws, t2, 1, cer, "P0", ["P1", "P2", "P3", "P4"], True, "0.00%", "CER")
    paired(ws, t2, 8, cer, "P2", ["P0", "P1", "P3", "P4"], True, "0.00%", "CER")
    style(ws)
    level_bar(ws, cer, modes, f"A{t2 + 9}", "E1 各前處理的 CER（依難度）", "CER", names)
    ch = BarChart()
    ch.type = "col"
    ch.title = "E1 每張影格耗時（ms）"
    ch.add_data(Reference(ws, min_col=2, max_col=6, min_row=t1 + 2), from_rows=True, titles_from_data=False)
    ch.set_categories(Reference(ws, min_col=2, max_col=6, min_row=t1 + 1))
    ch.legend = None
    finish(ch)
    ws.add_chart(ch, f"J{t2 + 9}")
    out = RES / "E1" / "E1_分析.xlsx"
    wb.save(out)
    return out


# ---------------------------------------------------------------- E2
def build_e2():
    rows = read(RES / "E2" / "per_video.csv")
    vids = video_list(rows)
    ks = sorted({int(float(r["k"])) for r in rows})
    wb = Workbook()
    wb.remove(wb.active)
    notes_sheet(wb)
    _, cm, n = raw_sheet(wb, "原始資料", rows)
    dur = read(RES / "E2" / "cue_durations.csv")
    ws_d = wb.create_sheet("字幕停留時間")
    # 依級別分欄排列原始停留時間（只排版）
    for j, lv in enumerate(LEVELS):
        head(ws_d, 1, 1 + j, lv)
        vals = [float(d["duration"]) for d in dur if d["level"] == lv]
        for i, v in enumerate(vals, 2):
            ws_d.cell(i, 1 + j, v)
    ndur = max(sum(1 for d in dur if d["level"] == lv) for lv in LEVELS) + 1
    head(ws_d, 1, 5, "統計")
    for i, (name, tpl) in enumerate([("句數", "COUNT({})"), ("第 10 百分位（s）", "PERCENTILE({},0.1)"),
                                     ("第 25 百分位（s）", "PERCENTILE({},0.25)"), ("中位數（s）", "MEDIAN({})"),
                                     ("平均（s）", "AVERAGE({})"), ("< 1 秒的比例", "COUNTIF({},\"<1\")/COUNT({})"),
                                     ("< 0.5 秒的比例", "COUNTIF({},\"<0.5\")/COUNT({})")]):
        ws_d.cell(2 + i, 5, name).font = BOLD
        for j in range(3):
            rng = f"{L(1 + j)}2:{L(1 + j)}{ndur}"
            c = ws_d.cell(2 + i, 6 + j, "=" + tpl.format(rng, rng))
            c.number_format = "0.0%" if "比例" in name else "0.00"
    for j, lv in enumerate(LEVELS):
        head(ws_d, 1, 6 + j, lv)
    style(ws_d)

    ws = wb.create_sheet("統計", 1)
    labels = [f"{6 / k:g} FPS" for k in ks]
    rec = matrix(ws, 1, 1, "實測影格層級召回率（k 種相位平均）", "原始資料", cm, n, ks, cm["k"], cm["recall"], vids,
                 "0.0%", labels)
    th = matrix(ws, rec["stat"]["平均（hard）"] + 3, 1, "理論召回率 min(1, d·f)", "原始資料", cm, n, ks, cm["k"],
                cm["theory"], vids, "0.0%", labels)
    ro = matrix(ws, th["stat"]["平均（hard）"] + 3, 1, "OCR 時間預算比 R_OCR", "原始資料", cm, n, ks, cm["k"],
                cm["r_ocr"], vids, "0.000", labels)
    # 曲線用的長表（列 = 採樣率）
    t = ro["stat"]["平均（hard）"] + 3
    head(ws, t, 1, "曲線資料（列 = 採樣率）")
    hdr = ["FPS", "實測 easy", "實測 medium", "實測 hard", "理論 easy", "理論 medium", "理論 hard", "R_OCR 平均",
           "medium 相對 6 FPS", "medium 每降一級的召回損失", "實測 − 理論（全部平均）"]
    for j, h in enumerate(hdr):
        head(ws, t + 1, 1 + j, h)
    for i, k in enumerate(ks):
        r = t + 2 + i
        c = rec["cols"][k]
        ws.cell(r, 1, 6 / k).number_format = "0.00"
        for j, lv in enumerate(LEVELS):
            ws.cell(r, 2 + j, f"={c}{rec['stat'][f'平均（{lv}）']}").number_format = "0.0%"
            ws.cell(r, 5 + j, f"={c}{th['stat'][f'平均（{lv}）']}").number_format = "0.0%"
        ws.cell(r, 8, f"={c}{ro['stat']['平均']}").number_format = "0.000"
        ws.cell(r, 9, f"=C{r}/$C${t + 2}").number_format = "0.0%"
        if i:
            ws.cell(r, 10, f"=C{r - 1}-C{r}").number_format = "0.0%"
        ws.cell(r, 11, f"={c}{rec['stat']['平均']}-{c}{th['stat']['平均']}").number_format = "0.0%"
    last = t + 1 + len(ks)
    # 相鄰採樣率的成對 t 檢定（9 支影片）
    t3 = last + 3
    head(ws, t3, 1, "相鄰採樣率成對比較（實測召回率，9 支影片）")
    for j, h in enumerate(["高 FPS", "低 FPS", "平均差（高−低）", "成對 t 檢定 p 值", "高 FPS 較好的影片數"]):
        head(ws, t3 + 1, 1 + j, h)
    for i in range(len(ks) - 1):
        r = t3 + 2 + i
        a, b = rec["cols"][ks[i]], rec["cols"][ks[i + 1]]
        ra, rb = f"{a}{rec['first']}:{a}{rec['last']}", f"{b}{rec['first']}:{b}{rec['last']}"
        ws.cell(r, 1, 6 / ks[i]).number_format = "0.00"
        ws.cell(r, 2, 6 / ks[i + 1]).number_format = "0.00"
        ws.cell(r, 3, f"=AVERAGE({ra})-AVERAGE({rb})").number_format = "0.00%"
        ws.cell(r, 4, f"=TTEST({ra},{rb},2,1)").number_format = "0.0000"
        ws.cell(r, 5, f"=SUMPRODUCT(--({ra}>{rb}))")
    style(ws)

    sc = ScatterChart()
    sc.title = "E2 召回率－採樣率（實線：實測，虛線：理論）"
    sc.x_axis.title = "採樣率（FPS）"
    sc.y_axis.title = "字幕召回率"
    sc.x_axis.scaling.logBase = 10
    xs = Reference(ws, min_col=1, min_row=t + 2, max_row=last)
    for j in range(6):
        s = Series(Reference(ws, min_col=2 + j, min_row=t + 1, max_row=last), xs, title_from_data=True)
        s.marker.symbol = "circle" if j < 3 else "none"
        if j >= 3:
            s.graphicalProperties.line.dashStyle = "dash"
        sc.series.append(s)
    finish(sc, 18, 9)
    ws.add_chart(sc, f"M{t}")
    lc = ScatterChart()
    lc.title = "E2 OCR 時間預算比－採樣率"
    lc.x_axis.title = "採樣率（FPS）"
    lc.y_axis.title = "R_OCR"
    lc.series.append(Series(Reference(ws, min_col=8, min_row=t + 1, max_row=last), xs, title_from_data=True))
    lc.series[0].marker.symbol = "circle"
    finish(lc)
    ws.add_chart(lc, f"M{t + 20}")
    out = RES / "E2" / "E2_分析.xlsx"
    wb.save(out)
    return out


# ---------------------------------------------------------------- E3
def build_e3():
    rows = read(RES / "E3" / "per_video.csv")
    vids = video_list(rows)
    key = lambda r: r["method"] + ("" if r["tau"] == "" else f" τ={float(r['tau']):g}")
    configs = []
    for r in rows:
        if key(r) not in configs:
            configs.append(key(r))
    wb = Workbook()
    wb.remove(wb.active)
    notes_sheet(wb)
    _, cm, n = raw_sheet(wb, "原始資料", rows, {"config": key})
    raw_sheet(wb, "同影格重複偵測", read(RES / "E3" / "same_frame_dups.csv"))
    ws = wb.create_sheet("統計", 1)
    tables = {}
    top = 1
    for metric, title, fmt in [("f1", "片段 F1", "0.0%"), ("precision", "片段精確率", "0.0%"),
                               ("recall", "片段召回率", "0.0%"), ("fragmentation", "碎片率（1.0 為理想）", "0.00"),
                               ("boundary_error", "邊界誤差中位數（秒）", "0.00"), ("segments", "輸出片段數", "0")]:
        tables[metric] = matrix(ws, top, 1, title, "原始資料", cm, n, configs, cm["config"], cm[metric], vids, fmt)
        top = tables[metric]["stat"]["平均（hard）"] + 3
    f1 = tables["f1"]
    t = top
    paired(ws, t, 1, f1, "D3 τ=1", [c for c in configs if c != "D3 τ=1"], False, "0.00%", "F1")
    t2 = t + 3 + len(configs)
    head(ws, t2, 1, "τ 曲線資料（F1 平均）")
    taus = [0.5, 1, 1.5, 2, 3]
    for j, h in enumerate(["τ（秒）", "D1", "D2", "D3", "D0（不去重）"]):
        head(ws, t2 + 1, 1 + j, h)
    for i, tau in enumerate(taus):
        r = t2 + 2 + i
        ws.cell(r, 1, tau)
        for j, m in enumerate(["D1", "D2", "D3"]):
            ws.cell(r, 2 + j, f"={f1['cols'][f'{m} τ={tau:g}']}{f1['stat']['平均']}").number_format = "0.0%"
        ws.cell(r, 5, f"={f1['cols']['D0']}{f1['stat']['平均']}").number_format = "0.0%"
    head(ws, t2 + 8, 1, "τ 曲線資料（碎片率平均）")
    fr = tables["fragmentation"]
    for j, h in enumerate(["τ（秒）", "D1", "D2", "D3"]):
        head(ws, t2 + 9, 1 + j, h)
    for i, tau in enumerate(taus):
        r = t2 + 10 + i
        ws.cell(r, 1, tau)
        for j, m in enumerate(["D1", "D2", "D3"]):
            ws.cell(r, 2 + j, f"={fr['cols'][f'{m} τ={tau:g}']}{fr['stat']['平均']}").number_format = "0.00"
    style(ws)
    for r0, title, yt, ncol, anchor in [(t2 + 1, "E3 片段 F1 與時間窗 τ", "F1", 4, f"H{t2}"),
                                        (t2 + 9, "E3 碎片率與時間窗 τ", "碎片率", 3, f"H{t2 + 18}")]:
        ch = LineChart()
        ch.title = title
        ch.y_axis.title = yt
        ch.x_axis.title = "τ（秒）"
        ch.add_data(Reference(ws, min_col=2, max_col=1 + ncol, min_row=r0, max_row=r0 + 5), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=r0 + 1, max_row=r0 + 5))
        finish(ch)
        ws.add_chart(ch, anchor)
    out = RES / "E3" / "E3_分析.xlsx"
    wb.save(out)
    return out


# ---------------------------------------------------------------- E4
def build_e4():
    rows = read(RES / "E4" / "per_video.csv")
    vids = video_list(rows)
    routes = ["ch1_okt", "ch1_komoran", "ch1_kkma", "ch1_mecab", "ch2", "ch3"]
    wb = Workbook()
    wb.remove(wb.active)
    notes_sheet(wb)
    _, cm, n = raw_sheet(wb, "原始資料", rows)
    # 人工檢查原始標註
    man = []
    for r in routes:
        for x in read(RES / "E4" / f"manual_check_{r}.csv"):
            man.append({"route": r, "video": x["video"], "subtitle": x["subtitle"], "word": x["word"],
                        "lemma": x["lemma"], "seg": x["斷詞正確(Y/N)"], "lemma_ok": x["原形正確(Y/N)"],
                        "gloss": x["釋義符合句意(Y/N)"]})
    wsm, mm, mn = raw_sheet(wb, "人工檢查標註", man)
    for c in ["subtitle", "word", "lemma"]:
        wsm.cell(1, 1).value  # keep
    ws = wb.create_sheet("統計", 1)
    tables = {}
    top = 1
    for metric, title, fmt in [("f1", "詞彙 F1", "0.0%"), ("precision", "詞彙精確率", "0.0%"),
                               ("recall", "詞彙召回率", "0.0%"), ("content_dict_hit", "實詞字典命中率", "0.0%"),
                               ("time_sec", "耗時（秒／支影片）", "0.00")]:
        tables[metric] = matrix(ws, top, 1, title, "原始資料", cm, n, routes, cm["route"], cm[metric], vids, fmt)
        top = tables[metric]["stat"]["平均（hard）"] + 3
    paired(ws, top, 1, tables["f1"], "ch1_komoran", [r for r in routes if r != "ch1_komoran"], False, "0.00%",
           "詞彙 F1")
    t = top + 3 + len(routes)
    head(ws, t, 1, "人工檢查（每條路線 100 詞）")
    hdr = ["路線", "斷詞正確率", "95% CI 下限", "95% CI 上限", "原形正確率", "釋義符合率", "三項全對率", "樣本數"]
    for j, h in enumerate(hdr):
        head(ws, t + 1, 1 + j, h)
    rc, sc_, lc_, gc = mm["route"], mm["seg"], mm["lemma_ok"], mm["gloss"]
    for i, r in enumerate(routes):
        row = t + 2 + i
        ws.cell(row, 1, r)
        cnt = f"COUNTIF('人工檢查標註'!${rc}$2:${rc}${mn},$A{row})"
        ws.cell(row, 8, "=" + cnt)
        for col, mc in [(2, sc_), (5, lc_), (6, gc)]:
            ws.cell(row, col, f"=COUNTIFS('人工檢查標註'!${rc}$2:${rc}${mn},$A{row},'人工檢查標註'!${mc}$2:${mc}${mn},\"Y\")/$H{row}").number_format = "0.0%"
        ws.cell(row, 3, f"=B{row}-1.96*SQRT(B{row}*(1-B{row})/H{row})").number_format = "0.0%"
        ws.cell(row, 4, f"=B{row}+1.96*SQRT(B{row}*(1-B{row})/H{row})").number_format = "0.0%"
        ws.cell(row, 7, f"=COUNTIFS('人工檢查標註'!${rc}$2:${rc}${mn},$A{row},'人工檢查標註'!${sc_}$2:${sc_}${mn},\"Y\","
                        f"'人工檢查標註'!${lc_}$2:${lc_}${mn},\"Y\",'人工檢查標註'!${gc}$2:${gc}${mn},\"Y\")/$H{row}").number_format = "0.0%"
    mlast = t + 1 + len(routes)
    t2 = mlast + 3
    head(ws, t2, 1, "每句耗時與時間比（相對 ch1_komoran）")
    for j, h in enumerate(["路線", "總耗時（秒）", "總句數", "每句耗時（ms）", "相對 Komoran"]):
        head(ws, t2 + 1, 1 + j, h)
    for i, r in enumerate(routes):
        row = t2 + 2 + i
        ws.cell(row, 1, r)
        ws.cell(row, 2, f"=SUMIF('原始資料'!${cm['route']}$2:${cm['route']}${n},A{row},'原始資料'!${cm['time_sec']}$2:${cm['time_sec']}${n})").number_format = "0.0"
        ws.cell(row, 3, f"=SUMIF('原始資料'!${cm['route']}$2:${cm['route']}${n},A{row},'原始資料'!${cm['subtitles']}$2:${cm['subtitles']}${n})")
        ws.cell(row, 4, f"=B{row}/C{row}*1000").number_format = "0.00"
        ws.cell(row, 5, f"=D{row}/$D${t2 + 3}").number_format = "0.0\"x\""
    style(ws)
    level_bar(ws, tables["f1"], routes, f"K{t}", "E4 各路線詞彙 F1（依難度）", "F1")
    ch = BarChart()
    ch.type = "col"
    ch.title = "E4 人工檢查正確率"
    ch.add_data(Reference(ws, min_col=2, min_row=t + 1, max_row=mlast), titles_from_data=True)
    for col in (5, 6, 7):
        ch.add_data(Reference(ws, min_col=col, min_row=t + 1, max_row=mlast), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=t + 2, max_row=mlast))
    finish(ch)
    ws.add_chart(ch, f"K{t + 18}")
    out = RES / "E4" / "E4_分析.xlsx"
    wb.save(out)
    return out


# ---------------------------------------------------------------- E5
def build_e5():
    rows = read(RES / "E5" / "per_video.csv")
    runs = read(RES / "E5" / "runs.csv")
    wb = Workbook()
    wb.remove(wb.active)
    notes_sheet(wb)
    _, cm, n = raw_sheet(wb, "原始資料", rows)
    _, rm, rn = raw_sheet(wb, "逐次計時", runs)
    ws = wb.create_sheet("統計", 1)
    metrics = [("cer", "CER", "0.0%"), ("seg_f1", "片段 F1", "0.0%"), ("vocab_f1", "詞彙 F1", "0.0%"),
               ("r_ch1", "R（Channel 1）", "0.000"), ("r_ch2", "R（Channel 2）", "0.000"),
               ("r_ch3", "R（Channel 3）", "0.000"), ("total_sec", "總耗時（秒）", "0.0")]
    head(ws, 1, 1, "逐支影片結果")
    head(ws, 2, 1, "video")
    head(ws, 2, 2, "level")
    for j, (_, t, _) in enumerate(metrics):
        head(ws, 2, 3 + j, t)
    for i, r in enumerate(rows):
        row = 3 + i
        ws.cell(row, 1, r["video"])
        ws.cell(row, 2, r["level"])
        for j, (m, _, fmt) in enumerate(metrics):
            ws.cell(row, 3 + j, f"=INDEX('原始資料'!${cm[m]}$2:${cm[m]}${n},MATCH($A{row},'原始資料'!$A$2:$A${n},0))").number_format = fmt
    first, last = 3, 2 + len(rows)
    stats = [("平均", "AVERAGE({})"), ("標準差", "STDEV({})"), ("最小", "MIN({})"), ("最大", "MAX({})"),
             ("R > 1 的影片數", "COUNTIF({},\">1\")")]
    stats += [(f"平均（{lv}）", f'AVERAGEIF($B${first}:$B${last},"{lv}",{{}})') for lv in LEVELS]
    srow = {}
    for i, (name, tpl) in enumerate(stats):
        row = last + 1 + i
        srow[name] = row
        ws.cell(row, 2, name).font = BOLD
        for j, (m, _, fmt) in enumerate(metrics):
            c = L(3 + j)
            if name == "R > 1 的影片數" and not m.startswith("r_"):
                continue
            ws.cell(row, 3 + j, "=" + tpl.format(f"{c}{first}:{c}{last}")).number_format = (
                "0" if name.startswith("R >") else fmt)
    t = last + len(stats) + 3
    head(ws, t, 1, "相關係數（9 支影片）")
    pairs = [("CER", "片段 F1", "C", "D"), ("CER", "詞彙 F1", "C", "E"), ("片段 F1", "詞彙 F1", "D", "E"),
             ("CER", "R（Channel 1）", "C", "F")]
    for i, (a, b, ca, cb) in enumerate(pairs):
        row = t + 1 + i
        ws.cell(row, 1, f"{a} vs {b}")
        ws.cell(row, 2, f"=CORREL({ca}{first}:{ca}{last},{cb}{first}:{cb}{last})").number_format = "0.000"
    # 各階段耗時
    t2 = t + len(pairs) + 3
    stages = ["decode_sec", "preprocess_sec", "ocr_sec", "dedup_sec", "tokenize_lookup_sec"]
    snames = ["解碼", "前處理", "OCR", "去重", "斷詞與查字典"]
    head(ws, t2, 1, "各階段耗時（秒，3 次平均）")
    head(ws, t2 + 1, 1, "video")
    for j, s in enumerate(snames):
        head(ws, t2 + 1, 2 + j, s)
    head(ws, t2 + 1, 7, "OCR 佔比")
    for i, r in enumerate(rows):
        row = t2 + 2 + i
        ws.cell(row, 1, r["video"])
        for j, s in enumerate(stages):
            ws.cell(row, 2 + j, f"=INDEX('原始資料'!${cm[s]}$2:${cm[s]}${n},MATCH($A{row},'原始資料'!$A$2:$A${n},0))").number_format = "0.00"
        ws.cell(row, 7, f"=D{row}/SUM(B{row}:F{row})").number_format = "0.0%"
    slast = t2 + 1 + len(rows)
    row = slast + 1
    ws.cell(row, 1, "平均").font = BOLD
    for j in range(6):
        c = L(2 + j)
        ws.cell(row, 2 + j, f"=AVERAGE({c}{t2 + 2}:{c}{slast})").number_format = "0.0%" if j == 5 else "0.00"
    # 計時重複性
    t3 = row + 3
    head(ws, t3, 1, "計時重複性（3 次正式執行的總耗時）")
    for j, h in enumerate(["video", "第 1 次", "第 2 次", "第 3 次", "平均", "標準差", "變異係數"]):
        head(ws, t3 + 1, 1 + j, h)
    for i, r in enumerate(rows):
        row = t3 + 2 + i
        ws.cell(row, 1, r["video"])
        for k in range(3):
            ws.cell(row, 2 + k, f"=SUMIFS('逐次計時'!${rm['total']}$2:${rm['total']}${rn},'逐次計時'!$A$2:$A${rn},$A{row},"
                                f"'逐次計時'!${rm['run']}$2:${rm['run']}${rn},{k + 1})").number_format = "0.0"
        ws.cell(row, 5, f"=AVERAGE(B{row}:D{row})").number_format = "0.0"
        ws.cell(row, 6, f"=STDEV(B{row}:D{row})").number_format = "0.00"
        ws.cell(row, 7, f"=F{row}/E{row}").number_format = "0.00%"
    rlast = t3 + 1 + len(rows)
    ws.cell(rlast + 1, 6, "最大").font = BOLD
    ws.cell(rlast + 1, 7, f"=MAX(G{t3 + 2}:G{rlast})").number_format = "0.00%"
    style(ws)
    # 圖：依難度 R
    ch = BarChart()
    ch.type = "col"
    ch.title = "E5 時間預算比 R（依難度，虛線門檻 1）"
    r0 = srow["平均（easy）"]
    ch.add_data(Reference(ws, min_col=6, max_col=8, min_row=r0, max_row=r0 + 2), titles_from_data=False)
    ch.set_categories(Reference(ws, min_col=2, min_row=r0, max_row=r0 + 2))
    from openpyxl.chart.series import SeriesLabel
    for s, name in zip(ch.series, ["Channel 1", "Channel 2", "Channel 3"]):
        s.tx = SeriesLabel(v=name)
    finish(ch)
    ws.add_chart(ch, "L1")
    ch2 = BarChart()
    ch2.type = "col"
    ch2.title = "E5 品質指標（依難度）"
    ch2.add_data(Reference(ws, min_col=3, max_col=5, min_row=r0, max_row=r0 + 2), titles_from_data=False)
    ch2.set_categories(Reference(ws, min_col=2, min_row=r0, max_row=r0 + 2))
    for s, name in zip(ch2.series, ["CER", "片段 F1", "詞彙 F1"]):
        s.tx = SeriesLabel(v=name)
    finish(ch2)
    ws.add_chart(ch2, "L18")
    ch3 = BarChart()
    ch3.type = "bar"
    ch3.grouping = "stacked"
    ch3.overlap = 100
    ch3.title = "E5 各階段耗時（秒）"
    ch3.add_data(Reference(ws, min_col=2, max_col=6, min_row=t2 + 1, max_row=slast), titles_from_data=True)
    ch3.set_categories(Reference(ws, min_col=1, min_row=t2 + 2, max_row=slast))
    finish(ch3, 18, 9)
    ws.add_chart(ch3, "L35")
    out = RES / "E5" / "E5_分析.xlsx"
    wb.save(out)
    return out


if __name__ == "__main__":
    for fn in (build_e1, build_e2, build_e3, build_e4, build_e5):
        print(fn())
