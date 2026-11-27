import sqlite3
from dataclasses import dataclass

from press.queue import channel_watermark, has_pending_through


@dataclass(frozen=True)
class ChannelCheckpoint:
    channel: str
    through: int


def capture_checkpoint(db: sqlite3.Connection, channel: str) -> ChannelCheckpoint:
    return ChannelCheckpoint(channel, channel_watermark(db, channel))


def confirm_channel_clear(db: sqlite3.Connection, checkpoint: ChannelCheckpoint) -> bool:
    watermark = channel_watermark(db, checkpoint.channel)
    if type(checkpoint.through) is not int or not 0 <= checkpoint.through <= watermark:
        raise ValueError('invalid_checkpoint')
    return not has_pending_through(db, checkpoint.channel, checkpoint.through)
