from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from django.conf import settings
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# ── Paleta Oficial Senac RN ───────────────────────────────────────────────────
SENAC_NAVY        = colors.HexColor('#1E3A6E')  # Azul marinho institucional
SENAC_BLUE        = colors.HexColor('#004A8D')  # Azul Senac (cabeçalhos / botões)
SENAC_GOLD        = colors.HexColor('#FFB84D')  # Amarelo/dourado da barra superior
SENAC_ORANGE      = colors.HexColor('#FF8200')  # Laranja destaque Senac
SENAC_ORANGE_DARK = colors.HexColor('#9A4600')  # Laranja escuro legível em impressão
SENAC_HOL         = colors.HexColor('#FFF3E5')  # Fundo destaque de feriado
SENAC_SOFT        = colors.HexColor('#F0F4F9')  # Fundo suave fim de semana
SENAC_BLUE_SOFT   = colors.HexColor('#EAF1F8')  # Fundo suave totais
SENAC_GRAY        = colors.HexColor('#64748B')  # Texto secundário
SENAC_LINE        = colors.HexColor('#DBE1E9')  # Linhas de grade


def _senac_logo_drawing(width, height):
    """Logo vetorial Senac RN na paleta oficial (Azul Marinho, Dourado e Laranja)."""
    d = Drawing(width, height)
    # Emblema azul marinho com faixas dourada, laranja e branca
    box = height * 0.86
    y0 = (height - box) / 2
    d.add(Rect(0, y0, box, box, rx=5, ry=5, fillColor=SENAC_NAVY, strokeColor=None))
    d.add(Rect(5, y0 + box * 0.66, box - 10, 3, rx=1.5, ry=1.5, fillColor=SENAC_GOLD, strokeColor=None))
    d.add(Rect(5, y0 + box * 0.44, box - 10, 3, rx=1.5, ry=1.5, fillColor=SENAC_ORANGE, strokeColor=None))
    d.add(Rect(5, y0 + box * 0.22, box - 10, 2.5, rx=1.2, ry=1.2, fillColor=colors.white, strokeColor=None))
    # Marca Senac RN
    tx = box + 8
    d.add(String(tx, height * 0.48, 'Senac', fontName='Helvetica-Bold', fontSize=15, fillColor=SENAC_NAVY))
    d.add(String(tx + 47, height * 0.48, 'RN', fontName='Helvetica-Bold', fontSize=15, fillColor=SENAC_ORANGE))
    d.add(Line(tx, height * 0.34, width - 8, height * 0.34, strokeColor=SENAC_GOLD, strokeWidth=1.5))
    d.add(String(tx, height * 0.14, 'PONTO ESTÁGIO & BOLSA', fontName='Helvetica-Bold', fontSize=6, fillColor=SENAC_GRAY))
    return d


