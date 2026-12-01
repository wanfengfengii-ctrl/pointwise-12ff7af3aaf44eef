from dataclasses import dataclass

from desk.briefs import SEATS
from desk.returns import find_return
from desk.sheets import find_round_sheet
from draft.revision_store import load_revision
from layout.placements import PagePin
from layout.proof import describe_conflict, preview
from release.editions import (
    FixedEdition,
    FixedReprintIndex,
    find_fixed_edition_snapshot,
    find_working_edition,
    save_fixed_edition,
)
from release.reprints import find_round_slip, find_slip_receipt


@dataclass(frozen=True)
class BindingResult:
    edition: FixedEdition | None
    reason: str | None = None
    repeated: bool = False


def bind(db, book):
    working = find_working_edition(db, book)
    if working is None:
        raise LookupError('找不到这册折页。')
    if working.fixed_id is not None:
        return BindingResult(find_fixed_edition_snapshot(db, working.fixed_id), repeated=True)
    if working.revision_id is None:
        return BindingResult(None, '发布正式稿后才可成册。')
    actuals = []
    for seat in SEATS:
        sheet = find_round_sheet(db, working.id, seat)
        actual = None if sheet is None else find_return(db, sheet.id)
        if actual is not None:
            actuals.append(actual)
    if len(actuals) != len(SEATS):
        return BindingResult(None, '两席实印尚未报齐。')
    revision = load_revision(db, book, working.revision_id)
    reprint = None
    slip = find_round_slip(db, working.id)
    if slip is not None:
        by_seat = {actual.seat: actual for actual in actuals}
        group = next(
            (
                item for item in slip.groups
                if item.left_option == by_seat['left'].option.value
                and item.right_option == by_seat['right'].option.value
            ),
            None,
        )
        if group is None:
            return BindingResult(None, '两席实印组合不在本轮补印联上。')
        if not group.direct:
            receipt = find_slip_receipt(db, slip.id)
            if receipt is None:
                return BindingResult(None, '该组实印须凭补印联实补，尚未报回实补执。')
            reprint = FixedReprintIndex(receipt.seat, receipt.id, receipt.quote, receipt.page)
    pins = []
    for actual in actuals:
        if reprint is not None and actual.seat == reprint.seat:
            pins.append(PagePin(reprint.quote, reprint.page))
        else:
            pins.append(PagePin(actual.option.quote, actual.option.page))
    proof = preview(revision, tuple(pins))
    if proof.layout is None:
        return BindingResult(None, describe_conflict(proof.conflict))
    edition = save_fixed_edition(
        db, working, revision, proof.layout, actuals, reprint, record_originals=slip is not None,
    )
    return BindingResult(edition)
