"""Run:  python -m pytest tests   (sample-PDF tests need OPERA_PDF / VICAS_PDF env vars)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from room_tally.core import *

def O(room, name, a, c=0): return OperaRecord(room, name, a, c)
def V(room, fam, giv, flag='P'): return VicasGuest(room, fam, giv, flag)

def status(o, v, mode='moderate'):
    return {r.room: r.status for r in compare(o, v, mode).rows}

def test_every_status_moderate():
    o = [O('101', 'smith,john,Mr.', 2), O('102', 'brown,anna', 1), O('103', 'lee,kim', 2),
         O('104', 'gray,tom', 1), O('105', 'only,opera', 1)]
    v = [V('101', 'Smith', 'John'), V('101', 'Smith', 'Mary', 'E'),
         V('102', 'Brown', 'Anna'), V('102', 'Brown', 'Bob', 'E'),          # count differs
         V('103', 'Wong', 'Ray'),                                           # name differs, count differs
         V('104', 'Black', 'Sam'),                                          # name differs only
         V('106', 'Extra', 'Guest')]
    s = status(o, v)
    assert s == {'101': S_MATCH, '102': S_COUNT, '103': S_BOTH, '104': S_NAME, '105': S_MISSING, '106': S_EXTRA}

def test_no_data_status():
    assert classify('', '', 0, 0) == S_NODATA

def test_moderate_needs_two_shared_words():
    assert names_match_moderate('Alhammadi,Zawaina Ahmed Abdal,Mr.', 'Zawaina Alhammadi Ahmed')
    assert not names_match_moderate('Karan,Karan,Mr.', 'Karan Karan')      # original rule: 1 distinct word
    assert not names_match_moderate('Smith', 'Smith')

def test_strict_is_order_sensitive():
    assert names_match_strict('smith,john,Mr.', 'Smith John')
    assert not names_match_strict('smith,john', 'John Smith')

def test_normalize_original_rules():
    assert normalize_name('Al-Hakmani,Mr.') == ['AL', 'HAKMANI']
    assert normalize_name('ALHAMMADI') == ['AL', 'HAMMADI']
    assert normalize_name('Dr. Mrs Sir Miss Prof Smith') == ['SMITH']
    assert normalize_name('Ali') == ['AL', 'I']      # original behaviour: AL prefix rule applies to ALI too

def test_guest_count_parser():
    assert parse_guest_count('2+1') == 3 and parse_guest_count(None) == 0
    assert parse_guest_count('') == 0 and parse_guest_count('2.0') == 2 and parse_guest_count('x') == 0

def test_visitors_excluded_from_count():
    o = [O('204', 'mohsin,ali', 1)]
    v = [V('204', 'Ali', 'Mohsin'), V('204', 'Sharif', 'Ashra', 'V')]
    out = compare(o, v)
    assert out.rows[0].status == S_MATCH and out.visitors_excluded == 1

def test_exact_repeat_ignored_with_warning():
    out = compare([O('233', 'a,b', 2), O('233', 'a,b', 2)], [V('233', 'A', 'B'), V('233', 'A', 'C', 'E')])
    assert len(out.rows) == 1 and any('repeated' in w for w in out.warnings)

def test_multi_reservation_room_single_row_no_name_joining():
    o = [O('300', 'smith,john', 1), O('300', 'jones,mary', 1)]
    v = [V('300', 'Smith', 'John'), V('300', 'Jones', 'Mary')]
    out = compare(o, v)
    assert len(out.rows) == 1 and out.rows[0].status == S_MATCH
    assert out.rows[0].review_hint == 'Multi-reservation room'
    # words of different people must not create a false match
    o2 = [O('301', 'smith,john', 1), O('301', 'jones,mary', 1)]
    v2 = [V('301', 'Smith', 'Mary'), V('301', 'Jones', 'John')]
    assert compare(o2, v2).rows[0].status == S_NAME

def test_room_move_hint():
    o = [O('210', 'wang,li', 1)]
    v = [V('110', 'Wang', 'Li')]
    rows = {r.room: r for r in compare(o, v).rows}
    assert rows['210'].status == S_MISSING and rows['110'].status == S_EXTRA
    assert 'room move' in rows['210'].review_hint and '110' in rows['210'].review_hint

def test_review_hint_for_repeated_word_name():
    o = [O('306', 'Karan,Karan,Mr.', 2)]
    v = [V('306', 'Karan', 'Karan'), V('306', 'Other', 'Person', 'E')]
    r = compare(o, v).rows[0]
    assert r.status == S_NAME and r.review_hint == 'Possible match – needs review'   # status untouched

def test_dates_never_used():
    import inspect, room_tally.core as c
    src = inspect.getsource(c).lower()
    assert 'strptime' not in src and 'datetime' not in src

# ------------------------------------------------------------ real sample files
OP, VI = os.environ.get('OPERA_PDF'), os.environ.get('VICAS_PDF')

@pytest.mark.skipif(not (OP and VI), reason='sample PDFs not provided')
def test_sample_pdfs_match_printed_totals():
    from room_tally.parsers import parse_opera, parse_vicas
    o, v = parse_opera(OP), parse_vicas(VI)
    assert o.confidence_ok and v.confidence_ok and not o.warnings and not v.warnings
    out = compare(o.records, v.records, 'moderate')
    assert len(out.rows) == 209 and out.matches == 207

@pytest.mark.skipif(not os.environ.get('ORIGINAL_XLSX'), reason='original output not provided')
def test_regression_against_original_output():
    import openpyxl
    ws = openpyxl.load_workbook(os.environ['ORIGINAL_XLSX']).active
    bad = [r for r in ws.iter_rows(min_row=8, values_only=True)
           if classify(r[1], r[2], r[3], r[4], 'moderate') != r[6]]
    assert not bad
