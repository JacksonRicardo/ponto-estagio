import math
from datetime import date
from pathlib import Path
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from .models import Holiday, Intern, Organization, Punch, Workplace


class StyledForm:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-select' if isinstance(field.widget, forms.Select) else 'form-control'
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}, format='%Y-%m-%d')


class StyledPasswordChangeForm(StyledForm, PasswordChangeForm):
    pass


class OrganizationForm(StyledForm, forms.ModelForm):
    class Meta:
        model = Organization
        fields = ['name', 'document', 'address']


class WorkplaceForm(StyledForm, forms.ModelForm):
    class Meta:
        model = Workplace
        fields = ['organization', 'name', 'address', 'city', 'state', 'latitude', 'longitude', 'radius_m', 'max_accuracy_m', 'active']
        help_texts = {'latitude': 'Coordenada decimal, por exemplo -5.79. Use o botão para obter sua posição.',
                      'radius_m': 'A distância ao centro deve estar dentro deste raio.',
                      'max_accuracy_m': 'Batidas com incerteza maior que este limite serão recusadas.'}

    def clean(self):
        data = super().clean()
        for key in ['latitude', 'longitude']:
            if key in data and not math.isfinite(data[key]):
                self.add_error(key, 'Informe uma coordenada finita.')
        return data


class InternForm(StyledForm, forms.ModelForm):
    daily_minutes = forms.TypedChoiceField(
        label='Jornada diária', choices=[(240, '4 horas por dia'), (360, '6 horas por dia')],
        coerce=int, widget=forms.RadioSelect, initial=360)
    username = forms.CharField(label='Usuário de acesso', max_length=100)
    email = forms.EmailField(label='E-mail', required=False)
    password = forms.CharField(label='Senha inicial / nova senha', widget=forms.PasswordInput, required=False,
        help_text='Obrigatória ao cadastrar. Ao editar, deixe vazia para manter a senha.')

    class Meta:
        model = Intern
        fields = ['name', 'registration', 'kind', 'role', 'department', 'workplace', 'daily_minutes', 'start_date', 'end_date', 'active']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['username'].initial = self.instance.user.username
            self.fields['email'].initial = self.instance.user.email

    def clean_username(self):
        username = self.cleaned_data['username']
        qs = get_user_model().objects.filter(username=username)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise forms.ValidationError('Usuário já cadastrado.')
        return username

    def clean(self):
        data = super().clean()
        password = data.get('password')
        if not self.instance.pk and not password:
            self.add_error('password', 'Informe a senha inicial.')
        if password:
            candidate = get_user_model()(username=data.get('username', ''), email=data.get('email', ''))
            try:
                validate_password(password, candidate)
            except forms.ValidationError as exc:
                self.add_error('password', exc)
        if data.get('start_date') and data.get('end_date') and data['end_date'] < data['start_date']:
            self.add_error('end_date', 'O fim deve ser posterior ao início.')
        return data

    @transaction.atomic
    def save(self, commit=True):
        obj = super().save(commit=False)
        user = obj.user if obj.pk else get_user_model()()
        user.username = self.cleaned_data['username']
        user.email = self.cleaned_data['email']
        user.first_name = self.cleaned_data['name'][:150]
        user.is_active = self.cleaned_data['active']
        if self.cleaned_data.get('password'):
            user.set_password(self.cleaned_data['password'])
        user.save()
        obj.user = user
        obj.save()
        return obj


class HolidayForm(StyledForm, forms.ModelForm):
    class Meta:
        model = Holiday
        fields = ['name', 'date', 'kind', 'workplace']


class SignedUploadForm(StyledForm, forms.Form):
    file = forms.FileField(label='Folha de ponto em PDF (até 5 MB)',
                          widget=forms.ClearableFileInput(attrs={'accept': '.pdf,application/pdf'}))
    confirm = forms.BooleanField(label='Conferi o arquivo e confirmo que ele corresponde à minha folha de ponto da competência selecionada.')

    def clean_file(self):
        upload = self.cleaned_data['file']
        suffix = Path(upload.name).suffix.lower()
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError('O tamanho máximo é 5 MB.')
        if suffix != '.pdf':
            raise forms.ValidationError('Envie a folha no formato PDF.')
        if not upload.read(5) == b'%PDF-':
            raise forms.ValidationError('Arquivo PDF inválido.')
        upload.seek(max(0, upload.size - 1024))
        if b'%%EOF' not in upload.read():
            raise forms.ValidationError('Arquivo PDF incompleto ou inválido.')
        upload.seek(0)
        return upload


class CorrectionForm(StyledForm, forms.Form):
    day = forms.DateField(label='Data (ou início do período)')
    end_day = forms.DateField(
        label='Data final (opcional — para vários dias)',
        required=False,
        help_text='Deixe vazio para ajustar um único dia. Se preencher, aplica aos dias úteis do período.',
    )
    entry = forms.TimeField(
        label='Entrada',
        required=False,
        widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
    )
    exit = forms.TimeField(
        label='Saída',
        required=False,
        widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
    )
    break_out = forms.TimeField(
        label='Saída para intervalo (opcional)',
        required=False,
        widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
    )
    break_in = forms.TimeField(
        label='Retorno do intervalo (opcional)',
        required=False,
        widget=forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
    )
    reason = forms.CharField(
        label='Justificativa',
        min_length=10,
        max_length=500,
        widget=forms.Textarea(attrs={'rows': 3, 'placeholder': 'Descreva o motivo do ajuste ou esquecimento.'}),
    )

    def clean(self):
        data = super().clean()
        time_fields = [k for k in ('entry', 'break_out', 'break_in', 'exit') if data.get(k) is not None]
        if not time_fields:
            raise forms.ValidationError('Informe pelo menos um horário para registrar ou ajustar.')
        if data.get('day') and data.get('end_day') and data['end_day'] < data['day']:
            self.add_error('end_day', 'A data final deve ser igual ou posterior à data inicial.')
        ordered = [data[k] for k in ('entry', 'break_out', 'break_in', 'exit') if data.get(k) is not None]
        if ordered != sorted(ordered) or len(set(ordered)) != len(ordered):
            raise forms.ValidationError('Os horários informados devem estar em ordem crescente (Entrada < Intervalo < Saída).')
        return data
