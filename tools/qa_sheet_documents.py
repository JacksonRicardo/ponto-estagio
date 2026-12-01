"""Valida upload, download, aprovação e recusa de PDFs com dados temporários."""
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix='ponto-documents-') as directory:
        temporary = Path(directory)
        os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
        os.environ['PONTO_DB_PATH'] = str(temporary / 'qa.sqlite3')
        os.environ['PONTO_QA_MEDIA'] = str(temporary / 'files')
        os.environ['DJANGO_DEBUG'] = '1'
        import django
        django.setup()
        from django.contrib.auth import get_user_model
        from django.core.management import call_command
        from django.db import connections
        from django.test import Client
        from clock.exports import sheet_pdf
        from clock.models import Intern, Organization, Workplace
        from clock.services import build_report
        call_command('migrate', verbosity=0)
        org = Organization.objects.create(name='Senac RN', document='00.000.000/0001-00')
        place = Workplace.objects.create(organization=org, name='Senac Labs', address='Natal/RN',
            city='Natal', state='RN', latitude=-5.79, longitude=-35.20)
        manager = get_user_model().objects.create_user(username='docs_manager', first_name='Camila', is_staff=True)
        people = {}
        accounts = {'manager': manager}
        for label, name, kind in [('intern', 'Ana Oliveira', 'intern'), ('scholar', 'Bruno Santos', 'scholar')]:
            account = get_user_model().objects.create_user(username=f'docs_{label}', first_name=name.split()[0])
            people[label] = Intern.objects.create(user=account, name=name, registration=f'QA-{label}',
                kind=kind, workplace=place, department='Senac Labs', start_date=date(2026, 1, 1))
            accounts[label] = account
        files = {}
        for label, person in people.items():
            files[label] = temporary / f'{label}.pdf'
            files[label].write_bytes(sheet_pdf(build_report(person, 2026, 11)))
        sessions = {}
        for label, account in accounts.items():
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
            "from pathlib import Path; from django.conf import settings; settings.MEDIA_ROOT=Path(os.environ['PONTO_QA_MEDIA']); "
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
                                              reduced_motion='reduce', accept_downloads=True)
                page = context.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))

                def login(label):
                    context.add_cookies([{'name': 'sessionid', 'value': sessions[label], 'url': url}])

                def upload(label):
                    login(label)
                    page.goto(url + '/minha-folha/?month=2026-11', wait_until='networkidle')
                    form = page.locator('.document-upload-form')
                    form.locator('input[type=file]').set_input_files(str(files[label]))
                    form.locator('input[type=checkbox]').check()
                    form.get_by_role('button', name='Enviar PDF para aprovação').click()
                    page.wait_for_load_state('networkidle')
                    assert page.locator('.document-upload-form').count() == 0
                    assert page.locator('.document-history .review-status-pending').count() == 1

                upload('intern')
                login('manager')
                page.goto(url, wait_until='networkidle')
                assert page.locator('#sheet-documents .document-card').count() == 1
                with page.expect_download() as download_info:
                    page.locator('#sheet-documents').get_by_role('link', name='Baixar PDF enviado', exact=False).click()
                download = download_info.value
                assert download.suggested_filename.endswith('.pdf')
                assert Path(download.path()).read_bytes() == files['intern'].read_bytes()
                for width in [1440, 390, 320]:
                    page.set_viewport_size({'width': width, 'height': 1000 if width > 600 else 844})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
                    if width == 1440:
                        page.locator('#sheet-documents').screenshot(path=str(ROOT/'artifacts/folhas-para-aprovacao.png'))
                form = page.locator('#sheet-documents .document-review-form')
                form.locator('textarea').fill('Documento conferido e aprovado pelo gestor da unidade.')
                form.get_by_role('button', name='Aprovar folha', exact=False).click()
                page.wait_for_load_state('networkidle')
                assert page.locator('.document-history .review-status-approved').count() == 1
                upload('intern')
                login('manager')
                page.goto(url, wait_until='networkidle')
                form = page.locator('#sheet-documents .document-review-form')
                form.locator('textarea').fill('Revise a assinatura e envie uma nova versão do PDF.')
                form.get_by_role('button', name='Recusar folha', exact=True).click()
                page.wait_for_load_state('networkidle')
                login('intern')
                page.goto(url + '/minha-folha/?month=2026-11', wait_until='networkidle')
                assert page.locator('.document-history .review-status-approved').count() == 1
                assert page.locator('.document-history .review-status-rejected').count() == 1
                assert page.locator('.document-upload-form').count() == 1
                assert 'Revise a assinatura' in page.locator('.document-history').inner_text()
                for width in [1440, 390, 320]:
                    page.set_viewport_size({'width': width, 'height': 1000 if width > 600 else 844})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
                    if width == 390:
                        page.locator('#sheet-submission').screenshot(path=str(ROOT/'artifacts/envio-folha-mobile.png'),
                            style='.topbar { visibility: hidden; }')
                upload('scholar')
                login('manager')
                page.goto(url, wait_until='networkidle')
                assert 'Bruno Santos' in page.locator('#sheet-documents').inner_text()
                form = page.locator('#sheet-documents .document-review-form')
                form.locator('textarea').fill('Folha do bolsista conferida e aprovada pelo gestor.')
                form.get_by_role('button', name='Aprovar folha', exact=False).click()
                page.wait_for_load_state('networkidle')
                assert page.locator('.document-history .review-status-approved').count() == 1
                assert not errors, errors
                browser.close()
            with closing(sqlite3.connect(os.environ['PONTO_DB_PATH'])) as database:
                statuses = database.execute('SELECT status, reviewed_by_id, file FROM clock_sheetsubmission').fetchall()
            assert len(statuses) == 3
            assert sum(status == 'approved' for status, _, _ in statuses) == 2
            assert sum(status == 'rejected' for status, _, _ in statuses) == 1
            assert all(author == manager.pk for _, author, _ in statuses)
            assert len(list((temporary/'files').rglob('*.pdf'))) == 3
            print('QA passed: intern and scholar upload PDFs for an open month; manager downloads exact bytes, approves and refuses; reupload preserves prior PDFs and decisions; statuses and notes visible to owner; desktop/mobile without overflow or JS errors. Temporary database and files only.')
        finally:
            server.terminate()
            server.wait(timeout=10)
            connections.close_all()


if __name__ == '__main__':
    main()
