import argparse
import json
import sqlite3
import threading
from contextlib import closing
from dataclasses import fields, is_dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from delivery.counts import AlreadyReleased, init_counts, record_count
from delivery.history import init_history, read_release
from delivery.readiness import CountAssessment
from delivery.release import release_order
from dispatch.intake import init_intake
from dispatch.issuance import OrderConflict, get_order, issue_order
from dispatch.orders import init_orders
from editorial.proofs import StaleDraft, approve_proof
from editorial.revisions import init_revisions, read_revision
from editorial.scripts import init_scripts, read_current_draft, save_script
from layout.editions import init_editions, read_edition, sign_edition
from layout.pagination import Page
from layout.profiles import PaperProfile
from makeup.orders import (MakeupConflict, advance_makeup, get_makeup, init_makeup,
                           register_makeup, release_makeup)
from press.channels import ChannelCheckpoint, capture_checkpoint, confirm_channel_clear
from press.device import step_device, submit_sheet
from press.feed import add_stock, init_feed, read_feed
from press.proofs import init_selfchecks, read_selfcheck, run_selfcheck
from press.queue import init_queue
from press.trays import PUBLIC_TRAY, init_trays, read_tray


MAX_REQUEST_BYTES = 1024 * 1024


def connect_database(database: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(database, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_service(database: str | Path, initial_stock: int = 0) -> None:
    with closing(connect_database(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        init_scripts(db)
        init_revisions(db)
        init_editions(db)
        init_orders(db)
        init_queue(db)
        init_intake(db)
        init_trays(db)
        init_selfchecks(db)
        init_feed(db, initial_stock)
        init_counts(db)
        init_history(db)
        init_makeup(db)


def _field(body: dict, name: str):
    if name not in body:
        raise ValueError(f'missing_{name}')
    return body[name]


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError('invalid_text')
    value.encode('utf-8')
    return value


def _label(value: object) -> str:
    text = _text(value)
    if not text.strip() or '\x00' in text:
        raise ValueError('invalid_identifier')
    return text


def _decimal(text: str) -> int:
    if not text.isascii() or not text.isdecimal() or len(text) > 19:
        raise ValueError('invalid_number')
    number = int(text)
    if number >= 2**63:
        raise ValueError('invalid_number')
    return number


def _profile(value: object) -> PaperProfile:
    if not isinstance(value, dict):
        raise ValueError('invalid_profile')
    return PaperProfile(*(_field(value, name) for name in ('width', 'height', 'char_width', 'line_height')))


def _json_dataclass(value):
    if not is_dataclass(value):
        raise TypeError(f'Cannot encode {type(value).__name__}')
    data = {field.name: getattr(value, field.name) for field in fields(value)}
    if isinstance(value, Page):
        data['print_text'] = value.print_text
        data['source_ranges'] = value.source_ranges
    return data


class ProgramBookletHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._handle('GET')

    def do_POST(self) -> None:
        self._handle('POST')

    def _handle(self, method: str) -> None:
        try:
            path = urlsplit(self.path).path
            parts = tuple(unquote(part, errors='strict') for part in path.split('/')[1:])
            body = self._read_object() if method == 'POST' else None
            with closing(connect_database(self.server.database)) as db:
                if method == 'POST':
                    status, result = self._post(db, parts, body)
                else:
                    status, result = 200, self._get(db, parts)
        except UnicodeError:
            status, result = 400, {'error': 'invalid_unicode'}
        except ValueError as error:
            status, result = 400, {'error': str(error)}
        except KeyError as error:
            status, result = 404, {'error': error.args[0]}
        except (StaleDraft, OrderConflict, AlreadyReleased) as error:
            status, result = 409, {'error': str(error)}
        except MakeupConflict as error:
            status, result = 409, {'error': str(error)}
        self.send_json(status, result)

    def _read_object(self) -> dict:
        length = _decimal(self.headers.get('Content-Length', ''))
        if length > MAX_REQUEST_BYTES:
            raise ValueError('request_too_large')
        try:
            value = json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, RecursionError) as error:
            raise ValueError('invalid_json') from error
        if not isinstance(value, dict):
            raise ValueError('json_object_required')
        return value

    def _get(self, db: sqlite3.Connection, parts: tuple[str, ...]):
        match parts:
            case ('script', program_id):
                return read_current_draft(db, program_id)
            case ('proof', revision_id):
                return read_revision(db, revision_id)
            case ('edition', edition_id):
                return read_edition(db, edition_id)
            case ('order', order_id):
                return get_order(db, order_id)
            case ('makeup', order_id):
                return get_makeup(db, order_id)
            case ('release', release_id):
                return read_release(db, release_id)
            case ('selfcheck', check_id):
                return read_selfcheck(db, _decimal(check_id))
            case ('press', 'feed'):
                return read_feed(db)
            case ('press', 'trays', tray):
                return {'papers': read_tray(db, tray)}
            case ('press', 'channels', channel):
                return capture_checkpoint(db, _label(channel))
            case ('press', 'channels', channel, through):
                checkpoint = ChannelCheckpoint(_label(channel), _decimal(through))
                return {'channel': channel, 'through': checkpoint.through,
                        'clear': confirm_channel_clear(db, checkpoint)}
            case _:
                raise KeyError('route_not_found')

    def _post(self, db: sqlite3.Connection, parts: tuple[str, ...], body: dict):
        match parts:
            case ('script',):
                return 200, save_script(db, _label(_field(body, 'program_id')), _field(body, 'paragraphs'))
            case ('proof',):
                return 200, approve_proof(db, _label(_field(body, 'program_id')), _field(body, 'draft_id'))
            case ('edition',):
                return 200, sign_edition(db, _label(_field(body, 'revision_id')), _profile(_field(body, 'profile')))
            case ('selfcheck',):
                result = run_selfcheck(db, _text(body.get('text', '设备自检')))
                return (200 if result.paper_id is not None else 409), result
            case ('print',):
                return 200, issue_order(db, _label(_field(body, 'order_id')),
                                        _label(_field(body, 'edition_id')), _field(body, 'copies'))
            case ('order', order_id, 'count'):
                return 200, record_count(db, order_id, _field(body, 'counted'))
            case ('order', order_id, 'release'):
                result = release_order(db, order_id)
                return (409 if isinstance(result, CountAssessment) else 200), result
            case ('makeup',):
                return 200, register_makeup(db, _label(_field(body, 'order_id')),
                                            _label(_field(body, 'edition_id')))
            case ('makeup', order_id, 'advance'):
                return 200, advance_makeup(db, order_id)
            case ('makeup', order_id, 'release'):
                complete, payload = release_makeup(db, order_id)
                return (200 if complete else 409), payload
            case ('press', 'stock'):
                return 200, add_stock(db, _field(body, 'sheets'))
            case ('press', 'submissions'):
                return 200, submit_sheet(db, _label(_field(body, 'channel')), _text(_field(body, 'text')),
                                         body.get('tray', PUBLIC_TRAY), _text(body.get('edge', '')))
            case ('press', 'step'):
                channel = _label(body['channel']) if 'channel' in body else None
                return 200, {'status': step_device(db, channel)}
            case _:
                raise KeyError('route_not_found')

    def send_json(self, status: int, data) -> None:
        encoded = json.dumps(data, default=_json_dataclass).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, format: str, *args) -> None:
        return


class ProgramBookletServer(ThreadingHTTPServer):
    def __init__(self, database: str | Path, port: int, handler: type[ProgramBookletHandler]):
        self.database = database
        super().__init__(('127.0.0.1', port), handler)


def create_server(database: str | Path, port: int = 0, *, initial_stock: int = 0,
                  handler: type[ProgramBookletHandler] = ProgramBookletHandler) -> ProgramBookletServer:
    initialize_service(database, initial_stock)
    return ProgramBookletServer(database, port, handler)


def _run_device(database: str | Path, stopped: threading.Event) -> None:
    with closing(connect_database(database)) as db:
        while not stopped.wait(0.2):
            step_device(db)


def serve(database: str | Path, port: int, *, initial_stock: int = 0, automatic: bool = True) -> None:
    with create_server(database, port, initial_stock=initial_stock) as server:
        stopped = threading.Event()
        worker = None
        if automatic:
            worker = threading.Thread(target=_run_device, args=(database, stopped))
            worker.start()
        try:
            print(f'Listening on http://127.0.0.1:{server.server_port}', flush=True)
            server.serve_forever()
        finally:
            stopped.set()
            if worker is not None:
                worker.join()


def main() -> int:
    parser = argparse.ArgumentParser(description='Community theatre programme printing service')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--stock', type=int, default=0, help='Initial stock for a new database')
    parser.add_argument('--manual', action='store_true', help='Advance the press with HTTP steps')
    args = parser.parse_args()
    try:
        serve(args.db, args.port, initial_stock=args.stock, automatic=not args.manual)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
