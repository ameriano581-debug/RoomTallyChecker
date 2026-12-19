"""PDF parsers for the two known report layouts. Everything is read from the
text layer with word coordinates; column positions come from each page's own
header row, not from hard-coded numbers. Dates and times are never read."""
from __future__ import annotations
import re
from collections import defaultdict
from typing import List, Optional, Tuple

from .core import OperaRecord, VicasGuest, ParseResult


class ReportError(Exception):
    """Problem with a report file, written for the person using the program."""


def _open(path):
    import pdfplumber
    try:
        return pdfplumber.open(path)
    except Exception as e:
        raise ReportError('This file could not be opened as a PDF. It may be damaged or password protected.') from e


def _lines(words, tol=3):
    """Group words into lines by their vertical position."""
    out: List[Tuple[float, list]] = []
    for w in sorted(words, key=lambda w: (round(w['top']), w['x0'])):
        if out and abs(out[-1][0] - w['top']) <= tol:
            out[-1][1].append(w)
        else:
            out.append((w['top'], [w]))
    return [(t, sorted(ws, key=lambda w: w['x0'])) for t, ws in out]


def _first_page_text(pdf) -> str:
    if not pdf.pages:
        raise ReportError('The PDF has no pages.')
    return pdf.pages[0].extract_text() or ''


def _check_text_layer(pdf):
    if not any(p.chars for p in pdf.pages):
        raise ReportError('This PDF has no readable text (it looks like a scanned image). '
                          'Please export the report again from the system as a PDF.')


# ----------------------------------------------------------------------- Opera
def parse_opera(path: str, progress=None) -> ParseResult:
    pdf = _open(path)
    with pdf:
        _check_text_layer(pdf)
        head = _first_page_text(pdf)
        if 'Guests INH' not in head and 'gibyroom' not in head:
            raise ReportError('This PDF is not an Opera "Guests INH - By Room" report.')
        recs: List[OperaRecord] = []
        warnings: List[str] = []
        exp = {}
        n = len(pdf.pages)
        for pno, page in enumerate(pdf.pages, 1):
            if progress:
                progress(pno, n)
            words = page.extract_words(x_tolerance=2, y_tolerance=3)
            hdr = {w['text']: w for w in words if w['top'] < 140}
            try:
                room_x = hdr['Room']['x0']; name_x = hdr['Name']['x0']; comp_x = hdr['Company']['x0']
                adl = hdr['Adl.']; block_x = hdr['Block']['x0']; src_top = hdr['Source']['top']
            except KeyError:
                raise ReportError(f'Page {pno}: the Opera column headers were not found. '
                                  'This report layout is not supported.')
            adl_zone = (adl['x0'] - 8, adl['x1'] + 6)
            chl_zone = (adl['x1'] + 6, adl['x1'] + 28)
            name_lo, name_hi = name_x - 8, comp_x - 2
            room_hi = name_x - 14
            body = [w for w in words if w['top'] > src_top + 6]
            cur: Optional[dict] = None

            def flush():
                nonlocal cur
                if cur is not None:
                    nm = re.sub(r'\s+', ' ', ' '.join(cur['name'])).strip()
                    nm = re.sub(r'\bM (rs?|s)\.', r'M\1.', nm)      # "Mr." split over two lines
                    recs.append(OperaRecord(cur['room'], nm, cur['adl'], cur['chl'], pno))
                    cur = None

            for top, lw in _lines(body):
                first = lw[0]
                text = ' '.join(w['text'] for w in lw)
                if first['text'] == 'Total':
                    flush()
                    digits = [w for w in lw if w['text'].isdigit()]
                    rooms = [w for w in digits if w['x0'] < adl_zone[0] - 20]
                    if 'Rooms' in text and rooms:
                        exp['rooms'] = int(rooms[0]['text'])
                    a = [w for w in digits if adl_zone[0] <= w['x1'] <= adl_zone[1]]
                    c = [w for w in digits if chl_zone[0] <= w['x1'] <= chl_zone[1] + 6]
                    if a:
                        exp['adults'] = int(a[0]['text'])
                    if c:
                        exp['children'] = int(c[0]['text'])
                    continue
                if first['text'] == 'Filter':
                    break
                if first['x0'] < room_hi and re.fullmatch(r'\d{3,4}', first['text']):
                    flush()
                    a = [w for w in lw if w['text'].isdigit() and adl_zone[0] <= w['x1'] <= adl_zone[1]]
                    c = [w for w in lw if w['text'].isdigit() and chl_zone[0] < w['x1'] <= chl_zone[1] + 6]
                    cur = {'room': first['text'],
                           'name': [w['text'] for w in lw if name_lo <= w['x0'] < name_hi],
                           'adl': int(a[0]['text']) if a else 0,
                           'chl': int(c[0]['text']) if c else 0}
                    if not a:
                        warnings.append(f'Page {pno}, room {first["text"]}: adult count not found, read as 0.')
                elif cur is not None and name_lo <= first['x0'] < block_x - 10:
                    part = [w['text'] for w in lw if name_lo <= w['x0'] < name_hi]
                    if part and not all(p.isdigit() for p in part):
                        cur['name'] += part
            flush()
        actual = {'rooms': len(recs), 'adults': sum(r.adults for r in recs), 'children': sum(r.children for r in recs)}
        for k, v in exp.items():
            if actual.get(k) != v:
                warnings.append(f'Opera {k}: report says {v} but {actual.get(k)} were read.')
        for r in recs:
            if not r.name:
                warnings.append(f'Room {r.room}: empty guest name in Opera.')
        if not recs:
            raise ReportError('No guest rows were found in the Opera report.')
        return ParseResult(recs, warnings, exp, actual)


