from datetime import date
import uuid
from functools import wraps
from pathlib import Path
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .calendar import calendar_for, national_holidays
from .exports import sheet_pdf, sheet_xlsx
from .forms import CorrectionForm, HolidayForm, InternForm, OrganizationForm, SignedUploadForm, WorkplaceForm
from .models import Holiday, Intern, MonthlySheet, Organization, Punch, SheetSubmission, Workplace
from .services import add_correction, add_day_corrections, build_report, close_month, effective_records, register_punch, review_punch, review_sheet, sequence, submit_sheet


def manager_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def allowed_intern(request, pk=None):
    if request.user.is_staff and pk:
        return get_object_or_404(Intern.objects.select_related('workplace__organization', 'user'), pk=pk)
    try:
        intern = request.user.intern
    except Intern.DoesNotExist:
        raise PermissionDenied('Sua conta não está vinculada a um estagiário.')
    if pk and intern.pk != int(pk):
        raise PermissionDenied
    return intern


def period(request):
    try:
        value = request.GET.get('month', timezone.localdate().strftime('%Y-%m'))
        year, month = map(int, value.split('-'))
        if not 2000 <= year <= 2100 or not 1 <= month <= 12:
            raise ValueError
    except (ValueError, TypeError):
        raise Http404('Competência inválida.')
    return year, month


@login_required
def dashboard(request):
    today = timezone.localdate()
    if request.user.is_staff:
        people = list(Intern.objects.select_related('workplace', 'user').annotate(
            record_count=Count('punches'),
            awaiting_count=Count('punches', filter=Q(punches__review_status=Punch.ReviewStatus.PENDING))))
        selected = None
        if person_id := request.GET.get('person'):
            try:
                person_id = int(person_id)
            except ValueError:
                raise Http404('Pessoa inválida.')
            selected = next((person for person in people if person.pk == person_id), None)
            if selected is None:
                raise Http404('Pessoa não encontrada.')
        history_page = Paginator(
            Punch.objects.filter(intern=selected).select_related('workplace', 'reviewed_by').order_by('-timestamp', '-pk'),
            10).get_page(request.GET.get('page')) if selected else None
        review_records = Punch.objects.filter(review_status=Punch.ReviewStatus.PENDING)
        if selected:
            review_records = review_records.filter(intern=selected)
        review_page = Paginator(review_records.select_related('intern', 'workplace')
            .order_by('timestamp', 'pk'), 10).get_page(request.GET.get('review_page'))
        document_page = Paginator(SheetSubmission.objects.filter(status='pending')
            .select_related('intern', 'submitted_by').order_by('uploaded_at', 'pk'), 10).get_page(request.GET.get('document_page'))
        return render(request, 'clock/manager.html', {'title': 'Visão geral', 'today': today,
            'interns': people,
            'people_groups': [
                {'label': 'Bolsistas', 'people': [p for p in people if p.kind == Intern.KIND_SCHOLAR]},
                {'label': 'Estagiários', 'people': [p for p in people if p.kind == Intern.KIND_INTERN]},
            ],
            'selected_person': selected, 'history_page': history_page, 'review_page': review_page,
            'review_total': sum(person.awaiting_count for person in people),
            'active_count': Intern.objects.filter(active=True).count(),
            'punch_count': Punch.objects.filter(day=today).count(),
            'signed_count': SheetSubmission.objects.count(),
            'document_page': document_page,
            'next_holidays': sorted(calendar_for(None, today.year).items())})
    intern = allowed_intern(request)
    punches = [p for p in effective_records(intern, today.year, today.month, include_unapproved=True) if p.day == today]
    seq = sequence(intern, [p.kind for p in punches])
    next_kind = seq[len(punches)] if len(punches) < len(seq) else ''
    labels = dict(Punch.KINDS)
    blocked = None
    holiday_name = calendar_for(intern.workplace, today.year).get(today)
    if not intern.active or not intern.workplace.active:
        blocked = 'Seu cadastro ou local está inativo. Procure o gestor.'
    elif today < intern.start_date or (intern.end_date and today > intern.end_date):
        blocked = 'Você está fora do período do vínculo.'
    elif holiday_name:
        blocked = f'Hoje é feriado ({holiday_name}). Não é permitido bater o ponto.'
    elif today.weekday() >= 5:
        blocked = 'Hoje é fim de semana. Não é permitido bater o ponto.'
    return render(request, 'clock/dashboard.html', {'title': 'Meu ponto', 'intern': intern,
        'today': today, 'punches': punches, 'next_kind': next_kind, 'next_label': labels.get(next_kind, 'Jornada concluída'),
        'request_id': uuid.uuid4(), 'blocked': blocked, 'holiday_name': holiday_name,
        'report': build_report(intern, today.year, today.month)})


