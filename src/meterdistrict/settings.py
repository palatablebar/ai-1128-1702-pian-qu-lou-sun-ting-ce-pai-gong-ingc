from datetime import datetime

TITLE = '片区漏损听测派工'
MODEL_LABEL = '弹性网回归'
TARGET_NAME = '夜间超额流量'
CLASSIFIER = False
TARGET_MAX = 80
HIGH_FIRST = True
QUANTILE = None
EXPOSURE_LIMIT = 48.0
SIGNALS = (('min_flow', '夜间最小流量/m³', 2.0, 65.0), ('pressure_delta', '压差/kPa', 3.0, 55.0), ('pipe_years', '管龄/年', 1.0, 38.0))
COHORTS = ('住宅支管', '商服环线', '学校水区')
CROSS_FIELDS = (0, 2)
MIN_GROUP = 6
CHANNELS = ('听音班组', '巡查车位', '复核席位')
CHANNEL_LIMITS = (9, 8, 9)
CAPACITY_LABEL = '听音班组'
AREA_LIMIT = 2
MAX_AREA_SHARES = {}
DEFAULT_BUDGET = 16
HISTORIC_SNAPSHOT_HOURS = 1.5
EMBARGO_HOURS = 48
VALIDATION_START = datetime.fromisoformat('2026-09-16T00:00:00+00:00')
EVALUATION_END = datetime.fromisoformat('2026-10-10T00:00:00+00:00')
FREEZE = datetime.fromisoformat('2026-10-15T12:00:00+00:00')
