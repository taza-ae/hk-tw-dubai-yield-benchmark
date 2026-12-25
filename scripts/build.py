#!/usr/bin/env python3
"""Rebuild data/ and index.html from the official files.

Reads, over HTTPS:
  - Hong Kong Rating and Valuation Department, property market yields, private domestic (5.1M.csv monthly, 5.1A.csv annual)
  - Taipei City Department of Land Administration, monthly housing price index (Big5 CSV from data.taipei)
  - Taza, dubai-net-rental-yields (city.csv, areas.csv)
Writes data/hong-kong-yields.csv, data/taipei-price-index.csv, data/dubai-yields.csv, data/benchmark-summary.json, index.html.
Nothing is estimated: every figure is copied from a source file, except the 12-month change of the Taipei index,
which is the ratio of two published index values. Standard library only.

    python3 scripts/build.py            # download and rebuild
    python3 scripts/build.py --check    # download and fail if the committed files differ
"""
import csv, io, json, os, sys, urllib.request, html

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "hk-tw-dubai-yield-benchmark"
HK_M = "https://www.rvd.gov.hk/datagovhk/5.1M.csv"
HK_A = "https://www.rvd.gov.hk/datagovhk/5.1A.csv"
HK_PAGE = "https://data.gov.hk/en-data/dataset/hk-rvd-tsinfo_rvd-property-market-statistics"
HK_NOTES = "https://www.rvd.gov.hk/doc/en/statistics/15_technotes.pdf"
TW = "https://data.taipei/api/dataset/ce4ea2c6-6334-44f8-945a-5705492b187d/resource/02c7bb70-2113-4daf-81d3-5c14b9ae26df/download"
TW_PAGE = "https://data.gov.tw/dataset/121381"
DXB = "https://raw.githubusercontent.com/taza-ae/dubai-net-rental-yields/main/data/"
DXB_REPO = "https://github.com/taza-ae/dubai-net-rental-yields"
DXB_STUDY = "https://taza.ae/research/dubai-net-yields-2026/"
UA = {"User-Agent": "Mozilla/5.0 (compatible; open-data-build)"}
CLASSES = [("A", "under 40 m²"), ("B", "40 to 69.9 m²"), ("C", "70 to 99.9 m²"), ("D", "100 to 159.9 m²"), ("E", "160 m² and over")]
SEGMENTS = [("全市", "All homes"), ("全市公寓", "Walk-up flats (公寓)"), ("全市大樓", "Flats in lift buildings (大樓)"), ("全市小宅", "Small homes (小宅)")]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def get(url, enc="utf-8-sig"):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read().decode(enc)


def hong_kong():
    rows = []
    for line in csv.reader(io.StringIO(get(HK_M))):
        if len(line) >= 10 and len(line[0]) == 7 and line[0][2] == "-":
            m, y = line[0].split("-")
            rows.append({"period": f"{y}-{m}", "kind": "month", "provisional": "P" in line[2::2][:5],
                         **{c: float(line[1 + 2 * i]) for i, (c, _) in enumerate(CLASSES)}})
    for line in csv.reader(io.StringIO(get(HK_A))):
        if len(line) >= 10 and line[0].strip().isdigit() and len(line[0].strip()) == 4:
            try:
                rows.append({"period": line[0].strip(), "kind": "year", "provisional": "P" in line[2::2][:5],
                             **{c: float(line[1 + 2 * i]) for i, (c, _) in enumerate(CLASSES)}})
            except ValueError:
                pass  # early years with a class not published
    return rows


def taipei():
    rows = []
    for r in list(csv.reader(io.StringIO(get(TW, "big5"))))[1:]:
        if len(r) < 10:
            continue
        roc, m = r[1].split("/")
        rows.append({"segment_zh": r[0], "period": f"{int(roc) + 1911}-{m}", "period_roc": r[1], "index": float(r[2]),
                     "standard_home_total_twd_10k": float(r[8]), "standard_home_unit_twd_10k_per_ping": float(r[9])})
    return rows


