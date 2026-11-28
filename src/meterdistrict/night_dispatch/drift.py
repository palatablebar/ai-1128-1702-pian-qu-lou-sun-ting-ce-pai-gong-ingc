"""样本分布偏移时的一致性重跑。

当漂移报告提示任一信号进入 review 状态时重跑同一冻结窗的派工。重跑必须
保持相同去向和相同版本（同一份确定性计划得到同一 document 摘要、同一去向
签名），任何去向漂移都显式列出，便于核对「重跑保持一致去向和版本」。
"""

import hashlib
import json

from .contracts import DriftRerun

DRIFT_REVIEW_STATE = 'review'


def drift_signals(drift_report):
    return tuple(item['signal'] for item in drift_report if item.get('state') == DRIFT_REVIEW_STATE)


def _canonical_json(document):
    return json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def document_digest(document):
    return hashlib.sha256(_canonical_json(document).encode('utf-8')).hexdigest()


def disposition_signature(dispositions):
    """去向签名：只取单号与去向，保证与展示字段无关的稳定指纹。"""
    payload = [(item.key, item.disposition, item.logger_revision) for item in dispositions]
    payload.sort()
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ).hexdigest()


def rerun_consistency(drift_report, first_dispositions, rerun_dispositions,
                      first_document, rerun_document):
    signals = drift_signals(drift_report)
    drift_detected = bool(signals)

    first_sig = disposition_signature(first_dispositions)
    rerun_sig = disposition_signature(rerun_dispositions)
    first_digest = document_digest(first_document)
    rerun_digest = document_digest(rerun_document)

    first_map = {item.key: item.disposition for item in first_dispositions}
    rerun_map = {item.key: item.disposition for item in rerun_dispositions}
    changed = tuple(sorted(
        key for key in set(first_map) | set(rerun_map)
        if first_map.get(key, None) != rerun_map.get(key, None)
    ))

    return DriftRerun(
        drift_detected=drift_detected, drift_signals=signals,
        same_dispositions=first_sig == rerun_sig and not changed,
        same_version=first_digest == rerun_digest,
        document_digest=rerun_digest, disposition_signature=rerun_sig,
        changed_keys=changed,
    )
