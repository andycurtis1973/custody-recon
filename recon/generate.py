"""Synthetic custodian cash reconciliation data.

    python -m recon.generate            # writes data/*.parquet

Two sides of one month (November 2026) of cash movements for a small
asset manager with funds held at three custodians:

  ledger_entries   what the manager's books EXPECT to settle (the internal side)
  statement_lines  what the custodian SAYS settled (camt.053 / MT950-style lines)
  answer_key       which line(s) truly belong to which entry(ies), and why they
                   differ. Never shown to the matcher; used only for grading.

Most pairs are clean. A known share carry a realistic "break" from the catalog
below, so every AI decision can be graded against the truth.

ALL DATA IS SYNTHETIC. Custodians, brokers, funds, investors and securities are
fictional; ISINs use a fictional "XS9" prefix with a valid check digit.
"""
from __future__ import annotations

import random
import string
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import duckdb

R = random.Random(20261203)
DATA = Path(__file__).resolve().parent.parent / "data"

MONTH_START = date(2026, 11, 2)
MONTH_END = date(2026, 11, 30)

# ── Reference data (fictional) ───────────────────────────────────────────────
CUSTODIANS = {
    "CUST-A": "Meridian Trust & Custody",
    "CUST-B": "Northgate Securities Services",
    "CUST-C": "Bluewater Global Custody",
}
FUNDS = [
    ("F01", "Larchmont Core Equity Fund", "CUST-A", "USD"),
    ("F02", "Larchmont Global Income Fund", "CUST-A", "USD"),
    ("F03", "Larchmont Small Cap Fund", "CUST-B", "USD"),
    ("F04", "Larchmont Europe Fund", "CUST-C", "EUR"),
    ("F05", "Larchmont Sterling Bond Fund", "CUST-C", "GBP"),
    ("F06", "Larchmont Dividend Growth Fund", "CUST-B", "USD"),
    ("F07", "Larchmont Short Duration Fund", "CUST-A", "USD"),
    ("F08", "Larchmont EM Opportunities Fund", "CUST-C", "USD"),
]

# Brokers: (legal name on our books, the variants custodians actually print)
BROKERS = [
    ("Harbor Point Securities LLC", ["HARBOR POINT SEC LLC", "HARBR PT SEC", "HARBOR POINT SECURITI", "HPS LLC NY"]),
    ("Kestrel Capital Markets Ltd", ["KESTREL CAP MKTS LTD", "KESTREL CAPITAL MKT", "KCM LTD LDN", "KESTREL CM"]),
    ("Ironbridge & Co. Inc.", ["IRONBRIDGE AND CO INC", "IRONBRIDGE CO", "IRONBRDG & CO", "IBC INC"]),
    ("Sable Rock Brokerage N.A.", ["SABLE ROCK BRKG NA", "SABLEROCK BROKERAGE", "SRB NA", "SABLE ROCK BROK"]),
    ("Pemberton Clearing Corp.", ["PEMBERTON CLR CORP", "PEMBERTON CLEARING", "PCC CLEARING", "PEMBRTN CLR"]),
    ("Aldgate Prime Services plc", ["ALDGATE PRIME SVCS PLC", "ALDGATE PRIME", "APS PLC LDN", "ALDGT PRIME SVCS"]),
]
INVESTORS = [
    ("State Teachers Pension Plan of Ohio Valley", ["ST TEACHERS PENS OHIO VLY", "STATE TCHRS PENSION OV", "STPP OHIO VALLEY"]),
    ("Granite Peak Family Office LLC", ["GRANITE PEAK FAM OFF", "GRANITE PK FAMILY OFFICE", "GPFO LLC"]),
    ("Cedar Hollow University Endowment", ["CEDAR HOLLOW UNIV ENDOW", "CEDAR HOLLOW ENDOWMENT", "CHU ENDOWMENT"]),
    ("Brightwater Insurance Co.", ["BRIGHTWATER INS CO", "BRIGHTWATER INSURANCE", "BWIC GENERAL ACCT"]),
    ("Municipal Workers Retirement Fund", ["MUNI WORKERS RET FD", "MUNICIPAL WRKRS RETIREMNT", "MWRF"]),
]
ISSUERS = ["Arcadia Robotics", "Bexley Foods", "Corvane Energy", "Dunmore Pharma", "Elmstead Logistics",
           "Fairhaven Semis", "Glenrock Mining", "Halvorsen Telecom", "Islay Water", "Juniper Health",
           "Kilnworth Materials", "Lowther Retail", "Marchbank Insurance", "Northam Rail", "Orrin Software",
           "Pellow Chemicals", "Quarry Lane REIT", "Rothmere Bank", "Selkirk Aerospace", "Tamsin Media"]