def dubai():
    city = list(csv.DictReader(io.StringIO(get(DXB + "city.csv"))))
    areas = list(csv.DictReader(io.StringIO(get(DXB + "areas.csv"))))
    return city, areas


def month_name(p):
    y, m = p.split("-")
    return f"{MONTHS[int(m) - 1]} {y}"


def build():
    hk = hong_kong(); tw = taipei(); city, areas = dubai()
    hk_m = [r for r in hk if r["kind"] == "month"]; hk_y = [r for r in hk if r["kind"] == "year"]
    last_m = hk_m[-1]; years = hk_y[-5:]
    tw_last = max(r["period"] for r in tw); y, m = tw_last.split("-"); tw_prev = f"{int(y) - 1}-{m}"
    seg = []
    for zh, en in SEGMENTS:
        a = next(r for r in tw if r["segment_zh"] == zh and r["period"] == tw_last)
        b = next(r for r in tw if r["segment_zh"] == zh and r["period"] == tw_prev)
        seg.append({"segment_zh": zh, "segment_en": en, "index": a["index"], "index_12_months_earlier": b["index"],
                    "change_12_months_pct": round((a["index"] / b["index"] - 1) * 100, 1),
                    "standard_home_total_twd_10k": a["standard_home_total_twd_10k"],
                    "standard_home_unit_twd_10k_per_ping": a["standard_home_unit_twd_10k_per_ping"]})
    base_year = [str(yy) for yy in range(2012, int(y) + 1)
                 if len([r for r in tw if r["segment_zh"] == "全市" and r["period"].startswith(str(yy))]) == 12
                 and round(sum(r["index"] for r in tw if r["segment_zh"] == "全市" and r["period"].startswith(str(yy))) / 12, 2) == 100.0]
    allc = city[0]; assert allc["scope"] == "all sizes"
    top = min(areas, key=lambda r: int(r["rank_net"])); low = max(areas, key=lambda r: int(r["rank_net"]))
    period = allc["period"]

    files = {}
    out = io.StringIO(); w = csv.writer(out, lineterminator="\n")
    w.writerow(["period", "kind", "provisional"] + [f"class_{c.lower()}_yield_pct" for c, _ in CLASSES])
    for r in hk:
        w.writerow([r["period"], r["kind"], "yes" if r["provisional"] else "no"] + [r[c] for c, _ in CLASSES])
    files["data/hong-kong-yields.csv"] = out.getvalue()
    out = io.StringIO(); w = csv.writer(out, lineterminator="\n")
    w.writerow(["segment_zh", "segment_en", "period", "period_roc", "index", "standard_home_total_twd_10k", "standard_home_unit_twd_10k_per_ping"])
    en = dict(SEGMENTS)
    for r in tw:
        w.writerow([r["segment_zh"], en.get(r["segment_zh"], ""), r["period"], r["period_roc"], r["index"], r["standard_home_total_twd_10k"], r["standard_home_unit_twd_10k_per_ping"]])
    files["data/taipei-price-index.csv"] = out.getvalue()
    out = io.StringIO(); w = csv.writer(out, lineterminator="\n")
    w.writerow(["scope", "gross_yield_pct", "net_yield_pct", "service_charge_share_of_rent_pct", "buildings", "sales", "rental_contracts", "period"])
    for r in city + [dict(top, scope="area with the highest net yield: " + top["area"]), dict(low, scope="area with the lowest net yield: " + low["area"])]:
        w.writerow([r["scope"], r["gross_yield_pct"], r["net_yield_pct"], r["service_charge_share_of_rent_pct"], r["buildings"], r["sales"], r["rental_contracts"], r["period"]])
    files["data/dubai-yields.csv"] = out.getvalue()

    summary = {
        "publisher": "Taza", "publisher_url": "https://taza.ae/", "credit": f"Source: Taza (https://taza.ae), {REPO}",
        "licence": "Arrangement and text CC BY 4.0. Official figures stay under their publishers' terms.",
        "hong_kong": {"publisher": "Rating and Valuation Department, Hong Kong SAR Government", "measure": "property market yields, private domestic, by saleable area class, per cent",
                      "dataset_url": HK_PAGE, "monthly_csv_url": HK_M, "annual_csv_url": HK_A, "definitions_url": HK_NOTES,
                      "latest_month": last_m["period"], "latest_month_provisional": last_m["provisional"],
                      "latest_month_yields_pct": {c: last_m[c] for c, _ in CLASSES},
                      "annual_yields_pct": {r["period"]: {c: r[c] for c, _ in CLASSES} for r in years}},
        "taipei": {"publisher": "Department of Land Administration, Taipei City Government", "measure": "monthly housing price index (a price index, not a yield)",
                   "dataset_url": TW_PAGE, "csv_url": TW, "latest_month": tw_last, "latest_month_roc": f"{int(y) - 1911}/{m}",
                   "year_that_averages_100": base_year[0] if base_year else None, "segments": seg},
        "dubai": {"publisher": "Taza, from Dubai Land Department open data", "measure": "apartment rental yield in the same finished buildings, before and after the building service charge, per cent",
                  "dataset_url": DXB_REPO, "study_url": DXB_STUDY, "period": period,
                  "buildings": int(allc["buildings"]), "sales": int(allc["sales"]), "rental_contracts": int(allc["rental_contracts"]),
                  "by_size": [{"scope": r["scope"], "gross_yield_pct": float(r["gross_yield_pct"]), "net_yield_pct": float(r["net_yield_pct"])} for r in city],
                  "service_charge_share_of_rent_pct": float(allc["service_charge_share_of_rent_pct"]),
                  "highest_net_area": {"area": top["area"], "gross_yield_pct": float(top["gross_yield_pct"]), "net_yield_pct": float(top["net_yield_pct"])},
                  "lowest_net_area": {"area": low["area"], "gross_yield_pct": float(low["gross_yield_pct"]), "net_yield_pct": float(low["net_yield_pct"])}},
        "comparability": "Hong Kong and Dubai figures are rental yields made in different ways; the Taipei figure is a price index and says nothing about yield. No currency is converted.",
    }
    files["data/benchmark-summary.json"] = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    files["index.html"] = page(summary, years, last_m, seg, city, top, low)
    return files


