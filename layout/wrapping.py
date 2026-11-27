import re
from collections.abc import Iterator
from dataclasses import dataclass

from editorial.paragraphs import Paragraph
from layout.profiles import PageCapacity
from layout.sources import SourceSpan


@dataclass(frozen=True)
class LocatedLine:
    text: str
    source: SourceSpan


def _explicit_ranges(text: str) -> Iterator[tuple[int, int]]:
    start = 0
    for newline in re.finditer(r'\r?\n', text):
        yield start, newline.start()
        start = newline.end()
    yield start, len(text)


def wrap_paragraphs(paragraphs: tuple[Paragraph, ...],
                    capacity: PageCapacity) -> tuple[LocatedLine, ...]:
    lines = []
    for paragraph in paragraphs:
        for start, end in _explicit_ranges(paragraph.text):
            if start == end:
                lines.append(LocatedLine('', SourceSpan(paragraph.id, start, end)))
                continue
            for offset in range(start, end, capacity.columns):
                stop = min(offset + capacity.columns, end)
                lines.append(LocatedLine(paragraph.text[offset:stop],
                                         SourceSpan(paragraph.id, offset, stop)))
    return tuple(lines)
