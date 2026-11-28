"""Synthetic data generator: mock ERP + supplier invoice PDFs + ground-truth sidecars.

Usage (from the repo root):

    uv run --project api python scripts/generate_data.py --seed 42 --out data/golden

Everything is seeded, so the same seed produces the same ERP data, the same truth
files and the same PDF text. PDFs are byte-identical too as long as the local private
e-invoice test key (``data/keys/test_einvoice_private.pem``, git-ignored) is reused.

Ground truth is computed by this script's own small rule table, independently of the
application code, so the evaluation is not circular.
"""

from __future__ import annotations

import argparse
import io
import json
import random
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]

CENT = Decimal("0.01")
CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
BUYER_NAME = "Sahyadri Auto Components Pvt Ltd"
BUYER_STATE = "27"
STATES = {
    "27": "Maharashtra",
    "29": "Karnataka",
    "33": "Tamil Nadu",
    "24": "Gujarat",
    "06": "Haryana",
    "09": "Uttar Pradesh",
    "07": "Delhi",
    "19": "West Bengal",
}
VENDOR_STATES = (
    ["27"] * 6
    + ["29"] * 4
    + ["33"] * 4
    + ["24"] * 3
    + ["06"] * 3
    + ["09"] * 2
    + ["07"] * 2
    + ["19"]
)
BANKS = [
    ("HDFC Bank", "HDFC"),
    ("ICICI Bank", "ICIC"),
    ("State Bank of India", "SBIN"),
    ("Axis Bank", "UTIB"),
    ("Kotak Mahindra Bank", "KKBK"),
    ("Bank of Baroda", "BARB"),
]

# item_code, description, hsn, uom, base price, gst rate, category
CATALOGUE: list[tuple[str, str, str, str, str, int, str]] = [
    (
        "BLT-0840",
        "Hex Bolt M8x40 Zinc Plated",
        "73181500",
        "NOS",
        "6.50",
        18,
        "fasteners",
    ),
    ("BLT-1050", "Hex Bolt M10x50 HT 8.8", "73181500", "NOS", "11.20", 18, "fasteners"),
    ("NUT-0800", "Hex Nut M8 Grade 8", "73181600", "NOS", "1.80", 18, "fasteners"),
    ("WSH-0800", "Plain Washer M8", "73182200", "NOS", "0.90", 18, "fasteners"),
    (
        "SCR-0516",
        "Socket Head Cap Screw M5x16",
        "73181500",
        "NOS",
        "3.40",
        18,
        "fasteners",
    ),
    ("STD-1260", "Wheel Stud M12x60", "73181900", "NOS", "24.00", 18, "fasteners"),
    ("BRG-6205", "Ball Bearing 6205 2RS", "84821011", "NOS", "145.00", 18, "bearings"),
    ("BRG-6304", "Ball Bearing 6304 ZZ", "84821011", "NOS", "165.00", 18, "bearings"),
    (
        "BRG-3020",
        "Taper Roller Bearing 30206",
        "84822011",
        "NOS",
        "410.00",
        18,
        "bearings",
    ),
    (
        "BRG-NU20",
        "Cylindrical Roller Bearing NU206",
        "84825000",
        "NOS",
        "520.00",
        18,
        "bearings",
    ),
    ("BSH-2530", "Bronze Bush 25x30x20", "84833000", "NOS", "85.00", 18, "bearings"),
    (
        "GSK-CH01",
        "Cylinder Head Gasket 4 Cyl",
        "84841010",
        "NOS",
        "780.00",
        18,
        "seals",
    ),
    ("GSK-EX02", "Exhaust Manifold Gasket", "84841090", "NOS", "210.00", 18, "seals"),
    ("ORS-0320", "Nitrile O Ring 32x2", "40169320", "NOS", "4.50", 18, "seals"),
    ("OSL-4562", "Oil Seal 45x62x8", "84842000", "NOS", "38.00", 18, "seals"),
    ("RBH-1225", "Rubber Radiator Hose 25mm", "40093100", "MTR", "140.00", 18, "seals"),
    ("BPD-F110", "Front Brake Pad Set", "87083000", "SET", "640.00", 28, "brakes"),
    ("BPD-R210", "Rear Brake Shoe Set", "87083000", "SET", "520.00", 28, "brakes"),
    ("BDS-2800", "Brake Disc Rotor 280mm", "87083000", "NOS", "1450.00", 28, "brakes"),
    (
        "BHS-0450",
        "Brake Hose Assembly 450mm",
        "87083000",
        "NOS",
        "310.00",
        28,
        "brakes",
    ),
    (
        "WHN-MN01",
        "Main Wiring Harness LHD",
        "85443000",
        "NOS",
        "2850.00",
        18,
        "electrical",
    ),
    (
        "WHN-TL02",
        "Tail Lamp Wiring Harness",
        "85443000",
        "NOS",
        "640.00",
        18,
        "electrical",
    ),
    (
        "CBL-2510",
        "PVC Insulated Cable 2.5 sq mm",
        "85444999",
        "MTR",
        "18.50",
        18,
        "electrical",
    ),
    (
        "RLY-1240",
        "Automotive Relay 12V 40A",
        "85364900",
        "NOS",
        "95.00",
        18,
        "electrical",
    ),
    ("FUS-1015", "Blade Fuse 15A", "85361010", "NOS", "4.20", 18, "electrical"),
    ("CST-HB01", "Grey Iron Hub Casting", "73251000", "NOS", "380.00", 18, "castings"),
    (
        "CST-BR02",
        "SG Iron Bracket Casting",
        "73259910",
        "NOS",
        "260.00",
        18,
        "castings",
    ),
    (
        "CST-AL03",
        "Aluminium Gearbox Housing",
        "76169990",
        "NOS",
        "1850.00",
        18,
        "castings",
    ),
    (
        "CST-FW04",
        "Flywheel Casting Machined",
        "73259999",
        "NOS",
        "2100.00",
        18,
        "castings",
    ),
    ("LUB-EP90", "Gear Oil EP90", "27101980", "LTR", "210.00", 18, "consumables"),
    ("CTW-0001", "Cotton Waste White", "52029900", "KG", "65.00", 5, "consumables"),
    (
        "GLV-NT01",
        "Nitrile Coated Safety Gloves",
        "61161000",
        "SET",
        "48.00",
        12,
        "consumables",
    ),
    (
        "CRT-5PLY",
        "Five Ply Corrugated Carton",
        "48191010",
        "NOS",
        "32.00",
        12,
        "consumables",
    ),
    (
        "STL-CR12",
        "CRCA Steel Sheet 1.2mm",
        "72091710",
        "KG",
        "72.00",
        18,
        "consumables",
    ),
]
CATEGORIES = sorted({c[6] for c in CATALOGUE})
CATEGORY_WORDS = {
    "fasteners": "Fasteners",
    "bearings": "Bearings",
    "seals": "Seals and Gaskets",
    "brakes": "Brake Systems",
    "electrical": "Auto Electricals",
    "castings": "Castings",
    "consumables": "Industrial Supplies",
}
SURNAMES = [
    "Kulkarni",
    "Patil",
    "Deshmukh",
    "Iyer",
    "Reddy",
    "Shah",
    "Mehta",
    "Gupta",
    "Agarwal",
    "Nair",
    "Bose",
    "Chatterjee",
    "Singh",
    "Joshi",
    "Rao",
    "Menon",
    "Jain",
    "Bhatia",
    "Malhotra",
    "Pillai",
    "Kapoor",
    "Sinha",
    "Naidu",
    "Thakur",
    "Saxena",
]
SUFFIXES = [
    "Pvt Ltd",
    "Industries",
    "Engineering Works",
    "Enterprises",
    "Components LLP",
]
UOM_QTY = {
    "NOS": (100, 2000),
    "SET": (20, 300),
    "MTR": (100, 1500),
    "KG": (100, 2000),
    "LTR": (50, 600),
}

