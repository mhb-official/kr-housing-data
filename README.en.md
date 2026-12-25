# kr-housing-data

<!-- mcp-name: io.github.mhb-official/kr-housing-data -->

[![CI](https://github.com/mhb-official/kr-housing-data/actions/workflows/ci.yml/badge.svg)](https://github.com/mhb-official/kr-housing-data/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/kr-housing-data.svg)](https://pypi.org/project/kr-housing-data/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Python library and MCP server for Korean public housing data: Applyhome (청약홈) housing-subscription notices and results, LH sale and rental notices, and Onbid public auctions.** [한국어](README.md)

It wraps the read-only Open APIs on Korea's public data portal (data.go.kr), needs a free service key, and returns typed records (dates as `date`, prices as KRW `int`).

- **Applyhome / 청약홈 (Korea Real Estate Board)**: notices for *housing subscription* (청약, Korea's application system
  for newly built homes, allocated by points or lottery), unit types and prices, competition rates,
  special-supply applications, winners' points (가점: lowest, highest, average), monthly winner statistics
- **LH / 한국토지주택공사 (Korea Land & Housing Corp.)**: sale and rental notices, attachments, application windows
- **Onbid / 온비드 (KAMCO, Korea Asset Management Corp.)**: real-estate public-auction listings, item details, bid results
- **Subscription-score calculator**: compute the 84-point 가점 (years without a home, dependents, savings-account
  period) and see which recent developments, by region, had a lowest winning score within reach
- **New-notice alerts** to Telegram, Discord or Slack, plus a reminder the day before each application date (special
  supply, 1st priority, 2nd priority) and winner announcement, with a ready-made GitHub Actions workflow (no server needed)
- **Filters** by district, exclusive area and price cap, and calendar (`.ics`) export
- **MCP server** for AI tools such as Claude and Codex

## What it normalizes

| Raw API | This library |
|---|---|
| Dates as `2026-11-20`, `20261120`, `2026.11.20`, `202611201000` | `datetime.date` / `datetime` |
| Applyhome prices in units of 10,000 KRW as strings (`"98,500"`) | KRW `int` (`985_000_000`) |
| Area hidden in the unit type (`"084.9904A"`) | `exclusive_area_m2=84.9904` |
| Application dates for special supply, 1st and 2nd priority spread over a dozen columns by residence | `stages`: one period per stage, split by residence only when the dates differ |
| Province names as `서울` / `서울특별시` / full addresses | short name (`서울`) |
| Gwangju and Jeonnam merged as `전남광주통합특별시` (LH, Onbid; Onbid rejects the old names) | `"광주·전남"`; filters by 광주 or 전남 send the merged name |
| Different paging per service | iterates to the end automatically |
| Transient failures (429, 5xx, dropped connections) | retries with exponential backoff |
| Key errors in different shapes per gateway (401 JSON on odcloud, 403 JSON on apis.data.go.kr) | `ServiceKeyError` |
| Service key embedded in request URLs | never included in exception messages |

Every record keeps the original row in `raw`.

## Install

```bash
pip install kr-housing-data
pip install "kr-housing-data[pandas]"  # with DataFrame export
```

Python 3.10+. The only dependency is `httpx`.

## Service key

Sign up at [data.go.kr](https://www.data.go.kr) and request access ("활용신청") to each service you need.
Your account gets a single service key; it works for every service once that service's application is approved.

| Area | Service | Portal ID | Methods |
|---|---|---|---|
| Applyhome | Subscription notices and unit types | [15098547](https://www.data.go.kr/data/15098547/openapi.do) | `notices`, `notice`, `house_types` |
| Applyhome | Competition rates, special supply, winning scores | [15098905](https://www.data.go.kr/data/15098905/openapi.do) | `competition`, `special_supply_status`, `winning_scores` |
| Applyhome | Monthly applicant / winner statistics | [15110812](https://www.data.go.kr/data/15110812/openapi.do) | `score_stats`, `age_stats` |
| LH | Sale / rental notice list | [15058530](https://www.data.go.kr/data/15058530/openapi.do) | `notices`, `open_notices` |
| LH | Notice details | [15057999](https://www.data.go.kr/data/15057999/openapi.do) | `detail` |
| Onbid | Real-estate item list | [15157207](https://www.data.go.kr/data/15157207/openapi.do) | `items` |
| Onbid | Real-estate item detail | [15157247](https://www.data.go.kr/data/15157247/openapi.do) | `detail` |
| Onbid | Bid results | [15157252](https://www.data.go.kr/data/15157252/openapi.do) | `bid_results` |

Pass the key as `service_key=` or set `KR_HOUSING_SERVICE_KEY` (`DATA_GO_KR_SERVICE_KEY` also works). Both the "encoded" and "decoded" key work.

```bash
export KR_HOUSING_SERVICE_KEY="your-key"
```

## Quick start

```python
from datetime import date
from kr_housing_data import ApplyhomeClient, LhClient, OnbidClient, to_dataframe

with ApplyhomeClient() as client:
    notices = client.notices(month="2027-01", region="서울")          # announced in Jan 2027, Seoul
    accepting = client.notices(month="2027-01", by="reception")       # application window overlaps Jan
    types = client.house_types(notices[0].house_manage_no)            # units, areas (m²), top price (KRW)
    rates = client.competition(notices[0].house_manage_no)            # by priority (1st/2nd) and residence
    scores = client.winning_scores(notices[0].house_manage_no)        # lowest / highest / average points
    df = to_dataframe(notices)                                       # needs the [pandas] extra

with LhClient() as client:
    lh = client.notices(date(2027, 1, 1), date(2027, 1, 31), types=["rental"], region="경기")
    detail = client.detail(lh[0])                                     # attachments, application window

with OnbidClient() as client:
    items = client.items(region="서울", bid_start=date(2027, 1, 1), bid_end=date(2027, 1, 31), limit=50)
    results = client.bid_results(date(2027, 1, 1), date(2027, 1, 31))  # winning bids and ratios
```

Notice kinds: `apt`, `remainder` (no-priority 무순위 sales, leftover units, cancelled-contract resupply),
`officetel` (officetels and urban-type housing), `rental` (public-supported private rental),
`optional` (discretionary supply, 임의공급).

Caching: `ApplyhomeClient(cache=MemoryCache(ttl=600))` or `cache=FileCache("~/.cache/krhousing")`.
Cache keys never contain the service key.

## Command line

```bash
krhousing cheongyak --region 서울 --month 2027-01
krhousing competition 2027000011 --format csv
krhousing score --birth 1990-05-01 --dependents 2 --account-since 2014-06-10 --house 2027000011
krhousing score --birth 1990-05-01 --dependents 2 --account-since 2014-06-10 --recent 3 --region 서울
krhousing lh --month 2027-01 --type rental --region 경기
krhousing onbid --region 서울 --month 2027-01 --limit 20 --format json
```

**Only new items.** For alert bots or cron jobs, list commands (`cheongyak`, `lh`, `onbid`, `onbid-results`) accept
`--only-new FILE`: items already recorded in FILE are skipped and the rest are recorded. In Python use `SeenStore`:

```python
from kr_housing_data import ApplyhomeClient, SeenStore

seen = SeenStore("~/.krhousing/seen.json")
with ApplyhomeClient() as client:
    for notice in seen.filter_new(client.notices(month="2027-01", region="서울")):
        print(notice.name)   # only notices not seen before
```

**Alerts.** `krhousing notify` sends newly posted notices to Telegram (`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`),
Discord (`DISCORD_WEBHOOK_URL`) or Slack (`SLACK_WEBHOOK_URL`); with none set it prints to stdout. The first run only
records what is already listed and sends a one-line "started" message. To run it twice a day without a server, copy
[`examples/github-actions/krhousing-alert.yml`](examples/github-actions/krhousing-alert.yml) into your own repository's
`.github/workflows/`, add the secrets above plus `KR_HOUSING_SERVICE_KEY`, and run it once from the Actions tab.

```bash
krhousing notify --seen alert.json --region 서울 --source cheongyak --source lh --dry-run
krhousing notify --seen alert.json --source cheongyak --remind --region 서울 --place 강남구 --max-area 84
krhousing cheongyak --month 2027-01 --region 서울 --ics cheongyak.ics
```

`--remind [DAYS]` (default 1, up to 14) sends each upcoming date once: application dates by stage and the winner
announcement for Applyhome, the closing date for LH. `--place`, `--min-area`, `--max-area` and `--max-price` narrow
Applyhome notices; `--max-area 84` includes 84.99 m². LH lists carry no address, so `--place` looks only at the title there.

## MCP server

An [MCP](https://modelcontextprotocol.io) server lets AI tools such as Claude and Codex call the library directly.

```bash
pip install "kr-housing-data[mcp]"
krhousing-mcp   # stdio
```

Tools (all read-only): `search_cheongyak`, `get_upcoming_schedule`, `get_house_types`, `get_competition`, `get_special_supply`,
`get_winners`, `get_winner_stats`, `calculate_cheongyak_score`, `find_notices_for_score`, `search_lh_notices`, `search_onbid`, `get_onbid_item`, `get_onbid_results`.
The service key is read only from environment variables (`KR_HOUSING_SERVICE_KEY`, or `DATA_GO_KR_SERVICE_KEY` as a fallback); without either, tools return an error explaining how to get one.

**Claude Desktop** (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "kr-housing-data": {
      "command": "krhousing-mcp",
      "env": { "KR_HOUSING_SERVICE_KEY": "your-key" }
    }
  }
}
```

With [uv](https://docs.astral.sh/uv/): `"command": "uvx", "args": ["--from", "kr-housing-data[mcp]", "kr-housing-data"]` (`kr-housing-data` is the same command as `krhousing-mcp`).
Listed on the official [MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.mhb-official/kr-housing-data`.
Docker: `docker build -t kr-housing-data .` then `docker run -i --rm -e KR_HOUSING_SERVICE_KEY=... kr-housing-data`.
Try it on [Glama](https://glama.ai/mcp/servers/mhb-official/kr-housing-data): browse the tools and quality score, and test the server online with the [MCP Inspector](https://glama.ai/mcp/inspector).

**Claude Code**

```bash
claude mcp add kr-housing-data -e KR_HOUSING_SERVICE_KEY=your-key -- krhousing-mcp
```

**Codex** (`~/.codex/config.toml`)

```toml
[mcp_servers.kr-housing-data]
command = "krhousing-mcp"
env = { KR_HOUSING_SERVICE_KEY = "your-key" }
```

## Real-transaction prices

Ministry of Land real-transaction prices are already covered well by
[PublicDataReader](https://github.com/WooilJeong/PublicDataReader), so they are not duplicated here.
See [examples/with_publicdatareader.py](examples/with_publicdatareader.py) for using both together.

## Status

The current release is 0.4.1; the API may change before 1.0 (see [CHANGELOG](CHANGELOG.md)).
On 2026-12-15 each data.go.kr service was called against the live APIs ([scripts/live_check.py](scripts/live_check.py)).
Verified: Applyhome notices, unit types, competition, special supply, winning scores, monthly score statistics
(`score_stats`); LH notices and details; Onbid items (including the province filter), details and bid results.
Not yet verified live: the Applyhome age-group statistics (`age_stats`), which follow the portal's published spec. Please open an issue if you see a mismatch.

Tests run on fake responses only; CI never calls the real APIs.

## License

[MIT](LICENSE). The data itself is subject to each data.go.kr service's terms. This is an unofficial tool
and is not affiliated with any of the agencies above.
