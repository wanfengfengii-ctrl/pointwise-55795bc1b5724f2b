from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SourceSpan:
    paragraph_id: str
    start: int
    end: int


class HasSource(Protocol):
    @property
    def source(self) -> SourceSpan:
        ...


def page_source_ranges(lines: Iterable[HasSource]) -> tuple[SourceSpan, ...]:
    """Keep one source range per line, including zero-length lines."""
    return tuple(line.source for line in lines)
