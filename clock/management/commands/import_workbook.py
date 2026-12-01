import hashlib
import json
from datetime import date
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook
from clock.models import Intern, Workplace


def inspect_workbook(path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheets = []
    for sheet in workbook:
        rows = list(sheet.iter_rows(values_only=True))
        names, roles, department = [], [], ''
        for row in rows[:11]:
            for value in row:
                if not isinstance(value, str):
                    continue
                if 'EMPREGADO(A):' in value:
                    name = value.split(':', 1)[1].strip()
                    if name:
                        names.append(name)
                if value.strip().startswith('FUNÇÃO:'):
                    role = value.split(':', 1)[1].strip()
                    if role:
                        roles.append(role)
                if value.strip().lower().startswith('setor:'):
                    department = value.split(':', 1)[1].strip()
        sheets.append({'sheet': sheet.title, 'name': names[-1] if names else '',
                       'role': roles[-1] if roles else 'Estagiário(a)', 'department': department})
    workbook.close()
    return sheets


class Command(BaseCommand):
    help = 'Analisa a planilha; com --apply importa somente pessoas, inativas e sem senha. Não importa batidas nem adivinha ano/coordenadas.'

    def add_arguments(self, parser):
        parser.add_argument('path')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--workplace', type=int)
        parser.add_argument('--start-date', help='Data inicial do vínculo (AAAA-MM-DD)')

    @transaction.atomic
    def handle(self, *args, **options):
        sheets = inspect_workbook(options['path'])
        self.stdout.write(json.dumps(sheets, ensure_ascii=False, indent=2))
        if not options['apply']:
            self.stdout.write('Análise concluída. Nenhum cadastro foi alterado.')
            return
        if not options['workplace'] or not options['start_date']:
            raise CommandError('Informe --workplace e --start-date para confirmar local e vínculo.')
        try:
            workplace = Workplace.objects.get(pk=options['workplace'])
            start = date.fromisoformat(options['start_date'])
        except (Workplace.DoesNotExist, ValueError) as exc:
            raise CommandError(str(exc))
        for row in sheets:
            if not row['name']:
                continue
            token = hashlib.sha256(row['name'].casefold().encode()).hexdigest()[:16]
            username = f'importado_{token}'
            if Intern.objects.filter(user__username=username).exists():
                continue
            user, created = get_user_model().objects.get_or_create(username=username, defaults={'is_active': False})
            if not created:
                raise CommandError(f'Usuário {username} já existe sem perfil. Revise antes de importar.')
            user.set_unusable_password()
            user.save()
            Intern.objects.create(user=user, name=row['name'], role=row['role'], source_sheet=row['sheet'],
                registration=f'IMPORT-{token}', workplace=workplace, start_date=start,
                department=row['department'] or 'A confirmar', active=False)
        self.stdout.write(self.style.SUCCESS('Pessoas importadas inativas. Revise matrícula, vínculo, local e defina senha antes de ativar.'))
