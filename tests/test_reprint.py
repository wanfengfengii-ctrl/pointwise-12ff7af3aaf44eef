from contextlib import closing

from desk.briefs import store_seat_briefs
from release.editions import register_booklet
from release.storage import open_database, write_transaction
from tests.support import SavedSheet, WorkbenchCase, running_workbench


def _page_map(view):
    return {item['quote']: item['page'] for item in view['pages']}


class ReprintTests(WorkbenchCase):
    def _conditional_slip(self):
        first = self.open_sample_round()
        left = self.sheet('left')
        right = self.sheet('right')
        conditional = self.revise(self.reprint_grid_rows('conditional'))
        answer = self.apply_reprint(conditional)
        return first, conditional, left, right, answer['slip']

    def _reprint_form(self, slip, left, right, seat='left', page=3, left_page=2, right_page=4):
        return {
            'book': self.book,
            'slip': slip['id'],
            'left_option': left.choice(left_page).value,
            'right_option': right.choice(right_page).value,
            'seat': seat,
            'page': page,
        }

    def test_conditional_slip_round_trip(self):
        first, conditional, left, right, slip = self._conditional_slip()
        self.assertEqual(slip['book'], self.book)
        self.assertEqual(slip['issued_revision'], conditional)
        self.assertEqual(slip['policy'], 'all')
        self.assertEqual(self.current()['revision_id'], conditional)
        groups = {(group['left_option'], group['right_option']): group for group in slip['groups']}
        self.assertEqual(len(groups), 4)
        pending = groups[(left.choice(2).value, right.choice(4).value)]
        self.assertFalse(pending['direct'])
        self.assertEqual(
            pending['actions'],
            [
                {'seat': 'left', 'quote': 'A', 'page': 3},
                {'seat': 'right', 'quote': 'B', 'page': 5},
            ],
        )
        for combo in ((2, 5), (3, 4), (3, 5)):
            group = groups[(left.choice(combo[0]).value, right.choice(combo[1]).value)]
            self.assertTrue(group['direct'])
            self.assertEqual(group['actions'], [])
        self.assertEqual(self.report(left, 2)['status'], 'accepted')
        self.assertEqual(self.report(right, 4)['status'], 'accepted')
        waiting = self.bind(status=409)
        self.assertIn('实补', waiting['reason'])
        self.assertEqual(self.scalar('SELECT count(*) FROM fixed_editions'), 0)
        form = self._reprint_form(slip, left, right)
        answer = self.reprint_return(form)
        self.assertEqual(answer['status'], 'accepted')
        receipt = answer['receipt']
        self.assertEqual(
            {key: receipt[key] for key in ('slip', 'left_option', 'right_option', 'seat', 'quote', 'page')},
            {
                'slip': slip['id'], 'left_option': left.choice(2).value,
                'right_option': right.choice(4).value, 'seat': 'left', 'quote': 'A', 'page': 3,
            },
        )
        repeated = self.reprint_return(form)
        self.assertEqual(repeated['status'], 'repeated')
        self.assertEqual(repeated['receipt'], receipt)
        changed = self.reprint_return(self._reprint_form(slip, left, right, seat='right', page=5), status=409)
        self.assertEqual(changed['status'], 'already_reported')
        self.assertEqual(changed['receipt'], receipt)
        bound = self.bind()
        view = self.read(bound['edition'])
        self.assertEqual(view['revision'], conditional)
        self.assertTrue(view['verified'])
        self.assertEqual(_page_map(view), {'A': 3, 'B': 4, 'C': 2})
        self.assertEqual(view['slip'], slip)
        self.assertEqual(view['receipt'], receipt)
        self.assertEqual(
            [(item['seat'], item['quote'], item['page'], item['sheet']) for item in view['original_prints']],
            [('left', 'A', 2, left.number), ('right', 'B', 4, right.number)],
        )
        citations = {item['seat']: item for item in view['citations']}
        self.assertEqual(
            citations['left'],
            {'seat': 'left', 'reprint_receipt': receipt['id'], 'quote': 'A', 'page': 3},
        )
        self.assertEqual(citations['right']['page'], 4)
        self.assertEqual(citations['right']['sheet'], right.number)
        html = self.read(bound['edition'], html=True)
        self.assertIn('两笔原印', html)
        self.assertIn(f'实补执 #{receipt["id"]}', html)
        self.assertIn('两席索引均与正文相符', html)
        self.scenario(
            'r1.conditional_reprint',
            {'first_revision': first, 'candidate': conditional,
             'reported': [left.choice(2).value, right.choice(4).value],
             'reprint': {'seat': 'left', 'quote': 'A', 'page': 3}},
            {'slip_issued': True, 'bind_before_reprint': False, 'verified': True},
            {'slip_issued': slip['issued_revision'] == conditional,
             'bind_before_reprint': 'edition' in waiting, 'verified': view['verified']},
            {'pages': {'A': 3, 'B': 4, 'C': 2}, 'receipt_seat': 'left'},
            {'pages': _page_map(view), 'receipt_seat': receipt['seat']},
            ['release/reprints.py', 'release/binding.py', 'release/editions.py', 'reading/proof.py'],
            '左席 A→2、右席 B→4 同报时 C 无页可排，凭补印联将左席索引补到第 3 页后成册。',
        )

    def test_two_reprints_rejected(self):
        first = self.open_sample_round()
        left = self.sheet('left')
        right = self.sheet('right')
        candidate = self.revise(self.reprint_grid_rows('two_reprints'))
        denied = self.apply_reprint(candidate, status=409)
        self.assertEqual(
            denied['blocked'],
            {'left_option': left.choice(2).value, 'right_option': right.choice(4).value},
        )
        self.assertIn('无法凭两张原印或一张补印纸成册', denied['reason'])
        self.assertEqual(self.current()['revision_id'], first)
        self.assertEqual(self.scalar('SELECT count(*) FROM reprint_slips'), 0)
        self.assertEqual(self.report(left, 3)['status'], 'accepted')
        self.assertEqual(self.report(right, 5)['status'], 'accepted')
        self.assertEqual(_page_map(self.bind()), {'A': 3, 'B': 5, 'C': 1})

    def test_slip_application_preconditions(self):
        first = self.open_sample_round()
        conditional = self.revise(self.reprint_grid_rows('conditional'))
        no_sheets = self.apply_reprint(conditional, status=409)
        self.assertIn('纸单', no_sheets['reason'])
        left = self.sheet('left')
        one_sheet = self.apply_reprint(conditional, status=409)
        self.assertIn('纸单', one_sheet['reason'])
        right = self.sheet('right')
        self.request('/reprint-slip', form={'book': 'nowhere', 'revision': conditional}, status=404)
        self.request('/reprint-slip', form={'book': self.book, 'revision': 9999}, status=404)
        slip = self.apply_reprint(conditional)['slip']
        duplicate = self.apply_reprint(conditional, status=409)
        self.assertIn('已签发', duplicate['reason'])
        self.assertEqual(self.scalar('SELECT count(*) FROM reprint_slips'), 1)
        self.reprint_slip(slip['id'] + 100, status=404)
        self.assertEqual(self.report(left, 3)['status'], 'accepted')
        self.assertEqual(self.report(right, 5)['status'], 'accepted')
        self.bind()
        fixed = self.apply_reprint(conditional, status=409)
        self.assertIn('已固定成册', fixed['reason'])
        self.assertEqual(self.current()['revision_id'], conditional)
        self.assertNotEqual(self.current()['revision_id'], first)

    def test_reprint_return_rejections(self):
        _, _, left, right, slip = self._conditional_slip()
        form = self._reprint_form(slip, left, right)
        early = self.reprint_return(form, status=409)
        self.assertEqual(early['status'], 'not_reported')
        self.report(left, 2)
        self.assertEqual(self.reprint_return(form, status=409)['status'], 'not_reported')
        self.report(right, 4)
        self.request('/reprint-return', form=dict(form, book='nowhere'), status=404)
        self.reprint_return(dict(form, slip=slip['id'] + 100), status=404)
        wrong_group = self.reprint_return(
            self._reprint_form(slip, left, right, left_page=3), status=409,
        )
        self.assertEqual(wrong_group['status'], 'wrong_group')
        swapped = self.reprint_return(
            dict(form, left_option=form['right_option'], right_option=form['left_option']), status=409,
        )
        self.assertEqual(swapped['status'], 'wrong_group')
        same_page = self.reprint_return(self._reprint_form(slip, left, right, page=2), status=409)
        self.assertEqual(same_page['status'], 'not_permitted')
        other_seat = self.reprint_return(self._reprint_form(slip, left, right, seat='right', page=4), status=409)
        self.assertEqual(other_seat['status'], 'not_permitted')
        off_grid = self.reprint_return(self._reprint_form(slip, left, right, page=9), status=409)
        self.assertEqual(off_grid['status'], 'not_permitted')
        self.assertEqual(self.scalar('SELECT count(*) FROM reprint_receipts'), 0)
        for bad in (
            dict(form, seat='middle'), dict(form, page='abc'), dict(form, page='0'),
            dict(form, slip='x'), {key: value for key, value in form.items() if key != 'seat'},
            dict(form, extra='1'),
        ):
            with self.subTest(bad=bad):
                self.reprint_return(bad, status=400)
        answer = self.reprint_return(form)
        self.assertEqual(answer['status'], 'accepted')
        self.assertEqual(self.reprint_return(form)['receipt'], answer['receipt'])

    def test_direct_group_binds_without_receipt(self):
        _, conditional, left, right, slip = self._conditional_slip()
        self.report(left, 2)
        self.report(right, 5)
        attempt = self.reprint_return(self._reprint_form(slip, left, right, right_page=5), status=409)
        self.assertEqual(attempt['status'], 'not_permitted')
        bound = self.bind()
        view = self.read(bound['edition'])
        self.assertEqual(view['revision'], conditional)
        self.assertTrue(view['verified'])
        self.assertEqual(_page_map(view), {'A': 2, 'B': 5, 'C': 4})
        self.assertEqual(view['slip']['id'], slip['id'])
        self.assertIsNone(view['receipt'])
        self.assertEqual(
            [(item['seat'], item['quote'], item['page']) for item in view['citations']],
            [('left', 'A', 2), ('right', 'B', 5)],
        )
        self.assertEqual(
            [(item['seat'], item['quote'], item['page']) for item in view['original_prints']],
            [('left', 'A', 2), ('right', 'B', 5)],
        )

    def test_amend_honors_slip_permissions(self):
        _, conditional, left, right, slip = self._conditional_slip()
        cuts_right_action = self.revise(self.reprint_grid_rows('c_page_2'))
        denied = self.amend(cuts_right_action, status=409)
        self.assertEqual(denied['current'], conditional)
        self.assertEqual(denied['blocked'], [{'quote': 'A', 'page': 2}, {'quote': 'B', 'page': 5}])
        cuts_left_action = self.revise(self.reprint_grid_rows('c_page_4'))
        denied_left = self.amend(cuts_left_action, status=409)
        self.assertEqual(denied_left['blocked'], [{'quote': 'A', 'page': 3}, {'quote': 'B', 'page': 4}])
        roomier = self.revise('A\t2,3\t过河先听铃。\nB\t4,5\t收摊后才点灯。\nC\t2,4,6\t录于榆桥社区口述史馆。')
        self.assertEqual(self.amend(roomier)['current'], roomier)
        self.report(left, 2)
        self.report(right, 4)
        receipt = self.reprint_return(self._reprint_form(slip, left, right))['receipt']
        view = self.read(self.bind()['edition'])
        self.assertEqual(view['revision'], roomier)
        self.assertTrue(view['verified'])
        self.assertEqual((view['receipt']['id'], view['receipt']['page']), (receipt['id'], 3))
        self.assertEqual((view['pages'][1]['quote'], view['pages'][1]['page']), ('A', 3))

    def test_amend_ignores_excluded_groups(self):
        _, conditional, left, right, _ = self._conditional_slip()
        self.report(left, 3)
        narrowed = self.revise('A\t3\t过河先听铃。\nB\t4,5\t收摊后才点灯。\nC\t2,4\t录于榆桥社区口述史馆。')
        self.assertEqual(self.amend(narrowed)['current'], narrowed)
        too_narrow = self.revise('A\t3\t甲\nB\t4\t乙\nC\t2\t丙')
        self.assertEqual(self.amend(too_narrow, status=409)['current'], narrowed)
        self.report(right, 5)
        view = self.read(self.bind()['edition'])
        self.assertTrue(view['verified'])
        self.assertEqual(_page_map(view), {'A': 3, 'B': 5, 'C': 2})
        self.assertIsNone(view['receipt'])

    def test_slip_page_and_restart(self):
        _, _, left, right, slip = self._conditional_slip()
        page = self.reprint_slip(slip['id'], html=True)
        self.assertIn('policy=all', page)
        self.assertIn('须补一席索引', page)
        self.assertIn(left.choice(2).value, page)
        saved = SavedSheet(page)
        self.assertEqual(saved.hidden, {'book': self.book, 'slip': str(slip['id'])})
        fetched = self.reprint_slip(slip['id'])
        self.assertEqual(fetched['slip'], slip)
        self.assertIsNone(fetched['receipt'])
        self.report(left, 2)
        self.report(right, 4)
        receipt = self.reprint_return(self._reprint_form(slip, left, right))['receipt']
        self.assertEqual(self.reprint_slip(slip['id'])['receipt'], receipt)
        bound = self.bind()
        with running_workbench(self.database) as new_port:
            previous, self.port = self.port, new_port
            try:
                again = self.reprint_slip(slip['id'])
                self.assertEqual(again['receipt'], receipt)
                view = self.read(bound['edition'])
            finally:
                self.port = previous
        self.assertEqual(again['slip'], slip)
        self.assertTrue(view['verified'])
        self.assertEqual(view['receipt'], receipt)
        self.assertEqual(view['slip'], slip)

    def test_plain_round_has_no_reprint_parts(self):
        bound, _, _ = self.complete_sample_round()
        view = self.read(bound['edition'])
        self.assertIsNone(view['slip'])
        self.assertIsNone(view['receipt'])
        self.assertIsNone(view['original_prints'])
        html = self.read(bound['edition'], html=True)
        self.assertNotIn('补印联', html)

    def test_same_seat_multiple_actions(self):
        first = self.revise('A\t2\t甲\nB\t3\t乙\nC\t1\t丙')
        self.amend(first)
        left = self.sheet('left')
        right = self.sheet('right')
        candidate = self.revise('A\t2,4,5\t甲\nB\t3\t乙\nC\t2\t丙')
        slip = self.apply_reprint(candidate)['slip']
        self.assertEqual(len(slip['groups']), 1)
        group = slip['groups'][0]
        self.assertFalse(group['direct'])
        self.assertEqual(
            group['actions'],
            [
                {'seat': 'left', 'quote': 'A', 'page': 4},
                {'seat': 'left', 'quote': 'A', 'page': 5},
            ],
        )
        self.report(left, 2)
        self.report(right, 3)
        self.bind(status=409)
        form = {
            'book': self.book, 'slip': slip['id'],
            'left_option': left.choice(2).value, 'right_option': right.choice(3).value,
            'seat': 'left', 'page': 5,
        }
        receipt = self.reprint_return(form)['receipt']
        self.assertEqual(receipt['page'], 5)
        view = self.read(self.bind()['edition'])
        self.assertTrue(view['verified'])
        self.assertEqual(_page_map(view), {'A': 5, 'B': 3, 'C': 2})

    def test_cross_book_slip_rejected(self):
        _, _, left, right, slip = self._conditional_slip()
        with closing(open_database(self.database)) as db:
            with write_transaction(db):
                register_booklet(db, 'yuqiao-02', '邻册')
                store_seat_briefs(db, 'yuqiao-02', {'left': 'A', 'right': 'B'})
        self.report(left, 2)
        self.report(right, 4)
        form = self._reprint_form(slip, left, right)
        foreign = self.reprint_return(dict(form, book='yuqiao-02'), status=409)
        self.assertEqual(foreign['status'], 'wrong_slip')
        self.assertIsNone(foreign['receipt'])
        self.assertEqual(self.reprint_return(form)['status'], 'accepted')

    def test_next_round_after_reprint(self):
        _, _, left, right, slip = self._conditional_slip()
        self.report(left, 2)
        self.report(right, 4)
        self.reprint_return(self._reprint_form(slip, left, right))
        bound = self.bind()
        old_view = self.read(bound['edition'])
        nxt = self.revise('A\t8,10\t新稿甲\nB\t9\t新稿乙')
        self.assertEqual(self.amend(nxt)['round'], bound['round'] + 1)
        new_left, new_right = self.sheet('left'), self.sheet('right')
        self.assertNotEqual(new_left.number, left.number)
        self.report(new_left, 10)
        self.report(new_right, 9)
        view = self.read(self.bind()['edition'])
        self.assertIsNone(view['slip'])
        self.assertTrue(view['verified'])
        self.assertEqual(_page_map(view), {'A': 10, 'B': 9})
        self.assertEqual(self.read(bound['edition']), old_view)
