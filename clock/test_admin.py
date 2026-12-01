from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .admin_site import SenacAdminSite
from .models import Correction, Intern, MonthlySheet, Organization, Punch, SheetSubmission, Workplace


class AdminCustomizationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin_user = get_user_model().objects.create_superuser('admin_test', password='AdminTeste!8942')
        cls.staff = get_user_model().objects.create_user('staff_test', is_staff=True)
        cls.owner = get_user_model().objects.create_user('owner_test')
        cls.org = Organization.objects.create(name='Instituição Teste', document='00.000.000/0001-00')
        cls.place = Workplace.objects.create(organization=cls.org, name='Unidade Teste', address='Natal/RN',
            city='Natal', state='RN', latitude=-5.79, longitude=-35.20)
        cls.person = Intern.objects.create(user=cls.owner, name='Ana Oliveira', registration='ADMIN-01',
            department='Senac Labs', workplace=cls.place, start_date=timezone.localdate())
        cls.punch = Punch.objects.create(intern=cls.person, day=timezone.localdate(), kind='entry',
            timestamp=timezone.now(), latitude=-6, longitude=-35.20, accuracy_m=15,
            distance_m=23000, workplace=cls.place, review_status='pending')
        cls.document = SheetSubmission.objects.create(intern=cls.person, year=2026, month=11,
            file='sheets/secret-document.pdf', submitted_by=cls.owner)
        cls.sheet = MonthlySheet.objects.create(intern=cls.person, year=2026, month=10,
            snapshot={}, digest='a' * 64, closed_by=cls.admin_user)
        cls.correction = Correction.objects.create(intern=cls.person, day=timezone.localdate(),
            kind='entry', timestamp=timezone.now(), reason='Horário conferido pelo gestor.', author=cls.admin_user)

    def test_admin_dashboard_branding_and_real_metrics(self):
        self.client.force_login(self.admin_user)
        self.assertIsInstance(admin.site, SenacAdminSite)
        response = self.client.get(reverse('admin:index'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Seu painel de administração.')
        self.assertContains(response, 'clock/admin.css')
        self.assertContains(response, 'senac-labs-white.png')
        self.assertContains(response, 'senac-partners-white.png')
        metrics = response.context['admin_metrics']
        self.assertEqual(len(metrics), 4)
        self.assertEqual([metric['value'] for metric in metrics], [1, 1, 1, 1])
        for metric in metrics:
            self.assertEqual(self.client.get(metric['url']).status_code, 200, metric['url'])

    def test_dashboard_metrics_follow_model_permissions(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('admin:index')).context['admin_metrics'], [])
        self.assertEqual(self.client.get(reverse('admin:clock_punch_changelist')).status_code, 403)
        permission = Permission.objects.get(codename='view_punch', content_type__app_label='clock')
        self.staff.user_permissions.add(permission)
        response = self.client.get(reverse('admin:index'))
        self.assertEqual([metric['icon'] for metric in response.context['admin_metrics']], ['clock', 'location'])
        self.assertEqual(self.client.get(reverse('admin:clock_punch_changelist')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:clock_sheetsubmission_changelist')).status_code, 403)

    def test_protected_models_remain_read_only_even_for_superusers(self):
        self.client.force_login(self.admin_user)
        for model, obj in [(Intern, self.person), (Punch, self.punch), (MonthlySheet, self.sheet),
                           (SheetSubmission, self.document), (Correction, self.correction)]:
            name = model._meta.model_name
            url = reverse(f'admin:clock_{name}_change', args=[obj.pk])
            self.assertEqual(self.client.get(url).status_code, 200, name)
            self.assertEqual(self.client.post(url, {'status': 'approved', 'name': 'Nome adulterado'}).status_code, 403, name)
            self.assertEqual(self.client.get(reverse(f'admin:clock_{name}_add')).status_code, 403, name)
            self.assertEqual(self.client.get(reverse(f'admin:clock_{name}_delete', args=[obj.pk])).status_code, 403, name)
        self.document.refresh_from_db()
        self.punch.refresh_from_db()
        self.person.refresh_from_db()
        self.assertEqual(self.document.status, 'pending')
        self.assertEqual(self.punch.review_status, 'pending')
        self.assertEqual(self.person.name, 'Ana Oliveira')

    def test_admin_document_link_uses_authenticated_download(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('admin:clock_sheetsubmission_change', args=[self.document.pk]))
        self.assertContains(response, reverse('sheet_document_download', args=[self.document.pk]))
        self.assertNotContains(response, self.document.file.name)
        self.assertContains(response, reverse('report', args=[self.person.pk]))

    def test_admin_search_filters_and_native_editable_catalog(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('admin:clock_punch_changelist'), {'q': 'Ana', 'review_status__exact': 'pending'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['cl'].queryset), [self.punch])
        response = self.client.post(reverse('admin:clock_organization_add'), {
            'name': 'Instituição criada no admin', 'document': '00.000.000/0002-00', 'address': 'Natal/RN', '_save': 'Salvar',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Organization.objects.filter(name='Instituição criada no admin').exists())

    def test_admin_login_keeps_csrf_and_rejects_non_staff(self):
        response = self.client.get(reverse('admin:login'))
        self.assertContains(response, 'Acesse a administração')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 302)
