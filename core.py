"""Room Tally Checker - comparison core (no GUI, no I/O).

Matching rules (normalize / strict / moderate / guest count / status) are the
original application's rules, reconstructed from its bytecode.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

TITLES = {'DR', 'MR', 'MS', 'MRS', 'SIR', 'MISS', 'PROF'}

S_MATCH = 'Match (Opera ↔ Vicas)'
S_COUNT = 'Guest Count Mismatch'
S_NAME = 'Name mismatch'
S_BOTH = 'Name + Guest Count Mismatch'
S_MISSING = 'Missing in Vicas'
S_EXTRA = 'Extra in Vicas'
S_NODATA = 'No data'
ALL_STATUSES = [S_MATCH, S_COUNT, S_NAME, S_BOTH, S_MISSING, S_EXTRA, S_NODATA]


# ---------------------------------------------------------------- original rules
def normalize_name(name) -> List[str]:
    if name is None or (isinstance(name, float) and name != name):
        return []
    s = str(name).strip().upper()
    for ch in ',.;-':
        s = s.replace(ch, ' ')
    out: List[str] = []
    for p in [p for p in s.split() if p not in TITLES and p != '']:
        if p.startswith('AL') and len(p) > 2:
            out += ['AL', p[2:]]
        else:
            out.append(p)
    return out


def names_match_strict(a, b) -> bool:
    return normalize_name(a) == normalize_name(b)


def names_match_moderate(a, b) -> bool:
    na, nb = normalize_name(a), normalize_name(b)
    if not (na and nb):
        return False
    return len(set(na) & set(nb)) >= 2


def names_match(a, b, mode: str) -> bool:
    return (names_match_moderate if mode == 'moderate' else names_match_strict)(a, b)


def parse_guest_count(value) -> int:
    try:
        if value is None or (isinstance(value, float) and value != value):
            return 0
        s = str(value).strip()
        if s == '':
            return 0
        if '+' in s:
            return sum(int(p) for p in s.split('+'))
        return int(float(s))
    except Exception:
        return 0


def classify(op_name, vc_name, op_g, vc_g, mode='moderate') -> str:
    has_op = str(op_name or '').strip() != ''
    has_vc = str(vc_name or '').strip() != ''
    if has_op and has_vc:
        nm = names_match(op_name, vc_name, mode)
        gm = parse_guest_count(op_g) == parse_guest_count(vc_g)
        if nm and gm:
            return S_MATCH
        if nm:
            return S_COUNT
        if gm:
            return S_NAME
        return S_BOTH
    if has_op:
        return S_MISSING
    if has_vc:
        return S_EXTRA
    return S_NODATA


# ---------------------------------------------------------------- data model
@dataclass
class OperaRecord:
    room: str
    name: str
    adults: int
    children: int
    page: int = 0

    @property
    def guests(self) -> int:
        return self.adults + self.children


@dataclass
class VicasGuest:
    room: str
    family: str
    given: str
    flag: str            # 'P', 'E' or 'V'
    page: int = 0

    @property
    def name(self) -> str:          # original prepared files used "Given Family"
        return f"{self.given} {self.family}".strip()


@dataclass
class ParseResult:
    records: list
    warnings: List[str] = field(default_factory=list)
    expected: Dict[str, int] = field(default_factory=dict)
    actual: Dict[str, int] = field(default_factory=dict)

    @property
    def confidence_ok(self) -> bool:
        return all(self.actual.get(k) == v for k, v in self.expected.items()) and bool(self.records)


@dataclass
class ResultRow:
    room: str
    opera_name: str
    vicas_name: str
    opera_guests: int
    vicas_guests: int
    guest_status: str
    status: str
    source: str
    reason: str = ''
    review_hint: str = ''
    comment: str = ''


@dataclass
class CompareOutput:
    rows: List[ResultRow]
    warnings: List[str]
    mode: str
    visitors_excluded: int = 0

    @property
    def both(self) -> int:
        return sum(1 for r in self.rows if r.source == 'Both')

    @property
    def matches(self) -> int:
        return sum(1 for r in self.rows if r.status == S_MATCH)

    def counts(self) -> Dict[str, int]:
        c = {s: 0 for s in ALL_STATUSES}
        for r in self.rows:
            c[r.status] += 1
        return c


def _room_key(r: str):
    return (0, int(r), r) if r.isdigit() else (1, 0, r)


# ---------------------------------------------------------------- comparison
def _guest_status(og, vg):
    return 'OK' if og == vg else f'Diff (Opera={og}, Vicas={vg})'


def _reason(status, on, vn, og, vg):
    if status == S_MATCH:
        return 'Names and guest count agree.'
    if status == S_COUNT:
        return f'Names agree but guests differ: Opera {og}, Vicas {vg}.'
    if status == S_NAME:
        return f'Guest count agrees ({og}) but names do not match: "{on}" vs "{vn}".'
    if status == S_BOTH:
        return f'Names do not match ("{on}" vs "{vn}") and guests differ: Opera {og}, Vicas {vg}.'
    if status == S_MISSING:
        return 'Room is in Opera but has no guest in Vicas.'
    if status == S_EXTRA:
        return 'Room has a guest in Vicas but is not in Opera.'
    return ''


def _name_hint(on, vn) -> str:
    a, b = set(normalize_name(on)), set(normalize_name(vn))
    if a and b and (a <= b or b <= a):
        return 'Possible match – needs review'
    return 'Confirmed mismatch'


def compare(opera: List[OperaRecord], vicas: List[VicasGuest], mode: str = 'moderate') -> CompareOutput:
    mode = 'moderate' if str(mode).lower() == 'moderate' else 'strict'
    warnings: List[str] = []

    # --- Opera: ignore exact repeats, keep different records of a room
    o_rooms: Dict[str, List[OperaRecord]] = defaultdict(list)
    seen = set()
    for r in opera:
        key = (r.room, tuple(normalize_name(r.name)), r.guests)
        if key in seen:
            warnings.append(f'Room {r.room}: identical Opera row repeated, ignored.')
            continue
        seen.add(key)
        o_rooms[r.room].append(r)

    # --- Vicas: P/E per room, visitors excluded
    v_prim: Dict[str, List[VicasGuest]] = defaultdict(list)
    v_count: Dict[str, int] = defaultdict(int)
    v_other: Dict[str, List[VicasGuest]] = defaultdict(list)
    visitors = 0
    for g in vicas:
        if g.flag == 'V':
            visitors += 1
            continue
        v_count[g.room] += 1
        (v_prim if g.flag == 'P' else v_other)[g.room].append(g)
    for room in list(v_count):
        if room not in v_prim:
            first = v_other[room][0]
            v_prim[room].append(first)
            warnings.append(f'Room {room}: Vicas has no primary guest; first guest used for the name.')
        elif len(v_prim[room]) > 1:
            warnings.append(f'Room {room}: Vicas has {len(v_prim[room])} primary guests (multi-reservation).')
    for room, lst in o_rooms.items():
        if len(lst) > 1:
            warnings.append(f'Room {room}: {len(lst)} different Opera records (multi-reservation).')

    rows: List[ResultRow] = []
    for room in sorted(set(o_rooms) | set(v_count), key=_room_key):
        O = o_rooms.get(room, [])
        V = v_prim.get(room, [])
        vg = v_count.get(room, 0)
        if not O and not V:
            continue
        if len(O) <= 1 and len(V) <= 1:
            on = O[0].name if O else ''
            og = O[0].guests if O else 0
            vn = V[0].name if V else ''
            st = classify(on, vn, og, vg, mode)
            src = 'Both' if (on and vn) else ('Opera only' if on else 'Vicas only')
            hint = _name_hint(on, vn) if st in (S_NAME, S_BOTH) else ''
            rows.append(ResultRow(room, on, vn, og, vg, _guest_status(og, vg) if src == 'Both' else
                                  _guest_status(og, vg), st, src, _reason(st, on, vn, og, vg), hint))
            continue
        # multi-reservation room: pair each Opera name with a different Vicas primary
        used = set()
        unpaired = 0
        for o in O:
            hit = next((i for i, v in enumerate(V) if i not in used and names_match(o.name, v.name, mode)), None)
            if hit is None:
                unpaired += 1
            else:
                used.add(hit)
        name_ok = unpaired == 0 and len(used) == len(V) and bool(O) and bool(V)
        og = sum(o.guests for o in O)
        on = ' / '.join(o.name for o in O)
        vn = ' / '.join(v.name for v in V)
        if not O:
            st = S_EXTRA
        elif not V:
            st = S_MISSING
        else:
            gm = og == vg
            st = S_MATCH if (name_ok and gm) else S_COUNT if name_ok else S_NAME if gm else S_BOTH
        src = 'Both' if (O and V) else ('Opera only' if O else 'Vicas only')
        reason = (f'Multi-reservation room: {len(O)} Opera record(s) vs {len(V)} Vicas primary guest(s); '
                  f'Opera total {og} guests, Vicas {vg}. ' + _reason(st, on, vn, og, vg))
        rows.append(ResultRow(room, on, vn, og, vg, _guest_status(og, vg), st, src, reason,
                              'Multi-reservation room'))

    # --- room-move hint (informational)
    miss = [r for r in rows if r.status == S_MISSING]
    extra = [r for r in rows if r.status == S_EXTRA]
    taken = set()
    for m in miss:
        for i, e in enumerate(extra):
            if i not in taken and names_match(m.opera_name, e.vicas_name, mode):
                taken.add(i)
                m.review_hint = f'Possible room move: Opera room {m.room} ↔ Vicas room {e.room}'
                e.review_hint = f'Possible room move: Opera room {m.room} ↔ Vicas room {e.room}'
                break
    return CompareOutput(rows, warnings, mode, visitors)


def vicas_room_counts(vicas: List[VicasGuest]) -> List[Tuple[str, int, int]]:
    """(room, P+E guests, visitors) sorted by room - for the guest count report."""
    g: Dict[str, int] = defaultdict(int)
    v: Dict[str, int] = defaultdict(int)
    for x in vicas:
        if x.flag == 'V':
            v[x.room] += 1
        else:
            g[x.room] += 1
    return [(r, g.get(r, 0), v.get(r, 0)) for r in sorted(set(g) | set(v), key=_room_key)]
