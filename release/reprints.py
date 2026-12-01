from dataclasses import dataclass

from desk.briefs import SEATS
from desk.forms import ReprintReturnSubmission
from desk.returns import find_return
from desk.sheets import find_round_sheet
from draft.revision_store import load_revision
from layout.placements import PagePin
from layout.proof import describe_conflict, preview
from release.commitments import CoverageDecision
from release.editions import find_working_edition, publish_revision


POLICY_SINGLE = 'single'
POLICY_ALL = 'all'
# 本馆规则：每个须补组授权签发时全部合格的补印动作。
SLIP_POLICY = POLICY_ALL


@dataclass(frozen=True)
class ReprintAction:
    seat: str
    quote: str
    page: int


@dataclass(frozen=True)
class ReprintGroup:
    left_option: str
    right_option: str
    direct: bool
    actions: tuple[ReprintAction, ...]


@dataclass(frozen=True)
class ReprintSlip:
    id: int
    book: str
    round: int
    issued_revision: int
    policy: str
    groups: tuple[ReprintGroup, ...]


@dataclass(frozen=True)
class ReprintReceipt:
    id: int
    slip: int
    left_option: str
    right_option: str
    seat: str
    quote: str
    page: int


@dataclass(frozen=True)
class BlockedGroup:
    left_option: str
    right_option: str


@dataclass(frozen=True)
class SlipDecision:
    slip: ReprintSlip | None
    reason: str | None = None
    blocked: BlockedGroup | None = None


@dataclass(frozen=True)
class ReprintReturnDecision:
    status: str
    message: str
    receipt: ReprintReceipt | None = None

    @property
    def accepted(self):
        return self.status in ('accepted', 'repeated')


def _load_groups(db, slip_id):
    rows = db.execute(
        'SELECT left_option, right_option, direct FROM reprint_groups WHERE slip = ? ORDER BY rowid',
        (slip_id,),
    )
    groups = []
    for row in rows:
        actions = db.execute(
            '''SELECT seat, quote, page FROM reprint_actions
                WHERE slip = ? AND left_option = ? AND right_option = ? ORDER BY rowid''',
            (slip_id, row['left_option'], row['right_option']),
        )
        groups.append(ReprintGroup(
            row['left_option'], row['right_option'], bool(row['direct']),
            tuple(ReprintAction(item['seat'], item['quote'], int(item['page'])) for item in actions),
        ))
    return tuple(groups)


def find_slip(db, slip_id):
    row = db.execute(
        'SELECT id, book, round_id, issued_revision, policy FROM reprint_slips WHERE id = ?',
        (slip_id,),
    ).fetchone()
    if row is None:
        return None
    return ReprintSlip(
        row['id'], row['book'], row['round_id'], row['issued_revision'], row['policy'],
        _load_groups(db, slip_id),
    )


def find_round_slip(db, round_id):
    row = db.execute('SELECT id FROM reprint_slips WHERE round_id = ?', (round_id,)).fetchone()
    return None if row is None else find_slip(db, row['id'])


def find_slip_receipt(db, slip_id):
    row = db.execute(
        'SELECT id, slip, left_option, right_option, seat, quote, page FROM reprint_receipts WHERE slip = ?',
        (slip_id,),
    ).fetchone()
    if row is None:
        return None
    return ReprintReceipt(
        row['id'], row['slip'], row['left_option'], row['right_option'],
        row['seat'], row['quote'], int(row['page']),
    )


def _save_slip(db, book, round_id, revision_id, groups):
    cursor = db.execute(
        'INSERT INTO reprint_slips(book, round_id, issued_revision, policy) VALUES (?, ?, ?, ?)',
        (book, round_id, revision_id, SLIP_POLICY),
    )
    slip_id = cursor.lastrowid
    db.executemany(
        'INSERT INTO reprint_groups(slip, left_option, right_option, direct) VALUES (?, ?, ?, ?)',
        ((slip_id, group.left_option, group.right_option, 1 if group.direct else 0) for group in groups),
    )
    db.executemany(
        '''INSERT INTO reprint_actions(slip, left_option, right_option, seat, quote, page)
           VALUES (?, ?, ?, ?, ?, ?)''',
        (
            (slip_id, group.left_option, group.right_option, action.seat, action.quote, str(action.page))
            for group in groups for action in group.actions
        ),
    )
    return find_slip(db, slip_id)


def _group_actions(candidate, left_option, right_option):
    actions = []
    for seat, option, other in (
        ('left', left_option, right_option),
        ('right', right_option, left_option),
    ):
        for page in candidate.page_grid().get(option.quote, ()):
            pins = (PagePin(option.quote, page), PagePin(other.quote, other.page))
            if preview(candidate, pins).layout is not None:
                actions.append(ReprintAction(seat, option.quote, page))
    return tuple(actions)


