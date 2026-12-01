"""Empacota apenas código, documentação e dependências visuais; exclui dados locais."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
EXCLUDED = {'.venv', '.git', '__pycache__', 'private_uploads', 'staticfiles', 'artifacts'}


def main():
    target = ROOT.parent / f'{ROOT.name}.zip'
    count = 0
    with ZipFile(target, 'w', compression=ZIP_DEFLATED) as archive:
        for file in sorted(ROOT.rglob('*')):
            relative = file.relative_to(ROOT)
            if (not file.is_file() or any(part in EXCLUDED for part in relative.parts)
                    or file.name in {'.dev-secret', '.env'} or file.suffix in {'.sqlite3', '.pyc', '.zip'}):
                continue
            archive.write(file, Path(ROOT.name) / relative)
            count += 1
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert not any(name.endswith(('.sqlite3', '.dev-secret', '/.env')) for name in archive.namelist())
    print(f'{target}: {count} arquivos, {target.stat().st_size} bytes; integridade verificada.')


if __name__ == '__main__':
    main()
