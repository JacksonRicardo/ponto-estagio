import json
import tempfile
import uuid
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook, Workbook
from .calendar import national_holidays
from .exports import sheet_pdf, sheet_xlsx
from .forms import InternForm, SignedUploadForm, WorkplaceForm
from .models import Correction, Holiday, Intern, MonthlySheet, Organization, Punch, SheetSubmission, Workplace
from .services import add_correction, build_report, close_month, distance, register_punch, review_punch, review_sheet, submit_sheet

TZ = ZoneInfo('America/Sao_Paulo')
NOW = datetime(2026, 11, 24, 8, 0, tzinfo=TZ)


class ClockTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(name='Instituição Teste', document='00.000.000/0001-00')
        cls.place = Workplace.objects.create(organization=cls.org, name='Unidade', address='Rua Teste, 1',
            city='Natal', state='RN', latitude=-5.79, longitude=-35.20, radius_m=200, max_accuracy_m=100)
        cls.manager = get_user_model().objects.create_user('gestor', is_staff=True, password='TesteSeguro!84')
        cls.user = get_user_model().objects.create_user('ana', password='TesteSeguro!84')
        cls.intern = Intern.objects.create(user=cls.user, name='Ana Teste', registration='001', department='Suporte',
            workplace=cls.place, start_date=date(2026, 1, 1))
        cls.other_user = get_user_model().objects.create_user('bia', password='TesteSeguro!84')
        cls.other = Intern.objects.create(user=cls.other_user, name='Bia', registration='002', department='Labs',
            workplace=cls.place, start_date=date(2026, 1, 1))

    def punch(self, kind='entry', moment=NOW, **kwargs):
        data = dict(kind=kind, latitude=-5.79, longitude=-35.20, accuracy=15, request_id=uuid.uuid4())
        data.update(kwargs)
        with patch('django.utils.timezone.now', return_value=moment):
            return register_punch(self.intern, **data)

    def full_day(self):
        return [self.punch(kind, NOW+timedelta(hours=hours)) for kind, hours in
                [('entry', 0), ('exit', 6)]]

    def legacy_day(self):
        for kind, hours in [('entry', 0), ('break_out', 3), ('break_in', 4), ('exit', 7)]:
            Punch.objects.create(intern=self.intern, day=NOW.date(), kind=kind,
                timestamp=NOW+timedelta(hours=hours), latitude=-5.79, longitude=-35.20,
                accuracy_m=15, distance_m=0, workplace=self.place,
                location_snapshot={'has_break': True})

    def test_distance(self):
        self.assertEqual(distance(-5, -35, -5, -35), 0)
        self.assertAlmostEqual(distance(0, 0, 0, 1), 111195, delta=5)

    def test_normal_punch_server_time_and_snapshot(self):
        p = self.punch()
        self.assertEqual(p.timestamp, NOW)
        self.assertEqual(p.day, date(2026, 11, 24))
        self.assertEqual(p.distance_m, 0)
        self.assertEqual(p.location_snapshot['name'], 'Unidade')

    def test_punch_json_confirms_saved_record_and_duplicate(self):
        self.client.force_login(self.user)
        data = {'kind': 'entry', 'latitude': -5.79, 'longitude': -35.20,
                'accuracy': 15, 'request_id': str(uuid.uuid4())}
        with patch('django.utils.timezone.now', return_value=NOW):
            response = self.client.post(reverse('punch'), data, HTTP_ACCEPT='application/json')
            repeated = self.client.post(reverse('punch'), data, HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        self.assertEqual(response.json()['redirect_url'], reverse('dashboard'))
        self.assertIn('08:00:00', response.json()['message'])
        self.assertTrue(repeated.json()['ok'])
        self.assertEqual(Punch.objects.filter(intern=self.intern).count(), 1)

    def test_punch_json_outside_location_is_saved_pending(self):
        self.client.force_login(self.user)
        with patch('django.utils.timezone.now', return_value=NOW):
            response = self.client.post(reverse('punch'), {
                'kind': 'entry', 'latitude': -6, 'longitude': -35.20,
                'accuracy': 15, 'request_id': str(uuid.uuid4()),
            }, HTTP_ACCEPT='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        self.assertTrue(response.json()['pending_review'])
        self.assertIn('aguardando aprovação', response.json()['message'])
        self.assertEqual(Punch.objects.get().review_status, Punch.ReviewStatus.PENDING)

    def test_outside_radius(self):
        record = self.punch(latitude=-6)
        self.assertTrue(record.pending_review)
        self.assertGreater(record.distance_m, self.place.radius_m)
        self.assertEqual(record.latitude, -6)

    def test_bad_precision(self):
        with self.assertRaisesMessage(ValidationError, 'Precisão insuficiente'):
            self.punch(accuracy=101)

    def test_non_finite_or_invalid_coordinates(self):
        for values in [dict(latitude='NaN'), dict(longitude='inf'), dict(accuracy='nan'),
                       dict(latitude=91), dict(longitude=-181), dict(accuracy=0), dict(latitude=None)]:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.punch(**values)

    def test_sequence_and_duplicate(self):
        with self.assertRaisesMessage(ValidationError, 'Sequência'):
            self.punch('exit')
        self.punch()
        with self.assertRaises(ValidationError):
            self.punch(moment=NOW+timedelta(minutes=5))

    def test_idempotency(self):
        token = uuid.uuid4()
        first = self.punch(request_id=token)
        second = self.punch(request_id=token)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Punch.objects.count(), 1)

    def test_minimum_interval(self):
        self.punch()
        with self.assertRaisesMessage(ValidationError, '30 segundos'):
            self.punch('exit', NOW+timedelta(seconds=15))

    def test_weekend_national_and_local_holidays(self):
        for day in [datetime(2026, 11, 28, 8, tzinfo=TZ), datetime(2026, 11, 20, 8, tzinfo=TZ)]:
            with self.subTest(day=day), self.assertRaisesMessage(ValidationError, 'Batidas bloqueadas'):
                self.punch(moment=day)
        Holiday.objects.create(name='Local', date=NOW.date(), workplace=self.place)
        with self.assertRaisesMessage(ValidationError, 'Batidas bloqueadas'):
            self.punch()

    def test_holiday_scope(self):
        place = Workplace.objects.create(organization=self.org, name='Outra', address='Rua 2', city='Mossoró', latitude=-5, longitude=-35)
        Holiday.objects.create(name='Só outra unidade', date=NOW.date(), workplace=place)
        self.assertIsNotNone(self.punch())

    def test_inactive_or_outside_contract(self):
        self.intern.end_date = date(2026, 11, 1)
        self.intern.save()
        with self.assertRaisesMessage(ValidationError, 'vínculo'):
            self.punch()
        self.intern.end_date = None
        self.intern.active = False
        self.intern.save()
        with self.assertRaisesMessage(ValidationError, 'inativo'):
            self.punch()

    def test_work_minutes_discount_break_and_no_future_deficit(self):
        self.legacy_day()
        with patch('django.utils.timezone.now', return_value=NOW+timedelta(hours=8)):
            report = build_report(self.intern, 2026, 11)
        row = report['rows'][23]
        self.assertEqual(row['worked'], '06:00')
        self.assertEqual(row['status'], 'Registrado')
        self.assertEqual(report['pending'], 0)
        self.assertEqual(report['rows'][24]['expected'], '00:00')

    def test_without_break(self):
        self.intern.has_break = False
        self.intern.save()
        self.punch()
        self.punch('exit', NOW+timedelta(hours=6))
        self.assertEqual(build_report(self.intern, 2026, 11)['total'], '06:00')

    def test_entry_exit_with_legacy_break_setting(self):
        self.assertTrue(self.intern.has_break)
        self.full_day()
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['rows'][23]['worked'], '06:00')
        self.assertFalse(report['rows'][23]['pending'])
        self.assertFalse(self.intern.punches.first().location_snapshot['has_break'])
        with self.assertRaises(ValidationError):
            self.punch('break_out', NOW+timedelta(hours=7))

    def test_four_hour_workday(self):
        self.intern.daily_minutes = 240
        self.intern.save()
        self.punch()
        self.punch('exit', NOW+timedelta(hours=4))
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['rows'][23]['worked'], '04:00')
        self.assertEqual(report['rows'][23]['expected'], '04:00')
        self.assertEqual(report['daily_hours'], 4)

    def test_started_legacy_break_can_be_finished(self):
        self.legacy_day()
        self.intern.punches.filter(kind__in=['break_in', 'exit']).delete()
        self.assertTrue(build_report(self.intern, 2026, 11)['rows'][23]['pending'])
        self.punch('break_in', NOW+timedelta(hours=4))
        self.punch('exit', NOW+timedelta(hours=7))
        self.assertEqual(build_report(self.intern, 2026, 11)['rows'][23]['worked'], '06:00')

    def test_form_has_exclusive_hour_choices_and_no_break_setting(self):
        from django import forms
        form = InternForm(instance=self.intern)
        self.assertIsInstance(form.fields['daily_minutes'].widget, forms.RadioSelect)
        self.assertNotIn('has_break', form.fields)
        data = {'name': self.intern.name, 'registration': '001', 'username': 'ana',
                'kind': 'intern', 'role': 'Estagiário', 'department': 'Suporte', 'workplace': self.place.pk,
                'daily_minutes': 240, 'start_date': '2026-01-01', 'active': True}
        form = InternForm(data, instance=self.intern)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().daily_minutes, 240)
        data['daily_minutes'] = 300
        self.assertFalse(InternForm(data, instance=self.intern).is_valid())

    def test_leap_year_calendar(self):
        self.assertEqual(len(build_report(self.intern, 2028, 2)['rows']), 29)
        self.assertNotIn(date(2023, 11, 20), national_holidays(2023))
        self.assertIn(date(2026, 11, 20), national_holidays(2026))

    def test_permissions_across_profiles(self):
        self.client.force_login(self.user)
        for url in [reverse('report', args=[self.other.pk]), reverse('export', args=[self.other.pk, 'pdf']),
                    reverse('catalog', args=['estagiarios']), reverse('correction', args=[self.intern.pk])]:
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_pages_render_for_manager_and_intern(self):
        self.client.force_login(self.manager)
        urls = ['/', reverse('report', args=[self.intern.pk]), reverse('correction', args=[self.intern.pk]), '/senha/']
        for section in ['estagiarios', 'locais', 'feriados', 'instituicoes']:
            urls.extend([reverse('catalog', args=[section]), reverse('create', args=[section])])
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.client.force_login(self.user)
        for url in ['/', '/minha-folha/', '/senha/']:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_csrf_and_get_punch_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post('/bater-ponto/').status_code, 403)
        self.assertEqual(client.get('/bater-ponto/').status_code, 405)

    def test_invalid_period(self):
        self.client.force_login(self.user)
        for value in ['2026-13', 'foo', '0-0']:
            self.assertEqual(self.client.get('/minha-folha/', {'month': value}).status_code, 404)

    def test_adjustment_preserves_original_and_audits(self):
        original = self.punch()
        changed = NOW+timedelta(minutes=5)
        with patch('django.utils.timezone.now', return_value=NOW+timedelta(hours=8)):
            add_correction(self.intern, 'entry', changed, 'Ajuste confirmado com a supervisão', self.manager)
        original.refresh_from_db()
        self.assertEqual(original.timestamp, NOW)
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['rows'][23]['entry'], '08:05')
        location = report['rows'][23]['locations'][0]
        self.assertTrue(location['manual'])
        self.assertIsNone(location['latitude'])
        self.assertEqual(location['author'], 'gestor')

    def test_adjustment_order_and_future(self):
        self.full_day()
        with patch('django.utils.timezone.now', return_value=NOW+timedelta(hours=8)):
            with self.assertRaisesMessage(ValidationError, 'ordem'):
                add_correction(self.intern, 'entry', NOW+timedelta(hours=7), 'Justificativa detalhada', self.manager)
            with self.assertRaisesMessage(ValidationError, 'futuro'):
                add_correction(self.intern, 'exit', NOW+timedelta(days=1), 'Justificativa detalhada', self.manager)

    def test_close_pending_and_current_rejected(self):
        with patch('django.utils.timezone.now', return_value=NOW):
            with self.assertRaisesMessage(ValidationError, 'último dia'):
                close_month(self.intern, 2026, 11, self.manager)
        self.punch()
        with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 1, tzinfo=TZ)):
            with self.assertRaisesMessage(ValidationError, 'incompletas'):
                close_month(self.intern, 2026, 11, self.manager)

    def test_closed_sheet_snapshot_and_no_adjustments(self):
        self.full_day()
        with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 1, tzinfo=TZ)):
            sheet = close_month(self.intern, 2026, 11, self.manager)
            self.intern.name = 'Nome alterado'
            self.intern.save()
            sheet.refresh_from_db()
            self.assertEqual(sheet.snapshot['intern'], 'Ana Teste')
            self.assertEqual(len(sheet.digest), 64)
            with self.assertRaisesMessage(ValidationError, 'fechada'):
                add_correction(self.intern, 'entry', NOW, 'Justificativa detalhada', self.manager)

    def test_exports_are_files_and_escape_formulas(self):
        self.full_day()
        report = build_report(self.intern, 2026, 11)
        report['intern'] = '=HYPERLINK("https://example.com")'
        self.assertTrue(sheet_pdf(report).startswith(b'%PDF-'))
        book = load_workbook(BytesIO(sheet_xlsx(report)))
        self.assertEqual(book.active['A5'].data_type, 's')
        self.assertIn('Geolocalização', book.sheetnames)
        self.assertEqual(book['Geolocalização'].max_row, 3)
        self.client.force_login(self.user)
        for fmt in ['pdf', 'xlsx']:
            response = self.client.get(reverse('export', args=[self.intern.pk, fmt]), {'month': '2026-11'})
            self.assertEqual(response.status_code, 200)
            self.assertIn('attachment', response['Content-Disposition'])

    def test_upload_validation(self):
        for name, body in [('virus.exe', b'%PDF-foo'), ('falso.pdf', b'hello'), ('falso.png', b'hello')]:
            form = SignedUploadForm({'confirm': True}, {'file': SimpleUploadedFile(name, body)})
            self.assertFalse(form.is_valid(), name)
        file = SimpleUploadedFile('folha.pdf', sheet_pdf(build_report(self.intern, 2026, 11)))
        self.assertTrue(SignedUploadForm({'confirm': True}, {'file': file}).is_valid())

    def test_signed_upload_and_private_download(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 1, tzinfo=TZ)):
                sheet = close_month(self.intern, 2026, 11, self.manager)
            self.client.force_login(self.user)
            file = SimpleUploadedFile('assinada.pdf', sheet_pdf(sheet.snapshot, sheet.digest))
            response = self.client.post(reverse('report', args=[self.intern.pk])+'?month=2026-11', {'action':'upload', 'confirm':True, 'file':file})
            self.assertEqual(response.status_code, 302)
            submission = SheetSubmission.objects.get(intern=self.intern)
            self.assertEqual(submission.status, 'pending')
            self.assertEqual(submission.submitted_by, self.user)
            response = self.client.get(reverse('sheet_document_download', args=[submission.pk]))
            self.assertEqual(response.status_code, 200)
            response.close()
            self.client.force_login(self.other_user)
            self.assertEqual(self.client.get(reverse('sheet_document_download', args=[submission.pk])).status_code, 403)

    def test_import_is_explicit_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'source.xlsx'
            book = Workbook()
            book.active['B8'] = 'EMPREGADO(A): Pessoa Importada'
            book.active['H8'] = 'FUNÇÃO: Bolsista'
            book.active['B9'] = 'Setor: Labs'
            book.save(path)
            call_command('import_workbook', str(path), stdout=StringIO())
            self.assertFalse(Intern.objects.filter(name='Pessoa Importada').exists())
            for _ in range(2):
                call_command('import_workbook', str(path), apply=True, workplace=self.place.pk, start_date='2026-01-01', stdout=StringIO())
            imported = Intern.objects.get(name='Pessoa Importada')
            self.assertFalse(imported.active)
            self.assertFalse(imported.user.has_usable_password())

    def test_intern_form_creates_account_and_validates_dates(self):
        data = {'name':'Carla', 'registration':'003', 'username':'carla', 'password':'ExemploSeguro!478',
            'kind': 'scholar', 'role':'Bolsista', 'department':'Labs', 'workplace':self.place.pk, 'daily_minutes':360,
            'start_date':'2026-01-01', 'has_break':True, 'active':True}
        form = InternForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        obj = form.save()
        self.assertEqual(obj.kind, Intern.KIND_SCHOLAR)
        self.assertEqual(obj.get_kind_display(), 'Bolsista')
        self.assertTrue(obj.user.check_password(data['password']))
        data['end_date'] = '2025-01-01'
        self.assertFalse(InternForm(data).is_valid())

    def test_intern_form_kind_select_widget(self):
        from django import forms
        form = InternForm()
        self.assertIsInstance(form.fields['kind'].widget, forms.Select)
        choices = dict(form.fields['kind'].choices)
        self.assertEqual(choices['intern'], 'Estagiário(a)')
        self.assertEqual(choices['scholar'], 'Bolsista')

    def test_pdf_fits_single_page_and_only_intern_signature(self):
        import fitz
        Holiday.objects.create(name='Feriado Estadual de Teste', date=date(2026, 12, 8), workplace=self.place)
        # 31-day month without breaks and with breaks
        for with_breaks in (False, True):
            if with_breaks:
                Punch.objects.create(
                    intern=self.intern, day=date(2026, 12, 1), kind='break_out',
                    timestamp=datetime(2026, 12, 1, 12, 0, tzinfo=TZ),
                    latitude=-5.79, longitude=-35.20, accuracy_m=15, distance_m=0,
                    workplace=self.place, location_snapshot={'has_break': True},
                )
            report = build_report(self.intern, 2026, 12)
            pdf_bytes = sheet_pdf(report)
            doc = fitz.open(stream=pdf_bytes, filetype='pdf')
            self.assertEqual(len(doc), 1, f'PDF exceeded 1 page (with_breaks={with_breaks})')
            text = doc[0].get_text()
            self.assertIn('Assinatura do(a) estagiário(a)', text)
            self.assertNotIn('Assinatura', text.splitlines(), 'PDF table must not contain a signature column')
            self.assertNotIn('PRÉVIA', text.upper())
            self.assertNotIn('NÃO ASSINAR', text.upper())
            self.assertNotIn('responsável', text.lower())
            self.assertNotIn('supervisor', text.lower())
            self.assertIn('FERIADO', text)
            self.assertIn('Ponto não permitido', text)
            signature = doc[0].search_for('Assinatura do(a) estagiário(a)')[0]
            self.assertGreater(signature.y0, doc[0].rect.height - 130)
            self.assertLess(signature.y1, doc[0].rect.height - 60)
            totals = doc[0].search_for('TOTAL REALIZADO')[0]
            self.assertLess(totals.y1 + 25, signature.y0)
            gold = (1, 184 / 255, 77 / 255)
            gold_lines = [drawing for drawing in doc[0].get_drawings()
                          if drawing['rect'].width > doc[0].rect.width * .8
                          and drawing.get('color')
                          and all(abs(a-b) < .001 for a, b in zip(drawing['color'], gold))]
            self.assertEqual(len(gold_lines), 2, 'Header and totals separators must share the gold color')

        book = load_workbook(BytesIO(sheet_xlsx(build_report(self.intern, 2026, 12))))
        ws = book['Folha de ponto']
        all_values = ' '.join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
        self.assertIn('Assinatura do(a) estagiário(a)', all_values)
        self.assertNotIn('Responsável', all_values)
        self.assertIn('FERIADO', all_values)

    def test_holiday_highlight_in_dashboard_and_report(self):
        Holiday.objects.create(name='Dia de São Pedro', date=date(2026, 11, 24), workplace=self.place)
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=date(2026, 11, 24)):
            resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'FERIADO: Dia de São Pedro')
        self.assertContains(resp, 'não é permitido bater o ponto')
        self.assertNotContains(resp, 'data-punch-form')
        report_resp = self.client.get('/minha-folha/', {'month': '2026-11'})
        self.assertContains(report_resp, 'day-holiday')
        self.assertContains(report_resp, 'Dia de São Pedro — ponto não permitido')

    def test_admin_can_justify_forgotten_punch_via_view(self):
        self.client.force_login(self.manager)
        # Dia 23 com uma batida parcial já registrada (08:05) -> pré-preenchido no GET e ajustado tudo de uma vez no POST
        self.punch('entry', datetime(2026, 11, 23, 8, 5, tzinfo=TZ))
        with patch('django.utils.timezone.now', return_value=datetime(2026, 11, 25, 18, 0, tzinfo=TZ)):
            get_resp = self.client.get(reverse('correction', args=[self.intern.pk]), {'day': '2026-11-23'})
            self.assertEqual(get_resp.status_code, 200)
            self.assertContains(get_resp, '2026-11-23')
            self.assertContains(get_resp, '08:05')
            # Ajusta entrada, intervalo e saída em uma única requisição POST
            post_resp = self.client.post(reverse('correction', args=[self.intern.pk]), {
                'day': '2026-11-23',
                'entry': '08:00',
                'break_out': '12:00',
                'break_in': '13:00',
                'exit': '15:00',
                'reason': 'Estagiário esqueceu de registrar as batidas completas do dia.',
            })
            self.assertEqual(post_resp.status_code, 302)
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['rows'][22]['entry'], '08:00')
        self.assertEqual(report['rows'][22]['break_out'], '12:00')
        self.assertEqual(report['rows'][22]['break_in'], '13:00')
        self.assertEqual(report['rows'][22]['exit'], '15:00')
        self.assertEqual(report['rows'][22]['worked'], '06:00')
        self.assertIn('Ajuste manual', report['rows'][22]['status'])

    def test_admin_batch_range_adjustment_skips_holidays_and_weekends(self):
        self.client.force_login(self.manager)
        # 18/11 (qua), 19/11 (qui), 20/11 (sex - Feriado Consciência Negra), 21/11 (sáb), 22/11 (dom), 23/11 (seg)
        with patch('django.utils.timezone.now', return_value=datetime(2026, 11, 25, 18, 0, tzinfo=TZ)):
            post_resp = self.client.post(reverse('correction', args=[self.intern.pk]), {
                'day': '2026-11-18',
                'end_day': '2026-11-23',
                'entry': '08:00',
                'exit': '14:00',
                'reason': 'Esquecimento coletivo durante evento da unidade.',
            })
            self.assertEqual(post_resp.status_code, 302)
        report = build_report(self.intern, 2026, 11)
        # 18, 19, 23 devem ter 06:00; 20 (feriado), 21 (sáb), 22 (dom) devem permanecer sem batida
        self.assertEqual(report['rows'][17]['worked'], '06:00')
        self.assertEqual(report['rows'][18]['worked'], '06:00')
        self.assertEqual(report['rows'][19]['worked'], '00:00')  # 20/11 feriado
        self.assertEqual(report['rows'][20]['worked'], '00:00')  # 21/11 sáb
        self.assertEqual(report['rows'][21]['worked'], '00:00')  # 22/11 dom
        self.assertEqual(report['rows'][22]['worked'], '06:00')  # 23/11 seg

    def test_street_name_resolved_and_displayed_with_fallback(self):
        fake_response = BytesIO(json.dumps({
            'address': {
                'road': 'Rua São Tomé',
                'house_number': '444',
                'suburb': 'Cidade Alta',
                'city': 'Natal',
            }
        }).encode('utf-8'))
        with patch('clock.services.urllib.request.urlopen') as mock_open:
            mock_open.return_value.__enter__.return_value = fake_response
            with override_settings(REVERSE_GEOCODE_ENABLED=True):
                p = self.punch()
        self.assertEqual(p.street_address, 'Rua São Tomé, 444 · Cidade Alta · Natal')
        self.client.force_login(self.manager)
        mgr_resp = self.client.get('/', {'person': self.intern.pk})
        self.assertContains(mgr_resp, 'Rua São Tomé, 444 · Cidade Alta · Natal')
        report_resp = self.client.get(reverse('report', args=[self.intern.pk]), {'month': '2026-11'})
        self.assertContains(report_resp, 'Rua São Tomé, 444 · Cidade Alta · Natal')
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=NOW.date()):
            dash_resp = self.client.get('/')
        self.assertContains(dash_resp, 'Rua São Tomé, 444 · Cidade Alta · Natal')

        # Fallback para o endereço do local autorizado quando offline/sem geocodificação
        p2 = self.punch('exit', NOW + timedelta(hours=6))
        self.assertEqual(p2.street_address, self.place.address)
        book = load_workbook(BytesIO(sheet_xlsx(build_report(self.intern, 2026, 11))))
        geo_ws = book['Geolocalização']
        self.assertEqual(geo_ws['D1'].value, 'Rua / Endereço')
        self.assertEqual(geo_ws['D2'].value, 'Rua São Tomé, 444 · Cidade Alta · Natal')
        self.assertEqual(geo_ws['D3'].value, self.place.address)

    def test_external_location_for_both_profiles_and_continued_sequence(self):
        self.other.kind = Intern.KIND_SCHOLAR
        self.other.save(update_fields=['kind'])
        for person in [self.intern, self.other]:
            for kind, moment in [('entry', NOW), ('exit', NOW + timedelta(hours=6))]:
                with patch('django.utils.timezone.now', return_value=moment):
                    record = register_punch(person, kind=kind, latitude=-6, longitude=-35.20,
                                            accuracy=15, request_id=uuid.uuid4())
                self.assertTrue(record.pending_review)
            report = build_report(person, 2026, 11)
            self.assertEqual(report['total'], '00:00')
            self.assertEqual(report['pending_reviews'], 2)
            self.assertEqual(report['rows'][23]['status'], 'Aguardando aprovação de localidade')
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=NOW.date()):
            response = self.client.get('/')
        self.assertEqual(response.context['next_kind'], '')
        self.assertContains(response, 'Aguardando aprovação')

    def test_pending_entry_still_offers_exit(self):
        self.punch(latitude=-6)
        with patch('django.utils.timezone.now', return_value=NOW + timedelta(hours=7)):
            with self.assertRaisesMessage(ValidationError, 'ordem'):
                add_correction(self.intern, 'exit', NOW - timedelta(hours=1),
                               'Ajuste anterior à entrada pendente.', self.manager)
        self.client.force_login(self.user)
        with patch('django.utils.timezone.localdate', return_value=NOW.date()):
            response = self.client.get('/')
        self.assertEqual(response.context['next_kind'], 'exit')

    def test_approval_releases_hours_only_after_all_pending_reviews(self):
        entry = self.punch(latitude=-6)
        exit_record = self.punch('exit', NOW + timedelta(hours=6), latitude=-6)
        original = (entry.timestamp, entry.latitude, entry.longitude, entry.distance_m, entry.location_snapshot.copy())
        review_punch(entry, decision='approved', note='Atividade externa autorizada pelo gestor.', author=self.manager)
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['total'], '00:00')
        self.assertEqual(report['pending_reviews'], 1)
        review_punch(exit_record, decision='approved', note='Saída da atividade externa confirmada.', author=self.manager)
        entry.refresh_from_db()
        self.assertEqual((entry.timestamp, entry.latitude, entry.longitude, entry.distance_m, entry.location_snapshot), original)
        self.assertEqual(entry.reviewed_by, self.manager)
        self.assertIsNotNone(entry.reviewed_at)
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['total'], '06:00')
        self.assertFalse(report['rows'][23]['pending'])
        self.assertEqual(report['pending_reviews'], 0)
        with self.assertRaisesMessage(ValidationError, 'já foi analisado'):
            review_punch(entry, decision='rejected', note='Tentativa de mudar decisão anterior.', author=self.manager)
        book = load_workbook(BytesIO(sheet_xlsx(report)))
        self.assertEqual(book['Geolocalização']['M2'].value, 'Localidade aprovada')
        self.assertEqual(book['Geolocalização']['N2'].value, self.manager.username)
        self.assertEqual(book['Geolocalização']['P2'].value, entry.review_note)

    def test_mixed_location_day_waits_for_manager(self):
        self.punch()
        outside = self.punch('exit', NOW + timedelta(hours=6), latitude=-6)
        self.assertEqual(build_report(self.intern, 2026, 11)['total'], '00:00')
        review_punch(outside, decision='approved', note='Saída em outra unidade autorizada.', author=self.manager)
        self.assertEqual(build_report(self.intern, 2026, 11)['total'], '06:00')

    def test_rejection_is_audited_and_does_not_count_hours(self):
        entry = self.punch(latitude=-6)
        exit_record = self.punch('exit', NOW + timedelta(hours=6), latitude=-6)
        for record in [entry, exit_record]:
            review_punch(record, decision='rejected', note='Atividade fora da unidade não autorizada.', author=self.manager)
        report = build_report(self.intern, 2026, 11)
        self.assertEqual(report['total'], '00:00')
        self.assertEqual(len(report['rows'][23]['locations']), 2)
        self.assertIn('Registro recusado', report['rows'][23]['status'])
        self.assertEqual(Punch.objects.filter(review_status='rejected').count(), 2)

    def test_review_permissions_post_only_csrf_and_reason(self):
        record = self.punch(latitude=-6)
        url = reverse('validate_punch', args=[record.pk])
        payload = {'decision': 'approved', 'note': 'Atividade externa autorizada.'}
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        with self.assertRaisesMessage(ValidationError, 'Apenas gestores'):
            review_punch(record, decision='approved', note=payload['note'], author=self.user)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.manager)
        self.assertEqual(csrf_client.post(url, payload).status_code, 403)
        for invalid in [{'decision': 'approved', 'note': 'curta'}, {'decision': 'normal', 'note': payload['note']}]:
            self.client.post(url, invalid)
            record.refresh_from_db()
            self.assertTrue(record.pending_review)
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.review_status, 'approved')
        self.assertEqual(record.reviewed_by, self.manager)

    def test_pending_blocks_month_close_even_after_manual_correction(self):
        record = self.punch(latitude=-6)
        with patch('django.utils.timezone.now', return_value=NOW + timedelta(hours=7)):
            add_correction(self.intern, 'entry', NOW, 'Entrada conferida pelo gestor.', self.manager)
            add_correction(self.intern, 'exit', NOW + timedelta(hours=6), 'Saída conferida pelo gestor.', self.manager)
        with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 1, tzinfo=TZ)):
            with self.assertRaisesMessage(ValidationError, 'aguardando aprovação'):
                close_month(self.intern, 2026, 11, self.manager)
            review_punch(record, decision='approved', note='Localidade externa conferida pelo gestor.', author=self.manager)
            sheet = close_month(self.intern, 2026, 11, self.manager)
        self.assertEqual(sheet.snapshot['total'], '06:00')
        self.assertEqual(sheet.snapshot['pending_reviews'], 0)

    def test_review_cannot_mutate_closed_month_or_authorized_record(self):
        record = self.punch(latitude=-6)
        normal = self.punch('exit', NOW + timedelta(hours=6))
        MonthlySheet.objects.create(intern=self.intern, year=2026, month=11,
                                    snapshot={}, digest='x' * 64, closed_by=self.manager)
        with self.assertRaisesMessage(ValidationError, 'fechada'):
            review_punch(record, decision='approved', note='Atividade externa autorizada.', author=self.manager)
        with self.assertRaisesMessage(ValidationError, 'não precisa'):
            review_punch(normal, decision='approved', note='Tentativa de validar registro normal.', author=self.manager)

    def test_history_groups_selection_pagination_and_empty_state(self):
        self.other.kind = Intern.KIND_SCHOLAR
        self.other.save(update_fields=['kind'])
        for index in range(21):
            moment = NOW - timedelta(days=index)
            Punch.objects.create(intern=self.intern, day=moment.date(), kind='entry', timestamp=moment,
                                 latitude=-5.79, longitude=-35.20, accuracy_m=15, distance_m=0, workplace=self.place)
        self.client.force_login(self.manager)
        initial = self.client.get('/')
        self.assertContains(initial, 'Bolsistas')
        self.assertContains(initial, 'Estagiários')
        self.assertContains(initial, 'De quem você quer ver os registros?')
        groups = initial.context['people_groups']
        self.assertEqual([p.pk for p in groups[0]['people']], [self.other.pk])
        self.assertEqual([p.pk for p in groups[1]['people']], [self.intern.pk])
        seen = []
        for page, count in [(1, 10), (2, 10), (3, 1)]:
            response = self.client.get('/', {'person': self.intern.pk, 'page': page})
            records = response.context['history_page']
            self.assertEqual(len(records), count)
            self.assertEqual(records.paginator.count, 21)
            self.assertTrue(all(p.intern_id == self.intern.pk for p in records))
            seen.extend(p.pk for p in records)
        self.assertEqual(len(set(seen)), 21)
        empty = self.client.get('/', {'person': self.other.pk})
        self.assertContains(empty, 'Esta pessoa ainda não possui registros')
        for invalid in ['invalid', '-1', '99999999999999999999999999999']:
            self.assertEqual(self.client.get('/', {'person': invalid}).status_code, 404)
        self.client.force_login(self.user)
        own = self.client.get('/', {'person': self.other.pk, 'page': 2})
        self.assertEqual(own.context['intern'], self.intern)
        self.assertNotContains(own, 'Aprovar localidade')

    def test_review_queue_pagination_and_person_filter(self):
        for index in range(11):
            moment = NOW - timedelta(days=index)
            Punch.objects.create(intern=self.intern, day=moment.date(), kind='entry', timestamp=moment,
                                 latitude=-6, longitude=-35.20, accuracy_m=15, distance_m=23000,
                                 workplace=self.place, review_status='pending')
        self.client.force_login(self.manager)
        response = self.client.get('/')
        self.assertEqual(response.context['review_total'], 11)
        self.assertEqual(len(response.context['review_page']), 10)
        self.assertEqual(len(self.client.get('/', {'review_page': 2}).context['review_page']), 1)
        response = self.client.get('/', {'person': self.other.pk})
        self.assertEqual(response.context['review_total'], 11)
        self.assertEqual(response.context['review_page'].paginator.count, 0)
        self.assertContains(response, 'Ver todas as pendências')
        report = self.client.get(reverse('report', args=[self.intern.pk]), {'month': '2026-11'})
        self.assertEqual(report.status_code, 200)
        self.assertContains(report, 'Outra localidade (endereço não identificado)')

    def test_posted_approval_fields_cannot_bypass_location_review(self):
        self.client.force_login(self.user)
        with patch('django.utils.timezone.now', return_value=NOW):
            response = self.client.post(reverse('punch'), {
                'kind': 'entry', 'latitude': -6, 'longitude': -35.20, 'accuracy': 15,
                'request_id': str(uuid.uuid4()), 'review_status': 'approved', 'reviewed_by': self.manager.pk,
            }, HTTP_ACCEPT='application/json')
        self.assertTrue(response.json()['pending_review'])
        record = Punch.objects.get()
        self.assertIsNone(record.reviewed_by)
        self.assertIn('endereço não identificado', record.street_address)
        self.assertNotEqual(record.street_address, self.place.address)

    def sheet_upload_file(self):
        return SimpleUploadedFile('folha-assinada.pdf', sheet_pdf(build_report(self.intern, 2026, 11)),
                                  content_type='application/pdf')

    def test_sheet_upload_open_period_for_both_kinds(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            for kind in ['intern', 'scholar']:
                self.intern.kind = kind
                self.intern.save(update_fields=['kind'])
                self.client.force_login(self.user)
                response = self.client.get('/minha-folha/', {'month': '2026-11'})
                self.assertContains(response, 'Enviar PDF para aprovação')
                file = self.sheet_upload_file()
                content = file.read()
                file.seek(0)
                response = self.client.post('/minha-folha/?month=2026-11', {
                    'action': 'upload', 'file': file, 'confirm': True,
                })
                self.assertEqual(response.status_code, 302)
                submission = SheetSubmission.objects.latest('pk')
                self.assertEqual(submission.status, 'pending')
                self.assertEqual(submission.submitted_by, self.user)
                self.assertEqual(submission.report_snapshot['kind'], self.intern.get_kind_display())
                self.assertFalse(MonthlySheet.objects.exists())
                download = self.client.get(reverse('sheet_document_download', args=[submission.pk]))
                self.assertEqual(b''.join(download.streaming_content), content)
                self.assertEqual(download['Cache-Control'], 'private, no-store')
                download.close()
                review_sheet(submission, decision='rejected', note='Corrigir o documento antes de reenviar.', author=self.manager)

    def test_sheet_duplicate_pending_does_not_replace_file(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            original = submit_sheet(self.intern, year=2026, month=11, file=self.sheet_upload_file(), author=self.user)
            name = original.file.name
            checksum = original.file_sha256
            self.client.force_login(self.user)
            response = self.client.post('/minha-folha/?month=2026-11', {
                'action': 'upload', 'file': self.sheet_upload_file(), 'confirm': True,
            })
            self.assertContains(response, 'Já existe uma folha')
            self.assertEqual(SheetSubmission.objects.count(), 1)
            original.refresh_from_db()
            self.assertEqual(original.file.name, name)
            self.assertEqual(original.file_sha256, checksum)
            self.assertEqual(len(list(Path(directory).rglob('*.pdf'))), 1)

    def test_sheet_decisions_and_resubmission_preserve_every_version(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            first = submit_sheet(self.intern, year=2026, month=11, file=self.sheet_upload_file(), author=self.user)
            first_name = first.file.name
            review_sheet(first, decision='rejected', note='Falta a assinatura no documento enviado.', author=self.manager)
            second = submit_sheet(self.intern, year=2026, month=11, file=self.sheet_upload_file(), author=self.user)
            review_sheet(second, decision='approved', note='Documento conferido e aprovado pelo gestor.', author=self.manager)
            third = submit_sheet(self.intern, year=2026, month=11, file=self.sheet_upload_file(), author=self.user)
            self.assertNotEqual(first_name, second.file.name)
            self.assertNotEqual(second.file.name, third.file.name)
            self.assertTrue(first.file.storage.exists(first_name))
            self.assertEqual(SheetSubmission.objects.count(), 3)
            second.refresh_from_db()
            self.assertEqual(second.status, 'approved')
            self.assertEqual(second.reviewed_by, self.manager)
            self.assertIsNotNone(second.reviewed_at)
            self.assertEqual(third.status, 'pending')
            with self.assertRaisesMessage(ValidationError, 'já foi analisada'):
                review_sheet(second, decision='rejected', note='Tentativa de alterar decisão anterior.', author=self.manager)
            self.client.force_login(self.user)
            response = self.client.get('/minha-folha/?month=2026-11')
            self.assertContains(response, 'Folha aprovada')
            self.assertContains(response, 'Folha recusada')
            self.assertContains(response, 'Falta a assinatura')
            self.assertNotContains(response, 'name="action" value="upload"')

    def test_document_owner_download_and_review_authorization(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            document = submit_sheet(self.intern, year=2026, month=11, file=self.sheet_upload_file(), author=self.user)
            url = reverse('validate_sheet', args=[document.pk])
            payload = {'decision': 'approved', 'note': 'Documento conferido pelo gestor.'}
            self.client.force_login(self.other_user)
            self.assertEqual(self.client.get(reverse('sheet_document_download', args=[document.pk])).status_code, 403)
            self.assertEqual(self.client.post(url, payload).status_code, 403)
            self.assertEqual(self.client.post(reverse('report', args=[self.intern.pk]), {'action': 'upload'}).status_code, 403)
            self.client.force_login(self.user)
            self.assertEqual(self.client.post(url, payload).status_code, 403)
            with self.assertRaisesMessage(ValidationError, 'Apenas gestores'):
                review_sheet(document, decision='approved', note=payload['note'], author=self.user)
            self.client.force_login(self.manager)
            self.assertEqual(self.client.get(url).status_code, 405)
            csrf = Client(enforce_csrf_checks=True)
            csrf.force_login(self.manager)
            self.assertEqual(csrf.post(url, payload).status_code, 403)
            self.assertEqual(self.client.post(reverse('report', args=[self.intern.pk]), {'action': 'upload'}).status_code, 403)
            for bad in [{'decision': 'approved', 'note': 'curta'}, {'decision': 'pending', 'note': payload['note']}]:
                self.client.post(url, bad)
                document.refresh_from_db()
                self.assertEqual(document.status, 'pending')
            self.assertEqual(self.client.post(url, payload).status_code, 302)
            document.refresh_from_db()
            self.assertEqual(document.status, 'approved')
            response = self.client.get(reverse('sheet_document_download', args=[document.pk]))
            self.assertEqual(response.status_code, 200)
            response.close()

    def test_sheet_upload_pdf_size_confirmation_and_period(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            for upload in [SimpleUploadedFile('imagem.png', b'%PDF-invalid%%EOF'),
                           SimpleUploadedFile('incompleto.pdf', b'%PDF-1.4 incomplete'),
                           SimpleUploadedFile('grande.pdf', b'%PDF-' + b'x' * (5 * 1024 * 1024))]:
                form = SignedUploadForm({'confirm': True}, {'file': upload})
                self.assertFalse(form.is_valid())
            self.assertFalse(SignedUploadForm({}, {'file': self.sheet_upload_file()}).is_valid())
            for year, month in [(2025, 12), (2026, 12), (2026, 13)]:
                with patch('django.utils.timezone.localdate', return_value=NOW.date()):
                    with self.assertRaises(ValidationError):
                        submit_sheet(self.intern, year=year, month=month, file=self.sheet_upload_file(), author=self.user)
            with self.assertRaisesMessage(ValidationError, 'próprio'):
                submit_sheet(self.intern, year=2026, month=11, file=self.sheet_upload_file(), author=self.other_user)
            self.assertFalse(SheetSubmission.objects.exists())

    def test_manager_document_queue_is_paginated(self):
        for n in range(11):
            SheetSubmission.objects.create(intern=self.intern, year=2025, month=n+1,
                file=f'sheets/old-{n}.pdf', submitted_by=self.user)
        SheetSubmission.objects.create(intern=self.other, year=2026, month=1,
            file='sheets/approved.pdf', submitted_by=self.other_user, status='approved')
        self.client.force_login(self.manager)
        response = self.client.get('/')
        self.assertEqual(response.context['document_page'].paginator.count, 11)
        self.assertEqual(len(response.context['document_page']), 10)
        self.assertEqual(len(self.client.get('/', {'document_page': 2}).context['document_page']), 1)
        self.assertContains(response, 'Folhas recebidas para aprovação')

    def test_uploaded_pdf_is_unchanged_after_system_data_changes(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            upload = self.sheet_upload_file()
            content = upload.read()
            upload.seek(0)
            document = submit_sheet(self.intern, year=2026, month=11, file=upload, author=self.user)
            self.intern.name = 'Nome atualizado posteriormente'
            self.intern.save(update_fields=['name'])
            document.refresh_from_db()
            self.assertEqual(document.file_sha256, hashlib.sha256(content).hexdigest())
            self.assertEqual(document.report_snapshot['intern'], 'Ana Teste')
            with document.file.open('rb') as stream:
                self.assertEqual(stream.read(), content)

    def test_legacy_attachments_are_preserved_for_review(self):
        import importlib
        from types import SimpleNamespace
        from django.apps import apps
        from django.db import connection
        from django.core.files.base import ContentFile
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            sheet = MonthlySheet.objects.create(intern=self.intern, year=2026, month=11,
                snapshot=build_report(self.intern, 2026, 11), digest='x' * 64, closed_by=self.manager)
            sheet.signed_file.save('legado.pdf', ContentFile(sheet_pdf(sheet.snapshot)))
            migration = importlib.import_module('clock.migrations.0004_sheet_submissions')
            migration.preserve_previous_uploads(apps, SimpleNamespace(connection=connection))
            document = SheetSubmission.objects.get()
            self.assertEqual(document.file.name, sheet.signed_file.name)
            self.assertEqual(document.status, 'pending')
            self.assertEqual(document.submitted_by, self.user)
            self.client.force_login(self.manager)
            response = self.client.get(reverse('sheet_document_download', args=[document.pk]))
            self.assertEqual(response.status_code, 200)
            response.close()

    def test_pdf_has_no_preview_text_for_open_or_closed_period(self):
        import pymupdf
        report = build_report(self.intern, 2026, 11)
        for digest in ['', 'a' * 64]:
            with pymupdf.open(stream=sheet_pdf(report, digest), filetype='pdf') as pdf:
                self.assertEqual(len(pdf), 1)
                text = pdf[0].get_text().upper()
                self.assertNotIn('PRÉVIA', text)
                self.assertNotIn('NÃO ASSINAR', text)
                self.assertIn('ASSINATURA DO(A)', text)
