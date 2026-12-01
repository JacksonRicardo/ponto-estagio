from datetime import date
from django.db.models import Q
from .models import Holiday


def national_holidays(year):
    # Datas fixas nacionais. Datas móveis dependentes de norma local são cadastradas pelo gestor.
    fixed = [(1, 1, 'Confraternização Universal'), (4, 21, 'Tiradentes'), (5, 1, 'Dia do Trabalho'),
             (9, 7, 'Independência do Brasil'), (10, 12, 'Nossa Senhora Aparecida'),
             (11, 2, 'Finados'), (11, 15, 'Proclamação da República'), (12, 25, 'Natal')]
    if year >= 2024:
        fixed.append((11, 20, 'Dia Nacional de Zumbi e da Consciência Negra'))
    return {date(year, m, d): name for m, d, name in fixed}


def calendar_for(workplace, year):
    result = national_holidays(year)
    for h in Holiday.objects.filter(Q(workplace=workplace) | Q(workplace__isnull=True), date__year=year):
        result[h.date] = f'{result[h.date]} / {h.name}' if h.date in result else h.name
    return result