def _isin_check(body: str) -> str:
    digits = "".join(str(int(c, 36)) for c in body)
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 == 0 else 1)
        total += n // 10 + n % 10
    return str((10 - total % 10) % 10)


def _isin(i: int) -> str:
    body = f"XS9{i:08d}"
    return body + _isin_check(body)


SECURITIES = [(_isin(1000 + i * 37), name) for i, name in enumerate(ISSUERS)]


def biz_days(a: date, b: date) -> list[date]:
    out, d = [], a
    while d <= b:
        if d.weekday() < 5 and d != date(2026, 11, 26):  # skip weekends + US Thanksgiving
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = biz_days(MONTH_START, MONTH_END)


def next_biz(d: date, n: int = 1) -> date:
    out = d
    for _ in range(n):
        out += timedelta(days=1)
        while out.weekday() >= 5 or out == date(2026, 11, 26):
            out += timedelta(days=1)
    return out


def money(x: float) -> float:
    return round(x, 2)


def fmt(x: float) -> str:
    return f"{abs(x):,.2f}"


# ── Model objects ────────────────────────────────────────────────────────────
@dataclass
class Entry:
    entry_id: str
    fund_id: str
    account_id: str
    currency: str
    amount: float
    value_date: date
    entry_type: str
    trade_ref: str | None
    isin: str | None
    counterparty: str | None
    description: str


@dataclass
class Line:
    line_id: str
    custodian_id: str
    account_id: str
    currency: str
    amount: float
    value_date: date
    booking_date: date
    txn_code: str
    end_to_end_ref: str | None
    narrative: str


@dataclass
class Store:
    entries: list[Entry] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    key: list[dict] = field(default_factory=list)
    _e: int = 0
    _l: int = 0
    _g: int = 0

    def eid(self) -> str:
        self._e += 1
        return f"LE-{self._e:06d}"

    def lid(self) -> str:
        self._l += 1
        return f"SL-{self._l:06d}"

    def link(self, line_ids: list[str], entry_ids: list[str], break_type: str, note: str) -> None:
        self._g += 1
        self.key.append({
            "group_id": f"G-{self._g:05d}", "line_ids": ",".join(line_ids),
            "entry_ids": ",".join(entry_ids), "break_type": break_type, "note": note,
        })


_trade_seq = iter(range(70000, 99999))


def trade_ref() -> str:
    return f"TRD-{next(_trade_seq)}"


def garble(ref: str) -> str:
    """What a custodian does to your reference: drop the dash, truncate, or transpose."""
    raw = ref.replace("-", "")
    roll = R.random()
    if roll < 0.4:
        return raw  # TRD88231 — still findable once normalized
    if roll < 0.7:
        return raw[:-2]  # truncated: TRD882
    i = R.randrange(3, len(raw) - 1)
    return raw[:i] + raw[i + 1] + raw[i] + raw[i + 2:]  # transposed digits


# ── Movement builders: each returns the ledger entry and the "true" line ──────
def account_for(fund) -> str:
    return f"{fund[2]}-{fund[0]}-{fund[3]}"


def trade(fund, d: date) -> tuple[Entry, dict]:
    side = R.choice(["BUY", "SELL"])
    isin, issuer = R.choice(SECURITIES)
    broker, variants = R.choice(BROKERS)
    qty = R.choice([500, 1000, 2500, 5000, 7500, 10000, 12000, 20000, 25000])
    px = round(R.uniform(12, 380), 2)
    gross = qty * px
    commission = money(gross * R.choice([0.0002, 0.0003, 0.0005]))
    amt = money(-(gross + commission) if side == "BUY" else gross - commission)
    ref = trade_ref()
    e = Entry("", fund[0], account_for(fund), fund[3], amt, d, "trade_settlement", ref, isin, broker,
              f"{side} {qty:,} {issuer} @ {px} via {broker}")
    line = {
        "txn_code": "SECU/SETT/DVP",
        "ref": ref,
        "narrative": lambda r, cp: f"DVP {'RECEIVE' if side == 'BUY' else 'DELIVER'} {isin} QTY {qty:,} "
                                   f"{('REF ' + r) if r else ''} CPTY {cp}".replace("  ", " ").strip(),
        "variants": variants,
    }
    return e, line


