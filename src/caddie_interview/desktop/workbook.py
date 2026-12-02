"""Read-only, bounded views of saved workbook evidence."""

from datetime import datetime, time
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple, get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView

from .ui_kit import SELECTION, table


def cell_text(value):
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time.min else value.isoformat(sep=" ", timespec="seconds")
    return "" if value is None else str(value)


def workbook_evidence(content: bytes, locator: str):
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, keep_links=False)
        try:
            sheet_name, _, coordinate = locator.rpartition("!")
            sheet_name = sheet_name.strip("'").replace("''", "'")
            sheet = workbook[sheet_name] if sheet_name in workbook.sheetnames else workbook.active
            end_row, end_column = sheet.max_row or 1, sheet.max_column or 1
            target = None
            if sheet_name == sheet.title:
                try:
                    row, column = coordinate_to_tuple(coordinate.split(":")[0].replace("$", "").upper())
                    if 1 <= row <= end_row and 1 <= column <= end_column:
                        target = row, column
                except (KeyError, ValueError):
                    pass
            row, column = target or (1, 1)
            first_row, last_row = max(1, row - 3), min(end_row, row + 12)
            first_column, last_column = max(1, column - 3), min(end_column, max(column + 5, 12))
            values = list(sheet.iter_rows(min_row=first_row, max_row=last_row,
                                          min_col=first_column, max_col=last_column, values_only=True))
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, ParseError) as error:
        raise ValueError("This workbook could not be read.") from error

    headings = tuple(get_column_letter(index) for index in range(first_column, last_column + 1))
    grid = table("Workbook evidence", headings,
                 [[cell_text(value) for value in values_row] for values_row in values])
    grid.setObjectName("workbookEvidence")
    grid.setVerticalHeaderLabels([str(first_row + index) for index in range(len(values))])
    grid.verticalHeader().show()
    grid.horizontalHeader().setMaximumSectionSize(280)
    grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

    target_row, target_column = row - first_row, column - first_column
    if target and target_row < grid.rowCount():
        for index in range(grid.columnCount()):
            grid.item(target_row, index).setBackground(QColor(SELECTION))
        item = grid.item(target_row, target_column)
        grid.verticalHeaderItem(target_row).setBackground(QColor(SELECTION))
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setBackground(QColor("#BCD3F3"))
        grid.setCurrentItem(item)
    caption = f"{sheet.title} · Rows {first_row}–{first_row + len(values) - 1}" if values else f"{sheet.title} · Empty sheet"
    if not target:
        caption += " · Cited cell unavailable" if sheet_name else " · No cell cited"
    return grid, caption
