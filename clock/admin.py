import json

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Correction, Holiday, Intern, MonthlySheet, Organization, Punch, SheetSubmission, Workplace


class ReadOnlyAdmin(admin.ModelAdmin):
    actions = None
    list_per_page = 25
    readonly_fields = ['person', 'period', 'status_label', 'workflow_link', 'snapshot_view']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Estagiário / bolsista', ordering='intern__name')
    def person(self, obj):
        return obj.intern

    @admin.display(description='Competência', ordering='year')
    def period(self, obj):
        return f'{obj.month:02d}/{obj.year}'

    @admin.display(description='Situação')
    def status_label(self, obj):
        if isinstance(obj, Punch):
            return format_html('<span class="admin-pill {}">{}</span>', obj.review_status, obj.get_review_status_display())
        return format_html('<span class="admin-pill {}">{}</span>', obj.status, obj.get_status_display())

    @admin.display(description='Gerenciar')
    def workflow_link(self, obj):
        if isinstance(obj, Intern):
            url = reverse('edit', args=['estagiarios', obj.pk])
            label = 'Gerenciar cadastro na plataforma →'
        elif isinstance(obj, Punch):
            url = f"{reverse('dashboard')}?person={obj.intern_id}#pending-reviews"
            label = 'Consultar histórico e validações →'
        else:
            url = reverse('report', args=[obj.intern_id])
            if isinstance(obj, Correction):
                url += f'?month={obj.day:%Y-%m}'
            else:
                url += f'?month={obj.year:04d}-{obj.month:02d}#sheet-submission'
            label = 'Abrir folha na plataforma →'
        return format_html('<a class="button" href="{}">{}</a>', url, label)

    @admin.display(description='Dados preservados')
    def snapshot_view(self, obj):
        value = getattr(obj, 'report_snapshot', None)
        if value is None:
            value = getattr(obj, 'location_snapshot', None)
        if value is None:
            value = getattr(obj, 'snapshot', {})
        return format_html('<pre class="admin-json">{}</pre>', json.dumps(value, ensure_ascii=False, indent=2))


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ['name', 'document', 'address']
    search_fields = ['name', 'document', 'address']
    ordering = ['name']
    list_per_page = 25
    fieldsets = [('Identificação', {'fields': ['name', 'document']}), ('Endereço', {'fields': ['address']})]


@admin.register(Workplace)
class WorkplaceAdmin(admin.ModelAdmin):
    list_display = ['name', 'organization', 'city', 'state', 'radius_m', 'max_accuracy_m', 'active']
    list_filter = ['active', 'state', 'organization']
    search_fields = ['name', 'address', 'city', 'organization__name']
    list_select_related = ['organization']
    ordering = ['name']
    list_per_page = 25
    fieldsets = [
        ('Local autorizado', {'fields': ['name', 'organization', 'active']}),
        ('Endereço', {'fields': ['address', ('city', 'state')]}),
        ('Localização e precisão', {'fields': [('latitude', 'longitude'), ('radius_m', 'max_accuracy_m')],
         'description': 'As batidas fora do raio são encaminhadas para validação do gestor na plataforma.'}),
    ]


@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ['name', 'date', 'kind', 'workplace']
    list_filter = ['kind', 'workplace', 'date']
    search_fields = ['name', 'workplace__name']
    date_hierarchy = 'date'
    list_select_related = ['workplace']
    ordering = ['-date', 'name']
    list_per_page = 25


@admin.register(Intern)
class InternAdmin(ReadOnlyAdmin):
    list_display = ['name', 'registration', 'kind', 'department', 'workplace', 'daily_hours_label', 'active']
    search_fields = ['name', 'registration', 'department', 'user__username']
    list_filter = ['kind', 'active', 'workplace', 'department']
    list_select_related = ['user', 'workplace']
    ordering = ['name']
    readonly_fields = ReadOnlyAdmin.readonly_fields + ['daily_hours_label']
    fieldsets = [
        ('Perfil', {'fields': ['name', 'registration', 'kind', 'user', 'active']}),
        ('Vínculo e jornada', {'fields': ['role', 'department', 'workplace', 'daily_hours_label', 'start_date', 'end_date']}),
        ('Gerenciamento', {'fields': ['workflow_link']}),
    ]

    @admin.display(description='Jornada diária', ordering='daily_minutes')
    def daily_hours_label(self, obj):
        return f'{obj.daily_hours:g} horas'


