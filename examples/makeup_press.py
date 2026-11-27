"""Observe the press and ordinary counter before the makeup workflow exists."""
import json
from contextlib import closing
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.ordinary_day import equal
from tests.support import Fixture


TEXT = "开场"
PARAGRAPHS = [{"id": "p1", "text": TEXT}, {"id": "p2", "text": TEXT}]
PROFILE = {"width": 40, "height": 20, "char_width": 20, "line_height": 20}


def request(desk, path, body=None):
    status, value = desk.request(path, body)
    if status != 200:
        raise RuntimeError(f"{path}: HTTP {status}, {value}")
    return value


def mixed_tray(database):
    with closing(Fixture(database, initial_stock=3)) as desk:
        draft = request(desk, "/script", {"program_id": "matinee", "paragraphs": PARAGRAPHS})
        proof = request(desk, "/proof", {"program_id": "matinee", "draft_id": draft["draft_id"]})
        edition = request(desk, "/edition", {"revision_id": proof["revision_id"], "profile": PROFILE})
        equal([page["print_text"] for page in edition["pages"]], [TEXT, TEXT])
        order = request(desk, "/print", {"order_id": "ordinary", "edition_id": edition["edition_id"], "copies": 1})
        equal(request(desk, "/press/step", {"channel": "ordinary"})["status"], "printed")
        check = request(desk, "/selfcheck", {"text": TEXT})
        papers = request(desk, "/press/trays/public")["papers"]
        equal([paper["text"] for paper in papers], [TEXT, TEXT])
        equal(papers[1]["paper_id"], check["paper_id"])
        second = order["acceptances"][1]
        equal(second["page_number"], 2)
        second_receipt = second["receipt_id"]
        clear = request(desk, f"/press/channels/ordinary/{second_receipt}")["clear"]
        equal(clear, False)
        request(desk, "/order/ordinary/count", {"counted": len(papers)})
        release = request(desk, "/order/ordinary/release", {})
        equal(release["confirmed_sheets"], 2)
        return {"paper_ids": [paper["paper_id"] for paper in papers], "selfcheck_paper_id": check["paper_id"],
                "ordinary_confirmed": release["confirmed_sheets"], "second_submission_clear": clear}


def device_observation(database, target_prints):
    with closing(Fixture(database, initial_stock=2)) as desk:
        held = desk.hold_submission_reply({"channel": "target", "text": TEXT})
        other = request(desk, "/press/submissions", {"channel": "other", "text": TEXT})
        target_checkpoint = f"/press/channels/target/{held.receipt.receipt_id}"
        other_checkpoint = "/press/channels/other/" + str(other["receipt_id"])
        equal(request(desk, target_checkpoint)["clear"], False)
        equal(request(desk, "/press/trays/public")["papers"], [])
        selected = "target" if target_prints else "other"
        discarded = other["receipt_id"] if target_prints else held.receipt.receipt_id
        equal(request(desk, "/press/step", {"channel": selected})["status"], "printed")
        equal(desk.discard(discarded), True)
        equal(held.reply.done(), False)
        held.disconnect.set()
        try:
            held.reply.result(timeout=3)
        except RemoteDisconnected:
            pass
        else:
            raise AssertionError("The held submission unexpectedly received a reply")
        check = request(desk, "/selfcheck", {"text": TEXT})
        target = request(desk, target_checkpoint)
        other = request(desk, other_checkpoint)
        equal((target["clear"], other["clear"]), (True, True))
        papers = request(desk, "/press/trays/public")["papers"]
        equal([paper["text"] for paper in papers], [TEXT, TEXT])
        return {"papers": papers, "checkpoints": [target, other], "check": check,
                "feed": request(desk, "/press/feed")}


def main():
    with TemporaryDirectory() as work:
        root = Path(work)
        mixed = mixed_tray(root / "ordinary.sqlite3")
        late = device_observation(root / "late.sqlite3", target_prints=True)
        dropped = device_observation(root / "dropped.sqlite3", target_prints=False)
        equal(late, dropped)
    print(json.dumps({"ordinary_count": mixed, "unmarked_observation_after_print_or_discard": late},
                     ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