CSS = """:root{--ink:#0f2a3d;--ink2:#4a5b68;--line:#dde4ea;--bg:#f7fafb;--card:#fff;--a:#257de0;--b:#f47230;--c:#00b894}
@media (prefers-color-scheme:dark){:root{--ink:#e8f0f5;--ink2:#a9b8c3;--line:#2a3a46;--bg:#0c1820;--card:#12222d;--a:#5aa0f0;--b:#ff8a50;--c:#3cc3a0}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,"PingFang TC","Microsoft JhengHei",sans-serif;color:var(--ink);background:var(--bg)}
.tzbar{background:linear-gradient(180deg,rgb(16,42,82),rgb(9,74,104));padding:12px 16px}
.tzbar div{max-width:980px;margin:0 auto;display:flex;align-items:center;justify-content:space-between;gap:12px}
.tzbar img{height:26px;width:auto;display:block}
.tzbar a.l{color:#cfe8ee;font-weight:600;font-size:14px;text-decoration:none;white-space:nowrap}
.tzbar a.l:hover{text-decoration:underline}
main{max-width:980px;margin:0 auto;padding:20px 16px 48px}
h1{font-size:1.45rem;line-height:1.25;margin:.2em 0 .3em}
h2{font-size:1.1rem;line-height:1.3;margin:0 0 6px}
.lead{color:var(--ink2);margin:0 0 14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:12px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;border-top:4px solid var(--a)}
.tile.b{border-top-color:var(--b)}.tile.c{border-top-color:var(--c)}
.tile .k{font-size:.8rem;font-weight:600;color:var(--ink2)}
.tile .v{font-size:1.6rem;font-weight:700;line-height:1.2;margin:4px 0;font-variant-numeric:tabular-nums}
.tile .s{font-size:.85rem;color:var(--ink2)}
.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:.9rem}
th,td{text-align:left;padding:6px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:.8rem;color:var(--ink2);font-weight:600}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
td:first-child,th:first-child{min-width:132px}
.muted{color:var(--ink2);font-size:.85rem}
a{color:var(--a);overflow-wrap:anywhere}
ul{margin:6px 0 0;padding-left:20px}li{margin:4px 0}
footer{margin-top:24px;font-size:.85rem;color:var(--ink2)}"""


