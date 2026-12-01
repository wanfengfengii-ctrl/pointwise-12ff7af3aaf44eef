from dataclasses import dataclass

from desk.briefs import SEATS
from reading.catalog import find_bound_copy
from reading.citations import PrintedCitation, ReprintCitation, project_citations, project_original_prints
from reading.contents import BoundPage, project_pages
from release.reprints import ReprintReceipt, ReprintSlip, find_round_slip, find_slip_receipt


@dataclass(frozen=True)
class BoundView:
    edition: int
    book: str
    revision: int
    round: int
    pages: tuple[BoundPage, ...]
    citations: tuple[PrintedCitation | ReprintCitation, ...]
    verified: bool
    slip: ReprintSlip | None = None
    receipt: ReprintReceipt | None = None
    original_prints: tuple[PrintedCitation, ...] | None = None


def verify_citations(pages, citations):
    at_page = {page.page: page.quote for page in pages}
    if sorted(citation.seat for citation in citations) != sorted(SEATS):
        return False
    return all(at_page.get(citation.page) == citation.quote for citation in citations)


def read_edition(db, edition_id):
    snapshot = find_bound_copy(db, edition_id)
    pages = project_pages(snapshot)
    citations = project_citations(snapshot)
    slip = find_round_slip(db, snapshot.round_id)
    receipt = None if slip is None else find_slip_receipt(db, slip.id)
    original_prints = None if slip is None else project_original_prints(snapshot)
    return BoundView(
        snapshot.id, snapshot.book, snapshot.revision_id, snapshot.round_id, pages, citations,
        verify_citations(pages, citations), slip, receipt, original_prints,
    )