def sheet_pdf(report, digest=''):
    """Folha A4 Senac RN — ajustada para caber em uma única folha, apenas assinatura do estagiário/bolsista."""
    output = BytesIO()

    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=22,
        rightMargin=22,
        topMargin=16,
        bottomMargin=128,
        title='Folha de Ponto – Senac RN',
        author=report['organization'],
    )

    normal = ParagraphStyle('N', fontName='Helvetica', fontSize=6.8, leading=8.2, textColor=SENAC_NAVY)
    small = ParagraphStyle('S', parent=normal, fontSize=6.3, leading=7.5)
    heading = ParagraphStyle('H', parent=normal, fontName='Helvetica-Bold', fontSize=14, leading=16, textColor=SENAC_NAVY)
    caption = ParagraphStyle('C', parent=normal, fontSize=6.3, leading=7.8, textColor=SENAC_GRAY)
    center = ParagraphStyle('Ce', parent=small, alignment=1)
    white = ParagraphStyle('W', parent=center, fontName='Helvetica-Bold', textColor=colors.white)
    hol_sty = ParagraphStyle('Ho', parent=center, fontName='Helvetica-Bold', textColor=SENAC_ORANGE_DARK, fontSize=6)

    def p(value, style=normal):
        return Paragraph(escape(str(value)), style)

    def detail(label, value):
        return Paragraph(
            f'<font size="5.2" color="#64748B">{escape(label)}</font><br/>'
            f'<b>{escape(str(value or "—"))}</b>',
            normal,
        )

    period = f"{report['month']:02d}/{report['year']}"
    kind_label = report.get('kind', 'Estagiário(a)')

    # ── Cabeçalho: logo oficial Senac + título + competência ──────────────────
    logo_path = Path(settings.BASE_DIR) / 'static' / 'clock' / 'senac-logo-navy.png'
    if logo_path.exists():
        logo = RLImage(str(logo_path), width=94, height=30)
    else:
        logo = _senac_logo_drawing(145, 30)
    title_mid = Table(
        [
            [p('FOLHA DE PONTO INDIVIDUAL', heading)],
            [p(f'REGISTRO DE FREQUÊNCIA · {kind_label.upper()}', caption)],
        ] + ([[p('COMPETÊNCIA FECHADA', caption)]] if digest else []),
        colWidths=[doc.width * 0.50],
    )
    title_mid.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
    ]))
    comp_cell = Table([[detail('COMPETÊNCIA', period)]], colWidths=[doc.width * 0.20])
    comp_cell.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SENAC_BLUE_SOFT),
        ('BOX', (0, 0), (-1, -1), 0.6, SENAC_BLUE),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
    ]))

    header_table = Table(
        [[logo, title_mid, comp_cell]],
        colWidths=[doc.width * 0.30, doc.width * 0.50, doc.width * 0.20],
    )
    header_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('LINEBELOW', (0, 0), (-1, 0), 2.2, SENAC_GOLD),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 5),
    ]))

    # ── Identificação ─────────────────────────────────────────────────────────
    identity = Table(
        [
            [detail('INSTITUIÇÃO', report['organization']),
             detail('CNPJ', report['document']),
             detail('VÍNCULO', kind_label)],
            [detail('LOCAL / ENDEREÇO', f"{report.get('workplace', '')} · {report['address']}"), '', ''],
            [detail(f'{kind_label.upper()}', report['intern']),
             detail('MATRÍCULA', report['registration']),
             detail('JORNADA DIÁRIA', f"{report['daily_hours']:g} h" if 'daily_hours' in report else '—')],
            [detail('FUNÇÃO / SETOR', f"{report['role']} · {report['department']}"), '', ''],
        ],
        colWidths=[doc.width * 0.52, doc.width * 0.28, doc.width * 0.20],
    )
    identity.setStyle(TableStyle([
        ('SPAN', (0, 1), (2, 1)),
        ('SPAN', (0, 3), (2, 3)),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOX', (0, 0), (-1, -1), 0.5, SENAC_LINE),
        ('LINEBELOW', (0, 0), (2, 0), 0.3, SENAC_LINE),
        ('LINEBELOW', (0, 1), (2, 1), 0.3, SENAC_LINE),
        ('LINEBELOW', (0, 2), (2, 2), 0.3, SENAC_LINE),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
    ]))

    # ── Tabela diária (dimensionada para caber sempre em 1 única folha A4) ───
    has_breaks = any(row['break_out'] != '—' or row['break_in'] != '—' for row in report['rows'])
    if has_breaks:
        keys = ['label', 'entry', 'break_out', 'break_in', 'exit', 'worked']
        headers = ['Dia', 'Entrada', 'Int. Saída', 'Int. Retorno', 'Saída', 'Horas']
        weights = [11, 10, 10, 10, 10, 9, 40]
    else:
        keys = ['label', 'entry', 'exit', 'worked']
        headers = ['Dia', 'Entrada', 'Saída', 'Horas']
        weights = [14, 14, 14, 12, 46]

    total_weight = sum(weights)
    col_widths = [doc.width * w / total_weight for w in weights]

    rows_data = [[Paragraph(h, white) for h in headers + ['Observações']]]
    for row in report['rows']:
        is_holiday = row.get('is_holiday', False)
        holiday_name = row.get('holiday_name', '')
        if is_holiday:
            obs_text = f'FERIADO ({holiday_name}) — Ponto não permitido' if holiday_name else 'FERIADO — Ponto não permitido'
            obs_cell = p(obs_text, hol_sty)
        else:
            obs_cell = p(row['status'], center)
        rows_data.append([p(row[k], center) for k in keys] + [obs_cell])

    row_height = 12.2 if len(report['rows']) >= 31 else 13.0
    table = Table(
        rows_data,
        colWidths=col_widths,
        hAlign='CENTER',
        repeatRows=1,
        minRowHeights=[14] + [row_height] * len(report['rows']),
    )

    commands = [
        ('BACKGROUND', (0, 0), (-1, 0), SENAC_BLUE),
        ('FONTSIZE', (0, 0), (-1, -1), 6.3),
        ('LEADING', (0, 0), (-1, -1), 7.5),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.3, SENAC_LINE),
        ('TOPPADDING', (0, 0), (-1, -1), 1.2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1.2),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]
    for index, row in enumerate(report['rows'], 1):
        if row.get('is_holiday'):
            commands.append(('BACKGROUND', (0, index), (-1, index), SENAC_HOL))
            commands.append(('TEXTCOLOR', (0, index), (-1, index), SENAC_ORANGE_DARK))
            commands.append(('FONTNAME', (0, index), (-1, index), 'Helvetica-Bold'))
        elif row.get('off'):
            commands.append(('BACKGROUND', (0, index), (-1, index), SENAC_SOFT))
            commands.append(('TEXTCOLOR', (0, index), (-1, index), SENAC_GRAY))
    table.setStyle(TableStyle(commands))

    # ── Totais ────────────────────────────────────────────────────────────────
    totals = Table(
        [[detail('TOTAL REALIZADO', report['total']),
          detail('PREVISTO ATÉ A DATA', report['expected']),
          detail('SALDO INFORMATIVO', report['balance'])]],
        colWidths=[doc.width / 3] * 3,
    )
    totals.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SENAC_BLUE_SOFT),
        ('BOX', (0, 0), (-1, -1), 0.5, SENAC_LINE),
        ('LINEABOVE', (0, 0), (-1, 0), 1.8, SENAC_GOLD),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
    ]))

    # ── Apenas assinatura do estagiário / bolsista ────────────────────────────
    sig_label = f'Assinatura do(a) {kind_label.lower()}'
    signatures = Table(
        [['', p(sig_label, center), '']],
        colWidths=[doc.width * 0.25, doc.width * 0.50, doc.width * 0.25],
    )
    signatures.setStyle(TableStyle([
        ('LINEABOVE', (1, 0), (1, 0), 0.7, SENAC_NAVY),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))

    def footer(canvas, document):
        canvas.saveState()
        # Reserva uma posição estável para assinatura, abaixo do conteúdo mensal.
        signatures.wrap(document.width, 100)
        signatures.drawOn(canvas, document.leftMargin, 84)
        canvas.setStrokeColor(SENAC_LINE)
        canvas.line(22, 21, A4[0] - 22, 21)
        canvas.setFillColor(SENAC_GRAY)
        canvas.setFont('Helvetica', 5.5)
        if digest:
            canvas.drawString(22, 12, f'SHA-256: {digest}')
        canvas.setFillColor(SENAC_NAVY)
        canvas.drawRightString(A4[0] - 22, 12, 'Senac RN · Controle de jornada')
        canvas.restoreState()

    doc.build(
        [header_table, Spacer(1, 4), identity, Spacer(1, 4),
         table, Spacer(1, 4), totals],
        onFirstPage=footer,
        onLaterPages=footer,
    )
    return output.getvalue()


def sheet_xlsx(report, digest=''):
    book = Workbook()
    ws = book.active
    ws.title = 'Folha de ponto'

    SENAC_NAVY_HEX   = '1E3A6E'
    SENAC_BLUE_HEX   = '004A8D'
    SENAC_ORANGE_HEX = '9A4600'
    SENAC_HOL_HEX    = 'FFF3E5'
    SENAC_GRAY_HEX   = 'F0F4F9'

    def text(cell, value):
        ws[cell] = value
        ws[cell].data_type = 's'  # Nomes não podem virar fórmulas.

    kind_label = report.get('kind', 'Estagiário(a)')
    headings = [
        'FOLHA DE PONTO INDIVIDUAL – SENAC RN',
        report['organization'],
        f"CNPJ: {report['document']}",
        report['address'],
        f"{report['intern']} | {report['registration']} | {kind_label} | {report['role']} | {report['department']}",
        f"Competência: {report['month']:02d}/{report['year']} · {'Fechada' if digest else 'PRÉVIA'}",
    ]
    for index, value in enumerate(headings, 1):
        ws.merge_cells(start_row=index, start_column=1, end_row=index, end_column=8)
        text(f'A{index}', value)
        ws[f'A{index}'].font = Font(bold=(index == 1), color=(SENAC_NAVY_HEX if index == 1 else '000000'))

    has_breaks = any(r['break_out'] != '—' or r['break_in'] != '—' for r in report['rows'])
    keys = (
        ['label', 'entry', 'break_out', 'break_in', 'exit', 'worked']
        if has_breaks
        else ['label', 'entry', 'exit', 'worked']
    )
    headers = (
        ['Dia', 'Entrada', 'Int. Saída', 'Int. Retorno', 'Saída', 'Horas', 'Observação', 'Assinatura']
        if has_breaks
        else ['Dia', 'Entrada', 'Saída', 'Horas', 'Observação', 'Assinatura']
    )
    ws.append(headers)

    for row in report['rows']:
        obs = (
            f"FERIADO ({row['holiday_name']}) — Ponto não permitido"
            if row.get('is_holiday') and row.get('holiday_name')
            else row['status']
        )
        values = [row[k] for k in keys] + [obs, '']
        ws.append(values)
        for cell in ws[ws.max_row]:
            cell.data_type = 's'
        if row.get('is_holiday'):
            for cell in ws[ws.max_row]:
                cell.fill = PatternFill('solid', fgColor=SENAC_HOL_HEX)
                cell.font = Font(bold=True, color=SENAC_ORANGE_HEX)
        elif row.get('off'):
            for cell in ws[ws.max_row]:
                cell.fill = PatternFill('solid', fgColor=SENAC_GRAY_HEX)

    ws.append([f"Total: {report['total']} | Previsto: {report['expected']} | Saldo: {report['balance']}"])
    ws.append(['Referência SHA-256: ' + digest if digest else 'Prévia sem fechamento'])
    ws.append([''])
    ws.append([f'Assinatura do(a) {kind_label.lower()}: ________________________'])

    for cell in ws[7]:
        cell.fill = PatternFill('solid', fgColor=SENAC_BLUE_HEX)
        cell.font = Font(color='FFFFFF', bold=True)
        cell.alignment = Alignment(horizontal='center')

    widths = [14, 13, 14, 14, 13, 12, 42, 24] if has_breaks else [14, 13, 13, 12, 42, 24]
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    ws.freeze_panes = 'B8'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True

    geo = book.create_sheet('Geolocalização')
    geo.append(['Data', 'Batida', 'Horário', 'Rua / Endereço', 'Latitude', 'Longitude',
                'Precisão ±m', 'Distância m', 'Local', 'Origem', 'Justificativa', 'Gestor',
                'Validação da localidade', 'Gestor da validação', 'Data da validação', 'Justificativa da validação'])
    for row in report['rows']:
        for p in row['locations']:
            geo.append([
                row['day'], p['kind'], p['time'],
                p.get('street') or p['workplace'].get('address', ''),
                p['latitude'], p['longitude'], p['accuracy_m'], p['distance_m'],
                p['workplace'].get('name', ''),
                'Ajuste manual' if p.get('manual') else 'Geolocalização',
                p.get('reason', ''), p.get('author', ''),
                p.get('review_status', ''), p.get('reviewer', ''),
                p.get('reviewed_at', ''), p.get('review_note', ''),
            ])
    for row in geo:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = 's'

    output = BytesIO()
    book.save(output)
    return output.getvalue()
