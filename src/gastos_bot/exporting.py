from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from .category import normalize_category


def build_month_xlsx(rows: list[dict[str, Any]], export_dir: Path, year: int, month: int) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.styles import PatternFill

    export_dir.mkdir(parents=True, exist_ok=True)
    export_path = export_dir / f"gastos_{year:04d}_{month:02d}.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = f"Gastos {month:02d}-{year:04d}"

    headers = ["ID", "Fecha", "Responsable", "Importe", "Categoria", "Nota", "Origen"]
    sheet.append(headers)

    header_fill = PatternFill(fill_type="solid", fgColor="D9EAF7")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = header_fill

    total = 0.0
    category_totals: dict[str, float] = {}
    for row in rows:
        amount = float(row.get("amount") or 0)
        total += amount
        category = normalize_category(str(row.get("category") or "general"))
        category_totals[category] = category_totals.get(category, 0) + amount
        sheet.append(
            [
                row.get("id"),
                _format_date(row.get("expense_date")),
                row.get("responsable") or "",
                amount,
                category,
                row.get("note") or "",
                row.get("source_type") or "",
            ]
        )

    summary_start = len(rows) + 3
    sheet.cell(row=summary_start, column=1, value="Resumen").font = Font(bold=True)
    sheet.cell(row=summary_start + 1, column=1, value="Cantidad de gastos")
    sheet.cell(row=summary_start + 1, column=2, value=len(rows))
    sheet.cell(row=summary_start + 2, column=1, value="Total")
    sheet.cell(row=summary_start + 2, column=2, value=total)

    category_start = summary_start + 4
    sheet.cell(row=category_start, column=1, value="Totales por categoria").font = Font(bold=True)
    for index, (category, amount) in enumerate(sorted(category_totals.items()), start=category_start + 1):
        sheet.cell(row=index, column=1, value=category)
        sheet.cell(row=index, column=2, value=amount)

    for column in range(1, len(headers) + 1):
        sheet.column_dimensions[sheet.cell(row=1, column=column).column_letter].width = 18

    for row in sheet.iter_rows(min_row=2, min_col=4, max_col=4):
        row[0].number_format = '#,##0.00'
    sheet.cell(row=summary_start + 2, column=2).number_format = '#,##0.00'
    for row_index in range(category_start + 1, category_start + 1 + len(category_totals)):
        sheet.cell(row=row_index, column=2).number_format = '#,##0.00'

    workbook.save(export_path)
    return export_path


def _format_date(value: Any) -> str:
    try:
        return date.fromisoformat(str(value)).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(value or "")
