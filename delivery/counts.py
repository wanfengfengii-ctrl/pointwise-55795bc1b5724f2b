import sqlite3
from dataclasses import dataclass

from delivery.history import find_release_for_order
from delivery.readiness import CountAssessment, assess_count
from dispatch.issuance import get_order


class AlreadyReleased(Exception):
    pass


@dataclass(frozen=True)
class ManualCount:
    order_id: str
    counted: int


def init_counts(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS manual_counts (
            order_id TEXT PRIMARY KEY REFERENCES ordinary_orders(order_id),
            counted INTEGER NOT NULL CHECK (counted >= 0)
        )
    ''')


def record_count(db: sqlite3.Connection, order_id: str, counted: int) -> CountAssessment:
    if type(counted) is not int or not 0 <= counted < 2**63:
        raise ValueError('invalid_count')
    with db:
        db.execute('BEGIN IMMEDIATE')
        order = get_order(db, order_id)
        if find_release_for_order(db, order_id) is not None:
            raise AlreadyReleased('already_released')
        db.execute('''
            INSERT INTO manual_counts (order_id, counted) VALUES (?, ?)
            ON CONFLICT (order_id) DO UPDATE SET counted = excluded.counted
        ''', (order_id, counted))
        return assess_count(order.expected_sheets, counted)


def read_count(db: sqlite3.Connection, order_id: str) -> ManualCount | None:
    row = db.execute('SELECT counted FROM manual_counts WHERE order_id = ?', (order_id,)).fetchone()
    return ManualCount(order_id, row['counted']) if row is not None else None
