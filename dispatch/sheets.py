from dataclasses import dataclass

from layout.editions import Edition


@dataclass(frozen=True)
class PlannedSheet:
    copy_number: int
    page_number: int
    text: str


def expand_sheets(edition: Edition, copies: int) -> tuple[PlannedSheet, ...]:
    return tuple(PlannedSheet(copy, page.number, page.print_text)
                 for copy in range(1, copies + 1) for page in edition.pages)
