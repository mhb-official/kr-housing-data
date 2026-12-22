"""한국 청약·공매 공공데이터 라이브러리.

- :class:`ApplyhomeClient` — 청약홈 분양정보·경쟁률·당첨 가점
- :class:`LhClient` — LH 분양·임대 공고
- :class:`OnbidClient` — 온비드 공매 물건·입찰결과
- :func:`calculate_score` — 청약 가점 계산, :func:`compare_with_winners` — 과거 당첨 가점과 비교
"""

__version__ = "0.3.1"

from .applyhome import ApplyhomeClient  # noqa: E402
from .cache import FileCache, MemoryCache  # noqa: E402
from .errors import ApiError, KrHousingError, RateLimitError, ServiceKeyError  # noqa: E402
from .export import to_dataframe, to_records  # noqa: E402
from .lh import LhClient  # noqa: E402
from .onbid import OnbidClient  # noqa: E402
from .score import CheongyakScore, ScoreComparison, calculate_score, compare_with_winners, homeless_months  # noqa: E402
from .seen import SeenStore, item_key  # noqa: E402

__all__ = [
    "ApiError",
    "ApplyhomeClient",
    "CheongyakScore",
    "FileCache",
    "KrHousingError",
    "LhClient",
    "MemoryCache",
    "OnbidClient",
    "RateLimitError",
    "ScoreComparison",
    "SeenStore",
    "ServiceKeyError",
    "__version__",
    "calculate_score",
    "compare_with_winners",
    "homeless_months",
    "item_key",
    "to_dataframe",
    "to_records",
]