def dividend(fund, d: date) -> tuple[Entry, dict]:
    isin, issuer = R.choice(SECURITIES)
    gross = money(R.uniform(1500, 60000))
    e = Entry("", fund[0], account_for(fund), fund[3], gross, d, "dividend", None, isin, issuer,
              f"Cash dividend {issuer} ({isin})")
    line = {"txn_code": "CAEV/DIVD", "ref": None,
            "narrative": lambda r, cp: f"CASH DIV {isin} {issuer.upper()} GROSS {fmt(gross)}",
            "variants": [issuer.upper()]}
    return e, line


def capital_flow(fund, d: date) -> tuple[Entry, dict]:
    kind = R.choice(["subscription", "subscription", "redemption"])
    inv, variants = R.choice(INVESTORS)
    amt = money(R.choice([1, 2, 2.5, 5, 10, 15, 25]) * 100000 + R.choice([0, 0, 0, R.uniform(-5000, 5000)]))
    amt = amt if kind == "subscription" else -amt
    ref = f"{'SUB' if kind == 'subscription' else 'RED'}-{R.randrange(10000, 99999)}"
    e = Entry("", fund[0], account_for(fund), fund[3], amt, d, kind, ref, None, inv,
              f"{kind.title()} — {inv}")
    line = {"txn_code": "PMNT/RCDT" if amt > 0 else "PMNT/ICDT", "ref": ref,
            "narrative": lambda r, cp: (f"{'INCOMING WIRE ORDERING CUST' if amt > 0 else 'OUTGOING WIRE BENE'} {cp} "
                                        f"{('/REF/' + r) if r else ''}").strip(),
            "variants": variants}
    return e, line


def mgmt_fee(fund, d: date) -> tuple[Entry, dict]:
    amt = -money(R.uniform(8000, 45000))
    ref = f"MGF-{fund[0]}-NOV26"
    e = Entry("", fund[0], account_for(fund), fund[3], amt, d, "management_fee", ref, None,
              "Larchmont Asset Management", "Management fee November 2026")
    line = {"txn_code": "PMNT/ICDT", "ref": ref,
            "narrative": lambda r, cp: f"OUTGOING WIRE BENE LARCHMONT ASSET MGMT {('/REF/' + r) if r else ''}".strip(),
            "variants": ["LARCHMONT ASSET MGMT"]}
    return e, line


BUILDERS = [(trade, 0.68), (dividend, 0.16), (capital_flow, 0.12), (mgmt_fee, 0.04)]


def pick_builder():
    x, acc = R.random(), 0.0
    for b, w in BUILDERS:
        acc += w
        if x <= acc:
            return b
    return BUILDERS[0][0]


# ── Break catalog ────────────────────────────────────────────────────────────
# Share of generated movements that get each treatment. Everything not listed
# is "clean". Tuned so plain SQL clears most of the month, by design.
BREAKS = [
    ("ref_dropped", 0.050),        # custodian omits our reference; amount+date still exact
    ("ref_garbled", 0.050),        # reference truncated / transposed; amount+date exact
    ("value_date_shift", 0.035),   # settled 1-2 business days late
    ("fx_rounding", 0.015),        # off by < 1.00 on a non-USD account
    ("fee_netted", 0.025),         # custodian/broker fee netted from the cash
    # tax_withheld: 25% of dividends are paid net of withholding tax (see pick_break)
    ("partial_settlement", 0.015), # one entry, two statement lines
    ("ledger_only", 0.010),        # failed to settle: no statement line at all
    ("messy", 0.020),              # no ref + name variant + date shift + small diff
]


def pick_break(builder) -> str:
    if builder is dividend and R.random() < 0.25:
        return "tax_withheld"  # the most common dividend break in real life
    x, acc = R.random(), 0.0
    for b, w in BREAKS:
        acc += w
        if x <= acc:
            if b == "tax_withheld" and builder is not dividend:
                return "clean"
            if b == "fx_rounding" and builder is mgmt_fee:
                return "clean"
            return b
    return "clean"