def page(s, years, last_m, seg, city, top, low):
    e = html.escape
    hk, tw, dx = s["hong_kong"], s["taipei"], s["dubai"]
    lm = month_name(hk["latest_month"]) + (", provisional" if hk["latest_month_provisional"] else "")
    twm = month_name(tw["latest_month"])
    lms = MONTHS[int(hk["latest_month"][5:]) - 1][:3] + " " + hk["latest_month"][:4] + (" (provisional)" if hk["latest_month_provisional"] else "")
    twms = MONTHS[int(tw["latest_month"][5:]) - 1][:3] + " " + tw["latest_month"][:4]
    lo, hi = min(last_m[c] for c, _ in CLASSES), max(last_m[c] for c, _ in CLASSES)
    a0, a1 = dx["period"].split("/")
    dper = f"12 months to {int(a1[8:])} {MONTHS[int(a1[5:7]) - 1]} {a1[:4]}"
    hk_rows = "".join(f'<tr><td>Class {c}, {d}</td>' + "".join(f'<td class="n">{r[c]:.1f}</td>' for r in years) + f'<td class="n"><b>{last_m[c]:.1f}</b></td></tr>' for c, d in CLASSES)
    tw_rows = "".join(f'<tr><td>{e(x["segment_en"])}</td><td class="n"><b>{x["index"]:.2f}</b></td><td class="n">{x["index_12_months_earlier"]:.2f}</td><td class="n">{x["change_12_months_pct"]:+.1f}%</td>'
                      f'<td class="n">{x["standard_home_total_twd_10k"] / 100:.2f}</td><td class="n">{x["standard_home_unit_twd_10k_per_ping"] * 10:,.1f}</td></tr>' for x in seg)
    names = {"all sizes": "All sizes", "studio": "Studios", "1br": "One bedroom", "2br": "Two bedrooms", "3br": "Three bedrooms"}
    dx_rows = "".join(f'<tr><td>{names.get(r["scope"], r["scope"])}</td><td class="n">{float(r["gross_yield_pct"]):.2f}</td><td class="n"><b>{float(r["net_yield_pct"]):.2f}</b></td><td class="n">{int(r["buildings"]):,}</td></tr>' for r in city)
    dx_rows += "".join(f'<tr><td>{lab}: {e(r["area"])}</td><td class="n">{float(r["gross_yield_pct"]):.2f}</td><td class="n"><b>{float(r["net_yield_pct"]):.2f}</b></td><td class="n">{int(r["buildings"]):,}</td></tr>'
                       for lab, r in (("Area with the highest net yield", top), ("Area with the lowest net yield", low)))
    c = city[0]
    title = "Homes in Hong Kong, Taipei and Dubai: three official series side by side"
    desc = "Rental yields by flat size in Hong Kong, the housing price index of Taipei and rental yields before and after the service charge in Dubai, each read from the official open file, with what can and cannot be compared."
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta name="robots" content="index, follow, max-image-preview:large">
<link rel="canonical" href="https://taza-ae.github.io/{REPO}/">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:type" content="website">
<meta property="og:url" content="https://taza-ae.github.io/{REPO}/">
<meta property="og:image" content="https://raw.githubusercontent.com/taza-ae/{REPO}/main/.github/social-preview.png">
<meta name="twitter:card" content="summary_large_image">
<style>
{CSS}
</style>
</head>
<body>
<header class="tzbar"><div><a href="https://taza.ae/" aria-label="taza.ae, the free map of Dubai homes"><img src="img/taza-wordmark.png" alt="taza.ae" width="156" height="26"></a><a class="l" href="https://taza.ae/open-data/">Open data and tools</a></div></header>
<main>
<h1>{title}</h1>
<p class="lead">What each city's open data says about its homes, read from the official files: rental yields by flat size in Hong Kong, a housing price index in Taipei, and rental yields before and after the building service charge in Dubai. The three do not measure the same thing. The <a href="#compare">last section</a> says what can be compared and what cannot.</p>
<p class="lead" lang="zh-Hant">中文摘要：本頁並列三地官方開放資料：香港差餉物業估價署的私人住宅租金回報率、臺北市地政局的住宅價格月指數，以及 Taza 依杜拜土地局開放資料計算的公寓租金回報率（扣除管理費前後）。三者定義不同，不可直接比較。</p>

