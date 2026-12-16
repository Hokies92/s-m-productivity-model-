"""Operational reliability of the blank modern workbook (modern implementation, not the original model).

What is tested, each after recalculation in LibreOffice:
  1. Missing values: with the original's illustrative inputs typed in and any one required value removed, every result
     on Performance breakdown and Impact Analysis is either unchanged or shows "Incomplete" -- never a different number.
     Operating income is "Incomplete" wherever it depends on the missing value; unrelated expense lines stay calculated.
  2. Partial component lines: one blank component line (with no direct entry) makes the line "Incomplete", not a smaller total.
  3. Zeros: an entered 0 is a value; nothing becomes "Incomplete".
  4. Total sales overhead and marketing (original F39) is a calculated total only: no entry cell, no "value used".
  5. Every editable cell is a listed input and drives at least one result in the mode it governs; the two scope entries
     (period and channel), declared in the manifest as driving the checks only, drive the model checks.
  6. Protection survives recalculation: sheets protected without password, inputs unlocked, formulas locked.
  7. Bounds: a scenario that pushes a close rate above 100% or a cycle to zero shows Invalid through operating income,
     and nothing else changes.
  9. Compare: the drivers each scenario changed beside a bridge of its effect on operating income that balances;
     a saved run (pasted values) compared with the current one.
  8. Model checks: deal size, transactions, revenue and salary are shown beside the company's own figures, with the
     difference; they agree when the data agrees and change no result. Contracts and revenue are divided by the years
     covered (entry row 64); with no period stated they show "No period". Travel, sales overhead and marketing show the
     figure used beside the figure built from their lines; a line with no direct entry shows "From lines", never "Agrees".

© 2000–2026 Growth Enablement. All rights reserved.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import pathlib
import shutil

import openpyxl
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice (soffice) not installed")

DE, PB, IA, CMP = "1) Data entry", "2) Performance breakdown", "3) Impact Analysis", "Compare"
PLAIN = {"territories": "E9", "commission": "E28", "capacity": "E31", "cycle": "E33", "ramp": "E35", "close_rate": "E37",
         "cost_of_revenue_pct": "E59", "rnd_pct": "E60", "gna_pct": "E61"}
LINES = {"deal_size": (11, range(12, 14)), "salary": (15, range(16, 18)), "travel": (19, range(20, 27)),
         "sales_overhead": (41, range(42, 47)), "marketing": (48, range(49, 57))}
SIZES = ["E7", "F7", "G7", "H7"]
PERIOD, CHANNEL = "E64", "E65"         # scope of the company figures; read only by the model checks
CHECK_ROWS = range(31, 38)
COLS = ["C", "E", "F", "G", "H", "J", "K"]


def _load(mod, path):
    spec = importlib.util.spec_from_file_location(mod, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rel")
    builder = _load("build_asis_modern", ROOT / "tools" / "build_asis_modern.py")
    recalc = _load("recalc", ROOT / "tools" / "recalc.py")
    blank = builder.main(tmp / "blank.xlsx")
    manifest = json.loads(blank.with_suffix(".manifest.json").read_text())
    orig = {}
    with open(ROOT / "source" / "workbook_cells.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                orig[(r["sheet"].strip(), r["cell"])] = float(r["value"])
            except ValueError:
                pass
    full_inputs = {(m["sheet"], m["cell"]): orig[(m["orig_sheet"], m["orig_cell"])]
                   for m in manifest["cell_map"] if m["role"] == "input" and (m["orig_sheet"], m["orig_cell"]) in orig}
    full_inputs[(DE, PERIOD)] = 1          # the original's figures are for "last year"; no channel is named in the original

    variants: dict[str, dict] = {"full": {}}
    for k, cell in PLAIN.items():                                   # 1. a value missing
        variants[f"missing:{k}"] = {(DE, cell): None}
        variants[f"zero:{k}"] = {(DE, cell): 0}
    for k, (row, comps) in LINES.items():
        variants[f"missing:{k}"] = {(DE, f"E{row}"): None, **{(DE, f"E{c}"): None for c in comps}}
        variants[f"zero:{k}"] = {(DE, f"E{row}"): 0}
        for c in comps:                                             # 2. one component line blank, no direct entry
            variants[f"partial:{k}:E{c}"] = {(DE, f"E{row}"): None, (DE, f"E{c}"): None}
            variants[f"zero:{k}:E{c}"] = {(DE, f"E{row}"): None, (DE, f"E{c}"): 0}
    for c in SIZES:
        variants[f"missing:size:{c}"] = {(PB, c): None}
        variants[f"zero:size:{c}"] = {(PB, c): 0}
    variants["direct_overhead"] = {(DE, "E41"): 5_000_000}
    variants["bound:close_rate"] = {(DE, "E37"): 0.95}                 # +10% scenario gives 104.5%
    variants["bound:cycle"] = {(PB, "G7"): 1.0}                       # a 100% cycle reduction gives 0 months
    variants["facts_only"] = {(DE, "E12"): 1500, (DE, "E13"): 112_500_000}
    variants["consistent"] = {(DE, "E12"): 1500, (DE, "E13"): 112_500_000, (DE, "E15"): 116_850}   # data that agrees with itself
    variants["period:none"] = {(DE, PERIOD): None}
    variants["period:three"] = {(DE, PERIOD): 3, (DE, "E12"): 3 * 755, (DE, "E13"): 3 * 25_000_000}   # three years, same per year
    variants["consistent:three"] = {(DE, PERIOD): 3, (DE, "E12"): 3 * 1500, (DE, "E13"): 3 * 112_500_000, (DE, "E15"): 116_850}
    variants["built:all_entered"] = {(DE, "E19"): 47_500, (DE, "E41"): 10_800_000, (DE, "E48"): 3_700_000}   # direct = lines
    editable = []                                                   # 5. every unlocked cell, in the mode it governs
    wb0 = openpyxl.load_workbook(blank)
    for ws in wb0.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if not c.protection.locked:
                    editable.append((ws.title, c.coordinate))
    for sheet, cell in editable:
        if sheet == CMP:
            continue                                                # saved-run cells: tested by test_saved_run_*
        changes = {}
        r = int(cell[1:])
        for k, (row, comps) in LINES.items():
            if sheet == DE and r in comps:
                changes[(DE, f"E{row}")] = None                     # components govern only when the direct entry is blank
        changes[(sheet, cell)] = "PERTURB"
        variants[f"perturb:{sheet}!{cell}"] = changes
        variants[f"perturb_base:{sheet}!{cell}"] = {k: v for k, v in changes.items() if v != "PERTURB"}

    paths = {}
    for name, changes in variants.items():
        wb = openpyxl.load_workbook(blank)
        for (s, c), v in full_inputs.items():
            wb[s][c].value = v
        for (s, c), v in changes.items():
            if v == "PERTURB":
                cur = wb[s][c].value
                if (s, c) == (DE, CHANNEL):
                    v = "Test channel"
                elif isinstance(cur, (int, float)) and cur:
                    v = cur * 1.07
                else:   # a blank direct entry: enter a figure 1.5x the calculated value it replaces
                    v = 1.5 * {"E11": 75000, "E15": 87750, "E19": 47500, "E41": 10_800_000, "E48": 3_700_000}.get(c, 1)
            wb[s][c].value = v
        p = tmp / (name.replace(":", "_").replace("!", "_").replace(")", "").replace(" ", "_") + ".xlsx")
        wb.save(p)
        paths[name] = p
    paths["blank"] = tmp / "blank_recalc.xlsx"
    shutil.copy(blank, paths["blank"])
    assert recalc.recalc_many(list(paths.values())), "LibreOffice did not recalculate every variant"
    vals = {n: openpyxl.load_workbook(p, data_only=True) for n, p in paths.items()}
    # second pass: save the full run the way a user would (paste values of C30:C61 into E30:E61), then change an input
    current = [vals["full"][CMP][f"C{r}"].value for r in range(30, 62)]
    second = {}
    for name, extra in [("saved_same", {}), ("saved_then_close_rate", {(DE, "E37"): 0.30})]:
        wb = openpyxl.load_workbook(paths["full"])
        for (s, c), v in extra.items():
            wb[s][c].value = v
        for r, v in zip(range(30, 62), current):
            wb[CMP][f"E{r}"].value = v
        p = tmp / f"{name}.xlsx"
        wb.save(p)
        second[name] = p
    assert recalc.recalc_many(list(second.values()))
    paths.update(second)
    vals.update({n: openpyxl.load_workbook(p, data_only=True) for n, p in second.items()})
    return dict(vals=vals, paths=paths, manifest=manifest, editable=editable)


def results(wbv):
    out = {}
    for s in (PB, IA, CMP):
        for r in (range(8, 27) if s == PB else range(8, 33) if s == IA else [*range(8, 12), *range(15, 22), 23, 24]):
            for col in COLS:
                x = wbv[s][f"{col}{r}"].value
                if x is not None:
                    out[(s, f"{col}{r}")] = x
    return out


def checks(wbv):
    pb = wbv[PB]
    return {f"{c}{r}": pb[f"{c}{r}"].value for r in [*CHECK_ROWS, CHECK_ROWS[-1] + 1] for c in "BCEFGH"}


def oi(wbv, col="C"):
    return wbv[IA][f"{col}23"].value


def test_full_inputs_complete(run):
    v = run["vals"]["full"]
    assert "complete" in v[DE]["B6"].value and "INCOMPLETE" not in v[IA]["B4"].value
    assert abs(oi(v) - 31_813_750) < 1e-6
    assert not [k for k, x in results(v).items() if not isinstance(x, (int, float))]


@pytest.mark.parametrize("name", [n for n in ["missing:" + k for k in list(PLAIN) + list(LINES)] + [f"missing:size:{c}" for c in SIZES]]
                         + [f"partial:{k}:E{c}" for k, (_, cs) in LINES.items() for c in cs])
def test_missing_value_never_becomes_a_number(run, name):
    full, v = results(run["vals"]["full"]), results(run["vals"][name])
    changed_numbers = [(k, full[k], v[k]) for k in full if v.get(k) != full[k] and v.get(k) != "Incomplete"]
    assert not changed_numbers, f"{name}: results changed to a different number instead of Incomplete: {changed_numbers[:5]}"
    assert any(x == "Incomplete" for x in v.values()), f"{name}: nothing marked Incomplete"
    assert "INCOMPLETE" in run["vals"][name][IA]["B4"].value
    # operating income is never shown as a complete-looking number in a column that depends on the missing value
    for col in COLS:
        dep = any(v.get((IA, f"{col}{r}")) == "Incomplete" for r in range(8, 23))
        if dep:
            assert v[(IA, f"{col}23")] == "Incomplete", f"{name}: operating income {col}23 = {v[(IA, f'{col}23')]}"


@pytest.mark.parametrize("name, still_calculated, incomplete", [
    ("missing:marketing", [8, 12, 13, 18, 19, 21], [14, 15, 20, 22, 23, 27]),
    ("missing:salary", [8, 9, 14, 18, 19, 21], [12, 13, 15, 20, 22, 23, 26, 27]),
    ("missing:cost_of_revenue_pct", [8, 9, 12, 13, 14, 15, 19, 20, 21, 26, 27], [18, 22, 23]),
    ("missing:sales_overhead", [8, 9, 12, 14, 18, 19, 21, 26], [13, 15, 20, 22, 23, 27]),
])
def test_unrelated_lines_stay_on_the_income_statement(run, name, still_calculated, incomplete):
    full, v = run["vals"]["full"][IA], run["vals"][name][IA]
    for col in ("C", "E", "K"):
        for r in still_calculated:
            if full[f"{col}{r}"].value is None:
                continue
            assert v[f"{col}{r}"].value == full[f"{col}{r}"].value, f"{name}: {col}{r}"
        for r in incomplete:
            if full[f"{col}{r}"].value is None:
                continue
            assert v[f"{col}{r}"].value == "Incomplete", f"{name}: {col}{r} = {v[f'{col}{r}'].value}"


DIVISORS = {"zero:cycle": "E33", "zero:deal_size:E12": "E12",    # the original formulas divide by these: 12 / cycle, revenue / contracts
            "zero:period": PERIOD}                               # the checks divide the company figures by the years covered


@pytest.mark.parametrize("name", [n for n in [f"zero:{k}" for k in list(PLAIN) + list(LINES)] + [f"zero:size:{c}" for c in SIZES]
                                  + [f"zero:{k}:E{c}" for k, (_, cs) in LINES.items() for c in cs] if n not in DIVISORS])
def test_entered_zero_is_a_value(run, name):
    v = results(run["vals"][name])
    assert not [k for k, x in v.items() if x == "Incomplete"], f"{name}: an entered 0 was treated as missing"
    assert "complete" in run["vals"][name][DE]["B6"].value


def test_validation_accepts_zero_except_divisors(run):
    """0 is accepted everywhere except the two inputs the original formulas divide by."""
    wb = openpyxl.load_workbook(run["paths"]["blank"])
    for sheet, cell in run["editable"]:
        if sheet == CMP:
            continue                       # saved-run cells take pasted values; no validation
        dv = next(d for d in wb[sheet].data_validations.dataValidation if cell in d.sqref)
        if sheet == DE and cell in DIVISORS.values():
            assert (dv.operator, dv.formula1) in (("greaterThan", "0"), ("greaterThanOrEqual", "1")), f"{cell} accepts 0"
        else:
            accepts_zero = (dv.operator == "greaterThanOrEqual" and dv.formula1 == "0") or (dv.operator == "between" and dv.formula1 == "0")
            assert accepts_zero, f"{sheet}!{cell}: 0 rejected by validation ({dv.operator} {dv.formula1})"


def test_zero_marketing_counts_as_zero(run):
    assert abs(oi(run["vals"]["zero:marketing"]) - (31_813_750 + 3_700_000)) < 1e-6


def test_total_overhead_and_marketing_is_calculated_only(run):
    m, wb = run["manifest"], openpyxl.load_workbook(run["paths"]["blank"])
    ws = wb[DE]
    assert not [i for i in m["inputs"] if i["cell"] in ("E39", "G39")]
    assert ws["E39"].value is None and ws["G39"].value is None
    assert ws["E39"].protection.locked and ws["G39"].protection.locked
    assert not any("E39" in str(dv.sqref) for dv in ws.data_validations.dataValidation)
    assert "Sales_Overhead_And_Marketing" not in wb.defined_names
    assert run["vals"]["full"][DE]["F39"].value == 14_500_000
    assert run["vals"]["direct_overhead"][DE]["F39"].value == 5_000_000 + 3_700_000


def test_every_editable_cell_is_an_input_that_drives_a_result(run):
    declared = ({(i["sheet"], i["cell"]) for i in run["manifest"]["inputs"]} | {(s["sheet"], s["cell"]) for s in run["manifest"]["scenario_size_cells"]}
                | {(s["sheet"], s["cell"]) for s in run["manifest"]["snapshot_cells"]})
    assert set(run["editable"]) == declared
    checks_only = {(i["sheet"], i["cell"]) for i in run["manifest"]["inputs"] if i.get("drives") == "checks"}
    assert checks_only == {(DE, PERIOD), (DE, CHANNEL)}, checks_only
    inert = []
    for sheet, cell in run["editable"]:
        if sheet == CMP:
            continue                       # saved-run cells drive the Change column (test_saved_run_shows_what_moved)
        what = checks if (sheet, cell) in checks_only else results     # check-only inputs must move the checks
        base = what(run["vals"][f"perturb_base:{sheet}!{cell}"])
        moved = what(run["vals"][f"perturb:{sheet}!{cell}"])
        if base == moved:
            inert.append(f"{sheet}!{cell}")
    assert not inert, f"editable cells that drive nothing: {inert}"


def test_scope_entries_change_no_result(run):
    """Period and channel are read only by the checks: no result of the model moves when they change."""
    for name in ("period:none", "period:three", f"perturb:{DE}!{PERIOD}", f"perturb:{DE}!{CHANNEL}"):
        assert results(run["vals"]["full"]) == results(run["vals"][name]), name


def test_protection_survives_recalculation(run):
    for name in ("full", "missing:marketing", "blank"):
        wb = openpyxl.load_workbook(run["paths"][name])
        for ws in wb.worksheets:
            assert ws.protection.sheet and not ws.protection.password, f"{name}: {ws.title} unprotected"
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and c.value.startswith("="):
                        assert c.protection.locked, f"{name}: formula unlocked {ws.title}!{c.coordinate}"
        for sheet, cell in run["editable"]:
            assert not wb[sheet][cell].protection.locked, f"{name}: input locked {sheet}!{cell}"


def test_blank_workbook_shows_incomplete_not_zero(run):
    v = results(run["vals"]["blank"])
    assert v and all(x == "Incomplete" for x in v.values())
    assert "INCOMPLETE" in run["vals"]["blank"][DE]["B6"].value


@pytest.mark.parametrize("name, invalid_cols, row", [("bound:close_rate", "FJK", 19), ("bound:cycle", "GJK", 17)])
def test_bounds_mark_invalid_and_leave_the_rest(run, name, invalid_cols, row):
    v, pb, ia = results(run["vals"][name]), run["vals"][name][PB], run["vals"][name][IA]
    for col in invalid_cols:
        assert pb[f"{col}{row}"].value == "Invalid" and ia[f"{col}23"].value == "Invalid", f"{name}: {col}"
    for col in sorted(set("CEFGH") - set(invalid_cols)):
        assert isinstance(ia[f"{col}23"].value, (int, float)), f"{name}: operating income {col}23 = {ia[f'{col}23'].value}"
    assert not [k for k, x in v.items() if x == "Incomplete"]


def test_model_checks_show_both_sides(run):
    pb = run["vals"]["full"][PB]
    want = {31: (75_000, 25_000_000 / 755), 32: (1_500, 755), 33: (112_500_000, 25_000_000), 34: (87_750, 116_850)}
    for r, (model, fact) in want.items():
        assert abs(pb[f"C{r}"].value - model) < 1e-6 and abs(pb[f"E{r}"].value - fact) < 1e-6, f"row {r}"
        assert abs(pb[f"F{r}"].value - (model - fact)) < 1e-6 and pb[f"H{r}"].value == "Differs", f"row {r}"


def test_model_checks_agree_when_data_agrees(run):
    for name in ("consistent", "consistent:three"):
        pb = run["vals"][name][PB]
        assert [pb[f"H{r}"].value for r in range(31, 35)] == ["Agrees"] * 4, name


def test_company_figures_are_compared_per_year(run):
    """Three years of contracts and revenue, divided by three, give the same per-year figures as one year."""
    one, three = run["vals"]["full"][PB], run["vals"]["period:three"][PB]
    for r in (32, 33):
        assert abs(three[f"E{r}"].value - one[f"E{r}"].value) < 1e-6, f"E{r}"
        assert three[f"H{r}"].value == one[f"H{r}"].value == "Differs", f"H{r}"
    assert "3 year(s)" in three["B38"].value and "1 year(s)" in one["B38"].value


def test_no_period_shows_no_period(run):
    pb = run["vals"]["period:none"][PB]
    for r in (32, 33):
        assert pb[f"E{r}"].value in (None, "") and pb[f"H{r}"].value == "No period", f"row {r}"
    assert [pb[f"H{r}"].value for r in (31, 34)] == ["Differs", "Differs"]      # deal size and salary need no period
    assert "period not stated" in pb["B38"].value


def test_channel_is_stated_in_the_scope_line(run):
    assert "channel: not stated" in run["vals"]["full"][PB]["B38"].value
    assert "channel: Test channel" in run["vals"][f"perturb:{DE}!{CHANNEL}"][PB]["B38"].value


def test_built_lines_show_both_sides(run):
    """Travel, sales overhead and marketing: the figure used beside the figure built from its lines."""
    full, direct, same = run["vals"]["full"][PB], run["vals"]["direct_overhead"][PB], run["vals"]["built:all_entered"][PB]
    assert [full[f"H{r}"].value for r in (35, 36, 37)] == ["From lines"] * 3       # nothing entered directly: nothing to compare
    assert [full[f"C{r}"].value for r in (35, 36, 37)] == [47_500, 10_800_000, 3_700_000]
    assert (direct["C36"].value, direct["E36"].value, direct["F36"].value, direct["H36"].value) == (5_000_000, 10_800_000, -5_800_000, "Differs")
    assert [same[f"H{r}"].value for r in (35, 36, 37)] == ["Agrees"] * 3


def test_a_check_never_agrees_with_itself(run):
    """With no direct entry, the figure used is the figure built from the lines; the check says so instead of "Agrees"."""
    for name in ("missing:deal_size", "partial:salary:E16"):
        pb = run["vals"][name][PB]
        assert pb["H31" if "deal" in name else "H34"].value in ("Incomplete", "From lines"), name
    v = run["vals"][f"perturb_base:{DE}!E16"][PB]                     # salary direct entry removed; built from base × load
    assert v["H34"].value == "From lines"


def test_company_figures_change_no_result(run):
    """Contracts and revenue are the fact side of the checks: changing them moves no result."""
    assert results(run["vals"]["full"]) == results(run["vals"]["facts_only"])


def test_labels_are_never_marked(run):
    """Row labels are text taken from the entry sheet; they are never shown as Incomplete or Invalid."""
    for name in ("blank", "full", "missing:marketing", "bound:close_rate"):
        for s in (PB, IA):
            ws = run["vals"][name][s]
            bad = [f"{s}!B{r}" for r in range(7, 36) if ws[f"B{r}"].value in ("Incomplete", "Invalid", "n/a")]
            assert not bad, f"{name}: {bad}"
    pb = run["vals"]["full"][PB]
    assert [pb[f"B{r}"].value for r in (9, 10, 11, 12)] == [run["vals"]["full"][DE][f"B{r}"].value for r in (9, 11, 15, 19)]


def test_compare_drivers_mirror_the_breakdown(run):
    pb, cmp_ = run["vals"]["full"][PB], run["vals"]["full"][CMP]
    for r, pb_row in zip(range(8, 12), (9, 19, 17, 10)):
        for col in COLS:
            assert cmp_[f"{col}{r}"].value == pb[f"{col}{pb_row}"].value, f"{col}{r}"


@pytest.mark.parametrize("name", ["full", "zero:marketing", "consistent", "bound:close_rate"])
def test_bridge_balances_and_equals_the_income_statement(run, name):
    cmp_, ia = run["vals"][name][CMP], run["vals"][name][IA]
    for col in "EFGHJK":
        if ia[f"{col}23"].value == "Invalid":
            assert cmp_[f"{col}21"].value == "Invalid" and cmp_[f"{col}22"].value == "Invalid"
            continue
        lines = [cmp_[f"{col}{r}"].value for r in range(15, 21)]
        change = cmp_[f"{col}21"].value
        assert abs(sum(lines) - change) < 1e-6 and cmp_[f"{col}22"].value == "Balances", f"{name} {col}"
        assert abs(change - (ia[f"{col}23"].value - ia["C23"].value)) < 1e-6
        assert abs(ia[f"{col}24"].value - change) < 1e-6           # Impact Analysis row 24 says the same
        assert abs(cmp_[f"{col}19"].value) < 1e-6                  # sales overhead and marketing are fixed in the original


def test_saved_run_shows_no_change_when_nothing_changed(run):
    cmp_ = run["vals"]["saved_same"][CMP]
    assert all(cmp_[f"F{r}"].value in (0, None, "") for r in range(30, 62))


def test_saved_run_shows_what_moved(run):
    cmp_ = run["vals"]["saved_then_close_rate"][CMP]
    moved = {cmp_[f"B{r}"].value: cmp_[f"F{r}"].value for r in range(30, 62) if isinstance(cmp_[f"F{r}"].value, (int, float)) and cmp_[f"F{r}"].value != 0}
    assert abs(moved.pop("Close rate") - 0.05) < 1e-9
    assert moved and all(k.startswith(("Revenue:", "Operating income:")) for k in moved), moved
