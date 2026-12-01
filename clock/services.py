import calendar
import hashlib
import json
import math
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from .calendar import calendar_for
from .models import Correction, Intern, MonthlySheet, Punch, SheetSubmission


def reverse_geocode(latitude, longitude, timeout=2.0):
    """Obtém nome da rua/bairro via Nominatim (OSM) com fallback silencioso se offline."""
    enabled = getattr(settings, 'REVERSE_GEOCODE_ENABLED', 'test' not in sys.argv)
    if not enabled:
        return ''
    query = urllib.parse.urlencode({
        'format': 'jsonv2',
        'lat': f'{latitude:.6f}',
        'lon': f'{longitude:.6f}',
        'zoom': 18,
        'addressdetails': 1,
        'accept-language': 'pt-BR',
    })
    req = urllib.request.Request(
        f'https://nominatim.openstreetmap.org/reverse?{query}',
        headers={'User-Agent': 'PontoEstagioSenacRN/1.0'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
    except Exception:
        return ''
    addr = payload.get('address') or {}
    road = addr.get('road') or addr.get('pedestrian') or addr.get('street') or ''
    if road and addr.get('house_number'):
        road = f"{road}, {addr['house_number']}"
    district = addr.get('suburb') or addr.get('neighbourhood') or addr.get('quarter') or ''
    city = addr.get('city') or addr.get('town') or addr.get('municipality') or ''
    parts = [part for part in (road, district, city) if part]
    if parts:
        return ' · '.join(parts)
    return payload.get('display_name', '')[:160]


def duration(minutes):
    sign = '-' if minutes < 0 else ''
    return f'{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}'


def distance(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2-p1)/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(math.radians(lon2-lon1)/2)**2
    return 6371000 * 2 * math.asin(math.sqrt(min(1, max(0, a))))


def sequence(intern, kinds=()):
    # Permite concluir um intervalo iniciado antes da mudança de fluxo.
    if 'break_out' in kinds or 'break_in' in kinds:
        return ['entry', 'break_out', 'break_in', 'exit']
    return ['entry', 'exit']


def effective_records(intern, year, month, *, include_unapproved=False):
    punches = intern.punches.filter(day__year=year, day__month=month).select_related('reviewed_by')
    if not include_unapproved:
        punches = punches.filter(review_status__in=[Punch.ReviewStatus.NORMAL, Punch.ReviewStatus.APPROVED])
    records = {(p.day, p.kind): p for p in punches}
    for p in intern.corrections.filter(day__year=year, day__month=month):
        records[p.day, p.kind] = p
    return sorted(records.values(), key=lambda p: p.timestamp)


@transaction.atomic
def add_correction(intern, kind, timestamp, reason, author):
    intern = Intern.objects.select_for_update().get(pk=intern.pk)
    day = timezone.localdate(timestamp)
    if timestamp > timezone.now():
        raise ValidationError('O ajuste não pode estar no futuro.')
    if day < intern.start_date or (intern.end_date and day > intern.end_date):
        raise ValidationError('Data fora do vínculo.')
    if MonthlySheet.objects.filter(intern=intern, year=day.year, month=day.month).exists():
        raise ValidationError('Competência fechada. Não é possível ajustar.')
    if kind not in dict(Punch.KINDS):
        raise ValidationError('Esta batida não pertence à jornada cadastrada.')
    if len(reason.strip()) < 10:
        raise ValidationError('Descreva a justificativa com pelo menos 10 caracteres.')
    values = {p.kind: p.timestamp for p in effective_records(intern, day.year, day.month, include_unapproved=True) if p.day == day}
    values[kind] = timestamp
    ordered = [values[k] for k, _ in Punch.KINDS if k in values]
    if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
        raise ValidationError('Os horários precisam seguir a ordem da jornada.')
    return Correction.objects.create(intern=intern, day=day, kind=kind, timestamp=timestamp, reason=reason.strip(), author=author)


@transaction.atomic
def add_day_corrections(intern, *, start_day, end_day=None, times, reason, author):
    """Registra ajustes em lote (vários horários de um dia ou período) com justificativa."""
    intern = Intern.objects.select_for_update().select_related('workplace').get(pk=intern.pk)
    end_day = end_day or start_day
    if end_day < start_day:
        raise ValidationError('A data final deve ser igual ou posterior à data inicial.')
    if (end_day - start_day).days > 62:
        raise ValidationError('Ajuste em período de no máximo 62 dias por vez.')
    if not times:
        raise ValidationError('Informe pelo menos um horário para ajustar.')
    if len(reason.strip()) < 10:
        raise ValidationError('Descreva a justificativa com pelo menos 10 caracteres.')
    for kind in times:
        if kind not in dict(Punch.KINDS):
            raise ValidationError('Tipo de batida inválido.')

    if start_day == end_day:
        if start_day < intern.start_date or (intern.end_date and start_day > intern.end_date):
            raise ValidationError('Data fora do vínculo.')
        target_days = [start_day]
    else:
        years = range(start_day.year, end_day.year + 1)
        holidays = set()
        for yr in years:
            holidays.update(calendar_for(intern.workplace, yr).keys())
        target_days = []
        cursor = start_day
        while cursor <= end_day:
            active = cursor >= intern.start_date and (not intern.end_date or cursor <= intern.end_date)
            if active and cursor.weekday() < 5 and cursor not in holidays:
                target_days.append(cursor)
            cursor += timedelta(days=1)
        if not target_days:
            raise ValidationError('Nenhum dia útil ativo encontrado no período informado.')

    tz = timezone.get_current_timezone()
    now = timezone.now()
    closed_cache = {}
    created = []
    clean_reason = reason.strip()

    for day in target_days:
        ym = (day.year, day.month)
        if ym not in closed_cache:
            closed_cache[ym] = MonthlySheet.objects.filter(intern=intern, year=day.year, month=day.month).exists()
        if closed_cache[ym]:
            raise ValidationError(f'Competência {day:%m/%Y} fechada. Não é possível ajustar.')

        day_stamps = {
            kind: timezone.make_aware(datetime.combine(day, tm), tz)
            for kind, tm in times.items()
        }
        if any(ts > now for ts in day_stamps.values()):
            raise ValidationError('O ajuste não pode estar no futuro.')

        values = {p.kind: p.timestamp for p in effective_records(intern, day.year, day.month, include_unapproved=True) if p.day == day}
        values.update(day_stamps)
        if ('break_out' in values) != ('break_in' in values):
            raise ValidationError(f'No dia {day:%d/%m/%Y}, informe saída e retorno do intervalo juntos.')
        ordered = [values[k] for k, _ in Punch.KINDS if k in values]
        if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
            raise ValidationError(f'Os horários do dia {day:%d/%m/%Y} precisam seguir a ordem da jornada.')

        for kind, _ in Punch.KINDS:
            if kind in day_stamps:
                created.append(
                    Correction.objects.create(
                        intern=intern,
                        day=day,
                        kind=kind,
                        timestamp=day_stamps[kind],
                        reason=clean_reason,
                        author=author,
                    )
                )
    return created


@transaction.atomic
def register_punch(intern, *, kind, latitude, longitude, accuracy, request_id):
    # Serialização por estagiário no PostgreSQL; constraint também protege SQLite.
    intern = Intern.objects.select_for_update().select_related('user', 'workplace').get(pk=intern.pk)
    previous = Punch.objects.filter(request_id=request_id).first()
    if previous:
        if previous.intern_id != intern.pk:
            raise ValidationError('Identificador de batida inválido.')
        return previous
    now = timezone.now()
    today = timezone.localdate(now)
    if not intern.active or not intern.user.is_active or not intern.workplace.active:
        raise ValidationError('Cadastro ou local inativo. Procure o gestor.')
    if today < intern.start_date or (intern.end_date and today > intern.end_date):
        raise ValidationError('Data fora do período do vínculo.')
    if MonthlySheet.objects.filter(intern=intern, year=today.year, month=today.month).exists():
        raise ValidationError('Esta competência já está fechada.')
    holidays = calendar_for(intern.workplace, today.year)
    if today in holidays:
        raise ValidationError(f'Hoje é feriado ({holidays[today]}). Batidas bloqueadas.')
    if today.weekday() >= 5:
        raise ValidationError('Hoje é fim de semana. Batidas bloqueadas.')
    try:
        lat, lon, acc = float(latitude), float(longitude), float(accuracy)
    except (TypeError, ValueError, OverflowError):
        raise ValidationError('Localização inválida. Atualize a posição.')
    if not all(math.isfinite(v) for v in [lat, lon, acc]) or not -90 <= lat <= 90 or not -180 <= lon <= 180 or acc <= 0:
        raise ValidationError('Coordenadas ou precisão inválidas.')
    place = intern.workplace
    if acc > place.max_accuracy_m:
        raise ValidationError(f'Precisão insuficiente (±{acc:.0f} m). O limite é ±{place.max_accuracy_m} m. Tente perto de uma janela ou ao ar livre.')
    dist = distance(lat, lon, place.latitude, place.longitude)
    outside = dist > place.radius_m
    punches = [p for p in effective_records(intern, today.year, today.month, include_unapproved=True) if p.day == today]
    expected = sequence(intern, [p.kind for p in punches])
    if ([p.kind for p in punches] != expected[:len(punches)] or
            len(punches) >= len(expected) or kind != expected[len(punches)]):
        raise ValidationError('Sequência inválida ou batida já registrada. Atualize a página.')
    if punches and (now - punches[-1].timestamp).total_seconds() < 30:
        raise ValidationError('Aguarde pelo menos 30 segundos entre as batidas.')
    street = reverse_geocode(lat, lon)
    return Punch.objects.create(intern=intern, day=today, kind=kind, timestamp=now, latitude=lat,
        longitude=lon, accuracy_m=acc, distance_m=dist, workplace=place, request_id=request_id,
        review_status=Punch.ReviewStatus.PENDING if outside else Punch.ReviewStatus.NORMAL,
        location_snapshot={'name': place.name, 'address': place.address, 'street': street,
                           'latitude': place.latitude, 'longitude': place.longitude,
                           'radius_m': place.radius_m, 'max_accuracy_m': place.max_accuracy_m,
                           'has_break': 'break_out' in expected})


@transaction.atomic
def review_punch(punch, *, decision, note, author):
    if not author.is_active or not author.is_staff:
        raise ValidationError('Apenas gestores podem validar a localidade.')
    Intern.objects.select_for_update().get(pk=punch.intern_id)
    punch = Punch.objects.select_for_update().get(pk=punch.pk)
    if decision not in [Punch.ReviewStatus.APPROVED, Punch.ReviewStatus.REJECTED]:
        raise ValidationError('Decisão inválida.')
    if punch.review_status != Punch.ReviewStatus.PENDING:
        raise ValidationError('Este registro já foi analisado ou não precisa de aprovação.')
    if MonthlySheet.objects.filter(intern=punch.intern, year=punch.day.year, month=punch.day.month).exists():
        raise ValidationError('Competência fechada. Não é possível validar este registro.')
    note = note.strip()
    if not 10 <= len(note) <= 500:
        raise ValidationError('Informe uma justificativa de 10 a 500 caracteres.')
    updated = Punch.objects.filter(pk=punch.pk, review_status=Punch.ReviewStatus.PENDING).update(
        review_status=decision, reviewed_by=author, reviewed_at=timezone.now(), review_note=note)
    if not updated:
        raise ValidationError('Este registro já foi analisado por outro gestor. Atualize a página.')
    punch.refresh_from_db()
    return punch


def build_report(intern, year, month):
    holidays = calendar_for(intern.workplace, year)
    punches = effective_records(intern, year, month)
    by_day = {}
    for punch in punches:
        by_day.setdefault(punch.day, []).append(punch)
    evidence_by_day = {}
    for record in effective_records(intern, year, month, include_unapproved=True):
        evidence_by_day.setdefault(record.day, []).append(record)
    pending_days = set(intern.punches.filter(day__year=year, day__month=month,
                        review_status=Punch.ReviewStatus.PENDING).values_list('day', flat=True))
    rows, total, expected_total = [], 0, 0
    today = timezone.localdate()
    labels = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']
    for n in range(1, calendar.monthrange(year, month)[1]+1):
        day = date(year, month, n)
        daily = by_day.get(day, [])
        values = {p.kind: p for p in daily}
        active = day >= intern.start_date and (not intern.end_date or day <= intern.end_date)
        expected = intern.daily_minutes if active and day.weekday() < 5 and day not in holidays and day <= today else 0
        seconds = 0
        if 'break_out' in values:
            seconds += max(0, (values['break_out'].timestamp-values['entry'].timestamp).total_seconds()) if 'entry' in values else 0
            if 'exit' in values and 'break_in' in values:
                seconds += max(0, (values['exit'].timestamp-values['break_in'].timestamp).total_seconds())
        elif 'entry' in values and 'exit' in values:
            seconds = max(0, (values['exit'].timestamp-values['entry'].timestamp).total_seconds())
        worked = int(seconds // 60)
        required = sequence(intern, values)
        incomplete = bool(daily) and any(k not in values for k in required)
        status = holidays.get(day) or ('Fim de semana' if day.weekday() >= 5 else
                 'Fora do vínculo' if not active else 'Futuro' if day > today else
                 'Pendente' if incomplete else 'Registrado' if daily else 'Sem registro')
        if any(isinstance(p, Correction) for p in daily):
            status += ' · Ajuste manual'
        evidence = evidence_by_day.get(day, [])
        rejected = any(isinstance(p, Punch) and p.review_status == Punch.ReviewStatus.REJECTED for p in evidence)
        if day in pending_days:
            status = 'Aguardando aprovação de localidade'
            worked = 0
            incomplete = True
        elif rejected:
            status += ' · Registro recusado'
        rows.append({'day': day.isoformat(), 'label': f'{n:02d} · {labels[day.weekday()]}',
            'entry': timezone.localtime(values['entry'].timestamp).strftime('%H:%M') if 'entry' in values else '—',
            'break_out': timezone.localtime(values['break_out'].timestamp).strftime('%H:%M') if 'break_out' in values else '—',
            'break_in': timezone.localtime(values['break_in'].timestamp).strftime('%H:%M') if 'break_in' in values else '—',
            'exit': timezone.localtime(values['exit'].timestamp).strftime('%H:%M') if 'exit' in values else '—',
            'worked': duration(worked), 'expected': duration(expected), 'status': status,
            'pending': incomplete, 'pending_review': day in pending_days,
            'off': day.weekday() >= 5 or day in holidays,
            'holiday_name': holidays.get(day, ''),
            'is_holiday': day in holidays,
            'locations': [{'kind': p.get_kind_display(), 'time': timezone.localtime(p.timestamp).isoformat(),
                'latitude': getattr(p, 'latitude', None), 'longitude': getattr(p, 'longitude', None),
                'accuracy_m': round(p.accuracy_m, 1) if isinstance(p, Punch) else None,
                'distance_m': round(p.distance_m, 1) if isinstance(p, Punch) else None,
                'manual': isinstance(p, Correction), 'reason': getattr(p, 'reason', ''),
                'author': p.author.username if isinstance(p, Correction) else '',
                'street': p.street_address if isinstance(p, Punch) else '',
                'review_status': p.get_review_status_display() if isinstance(p, Punch) else '',
                'reviewer': p.reviewed_by.username if isinstance(p, Punch) and p.reviewed_by else '',
                'review_note': p.review_note if isinstance(p, Punch) else '',
                'reviewed_at': p.reviewed_at.isoformat() if isinstance(p, Punch) and p.reviewed_at else '',
                'workplace': p.location_snapshot if isinstance(p, Punch) else {'name': 'Ajuste manual pelo gestor'}} for p in evidence]})
        total += worked
        expected_total += expected
    org = intern.workplace.organization
    return {'intern': intern.name, 'registration': intern.registration, 'role': intern.role,
        'kind': intern.get_kind_display(),
        'department': intern.department, 'organization': org.name, 'document': org.document,
        'address': intern.workplace.address, 'workplace': intern.workplace.name,
        'daily_hours': intern.daily_hours,
        'year': year, 'month': month, 'rows': rows, 'total': duration(total),
        'expected': duration(expected_total), 'balance': duration(total-expected_total),
        'pending': sum(r['pending'] for r in rows),
        'pending_reviews': intern.punches.filter(day__year=year, day__month=month,
                            review_status=Punch.ReviewStatus.PENDING).count(),
        'timezone': 'America/Sao_Paulo'}


@transaction.atomic
def close_month(intern, year, month, user):
    intern = Intern.objects.select_for_update().select_related('workplace__organization').get(pk=intern.pk)
    if (year, month) >= (timezone.localdate().year, timezone.localdate().month):
        raise ValidationError('O fechamento fica disponível após o último dia do mês.')
    sheet = MonthlySheet.objects.filter(intern=intern, year=year, month=month).first()
    if sheet:
        return sheet
    if intern.punches.filter(day__year=year, day__month=month, review_status=Punch.ReviewStatus.PENDING).exists():
        raise ValidationError('Existem registros de outra localidade aguardando aprovação do gestor.')
    report = build_report(intern, year, month)
    if report['pending']:
        raise ValidationError('Existem dias com batidas incompletas. Revise os registros antes de fechar.')
    digest = hashlib.sha256(json.dumps(report, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return MonthlySheet.objects.create(intern=intern, year=year, month=month, snapshot=report, digest=digest, closed_by=user)


@transaction.atomic
def submit_sheet(intern, *, year, month, file, author):
    intern = Intern.objects.select_for_update().get(pk=intern.pk)
    if author.is_staff or author.pk != intern.user_id or not author.is_active:
        raise ValidationError('A folha deve ser enviada pelo próprio estagiário ou bolsista.')
    today = timezone.localdate()
    if not 2000 <= year <= 2100 or not 1 <= month <= 12 or (year, month) > (today.year, today.month):
        raise ValidationError('Selecione uma competência atual ou anterior para enviar a folha.')
    if (year, month) < (intern.start_date.year, intern.start_date.month) or (
            intern.end_date and (year, month) > (intern.end_date.year, intern.end_date.month)):
        raise ValidationError('A competência está fora do período do vínculo.')
    if SheetSubmission.objects.filter(intern=intern, year=year, month=month, status='pending').exists():
        raise ValidationError('Já existe uma folha desta competência aguardando aprovação do gestor.')
    # A validação também ocorre aqui para proteger chamadas fora da view.
    from .forms import SignedUploadForm
    form = SignedUploadForm({'confirm': True}, {'file': file})
    if not form.is_valid():
        raise ValidationError([str(error) for errors in form.errors.values() for error in errors])
    checksum = hashlib.sha256()
    for chunk in file.chunks():
        checksum.update(chunk)
    file.seek(0)
    closed = MonthlySheet.objects.filter(intern=intern, year=year, month=month).first()
    snapshot = closed.snapshot if closed else build_report(intern, year, month)
    submission = SheetSubmission(intern=intern, year=year, month=month, file=file,
        file_sha256=checksum.hexdigest(), report_snapshot=snapshot, submitted_by=author)
    try:
        submission.save()
    except Exception:
        if submission.file._committed:
            submission.file.storage.delete(submission.file.name)
        raise
    return submission


@transaction.atomic
def review_sheet(submission, *, decision, note, author):
    if not author.is_staff or not author.is_active:
        raise ValidationError('Apenas gestores podem aprovar ou recusar folhas.')
    Intern.objects.select_for_update().get(pk=submission.intern_id)
    submission = SheetSubmission.objects.select_for_update().get(pk=submission.pk)
    if decision not in [SheetSubmission.Status.APPROVED, SheetSubmission.Status.REJECTED]:
        raise ValidationError('Decisão inválida.')
    if submission.status != SheetSubmission.Status.PENDING:
        raise ValidationError('Esta folha já foi analisada. Atualize a página.')
    note = note.strip()
    if not 10 <= len(note) <= 500:
        raise ValidationError('Informe uma justificativa de 10 a 500 caracteres.')
    updated = SheetSubmission.objects.filter(pk=submission.pk, status='pending').update(
        status=decision, reviewed_by=author, reviewed_at=timezone.now(), review_note=note)
    if not updated:
        raise ValidationError('Esta folha já foi analisada por outro gestor. Atualize a página.')
    submission.refresh_from_db()
    return submission