def emit(s: Store, e: Entry, spec: dict, brk: str) -> None:
    e.entry_id = s.eid()
    s.entries.append(e)
    cust = e.account_id.split("-")[0] + "-" + e.account_id.split("-")[1]
    variants = spec["variants"]
    cp = variants[0] if R.random() < 0.6 else R.choice(variants)

    def line(amount: float, vd: date, ref: str | None, cpty: str, narr_extra: str = "") -> Line:
        ln = Line(s.lid(), cust, e.account_id, e.currency, money(amount), vd, vd, spec["txn_code"],
                  ref if (ref and R.random() < 0.5) else None,  # E2E field is populated half the time
                  (spec["narrative"](ref, cpty) + narr_extra).strip())
        s.lines.append(ln)
        return ln

    ref = spec["ref"]
    if brk == "clean":
        ln = line(e.amount, e.value_date, ref, cp)
        s.link([ln.line_id], [e.entry_id], "clean", "")
    elif brk == "ref_dropped":
        ln = line(e.amount, e.value_date, None, cp)
        s.link([ln.line_id], [e.entry_id], brk, "reference missing on statement")
    elif brk == "ref_garbled":
        g = garble(ref) if ref else None
        ln = line(e.amount, e.value_date, g, cp)
        s.link([ln.line_id], [e.entry_id], brk, f"reference printed as {g}")
    elif brk == "value_date_shift":
        n = R.choice([1, 1, 2])
        ln = line(e.amount, next_biz(e.value_date, n), ref, cp)
        s.link([ln.line_id], [e.entry_id], brk, f"settled {n} business day(s) late")
    elif brk == "fx_rounding":
        diff = R.choice([-1, 1]) * round(R.uniform(0.01, 0.99), 2)
        ln = line(e.amount + diff, e.value_date, ref, cp)
        s.link([ln.line_id], [e.entry_id], brk, f"rounding difference {diff:+.2f}")
    elif brk == "fee_netted":
        fee = R.choice([15, 25, 35, 40, 45, 50, 75])
        ln = line(e.amount - fee, e.value_date, ref, cp, f" LESS CHGS {fee}.00")
        s.link([ln.line_id], [e.entry_id], brk, f"{fee}.00 charges netted")
    elif brk == "tax_withheld":
        rate = R.choice([0.15, 0.25, 0.30])
        net = money(e.amount * (1 - rate))
        ln = line(net, e.value_date, ref, cp, f" WHT {int(rate * 100)}PCT NET {fmt(net)}")
        s.link([ln.line_id], [e.entry_id], brk, f"paid net of {int(rate * 100)}% withholding tax")
    elif brk == "partial_settlement":
        part = money(e.amount * R.choice([0.4, 0.5, 0.6, 0.75]))
        l1 = line(part, e.value_date, ref, cp, " PARTIAL")
        l2 = line(e.amount - part, next_biz(e.value_date, R.choice([1, 2])), ref, cp, " PARTIAL")
        s.link([l1.line_id, l2.line_id], [e.entry_id], brk, "settled in two parts")
    elif brk == "ledger_only":
        s.link([], [e.entry_id], brk, "failed to settle; no cash moved")
    elif brk == "messy":
        diff = -R.choice([15, 25, 35, 0.37, 1.12])
        ln = line(e.amount + diff, next_biz(e.value_date, 1), None, R.choice(variants))
        s.link([ln.line_id], [e.entry_id], brk, f"no reference, name variant, 1 day late, {diff:+.2f}")


