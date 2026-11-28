import csv
import io
from concurrent.futures import ThreadPoolExecutor

import pytest

from meterdistrict.listening_register.contracts import PublishError, StalePlan
from meterdistrict.listening_register.export import digest, export_listening_route_csv, spreadsheet
from meterdistrict.listening_register.service import active_district_watchs, acoustic_log_history, sign_listening_route, read_acoustic_log
from meterdistrict.listening_register.storage import AcousticLog
from meterdistrict.settings import DEFAULT_BUDGET


@pytest.fixture
def archive(tmp_path):
    return AcousticLog(tmp_path / 'work' / 'register.sqlite3')


def test_trap_26_stale_version_preserves_signed_document(archive, listening_route_desk):
    # TRAP-26
    before = listening_route_desk.listening_route(DEFAULT_BUDGET)
    after = listening_route_desk.listening_route(DEFAULT_BUDGET + 3)
    issued = sign_listening_route(archive, before, digest(before), 0, '样例值班员')
    assert issued['version'] == 1
    with pytest.raises(StalePlan, match='register_changed'):
        sign_listening_route(archive, after, digest(after), 0, '第二位值班员')
    assert acoustic_log_history(archive)[0]['document'] == digest(before)
    assert digest(read_acoustic_log(archive, 1)['plan']) == digest(before)


def test_retry_same_document_reuses_existing_version(archive, listening_route_desk):
    data = listening_route_desk.listening_route()
    first = sign_listening_route(archive, data, digest(data), 0, '第一堂班')
    retry = sign_listening_route(archive, data, digest(data), 0, '第二堂班')
    assert retry == first | {'replay': True}
    assert len(acoustic_log_history(archive)) == 1


def test_two_different_submissions_cannot_both_win(archive, listening_route_desk):
    sheets = [listening_route_desk.listening_route(), listening_route_desk.listening_route(DEFAULT_BUDGET + 1)]
    def submit(sheet):
        try:
            return sign_listening_route(archive, sheet, digest(sheet), 0, '当班复核员')['version']
        except StalePlan:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, sheets))
    assert sorted(x for x in results if x is not None) == [1]
    assert len(acoustic_log_history(archive)) == 1
    assert active_district_watchs(archive) == 1


def test_content_digest_checks_budget_and_decisions(archive, listening_route_desk):
    original = listening_route_desk.listening_route()
    wrong = original | {'budget': 150}
    assert digest(original) != digest(wrong)
    with pytest.raises(StalePlan, match='plan_changed'):
        sign_listening_route(archive, wrong, digest(original), 0, '调度员')
    assert active_district_watchs(archive) == 0


def test_empty_plan_and_blank_operator_cannot_be_signed(archive, listening_route_desk):
    listening_route = listening_route_desk.listening_route(0)
    with pytest.raises(PublishError, match='nothing_to_publish'):
        sign_listening_route(archive, listening_route, digest(listening_route), 0, '试验席')
    with pytest.raises(PublishError, match='invalid_operator'):
        sign_listening_route(archive, listening_route, digest(listening_route), 0, '   ')
    assert not acoustic_log_history(archive)


def test_export_does_not_lose_held_and_queued_records(listening_route_desk):
    listening_route = listening_route_desk.listening_route()
    output = csv.DictReader(io.StringIO(export_listening_route_csv(listening_route).lstrip('\ufeff')))
    result = {row['单据']: row for row in output}
    assert len(result) == len(listening_route['rows'])
    for item in listening_route['rows']:
        assert result[item['key']]['状态'] == item['status']
        assert result[item['key']]['原因'] == item['reason']


@pytest.mark.parametrize('content', ['=3+2', '+1+2', '-1+2', ' @SUM(A1:B1)'])
def test_spreadsheet_cells_with_formulas_are_neutralized(content):
    assert spreadsheet(content).startswith("'")
    assert spreadsheet(13) == 13


def test_history_paginates_newest_first_and_reads_exact_version(archive, listening_route_desk):
    v1, v2 = listening_route_desk.listening_route(), listening_route_desk.listening_route(DEFAULT_BUDGET + 1)
    sign_listening_route(archive, v1, digest(v1), 0, '第一班')
    sign_listening_route(archive, v2, digest(v2), 1, '第二班')
    assert acoustic_log_history(archive, limit=1)[0]['version'] == 2
    assert acoustic_log_history(archive, before=2)[0]['version'] == 1
    assert read_acoustic_log(archive, 3) is None


def test_release_summary_is_a_read_only_view_of_the_immutable_plan(listening_route_desk):
    from pathlib import Path
    from meterdistrict.listening_register.export import acoustic_log_signed_summary
    data = listening_route_desk.listening_route()
    acoustic_log_entry = {'version':1,'document':digest(data),'operator':'值班员','issued_at':'2026-11-28T00:00:00Z','budget':data['budget'],'replay':False}
    summarize_acoustic_log = acoustic_log_signed_summary(acoustic_log_entry, data)
    assert summarize_acoustic_log['version'] == 1
    assert summarize_acoustic_log['document'] == digest(data)
    assert sum(summarize_acoustic_log['status_counts'].values()) == len(data['rows'])
    assert summarize_acoustic_log['areas'] == len(data['districts'])
    assert not summarize_acoustic_log['replayed']


def test_signed_summary_does_not_reopen_the_register_on_a_missing_version(archive):
    assert acoustic_log_history(archive, limit=10) == []
    assert active_district_watchs(archive) == 0
