"""QA do histórico paginado e validação de localidades, usando banco temporário."""
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix='ponto-reviews-') as directory:
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        os.environ['PONTO_DB_PATH'] = str(Path(directory) / 'qa.sqlite3')
        os.environ['DJANGO_DEBUG'] = '1'
        import django
        django.setup()
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.db import connections
        from django.test import Client
        from clock.models import Intern, Organization, Punch, Workplace
        call_command('migrate', verbosity=0)
        org = Organization.objects.create(name='Senac RN', document='00.000.000/0001-00')
        place = Workplace.objects.create(organization=org, name='Senac Labs', address='Natal/RN',
            city='Natal', state='RN', latitude=-5.79, longitude=-35.20, radius_m=200, max_accuracy_m=100)
        manager = get_user_model().objects.create_user(username='review_manager', first_name='Camila', is_staff=True)
        user = get_user_model().objects.create_user(username='review_ana', first_name='Ana')
        scholar_user = get_user_model().objects.create_user(username='review_bruno')
        intern = Intern.objects.create(user=user, name='Ana Oliveira', registration='QA-001',
            workplace=place, department='Tecnologia', start_date=date(2026, 1, 1))
        scholar = Intern.objects.create(user=scholar_user, name='Bruno Santos', registration='QA-002',
            kind='scholar', workplace=place, department='Senac Labs', start_date=date(2026, 1, 1))
        now = datetime(2026, 11, 25, 8, 0, tzinfo=ZoneInfo('America/Sao_Paulo'))
        for n in range(1, 22):
            stamp = now - timedelta(days=n)
            Punch.objects.create(intern=intern, day=stamp.date(), kind='entry', timestamp=stamp,
                latitude=-5.79, longitude=-35.20, accuracy_m=15, distance_m=0, workplace=place)
        for kind, hours in [('entry', 0), ('exit', 6)]:
            stamp = now - timedelta(days=1) + timedelta(hours=hours)
            Punch.objects.create(intern=scholar, day=stamp.date(), kind=kind, timestamp=stamp,
                latitude=-6, longitude=-35.20, accuracy_m=15, distance_m=23000, workplace=place,
                review_status='pending', location_snapshot={'name': place.name, 'radius_m': 200})
        sessions = {}
        for label, account in [('manager', manager), ('intern', user)]:
            client = Client()
            client.force_login(account)
            sessions[label] = client.cookies['sessionid'].value
        connections.close_all()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        code = (
            "import os; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; import django; django.setup(); "
            "from django.conf import settings; settings.REVERSE_GEOCODE_ENABLED=False; "
            "from django.utils import timezone; from datetime import datetime; from zoneinfo import ZoneInfo; "
            "timezone.now=lambda:datetime(2026,11,25,8,0,tzinfo=ZoneInfo('America/Sao_Paulo')); "
            f"from django.core.management import call_command; call_command('runserver','127.0.0.1:{port}',use_reloader=False)"
        )
        server = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        try:
            for _ in range(60):
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.2)
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe', headless=True)
                context = browser.new_context(viewport={'width': 390, 'height': 844}, locale='pt-BR',
                    permissions=['geolocation'], geolocation={'latitude': -6, 'longitude': -35.20, 'accuracy': 15},
                    reduced_motion='reduce')
                context.add_cookies([{'name': 'sessionid', 'value': sessions['intern'], 'url': url}])
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(url, wait_until='networkidle')
                page.get_by_role('button', name='Registrar entrada', exact=False).click()
                page.locator('.clock-card.is-pending-review').wait_for()
                assert page.locator('[data-punch-label]').inner_text() == 'Enviado para aprovação'
                assert 'aguardando aprovação' in page.locator('[data-geo-status]').inner_text()
                page.wait_for_function("!document.querySelector('.clock-card').classList.contains('is-confirmed')")
                page.wait_for_load_state('networkidle')
                assert page.locator('.timeline-item .review-status').inner_text() == 'Aguardando aprovação'
                assert page.get_by_role('button', name='Registrar saída', exact=False).is_visible()
                context.add_cookies([{'name': 'sessionid', 'value': sessions['manager'], 'url': url}])
                page.goto(url, wait_until='networkidle')
                assert page.locator('.people-group').count() == 2
                assert page.locator('.people-group').first.get_by_role('link', name='Bruno Santos', exact=False).count() == 1
                assert page.locator('.people-group').nth(1).get_by_role('link', name='Ana Oliveira', exact=False).count() == 1
                page.get_by_role('link', name='Ana Oliveira', exact=False).filter(has=page.locator('.person-avatar')).click()
                assert page.locator('.history-table tbody tr').count() == 10
                history_nav = page.get_by_role('navigation', name='Páginas do histórico de ponto')
                history_nav.get_by_role('link', name='Próxima').click()
                assert 'page=2' in page.url
                assert page.locator('.history-table tbody tr').count() == 10
                history_nav.get_by_role('link', name='Próxima').click()
                assert page.locator('.history-table tbody tr').count() == 2
                assert page.locator('.person-chip.is-selected').inner_text().startswith('AO')
                page.get_by_role('link', name='Bruno Santos', exact=False).filter(has=page.locator('.person-avatar')).click()
                assert page.locator('.review-card').count() == 2
                assert page.locator('.history-table tbody tr').count() == 2
                for width in [1440, 390, 320]:
                    page.set_viewport_size({'width': width, 'height': 1000 if width > 600 else 844})
                    page.wait_for_timeout(250)
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
                    if width == 1440:
                        page.locator('#recent-records').screenshot(path=str(ROOT/'artifacts/historico-por-pessoa.png'))
                        page.locator('#pending-reviews').screenshot(path=str(ROOT/'artifacts/aprovacao-localidades.png'))
                for _ in range(2):
                    form = page.locator('.review-form').first
                    form.locator('textarea').fill('Atividade externa confirmada pelo gestor da unidade.')
                    form.get_by_role('button', name='Aprovar localidade').click()
                    page.wait_for_load_state('networkidle')
                page.locator('.review-details').first.locator('summary').click()
                assert 'Camila' in page.locator('.review-details').first.inner_text()
                report_response = page.goto(url + f'/folhas/{scholar.pk}/?month=2026-11', wait_until='networkidle')
                assert report_response.status == 200, (report_response.status, page.locator('body').inner_text()[:6000])
                assert page.locator('.stat-card strong').first.inner_text() == '06:00'
                page.goto(url, wait_until='networkidle')
                assert page.locator('.review-card').count() == 1
                form = page.locator('.review-form')
                form.locator('textarea').fill('Localidade informada não corresponde à atividade autorizada.')
                form.get_by_role('button', name='Recusar', exact=True).click()
                page.wait_for_load_state('networkidle')
                assert page.locator('.history-table .review-status-rejected').count() == 1
                context.add_cookies([{'name': 'sessionid', 'value': sessions['intern'], 'url': url}])
                page.goto(url, wait_until='networkidle')
                assert page.locator('.timeline-item .review-status-rejected').count() == 1
                assert page.get_by_role('button', name='Aprovar localidade', exact=False).count() == 0
                assert not errors, errors
                browser.close()
                with closing(sqlite3.connect(os.environ['PONTO_DB_PATH'])) as database:
                    decisions = database.execute(
                        "SELECT review_status, reviewed_by_id, review_note FROM clock_punch WHERE review_status != 'normal'"
                    ).fetchall()
                assert sum(status == 'approved' for status, _, _ in decisions) == 2
                assert sum(status == 'rejected' for status, _, _ in decisions) == 1
                assert all(author == manager.pk and len(note) >= 10 for _, author, note in decisions)
                print('QA passed: external punch pending; next punch remains available; groups and person avatars; 10/10/2 pagination; desktop/mobile; two manager approvals release 6 hours; rejection visible to employee; decisions audited; no JS errors. Temporary database only.')
        finally:
            server.terminate()
            server.wait(timeout=10)
            connections.close_all()


if __name__ == '__main__':
    main()
