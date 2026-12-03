"""Local API-credit budget, so scheduled jobs never exceed a provider plan's limits.

Counts are kept in Redis per UTC minute and per UTC day. A request that would exceed either limit is
refused *before* it is sent, and reported as rate_limited. This protects the plan; the provider's own
429 responses are still mapped separately.
"""

from datetime import UTC, datetime

import redis

from app.data.providers.base import ProviderRateLimited

KEY_MIN = "hq:credits:{}:min:{}"
KEY_DAY = "hq:credits:{}:day:{}"


class CreditBudget:
    def __init__(self, provider: str, per_minute: int, per_day: int, client: redis.Redis):
        self.provider = provider
        self.per_minute = per_minute
        self.per_day = per_day
        self._r = client

    def _keys(self, now: datetime) -> tuple[str, str]:
        return (
            KEY_MIN.format(self.provider, now.strftime("%Y%m%d%H%M")),
            KEY_DAY.format(self.provider, now.strftime("%Y%m%d")),
        )

    def spend(self, n: int = 1, now: datetime | None = None) -> None:
        kmin, kday = self._keys(now or datetime.now(UTC))
        pipe = self._r.pipeline()
        pipe.incrby(kmin, n).expire(kmin, 120).incrby(kday, n).expire(kday, 2 * 86400)
        used_min, _, used_day, _ = pipe.execute()
        if used_min > self.per_minute or used_day > self.per_day:
            self._r.pipeline().decrby(kmin, n).decrby(kday, n).execute()
            which = "minute" if used_min > self.per_minute else "day"
            raise ProviderRateLimited(
                self.provider,
                f"local credit budget for this {which} reached "
                f"({self.per_minute}/min, {self.per_day}/day); request not sent",
            )

    def usage(self, now: datetime | None = None) -> dict:
        kmin, kday = self._keys(now or datetime.now(UTC))
        m, d = self._r.mget(kmin, kday)
        return {
            "minute_used": int(m or 0),
            "minute_limit": self.per_minute,
            "day_used": int(d or 0),
            "day_limit": self.per_day,
        }
