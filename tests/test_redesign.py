import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import csv
import hashlib
import sqlite3
from contextlib import closing
import unittest
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, time
from unittest.mock import patch

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit
from accounts.account_storage import AccountStorage, RequestError, password_hash
from main import HouseholdGoodsWindow

PASSWORD='Пароль для проверки CSV 2026'

class SQLiteAccountsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.storage=AccountStorage(self.root/'accounts.sqlite3')

    def register(self,email='one@example.test'):
        return self.storage.request('/register',data={'email':email,'password':PASSWORD})[1]['token']

    def entries(self,token):
        return self.storage.request('/history',token=token)[1]['entries']

    def test_sqlite_registration_login_and_arbitrary_snapshot_roundtrip(self):
        token=self.register()
        snapshot={'empty':'','quoted':'";\t\nТекст','frequency':60,'archive-key':7}
        details='Многострочный; "результат"\n9 мл < 10 мл'
        self.storage.request('/history',token=token,data={'product':'Гель','action':'Расчёт расхода','details':details,'snapshot':snapshot})
        reopened=AccountStorage(self.root/'accounts.sqlite3')
        token2=reopened.request('/login',data={'email':'ONE@example.test','password':PASSWORD})[1]['token']
        entry=reopened.request('/history',token=token2)[1]['entries'][0]
        self.assertEqual(entry['details'],details);self.assertEqual(entry['snapshot'],snapshot)
        self.assertTrue(self.storage.path.is_file())
        self.assertFalse(list(self.root.glob('*.csv')))
        self.assertFalse(list(self.root.glob('*.json')))
        with closing(sqlite3.connect(self.storage.path)) as db:
            digest, = db.execute('SELECT password_hash FROM users').fetchone()
            self.assertEqual(len(digest), 32)
            self.assertNotEqual(digest, PASSWORD.encode())
            tokens = db.execute('SELECT token_hash FROM sessions').fetchall()
            self.assertIn((hashlib.sha256(token.encode()).digest(),), tokens)

    def test_deletion_is_owned_durable_and_leaves_other_records(self):
        first=self.register();second=self.register('two@example.test')
        for token,title in [(first,'Один'),(first,'Два'),(second,'Чужой')]:
            self.storage.request('/history',token=token,data={'product':title,'action':'Прогноз','details':'9 мл'})
        victim=self.entries(first)[0]['id'];foreign=self.entries(second)[0]['id']
        before=(self.entries(first), self.entries(second))
        with self.assertRaises(RequestError):self.storage.request('/history/delete',token=first,data={'entry_id':foreign})
        self.assertEqual((self.entries(first), self.entries(second)),before)
        self.storage.request('/history/delete',token=first,data={'entry_id':victim})
        reopened=AccountStorage(self.root/'accounts.sqlite3')
        self.assertEqual(len(reopened.request('/history',token=first)[1]['entries']),1)
        self.assertEqual(len(self.entries(second)),1)
        self.assertNotIn(victim,[r['id'] for r in self.entries(first)])
        with self.assertRaises(RequestError):self.storage.request('/history/delete',token=first,data={'entry_id':victim})

    def test_upgrade_combines_old_database_and_csv_without_restoring_deleted_entries(self):
        old = AccountStorage(self.storage.path)
        data = {'email': 'old@example.test', 'password': PASSWORD}
        token = old.request('/register', data=data)[1]['token']
        for product in ('Архив', 'Удалено'):
            old.request('/history', token=token, data={
                'product': product, 'action': 'Оценка эффективности', 'snapshot': {'tests': 10}
            })
        with closing(sqlite3.connect(old.path)) as db, db:
            db.execute('PRAGMA user_version=0')
            uid, salt = db.execute('SELECT id, salt FROM users').fetchone()
            owner = f'legacy:{uid}:{salt.hex()}'
            victim, = db.execute('SELECT max(id) FROM history').fetchone()
        with (self.root/'history_deleted.csv').open('w', newline='') as stream:
            csv.writer(stream, delimiter=';').writerows([['owner','entry_id'], [owner, victim]])
        with (self.root/'history.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            csv.writer(stream, delimiter=';').writerows([
                ['id','owner','created_at','product','action','details','snapshot_present','parameters'],
                [-1, owner, '2025-01-02', 'Гель', 'Расход', '9 мл', 1, 'частота\tint\t60\r\n'],
                [-2, f'legacy:{uid}:bad', '2025-01-03', 'Чужая', 'Расход', '', 0, ''],
            ])
        entries = self.entries(token)
        self.assertEqual({e['product']: e['snapshot'] for e in entries},
                         {'Архив': {'tests': 10}, 'Гель': {'частота': 60}})
        for entry in entries:
            self.storage.request('/history/delete', token=token, data={'entry_id': entry['id']})
        self.assertEqual(AccountStorage(old.path).request('/history', token=token)[1]['entries'], [])

    def test_csv_user_session_and_recovery_migrate_only_once(self):
        data = {'email': 'csv@example.test', 'password': PASSWORD}
        owner = 'csv:' + '1' * 32
        token, code, salt = 'a' * 43, 'b' * 32, os.urandom(16)
        files = {
            'accounts': [['id', 'email', 'salt', 'password_hash'],
                         [owner, data['email'], salt.hex(), password_hash(PASSWORD, salt).hex()]],
            'sessions': [['token_hash', 'owner', 'expires_at'],
                         [hashlib.sha256(token.encode()).hexdigest(), owner, int(time()) + 600]],
            'recovery': [['owner', 'code_hash'], [owner, hashlib.sha256(code.encode()).hexdigest()]],
            'history': [['id','owner','created_at','product','action','details','snapshot_present','parameters'],
                        [-5, owner, '2026-01-01', 'Гель', 'Прогноз', '9 мл;\n10 мл', 1,
                         'product\tstr\t"Текст;\t""\n"\r\nempty\tstr\t\r\nfrequency\tint\t60\r\n']],
        }
        for name, rows in files.items():
            with (self.root / (name + '.csv')).open('w', encoding='utf-8-sig', newline='') as stream:
                csv.writer(stream, delimiter=';').writerows(rows)
        original = {p: p.read_bytes() for p in self.root.glob('*.csv')}
        entry, = self.entries(token)
        self.assertEqual(entry['details'], '9 мл;\n10 мл')
        self.assertEqual(entry['snapshot'], {'product': 'Текст;\t"\n', 'empty': '', 'frequency': 60})
        self.storage.request('/login', data=data)
        updated = dict(data, password=PASSWORD + '2')
        self.storage.request('/recover', data=dict(updated, code=code))
        reopened = AccountStorage(self.storage.path)
        with self.assertRaises(RequestError):
            reopened.request('/recover', data=dict(data, code=code))
        with self.assertRaises(RequestError):
            self.entries(token)
        new_token = reopened.request('/login', data=updated)[1]['token']
        self.assertEqual(self.entries(new_token), [entry])
        reopened.request('/delete', data=updated, token=new_token)
        with self.assertRaises(RequestError):
            AccountStorage(self.storage.path).request('/login', data=data)
        self.assertEqual({p: p.read_bytes() for p in original}, original)

    def test_failed_csv_upgrade_rolls_back_and_can_be_retried(self):
        old = AccountStorage(self.storage.path)
        old.initialize()
        with closing(sqlite3.connect(old.path)) as db, db:
            db.execute('PRAGMA user_version=0')
            db.execute('ALTER TABLE history DROP COLUMN snapshot')
        (self.root / 'accounts.csv').write_text(
            'id;email;salt;password_hash\ncsv:1;test@example.test;' + 'aa'*16 + ';' + 'bb'*32 + '\n'
        )
        history = self.root / 'history.csv'
        history.write_text('broken\n')
        with self.assertRaises(RequestError) as failure:
            self.storage.initialize()
        self.assertEqual(failure.exception.status, 503)
        with closing(sqlite3.connect(old.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM users').fetchone()[0], 0)
        history.write_text('id;owner;created_at;product;action;details;snapshot_present;parameters\n')
        self.storage.initialize()
        with closing(sqlite3.connect(old.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM users').fetchone()[0], 1)
            self.assertIn('snapshot', [r[1] for r in db.execute('PRAGMA table_info(history)')])

    def test_failed_write_does_not_remove_record(self):
        token=self.register()
        self.storage.request('/history',token=token,data={'product':'Гель','action':'Прогноз'})
        victim=self.entries(token)[0]['id']
        with closing(sqlite3.connect(self.storage.path)) as db, db:
            db.execute("CREATE TRIGGER stop_delete BEFORE DELETE ON history "
                       "BEGIN SELECT RAISE(ABORT, 'blocked'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.storage.request('/history/delete', token=token, data={'entry_id': victim})
        with self.assertRaises(sqlite3.IntegrityError):
            self.storage.request('/delete', token=token, data={'email': 'one@example.test', 'password': PASSWORD})
        self.assertEqual(self.entries(token)[0]['id'],victim)

    def test_replaced_legacy_file_cannot_reuse_another_accounts_local_id(self):
        original=AccountStorage(self.root/'accounts.sqlite3')
        original.request('/register',data={'email':'old@example.test','password':PASSWORD})
        token=self.storage.request('/login',data={'email':'old@example.test','password':PASSWORD})[1]['token']
        replacement=AccountStorage(self.root/'replacement.sqlite3')
        other_token=replacement.request('/register',data={'email':'other@example.test','password':PASSWORD})[1]['token']
        replacement.request('/history',token=other_token,data={'product':'Чужая запись','action':'Прогноз'})
        replacement.path.replace(original.path)
        with self.assertRaises(RequestError) as failure:self.entries(token)
        self.assertEqual(failure.exception.status,401)

    def test_logout_revokes_token_and_validation_is_preserved(self):
        with self.assertRaises(RequestError):self.storage.request('/register',data={'email':'bad','password':PASSWORD})
        with self.assertRaises(RequestError):self.storage.request('/register',data={'email':'ok@example.test','password':'short'})
        token=self.register()
        self.storage.request('/logout',token=token,data={})
        with self.assertRaises(RequestError):self.entries(token)

    def test_password_change_and_one_time_recovery(self):
        request = self.storage.request
        first = self.register()
        original = {'email': 'one@example.test', 'password': PASSWORD}
        second = request('/login', data=original)[1]['token']
        request('/history', token=first, data={'action': 'Прогноз', 'product': 'Гель'})
        changed = dict(original, password=PASSWORD + '2')
        with self.assertRaises(RequestError):
            request('/change', token=first, data=dict(changed, current='wrong'))
        request('/change', token=first, data=dict(changed, current=PASSWORD))
        for token in (first, second):
            with self.assertRaises(RequestError):
                self.entries(token)
        with self.assertRaises(RequestError):
            request('/login', data=original)
        token = request('/login', data=changed)[1]['token']
        old = request('/code', token=token, data=changed)[1]['code']
        code = request('/code', token=token, data=changed)[1]['code']
        with closing(sqlite3.connect(self.storage.path)) as db:
            digest, = db.execute('SELECT code_hash FROM recovery').fetchone()
            self.assertEqual(digest, hashlib.sha256(code.encode()).digest())
        with self.assertRaises(RequestError):
            request('/recover', data=dict(original, code=old))
        request('/recover', data=dict(original, code=code))
        with self.assertRaises(RequestError):
            request('/recover', data=dict(changed, code=code))
        with self.assertRaises(RequestError):
            self.entries(token)
        self.assertEqual(len(self.entries(request('/login', data=original)[1]['token'])), 1)

    def test_delete_requires_password_and_only_removes_owner(self):
        request = self.storage.request
        token = self.register()
        other = self.register('two@example.test')
        for session in (token, other):
            request('/history', token=session, data={'action': 'Прогноз', 'product': 'Гель'})
        data = {'email': 'one@example.test', 'password': PASSWORD}
        for wrong in [dict(data, password='wrong'), dict(data, email='two@example.test')]:
            with self.assertRaises(RequestError):
                request('/delete', data=wrong, token=token)
        self.assertEqual(len(self.entries(token)), 1)
        request('/code', token=token, data=data)
        request('/delete', token=token, data=data)
        with closing(sqlite3.connect(self.storage.path)) as db:
            self.assertEqual(db.execute('SELECT * FROM recovery').fetchall(), [])
            self.assertEqual(db.execute('SELECT count(*) FROM history').fetchone()[0], 1)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(len(self.entries(other)), 1)
        with self.assertRaises(RequestError):
            self.entries(token)
        with self.assertRaises(RequestError):
            request('/login', data=data)
        self.assertEqual(self.entries(self.register()), [])

    def test_legacy_change_preserves_history_until_explicit_deletion(self):
        legacy = AccountStorage(self.root / 'accounts.sqlite3')
        data = {'email': 'old@example.test', 'password': PASSWORD}
        first = legacy.request('/register', data=data)[1]['token']
        legacy.request('/history', token=first, data={'action': 'Расход', 'product': 'Гель'})
        request = self.storage.request
        token = request('/login', data=data)[1]['token']
        updated = dict(data, password=PASSWORD + '2')
        request('/change', token=token, data=dict(updated, current=PASSWORD))
        token = request('/login', data=updated)[1]['token']
        self.assertEqual(len(self.entries(token)), 1)
        request('/delete', token=token, data=updated)
        with self.assertRaises(RequestError):
            request('/login', data=updated)

class RedesignInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.window=HouseholdGoodsWindow(state_path=Path(self.tmp.name)/'workspace.json')
        self.window.show();self.app.processEvents()
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.account.finish_pending_jobs)
        self.account=self.window.account

    def wait(self,condition):
        deadline=monotonic()+5
        while not condition() and monotonic()<deadline:QTest.qWait(20)
        self.assertTrue(condition())

    def test_guest_auth_visibility_and_independent_password_controls(self):
        self.window.sectionList.setCurrentRow(4)
        self.assertFalse(self.window.accountButton.isEnabled())
        self.window.presentation.account_menu.open_menu()
        self.assertFalse(self.window.presentation.account_menu.menu.isVisible())
        self.assertFalse(self.window.accountSignedInPage.isVisible())
        self.assertTrue(self.window.accountGuestPage.isVisible())
        self.assertFalse(self.window.guestIllustration.pixmap().isNull())
        self.assertTrue(self.window.accountButton.renderer.isValid())
        self.window.openRegisterButton.click()
        dialog=self.account.auth_dialog
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.scrim.isVisible())
        dialog.passwordInput.setText(PASSWORD);dialog.passwordConfirmInput.setText('другой пароль')
        dialog.password_actions[0].trigger()
        self.assertEqual(dialog.passwordInput.echoMode(),QLineEdit.EchoMode.Normal)
        self.assertEqual(dialog.passwordConfirmInput.echoMode(),QLineEdit.EchoMode.Password)
        dialog.emailInput.setText('ok@example.test');dialog.submitButton.click()
        self.assertEqual(dialog.accountStatus.text(),'Пароли не совпадают.')
        self.assertIsNone(self.account.token)
        dialog.reject();self.app.processEvents()
        self.assertIsNone(self.account.auth_dialog)
        self.assertFalse(any(w.isVisible() for w in self.window.findChildren(type(dialog.scrim))))

    def test_cancelled_auth_callback_cannot_sign_in_and_revokes_unused_token(self):
        self.account.open_auth('login');dialog=self.account.auth_dialog
        dialog.emailInput.setText('test@example.test');dialog.passwordInput.setText(PASSWORD)
        with patch.object(self.account,'send') as send:
            dialog.submitButton.click();callback=send.call_args.args[1]
            dialog.reject();self.app.processEvents()
            callback(200,{'token':'A'*43,'email':'test@example.test'},'')
            self.assertIsNone(self.account.token)
            self.assertEqual(send.call_args.args[0],'/logout')

    def test_measurement_gutter_does_not_change_raw_input_and_forecast_uses_exact_days(self):
        w=self.window;raw='8,5\n9\n9,5\n8\n10\n'*30
        w.productInput.setText('Гель');w.packageInput.setText('900');w.packagePriceInput.setText('254,99');w.measurementsInput.setPlainText(raw)
        w.check_usage(record=False)
        self.assertEqual(w.measurementsInput.toPlainText(),raw)
        self.assertEqual(w.sampleCountValue.text(),'150')
        w.frequencyInput.setValue(60);w.frequencyPeriod.setCurrentText('в месяц');w.show_forecast(record=False)
        self.assertEqual(w.forecastGraphPreview.remaining[15],Fraction(639))
        self.assertEqual(w.forecastGraphPreview.remaining[30],Fraction(369))
        w.sectionList.setCurrentRow(2);self.app.processEvents()
        graph=w.forecastGraphPreview;r=graph.plot_rect()
        QTest.mouseMove(graph,QPoint(round(r.left()+r.width()/2),round(r.center().y())))
        self.assertEqual(graph.hover_day,15)

    def test_measurement_paste_equivalent_and_undo_preserve_plain_values(self):
        from PyQt6.QtGui import QTextCursor
        editor=self.window.measurementsInput
        editor.setPlainText('8,5\n9')
        editor.moveCursor(QTextCursor.MoveOperation.End)
        editor.insertPlainText('\n10\n9.5')
        self.assertEqual(editor.toPlainText(),'8,5\n9\n10\n9.5')
        editor.undo()
        self.assertEqual(editor.toPlainText(),'8,5\n9')
        editor.clear();editor.insertPlainText('2\n3')
        self.assertEqual(editor.toPlainText(),'2\n3')

    def test_account_menu_requires_explicit_logout_and_closes_outside(self):
        from PyQt6.QtCore import QPoint
        self.account.token='A'*43;self.account.show_session()
        manager=self.window.presentation.account_menu
        self.window.accountButton.click()
        self.assertTrue(manager.menu.isVisible())
        self.assertEqual([a.text() for a in manager.menu.actions()], [
            'Сменить пароль', 'Код восстановления', 'Удалить аккаунт', 'Выйти из аккаунта',
        ])
        self.assertTrue(all(a.icon().isNull() and not a.isSeparator() for a in manager.menu.actions()))
        self.assertEqual(self.account.token,'A'*43)
        bridge=self.window.accountButton.mapToGlobal(QPoint(10,31))
        with patch('gui.presentation.QCursor.pos',return_value=bridge):manager.close_if_outside()
        self.assertTrue(manager.menu.isVisible())
        with patch('gui.presentation.QCursor.pos',return_value=QPoint(-10000,-10000)):manager.close_if_outside()
        self.assertFalse(manager.menu.isVisible())
        with patch.object(self.account,'send'):
            manager.menu.actions()[-1].trigger()
        self.assertIsNone(self.account.token)
        self.assertFalse(self.window.accountButton.isEnabled())

    def test_context_menu_targets_hit_row_and_ignores_blank_space_under_filter(self):
        # Открываем вкладку до установки тестового сеанса, чтобы фоновое чтение
        # не заменило подготовленные строки ответом о недействительном токене.
        w = self.window
        w.sectionList.setCurrentRow(4)
        self.account.token='test-token'
        self.account.show_session()
        self.account.show_history([{'id':i,'product':title,'action':'Прогноз','details':'совпадение' if i!=2 else 'нет'} for i,title in [(1,'Первый'),(2,'Скрытый'),(3,'Третий')]])
        w.historySearchInput.setText('совпадение');w.historyTable.selectRow(0);self.app.processEvents()
        index=w.historyTable.model().index(2,1);pos=w.historyTable.visualRect(index).center()
        with patch('accounts.account_client.QMenu.exec',new=lambda menu,_pos:menu.actions()[0].trigger()),patch.object(self.account,'confirm_delete') as confirm:
            self.account.show_history_menu(pos)
            self.assertEqual(confirm.call_args.args[0].entry_id,3)
        with patch('accounts.account_client.QMenu.exec') as popup:
            self.account.show_history_menu(QPoint(2,w.historyTable.viewport().height()-2))
            popup.assert_not_called()

    def test_confirm_cancel_then_delete_preserves_search_and_survives_reopen(self):
        storage=self.account.storage
        token=storage.request('/register',data={'email':'delete@example.test','password':PASSWORD})[1]['token']
        for title in ['Оставить','Удалить']:
            storage.request('/history',token=token,data={'product':title,'action':'Прогноз','details':'совпадение'})
        self.account.token=token;self.account.show_session();self.account.show_history(storage.request('/history',token=token)[1]['entries'])
        self.window.sectionList.setCurrentRow(4);self.window.historySearchInput.setText('совпадение');self.window.historyTable.selectRow(0)
        victim=self.account.selected_record()
        self.account.confirm_delete(victim)
        dialog=next(d for d in self.window.findChildren(QDialog) if d.isVisible() and d.windowTitle()=='Удаление записи')
        self.assertTrue(dialog.cancelDeleteButton.isDefault())
        self.assertEqual((dialog.confirmDeleteButton.text(), dialog.cancelDeleteButton.text()), ('Да', 'Отмена'))
        dialog.cancelDeleteButton.click()
        self.assertEqual(len(storage.request('/history',token=token)[1]['entries']),2)
        self.account.confirm_delete(victim)
        dialog=next(d for d in self.window.findChildren(QDialog) if d.isVisible() and d.windowTitle()=='Удаление записи')
        dialog.confirmDeleteButton.click()
        self.wait(lambda:len(self.account.account_rows)==1 and not self.account.deleting)
        self.assertEqual(self.window.historySearchInput.text(),'совпадение')
        self.assertIsNone(self.account.selected_record())
        self.assertFalse(self.window.openHistoryButton.isEnabled())
        reopened=AccountStorage(Path(self.tmp.name)/'accounts.sqlite3')
        self.assertNotIn(victim.entry_id,[r['id'] for r in reopened.request('/history',token=token)[1]['entries']])

    def test_long_store_expands_price_row(self):
        from decimal import Decimal
        from core.workspace_state import Offer
        w = self.window
        w.offers.append(Offer('МагазинБезПробелов' * 4, Decimal('500'), Decimal('100'), 'Гель'))
        w.update_offers_table()
        self.app.processEvents()
        self.assertGreater(w.offersTable.rowHeight(0), 60)

    def test_forecast_full_width_and_graph_scaling(self):
        w = self.window
        w.sectionList.setCurrentRow(2)
        for width, height in [(690, 640), (1040, 800)]:
            w.resize(width, height)
            self.app.processEvents()
            self.assertEqual(w.forecastTable.width(), w.forecastOfferSelector.width())
            self.assertEqual(w.forecastPageScroll.horizontalScrollBar().maximum(), 0)
        self.assertGreater(w.forecastGraphPreview.height(), 220)

    def test_forecast_bounds_axis_and_excessive_measurement(self):
        from PyQt6.QtGui import QFontMetrics
        w = self.window
        w.sectionList.setCurrentRow(2)
        w.productInput.setText('Гель')
        w.packagePriceInput.setText('200')
        w.frequencyPeriod.setCurrentText('в год')
        w.frequencyInput.setValue(365)
        w.packageInput.setText('100000')
        w.measurementsInput.setPlainText('10000\n20000')
        w.show_forecast(record=False)
        self.assertIn('5–10 дн.', w.forecastDurationCaption.text())
        self.assertIn('6 дн.', w.durationValue.text())
        graph = w.forecastGraphPreview
        metrics = QFontMetrics(graph.axis_font())
        self.assertGreaterEqual(graph.plot_rect().left() - 10, max(map(metrics.horizontalAdvance, graph.axis_labels())))
        w.packageInput.setText('100')
        w.measurementsInput.setPlainText('150')
        w.show_forecast(record=False)
        self.assertIn('не должен превышать', w.forecastHint.text())
        self.assertEqual(w.durationValue.text(), '—')
        w.measurementsInput.setPlainText('40')
        w.show_forecast(record=False)
        self.assertEqual(graph.remaining[:5], [100, 60, 20, 0, 0])

    def test_concentration_range_and_long_component(self):
        from core.composition_analysis import analyze_components
        w = self.window
        w.sectionList.setCurrentRow(3)
        text = '5% или более, но менее 15% анионные ПАВ, натрия хлорид, комплексообразователь'
        parts, _ = analyze_components(text)
        self.assertEqual([c.name for c in parts], ['анионные ПАВ', 'натрия хлорид', 'комплексообразователь'])
        self.assertEqual(parts[0].concentration, '5% или более, но менее 15%')
        self.assertEqual(parts[1].category, 'functional')
        self.assertEqual(parts[2].category, 'functional')
        other, _ = analyze_components('ПАВ 0,5% или более, но менее 5%, вода')
        self.assertEqual([c.name for c in other], ['ПАВ', 'вода'])
        w.compositionInput.setPlainText(text + ', ' + 'длинноеназвание' * 10)
        w.analyze_composition(record=False)
        self.app.processEvents()
        self.assertEqual(w.compositionTable.item(2, 0).toolTip(), parts[2].name)
        self.assertGreater(w.compositionTable.rowHeight(3), 100)

    def test_account_management_dialogs(self):
        from PyQt6.QtWidgets import QDialogButtonBox
        w = self.window
        w.sectionList.setCurrentRow(4)
        account = self.account
        account.open_auth('register')
        d = account.auth_dialog
        d.emailInput.setText('ui@example.test')
        d.passwordInput.setText(PASSWORD)
        d.passwordConfirmInput.setText(PASSWORD)
        d.submitButton.click()
        self.wait(lambda: account.token is not None)
        self.assertTrue(w.accountButton.isEnabled())
        self.assertFalse(hasattr(w, "manageAccountButton"))
        change, issue, delete, logout = w.presentation.account_menu.menu.actions()
        change.trigger()
        d = account.auth_dialog
        d.extraInput.setText(PASSWORD)
        d.passwordInput.setText(PASSWORD + '2')
        d.passwordConfirmInput.setText(PASSWORD + '2')
        d.submitButton.click()
        self.wait(lambda: account.token is None)
        account.auth_dialog.passwordInput.setText(PASSWORD + '2')
        account.auth_dialog.submitButton.click()
        self.wait(lambda: account.token is not None)
        issue.trigger()
        account.auth_dialog.passwordInput.setText(PASSWORD + '2')
        account.auth_dialog.submitButton.click()
        self.wait(lambda: account.auth_dialog is None and self.app.activeModalWidget() is not None)
        self.assertEqual(self.app.activeModalWidget().windowTitle(), 'Код восстановления')
        box = self.app.activeModalWidget()
        field = box.findChild(QLineEdit)
        self.assertTrue(field.isReadOnly())
        buttons = box.findChild(QDialogButtonBox)
        copy_button = next(b for b in buttons.buttons() if b.text() == 'Скопировать код')
        copy_button.click()
        code = self.app.clipboard().text()
        self.assertEqual(code, field.text())
        self.assertEqual(copy_button.text(), 'Скопировано')
        self.assertTrue(box.isVisible())
        buttons.button(QDialogButtonBox.StandardButton.Close).click()
        logout.trigger()
        account.open_auth('login')
        account.auth_dialog.forgotButton.click()
        d = account.auth_dialog
        d.extraInput.setText(code)
        d.passwordInput.setText(PASSWORD)
        d.passwordConfirmInput.setText(PASSWORD)
        d.submitButton.click()
        self.wait(lambda: account.auth_dialog is not d)
        account.auth_dialog.passwordInput.setText(PASSWORD)
        account.auth_dialog.submitButton.click()
        self.wait(lambda: account.token is not None)
        delete.trigger()
        account.auth_dialog.reject()
        self.assertIsNotNone(account.token)
        delete.trigger()
        account.auth_dialog.passwordInput.setText(PASSWORD)
        account.auth_dialog.submitButton.click()
        self.wait(lambda: account.token is None)
        self.assertFalse(w.accountButton.isEnabled())
        self.assertFalse(w.presentation.account_menu.menu.isEnabled())
        with closing(sqlite3.connect(account.storage.path)) as db:
            self.assertEqual(db.execute('SELECT * FROM users').fetchall(), [])
