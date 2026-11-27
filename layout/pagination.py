from dataclasses import dataclass

from layout.profiles import PageCapacity
from layout.sources import SourceSpan, page_source_ranges
from layout.wrapping import LocatedLine


@dataclass(frozen=True)
class Page:
    number: int
    lines: tuple[LocatedLine, ...]

    @property
    def print_text(self) -> str:
        return '\n'.join(line.text for line in self.lines)

    @property
    def source_ranges(self) -> tuple[SourceSpan, ...]:
        return page_source_ranges(self.lines)


def paginate(lines: tuple[LocatedLine, ...], capacity: PageCapacity) -> tuple[Page, ...]:
    return tuple(Page(number, lines[start:start + capacity.rows])
                 for number, start in enumerate(range(0, len(lines), capacity.rows), 1))
