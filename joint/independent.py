import json

from desk.storage import BusinessError, nonempty
from desk.voice_log import read_voice_line
from handover.roster import read_shift
from joint.orders import assign_joint_sources, create_joint_order
from joint.roots import root_set, trace_roots

BASIS_POLICY = 'at_call'


def _candidate_shape(candidates):
    if (not isinstance(candidates, list) or len(candidates) != 2
            or any(not isinstance(side, list) or not 1 <= len(side) <= 2 for side in candidates)):
        raise BusinessError('invalid_candidates_shape', 400)
    sides = []
    for side in candidates:
        group = []
        for prompt_id in side:
            group.append(nonempty(prompt_id, 'candidates'))
        sides.append(tuple(group))
    return tuple(sides)


def _candidate_line(db, hall, prompt_id, shift):
    line = read_voice_line(db, hall, prompt_id)
    if line is None:
        raise BusinessError('unknown_candidate', 404)
    if line.shift != shift:
        raise BusinessError('candidate_from_closed_shift')
    return line


def validate_candidates(db, hall, candidates, shift):
    """候选须已在当前班实叫，同侧正文逐字相同；返回两组候选号。"""
    groups = _candidate_shape(candidates)
    validated = []
    for group in groups:
        lines = [_candidate_line(db, hall, prompt_id, shift) for prompt_id in group]
        if any(line.text != lines[0].text for line in lines[1:]):
            raise BusinessError('same_side_text_mismatch')
        validated.append(group)
    return tuple(validated)


def read_exclusion(db, hall, shift):
    row = db.execute('''SELECT op_id, shift, prompt_id FROM basis_exclusions
                        WHERE hall = ? AND shift = ?''', (hall, shift)).fetchone()
    return dict(row) if row is not None else None


def excluded_roots(db, hall, shift):
    exclusion = read_exclusion(db, hall, shift)
    if exclusion is None:
        return frozenset()
    return frozenset(trace_roots(db, hall, exclusion['prompt_id']))


def select_pair(db, hall, groups, shift):
    """左组优先、再按右组次序，取首个根号互斥且未命中排除的对。"""
    blocked = excluded_roots(db, hall, shift)
    left_roots = {prompt_id: root_set(db, hall, prompt_id) for prompt_id in groups[0]}
    right_roots = {prompt_id: root_set(db, hall, prompt_id) for prompt_id in groups[1]}
    for left in groups[0]:
        for right in groups[1]:
            if left_roots[left].isdisjoint(right_roots[right]) \
                    and not (left_roots[left] | right_roots[right]) & blocked:
                return left, right
    return None


def _store_independent(db, hall, order_id, seat, shift, groups):
    db.execute('''INSERT INTO independent_orders(hall, joint_id, seat, shift, candidates, basis_policy)
                  VALUES (?, ?, ?, ?, ?, ?)''',
               (hall, order_id, seat, shift, json.dumps(groups, ensure_ascii=False),
                BASIS_POLICY))


def read_independent_order(db, hall, joint_id):
    row = db.execute('''SELECT joint_id, seat, shift, candidates, basis_policy, exclusion_op
                        FROM independent_orders WHERE hall = ? AND joint_id = ?''',
                     (hall, joint_id)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result['candidates'] = tuple(tuple(side) for side in json.loads(result['candidates']))
    return result


def open_at_call_joint(db, hall, seat, op_id, groups, shift):
    order = create_joint_order(db, hall, op_id, seat, (), kind='independent', shift=shift)
    _store_independent(db, hall, op_id, seat, shift, groups)
    return order


def resolve_at_call_pair(db, hall, order_info):
    shift = order_info['shift']
    chosen = select_pair(db, hall, order_info['candidates'], shift)
    if chosen is None:
        return None
    assign_joint_sources(db, hall, order_info['joint_id'], chosen)
    return chosen


def exclude_example(db, hall, shift, op_id, prompt_id):
    nonempty(shift, 'shift')
    nonempty(op_id, 'op_id')
    nonempty(prompt_id, 'prompt_id')
    previous = db.execute('SELECT op_id, shift, prompt_id FROM basis_exclusions WHERE hall = ? AND op_id = ?',
                          (hall, op_id)).fetchone()
    if previous is not None:
        if dict(previous) != {'op_id': op_id, 'shift': shift, 'prompt_id': prompt_id}:
            raise BusinessError('exclusion_parameters_changed')
        return {'status': 'excluded', 'shift': shift, 'op_id': op_id, 'prompt_id': prompt_id}

    target_shift = read_shift(db, hall, shift)
    if target_shift['state'] != 'current':
        raise BusinessError('shift_closed_to_exclusions')
    order_info = db.execute('''SELECT joint_id FROM independent_orders WHERE hall = ? AND shift = ?''',
                            (hall, shift)).fetchone()
    if order_info is None:
        raise BusinessError('independent_order_not_opened')
    if read_exclusion(db, hall, shift) is not None:
        raise BusinessError('exclusion_already_recorded')
    line = read_voice_line(db, hall, prompt_id)
    if line is None:
        raise BusinessError('unknown_ordinary_prompt', 404)
    if line.shift != shift or line.originals:
        raise BusinessError('prompt_not_ordinary_in_shift')
    independent = read_independent_order(db, hall, order_info['joint_id'])
    roots = root_set(db, hall, prompt_id)
    if not any(roots & root_set(db, hall, candidate)
               for group in independent['candidates'] for candidate in group):
        raise BusinessError('prompt_not_a_candidate_root')
    db.execute('''INSERT INTO basis_exclusions(hall, op_id, shift, prompt_id)
                  VALUES (?, ?, ?, ?)''', (hall, op_id, shift, prompt_id))
    db.execute('UPDATE independent_orders SET exclusion_op = ? WHERE hall = ? AND joint_id = ?',
               (op_id, hall, independent['joint_id']))
    return {'status': 'excluded', 'shift': shift, 'op_id': op_id, 'prompt_id': prompt_id}
