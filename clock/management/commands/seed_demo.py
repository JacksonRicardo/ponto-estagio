from datetime import date
from getpass import getpass
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from clock.models import Intern, Organization, Workplace


class Command(BaseCommand):
    help = 'Cria demonstração local sem registros de ponto. Solicita senha, sem senha padrão.'

    @transaction.atomic
    def handle(self, *args, **options):
        user_model = get_user_model()
        if user_model.objects.filter(username__in=['gestor', 'estagiario']).exists():
            raise CommandError('Uma conta de demonstração já existe. Nenhuma senha foi alterada.')
        password = getpass('Senha para as contas locais gestor e estagiario: ')
        validate_password(password)
        organization = Organization.objects.create(name='Instituição de demonstração', address='Configure o endereço real')
        place = Workplace.objects.create(organization=organization, name='Unidade de demonstração — configurar',
            address='Substitua pelo endereço real', city='Natal', state='RN', latitude=-5.79, longitude=-35.20,
            active=False)
        user_model.objects.create_superuser('gestor', password=password)
        user = user_model.objects.create_user('estagiario', password=password)
        Intern.objects.create(user=user, name='Estagiário de demonstração', registration='DEMO-001',
            department='Aprendizagem', workplace=place, start_date=timezone.localdate())
        self.stdout.write(self.style.SUCCESS('Contas gestor e estagiario criadas. O local está INATIVO: configure as coordenadas antes de ativar.'))