# ----------------------------------------------------------------------- Vicas
def parse_vicas(path: str, progress=None) -> ParseResult:
    pdf = _open(path)
    with pdf:
        _check_text_layer(pdf)
        head = _first_page_text(pdf)
        if 'In-House Guest Count' not in head:
            raise ReportError('This PDF is not a Vicas "In-House Guest Count Report".')
        exp = {}
        m = re.search(r'Guest Count\s+Visitor Count\s+Total Count\s+(\d+)\s+(\d+)\s+(\d+)', head)
        if m:
            exp = {'guests': int(m.group(1)), 'visitors': int(m.group(2)), 'total': int(m.group(3))}
        guests: List[VicasGuest] = []
        warnings: List[str] = []
        section = 'Guests'
        n = len(pdf.pages)
        for pno, page in enumerate(pdf.pages, 1):
            if progress:
                progress(pno, n)
            words = page.extract_words(x_tolerance=2, y_tolerance=3)
            hdr = {}
            for w in words:
                if w['text'] in ('Room', 'Family', 'Given', 'Birth', 'Primary', 'Sl') and w['text'] not in hdr:
                    hdr[w['text']] = w
            try:
                room_hdr = hdr['Room']; fam_x = hdr['Family']['x0']; giv_x = hdr['Given']['x0']
                birth_x = hdr['Birth']['x0']; prim_x = hdr['Primary']['x0']; top0 = hdr['Sl']['top']
            except KeyError:
                raise ReportError(f'Page {pno}: the Vicas column headers were not found. '
                                  'This report layout is not supported.')
            room_zone = (room_hdr['x0'] - 8, room_hdr['x1'] + 24)
            fam_zone = (room_zone[1], giv_x - 6)
            giv_zone = (giv_x - 6, birth_x - 6)
            flag_zone = (prim_x - 12, prim_x + 40)
            for top, lw in _lines([w for w in words if w['top'] > top0 + 6], tol=4):
                txt = ' '.join(w['text'] for w in lw)
                if txt.strip() in ('Guests', 'Visitors'):
                    section = txt.strip()
                    continue
                room_w = [w for w in lw if re.fullmatch(r'\d{3,4}', w['text']) and room_zone[0] <= w['x0'] <= room_zone[1]]
                if not room_w:
                    continue
                fam = ' '.join(w['text'] for w in lw if fam_zone[0] <= w['x0'] < fam_zone[1])
                giv = ' '.join(w['text'] for w in lw if giv_zone[0] <= w['x0'] < giv_zone[1])
                flag = next((w['text'] for w in lw if flag_zone[0] <= w['x0'] <= flag_zone[1]
                             and w['text'] in ('P', 'E', 'V')), '')
                if not flag:
                    warnings.append(f'Page {pno}, room {room_w[0]["text"]}: primary-guest flag not found, row skipped.')
                    continue
                if section == 'Visitors' and flag != 'V':
                    warnings.append(f'Room {room_w[0]["text"]}: flag {flag} inside the Visitors section.')
                guests.append(VicasGuest(room_w[0]['text'], fam, giv, flag, pno))
        actual = {'guests': sum(1 for g in guests if g.flag in 'PE'),
                  'visitors': sum(1 for g in guests if g.flag == 'V')}
        actual['total'] = actual['guests'] + actual['visitors']
        for k, v in exp.items():
            if actual.get(k) != v:
                warnings.append(f'Vicas {k}: report says {v} but {actual.get(k)} were read.')
        for g in guests:
            if not (g.family or g.given):
                warnings.append(f'Room {g.room}: a Vicas guest has no name.')
        if not guests:
            raise ReportError('No guest rows were found in the Vicas report.')
        return ParseResult(guests, warnings, exp, actual)
