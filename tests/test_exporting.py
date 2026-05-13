from __future__ import annotations

from openpyxl import load_workbook

from gastos_bot.exporting import build_month_xlsx


def test_build_month_xlsx_creates_persistent_workbook(tmp_path):
    export_path = build_month_xlsx(
        [
            {
                "id": 2,
                "expense_date": "2026-04-25",
                "responsable": "Ana",
                "amount": 500,
                "currency": "ARS",
                "category": "comida",
                "note": "",
                "source_type": "photo",
            },
            {
                "id": 1,
                "expense_date": "2026-04-24",
                "responsable": "Juan",
                "amount": 1000,
                "currency": "ARS",
                "category": "hogar",
                "note": "",
                "source_type": "text",
            },
        ],
        tmp_path / "exports",
        2026,
        4,
    )

    assert export_path.name == "gastos_2026_04.xlsx"
    assert export_path.exists()

    workbook = load_workbook(export_path)
    sheet = workbook.active

    assert sheet.title == "Gastos 04-2026"
    assert [sheet.cell(row=1, column=column).value for column in range(1, 8)] == [
        "ID",
        "Fecha",
        "Responsable",
        "Importe",
        "Categoria",
        "Nota",
        "Origen",
    ]
    assert sheet.cell(row=2, column=1).value == 2
    assert sheet.cell(row=2, column=2).value == "25/04/2026"
    assert sheet.cell(row=2, column=4).value == 500
    assert sheet.cell(row=5, column=1).value == "Resumen"
    assert sheet.cell(row=6, column=1).value == "Cantidad de gastos"
    assert sheet.cell(row=6, column=2).value == 2
    assert sheet.cell(row=7, column=1).value == "Total"
    assert sheet.cell(row=7, column=2).value == 1500
    assert "Moneda" not in [sheet.cell(row=1, column=column).value for column in range(1, 8)]
    assert "ARS" not in [cell.value for row in sheet.iter_rows() for cell in row]


def test_build_month_xlsx_groups_equivalent_categories_with_accents_and_signs(tmp_path):
    export_path = build_month_xlsx(
        [
            {
                "id": 2,
                "expense_date": "2026-04-25",
                "responsable": "Ana",
                "amount": 500,
                "currency": "ARS",
                "category": "Quimica",
                "note": "",
                "source_type": "photo",
            },
            {
                "id": 1,
                "expense_date": "2026-04-24",
                "responsable": "Juan",
                "amount": 1000,
                "currency": "ARS",
                "category": "Quìmica!!!",
                "note": "",
                "source_type": "text",
            },
        ],
        tmp_path / "exports",
        2026,
        4,
    )

    workbook = load_workbook(export_path)
    sheet = workbook.active

    category_rows = [
        (sheet.cell(row=row, column=1).value, sheet.cell(row=row, column=2).value)
        for row in range(10, 12)
        if sheet.cell(row=row, column=1).value
    ]
    assert category_rows == [("Química", 1500)]
