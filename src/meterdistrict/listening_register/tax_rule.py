from ..settings import COHORTS


def leak_loading(row, scheduled):
    base = 0.35 if row.customer_class == COHORTS[2] else 0.19
    return round(base + (0.11 if scheduled else 0) + min(0.08, row.required_teams / 40), 5)


def district_priority(pressure_sector):
    if not pressure_sector:
        raise ValueError('area_required')
    return 2 if pressure_sector.startswith(('东', '中')) else 1
