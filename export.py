"""Excel export. Layout of Sheet1 follows the original room_tally_results.xlsx."""
from datetime import datetime
from typing import List, Tuple

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill

from .core import CompareOutput, ALL_STATUSES

HEADERS = ['Room', 'Opera_Name', 'Vicas_Name', 'Opera_Guests', 'Vicas_Guests',
           'Guest_Status', 'Status', 'Source', 'Comment', 'Reason', 'Review_Hint']
WIDTHS = [8, 38, 38, 13, 13, 24, 30, 12, 18, 60, 40]
YELLOW = PatternFill(start_color='FFFFFF00', end_color='FFFFFF00', fill_type='solid')


def export_results(path: str, out: CompareOutput) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Sheet1'
    ws['A1'] = 'Room Tally Report'
    ws.merge_cells('A1:H1')
    ws['A1'].font = Font(bold=True, size=16)
    ws['A1'].alignment = Alignment(horizontal='center')
    ws['A2'] = 'Generated on: ' + datetime.now().strftime('%Y-%m-%d %H:%M')
    ws.merge_cells('A2:H2')
    ws['A3'] = f'Matching mode: {out.mode.capitalize()}'
    for i, h in enumerate(HEADERS, 1):
        c = ws.cell(row=7, column=i, value=h)
        c.font = Font(bold=True)
        c.fill = PatternFill(start_color='FFD9EAF7', end_color='FFD9EAF7', fill_type='solid')
    for n, r in enumerate(out.rows, 8):
        vals = [int(r.room) if r.room.isdigit() else r.room, r.opera_name, r.vicas_name,
                r.opera_guests, r.vicas_guests, r.guest_status, r.status, r.source,
                r.comment, r.reason, r.review_hint]
        for i, v in enumerate(vals, 1):
            ws.cell(row=n, column=i, value=v)
    last = max(7 + len(out.rows), 8)
    for i, w in enumerate(WIDTHS):
        ws.column_dimensions[chr(65 + i)].width = w
    ws.auto_filter.ref = f'A7:K{last}'
    ws.freeze_panes = 'A8'
    # staff type "Done" in Comment -> the row turns yellow by itself
    ws.conditional_formatting.add(f'A8:K{last}', FormulaRule(
        formula=['LOWER(TRIM($I8))="done"'], fill=YELLOW))

    sm = wb.create_sheet('Summary')
    sm.append(['Room Tally – Summary'])
    sm['A1'].font = Font(bold=True, size=14)
    sm.append(['Matching mode', out.mode.capitalize()])
    counts = out.counts()
    sm.append([])
    sm.append(['Status', 'Rooms'])
    sm['A4'].font = sm['B4'].font = Font(bold=True)
    for s in ALL_STATUSES:
        sm.append([s, counts[s]])
    sm.append([])
    sm.append(['Rooms present in both reports', out.both])
    sm.append(['Matches', out.matches])
    sm.append(['Match rate (matches / rooms in both)', f'{out.matches} / {out.both}'])
    sm.append(['Vicas visitors excluded', out.visitors_excluded])
    if out.warnings:
        sm.append([])
        sm.append(['Warnings'])
        sm.cell(row=sm.max_row, column=1).font = Font(bold=True)
        for w in out.warnings:
            sm.append([w])
    sm.column_dimensions['A'].width = 46
    sm.column_dimensions['B'].width = 14
    wb.save(path)


def export_guest_counts(path: str, rows: List[Tuple[str, int, int]]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Guest Count'
    ws.append(['Room', 'Number of guest', 'Visitors'])
    for c in ws[1]:
        c.font = Font(bold=True)
    for room, g, v in rows:
        ws.append([int(room) if room.isdigit() else room, g, v])
    ws.column_dimensions['A'].width = 10
    ws.column_dimensions['B'].width = 18
    ws.column_dimensions['C'].width = 10
    ws.freeze_panes = 'A2'
    wb.save(path)
