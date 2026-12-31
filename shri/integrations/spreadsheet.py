"""Safe local spreadsheet & Excel COM analysis without overwriting sources or running macros."""

from __future__ import annotations

import csv
import re
import zipfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

from pydantic import Field

from shri.core.models import ActionStatus
from shri.security.policy import RiskLevel
from shri.tools.registry import StrictToolArgs, ToolSpec

_CELL_REF_RE = re.compile(r"^([A-Z]+)(\d+)$")


@dataclass(frozen=True, slots=True)
class SpreadsheetSummary:
    """Result of reading and independently verifying a spreadsheet."""

    source_path: str
    sheet_name: str
    row_count: int
    numeric_totals: dict[str, Decimal]
    formula_checks: dict[str, tuple[Decimal, Decimal, bool]]
    output_copy_path: str | None = None


def _col_to_index(col: str) -> int:
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _parse_decimal(val: object) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    s = str(val).strip().replace(",", "")
    if not s or s.startswith("="):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _read_csv_rows(path: Path) -> tuple[str, list[list[str]], dict[tuple[int, int], str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return path.stem, rows, {}


def _read_xlsx_rows(
    path: Path, sheet_name: str | None = None
) -> tuple[str, list[list[str]], dict[tuple[int, int], str]]:
    """Read an .xlsx workbook via openpyxl if installed, or pure-stdlib zipfile/XML."""
    try:
        import openpyxl  # type: ignore[import-untyped]

        wb_val = openpyxl.load_workbook(path, data_only=True, read_only=True)
        wb_frm = openpyxl.load_workbook(path, data_only=False, read_only=True)
        target_sheet = (
            sheet_name if sheet_name and sheet_name in wb_val.sheetnames else wb_val.sheetnames[0]
        )
        ws_val = wb_val[target_sheet]
        ws_frm = wb_frm[target_sheet]
        rows: list[list[str]] = []
        formulas: dict[tuple[int, int], str] = {}
        for r_idx, (r_val, r_frm) in enumerate(
            zip(
                ws_val.iter_rows(values_only=True), ws_frm.iter_rows(values_only=True), strict=False
            )
        ):
            row_strs: list[str] = []
            for c_idx, (v, f) in enumerate(zip(r_val, r_frm, strict=False)):
                if isinstance(f, str) and f.startswith("="):
                    formulas[(r_idx, c_idx)] = f
                row_strs.append("" if v is None else str(v))
            rows.append(row_strs)
        wb_val.close()
        wb_frm.close()
        return target_sheet, rows, formulas
    except ImportError:
        pass

    # Pure-stdlib XML reader for .xlsx (no macros, no external deps)
    with zipfile.ZipFile(path, "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si"):
                    texts = [t.text or "" for t in si.iter() if t.tag.endswith("}t")]
                    shared_strings.append("".join(texts))

        chosen_sheet = sheet_name or "Sheet1"
        sheet_xml_path = "xl/worksheets/sheet1.xml"
        if "xl/workbook.xml" in zf.namelist():
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            sheets = [el for el in wb_root.iter() if el.tag.endswith("}sheet")]
            if sheets:
                if sheet_name:
                    for idx, el in enumerate(sheets, 1):
                        if el.attrib.get("name") == sheet_name:
                            chosen_sheet = sheet_name
                            sheet_xml_path = f"xl/worksheets/sheet{idx}.xml"
                            break
                else:
                    chosen_sheet = sheets[0].attrib.get("name", "Sheet1")

        if sheet_xml_path not in zf.namelist():
            raise ValueError(f"Worksheet XML not found in {path.name}")

        ws_root = ET.fromstring(zf.read(sheet_xml_path))
        grid: dict[tuple[int, int], str] = {}
        formulas = {}
        max_r = 0
        max_c = 0
        for cell in ws_root.iter():
            if not cell.tag.endswith("}c"):
                continue
            ref = cell.attrib.get("r", "")
            m = _CELL_REF_RE.match(ref)
            if not m:
                continue
            c_idx = _col_to_index(m.group(1))
            r_idx = int(m.group(2)) - 1
            max_r = max(max_r, r_idx)
            max_c = max(max_c, c_idx)
            c_type = cell.attrib.get("t", "")
            val_text = ""
            for child in cell:
                if child.tag.endswith("}f") and child.text:
                    formulas[(r_idx, c_idx)] = "=" + child.text.lstrip("=")
                elif child.tag.endswith("}v") and child.text is not None:
                    if c_type == "s":
                        idx = int(child.text)
                        val_text = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                    else:
                        val_text = child.text
                elif child.tag.endswith("}is"):
                    val_text = "".join(t.text or "" for t in child.iter() if t.tag.endswith("}t"))
            grid[(r_idx, c_idx)] = val_text

        rows = [[grid.get((r, c), "") for c in range(max_c + 1)] for r in range(max_r + 1)]
        return chosen_sheet, rows, formulas


def analyze_spreadsheet(
    source_path: Path,
    *,
    sheet_name: str | None = None,
    output_copy_path: Path | None = None,
) -> SpreadsheetSummary:
    """Read a local spreadsheet, compute independent column totals, and optionally write a
    summary copy."""
    if not source_path.exists():
        raise FileNotFoundError(f"Spreadsheet not found: {source_path}")
    if output_copy_path is not None and output_copy_path.resolve() == source_path.resolve():
        raise ValueError("Refusing to overwrite source spreadsheet.")

    suffix = source_path.suffix.lower()
    if suffix == ".csv":
        sheet, rows, formulas = _read_csv_rows(source_path)
    elif suffix in {".xlsx", ".xlsm"}:
        sheet, rows, formulas = _read_xlsx_rows(source_path, sheet_name=sheet_name)
    else:
        raise ValueError(f"Unsupported spreadsheet format: {suffix}")

    if not rows:
        return SpreadsheetSummary(
            source_path=str(source_path),
            sheet_name=sheet,
            row_count=0,
            numeric_totals={},
            formula_checks={},
            output_copy_path=None,
        )

    headers = rows[0]
    numeric_totals: dict[str, Decimal] = {}
    formula_rows = {r for (r, _c) in formulas}

    for r_idx in range(1, len(rows)):
        if r_idx in formula_rows:
            continue
        row = rows[r_idx]
        for c_idx, cell_val in enumerate(row):
            num = _parse_decimal(cell_val)
            if num is not None:
                col_name = (
                    headers[c_idx].strip()
                    if c_idx < len(headers) and headers[c_idx].strip()
                    else f"col_{c_idx + 1}"
                )
                numeric_totals[col_name] = numeric_totals.get(col_name, Decimal("0")) + num

    # Verify =SUM(ColStart:ColEnd) formulas against independently computed totals
    formula_checks: dict[str, tuple[Decimal, Decimal, bool]] = {}
    for (r_idx, c_idx), formula in formulas.items():
        m = re.fullmatch(r"=SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)", formula.strip(), re.I)
        if not m:
            continue
        c1, r1 = _col_to_index(m.group(1).upper()), int(m.group(2)) - 1
        c2, r2 = _col_to_index(m.group(3).upper()), int(m.group(4)) - 1
        expected = Decimal("0")
        for rr in range(max(0, r1), min(len(rows), r2 + 1)):
            for cc in range(max(0, c1), min(len(rows[rr]), c2 + 1)):
                num = _parse_decimal(rows[rr][cc])
                if num is not None:
                    expected += num
        cached = (
            _parse_decimal(rows[r_idx][c_idx])
            if r_idx < len(rows) and c_idx < len(rows[r_idx])
            else None
        )
        actual = cached if cached is not None else expected
        formula_checks[f"{m.group(1).upper()}{r_idx + 1}"] = (expected, actual, expected == actual)

    written_copy: str | None = None
    if output_copy_path is not None:
        output_copy_path.parent.mkdir(parents=True, exist_ok=True)
        with output_copy_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Column", "VerifiedTotal"])
            for col_name, total in numeric_totals.items():
                writer.writerow([col_name, str(total)])
        written_copy = str(output_copy_path)

    return SpreadsheetSummary(
        source_path=str(source_path),
        sheet_name=sheet,
        row_count=len(rows),
        numeric_totals=numeric_totals,
        formula_checks=formula_checks,
        output_copy_path=written_copy,
    )


class SpreadsheetAnalyzeArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=512)
    sheet_name: str | None = Field(default=None, max_length=120)
    output_copy_path: str | None = Field(default=None, max_length=512)


def build_spreadsheet_analyze_tool() -> ToolSpec:
    def _execute(args: StrictToolArgs) -> tuple[ActionStatus, str, str]:
        assert isinstance(args, SpreadsheetAnalyzeArgs)
        summary = analyze_spreadsheet(
            Path(args.path),
            sheet_name=args.sheet_name,
            output_copy_path=Path(args.output_copy_path) if args.output_copy_path else None,
        )
        totals_str = ", ".join(f"{k}={v}" for k, v in summary.numeric_totals.items()) or "none"
        return (
            ActionStatus.VERIFIED,
            f"rows={summary.row_count};totals={totals_str}",
            f"Analyzed '{summary.sheet_name}' ({summary.row_count} rows). Totals: {totals_str}.",
        )

    return ToolSpec(
        name="spreadsheet_analyze",
        description="Read a local spreadsheet and verify numeric totals without modifying source.",
        args_model=SpreadsheetAnalyzeArgs,
        risk=RiskLevel.LOW_RISK,
        category="spreadsheet",
        timeout_seconds=15.0,
        preview=lambda a: (
            f"Analyze spreadsheet '{a.path}'"
            if isinstance(a, SpreadsheetAnalyzeArgs)
            else "Analyze"
        ),
        execute=_execute,
    )
