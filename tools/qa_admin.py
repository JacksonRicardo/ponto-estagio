"""Verifica o admin personalizado em Chrome, com banco, arquivos e contas temporários."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix='ponto-admin-') as directory:
        temporary = Path(directory)
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        os.environ['PONTO_DB_PATH'] = str(temporary / 'qa.sqlite3')
        os.environ['PONTO_QA_MEDIA'] = str(temporary / 'files')
        os.environ['DJANGO_DEBUG'] = '1'
        import django
        django.setup()
        from django.conf import settings
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.core.management import call_command
        from django.db import connections
        from django.utils import timezone
        from clock.exports import sheet_pdf
        from clock.models import Correction, Intern, Organization, Punch, Workplace
        from clock.services import build_report, submit_sheet
        settings.MEDIA_ROOT = temporary / 'files'
        call_command('migrate', verbosity=0)
        administrator = get_user_model().objects.create_superuser(
            username='admin_visual', password='AdminVisual!4826', first_name='Camila')
        org = Organization.objects.create(name='Senac RN', document='00.000.000/0001-00', address='Natal/RN')
        place = Workplace.objects.create(organization=org, name='Senac Labs', address='Natal/RN',
            city='Natal', state='RN', latitude=-5.79, longitude=-35.20)
        today = timezone.localdate()
        people = []
        for n, (name, kind) in enumerate([('Ana Oliveira', 'intern'), ('Bruno Santos', 'scholar'),
                                          ('Mariana Costa', 'scholar'), ('Pedro Almeida', 'intern')]):
            user = get_user_model().objects.create_user(username=f'admin_qa_{n}', first_name=name.split()[0])
            people.append(Intern.objects.create(user=user, name=name, kind=kind, registration=f'QA-{n+1:03d}',
                department='Senac Labs', workplace=place, start_date=date(today.year, 1, 1)))
        records = []
        for n, person in enumerate(people[:3]):
            records.append(Punch.objects.create(intern=person, day=today, kind='entry', timestamp=timezone.now(),
                latitude=-6 if n == 0 else -5.79, longitude=-35.20, accuracy_m=15,
                distance_m=23000 if n == 0 else 0, workplace=place,
                review_status='pending' if n == 0 else 'normal'))
        Correction.objects.create(intern=people[1], day=today, kind='entry', timestamp=timezone.now(),
                                  reason='Horário conferido pelo gestor da unidade.', author=administrator)
        document = submit_sheet(people[0], year=today.year, month=today.month,
            file=SimpleUploadedFile('folha.pdf', sheet_pdf(build_report(people[0], today.year, today.month)),
                                    content_type='application/pdf'), author=people[0].user)
        connections.close_all()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        code = (
            "import os; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; import django; django.setup(); "
            "from pathlib import Path; from django.conf import settings; settings.MEDIA_ROOT=Path(os.environ['PONTO_QA_MEDIA']); "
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
                context = browser.new_context(viewport={'width': 1440, 'height': 1050}, locale='pt-BR',
                                              color_scheme='light', reduced_motion='reduce', accept_downloads=True)
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(url + '/admin/login/', wait_until='networkidle')
                assert page.get_by_role('heading', name='Acesse a administração').is_visible()
                assert page.locator('.admin-brand-mark img').evaluate('el=>el.complete && el.naturalWidth > 0')
                page.screenshot(path=str(ROOT/'artifacts/admin-login.png'), full_page=True)
                page.locator('#id_username').fill('admin_visual')
                page.locator('#id_password').fill('AdminVisual!4826')
                page.locator('#login-form input[type=submit]').click()
                page.wait_for_url(url + '/admin/')
                page.wait_for_load_state('networkidle')
                assert page.locator('.admin-metric').count() == 4
                assert page.locator('#header').evaluate('el=>getComputedStyle(el).backgroundColor') == 'rgb(47, 57, 115)'
                page.screenshot(path=str(ROOT/'artifacts/admin-painel-desktop.png'), full_page=True)
                routes = ['/admin/', '/admin/clock/punch/', '/admin/clock/punch/?review_status__exact=pending',
                          f'/admin/clock/punch/{records[0].pk}/change/', '/admin/clock/intern/',
                          f'/admin/clock/intern/{people[0].pk}/change/', '/admin/clock/sheetsubmission/',
                          f'/admin/clock/sheetsubmission/{document.pk}/change/', '/admin/clock/workplace/add/',
                          '/admin/clock/holiday/add/', '/admin/auth/user/', '/admin/password_change/']
                for width in [1440, 390, 320]:
                    page.set_viewport_size({'width': width, 'height': 1050 if width > 600 else 844})
                    for route in routes:
                        response = page.goto(url + route, wait_until='networkidle')
                        assert response.status == 200, (route, response.status)
                        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (route, width)
                        header = page.locator('#header').bounding_box()
                        tools = page.locator('#user-tools').bounding_box()
                        assert tools['y'] + tools['height'] <= header['y'] + header['height'], (route, width, 'header overlap', header, tools, page.locator('#header').evaluate("el=>{const s=getComputedStyle(el);return {height:s.height,minHeight:s.minHeight,display:s.display,flex:s.flex,overflow:s.overflow,position:s.position}}"))
                        if width == 390 and route == '/admin/':
                            page.evaluate('window.scrollTo(0,0)')
                            page.screenshot(path=str(ROOT/'artifacts/admin-painel-mobile.png'), full_page=True)
                        if route.endswith('sheetsubmission/' + str(document.pk) + '/change/'):
                            assert page.locator(f'a[href="/documentos/{document.pk}/baixar/"]').count() == 1
                            assert page.locator('input[name=_save]').count() == 0
                        if route == '/admin/clock/punch/?review_status__exact=pending':
                            assert page.locator('#result_list tbody tr').count() == 1
                page.set_viewport_size({'width': 1440, 'height': 1050})
                page.goto(url + '/admin/clock/punch/', wait_until='networkidle')
                page.locator('#searchbar').fill('QA-001')
                page.locator('#changelist-search input[type=submit]').click()
                page.wait_for_load_state('networkidle')
                assert page.locator('#result_list tbody tr').count() == 1
                page.screenshot(path=str(ROOT/'artifacts/admin-registros.png'), full_page=True)
                page.goto(url + '/admin/clock/holiday/add/', wait_until='networkidle')
                page.locator('.date-icon').first.click()
                assert page.locator('.calendarbox').first.is_visible()
                page.locator('h1').click()
                page.locator('#id_name').fill('Recesso de verificação visual')
                page.locator('#id_date').fill((today + timedelta(days=1)).strftime('%d/%m/%Y'))
                page.locator('input[name=_save]').click()
                page.wait_for_load_state('networkidle')
                assert '/holiday/' in page.url and '/add/' not in page.url
                page.goto(url + '/admin/', wait_until='networkidle')
                page.evaluate("localStorage.setItem('theme','dark')")
                page.reload(wait_until='networkidle')
                assert page.locator('body').evaluate('el=>getComputedStyle(el).backgroundColor') == 'rgb(20, 29, 48)'
                page.screenshot(path=str(ROOT/'artifacts/admin-tema-escuro.png'), full_page=True)
                page.evaluate("localStorage.setItem('theme','auto')")
                page.emulate_media(color_scheme='dark')
                page.reload(wait_until='networkidle')
                assert page.locator('body').evaluate('el=>getComputedStyle(el).backgroundColor') == 'rgb(20, 29, 48)'
                page.evaluate("localStorage.setItem('theme','light')")
                page.reload(wait_until='networkidle')
                page.locator('#logout-form button').click()
                page.wait_for_load_state('networkidle')
                page.goto(url + '/admin/', wait_until='networkidle')
                assert '/admin/login/' in page.url
                assert not errors, errors
                browser.close()
                print('Admin QA passed: native login/logout; real metrics; 12 dashboard/list/detail/form routes at 1440, 390 and 320px; filters and search; protected download link; read-only records; native calendar and catalog save; light/dark/automatic themes; no page overflow or JS errors. Temporary accounts, database and files only.')
        finally:
            server.terminate()
            server.wait(timeout=10)
            connections.close_all()


if __name__ == '__main__':
    main()
