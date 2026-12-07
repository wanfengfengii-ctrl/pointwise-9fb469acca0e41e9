from desk.voice_log import read_voice_line


def trace_roots(db, hall, prompt_id):
    """沿每条实用出处追到普通实叫，返回去重后的普通实叫根号元组。"""
    roots = []
    pending = [prompt_id]
    seen = set()
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        seen.add(current)
        line = read_voice_line(db, hall, current)
        if line is None:
            continue
        if not line.originals:
            if current not in roots:
                roots.append(current)
        else:
            pending.extend(line.originals)
    return tuple(roots)


def root_set(db, hall, prompt_id):
    return frozenset(trace_roots(db, hall, prompt_id))
