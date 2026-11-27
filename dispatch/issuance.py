import sqlite3
from dataclasses import dataclass

from dispatch.intake import OrderAcceptance, read_acceptance, submit_order_sheets
from dispatch.orders import OrdinaryOrder, read_order, store_order
from dispatch.sheets import expand_sheets
from layout.editions import Edition, read_edition


class OrderConflict(Exception):
    pass


@dataclass(frozen=True)
class OrderView(OrdinaryOrder):
    edition: Edition
    acceptances: tuple[OrderAcceptance, ...]
    status: str = 'accepted'


def _view(order: OrdinaryOrder, edition: Edition,
          acceptances: tuple[OrderAcceptance, ...]) -> OrderView:
    return OrderView(order.order_id, order.edition_id, order.copies, order.expected_sheets,
                     order.sheets, edition, acceptances)


def issue_order(db: sqlite3.Connection, order_id: str, edition_id: str, copies: int) -> OrderView:
    if type(copies) is not int or copies < 1:
        raise ValueError('invalid_copies')
    with db:
        db.execute('BEGIN IMMEDIATE')
        prior = read_order(db, order_id)
        if prior is not None:
            if (prior.edition_id, prior.copies) != (edition_id, copies):
                raise OrderConflict('order_conflict')
            return _view(prior, read_edition(db, prior.edition_id), read_acceptance(db, order_id))
        edition = read_edition(db, edition_id)
        expected = copies * len(edition.pages)
        if expected >= 2**63:
            raise ValueError('too_many_sheets')
        order = OrdinaryOrder(order_id, edition_id, copies, expected, expand_sheets(edition, copies))
        store_order(db, order)
        return _view(order, edition, submit_order_sheets(db, order_id, order.sheets))


def get_order(db: sqlite3.Connection, order_id: str) -> OrderView:
    order = read_order(db, order_id)
    if order is None:
        raise KeyError('order_not_found')
    return _view(order, read_edition(db, order.edition_id), read_acceptance(db, order_id))