@login_required
@require_POST
def punch(request):
    intern = allowed_intern(request)
    wants_json = request.headers.get('Accept') == 'application/json'
    try:
        token = uuid.UUID(request.POST.get('request_id', ''))
        result = register_punch(intern, kind=request.POST.get('kind'), latitude=request.POST.get('latitude'),
            longitude=request.POST.get('longitude'), accuracy=request.POST.get('accuracy'), request_id=token)
        message = f'{result.get_kind_display()} registrada às {timezone.localtime(result.timestamp):%H:%M:%S}.'
        if result.pending_review:
            message += ' Outra localidade: aguardando aprovação do gestor.'
        messages.warning(request, message) if result.pending_review else messages.success(request, message)
        if wants_json:
            return JsonResponse({'ok': True, 'message': message, 'pending_review': result.pending_review,
                                 'redirect_url': reverse('dashboard')})
    except (ValidationError, ValueError, AttributeError) as exc:
        message = ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Identificador inválido. Atualize a página.'
        if wants_json:
            return JsonResponse({'ok': False, 'message': message}, status=400)
        messages.error(request, message)
    except IntegrityError:
        message = 'Batida já recebida. Confira os registros de hoje.'
        if wants_json:
            return JsonResponse({'ok': False, 'message': message}, status=409)
        messages.info(request, message)
    return redirect('dashboard')


@manager_required
@require_POST
def validate_punch(request, pk):
    record = get_object_or_404(Punch, pk=pk)
    try:
        result = review_punch(record, decision=request.POST.get('decision'),
                              note=request.POST.get('note', ''), author=request.user)
        messages.success(request, f'{result.get_review_status_display()}: {result.intern.name}.')
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    return redirect(f"{reverse('dashboard')}?{urlencode({'person': record.intern_id})}#pending-reviews")


@login_required
def report(request, pk=None):
    intern = allowed_intern(request, pk)
    year, month = period(request)
    sheet = MonthlySheet.objects.filter(intern=intern, year=year, month=month).first()
    data = sheet.snapshot if sheet else build_report(intern, year, month)
    submissions = intern.sheet_submissions.filter(year=year, month=month).select_related('reviewed_by')
    latest = submissions.first()
    form = SignedUploadForm(request.POST or None, request.FILES or None)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'close':
            if not request.user.is_staff:
                raise PermissionDenied
            try:
                close_month(intern, year, month, request.user)
                messages.success(request, 'Competência fechada. A folha está pronta para baixar e assinar.')
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            return redirect(request.get_full_path())
        if action == 'upload':
            if request.user.is_staff:
                raise PermissionDenied('O PDF deve ser enviado pelo titular da folha.')
            if form.is_valid():
                try:
                    submit_sheet(intern, year=year, month=month, file=form.cleaned_data['file'], author=request.user)
                    messages.success(request, 'PDF enviado ao gestor. Aguardando aprovação.')
                    return redirect(request.get_full_path() + '#sheet-submission')
                except (ValidationError, IntegrityError) as exc:
                    form.add_error(None, ' '.join(exc.messages) if isinstance(exc, ValidationError)
                                   else 'Já existe um envio em análise. Atualize a página.')
    today = timezone.localdate()
    in_contract = (year, month) >= (intern.start_date.year, intern.start_date.month) and (
        not intern.end_date or (year, month) <= (intern.end_date.year, intern.end_date.month))
    can_upload = not request.user.is_staff and in_contract and (year, month) <= (today.year, today.month) and (
        not latest or latest.status != SheetSubmission.Status.PENDING)
    return render(request, 'clock/report.html', {'title': 'Folha mensal', 'intern': intern,
        'report': data, 'sheet': sheet, 'form': form, 'month_value': f'{year:04d}-{month:02d}',
        'submissions': submissions, 'latest_submission': latest, 'can_upload': can_upload,
        'show_breaks': any(r['break_out'] != '—' or r['break_in'] != '—' for r in data['rows'])})


@manager_required
@require_POST
def validate_sheet(request, pk):
    submission = get_object_or_404(SheetSubmission, pk=pk)
    try:
        result = review_sheet(submission, decision=request.POST.get('decision'),
                              note=request.POST.get('note', ''), author=request.user)
        messages.success(request, f'{result.get_status_display()}: {result.intern.name} · {result.month:02d}/{result.year}.')
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    return redirect(f"{reverse('report', args=[submission.intern_id])}?month={submission.year:04d}-{submission.month:02d}#sheet-submission")


