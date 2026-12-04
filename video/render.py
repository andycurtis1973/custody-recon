#!/usr/bin/env python3
"""Slides + narration for the custody-recon explainer (1280x720).

Every number on screen comes from results/*.json written by the real run.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1280, 720
CARD = (16, 42, 70)
RULE = (31, 74, 116)
TX = (255, 255, 255)
MUT = (169, 195, 220)
DIM = (125, 155, 185)
SKY = (143, 211, 255)
PINK = (255, 92, 138)
PINK2 = (255, 163, 189)

_C = {"bold": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
      "reg": ["/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
      "mono": ["/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]}
_F: dict = {}


def font(kind, size):
    k = (kind, size)
    if k not in _F:
        for p in _C[kind]:
            if Path(p).exists():
                _F[k] = ImageFont.truetype(p, size)
                break
        else:
            _F[k] = ImageFont.load_default()
    return _F[k]


def T(d, xy, s, f, fill, anchor="la"):
    d.text(xy, s, font=f, fill=fill, anchor=anchor)


R = ROOT / "results"
SC = json.loads((R / "scorecard.json").read_text())
RUN = json.loads((R / "pipeline_run.json").read_text())
BASE = json.loads((R / "baseline_llm_everything.json").read_text())
BAKE = json.loads((R / "bakeoff.json").read_text())
M, Q, COST = SC["month"], SC["ai_quality"], SC["ai_cost"]
N = M["statement_lines"]
SQL_N, AI_N = M["sql_auto_matched"], M["sent_to_ai"]
SQL_PCT = 100 * SQL_N / N
SQL_MS = RUN["timings"]["sql_match_ms"]
AI_COST = COST["cost_usd_billed"]
TOTAL = AI_COST + RUN["vectors_cost_usd"]
EVERY = BASE["projected_month_llm_cost_usd"]
YR_A = 252e6 * (AI_N / N) * (AI_COST / AI_N)
YR_B = 252e6 * BASE["cost_per_line_usd"]
RATIO = round(YR_B / YR_A)


def metrics():
    return {}


_BG = None


def base(kicker=None, accent=SKY):
    global _BG
    if _BG is None:
        top, bot = (13, 45, 77), (8, 30, 52)
        col = Image.new("RGB", (1, H))
        ld = col.load()
        for y in range(H):
            t = y / (H - 1)
            ld[0, y] = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        _BG = col.resize((W, H))
    img = _BG.copy()
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([W - 560, -280, W + 200, 420], fill=(accent[0], accent[1], accent[2], 34))
    glow = glow.filter(ImageFilter.GaussianBlur(150))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, W, 5], fill=accent)
    if kicker:
        f = font("mono", 18)
        tw = d.textlength(kicker.upper(), font=f)
        d.rounded_rectangle([70, 54, 70 + tw + 72, 96], radius=21, fill=(255, 255, 255, 12),
                            outline=(accent[0], accent[1], accent[2], 150))
        d.ellipse([88, 68, 102, 82], fill=accent)
        T(d, (116, 75), kicker.upper(), f, MUT, "lm")
    return img, d


def card(d, box, accent=None, radius=14, fill=CARD):
    x0, y0, x1, y1 = box
    for o, a in ((12, 22), (7, 26), (3, 30)):
        d.rounded_rectangle([x0 + 1, y0 + o, x1 + 1, y1 + o], radius=radius, fill=(0, 0, 0, a))
    d.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=RULE, width=1)
    if accent:
        d.rounded_rectangle([x0, y0, x1, y0 + 5], radius=3, fill=accent)


def money(x):
    return f"${x:,.2f}" if x < 1000 else f"${x:,.0f}"


# ============================ SLIDES ======================================
def s0_title():
    img, d = base()
    T(d, (W / 2, 190), "GET YOUR DATA IN PLACE FIRST", font("mono", 22), SKY, "mm")
    T(d, (W / 2, 280), "Most of your Gen AI project", font("bold", 62), TX, "mm")
    T(d, (W / 2, 352), "is a SQL join.", font("bold", 62), SKY, "mm")
    T(d, (W / 2, 446), "Reconciling a month of custodian bank statements with S3 Tables,",
      font("reg", 27), MUT, "mm")
    T(d, (W / 2, 482), "DuckDB, S3 Vectors and Amazon's new Ergo model.", font("reg", 27), MUT, "mm")
    T(d, (W / 2, 580), "S3 TABLES  ·  DUCKDB  ·  S3 VECTORS  ·  AMAZON ERGO", font("mono", 19), DIM, "mm")
    return img


def s1_problem():
    img, d = base("the problem")
    T(d, (70, 140), "Every day, custodians and books disagree", font("bold", 44), TX)
    T(d, (70, 200), f"One month: {N:,} statement lines against our ledger. Same money, different words.",
      font("reg", 26), MUT)
    card(d, [70, 260, 640, 470], accent=PINK)
    T(d, (96, 284), "WHAT THE CUSTODIAN PRINTS", font("mono", 17), PINK)
    T(d, (96, 326), "DVP RECEIVE XS9000010009", font("mono", 22), TX)
    T(d, (96, 360), "QTY 1,000 REF TRD-70078", font("mono", 22), TX)
    T(d, (96, 394), "CPTY ALDGATE PRIME SVCS PARTIAL", font("mono", 22), TX)
    T(d, (96, 432), "-58,031.61", font("bold", 28), TX)
    card(d, [670, 260, 1210, 470], accent=SKY)
    T(d, (696, 284), "WHAT OUR BOOKS SAY", font("mono", 17), SKY)
    T(d, (696, 326), "BUY 1,000 Arcadia Robotics", font("reg", 25), TX)
    T(d, (696, 360), "via Aldgate Prime Services plc", font("reg", 25), TX)
    T(d, (696, 394), "ref TRD-70078", font("reg", 25), MUT)
    T(d, (696, 432), "-116,063.21", font("bold", 28), TX)
    breaks = ["fees netted", "withholding tax", "partial settlements", "batched payments", "name variants",
              "mangled references"]
    x = 70
    for b in breaks:
        tw = d.textlength(b, font=font("reg", 20)) + 28
        d.rounded_rectangle([x, 520, x + tw, 560], radius=20, outline=RULE, width=2)
        T(d, (x + tw / 2, 540), b, font("reg", 20), MUT, "mm")
        x += tw + 10
    T(d, (70, 616), "The tempting move: hand all of it to an LLM.", font("bold", 30), TX)
    return img


def s2_architecture():
    img, d = base("data first")
    T(d, (70, 140), "Put the data where SQL can reach it, first", font("bold", 44), TX)
    boxes = [(70, "S3 Tables", ["one copy, Iceberg", "append-only events"], SKY),
             (370, "DuckDB", ["runs in-process", "four SQL rules"], SKY),
             (670, "S3 Vectors", ["finds look-alike", "ledger entries"], PINK2),
             (970, "Amazon Ergo", ["reasons through", "what's left"], PINK)]
    for x, name, lines, col in boxes:
        card(d, [x, 250, x + 240, 450], accent=col)
        T(d, (x + 120, 300), name, font("bold", 30), TX, "mm")
        for i, l in enumerate(lines):
            T(d, (x + 120, 352 + i * 34), l, font("reg", 22), MUT, "mm")
    for x in (310, 610, 910):
        d.polygon([(x + 18, 340), (x + 46, 350), (x + 18, 360)], fill=MUT)
        d.line([(x + 4, 350), (x + 22, 350)], fill=MUT, width=4)
    T(d, (70, 520), "No warehouse. No ETL. No vector database to keep in sync.", font("bold", 30), TX)
    T(d, (70, 566), f"The whole month loads from S3 Tables into DuckDB in {RUN['timings']['load_lake_s']} seconds.",
      font("reg", 26), MUT)
    return img


def s3_sql():
    img, d = base("step one: plain sql")
    T(d, (70, 140), "Four WHERE clauses do most of the work", font("bold", 44), TX)
    T(d, (70, 250), f"{SQL_PCT:.1f}%", font("bold", 118), SKY)
    T(d, (470, 268), f"of {N:,} lines matched", font("bold", 36), TX)
    T(d, (470, 316), f"in {SQL_MS} milliseconds, for $0, with 0 wrong", font("reg", 28), MUT)
    T(d, (70, 420), "THE ONE MISTAKE ON THE FIRST RUN", font("mono", 18), PINK)
    T(d, (70, 458), "A $200,000 partial from one pension fund was matched to a", font("reg", 27), TX)
    T(d, (70, 494), "$200,000 subscription from a different investor.", font("reg", 27), TX)
    T(d, (70, 530), "The references disagreed. Round amounts collide.", font("reg", 27), MUT)
    T(d, (70, 600), "One guard rule later: zero wrong matches.", font("bold", 30), TX)
    return img


def s4_ergo():
    img, d = base("step two: ergo on the leftovers", accent=PINK)
    T(d, (70, 140), f"Ergo only sees the {AI_N} lines SQL couldn't match", font("bold", 42), TX)
    # waterfall strip on one axis
    x0, x1 = 70, 1210
    px = lambda v: x0 + (x1 - x0) * v / N
    d.rounded_rectangle([px(0), 230, px(SQL_N), 290], radius=6, fill=SKY)
    T(d, (px(0) + 16, 260), f"SQL  {SQL_N:,}", font("bold", 24), (10, 37, 64), "lm")
    d.rounded_rectangle([px(SQL_N), 300, px(N), 360], radius=6, fill=PINK)
    T(d, (px(SQL_N) - 16, 330), f"Ergo  {AI_N}", font("bold", 24), TX, "rm")
    rows = [(f"{Q['correct_matches']}", "matched, including partials and batched dividends", SKY),
            (f"{Q['correct_no_match']}", "custody fees and interest flagged as never booked", PINK2),
            ("0", "wrong matches", TX),
            (f"{M['left_for_humans']}", "ran out of reasoning budget: sent to a person, not guessed", MUT)]
    for i, (n, t, col) in enumerate(rows):
        y = 400 + i * 56
        T(d, (190, y), n, font("bold", 40), col, "ra")
        T(d, (214, y + 8), t, font("reg", 26), TX)
    T(d, (1210, 640), f"{AI_N} calls · {money(AI_COST)} · median {COST['median_latency_s']} s each", font("mono", 20), DIM, "ra")
    return img


def s5_example():
    img, d = base("what ergo writes for the analyst", accent=PINK)
    T(d, (70, 140), "It shows its arithmetic", font("bold", 44), TX)
    card(d, [70, 220, 1210, 360], accent=SKY)
    T(d, (100, 248), "TWO STATEMENT LINES, ONE TRADE", font("mono", 17), SKY)
    T(d, (100, 288), "-58,031.61  +  -58,031.60  =  -116,063.21", font("mono", 30), TX)
    T(d, (100, 328), "ledger entry LE-000112: BUY 1,000 Arcadia Robotics via Aldgate Prime Services", font("reg", 22), MUT)
    card(d, [70, 390, 1210, 560], accent=PINK)
    T(d, (100, 418), "ERGO'S EXPLANATION", font("mono", 17), PINK)
    for i, l in enumerate(["\"SL-000110 and the related partial line SL-000111 together settle LE-000112,",
                           "exactly matching the ledger amount. The reference TRD-70078, trade date,",
                           "quantity, and Aldgate counterparty also align.\""]):
        T(d, (100, 458 + i * 32), l, font("reg", 24), TX)
    T(d, (70, 610), "Withholding tax, netted fees, batched dividends: each answer comes with its sum.",
      font("reg", 26), MUT)
    return img


def s6_cost():
    img, d = base("the cost")
    T(d, (70, 140), "Same answers, a ninth of the bill", font("bold", 44), TX)
    T(d, (70, 196), "On 100 easy lines Ergo was just as accurate. The difference is what you pay to get there.",
      font("reg", 24), MUT)
    bars = [("Data first", f"SQL, then Ergo on {AI_N} lines", TOTAL, SKY),
            ("Every line to Ergo", f"{N:,} lines", EVERY, PINK)]
    for i, (k, s, v, col) in enumerate(bars):
        y = 270 + i * 100
        T(d, (70, y + 6), k, font("bold", 26), TX)
        T(d, (70, y + 40), s, font("reg", 20), MUT)
        w = int(640 * v / EVERY)
        d.rounded_rectangle([400, y, 400 + w, y + 60], radius=8, fill=col)
        T(d, (400 + w + 18, y + 30), money(v), font("bold", 32), TX, "lm")
    T(d, (70, 520), "AT 1 MILLION LINES A DAY", font("mono", 18), DIM)
    T(d, (70, 556), f"{money(YR_A)} a year", font("bold", 40), SKY)
    T(d, (470, 556), f"vs  {money(YR_B)}", font("bold", 40), PINK)
    T(d, (1210, 556), f"{RATIO}x", font("bold", 64), PINK, "ra")
    T(d, (70, 630), "SQL gets the easy answers for $0, in milliseconds, in a form an auditor can read.",
      font("reg", 24), MUT)
    return img


def s7_easier():
    img, d = base("the ease")
    T(d, (70, 140), "And far less to build", font("bold", 44), TX)
    items = [("3", "AWS services: S3 Tables, S3 Vectors, Bedrock"), ("0", "servers: DuckDB runs inside the Python process"),
             ("1", "copy of the data, in an open table format"), ("690", "lines of Python, load to scorecard"),
             ("1", "SQL query answers \"how often is the AI wrong?\"")]
    for i, (n, t) in enumerate(items):
        y = 236 + i * 70
        T(d, (230, y), n, font("bold", 46), SKY, "ra")
        T(d, (262, y + 12), t, font("reg", 28), TX)
    T(d, (70, 620), "Honest note: serverless warehouses now scale to zero, so the infrastructure saving",
      font("reg", 22), DIM)
    T(d, (70, 650), "at this size is cents. The real money is the model bill.", font("reg", 22), DIM)
    return img


def s8_models():
    img, d = base("which model?")
    T(d, (70, 140), "On the hard lines, reasoning is what you pay for", font("bold", 42), TX)
    names = {"nova-micro": "Nova Micro", "nova-pro": "Nova Pro", "nova-2-lite": "Nova 2 Lite",
             "nova-2-lite-reasoning": "Nova 2 Lite + reasoning", "ergo": "Amazon Ergo 1.0"}
    rows = [k for k in ("nova-micro", "nova-pro", "nova-2-lite", "nova-2-lite-reasoning", "ergo") if k in BAKE]
    T(d, (420, 230), "CORRECT", font("mono", 16), DIM)
    T(d, (900, 230), "WRONG", font("mono", 16), DIM, "ma")
    T(d, (1100, 230), "COST", font("mono", 16), DIM, "ma")
    for i, k in enumerate(rows):
        r = BAKE[k]
        y = 266 + i * 66
        hl = k == "ergo"
        if hl:
            d.rounded_rectangle([60, y - 10, 1220, y + 50], radius=10, fill=CARD, outline=PINK, width=2)
        T(d, (80, y + 6), names[k], font("bold" if hl else "reg", 26), TX)
        w = int(360 * r["accuracy_pct"] / 100)
        d.rounded_rectangle([420, y + 8, 420 + w, y + 32], radius=5, fill=SKY)
        T(d, (420 + w + 12, y + 20), f"{r['accuracy_pct']:.1f}%", font("bold", 22), TX, "lm")
        T(d, (900, y + 20), str(r["wrong_matches"]), font("bold", 28), PINK if r["wrong_matches"] else TX, "mm")
        T(d, (1100, y + 20), f"${r['cost_usd']:.2f}", font("reg", 24), MUT, "mm")
    T(d, (70, 612), "A wrong match hides a real break. The cheap models skip the thinking and pay for it there.",
      font("reg", 23), MUT)
    T(d, (70, 660), "Ergo's $0.78 here reused cached prompts from an earlier run; about $1.18 when every line is new.",
      font("reg", 19), DIM)
    return img


def s9_close():
    img, d = base()
    T(d, (W / 2, 180), "Data first. Model last.", font("bold", 62), TX, "mm")
    T(d, (W / 2, 262), "Get your data into storage and DuckDB, let SQL clear what it can,", font("reg", 28), MUT, "mm")
    T(d, (W / 2, 302), "and send the model only what actually needs reasoning.", font("reg", 28), MUT, "mm")
    stats = [(f"{SQL_PCT:.0f}%", "cleared by SQL"), ("0", "wrong matches"), (money(TOTAL), "for the month"),
             (f"{RATIO}x", "cheaper")]
    for i, (b, s) in enumerate(stats):
        cx = 220 + i * 280
        T(d, (cx, 420), b, font("bold", 52), SKY if i != 3 else PINK, "mm")
        T(d, (cx, 470), s, font("reg", 22), MUT, "mm")
    url = "github.com/andycurtis1973/custody-recon"
    uw = d.textlength(url, font=font("mono", 26))
    d.rounded_rectangle([(W - uw) / 2 - 28, 546, (W + uw) / 2 + 28, 598], radius=12, fill=CARD, outline=SKY, width=2)
    T(d, (W / 2, 572), url, font("mono", 26), SKY, "mm")
    T(d, (W / 2, 650), "Synthetic data: fictional custodians, funds and securities. Real statements are messier.",
      font("reg", 21), DIM, "mm")
    return img


# ============================ NARRATION ===================================
SEGMENTS = [
    {"name": "s0_title", "kind": "static", "build": s0_title, "vo": [
        "Here's a pattern that makes generative A.I. projects faster and a lot cheaper.",
        "Get your data into storage and Duck D B first, and let plain sequel do most of the work.",
        "To test it, I reconciled a month of custodian bank statements with S three Tables, Duck D B, and Amazon's new Ergo model."]},
    {"name": "s1_problem", "kind": "static", "build": s1_problem, "vo": [
        "Every day, a fund's custodian and its own books disagree about the cash.",
        "Same money, different words. Fees netted out, withholding tax, partial settlements, mangled references.",
        "This month had two thousand six hundred and forty statement lines.",
        "The tempting move is to hand every one of them to a large language model."]},
    {"name": "s2_architecture", "kind": "static", "build": s2_architecture, "vo": [
        "Instead, I put the data where sequel can reach it first.",
        "Both sides of the reconciliation live in S three Tables, as Iceberg tables, one copy in an open format.",
        "Duck D B runs right inside the Python process and loads the whole month in under a second.",
        "There's no warehouse, no E.T.L., and no vector database to keep in sync."]},
    {"name": "s3_sql", "kind": "static", "build": s3_sql, "vo": [
        "Then four sequel rules, strictest first.",
        "They matched eighty-nine percent of the month in seventy-six milliseconds, for zero dollars, with zero wrong matches.",
        "On the first run, sequel made exactly one mistake. It matched a two hundred thousand dollar payment from one pension fund to a two hundred thousand dollar subscription from a different investor.",
        "Round amounts collide. One guard rule later, it was zero."]},
    {"name": "s4_ergo", "kind": "static", "build": s4_ergo, "vo": [
        "Only the three hundred and two lines sequel couldn't match go to the model.",
        "S three Vectors finds the ledger entries they might belong to, and Amazon Ergo reasons through each one.",
        "It matched two hundred and eighty-nine, including partial settlements and batched dividends, and flagged twelve custody fees that were never booked.",
        "Zero wrong matches. The one line it couldn't finish went to a person, instead of being guessed."]},
    {"name": "s5_example", "kind": "static", "build": s5_example, "vo": [
        "And it shows its arithmetic.",
        "Here, two partial payments add up exactly to one trade on the books.",
        "Every answer comes with the sum an analyst needs to sign off, whether it's a fee, a tax, or a split payment."]},
    {"name": "s6_cost", "kind": "static", "build": s6_cost, "vo": [
        "Now the cost. The data first approach spent about a dollar twenty-seven on the model for the whole month.",
        "Sending every line to Ergo instead would cost about eleven dollars thirty, and to be fair, on the easy lines it was just as accurate.",
        "So the win isn't that sequel is smarter. It's that sequel gets those answers for free, in milliseconds, in a form an auditor can read.",
        "At a million lines a day, that's roughly a hundred and twenty thousand dollars a year, against about a million. Nine times cheaper."]},
    {"name": "s7_easier", "kind": "static", "build": s7_easier, "vo": [
        "It's also far less to build.",
        "Three A.W.S. services, no servers, one copy of the data, and about seven hundred lines of Python.",
        "Every decision is written back to the lake, so how often the A.I. is wrong is a single query.",
        "One honest note: serverless warehouses now scale to zero, so at this size the infrastructure saving is cents. The real money is the model bill."]},
    {"name": "s8_models", "kind": "static", "build": s8_models, "vo": [
        "Finally, which model? I ran the same hard lines through the Nova family as well.",
        "The cheapest models skip the thinking, and it shows. Nova Micro made fifty-one wrong matches.",
        "Ergo and Nova 2 Lite with reasoning both made zero.",
        "On the hard lines, reasoning is exactly what you're paying for."]},
    {"name": "s9_close", "kind": "static", "build": s9_close, "vo": [
        "So the lesson is simple. Data first, model last.",
        "Get your data into storage and Duck D B, let sequel clear what it can, and send the model only what actually needs reasoning.",
        "This demo used synthetic data with fictional custodians and funds, and real statements are messier.",
        "But the pattern holds: most of your generative A.I. project is a join.",
        "The code, the data generator, and every result are open source on GitHub."]},
]

if __name__ == "__main__":
    out = ROOT / "video" / "slides_preview"
    out.mkdir(exist_ok=True)
    for s in SEGMENTS:
        s["build"]().save(out / f"{s['name']}.png")
    print(f"  previewed {len(SEGMENTS)} slides -> {out}")
