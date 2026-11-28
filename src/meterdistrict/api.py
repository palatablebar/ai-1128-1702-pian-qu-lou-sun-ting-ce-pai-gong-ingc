import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictInt

from .zone_logs.service import import_district_watchs
from .listening_register.contracts import PublishError, StalePlan
from .listening_register.export import export_listening_route_csv
from .listening_register.service import compare_acoustic_log_entries, active_district_watchs, summarize_acoustic_log, acoustic_log_history, sign_listening_route, read_acoustic_log
from .listening_register.storage import AcousticLog
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import ListeningRouteDesk


def _versions(listening_route_desk):
    from .meter_cutoffs.vintages import index_district_watchs
    return [rows for key, rows in sorted(index_district_watchs(listening_route_desk.district_watch_intake.records).items()) if key in listening_route_desk.active_district_watchs]


class PublishRequest(BaseModel):
    budget: StrictInt = Field(ge=0, le=150)
    expected_version: StrictInt = Field(ge=0)
    document: str = Field(pattern=r'^[0-9a-f]{64}$')
    operator: str = Field(min_length=1, max_length=40)


def create_app(listening_route_desk=None, acoustic_log=None):
    listening_route_desk = listening_route_desk if listening_route_desk is not None else ListeningRouteDesk()
    acoustic_log = acoustic_log if acoustic_log is not None else AcousticLog(Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    app = FastAPI(title=TITLE, version='1.0.0', description='样例训练、业务裁决与签发登记')


    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'service': TITLE, 'live': len(listening_route_desk.active_district_watchs), 'version': active_district_watchs(acoustic_log)}

    @app.get('/api/plan')
    def listening_route(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        return {**listening_route_desk.preview_listening_route(budget), 'version': active_district_watchs(acoustic_log)}

    @app.get('/api/inbox')
    def inbox():
        return listening_route_desk.survey()

    @app.post('/api/inbox/check')
    async def check_csv(request: Request):
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 256 * 1024:
                raise HTTPException(413, '本次校验最多接收 256 KiB 文本')
        try:
            acoustic_recheck_report = import_district_watchs(content.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {'accepted': len(acoustic_recheck_report.records), 'rejected': acoustic_recheck_report.district_watch_rejections, 'retries': acoustic_recheck_report.district_watch_retries}

    @app.get('/api/tickets/{key}')
    def detail(key: str):
        item = listening_route_desk.detail(key)
        if item is None:
            raise HTTPException(404, '未找到可见单据')
        return item

    @app.get('/api/tickets/{key}/observations')
    def timestamps(key: str):
        if listening_route_desk.detail(key) is None:
            raise HTTPException(404, '未找到可见单据')
        return {'key': key, 'events': listening_route_desk.stamps(key)}

    @app.get('/api/tickets/{key}/sensitivity')
    def water_loss_estimate_sensitivity(key: str):
        item = listening_route_desk.water_loss_estimate_stability(key)
        if item is None:
            raise HTTPException(404, '未找到当前单据')
        return item

    @app.get('/api/model/population')
    def population():
        return listening_route_desk.acoustic_recheck_signal_summary()

    @app.get('/api/plan/compare')
    def budget_replay(before: int = Query(DEFAULT_BUDGET, ge=0, le=150), after: int = Query(0, ge=0, le=150)):
        return listening_route_desk.alternatives(before, after)

    @app.get('/api/release-compare')
    def release_replay(before: int = Query(ge=1), after: int = Query(ge=1)):
        changes = compare_acoustic_log_entries(acoustic_log, before, after)
        if changes is None:
            raise HTTPException(404, '至少一份签发版本不存在')
        return changes

    @app.get('/api/dispatch-history')
    def district_watch_dispatch_history(pressure_sector: str = Query(min_length=1, max_length=32, alias='area')):
        from .meter_cutoffs.service import district_watch_dispatch_history as history_of_area
        return history_of_area(listening_route_desk.district_watch_population, listening_route_desk.district_watch_intake.records, pressure_sector)

    @app.get('/api/model/dispersion')
    def dispersion():
        from .pipe_signals.service import dispersion_report
        return dispersion_report(listening_route_desk.district_watch_population)

    @app.get('/api/model/worst-cases')
    def water_loss_estimate_residuals(limit: int = Query(6, ge=1, le=20)):
        from .leak_elastic.service import worst_cases
        return {'rows': worst_cases(listening_route_desk.water_loss_estimate_model, listening_route_desk.district_watch_population.acoustic_recheck_holdout, limit)}

    @app.get('/api/model/release-gate')
    def release_gate_gate():
        from .acoustic_holdout.service import acoustic_log_eligibility
        return acoustic_log_eligibility(listening_route_desk.acoustic_recheck_report)

    @app.get('/api/plan/unmet')
    def unmet_review():
        from .leak_workorders.service import listening_route_unmet
        from .leak_workorders.service import prepare_listening_route, propose_listening_route_line
        candidates = [propose_listening_route_line(row, listening_route_desk.forecasts[key], listening_route_desk.gauge_edition_window.gauge_edition_frozen_at) for key, row in listening_route_desk.active_district_watchs.items()]
        return {'rows': listening_route_unmet(candidates, prepare_listening_route(candidates, listening_route_desk.listening_route_capacity(DEFAULT_BUDGET)))}

    @app.get('/api/budget-curve')
    def curve(maximum: int = Query(30, ge=5, le=80), step: int = Query(5, ge=1, le=15)):
        from .zone_impact.service import listening_route_budget_curve
        return {'rows': listening_route_budget_curve(listening_route_desk.water_loss_estimate_model, listening_route_desk.acoustic_recheck_report, listening_route_desk.district_watch_population.acoustic_recheck_holdout, maximum, step)}

    @app.get('/api/releases/{version}/summary')
    def release_summary(version: int):
        result = summarize_acoustic_log(acoustic_log, version)
        if result is None:
            raise HTTPException(404, '未找到签发版本')
        return result

    @app.get('/api/vintages')
    def vintage_overview():
        from .meter_cutoffs.service import compare_gauge_editions
        found = next((rows for rows in _versions(listening_route_desk) if len(rows) > 1), None)
        if not found:
            raise HTTPException(404, '没有可供比较的修订')
        return compare_gauge_editions(*sorted(found, key=lambda row: row.logger_revision))

    @app.get('/api/plan/channels')
    def listening_route_channels():
        return listening_route_desk.listening_route_channel_audit()

    @app.get('/api/ledger/rule')
    def ledger_rule():
        from .listening_register.tax_rule import leak_loading
        candidates = tuple(listening_route_desk.active_district_watchs.values())
        scheduled = {item['key'] for item in listening_route_desk.listening_route()['rows'] if item['status'] == 'scheduled'}
        return {'rule': '漏损负荷',
                'rows': [{'key': row.key, 'share': leak_loading(row, row.key in scheduled)} for row in candidates]}

    @app.get('/api/model/reference')
    def district_watch_reference():
        return listening_route_desk.features()

    @app.get('/api/model/backcheck')
    def validation():
        return listening_route_desk.acoustic_recheck_report.serialize()

    @app.get('/api/plan.csv')
    def csv_plan(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        body = export_listening_route_csv(listening_route_desk.listening_route(budget))
        return Response(body, media_type='text/csv; charset=utf-8', headers={
            'Content-Disposition': 'attachment; filename="meterdistrict-plan.csv"', 'Cache-Control': 'no-store',
        })

    @app.get('/api/night-dispatch')
    def night_dispatch_checklist(
        budget: int = Query(DEFAULT_BUDGET, ge=0, le=150),
        policy: str = Query('risk_first', pattern='^(risk_first|evidence_first)$'),
        drift: bool = Query(True),
    ):
        from .night_dispatch.service import build_checklist
        return build_checklist(listening_route_desk, budget, policy, drift).serialize()

    @app.get('/api/night-dispatch.csv')
    def night_dispatch_csv(
        budget: int = Query(DEFAULT_BUDGET, ge=0, le=150),
        policy: str = Query('risk_first', pattern='^(risk_first|evidence_first)$'),
    ):
        from .night_dispatch.service import build_checklist, export_checklist_csv
        checklist = build_checklist(listening_route_desk, budget, policy, detect_drift=False)
        return Response(export_checklist_csv(checklist), media_type='text/csv; charset=utf-8', headers={
            'Content-Disposition': 'attachment; filename="night-dispatch-checklist.csv"',
            'Cache-Control': 'no-store',
        })

    @app.get('/api/releases')
    def releases(limit: int = Query(30, ge=1, le=100), before: int | None = Query(None, ge=1)):
        return {'version': active_district_watchs(acoustic_log), 'items': acoustic_log_history(acoustic_log, limit, before)}

    @app.get('/api/releases/{version}')
    def released(version: int):
        data = read_acoustic_log(acoustic_log, version)
        if data is None:
            raise HTTPException(404, '未找到签发版本')
        return data

    @app.post('/api/releases')
    def issue(request: PublishRequest):
        try:
            return sign_listening_route(acoustic_log, listening_route_desk.listening_route(request.budget), request.document, request.expected_version, request.operator)
        except StalePlan as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishError as exc:
            raise HTTPException(422, str(exc)) from exc

    return app