# Scenario mix from SPEC §16.2: (scenario, count)
SCENARIOS: list[tuple[str, int]] = [
    ("clean", 35),
    ("price_within_tolerance", 8),
    ("price_above_tolerance", 6),
    ("qty_over_billed", 6),
    ("partial_delivery", 6),
    ("rejected_goods_billed", 4),
    ("tax_rate_mismatch", 5),
    ("tax_split_error", 5),
    ("arithmetic_error", 4),
    ("duplicate_invoice", 5),
    ("bank_detail_change", 4),
    ("vendor_gstin_mismatch", 3),
    ("missing_po", 3),
    ("missing_po_reference", 4),
    ("amount_above_cap", 2),
]
CRITICAL = {
    "DUPLICATE_INVOICE",
    "BANK_DETAIL_CHANGE",
    "VENDOR_MISMATCH",
    "MISSING_PO",
    "EXTRACTION_UNCERTAIN",
    "AMOUNT_ABOVE_CAP",
}
REJECT = {"DUPLICATE_INVOICE", "MISSING_PO"}


# ----------------------------------------------------------------------------- helpers


def q2(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def inr(v: Decimal) -> str:
    """Indian digit grouping."""
    v = q2(v)
    sign = "-" if v < 0 else ""
    integer, frac = f"{abs(v):.2f}".split(".")
    if len(integer) > 3:
        head, tail = integer[:-3], integer[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        integer = ",".join([*parts, tail])
    return f"{sign}{integer}.{frac}"


def gstin_check(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        p = CHARSET.index(ch) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return CHARSET[(36 - total % 36) % 36]


def make_gstin(rng: random.Random, state: str, entity: str = "C") -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    pan = (
        "".join(rng.choice(letters) for _ in range(3))
        + entity
        + rng.choice(letters)
        + f"{rng.randint(0, 9999):04d}"
        + rng.choice(letters)
    )
    first14 = f"{state}{pan}1Z"
    return first14 + gstin_check(first14)


def fmt_date(d: date, layout: str) -> str:
    return {
        "A": d.strftime("%d/%m/%Y"),
        "B": d.strftime("%d-%m-%Y"),
        "C": d.isoformat(),
        "D": d.strftime("%d-%b-%Y"),
    }[layout]


# ----------------------------------------------------------------------------- model


@dataclass
class Vendor:
    id: str
    code: str
    legal_name: str
    gstin: str
    state_code: str
    pan: str
    bank_name: str
    bank_account_number: str
    bank_ifsc: str
    payment_terms_days: int
    category: str
    inv_prefix: str
    contact_name: str
    contact_phone: str
    contact_email: str
    address: str
    is_active: bool = True


@dataclass
class PoLine:
    line_no: int
    item_code: str
    description: str
    hsn_code: str
    uom: str
    qty_ordered: Decimal
    unit_price: Decimal
    gst_rate: Decimal


@dataclass
class PO:
    po_number: str
    vendor_id: str
    po_date: date
    lines: list[PoLine]
    status: str = "open"
    buyer_gstin: str = ""
    ship_to_state_code: str = BUYER_STATE


@dataclass
class GrnLine:
    po_line_no: int
    item_code: str
    qty_received: Decimal
    qty_accepted: Decimal
    qty_rejected: Decimal
    rejection_reason: str | None = None


@dataclass
class GRN:
    grn_number: str
    po_number: str
    received_date: date
    warehouse: str
    lines: list[GrnLine]


@dataclass
class InvLine:
    line_no: int
    item_code: str | None
    description: str
    hsn_code: str
    qty: Decimal
    uom: str
    unit_price: Decimal
    gst_rate: Decimal
    taxable_value: Decimal = Decimal("0")
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    igst: Decimal = Decimal("0")
    line_total: Decimal = Decimal("0")


@dataclass
class Invoice:
    invoice_number: str
    invoice_date: date
    supplier_gstin: str
    vendor: Vendor
    po_reference: str | None
    place_of_supply: str
    lines: list[InvLine]
    bank_account_number: str | None
    bank_ifsc: str | None
    layout: str
    with_item_codes: bool
    has_qr: bool
    irn: str | None = None
    subtotal: Decimal = Decimal("0")
    cgst_total: Decimal = Decimal("0")
    sgst_total: Decimal = Decimal("0")
    igst_total: Decimal = Decimal("0")
    round_off: Decimal = Decimal("0")
    grand_total: Decimal = Decimal("0")
    use_intra_split: bool | None = None  # None → correct split for the supply
    expected: list[tuple[str, str]] = field(default_factory=list)  # (code, severity)


# ----------------------------------------------------------------------------- invoice math


def compute(
    inv: Invoice,
    *,
    taxable_bump: dict[int, Decimal] | None = None,
    grand_bump: Decimal = Decimal("0"),
) -> None:
    """Fill amounts with correct GST math, optionally injecting supplier arithmetic errors."""
    intra = inv.supplier_gstin[:2] == inv.place_of_supply
    if inv.use_intra_split is not None:
        intra = inv.use_intra_split
    bump = taxable_bump or {}
    for ln in inv.lines:
        ln.taxable_value = q2(ln.qty * ln.unit_price) + bump.get(ln.line_no, Decimal("0"))
        if intra:
            half = q2(ln.taxable_value * (ln.gst_rate / 2) / 100)
            ln.cgst, ln.sgst, ln.igst = half, half, Decimal("0")
        else:
            ln.cgst, ln.sgst = Decimal("0"), Decimal("0")
            ln.igst = q2(ln.taxable_value * ln.gst_rate / 100)
        ln.line_total = ln.taxable_value + ln.cgst + ln.sgst + ln.igst
    inv.subtotal = sum((ln.taxable_value for ln in inv.lines), Decimal("0"))
    inv.cgst_total = sum((ln.cgst for ln in inv.lines), Decimal("0"))
    inv.sgst_total = sum((ln.sgst for ln in inv.lines), Decimal("0"))
    inv.igst_total = sum((ln.igst for ln in inv.lines), Decimal("0"))
    exact = inv.subtotal + inv.cgst_total + inv.sgst_total + inv.igst_total
    rounded = exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    inv.round_off = rounded - exact
    inv.grand_total = q2(rounded + grand_bump)
    inv.round_off = q2(inv.round_off)


# ----------------------------------------------------------------------------- generator


class Generator:
    def __init__(self, seed: int) -> None:
        from faker import Faker

        self.rng = random.Random(seed)
        self.fake = Faker("en_IN")
        self.fake.seed_instance(seed)
        self.vendors: list[Vendor] = []
        self.pos: list[PO] = []
        self.grns: list[GRN] = []
        self.ledger: list[dict[str, Any]] = []
        self.invoices: list[tuple[str, Invoice]] = []
        self.buyer_gstin = make_gstin(self.rng, BUYER_STATE)
        self._po_seq = 1000
        self._grn_seq = 5000
        self._inv_seq: dict[str, int] = {}

    # ---- master data
    def make_vendors(self) -> None:
        used: set[str] = set()
        for i, state in enumerate(VENDOR_STATES):
            category = CATEGORIES[i % len(CATEGORIES)]
            surname = SURNAMES[i]
            name = f"{surname} {CATEGORY_WORDS[category]} {self.rng.choice(SUFFIXES)}"
            gstin = make_gstin(self.rng, state)
            while gstin in used:
                gstin = make_gstin(self.rng, state)
            used.add(gstin)
            bank_name, bank_code = self.rng.choice(BANKS)
            ifsc = f"{bank_code}0{self.rng.randint(0, 999999):06d}"
            acct = str(self.rng.randint(10**10, 10**15 - 1))
            contact = self.fake.name()
            domain = surname.lower() + CATEGORY_WORDS[category].split()[0].lower() + ".in"
            self.vendors.append(
                Vendor(
                    id=f"00000000-0000-4000-8000-{i + 1:012d}",
                    code=f"V-{1001 + i}",
                    legal_name=name,
                    gstin=gstin,
                    state_code=state,
                    pan=gstin[2:12],
                    bank_name=bank_name,
                    bank_account_number=acct,
                    bank_ifsc=ifsc,
                    payment_terms_days=self.rng.choice([30, 45, 60]),
                    category=category,
                    inv_prefix="".join(w[0] for w in name.split()[:2]).upper(),
                    contact_name=contact,
                    contact_phone=f"+91 {self.rng.randint(6, 9)}"
                    f"{self.rng.randint(0, 999999999):09d}",
                    contact_email=f"accounts@{domain}",
                    address=f"Plot {self.rng.randint(1, 250)}, MIDC Industrial Area, "
                    f"{STATES[state]}",
                )
            )

    def items_for(self, vendor: Vendor) -> list[tuple[str, str, str, str, str, int, str]]:
        return [c for c in CATALOGUE if c[6] == vendor.category]

    def new_po(
        self,
        vendor: Vendor,
        n_lines: int,
        po_date: date,
        *,
        items: list[tuple[str, str, str, str, str, int, str]] | None = None,
        qty_scale: int = 1,
    ) -> PO:
        self._po_seq += 1
        pool = items or self.items_for(vendor)
        chosen = self.rng.sample(pool, min(n_lines, len(pool)))
        lines = []
        for idx, (code, desc, hsn, uom, base, rate, _) in enumerate(chosen, start=1):
            lo, hi = UOM_QTY[uom]
            qty = Decimal(self.rng.randrange(lo, hi, 10) * qty_scale)
            jitter = Decimal(self.rng.randint(-6, 6)) / Decimal("100")
            price = q2(Decimal(base) * (1 + jitter))
            lines.append(PoLine(idx, code, desc, hsn, uom, qty, price, Decimal(rate)))
        po = PO(
            f"PO-2026-{self._po_seq}",
            vendor.id,
            po_date,
            lines,
            buyer_gstin=self.buyer_gstin,
        )
        self.pos.append(po)
        return po

    def new_grn(
        self,
        po: PO,
        when: date,
        accepted_fraction: Decimal = Decimal("1"),
        rejected: dict[int, Decimal] | None = None,
    ) -> GRN:
        self._grn_seq += 1
        rej = rejected or {}
        lines = []
        for pl in po.lines:
            received = (pl.qty_ordered * accepted_fraction).quantize(Decimal("1"))
            r = rej.get(pl.line_no, Decimal("0"))
            lines.append(
                GrnLine(
                    pl.line_no,
                    pl.item_code,
                    received,
                    received - r,
                    r,
                    "damaged in transit" if r else None,
                )
            )
        grn = GRN(
            f"GRN-2026-{self._grn_seq}",
            po.po_number,
            when,
            self.rng.choice(["Pune-WH1", "Pune-WH2", "Chakan-Stores"]),
            lines,
        )
        self.grns.append(grn)
        if accepted_fraction < 1 or rej:
            po.status = "partially_received"
        return grn

    def next_invoice_number(self, vendor: Vendor, seq: int | None = None) -> str:
        n = seq if seq is not None else self._inv_seq.get(vendor.id, 300) + 1
        if seq is None:
            self._inv_seq[vendor.id] = n
        style = int(vendor.code[2:]) % 3
        if style == 0:
            return f"{vendor.inv_prefix}/26-27/{n:04d}"
        if style == 1:
            return f"INV-2026-{n:05d}"
        return f"{vendor.inv_prefix}{n:04d}"

    def invoice_from_po(
        self,
        vendor: Vendor,
        po: PO | None,
        inv_date: date,
        layout: str,
        *,
        lines: list[InvLine] | None = None,
        with_ref: bool = True,
        has_qr: bool | None = None,
    ) -> Invoice:
        with_codes = layout in ("A", "C")
        if lines is None:
            assert po is not None
            lines = [
                InvLine(
                    pl.line_no,
                    pl.item_code if with_codes else None,
                    self.vendor_description(pl.description),
                    pl.hsn_code,
                    pl.qty_ordered,
                    pl.uom,
                    pl.unit_price,
                    pl.gst_rate,
                )
                for pl in po.lines
            ]
        qr = has_qr if has_qr is not None else self.rng.random() < 0.6
        inv = Invoice(
            invoice_number=self.next_invoice_number(vendor),
            invoice_date=inv_date,
            supplier_gstin=vendor.gstin,
            vendor=vendor,
            po_reference=po.po_number if (po is not None and with_ref) else None,
            place_of_supply=BUYER_STATE,
            lines=lines,
            bank_account_number=vendor.bank_account_number if layout != "D" else None,
            bank_ifsc=vendor.bank_ifsc if layout != "D" else None,
            layout=layout,
            with_item_codes=with_codes,
            has_qr=qr,
        )
        if qr:
            inv.irn = "".join(self.rng.choice("0123456789abcdef") for _ in range(64))
        return inv

    def vendor_description(self, desc: str) -> str:
        """Suppliers often append words to the PO description; the token set stays a superset."""
        roll = self.rng.random()
        if roll < 0.15:
            return desc + " " + self.rng.choice(["OEM", "Grade A", "Std Pack", "Premium"])
        if roll < 0.25:
            return desc.upper()
        return desc

    # ---- history (posted before the golden set; used by the duplicate scenarios)
    def make_history(self, count: int = 12) -> list[tuple[Vendor, PO, Invoice]]:
        out = []
        for i in range(count):
            vendor = self.vendors[(i * 7) % len(self.vendors)]
            po_date = date(2026, 7, 1) + timedelta(days=self.rng.randint(0, 40))
            po = self.new_po(vendor, self.rng.randint(1, 3), po_date)
            self._cap_po_value(po)
            self.new_grn(po, po_date + timedelta(days=self.rng.randint(5, 15)))
            po.status = "closed"
            inv_date = date(2026, 10, 20) + timedelta(days=self.rng.randint(0, 15))
            seq = 100 + i
            inv = self.invoice_from_po(vendor, po, inv_date, "A", has_qr=False)
            inv.invoice_number = self.next_invoice_number(vendor, seq)
            compute(inv)
            self.ledger.append(
                {
                    "id": f"10000000-0000-4000-8000-{i + 1:012d}",
                    "vendor_id": vendor.id,
                    "invoice_number": inv.invoice_number,
                    "invoice_date": inv_date.isoformat(),
                    "amount": money(inv.grand_total),
                    "idempotency_key": f"{vendor.id}|{inv.invoice_number}|{inv_date.isoformat()}",
                    "case_id": None,
                    "posted_by": "legacy-import",
                    "allocations": [
                        {
                            "po_number": po.po_number,
                            "po_line_no": pl.line_no,
                            "qty": str(pl.qty_ordered),
                        }
                        for pl in po.lines
                    ],
                }
            )
            out.append((vendor, po, inv))
        return out

    # ---- scenarios
    def build(self) -> None:
        self.make_vendors()
        history = self.make_history()
        layouts = "ABCD"
        counter = 0
        deferred_noref: list[int] = []
        plan: list[str] = []
        for scenario, count in SCENARIOS:
            plan.extend([scenario] * count)
        intra_vendors = [v for v in self.vendors if v.state_code == BUYER_STATE]
        inter_vendors = [v for v in self.vendors if v.state_code != BUYER_STATE]
        dup_idx = 0

        for i, scenario in enumerate(plan):
            counter += 1
            layout = layouts[i % 4]
            vendor = self.vendors[(i * 11) % len(self.vendors)]
            po_date = date(2026, 8, 1) + timedelta(days=self.rng.randint(0, 50))
            grn_date = po_date + timedelta(days=self.rng.randint(5, 20))
            inv_date = date(2026, 11, 1) + timedelta(days=self.rng.randint(0, 25))

            if scenario == "missing_po_reference":
                deferred_noref.append(i)
                self.invoices.append((scenario, None))  # type: ignore[arg-type]
                continue
            if scenario in ("bank_detail_change",) and layout == "D":
                layout = "A"
            if scenario == "tax_split_error":
                vendor = (inter_vendors if i % 5 < 3 else intra_vendors)[i % 4]

            inv: Invoice
            if scenario == "duplicate_invoice":
                hv, hpo, hinv = history[dup_idx]
                dup_idx += 1
                vendor = hv
                inv = self.invoice_from_po(vendor, hpo, hinv.invoice_date, layout)
                if dup_idx <= 3:
                    # same number, different formatting
                    n = int(
                        "".join(ch for ch in hinv.invoice_number.split("/")[-1] if ch.isdigit())[
                            -3:
                        ]
                    )
                    inv.invoice_number = self._reformat(hinv.invoice_number, n)
                    inv.invoice_date = hinv.invoice_date + timedelta(days=self.rng.randint(0, 30))
                else:
                    inv.invoice_date = hinv.invoice_date + timedelta(days=self.rng.randint(1, 6))
                for ln, hln in zip(inv.lines, hinv.lines, strict=True):
                    ln.unit_price, ln.qty = hln.unit_price, hln.qty
                compute(inv)
                inv.expected = [
                    ("DUPLICATE_INVOICE", "critical"),
                    ("QTY_OVER_BILLED", "major"),
                ]
                self.invoices.append((scenario, inv))
                continue

            if scenario == "missing_po":
                other = [c for c in CATALOGUE if c[6] != vendor.category and c[6] != "consumables"]
                picks = self.rng.sample(other, 2)
                lines = []
                for n, (code, desc, hsn, uom, base, rate, _) in enumerate(picks, start=1):
                    lo, hi = UOM_QTY[uom]
                    qty = Decimal(self.rng.randrange(lo, hi, 10))
                    while qty * Decimal(base) > 200000 and qty > 10:
                        qty = (qty / 2).quantize(Decimal("1"))
                    lines.append(
                        InvLine(
                            n,
                            code if layout in ("A", "C") else None,
                            desc,
                            hsn,
                            qty,
                            uom,
                            Decimal(base),
                            Decimal(rate),
                        )
                    )
                inv = self.invoice_from_po(vendor, None, inv_date, layout, lines=lines)
                if i % 3 != 2:
                    inv.po_reference = f"PO-2026-{9000 + i}"
                compute(inv)
                inv.expected = [("MISSING_PO", "critical")]
                self.invoices.append((scenario, inv))
                continue

            n_lines = 1 if scenario == "amount_above_cap" else self.rng.randint(1, 3)
            scale = 1
            if scenario == "amount_above_cap":
                vendor = next(
                    v
                    for v in self.vendors
                    if v.category in ("castings", "electrical") and v.id != vendor.id
                )
                scale = 1
            po = self.new_po(vendor, n_lines, po_date, qty_scale=scale)
            if scenario == "amount_above_cap":
                # force a high-value line
                pl = po.lines[0]
                pl.unit_price = q2(Decimal("2850.00") * Decimal("1.02"))
                pl.qty_ordered = Decimal(340 + self.rng.randint(0, 6) * 10)
            else:
                self._cap_po_value(po)

            if scenario == "partial_delivery":
                self.new_grn(po, grn_date, accepted_fraction=Decimal("0.6"))
            elif scenario == "rejected_goods_billed":
                pl = po.lines[0]
                self.new_grn(
                    po,
                    grn_date,
                    rejected={pl.line_no: (pl.qty_ordered / 10).quantize(Decimal("1"))},
                )
            else:
                self.new_grn(po, grn_date)

            inv = self.invoice_from_po(vendor, po, inv_date, layout)
            if scenario == "partial_delivery":
                for ln in inv.lines:
                    ln.qty = (ln.qty * Decimal("0.6")).quantize(Decimal("1"))
                inv.expected = [("PARTIAL_DELIVERY", "info")]
            elif scenario == "price_within_tolerance":
                ln = inv.lines[0]
                # ≤ 2% and total impact ≤ 5000
                ln.qty = min(ln.qty, Decimal("200"))
                for pl in po.lines:
                    if pl.line_no == ln.line_no:
                        pl.qty_ordered = ln.qty
                self._sync_grn(po)
                ln.unit_price = q2(ln.unit_price * Decimal("1.015"))
                if ln.unit_price == next(p.unit_price for p in po.lines if p.line_no == ln.line_no):
                    ln.unit_price += CENT
                inv.expected = [("PRICE_VARIANCE", "minor")]
            elif scenario == "price_above_tolerance":
                ln = inv.lines[0]
                ln.unit_price = q2(
                    ln.unit_price * Decimal(self.rng.choice(["1.05", "1.08", "1.12"]))
                )
                inv.expected = [("PRICE_VARIANCE", "major")]
            elif scenario == "qty_over_billed":
                ln = inv.lines[0]
                ln.qty = ln.qty + Decimal(self.rng.choice([10, 20, 50]))
                inv.expected = [("QTY_OVER_BILLED", "major")]
            elif scenario == "rejected_goods_billed":
                inv.expected = [("REJECTED_GOODS_BILLED", "major")]
            elif scenario == "tax_rate_mismatch":
                ln = inv.lines[0]
                ln.gst_rate = Decimal("28") if ln.gst_rate != 28 else Decimal("18")
                inv.expected = [("TAX_RATE_MISMATCH", "major")]
            elif scenario == "tax_split_error":
                inv.use_intra_split = vendor.state_code != BUYER_STATE
                inv.expected = [("TAX_SPLIT_ERROR", "major")]
            elif scenario == "bank_detail_change":
                inv.bank_account_number = str(self.rng.randint(10**10, 10**15 - 1))
                if self.rng.random() < 0.5:
                    _, code = self.rng.choice(BANKS)
                    inv.bank_ifsc = f"{code}0{self.rng.randint(0, 999999):06d}"
                inv.expected = [("BANK_DETAIL_CHANGE", "critical")]
            elif scenario == "vendor_gstin_mismatch":
                fake = make_gstin(self.rng, vendor.state_code)
                if i % 3 == 0:
                    bad = fake[:14] + ("0" if fake[14] != "0" else "1")
                    fake = bad
                inv.supplier_gstin = fake
                inv.expected = [("VENDOR_MISMATCH", "critical")]
            elif scenario == "amount_above_cap":
                inv.expected = [("AMOUNT_ABOVE_CAP", "critical")]

            if scenario == "arithmetic_error":
                if i % 2 == 0:
                    compute(inv, grand_bump=Decimal("1.00"))
                    inv.expected = [("ARITHMETIC_ERROR", "minor")]
                else:
                    compute(inv, taxable_bump={inv.lines[0].line_no: Decimal("100.00")})
                    inv.expected = [("ARITHMETIC_ERROR", "major")]
            else:
                compute(inv)
            self.invoices.append((scenario, inv))

        # filler POs (open, received, not yet invoiced) – demo material
        while len(self.pos) < 120 - len(deferred_noref):
            v = self.vendors[self.rng.randrange(len(self.vendors))]
            d = date(2026, 9, 1) + timedelta(days=self.rng.randint(0, 40))
            po = self.new_po(v, self.rng.randint(1, 3), d)
            self._cap_po_value(po)
            self.new_grn(po, d + timedelta(days=10))

        # missing-reference scenarios last, with prices unique among the vendor's open POs
        for idx in deferred_noref:
            layout = layouts[idx % 4]
            inv = self._no_reference_invoice(idx, layout)
            self.invoices[idx] = ("missing_po_reference", inv)

    def _no_reference_invoice(self, idx: int, layout: str) -> Invoice:
        for attempt in range(len(self.vendors)):
            vendor = self.vendors[(idx * 5 + attempt) % len(self.vendors)]
            open_lines = [
                (po, pl)
                for po in self.pos
                if po.vendor_id == vendor.id and po.status != "closed"
                for pl in po.lines
            ]
            used_codes = {pl.item_code for _, pl in open_lines}
            free = [c for c in self.items_for(vendor) if c[0] not in used_codes]
            if not free:
                continue
            d = date(2026, 9, 1) + timedelta(days=self.rng.randint(0, 30))
            po = self.new_po(vendor, 1, d, items=free)
            self._cap_po_value(po)
            self.new_grn(po, d + timedelta(days=7))
            inv = self.invoice_from_po(
                vendor,
                po,
                date(2026, 11, 10) + timedelta(days=self.rng.randint(0, 15)),
                layout,
                with_ref=False,
            )
            compute(inv)
            inv.expected = []
            return inv
        raise RuntimeError("no vendor has a free item for a no-reference invoice")

    def _cap_po_value(self, po: PO) -> None:
        """Keep ordinary invoices well under the hard cap (₹10L)."""
        while sum((pl.qty_ordered * pl.unit_price for pl in po.lines), Decimal("0")) > 600000:
            for pl in po.lines:
                pl.qty_ordered = max(Decimal("10"), (pl.qty_ordered / 2).quantize(Decimal("1")))

    def _sync_grn(self, po: PO) -> None:
        for grn in self.grns:
            if grn.po_number == po.po_number:
                for gl in grn.lines:
                    pl = next(p for p in po.lines if p.line_no == gl.po_line_no)
                    gl.qty_received = gl.qty_accepted = pl.qty_ordered

    def _reformat(self, original: str, n: int) -> str:
        if "/" in original:
            head = original.rsplit("/", 1)[0].replace("/", "-")
            return f"{head}-{n}"
        if original.startswith("INV-"):
            return f"INV/2026/{n:03d}"
        prefix = original.rstrip("0123456789")
        return f"{prefix} {n:06d}"


# ----------------------------------------------------------------------------- truth


def expected_decisions(expected: list[tuple[str, str]]) -> dict[str, dict[str, Any]]:
    """Independent re-statement of SPEC §6 / §8 used as ground truth."""
    codes = {c for c, s in expected if s != "info"}
    crit = {c for c, s in expected if s == "critical" or c in CRITICAL}
    major = {c for c, s in expected if s == "major"}
    minor = {c for c, s in expected if s == "minor"}
    out: dict[str, dict[str, Any]] = {}
    for level in ("L0", "L1", "L2", "L3"):
        if level == "L0":
            out[level] = {"outcome": "OBSERVED", "auto_execute": False}
        elif crit:
            out[level] = {
                "outcome": "REJECT_RECOMMENDED" if crit & REJECT else "HOLD_FOR_REVIEW",
                "auto_execute": False,
            }
        elif major:
            out[level] = {"outcome": "HOLD_FOR_REVIEW", "auto_execute": False}
        elif minor:
            out[level] = {"outcome": "APPROVE_WITH_NOTE", "auto_execute": level == "L3"}
        else:
            out[level] = {
                "outcome": "AUTO_APPROVE",
                "auto_execute": level in ("L2", "L3"),
            }
        out[level]["needs_human"] = level != "L0" and not out[level]["auto_execute"]
    del codes
    return out


def truth_for(scenario: str, inv: Invoice, filename: str) -> dict[str, Any]:
    return {
        "invoice_file": filename,
        "scenario": scenario,
        "layout": inv.layout,
        "has_qr": inv.has_qr,
        "vendor_id": inv.vendor.id,
        "expected_extracted": {
            "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date.isoformat(),
            "supplier_gstin": inv.supplier_gstin,
            "buyer_gstin": None,  # filled by caller
            "place_of_supply_state_code": inv.place_of_supply,
            "po_reference": inv.po_reference,
            "irn": inv.irn,
            "bank_account_number": inv.bank_account_number,
            "bank_ifsc": inv.bank_ifsc,
            "subtotal_taxable": money(inv.subtotal),
            "cgst_total": money(inv.cgst_total),
            "sgst_total": money(inv.sgst_total),
            "igst_total": money(inv.igst_total),
            "round_off": money(inv.round_off),
            "grand_total": money(inv.grand_total),
            "lines": [
                {
                    "line_no": ln.line_no,
                    "item_code": ln.item_code,
                    "description": ln.description,
                    "hsn_code": ln.hsn_code,
                    "qty": str(ln.qty),
                    "uom": ln.uom,
                    "unit_price": money(ln.unit_price),
                    "taxable_value": money(ln.taxable_value),
                    "gst_rate": str(ln.gst_rate),
                    "cgst_amount": money(ln.cgst),
                    "sgst_amount": money(ln.sgst),
                    "igst_amount": money(ln.igst),
                    "line_total": money(ln.line_total),
                }
                for ln in inv.lines
            ],
        },
        "expected_exceptions": sorted({c for c, _ in inv.expected}),
        "expected_exception_severities": {c: s for c, s in sorted(inv.expected)},
        "expected_decision": expected_decisions(inv.expected),
    }


# ----------------------------------------------------------------------------- e-invoice QR


def load_or_create_key(keys_dir: Path) -> Any:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_path = keys_dir / "test_einvoice_private.pem"
    public_path = keys_dir / "test_einvoice_public.pem"
    keys_dir.mkdir(parents=True, exist_ok=True)
    if private_path.exists():
        key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    public_path.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return key


def qr_jwt(inv: Invoice, buyer_gstin: str, key: Any) -> str:
    import jwt

    data = {
        "SellerGstin": inv.supplier_gstin,
        "BuyerGstin": buyer_gstin,
        "DocNo": inv.invoice_number,
        "DocTyp": "INV",
        "DocDt": inv.invoice_date.strftime("%d/%m/%Y"),
        "TotInvVal": money(inv.grand_total),
        "ItemCnt": len(inv.lines),
        "MainHsnCode": inv.lines[0].hsn_code,
        "Irn": inv.irn,
        "IrnDt": f"{inv.invoice_date.isoformat()} 10:15:00",
    }
    payload = {
        "data": json.dumps(data, sort_keys=True, separators=(",", ":")),
        "iss": "NIC Sandbox (synthetic test key)",
    }
    return jwt.encode(payload, key, algorithm="RS256")


# ----------------------------------------------------------------------------- PDF rendering


def render_pdf(inv: Invoice, buyer_gstin: str, key: Any | None) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    page = landscape(A4)
    c = canvas.Canvas(buf, pagesize=page, invariant=1, pageCompression=0)
    c.setTitle(f"Invoice {inv.invoice_number}")
    c.setAuthor(inv.vendor.legal_name)
    width, height = page
    v = inv.vendor
    lay = inv.layout
    y = height - 40

    def text(x: float, yy: float, s: str, size: float = 8, bold: bool = False) -> None:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x, yy, s)

    def rtext(x: float, yy: float, s: str, size: float = 7.5) -> None:
        c.setFont("Helvetica", size)
        c.drawRightString(x, yy, s)

    date_s = fmt_date(inv.invoice_date, lay)
    pos_s = f"{inv.place_of_supply}-{STATES[inv.place_of_supply]}"

    if lay == "A":
        text(40, y, v.legal_name, 13, True)
        text(40, y - 14, v.address)
        text(40, y - 26, f"GSTIN: {inv.supplier_gstin}    PAN: {v.pan}")
        text(
            40,
            y - 38,
            f"Contact: {v.contact_name}, Phone {v.contact_phone}, Email {v.contact_email}",
        )
        text(560, y, "TAX INVOICE", 14, True)
        text(560, y - 16, f"Invoice No: {inv.invoice_number}")
        text(560, y - 28, f"Invoice Date: {date_s}")
        if inv.po_reference:
            text(560, y - 40, f"PO Ref: {inv.po_reference}")
        text(40, y - 60, f"Bill To: {BUYER_NAME}", 9, True)
        text(40, y - 72, f"Buyer GSTIN: {buyer_gstin}")
        text(40, y - 84, f"Place of Supply: {pos_s}")
        if inv.irn:
            text(40, y - 96, f"IRN: {inv.irn}", 6.5)
        cols = [
            "Sl",
            "Item Code",
            "Description",
            "HSN",
            "Qty",
            "UoM",
            "Rate",
            "Taxable",
            "GST%",
            "CGST",
            "SGST",
            "IGST",
            "Amount",
        ]
        xs = [40, 60, 115, 300, 375, 382, 465, 535, 565, 620, 675, 730, 800]
    elif lay == "B":
        text(40, y, "INVOICE", 18, True)
        text(40, y - 20, f"Bill No. {inv.invoice_number}")
        text(40, y - 32, f"Dated {date_s}")
        if inv.po_reference:
            text(40, y - 44, f"Your Order No. {inv.po_reference}")
        text(420, y, v.legal_name, 12, True)
        text(420, y - 14, v.address)
        text(420, y - 26, f"Our GSTIN {inv.supplier_gstin}")
        text(420, y - 38, f"Contact Person {v.contact_name} | Mobile {v.contact_phone}")
        text(40, y - 64, f"Customer: {BUYER_NAME}", 9, True)
        text(40, y - 76, f"Customer GSTIN {buyer_gstin}")
        text(40, y - 88, f"Place of Supply {pos_s}")
        if inv.irn:
            text(40, y - 100, f"IRN {inv.irn}", 6.5)
        cols = [
            "#",
            "Description",
            "HSN",
            "Qty",
            "UoM",
            "Rate",
            "GST%",
            "Taxable",
            "CGST",
            "SGST",
            "IGST",
            "Total",
        ]
        xs = [40, 60, 260, 335, 342, 425, 455, 525, 590, 655, 720, 800]
    elif lay == "C":
        text(40, y, "Tax Invoice (e-Invoice)", 14, True)
        text(40, y - 16, f"Seller: {v.legal_name}", 9, True)
        text(40, y - 28, f"Seller GSTIN: {inv.supplier_gstin}")
        text(40, y - 40, v.address)
        text(
            40,
            y - 52,
            f"Signatory: {v.contact_name}  Tel: {v.contact_phone}  {v.contact_email}",
        )
        text(330, y - 16, f"Doc No: {inv.invoice_number}")
        text(330, y - 28, f"Doc Date: {date_s}")
        if inv.po_reference:
            text(330, y - 40, f"Purchase Order: {inv.po_reference}")
        text(330, y - 52, f"Buyer: {BUYER_NAME}")
        text(330, y - 64, f"Buyer GSTIN: {buyer_gstin}")
        text(330, y - 76, f"Place of Supply: {pos_s}")
        if inv.irn:
            text(40, y - 70, f"IRN: {inv.irn}", 6.5)
        cols = [
            "S.No",
            "HSN",
            "Description",
            "Item Code",
            "UoM",
            "Qty",
            "Unit Price",
            "Taxable Amt",
            "Rate",
            "IGST",
            "CGST",
            "SGST",
            "Line Total",
        ]
        xs = [40, 65, 115, 290, 340, 400, 465, 540, 570, 630, 690, 745, 800]
    else:  # D
        text(40, y, v.legal_name, 12, True)
        text(40, y - 13, f"GSTIN (Supplier): {inv.supplier_gstin}")
        text(40, y - 25, f"Attn: {v.contact_name} ({v.contact_email})")
        text(600, y, f"Invoice # {inv.invoice_number}", 10, True)
        text(600, y - 13, f"Date: {date_s}")
        if inv.po_reference:
            text(600, y - 25, f"P.O. Number: {inv.po_reference}")
        text(40, y - 45, f"Recipient: {BUYER_NAME}")
        text(40, y - 57, f"GSTIN (Recipient): {buyer_gstin}")
        text(40, y - 69, f"Supply State: {pos_s}")
        if inv.irn:
            text(40, y - 81, f"IRN: {inv.irn}", 6.5)
        cols = [
            "Line",
            "Description",
            "Qty",
            "UoM",
            "Price",
            "HSN",
            "GST%",
            "Taxable",
            "CGST",
            "SGST",
            "IGST",
            "Total",
        ]
        xs = [40, 65, 285, 292, 375, 385, 465, 545, 605, 665, 730, 800]

    if inv.has_qr and key is not None:
        import qrcode

        token = qr_jwt(inv, buyer_gstin, key)
        img = qrcode.make(token, box_size=4, border=2).get_image()
        size = 125
        qx = width - size - 30 if lay != "A" else 700
        c.drawImage(ImageReader(img), qx, height - size - 20, size, size)

    table_top = height - 210
    right_aligned = {
        "Qty",
        "Rate",
        "Taxable",
        "CGST",
        "SGST",
        "IGST",
        "Amount",
        "Total",
        "Unit Price",
        "Taxable Amt",
        "Line Total",
        "Price",
    }
    left_after = {"UoM"}
    c.setFont("Helvetica-Bold", 7.5)
    for name, x in zip(cols, xs, strict=True):
        if name in right_aligned:
            c.drawRightString(x, table_top, name)
        else:
            c.drawString(x + (4 if name in left_after else 0), table_top, name)
    c.line(40, table_top - 4, width - 30, table_top - 4)

    yy = table_top - 16
    for ln in inv.lines:
        vals = {
            "Sl": str(ln.line_no),
            "#": str(ln.line_no),
            "S.No": str(ln.line_no),
            "Line": str(ln.line_no),
            "Item Code": ln.item_code or "",
            "Description": ln.description,
            "HSN": ln.hsn_code,
            "Qty": f"{ln.qty:f}",
            "UoM": ln.uom,
            "Rate": inr(ln.unit_price),
            "Price": inr(ln.unit_price),
            "Unit Price": inr(ln.unit_price),
            "Taxable": inr(ln.taxable_value),
            "Taxable Amt": inr(ln.taxable_value),
            "GST%": f"{ln.gst_rate:f}%",
            "CGST": inr(ln.cgst),
            "SGST": inr(ln.sgst),
            "IGST": inr(ln.igst),
            "Amount": inr(ln.line_total),
            "Total": inr(ln.line_total),
            "Line Total": inr(ln.line_total),
        }
        for name, x in zip(cols, xs, strict=True):
            s = vals[name]
            if name == "Rate" and lay == "C":
                s = f"{ln.gst_rate:f}%"
            if name in right_aligned:
                rtext(x, yy, s)
            else:
                c.setFont("Helvetica", 7.5)
                c.drawString(x + (4 if name in left_after else 0), yy, s)
        yy -= 14
    c.line(40, yy + 6, width - 30, yy + 6)

    labels = {
        "A": [
            "Sub Total",
            "Total CGST",
            "Total SGST",
            "Total IGST",
            "Round Off",
            "Grand Total",
        ],
        "B": [
            "Taxable Amount",
            "CGST Total",
            "SGST Total",
            "IGST Total",
            "Rounding",
            "Amount Payable",
        ],
        "C": [
            "Total Taxable Value",
            "CGST",
            "SGST",
            "IGST",
            "Round Off",
            "Total Invoice Value",
        ],
        "D": ["Net", "CGST", "SGST", "IGST", "Round-off", "Total Due (INR)"],
    }[lay]
    amounts = [
        inv.subtotal,
        inv.cgst_total,
        inv.sgst_total,
        inv.igst_total,
        inv.round_off,
        inv.grand_total,
    ]
    ty = yy - 14
    for label, amount in zip(labels, amounts, strict=True):
        text(600, ty, f"{label}:", 8.5, label == labels[-1])
        rtext(800, ty, inr(amount), 8.5)
        ty -= 13

    fy = yy - 14
    if inv.bank_account_number:
        if lay == "A":
            text(
                40,
                fy,
                f"Bank: {v.bank_name}, A/c No: {inv.bank_account_number}, IFSC: {inv.bank_ifsc}",
            )
        elif lay == "B":
            text(
                40,
                fy,
                f"Remit to {v.bank_name} Account No. {inv.bank_account_number} "
                f"IFSC Code {inv.bank_ifsc}",
            )
        else:
            text(
                40,
                fy,
                f"Bank Details - Account Number: {inv.bank_account_number}  "
                f"IFSC: {inv.bank_ifsc}  ({v.bank_name})",
            )
        fy -= 12
    text(
        40,
        fy,
        "Payment terms: " + f"{v.payment_terms_days} days. Goods once sold will be "
        "taken back only against a debit note.",
        7,
    )
    text(40, fy - 12, f"For {v.legal_name} - Authorised Signatory", 7)
    c.showPage()
    c.save()
    return buf.getvalue()


# ----------------------------------------------------------------------------- output


def dec(v: Decimal) -> str:
    return str(v)


def money(v: Decimal) -> str:
    return str(q2(v))


def write_all(gen: Generator, out: Path, keys_dir: Path) -> None:
    key = load_or_create_key(keys_dir)
    inv_dir = out / "invoices"
    inv_dir.mkdir(parents=True, exist_ok=True)
    for old in inv_dir.glob("*"):
        old.unlink()

    seed = {
        "buyer": {
            "name": BUYER_NAME,
            "gstin": gen.buyer_gstin,
            "state_code": BUYER_STATE,
        },
        "vendors": [
            {
                k: getattr(v, k)
                for k in (
                    "id",
                    "code",
                    "legal_name",
                    "gstin",
                    "state_code",
                    "pan",
                    "bank_account_number",
                    "bank_ifsc",
                    "payment_terms_days",
                    "is_active",
                )
            }
            for v in gen.vendors
        ],
        "purchase_orders": [
            {
                "po_number": po.po_number,
                "vendor_id": po.vendor_id,
                "po_date": po.po_date.isoformat(),
                "currency": "INR",
                "buyer_gstin": po.buyer_gstin,
                "ship_to_state_code": po.ship_to_state_code,
                "status": po.status,
                "lines": [
                    {
                        "line_no": pl.line_no,
                        "item_code": pl.item_code,
                        "description": pl.description,
                        "hsn_code": pl.hsn_code,
                        "uom": pl.uom,
                        "qty_ordered": dec(pl.qty_ordered),
                        "unit_price": dec(pl.unit_price),
                        "gst_rate": dec(pl.gst_rate),
                    }
                    for pl in po.lines
                ],
            }
            for po in gen.pos
        ],
        "grns": [
            {
                "grn_number": g.grn_number,
                "po_number": g.po_number,
                "received_date": g.received_date.isoformat(),
                "warehouse": g.warehouse,
                "lines": [
                    {
                        "po_line_no": gl.po_line_no,
                        "item_code": gl.item_code,
                        "qty_received": dec(gl.qty_received),
                        "qty_accepted": dec(gl.qty_accepted),
                        "qty_rejected": dec(gl.qty_rejected),
                        "rejection_reason": gl.rejection_reason,
                    }
                    for gl in g.lines
                ],
            }
            for g in gen.grns
        ],
        "ledger_history": gen.ledger,
    }
    (out / "erp_seed.json").write_text(json.dumps(seed, indent=2) + "\n", encoding="utf-8")

    manifest = []
    for n, (scenario, inv) in enumerate(gen.invoices, start=1):
        stem = f"{n:03d}_{scenario}"
        pdf = render_pdf(inv, gen.buyer_gstin, key)
        (inv_dir / f"{stem}.pdf").write_bytes(pdf)
        truth = truth_for(scenario, inv, f"{stem}.pdf")
        truth["expected_extracted"]["buyer_gstin"] = gen.buyer_gstin
        (inv_dir / f"{stem}.truth.json").write_text(
            json.dumps(truth, indent=2) + "\n", encoding="utf-8"
        )
        manifest.append(
            {
                "file": f"{stem}.pdf",
                "scenario": scenario,
                "layout": inv.layout,
                "has_qr": inv.has_qr,
                "vendor_code": inv.vendor.code,
                "expected_exceptions": truth["expected_exceptions"],
            }
        )
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=REPO / "data" / "golden")
    parser.add_argument("--keys", type=Path, default=REPO / "data" / "keys")
    args = parser.parse_args(argv)
    gen = Generator(args.seed)
    gen.build()
    write_all(gen, args.out, args.keys)
    counts: dict[str, int] = {}
    for scenario, _ in gen.invoices:
        counts[scenario] = counts.get(scenario, 0) + 1
    print(
        f"vendors={len(gen.vendors)} pos={len(gen.pos)} grns={len(gen.grns)} "
        f"invoices={len(gen.invoices)} history={len(gen.ledger)} -> {args.out}"
    )
    for scenario, count in counts.items():
        print(f"  {scenario:28s} {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
