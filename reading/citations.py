from dataclasses import dataclass

from release.editions import FixedEdition


@dataclass(frozen=True)
class PrintedCitation:
    seat: str
    sheet: int
    option: str
    number: int
    quote: str
    page: int


@dataclass(frozen=True)
class ReprintCitation:
    seat: str
    reprint_receipt: int
    quote: str
    page: int


def project_original_prints(snapshot: FixedEdition):
    return tuple(
        PrintedCitation(actual.seat, actual.sheet_id, actual.option.value,
                        actual.option.number, actual.option.quote, actual.option.page)
        for actual in snapshot.returns
    )


def project_citations(snapshot: FixedEdition):
    reprints = {index.seat: index for index in snapshot.reprints}
    citations = []
    for actual in snapshot.returns:
        index = reprints.get(actual.seat)
        if index is None:
            citations.append(PrintedCitation(
                actual.seat, actual.sheet_id, actual.option.value,
                actual.option.number, actual.option.quote, actual.option.page,
            ))
        else:
            citations.append(ReprintCitation(actual.seat, index.receipt_id, index.quote, index.page))
    return tuple(citations)