@login_required
def sheet_document_download(request, pk):
    submission = get_object_or_404(SheetSubmission, pk=pk)
    allowed_intern(request, submission.intern_id)
    response = FileResponse(submission.file.open('rb'), as_attachment=True,
        filename=f'folha-enviada-{submission.intern_id}-{submission.year}-{submission.month:02d}-{submission.pk}{Path(submission.file.name).suffix.lower()}')
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
def export(request, pk, fmt):
    intern = allowed_intern(request, pk)
    year, month = period(request)
    sheet = MonthlySheet.objects.filter(intern=intern, year=year, month=month).first()
    data = sheet.snapshot if sheet else build_report(intern, year, month)
    digest = sheet.digest if sheet else ''
    if fmt == 'pdf':
        body, content_type = sheet_pdf(data, digest), 'application/pdf'
    elif fmt == 'xlsx':
        body, content_type = sheet_xlsx(data, digest), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        raise Http404
    response = HttpResponse(body, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="folha-{intern.pk}-{year}-{month:02d}.{fmt}"'
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
def signed_download(request, pk):
    sheet = get_object_or_404(MonthlySheet, pk=pk)
    allowed_intern(request, sheet.intern_id)
    if not sheet.signed_file:
        raise Http404
    response = FileResponse(sheet.signed_file.open('rb'), as_attachment=True,
                            filename=f'folha-assinada-{sheet.year}-{sheet.month:02d}{Path(sheet.signed_file.name).suffix}')
    response['Cache-Control'] = 'private, no-store'
    return response


CATALOGS = {
    'estagiarios': (Intern, InternForm, 'Estagiários e Bolsistas'),
    'locais': (Workplace, WorkplaceForm, 'Locais autorizados'),
    'feriados': (Holiday, HolidayForm, 'Feriados e recessos'),
    'instituicoes': (Organization, OrganizationForm, 'Instituições'),
}


@manager_required
def catalog(request, section):
    if section not in CATALOGS:
        raise Http404
    model, _, title = CATALOGS[section]
    objects = model.objects.all()
    if section == 'estagiarios':
        objects = objects.select_related('workplace', 'user')
    elif section == 'feriados':
        objects = objects.select_related('workplace')
    return render(request, 'clock/catalog.html', {'title': title, 'section': section,
        'objects': objects, 'national': sorted(national_holidays(timezone.localdate().year).items()) if section == 'feriados' else []})


@manager_required
def edit(request, section, pk=None):
    if section not in CATALOGS:
        raise Http404
    model, form_class, title = CATALOGS[section]
    obj = get_object_or_404(model, pk=pk) if pk else None
    form = form_class(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Cadastro salvo.')
        return redirect('catalog', section=section)
    return render(request, 'clock/form.html', {'title': f'{"Editar" if pk else "Cadastrar"} · {title}',
        'form': form, 'section': section, 'geo_setup': section == 'locais'})


@manager_required
@require_POST
def delete_holiday(request, pk):
    holiday = get_object_or_404(Holiday, pk=pk)
    holiday.delete()
    messages.success(request, 'Data removida do calendário. Folhas fechadas preservam o calendário original.')
    return redirect('catalog', section='feriados')


@manager_required
def correction(request, pk):
    intern = allowed_intern(request, pk)
    initial = {'day': timezone.localdate()}
    if request.method == 'GET':
        if day_param := request.GET.get('day'):
            try:
                target_day = date.fromisoformat(day_param)
                initial['day'] = target_day
                for rec in effective_records(intern, target_day.year, target_day.month, include_unapproved=True):
                    if rec.day == target_day:
                        initial[rec.kind] = timezone.localtime(rec.timestamp).strftime('%H:%M')
            except ValueError:
                pass
    form = CorrectionForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        times = {
            kind: form.cleaned_data[kind]
            for kind in ('entry', 'break_out', 'break_in', 'exit')
            if form.cleaned_data.get(kind) is not None
        }
        try:
            created = add_day_corrections(
                intern=intern,
                start_day=form.cleaned_data['day'],
                end_day=form.cleaned_data.get('end_day'),
                times=times,
                reason=form.cleaned_data['reason'],
                author=request.user,
            )
            messages.success(
                request,
                f'{len(created)} ajuste(s) registrado(s) com justificativa. As batidas originais foram preservadas.',
            )
            target = form.cleaned_data['day']
            return redirect(f"{reverse('report', args=[intern.pk])}?month={target:%Y-%m}")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, 'clock/correction.html', {'title': f'Ajuste de ponto · {intern.name}',
        'intern': intern, 'form': form, 'history': intern.corrections.select_related('author').order_by('-created_at')[:30]})