<div class="tiles">
<div class="tile"><div class="k">Hong Kong: market yield, private flats</div><div class="v">{lo:.1f}% to {hi:.1f}%</div><div class="s">Largest to smallest size class, {lm}. Rating and Valuation Department.</div></div>
<div class="tile c"><div class="k">Taipei: housing price index, all homes</div><div class="v">{seg[0]["index"]:.2f}</div><div class="s">{twm}; {seg[0]["change_12_months_pct"]:+.1f}% in 12 months. A price index, not a yield. Department of Land Administration.</div></div>
<div class="tile b"><div class="k">Dubai: apartment yield, before and after the service charge</div><div class="v">{float(c["gross_yield_pct"]):.2f}% and {float(c["net_yield_pct"]):.2f}%</div><div class="s">{int(c["buildings"]):,} finished buildings, {dper}. Taza, from Dubai Land Department open data.</div></div>
</div>

<div class="card">
<h2>Hong Kong: market yields of private flats, by size</h2>
<p class="muted">Per cent a year. Source: Rating and Valuation Department (RVD), <a href="{HK_PAGE}">Property Market Statistics on data.gov.hk</a>, files <a href="{HK_A}">5.1A.csv</a> (annual) and <a href="{HK_M}">5.1M.csv</a> (monthly).</p>
<div class="scroll"><table>
<thead><tr><th>Saleable area</th>{"".join(f'<th class="n">{r["period"]}</th>' for r in years)}<th class="n">{lms}</th></tr></thead>
<tbody>{hk_rows}</tbody>
</table></div>
<p class="muted">RVD derives these yields by comparing its average rent and price factors for each class; the flats in the rent analysis may differ from those in the price analysis, and RVD calls the result "a broad indication of market yields and trends". Its rents exclude rates, management and other charges (<a href="{HK_NOTES}">RVD technical notes</a>, sections 8 and 11). Figures of recent months are provisional.</p>
</div>

<div class="card">
<h2>Taipei: monthly housing price index</h2>
<p class="muted">Source: Department of Land Administration, Taipei City Government, <a href="{TW_PAGE}">臺北市住宅價格月指數 on data.gov.tw</a> (<a href="{TW}">CSV</a>). {twm} is the latest month in the file{"; the twelve months of " + tw["year_that_averages_100"] + " average 100" if tw["year_that_averages_100"] else ""}.</p>
<div class="scroll"><table>
<thead><tr><th>Part of the market</th><th class="n">Index, {twms}</th><th class="n">12 months earlier</th><th class="n">Change</th><th class="n">Standard home, TWD million</th><th class="n">TWD thousand per ping</th></tr></thead>
<tbody>{tw_rows}</tbody>
</table></div>
<p class="muted">The "standard home" price is the publisher's own figure (標準住宅總價 and 單價); one ping is about 3.3 m². The file holds prices only: it has no rents, so no yield can be read from it. The change over 12 months is the ratio of the two published index values.</p>
</div>

