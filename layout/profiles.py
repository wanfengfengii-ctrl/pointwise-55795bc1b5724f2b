from dataclasses import dataclass


@dataclass(frozen=True)
class PaperProfile:
    width: int
    height: int
    char_width: int
    line_height: int


@dataclass(frozen=True)
class PageCapacity:
    columns: int
    rows: int


def calculate_capacity(profile: PaperProfile) -> PageCapacity:
    dimensions = (profile.width, profile.height, profile.char_width, profile.line_height)
    if any(type(value) is not int for value in dimensions):
        raise ValueError('invalid_profile')
    if profile.width < 0 or profile.height < 0:
        raise ValueError('invalid_profile')
    if profile.char_width <= 0 or profile.line_height <= 0:
        raise ValueError('invalid_profile')
    columns = profile.width // profile.char_width
    rows = profile.height // profile.line_height
    if columns == 0 or rows == 0:
        raise ValueError('no_page_capacity')
    return PageCapacity(columns, rows)