def add_traps(s: Store) -> None:
    """Things a careless matcher gets wrong."""
    # 1) Near-duplicate trades: same account, same day, same amount, different refs.
    #    Statement drops both refs, so amount+date alone can't tell them apart.
    for _ in range(8):
        fund = R.choice(FUNDS)
        d = R.choice(DAYS[:-3])
        e1, spec = trade(fund, d)
        e2, spec2 = trade(fund, d)
        e2.amount = e1.amount
        e2.description = e2.description.split(" @ ")[0] + " @ (block allocation)" + " via " + e2.counterparty
        for e, sp in ((e1, spec), (e2, spec2)):
            sp["ref"] = None if R.random() < 0.7 else sp["ref"]
            emit(s, e, sp, "clean")
            s.key[-1]["break_type"] = "near_duplicate"
            s.key[-1]["note"] = "same account/date/amount as another trade"

    # 2) Batched dividends: one statement line pays several dividends at once.
    for _ in range(10):
        fund = R.choice(FUNDS)
        d = R.choice(DAYS)
        es = []
        for _ in range(R.choice([2, 3, 4])):
            e, _ = dividend(fund, d)
            e.entry_id = s.eid()
            s.entries.append(e)
            es.append(e)
        total = money(sum(e.amount for e in es))
        cust = fund[2]
        ln = Line(s.lid(), cust, account_for(fund), fund[3], total, d, d, "CAEV/DIVD", None,
                  f"CASH DIV MULTIPLE ISSUES BATCH {len(es)} ITEMS TOTAL {fmt(total)}")
        s.lines.append(ln)
        s.link([ln.line_id], [e.entry_id for e in es], "batched", f"{len(es)} dividends paid in one line")

    # 3) Statement-only items: real cash the books never expected.
    for fund in FUNDS:
        cust = fund[2]
        fee = -money(R.uniform(600, 4200))
        ln = Line(s.lid(), cust, account_for(fund), fund[3], fee, DAYS[-1], DAYS[-1], "ACMT/CHRG", None,
                  f"CUSTODY FEE NOV 2026 SAFEKEEPING + TXN CHGS")
        s.lines.append(ln)
        s.link([ln.line_id], [], "statement_only", "custody fee not booked internally")
        if R.random() < 0.6:
            intr = money(R.uniform(40, 900)) * (1 if R.random() < 0.8 else -1)
            ln = Line(s.lid(), cust, account_for(fund), fund[3], intr, DAYS[-1], DAYS[-1], "ACMT/INTR", None,
                      f"{'CREDIT' if intr > 0 else 'DEBIT'} INTEREST NOV 2026")
            s.lines.append(ln)
            s.link([ln.line_id], [], "statement_only", "cash interest not booked internally")


def generate(n_movements: int = 2600) -> Store:
    s = Store()
    for _ in range(n_movements):
        fund = R.choice(FUNDS)
        d = R.choice(DAYS[:-2])
        b = pick_builder()
        e, spec = b(fund, d)
        emit(s, e, spec, pick_break(b))
    add_traps(s)
    # Statements arrive in custodian order, not ours.
    R.shuffle(s.lines)
    return s


def write(s: Store) -> None:
    DATA.mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute("""CREATE TABLE ledger_entries (entry_id VARCHAR, fund_id VARCHAR, account_id VARCHAR,
        currency VARCHAR, amount DECIMAL(18,2), value_date DATE, entry_type VARCHAR, trade_ref VARCHAR,
        isin VARCHAR, counterparty VARCHAR, description VARCHAR)""")
    con.executemany("INSERT INTO ledger_entries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [tuple(e.__dict__.values()) for e in s.entries])
    con.execute("""CREATE TABLE statement_lines (line_id VARCHAR, custodian_id VARCHAR, account_id VARCHAR,
        currency VARCHAR, amount DECIMAL(18,2), value_date DATE, booking_date DATE, txn_code VARCHAR,
        end_to_end_ref VARCHAR, narrative VARCHAR)""")
    con.executemany("INSERT INTO statement_lines VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [tuple(l.__dict__.values()) for l in s.lines])
    con.execute("CREATE TABLE answer_key (group_id VARCHAR, line_ids VARCHAR, entry_ids VARCHAR, "
                "break_type VARCHAR, note VARCHAR)")
    con.executemany("INSERT INTO answer_key VALUES (?,?,?,?,?)", [tuple(k.values()) for k in s.key])
    con.execute("CREATE TABLE ref_funds (fund_id VARCHAR, fund_name VARCHAR, custodian_id VARCHAR, currency VARCHAR)")
    con.executemany("INSERT INTO ref_funds VALUES (?,?,?,?)", FUNDS)
    for t in ("ledger_entries", "statement_lines", "answer_key", "ref_funds"):
        con.execute(f"COPY {t} TO '{DATA / (t + '.parquet')}' (FORMAT parquet)")
    print(con.execute("""SELECT 'ledger_entries' t, count(*) n FROM ledger_entries
                         UNION ALL SELECT 'statement_lines', count(*) FROM statement_lines
                         UNION ALL SELECT 'answer_key groups', count(*) FROM answer_key""").fetchall())
    print(con.execute("SELECT break_type, count(*) n FROM answer_key GROUP BY 1 ORDER BY 2 DESC").fetchall())


if __name__ == "__main__":
    write(generate())
