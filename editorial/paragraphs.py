from dataclasses import dataclass


@dataclass(frozen=True)
class Paragraph:
    id: str
    text: str
    kind: str = 'body'


def parse_paragraphs(items: object) -> tuple[Paragraph, ...]:
    if not isinstance(items, list):
        raise ValueError('invalid_paragraphs')
    paragraphs = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('invalid_paragraph')
        number = item.get('id')
        text = item.get('text')
        kind = item.get('kind', 'body')
        if not isinstance(number, str) or not number.strip():
            raise ValueError('invalid_paragraph_id')
        if not isinstance(text, str) or kind not in ('title', 'body'):
            raise ValueError('invalid_paragraph')
        if number in seen:
            raise ValueError('duplicate_paragraph')
        seen.add(number)
        paragraphs.append(Paragraph(number, text, kind))
    return tuple(paragraphs)


def has_body_text(paragraphs: tuple[Paragraph, ...]) -> bool:
    return any(p.kind == 'body' and p.text.strip() for p in paragraphs)
