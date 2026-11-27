import json
import sqlite3
from dataclasses import asdict, dataclass

from dispatch.sheets import PlannedSheet


@dataclass(frozen=True)
class OrdinaryOrder:
    order_id: str
    edition_id: str
    copies: int
    expected_sheets: int
    sheets: tuple[PlannedSheet, ...]


def init_orders(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS ordinary_orders (
            order_id TEXT PRIMARY KEY,
            edition_id TEXT NOT NULL,
            copies INTEGER NOT NULL CHECK (copies > 0),
            expected_sheets INTEGER NOT NULL CHECK (expected_sheets > 0),
            sheets TEXT NOT NULL
        )
    ''')


def store_order(db: sqlite3.Connection, order: OrdinaryOrder) -> None:
    db.execute('''
        INSERT INTO ordinary_orders (order_id, edition_id, copies, expected_sheets, sheets)
        VALUES (?, ?, ?, ?, ?)
    ''', (order.order_id, order.edition_id, order.copies, order.expected_sheets,
          json.dumps([asdict(sheet) for sheet in order.sheets])))


def read_order(db: sqlite3.Connection, order_id: str) -> OrdinaryOrder | None:
    row = db.execute('''
        SELECT edition_id, copies, expected_sheets, sheets FROM ordinary_orders
        WHERE order_id = ?
    ''', (order_id,)).fetchone()
    if row is None:
        return None
    sheets = tuple(PlannedSheet(**saved) for saved in json.loads(row['sheets']))
    return OrdinaryOrder(order_id, row['edition_id'], row['copies'], row['expected_sheets'], sheets)
