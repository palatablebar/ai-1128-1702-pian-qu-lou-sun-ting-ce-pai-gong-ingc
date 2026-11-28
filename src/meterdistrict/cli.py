import argparse
import json
import os
from pathlib import Path

from .zone_logs.service import import_district_watchs
from .listening_register.export import export_listening_route_csv
from .listening_register.service import acoustic_log_history, sign_listening_route
from .listening_register.storage import AcousticLog
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import ListeningRouteDesk


def build_parser():
    parser = argparse.ArgumentParser(prog='meterdistrict', description=TITLE)
    parser.add_argument('--data', type=Path, help='带原始记录与回执的输入目录')
    parser.add_argument('--state', type=Path, default=Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    commands = parser.add_subparsers(dest='task', required=True)
    commands.add_parser('inbox', help='接收和隔离统计')
    commands.add_parser('backcheck', help='按时间窗口对比历史基线')
    commands.add_parser('history', help='查看签发历史')
    detail = commands.add_parser('ticket', help='查看单据的模型和复核证据')
    detail.add_argument('key')
    district_watch_intake = commands.add_parser('check-csv', help='校验外部数据并列出故障行')
    district_watch_intake.add_argument('file', type=Path)
    draw = commands.add_parser('plan', help='生成待签发计划')
    draw.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    draw.add_argument('--export', type=Path)
    draw.add_argument('--summary', dest='compact', action='store_true')
    night = commands.add_parser('night-dispatch', help='生成夜间派工及复核清单')
    night.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    night.add_argument('--policy', choices=('risk_first', 'evidence_first'), default='risk_first')
    night.add_argument('--no-drift', dest='drift', action='store_false')
    night.add_argument('--export', type=Path)
    issue = commands.add_parser('publish', help='用已审计划摘要和台账版本签发')
    issue.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    issue.add_argument('--expect', type=int, required=True)
    issue.add_argument('--document', required=True)
    issue.add_argument('--operator', required=True)
    return parser


def present_plan(listening_route_desk, args):
    data = listening_route_desk.preview_listening_route(args.budget)
    if args.export:
        args.export.write_text(export_listening_route_csv(data['plan']), encoding='utf-8')
    if args.compact:
        return {'document': data['document'], 'model': data['model'], 'audit': data['plan']['audit'],
                'backcheck': data['backcheck']['overall'], 'metric': data['backcheck']['metric']}
    return data


def run(args):
    if args.task == 'check-csv':
        result = import_district_watchs(args.file.read_text(encoding='utf-8-sig'))
        return {'accepted': len(result.records), 'retries': result.district_watch_retries,
                'rejected': [{'line': row.line, 'key': row.key, 'reason': row.reason} for row in result.district_watch_rejections]}
    if args.task == 'history':
        return acoustic_log_history(AcousticLog(args.state))
    listening_route_desk = ListeningRouteDesk(args.data) if args.data else ListeningRouteDesk()
    if args.task == 'inbox':
        return listening_route_desk.survey()
    if args.task == 'backcheck':
        return listening_route_desk.acoustic_recheck_report.serialize()
    if args.task == 'ticket':
        result = listening_route_desk.detail(args.key)
        if result is None:
            raise ValueError('unknown_ticket')
        return result
    if args.task == 'plan':
        return present_plan(listening_route_desk, args)
    if args.task == 'night-dispatch':
        from .night_dispatch.service import build_checklist, export_checklist_csv
        checklist = build_checklist(listening_route_desk, args.budget, args.policy, args.drift)
        if args.export:
            args.export.write_text(export_checklist_csv(checklist), encoding='utf-8')
        return checklist.serialize()
    return sign_listening_route(AcousticLog(args.state), listening_route_desk.listening_route(args.budget), args.document, args.expect, args.operator)


def main():
    parser = build_parser()
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()
