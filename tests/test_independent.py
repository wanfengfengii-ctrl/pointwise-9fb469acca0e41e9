from tests.support import RehearsalCase


class IndependentBasesTests(RehearsalCase):
    def _prepare(self):
        for prompt_id, text in [('A', '灯亮'), ('D', '灯亮'), ('E', '灯亮'),
                                ('B', '入场'), ('C', '换位')]:
            self.call(prompt_id, '甲', text=text)
        for prompt_id, parents in [('Q1', ['A', 'B']), ('Q2', ['E', 'B']),
                                   ('R1', ['A', 'C']), ('R2', ['D', 'C'])]:
            self.status('opened', 'open_joint', seat='乙', op_id=prompt_id, originals=parents)
            self.status('called', 'call', seat='乙', op_id='say-' + prompt_id, joint_id=prompt_id)
            self.status('called', 'report', resource='joint', op_id=prompt_id)

    def _open(self):
        return self.status('opened', 'open_joint', seat='乙', op_id='J',
                           candidates=[['Q1', 'Q2'], ['R1', 'R2']])

    def test_open_shape_and_policy(self):
        self._prepare()
        # 形状/字段组合错误 -> 400
        self.status('rejected', 'open_joint', seat='乙', op_id='bad1', candidates=[['Q1']])
        self.status('rejected', 'open_joint', seat='乙', op_id='bad2',
                    candidates=[['Q1'], ['R1']], originals=['Q1', 'R1'])
        # 未知候选 -> 404；共根无合格对 -> 409
        self.status('not_found', 'open_joint', seat='乙', op_id='unk',
                    candidates=[['missing'], ['R1']])
        self.status('rejected', 'open_joint', seat='乙', op_id='np',
                    candidates=[['Q1'], ['R1']])
        opened = self._open()
        self.assertEqual(opened['basis_policy'], 'at_call')
        self.assertEqual(opened['originals'], [])
        self.assertEqual(opened['candidates'], [['Q1', 'Q2'], ['R1', 'R2']])
        self.assertEqual(opened['shift'], 'S1')
        # 每班一张独立单
        self.status('rejected', 'open_joint', seat='乙', op_id='second',
                    candidates=[['Q1', 'Q2'], ['R1', 'R2']])
        # 同号同参复领、改参拒绝
        self.assertEqual(self._open(), opened)
        self.status('rejected', 'open_joint', seat='乙', op_id='J',
                    candidates=[['Q1'], ['R1', 'R2']])

    def test_same_side_text_mismatch(self):
        self._prepare()
        self.call('F', '甲', text='异文')
        self.status('rejected', 'open_joint', seat='乙', op_id='txt',
                    candidates=[['Q1'], ['R1', 'F']])

    def test_at_call_reselects_after_exclusion(self):
        self._prepare()
        self._open()
        self.status('excluded', 'exclude_example', shift='S1', op_id='omit-D', prompt_id='D')
        receipt = self.status('called', 'call', seat='乙', op_id='say-J', joint_id='J')
        self.assertEqual(receipt['originals'], ['Q2', 'R1'])
        self.assertEqual(receipt['sequence'], 5)
        self.assertEqual(receipt['text'], '灯亮\n入场\n灯亮\n换位')
        self.cut()
        self.status('called', 'report', resource='joint', op_id='J')
        book = self.issue()
        row = [line for line in book['lines']['乙'] if line['prompt_id'] == 'J'][0]
        self.assertEqual(row['root_originals'], [['B', 'E'], ['A', 'C']])
        self.assertIs(row['teaching_qualified'], True)
        self.assertIsNone(row['excluded_prompt_id'])
        # 普通实叫行保持原格式
        ordinary = [line for line in book['lines']['甲'] if line['prompt_id'] == 'A'][0]
        self.assertEqual(set(ordinary), {'prompt_id', 'sequence', 'text', 'originals'})

    def test_exclusion_after_call_only_disqualifies_teaching(self):
        self._prepare()
        self._open()
        receipt = self.status('called', 'call', seat='乙', op_id='say-J', joint_id='J')
        self.assertEqual(receipt['originals'], ['Q1', 'R2'])
        self.status('excluded', 'exclude_example', shift='S1', op_id='omit-D', prompt_id='D')
        # 已叫事实与首执保持
        self.assertEqual(self.status('called', 'call', seat='乙', op_id='say-J', joint_id='J'),
                         receipt)
        # 每班一次排除
        self.status('rejected', 'exclude_example', shift='S1', op_id='omit-E', prompt_id='E')
        self.cut()
        self.status('called', 'report', resource='joint', op_id='J')
        book = self.issue()
        row = [line for line in book['lines']['乙'] if line['prompt_id'] == 'J'][0]
        self.assertEqual(row['root_originals'], [['A', 'B'], ['C', 'D']])
        self.assertIs(row['teaching_qualified'], False)
        self.assertEqual(row['excluded_prompt_id'], 'D')

    def test_no_pair_at_first_call_rejects_without_sequence(self):
        self.call('A', '甲', text='灯亮')
        self.call('B', '乙', text='入场')
        self.call('C', '甲', text='换位')
        self.call('D', '甲', text='灯亮')
        self.status('opened', 'open_joint', seat='乙', op_id='Q1', originals=['A', 'B'])
        self.status('called', 'call', seat='乙', op_id='say-Q1', joint_id='Q1')
        self.status('called', 'report', resource='joint', op_id='Q1')
        self.status('opened', 'open_joint', seat='乙', op_id='R2', originals=['D', 'C'])
        self.status('called', 'call', seat='乙', op_id='say-R2', joint_id='R2')
        self.status('called', 'report', resource='joint', op_id='R2')
        self.status('opened', 'open_joint', seat='乙', op_id='K',
                    candidates=[['Q1'], ['R2']])
        self.status('excluded', 'exclude_example', shift='S1', op_id='omit-A', prompt_id='A')
        self.status('rejected', 'call', seat='乙', op_id='say-K', joint_id='K')
        # 失格首叫不增席序：乙席已有 B=1、Q1=2、R2=3，下一普通叫 N=4
        later = self.call('N', '乙', text='新词')
        self.assertEqual((later['shift'], later['sequence']), ('S1', 4))
        uncalled = self.status('uncalled', 'settle_joint', joint_id='K')
        self.assertEqual(uncalled['originals'], [])

    def test_exclusion_rules_and_replay(self):
        self._prepare()
        self._open()
        # 非任何候选之根的普通实叫 -> 409；未知实叫 -> 404；同号改参 -> 409
        self.call('F', '甲', text='无关词')
        self.status('rejected', 'exclude_example', shift='S1', op_id='bad-root', prompt_id='F')
        self.status('not_found', 'exclude_example', shift='S1', op_id='missing', prompt_id='ZZ')
        exclusion = self.status('excluded', 'exclude_example', shift='S1',
                                op_id='omit-D', prompt_id='D')
        self.assertEqual(exclusion, {'status': 'excluded', 'shift': 'S1',
                                     'op_id': 'omit-D', 'prompt_id': 'D'})
        self.status('rejected', 'exclude_example', shift='S1', op_id='omit-D', prompt_id='E')
        # 交班后新排除拒绝
        self.cut()
        self.status('rejected', 'exclude_example', shift='S1', op_id='late', prompt_id='E')
        # 重开后同号同参复领
        self.reopen()
        self.assertEqual(self.status('excluded', 'exclude_example', shift='S1',
                                     op_id='omit-D', prompt_id='D'), exclusion)
