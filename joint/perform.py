from desk.original_receipt import store_original_receipt
from desk.storage import BusinessError
from desk.voice_log import append_voice_line
from joint.independent import read_independent_order, resolve_at_call_pair
from joint.orders import read_joint_order, transition_joint_order
from joint.parents import compose_joint_text, resolve_parents
from joint.settle import read_joint_outcome


def _perform_independent(db, hall, order, request):
    info = read_independent_order(db, hall, order.joint_id)
    # 首次实叫才在原候选中按左组优先、右组次序重选合格对。
    pair = resolve_at_call_pair(db, hall, info)
    if pair is None:
        raise BusinessError('no_eligible_basis_pair')
    order = read_joint_order(db, hall, order.joint_id)
    parents = resolve_parents(db, hall, pair)
    if parents is None or parents.shift != order.shift:
        raise BusinessError('basis_unverified')
    line = append_voice_line(db, hall, order.joint_id, order.shift, order.seat,
                             compose_joint_text(parents), pair)
    receipt = store_original_receipt(db, hall, request.op_id, line)
    transition_joint_order(db, hall, order, 'called', shift=order.shift, terminal_op=receipt.op_id)
    return receipt.result()


def perform_joint(db, hall, request):
    order = read_joint_order(db, hall, request.joint_id)
    if order is None:
        raise BusinessError('unknown_joint', 404)
    if order.seat != request.seat:
        raise BusinessError('wrong_joint_seat')
    if order.state != 'open':
        return read_joint_outcome(db, hall, order)

    if order.is_independent:
        return _perform_independent(db, hall, order, request)

    parents = resolve_parents(db, hall, order.originals)
    if parents is None or parents.shift != order.shift:
        return {**order.result('pending'), 'reason': 'originals_unverified'}
    line = append_voice_line(db, hall, order.joint_id, order.shift, order.seat,
                             compose_joint_text(parents), parents.originals)
    receipt = store_original_receipt(db, hall, request.op_id, line)
    transition_joint_order(db, hall, order, 'called', shift=parents.shift, terminal_op=receipt.op_id)
    return receipt.result()
