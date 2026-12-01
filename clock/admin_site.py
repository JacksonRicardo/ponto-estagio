from django.contrib.admin import AdminSite
from django.urls import reverse
from django.utils import timezone


class SenacAdminSite(AdminSite):
    site_header = 'Senac Labs · Administração'
    site_title = 'Administração · Senac Labs'
    index_title = 'Painel administrativo'

    def index(self, request, extra_context=None):
        from .models import Intern, Punch, SheetSubmission

        today = timezone.localdate()
        definitions = [
            (Intern, 'Pessoas ativas', Intern.objects.filter(active=True),
             '?active__exact=1', 'people', 'Estagiários e bolsistas'),
            (Punch, 'Registros de hoje', Punch.objects.filter(day=today),
             f'?day__exact={today.isoformat()}', 'clock', 'Jornada registrada na plataforma'),
            (Punch, 'Localidades pendentes', Punch.objects.filter(review_status='pending'),
             '?review_status__exact=pending', 'location', 'Aguardando análise do gestor'),
            (SheetSubmission, 'PDFs para analisar', SheetSubmission.objects.filter(status='pending'),
             '?status__exact=pending', 'document', 'Folhas enviadas pelos titulares'),
        ]
        metrics = []
        for model, label, queryset, query, icon, caption in definitions:
            model_admin = self._registry.get(model)
            if model_admin and model_admin.has_view_permission(request):
                metrics.append({
                    'label': label, 'value': queryset.count(), 'icon': icon, 'caption': caption,
                    'url': reverse(f'{self.name}:{model._meta.app_label}_{model._meta.model_name}_changelist') + query,
                })
        return super().index(request, {**(extra_context or {}), 'admin_metrics': metrics, 'admin_today': today})
