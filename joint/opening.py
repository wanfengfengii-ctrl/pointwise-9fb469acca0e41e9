from desk.requests import read_call_request
from desk.storage import BusinessError, nonempty, valid_seat
from handover.roster import read_current_shift
from joint.independent import (BASIS_POLICY, open_at_call_joint, read_independent_order,
                               select_pair, validate_candidates)
from joint.orders import create_joint_order, read_joint_order, transition_joint_order
from joint.parents import resolve_parents


def _replay_independent(order, groups, shift):
    return {'status': 'opened', 'joint_id': order.joint_id, 'seat': order.seat, 'shift': shift,
            'candidates': [list(side) for side in groups], 'basis_policy': BASIS_POLICY,
            'originals': list(order.originals)}


def open_joint(db, hall, seat, op_id, originals=None, candidates=None):
    valid_seat(seat)
    nonempty(op_id, 'op_id')
    if (originals is None) == (candidates is None):
        raise BusinessError('choose_originals_or_candidates', 400)

    if candidates is not None:
        return _open_independent(db, hall, seat, op_id, candidates)
    return _open_ordinary(db, hall, seat, op_id, originals)


def _open_ordinary(db, hall, seat, op_id, originals):
    if not isinstance(originals, list) or len(originals) != 2:
        raise BusinessError('two_originals_required', 400)
    originals = tuple(nonempty(prompt_id, 'originals') for prompt_id in originals)
    if originals[0] == originals[1] or op_id in originals:
        raise BusinessError('distinct_originals_required')

    order = read_joint_order(db, hall, op_id)
    if order is not None:
        if order.is_independent or (order.seat, order.originals) != (seat, originals):
            raise BusinessError('joint_parameters_changed')
        if order.state != 'waiting':
            return order.result('opened')
    else:
        other = read_call_request(db, hall, op_id)
        if other is not None and other.joint_id is None:
            raise BusinessError('prompt_identity_already_reserved')
        order = create_joint_order(db, hall, op_id, seat, originals)

    parents = resolve_parents(db, hall, originals)
    if parents is None:
        return {**order.result('pending'), 'reason': 'originals_unverified'}
    if parents.shift != read_current_shift(db, hall)['shift']:
        raise BusinessError('source_shift_closed_to_new_joints')
    order = transition_joint_order(db, hall, order, 'open', shift=parents.shift)
    return order.result('opened')


def _open_independent(db, hall, seat, op_id, candidates):
    existing = read_joint_order(db, hall, op_id)
    if existing is not None:
        if not existing.is_independent:
            raise BusinessError('joint_parameters_changed')
        info = read_independent_order(db, hall, op_id)
        if info is None or info['seat'] != seat:
            raise BusinessError('joint_parameters_changed')
        if _candidate_lists(info['candidates']) != candidates:
            raise BusinessError('joint_parameters_changed')
        # 开单确认独立于后续排除与实叫：at_call 开单时 originals 恒为空数组。
        return {'status': 'opened', 'joint_id': existing.joint_id, 'seat': info['seat'],
                'shift': info['shift'], 'candidates': [list(side) for side in info['candidates']],
                'basis_policy': info['basis_policy'], 'originals': []}
    other = read_call_request(db, hall, op_id)
    if other is not None and other.joint_id is None:
        raise BusinessError('prompt_identity_already_reserved')
    shift = read_current_shift(db, hall)['shift']
    groups = validate_candidates(db, hall, candidates, shift)
    if db.execute('SELECT 1 FROM independent_orders WHERE hall = ? AND shift = ?',
                  (hall, shift)).fetchone() is not None:
        raise BusinessError('independent_order_already_opened')
    # 开单时也要有合格对；at_call 暂不固化出处，留待首次实叫重新选取。
    if select_pair(db, hall, groups, shift) is None:
        raise BusinessError('no_eligible_basis_pair')
    order = open_at_call_joint(db, hall, seat, op_id, groups, shift)
    opened_order = transition_joint_order(db, hall, order, 'open', shift=shift)
    return _replay_independent(opened_order, groups, shift)


def _candidate_lists(groups):
    return [list(side) for side in groups]
