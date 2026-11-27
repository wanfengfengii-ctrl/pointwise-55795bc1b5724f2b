import sqlite3

from delivery.counts import read_count
from delivery.history import ReleaseRecord, find_release_for_order, store_release
from delivery.readiness import CountAssessment, assess_count
from dispatch.issuance import get_order


def release_order(db: sqlite3.Connection, order_id: str) -> ReleaseRecord | CountAssessment:
    with db:
        db.execute('BEGIN IMMEDIATE')
        prior = find_release_for_order(db, order_id)
        if prior is not None:
            return prior
        order = get_order(db, order_id)
        count = read_count(db, order_id)
        if count is None:
            return assess_count(order.expected_sheets, None)
        assessment = assess_count(order.expected_sheets, count.counted)
        if assessment.difference != 0:
            return assessment
        return store_release(db, order_id, order.edition_id, count.counted)
