import uuid
from pathlib import Path
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone


class Organization(models.Model):
    name = models.CharField('instituição', max_length=200)
    document = models.CharField('CNPJ', max_length=30, blank=True)
    address = models.CharField('endereço', max_length=250, blank=True)

    class Meta:
        verbose_name = 'instituição'
        verbose_name_plural = 'instituições'

    def __str__(self):
        return self.name


class Workplace(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, verbose_name='instituição')
    name = models.CharField('nome do local', max_length=120)
    address = models.CharField('endereço', max_length=250)
    city = models.CharField('município', max_length=120)
    state = models.CharField('UF', max_length=2, default='RN')
    latitude = models.FloatField('latitude', validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.FloatField('longitude', validators=[MinValueValidator(-180), MaxValueValidator(180)])
    radius_m = models.PositiveIntegerField('raio permitido (m)', default=200, validators=[MinValueValidator(10), MaxValueValidator(10000)])
    max_accuracy_m = models.PositiveIntegerField('incerteza máxima (m)', default=100, validators=[MinValueValidator(5), MaxValueValidator(5000)])
    active = models.BooleanField('ativo', default=True)

    class Meta:
        verbose_name = 'local autorizado'
        verbose_name_plural = 'locais autorizados'

    def __str__(self):
        return self.name


class Intern(models.Model):
    KIND_INTERN = 'intern'
    KIND_SCHOLAR = 'scholar'
    KIND_CHOICES = [
        (KIND_INTERN, 'Estagiário(a)'),
        (KIND_SCHOLAR, 'Bolsista'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='intern')
    name = models.CharField('nome completo', max_length=180)
    registration = models.CharField('matrícula', max_length=40, unique=True)
    kind = models.CharField('tipo de vínculo', max_length=10, choices=KIND_CHOICES, default=KIND_INTERN)
    role = models.CharField('função', max_length=80, default='Estagiário(a)')
    department = models.CharField('setor', max_length=120)
    workplace = models.ForeignKey(Workplace, on_delete=models.PROTECT, verbose_name='local autorizado')
    daily_minutes = models.PositiveIntegerField('jornada diária (minutos)', default=360, validators=[MinValueValidator(60), MaxValueValidator(480)])
    has_break = models.BooleanField('registrar saída e retorno do intervalo', default=True)
    start_date = models.DateField('início do vínculo')
    end_date = models.DateField('fim do vínculo', null=True, blank=True)
    active = models.BooleanField('ativo', default=True)
    source_sheet = models.CharField(max_length=100, blank=True, editable=False)

    @property
    def daily_hours(self):
        return self.daily_minutes / 60

    @property
    def initials(self):
        parts = self.name.split()
        return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else '')).upper() if parts else '?'

    class Meta:
        ordering = ['name']
        verbose_name = 'estagiário / bolsista'
        verbose_name_plural = 'estagiários e bolsistas'

    def __str__(self):
        return self.name


class Holiday(models.Model):
    name = models.CharField('descrição', max_length=150)
    date = models.DateField('data')
    workplace = models.ForeignKey(Workplace, on_delete=models.PROTECT, null=True, blank=True, verbose_name='local (vazio = todos)')
    kind = models.CharField('tipo', max_length=15, choices=[('local', 'Feriado local/estadual'), ('recess', 'Recesso'), ('optional', 'Ponto facultativo')], default='local')

    class Meta:
        ordering = ['date']
        verbose_name = 'feriado ou recesso'
        verbose_name_plural = 'feriados e recessos'

    def __str__(self):
        return f'{self.date:%d/%m/%Y} • {self.name}'


