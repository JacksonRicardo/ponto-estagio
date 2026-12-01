"""QA local com banco temporário e Chrome instalado. Não altera o banco da aplicação."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix='ponto-qa-') as directory:
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        os.environ['PONTO_DB_PATH'] = str(Path(directory) / 'qa.sqlite3')
        os.environ['DJANGO_DEBUG'] = '1'
        import django
        django.setup()
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.test import Client
        from django.utils import timezone
        from clock.models import Intern, Organization, Workplace
        from clock.exports import sheet_pdf, sheet_xlsx
        from clock.services import build_report
        from clock.calendar import calendar_for

        call_command('migrate', verbosity=0)
        org = Organization.objects.create(name='Instituto de Aprendizagem', document='00.000.000/0001-00', address='Rua da Aprendizagem, 100')
        place = Workplace.objects.create(organization=org, name='Unidade Natal', address='Rua da Aprendizagem, 100, Natal/RN',
            city='Natal', state='RN', latitude=-5.79, longitude=-35.20)
        manager = get_user_model().objects.create_user(username='gestor_qa', first_name='Camila', is_staff=True)
        user = get_user_model().objects.create_user(username='ana_qa', first_name='Ana')
        intern = Intern.objects.create(user=user, name='Ana Oliveira', registration='EST-001', department='Tecnologia e inovação',
            workplace=place, start_date=date(2026, 1, 1))
        for i, (name, department) in enumerate([('Bruno Santos', 'Suporte online'), ('Mariana Costa', 'Senac Labs'), ('Pedro Almeida', 'Tecnologia')], 2):
            u = get_user_model().objects.create_user(username=f'qa_{i}')
            Intern.objects.create(user=u, name=name, registration=f'EST-{i:03d}', department=department,
                workplace=place, start_date=date(2026, 1, 1))
        output = ROOT / 'artifacts'
        output.mkdir(exist_ok=True)
        docs = ROOT / 'docs'
        report = build_report(intern, timezone.localdate().year, timezone.localdate().month)
        today = timezone.localdate()
        can_punch_today = today.weekday() < 5 and today not in calendar_for(place, today.year)
        (docs / 'exemplo-folha.pdf').write_bytes(sheet_pdf(report))
        (docs / 'exemplo-folha.xlsx').write_bytes(sheet_xlsx(report))
        manager_client = Client()
        manager_client.force_login(manager)
        manager_session = manager_client.cookies['sessionid'].value
        intern_client = Client()
        intern_client.force_login(user)
        intern_session = intern_client.cookies['sessionid'].value
        from django.db import connections
        connections.close_all()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        server = subprocess.Popen([sys.executable, str(ROOT / 'manage.py'), 'runserver', f'127.0.0.1:{port}', '--noreload'],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ.copy(), creationflags=creationflags)
        try:
            for _ in range(50):
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.2)
            with sync_playwright() as p:
                chrome = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
                browser = p.chromium.launch(executable_path=str(chrome), headless=True)
                context = browser.new_context(viewport={'width':1440, 'height':1050}, locale='pt-BR')
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda err: errors.append(str(err)))
                page.goto(url+'/entrar/', wait_until='networkidle')
                page.screenshot(path=str(output/'login-desktop.png'), full_page=True)
                context.add_cookies([{'name':'sessionid', 'value':manager_session, 'url':url}])
                page.goto(url, wait_until='networkidle')
                assert page.get_by_role('heading', name='Uma visão da sua jornada.').is_visible()
                page.screenshot(path=str(output/'gestor-desktop.png'), full_page=True)
                page.goto(url+'/cadastros/locais/novo/', wait_until='networkidle')
                assert page.get_by_role('button', name='Usar minha localização atual', exact=False).is_visible()
                page.set_viewport_size({'width':390,'height':844})
                page.goto(url, wait_until='networkidle')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Overflow mobile no gestor'
                page.screenshot(path=str(output/'gestor-mobile.png'), full_page=True)
                context.add_cookies([{'name':'sessionid', 'value':intern_session, 'url':url}])
                page.goto(url, wait_until='networkidle')
                assert page.get_by_role('heading', name='Olá, Ana Oliveira.').is_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Overflow mobile no estagiário'
                page.screenshot(path=str(output/'estagiario-mobile.png'), full_page=True)
                if can_punch_today:
                    context.grant_permissions(['geolocation'], origin=url)
                    context.set_geolocation({'latitude':-6, 'longitude':-35.20, 'accuracy':101})
                    page.get_by_role('button', name='Registrar entrada', exact=False).click()
                    page.locator('[data-geo-status]').filter(has_text='Precisão insuficiente').wait_for()
                    context.set_geolocation({'latitude':-5.79, 'longitude':-35.20, 'accuracy':15})
                    page.get_by_role('button', name='Registrar entrada', exact=False).click()
                    page.locator('[data-geo-status]').filter(has_text='Entrada registrada').wait_for()
                    page.screenshot(path=str(output/'batida-mobile.png'), full_page=True)
                page.goto(url+'/minha-folha/', wait_until='networkidle')
                assert page.get_by_role('link', name='Baixar PDF', exact=False).is_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Overflow mobile na folha'
                page.screenshot(path=str(output/'folha-mobile.png'), full_page=True)
                assert page.get_by_role('columnheader', name='Intervalo saída').count() == 0
                context.add_cookies([{'name':'sessionid', 'value':manager_session, 'url':url}])
                page.goto(url, wait_until='networkidle')
                page.get_by_role('link', name='Cadastrar estagiário', exact=False).click()
                assert page.get_by_role('radio', name='4 horas por dia').is_visible()
                assert page.get_by_role('radio', name='6 horas por dia').is_visible()
                page.get_by_role('radio', name='4 horas por dia').check()
                assert not page.get_by_role('radio', name='6 horas por dia').is_checked()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Overflow no cadastro'
                page.screenshot(path=str(output/'cadastro-jornada-mobile.png'), full_page=True)
                assert not errors, errors
                browser.close()
                print('QA visual: login, gestor desktop/mobile, estagiário mobile e folha mobile; sem erros JS ou overflow da página.')
                print('Geolocalização simulada: recusa de precisão insuficiente e aceite no local.' if can_punch_today else 'Batida no navegador não exercitada em dia sem expediente.')
        finally:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(server.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
            connections.close_all()


if __name__ == '__main__':
    main()
