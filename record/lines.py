from dataclasses import dataclass

from desk.storage import SEATS
from desk.voice_log import read_shift_voice_lines
from joint.independent import read_exclusion, read_independent_order
from joint.roots import trace_roots


@dataclass(frozen=True)
class RecordLine:
    prompt_id: str
    sequence: int
    text: str
    originals: tuple[str, ...]

    def result(self):
        return {'prompt_id': self.prompt_id, 'sequence': self.sequence,
                'text': self.text, 'originals': list(self.originals)}


def _independent_extra(db, hall, shift, voice):
    info = read_independent_order(db, hall, voice.prompt_id)
    if info is None:
        return None
    left_roots = sorted(set(trace_roots(db, hall, voice.originals[0])))
    right_roots = sorted(set(trace_roots(db, hall, voice.originals[1])))
    exclusion = read_exclusion(db, hall, shift)
    excluded_prompt_id = exclusion['prompt_id'] if exclusion is not None else None
    hit = excluded_prompt_id is not None and any(
        excluded_prompt_id in side for side in (left_roots, right_roots))
    return {'root_originals': [left_roots, right_roots],
            'teaching_qualified': not hit,
            'excluded_prompt_id': excluded_prompt_id if hit else None}


def build_record_lines(db, hall, shift):
    by_seat = {seat: [] for seat in SEATS}
    for voice in read_shift_voice_lines(db, hall, shift, confirmed_only=True):
        line = RecordLine(voice.prompt_id, voice.sequence, voice.text, voice.originals).result()
        extra = _independent_extra(db, hall, shift, voice)
        if extra is not None:
            line.update(extra)
        by_seat[voice.seat].append(line)
    return {seat: sorted(lines, key=lambda line: line['sequence']) for seat, lines in by_seat.items()}