class Punch(models.Model):
    class ReviewStatus(models.TextChoices):
        NORMAL = 'normal', 'Local autorizado'
        PENDING = 'pending', 'Aguardando aprovação'
        APPROVED = 'approved', 'Localidade aprovada'
        REJECTED = 'rejected', 'Localidade recusada'

    KINDS = [('entry', 'Entrada'), ('break_out', 'Saída para intervalo'), ('break_in', 'Retorno do intervalo'), ('exit', 'Saída')]
    intern = models.ForeignKey(Intern, on_delete=models.PROTECT, related_name='punches')
    day = models.DateField('dia')
    kind = models.CharField('batida', max_length=12, choices=KINDS)
    timestamp = models.DateTimeField('horário')
    latitude = models.FloatField()
    longitude = models.FloatField()
    accuracy_m = models.FloatField('precisão (m)')
    distance_m = models.FloatField('distância (m)')
    workplace = models.ForeignKey(Workplace, on_delete=models.PROTECT)
    location_snapshot = models.JSONField(default=dict)
    request_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    review_status = models.CharField('validação da localidade', max_length=10,
                                    choices=ReviewStatus.choices, default=ReviewStatus.NORMAL, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='gestor da análise',
                                    null=True, blank=True, related_name='reviewed_punches')
    reviewed_at = models.DateTimeField('data da análise', null=True, blank=True)
    review_note = models.CharField('justificativa da decisão', max_length=500, blank=True)

    class Meta:
        ordering = ['timestamp']
        verbose_name = 'registro de ponto'
        verbose_name_plural = 'registros de ponto'
        constraints = [models.UniqueConstraint(fields=['intern', 'day', 'kind'], name='unique_daily_punch')]
        indexes = [models.Index(fields=['intern', 'day'])]

    @property
    def pending_review(self):
        return self.review_status == self.ReviewStatus.PENDING

    @property
    def street_address(self):
        snap = self.location_snapshot or {}
        if self.review_status != self.ReviewStatus.NORMAL and not snap.get('street'):
            return 'Outra localidade (endereço não identificado)'
        return snap.get('street') or snap.get('address') or self.workplace.address


def signed_path(instance, filename):
    return f'signed/{instance.intern_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class Correction(models.Model):
    intern = models.ForeignKey(Intern, on_delete=models.PROTECT, related_name='corrections')
    day = models.DateField('dia')
    kind = models.CharField('batida', max_length=12, choices=Punch.KINDS)
    timestamp = models.DateTimeField('horário')
    reason = models.CharField('justificativa', max_length=500)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='gestor do ajuste')
    created_at = models.DateTimeField('criado em', auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']
        verbose_name = 'ajuste de horário'
        verbose_name_plural = 'ajustes de horário'


class MonthlySheet(models.Model):
    intern = models.ForeignKey(Intern, on_delete=models.PROTECT, related_name='sheets')
    year = models.PositiveIntegerField('ano')
    month = models.PositiveSmallIntegerField('mês')
    snapshot = models.JSONField()
    digest = models.CharField(max_length=64)
    closed_at = models.DateTimeField('fechada em', auto_now_add=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='gestor do fechamento')
    signed_file = models.FileField(upload_to=signed_path, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'competência fechada'
        verbose_name_plural = 'competências fechadas'
        constraints = [models.UniqueConstraint(fields=['intern', 'year', 'month'], name='unique_monthly_sheet')]


def sheet_document_path(instance, filename):
    return f'sheets/{instance.intern_id}/{instance.year:04d}-{instance.month:02d}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class SheetSubmission(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Aguardando aprovação'
        APPROVED = 'approved', 'Folha aprovada'
        REJECTED = 'rejected', 'Folha recusada'

    intern = models.ForeignKey(Intern, on_delete=models.PROTECT, related_name='sheet_submissions')
    year = models.PositiveIntegerField('ano')
    month = models.PositiveSmallIntegerField('mês')
    file = models.FileField(upload_to=sheet_document_path)
    file_sha256 = models.CharField(max_length=64, blank=True)
    report_snapshot = models.JSONField(default=dict)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='enviada por',
                                     related_name='submitted_sheets')
    uploaded_at = models.DateTimeField('enviada em', default=timezone.now, editable=False)
    status = models.CharField('situação', max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, verbose_name='gestor da análise',
                                    related_name='reviewed_sheets', null=True, blank=True)
    reviewed_at = models.DateTimeField('data da análise', null=True, blank=True)
    review_note = models.CharField('justificativa da decisão', max_length=500, blank=True)

    class Meta:
        ordering = ['-uploaded_at', '-pk']
        verbose_name = 'folha enviada'
        verbose_name_plural = 'folhas enviadas'
        constraints = [models.UniqueConstraint(fields=['intern', 'year', 'month'],
                       condition=models.Q(status='pending'), name='one_pending_sheet_submission')]
        indexes = [models.Index(fields=['intern', 'year', 'month'])]
