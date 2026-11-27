import sqlite3
from dataclasses import dataclass

from dispatch.sheets import PlannedSheet
from press.device import submit_sheet
from press.trays import PUBLIC_TRAY


ORDINARY_CHANNEL = 'ordinary'


@dataclass(frozen=True)
class OrderAcceptance:
    copy_number: int
    page_number: int
    receipt_id: int
    channel: str


def init_intake(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS order_acceptances (
            order_id TEXT NOT NULL REFERENCES ordinary_orders(order_id),
            copy_number INTEGER NOT NULL,
            page_number INTEGER NOT NULL,
            receipt_id INTEGER NOT NULL UNIQUE,
            channel TEXT NOT NULL,
            PRIMARY KEY (order_id, copy_number, page_number)
        )
    ''')


def submit_order_sheets(db: sqlite3.Connection, order_id: str,
                        sheets: tuple[PlannedSheet, ...]) -> tuple[OrderAcceptance, ...]:
    records = []
    for sheet in sheets:
        receipt = submit_sheet(db, ORDINARY_CHANNEL, sheet.text, PUBLIC_TRAY)
        record = OrderAcceptance(sheet.copy_number, sheet.page_number,
                                 receipt.receipt_id, receipt.channel)
        db.execute('''
            INSERT INTO order_acceptances (order_id, copy_number, page_number, receipt_id, channel)
            VALUES (?, ?, ?, ?, ?)
        ''', (order_id, record.copy_number, record.page_number, record.receipt_id, record.channel))
        records.append(record)
    return tuple(records)


def read_acceptance(db: sqlite3.Connection, order_id: str) -> tuple[OrderAcceptance, ...]:
    rows = db.execute('''
        SELECT copy_number, page_number, receipt_id, channel FROM order_acceptances
        WHERE order_id = ? ORDER BY copy_number, page_number
    ''', (order_id,))
    return tuple(OrderAcceptance(**row) for row in rows)
