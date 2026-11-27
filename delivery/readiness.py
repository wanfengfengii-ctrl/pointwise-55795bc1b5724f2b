from dataclasses import dataclass


@dataclass(frozen=True)
class CountAssessment:
    expected_sheets: int
    counted: int | None
    difference: int | None
    status: str


def assess_count(expected_sheets: int, counted: int | None) -> CountAssessment:
    if counted is None:
        return CountAssessment(expected_sheets, None, None, 'not_counted')
    difference = expected_sheets - counted
    if difference > 0:
        status = 'short'
    elif difference < 0:
        status = 'over'
    else:
        status = 'ready'
    return CountAssessment(expected_sheets, counted, difference, status)