@admin.register(Punch)
class PunchAdmin(ReadOnlyAdmin):
    list_display = ['person', 'day', 'kind', 'timestamp', 'workplace', 'distance_m', 'accuracy_m', 'status_label']
    list_filter = ['review_status', 'intern__kind', 'workplace', 'kind', 'day']
    search_fields = ['intern__name', 'intern__registration', 'workplace__name']
    list_select_related = ['intern', 'workplace', 'reviewed_by']
    date_hierarchy = 'day'
    ordering = ['-timestamp', '-pk']
    readonly_fields = ReadOnlyAdmin.readonly_fields + ['street_label']
    fieldsets = [
        ('Registro de ponto', {'fields': ['person', 'day', 'kind', 'timestamp']}),
        ('Localização', {'fields': ['street_label', 'workplace', ('latitude', 'longitude'), ('distance_m', 'accuracy_m')]}),
        ('Análise da localidade', {'fields': ['status_label', 'reviewed_by', 'reviewed_at', 'review_note', 'workflow_link']}),
        ('Dados da captura', {'fields': ['snapshot_view', 'request_id'], 'classes': ['collapse']}),
    ]

    @admin.display(description='Endereço capturado')
    def street_label(self, obj):
        return obj.street_address


@admin.register(MonthlySheet)
class SheetAdmin(ReadOnlyAdmin):
    list_display = ['person', 'period', 'closed_at', 'closed_by', 'workflow_link']
    list_filter = ['year', 'month', 'intern__kind']
    search_fields = ['intern__name', 'intern__registration']
    list_select_related = ['intern', 'closed_by']
    ordering = ['-year', '-month', 'intern__name']
    readonly_fields = ReadOnlyAdmin.readonly_fields + ['legacy_download']
    fieldsets = [
        ('Competência', {'fields': ['person', 'period', 'closed_at', 'closed_by', 'workflow_link']}),
        ('Anexo anterior', {'fields': ['legacy_download'], 'classes': ['collapse']}),
        ('Dados do fechamento', {'fields': ['snapshot_view', 'digest'], 'classes': ['collapse']}),
    ]

    @admin.display(description='Arquivo anterior')
    def legacy_download(self, obj):
        if not obj.signed_file:
            return 'Nenhum anexo anterior.'
        return format_html('<a href="{}">Baixar arquivo →</a>', reverse('signed_download', args=[obj.pk]))


@admin.register(SheetSubmission)
class SheetSubmissionAdmin(ReadOnlyAdmin):
    list_display = ['person', 'period', 'uploaded_at', 'status_label', 'reviewed_by', 'document_download']
    list_filter = ['status', 'year', 'month', 'intern__kind']
    search_fields = ['intern__name', 'intern__registration', 'review_note']
    list_select_related = ['intern', 'submitted_by', 'reviewed_by']
    date_hierarchy = 'uploaded_at'
    ordering = ['-uploaded_at', '-pk']
    readonly_fields = ReadOnlyAdmin.readonly_fields + ['document_download']
    fieldsets = [
        ('Folha recebida', {'fields': ['person', 'period', 'uploaded_at', 'submitted_by', 'document_download']}),
        ('Decisão do gestor', {'fields': ['status_label', 'reviewed_by', 'reviewed_at', 'review_note', 'workflow_link']}),
        ('Referência do envio', {'fields': ['file_sha256', 'snapshot_view'], 'classes': ['collapse']}),
    ]

    @admin.display(description='PDF enviado')
    def document_download(self, obj):
        return format_html('<a href="{}">↓ Baixar arquivo</a>', reverse('sheet_document_download', args=[obj.pk]))


@admin.register(Correction)
class CorrectionAdmin(ReadOnlyAdmin):
    list_display = ['person', 'day', 'kind', 'timestamp', 'reason', 'author', 'created_at']
    list_filter = ['kind', 'day', 'author', 'intern__kind']
    search_fields = ['intern__name', 'intern__registration', 'reason', 'author__username']
    list_select_related = ['intern', 'author']
    date_hierarchy = 'day'
    ordering = ['-created_at', '-pk']
    fieldsets = [
        ('Ajuste registrado', {'fields': ['person', 'day', 'kind', 'timestamp', 'reason']}),
        ('Responsável', {'fields': ['author', 'created_at', 'workflow_link']}),
    ]