def apply_reprint_slip(db, book, revision_id):
    working = find_working_edition(db, book)
    if working is None:
        raise LookupError('找不到这册折页。')
    candidate = load_revision(db, book, revision_id)
    if candidate is None:
        raise LookupError('找不到该册的候选修订。')
    if working.fixed_id is not None:
        return SlipDecision(None, '本轮已固定成册，不能申请补印联。')
    choices = {}
    for seat in SEATS:
        sheet = find_round_sheet(db, working.id, seat)
        if sheet is None:
            return SlipDecision(None, '两席纸单尚未发齐，不能申请补印联。')
        actual = find_return(db, sheet.id)
        choices[seat] = (actual.option,) if actual is not None else sheet.options
    if find_round_slip(db, working.id) is not None:
        return SlipDecision(None, '本轮已签发补印联，不能重复申请。')
    groups = []
    for left_option in choices['left']:
        for right_option in choices['right']:
            pins = (
                PagePin(left_option.quote, left_option.page),
                PagePin(right_option.quote, right_option.page),
            )
            if preview(candidate, pins).layout is not None:
                groups.append(ReprintGroup(left_option.value, right_option.value, True, ()))
                continue
            actions = _group_actions(candidate, left_option, right_option)
            if not actions:
                blocked = BlockedGroup(left_option.value, right_option.value)
                reason = (
                    f'左单 {left_option.value} ＋ 右单 {right_option.value} '
                    '无法凭两张原印或一张补印纸成册。'
                )
                return SlipDecision(None, reason, blocked)
            groups.append(ReprintGroup(left_option.value, right_option.value, False, actions))
    slip = _save_slip(db, book, working.id, candidate.number, tuple(groups))
    publish_revision(db, working, candidate.number)
    return SlipDecision(slip)


def submit_reprint_return(db, submission: ReprintReturnSubmission):
    if db.execute('SELECT 1 FROM books WHERE id = ?', (submission.book,)).fetchone() is None:
        raise LookupError('找不到这册折页。')
    slip = find_slip(db, submission.slip_id)
    if slip is None:
        raise LookupError('找不到这张补印联。')
    if slip.book != submission.book:
        return ReprintReturnDecision('wrong_slip', '补印联不属于这册折页。')
    existing = find_slip_receipt(db, slip.id)
    if existing is not None:
        same = (
            existing.left_option == submission.left_option
            and existing.right_option == submission.right_option
            and existing.seat == submission.seat
            and existing.page == submission.page
        )
        if same:
            return ReprintReturnDecision('repeated', '已登记此实补，返回原执。', existing)
        return ReprintReturnDecision('already_reported', '已登记另一实补动作，保留首执。', existing)
    actuals = {}
    for seat in SEATS:
        sheet = find_round_sheet(db, slip.round, seat)
        actual = None if sheet is None else find_return(db, sheet.id)
        if actual is None:
            return ReprintReturnDecision('not_reported', '两席实印尚未报齐，不能实补。')
        actuals[seat] = actual
    if (actuals['left'].option.value != submission.left_option
            or actuals['right'].option.value != submission.right_option):
        return ReprintReturnDecision('wrong_group', '所报原印组合与两席实印不符。')
    group = next(
        (item for item in slip.groups
         if item.left_option == submission.left_option and item.right_option == submission.right_option),
        None,
    )
    quote = actuals[submission.seat].option.quote
    action = ReprintAction(submission.seat, quote, submission.page)
    if group is None or group.direct or action not in group.actions:
        return ReprintReturnDecision('not_permitted', '该实补动作未获此联许可。')
    cursor = db.execute(
        '''INSERT INTO reprint_receipts(slip, left_option, right_option, seat, quote, page)
           VALUES (?, ?, ?, ?, ?, ?)''',
        (slip.id, submission.left_option, submission.right_option, submission.seat, quote, str(submission.page)),
    )
    receipt = ReprintReceipt(
        cursor.lastrowid, slip.id, submission.left_option, submission.right_option,
        submission.seat, quote, submission.page,
    )
    return ReprintReturnDecision('accepted', '实补已接纳。', receipt)


def covers_slip_permissions(candidate, slip, promises):
    pins_by_value = {}
    available = {}
    for promise in promises:
        available[promise.seat] = set()
        for option in promise.options:
            available[promise.seat].add(option.value)
            pins_by_value[option.value] = PagePin(option.quote, option.page)
    for group in slip.groups:
        if group.left_option not in available.get('left', ()):
            continue
        if group.right_option not in available.get('right', ()):
            continue
        left_pin = pins_by_value[group.left_option]
        right_pin = pins_by_value[group.right_option]
        if group.direct:
            trials = ((left_pin, right_pin),)
        else:
            trials = tuple(
                (PagePin(action.quote, action.page), right_pin) if action.seat == 'left'
                else (left_pin, PagePin(action.quote, action.page))
                for action in group.actions
            )
        for pins in trials:
            result = preview(candidate, pins)
            if result.layout is None:
                return CoverageDecision(False, pins, describe_conflict(result.conflict))
    return CoverageDecision(True)