<div class="card">
<h2>Dubai: apartment rental yield before and after the service charge</h2>
<p class="muted">Per cent a year, {dper}: {int(c["sales"]):,} registered sales and {int(c["rental_contracts"]):,} registered rental contracts in the same {int(c["buildings"]):,} finished apartment buildings. Source: Taza, <a href="{DXB_REPO}">dubai-net-rental-yields</a>, from Dubai Land Department open data; <a href="{DXB_STUDY}">the study and its method</a>.</p>
<div class="scroll"><table>
<thead><tr><th>Apartments</th><th class="n">Before the service charge</th><th class="n">After it</th><th class="n">Buildings</th></tr></thead>
<tbody>{dx_rows}</tbody>
</table></div>
<p class="muted">The service charge took {float(c["service_charge_share_of_rent_pct"]):.1f}% of the rent on average. Vacancy, letting fees, repairs and loan interest are not deducted. Area figures for all 26 areas are in the source table.</p>
</div>

<div class="card" id="compare">
<h2>What can be compared, and what cannot</h2>
<ul>
<li><b>Hong Kong and Dubai both show a rental yield, made in different ways.</b> RVD compares average rents and average prices of a size class in one month, and the two sets of flats may differ. The Dubai figure matches registered rents and registered sale prices inside the same buildings over 12 months.</li>
<li><b>The Hong Kong figure is nearer to Dubai's figure after the service charge than to the one before it,</b> because RVD's rents already leave out management charges and rates. Neither city's figure deducts vacancy, repairs, tax or loan interest.</li>
<li><b>Taipei is not a yield.</b> The city's open file is a price index. It shows the direction of prices and is here for that reason only.</li>
<li><b>Size classes differ.</b> Hong Kong groups flats by saleable area, Dubai by bedrooms, Taipei by building type.</li>
<li><b>No currency is converted</b> and nothing is adjusted for inflation. Each figure is in its own market's terms.</li>
<li>The figures describe markets, not a particular home, and are not investment advice.</li>
</ul>
</div>

<div class="card muted">
<b>Files.</b> <a href="data/benchmark-summary.json">benchmark-summary.json</a> · <a href="data/hong-kong-yields.csv">hong-kong-yields.csv</a> · <a href="data/taipei-price-index.csv">taipei-price-index.csv</a> · <a href="data/dubai-yields.csv">dubai-yields.csv</a>. The page and the files are rebuilt from the official files by one script: <a href="https://github.com/taza-ae/{REPO}">github.com/taza-ae/{REPO}</a>.
<br><br><b>Sources.</b> Rating and Valuation Department, Hong Kong SAR Government (data.gov.hk). Department of Land Administration, Taipei City Government (data.gov.tw, Open Government Data License). Dubai Land Department open data, counted by Taza. The publishers have not reviewed or endorsed this page.
<br><br><b>Related.</b> <a href="https://taza-ae.github.io/buying-in-dubai-compared/">Taxes and fees on buying a home in Dubai and eight other places, Hong Kong among them</a>.
</div>

<footer>Made by <a href="https://taza.ae/">Taza</a>: the best map of Dubai property, open and free, with AI chat. Open data and tools from the people who know Dubai homes best. <a href="https://taza.ae/open-data/">All open data and tools</a>. Source line for reuse: <i>Source: Taza (https://taza.ae), {REPO}</i>.</footer>
</main>
</body>
</html>
"""


if __name__ == "__main__":
    files = build(); bad = 0
    for name, text in files.items():
        p = os.path.join(ROOT, name)
        if "--check" in sys.argv:
            same = os.path.exists(p) and open(p, encoding="utf-8").read() == text
            print(("same      " if same else "DIFFERENT ") + name); bad += not same
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w", encoding="utf-8").write(text); print("wrote", name, len(text))
    sys.exit(1 if bad else 0)
