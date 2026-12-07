"""The aicfo-spend command."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

from aicfo_spend import __version__, inbox, page_store, recommendations
from aicfo_spend.bills import BILLS_FILE_NAME, check_bills, read_bills, summarize_bills
from aicfo_spend.dashboard import build_dashboard, write_dashboard
from aicfo_spend.errors import InputError, UserError
from aicfo_spend.forecast import describe_forecast, describe_score, forecast_after
from aicfo_spend.months import Month
from aicfo_spend.other_vendors import other_ai_spend, summarize_other_ai_spend
from aicfo_spend.pace import describe_forecast_check, describe_pace, pace_of, saved_forecast
from aicfo_spend.raw_store import DATES_IN_NAME, REPLACED_NOTE, SOURCES, save_raw
from aicfo_spend.report import build_month, describe_change, dollars, summarize
from aicfo_spend.settings import BILLINGS, SETTINGS_FILE_NAME, Settings, load_settings
from aicfo_spend.setup_state import (
    IN_THE_CLOUD,
    NOT_SCHEDULED,
    ON_THIS_COMPUTER,
    describe_schedule,
    describe_setup,
    record_schedule,
    setup_problems,
    setup_stages,
)
from aicfo_spend.spend_table import write_spend_csv
from aicfo_spend.tool_settings import check_page_was_read, describe_from_page, set_tool, take_from_page, waiting_document
from aicfo_spend.usage import USAGE_FILE_NAME, build_usage, summarize_usage, write_usage_csv
from aicfo_spend.workspace import create_workspace
from aicfo_spend.wrapped.company import run_company
from aicfo_spend.wrapped.person import run_me
from aicfo_spend.wrapped.sessions import run_sessions


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    commands: dict[str, Callable[[argparse.Namespace], int]] = {
        "init": _run_init,
        "settings": _run_settings,
        "setup": _run_setup,
        "schedule": _run_schedule,
        "tool": _run_tool,
        "tools-from-page": _run_tools_from_page,
        "save": _run_save,
        "report": _run_report,
        "forecast": _run_forecast,
        "pace": _run_pace,
        "dashboard": _run_dashboard,
        "recommend": _run_recommend,
        "decide": _run_decide,
        "pack": _run_pack,
        "unpack": _run_unpack,
        "inbox": _run_inbox,
        "inbox-price": _run_inbox_price,
        "inbox-refuse": _run_inbox_refuse,
        "wrapped": _run_wrapped,
    }
    try:
        return commands[args.command](args)
    except UserError as error:
        print(f"aicfo-spend: {error}", file=sys.stderr)
        return 1


def describe_settings(settings: Settings) -> str:
    lines = [f"Company: {settings.company_name or '(not set)'}"]
    if settings.visibility == "team":
        lines.append("Visibility: team (shared outputs show teams, not people)")
    else:
        lines.append("Visibility: person (shared outputs can show each person's spend)")
    if settings.seats:
        lines.append("Seats:")
        for vendor, plans in settings.seats.items():
            for seat_type, plan in plans.items():
                lines.append(f"  {vendor} {seat_type}: {plan.bought} bought at ${plan.price_usd:,.2f} a month")
    else:
        lines.append(
            f"Seats: not set up yet. The dashboard works without them; add each vendor's seat prices "
            f"and seats bought to {SETTINGS_FILE_NAME} when you have them"
        )
    alerts = settings.alerts
    lines.append(
        f"Alerts: a spike is a team's day over {alerts.spike_multiple}× its 28-day median and "
        f"${alerts.spike_min_usd:,.2f} above it; over pace is {alerts.over_pace_percent}% above the forecast"
    )
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aicfo-spend",
        description="Where a company's AI money went and where it's heading.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    init = commands.add_parser("init", help="set up a company's workspace folder")
    init.add_argument("folder", help="where to create the workspace (outside any git repo)")
    init.add_argument("--company", help="the company's name (defaults to the folder's name)")

    settings = commands.add_parser("settings", help="check a workspace's settings file and summarize it")
    settings.add_argument("folder", help="the workspace folder")

    setup = commands.add_parser("setup", help="list the setup stages, which are done and what the next one adds")
    setup.add_argument("folder", help="the workspace folder")

    schedule = commands.add_parser(
        "schedule", help="record where the daily refresh runs, or that none does, so setup and the dashboard can say so; or show the record"
    )
    schedule.add_argument("folder", help="the workspace folder")
    schedule.add_argument(
        "where",
        nargs="?",
        choices=(ON_THIS_COMPUTER, IN_THE_CLOUD, NOT_SCHEDULED),
        help="computer: a scheduled task on this computer; cloud: a cloud scheduled task; none: no task, or it was removed. "
        "Leave it out to see what's recorded",
    )

    tool = commands.add_parser("tool", help="leave one of the other AI tools out of the analysis, count it again, or say how it's billed")
    tool.add_argument("folder", help="the workspace folder")
    tool.add_argument("vendor", help="the tool, as settings name it, like Cursor")
    counting = tool.add_mutually_exclusive_group()
    counting.add_argument("--exclude", action="store_true", help="leave its spend out of every total and forecast from this month on")
    counting.add_argument("--include", action="store_true", help="count its spend again from this month on")
    tool.add_argument(
        "--billing",
        choices=BILLINGS,
        help="monthly: each month counts what was paid; yearly: each charge counts a twelfth a month for twelve months",
    )

    from_page = commands.add_parser(
        "tools-from-page",
        help="record the tool choices people who can edit the dashboard page stored on it, and write the batch that deletes them",
    )
    from_page.add_argument("folder", help="the workspace folder")
    from_page.add_argument("documents", help="the folder the page's `tools` collection was read into")
    from_page.add_argument(
        "--version",
        action="append",
        default=[],
        metavar="DOCUMENT=VERSION",
        help="the version the database gave a document when it was read, like tool-cursor=12; give one for each document",
    )

    save = commands.add_parser("save", help="save a download into the workspace, once and read-only")
    save.add_argument("folder", help="the workspace folder")
    save.add_argument("source", choices=SOURCES, help="what the download is")
    save.add_argument("--start", required=True, help="first day it covers, like 2026-09-01")
    save.add_argument("--end", help="last day it covers (defaults to --start)")
    save.add_argument("--file", help="the downloaded file (reads standard input if left out)")
    save.add_argument(
        "--remove-original",
        action="store_true",
        help="delete --file once it's saved, such as a copy left in Downloads",
    )

    report = commands.add_parser("report", help="build a month's spend table and summarize it by team")
    report.add_argument("folder", help="the workspace folder")
    report.add_argument("month", help="the month, like 2026-09")
    # Not a report option: accepted only to say where comparing with the export lives.
    report.add_argument("--compare", help=argparse.SUPPRESS)

    forecast = commands.add_parser("forecast", help="forecast next month's spend, and optionally score it")
    forecast.add_argument("folder", help="the workspace folder")
    forecast.add_argument("--as-of", help="use only data through this day (defaults to today)")
    forecast.add_argument("--score", help="score the forecast against this month's actual spend, like 2026-09")

    pace = commands.add_parser("pace", help="where a month stands: so far, on pace for, and alerts")
    pace.add_argument("folder", help="the workspace folder")
    pace.add_argument("month", nargs="?", help="the month, like 2026-10 (defaults to this month)")

    dashboard = commands.add_parser("dashboard", help="write a month's numbers for a shared dashboard, rolled up to teams")
    dashboard.add_argument("folder", help="the workspace folder")
    dashboard.add_argument("month", nargs="?", help="the month, like 2026-10 (defaults to this month)")

    recommend = commands.add_parser("recommend", help="suggest seat changes for the operator and track what done ones saved")
    recommend.add_argument("folder", help="the workspace folder")
    recommend.add_argument("month", nargs="?", help="the last whole month to read, like 2026-09 (defaults to last month)")

    decide = commands.add_parser("decide", help="mark a seat recommendation done or declined")
    decide.add_argument("folder", help="the workspace folder")
    decide.add_argument("id", help="the recommendation, like R3")
    decide.add_argument("status", choices=(recommendations.DONE, recommendations.DECLINED))
    decide.add_argument("--on", help="the day it was done or declined (defaults to today)")
    decide.add_argument("--note", default="", help="what was done, in a few words")

    pack = commands.add_parser("pack", help="write the workspace as one file to publish, and an index for the dashboard page's database")
    pack.add_argument("folder", help="the workspace folder")
    pack.add_argument("out", help="where to write the index and the file")

    unpack = commands.add_parser("unpack", help="rebuild a workspace from the index and the file pack wrote")
    unpack.add_argument("documents", help="the folder the index was read into from the database")
    unpack.add_argument("folder", help="a new or empty folder to rebuild the workspace in")
    # Optional here so that leaving it out gets a sentence saying what to fetch, not a usage line.
    unpack.add_argument("--file", help="where the file the index names was saved when it was fetched")

    take = commands.add_parser("inbox", help="take the files dropped on the dashboard page into the workspace")
    take.add_argument("folder", help="the workspace folder")
    take.add_argument("documents", help="the folder the page's inbox collection was read into")
    take.add_argument(
        "--exports-only",
        action="store_true",
        help="take spend exports and leave every invoice unopened in the database, as an unattended run must",
    )
    take.add_argument(
        "--refuse-waiting",
        action="store_true",
        help="take nothing: refuse every waiting file unopened, for when the page's access rule was found missing",
    )

    price = commands.add_parser("inbox-price", help="note the seat price a dropped invoice shows, for a person to confirm")
    price.add_argument("folder", help="the workspace folder")
    price.add_argument("drop", help="the invoice's drop, as `inbox` named it")
    price.add_argument("vendor", help="the vendor, as settings name it, like anthropic")
    price.add_argument("seat_type", help="the seat type, as settings name it, like standard")
    price.add_argument("price", help="the monthly price of one seat on the invoice, like 30.00")

    refuse = commands.add_parser("inbox-refuse", help="mark a dropped invoice the refresh couldn't use, with the reason")
    refuse.add_argument("folder", help="the workspace folder")
    refuse.add_argument("drop", help="the invoice's drop, as `inbox` named it")
    refuse.add_argument("--reason", required=True, help="why, in a few plain words; the page shows it to people who can edit it")

    # The folder comes before the card's name because the skill's launcher always passes
    # `<command> <folder> <the rest>`.
    wrapped = commands.add_parser("wrapped", help="a year-in-review card of how a company, or one person, used Claude")
    wrapped.add_argument("folder", help="the folder this run's files are kept in, outside any repository")
    cards = wrapped.add_subparsers(dest="card", required=True, metavar="card")

    company = cards.add_parser("company", help="build the company's card from the usage exports in the folder's exports/")
    company.add_argument("--name", default="", help="the company's name, to show on the card")
    company.add_argument(
        "--people-files",
        action="store_true",
        help="also write one file per person holding only that person's totals, for an Owner to hand to them",
    )

    sessions = cards.add_parser("sessions", help="list this person's own sessions on this computer, for their Claude to tag")
    sessions.add_argument("--claude-home", help="where Claude Code keeps its files, if not ~/.claude")
    sessions.add_argument("--claude-app", help="where the Claude desktop app keeps its files, if not the usual place")
    sessions.add_argument(
        "--year",
        type=int,
        help="the calendar year to cover; left out, it is the year it was a month before the latest session, so a card made in early January covers the year just ended",
    )

    me = cards.add_parser("me", help="build this person's own card from their sessions, tags and Owner's file")
    me.add_argument("--name", default="", help="a first name to show on the card")
    me.add_argument("--owner-file", help="the file an Owner made for this person with `wrapped company --people-files`")
    me.add_argument("--tags", action="append", default=[], metavar="FILE", help="a tags file; repeat it for each one")
    me.add_argument("--year", type=int, help="the calendar year to cover, when it isn't the one `wrapped sessions` chose")
    return parser


def _run_init(args: argparse.Namespace) -> int:
    folder = Path(args.folder)
    company: str = args.company or folder.expanduser().resolve().name
    created = create_workspace(folder, company)
    print(f"Set up a workspace for {company}:")
    for path in created:
        print(f"  created {path}")
    print(
        "Next: save Ramp's API spend and people list with `aicfo-spend save`, then run `report`, `pace` and "
        f"`dashboard`. Seat prices and the rest can wait: `aicfo-spend setup {folder}` lists every stage."
    )
    return 0


def _run_settings(args: argparse.Namespace) -> int:
    print(describe_settings(load_settings(Path(args.folder).expanduser())))
    return 0


def _run_setup(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    settings = load_settings(workspace)
    print(describe_setup(setup_stages(workspace, settings, date.today()), setup_problems(workspace, settings)))
    return 0


def _run_schedule(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    load_settings(workspace)
    print(record_schedule(workspace, args.where, date.today()) if args.where else describe_schedule(workspace))
    return 0


def _run_tools_from_page(args: argparse.Namespace) -> int:
    versions: dict[str, str] = {}
    for pair in args.version:
        name, equals, version = pair.partition("=")
        if not equals or not name or not version:
            raise InputError("a --version is a document's name, an equals sign and its version, like tool-cursor=12")
        versions[name] = version
    today = date.today()
    print(describe_from_page(take_from_page(Path(args.folder), Path(args.documents), Month.of(today), today, versions)))
    return 0


def _run_tool(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    today = date.today()
    load_settings(workspace)
    check_page_was_read(workspace, today)
    included = False if args.exclude else True if args.include else None
    print(set_tool(workspace, args.vendor, Month.of(today), included, args.billing))
    document = waiting_document(workspace, args.vendor)
    if document is not None:
        print(
            f"If the page's `tools` collection held `{document}` when it was read, delete that document once the "
            "folder is stored, pinned with the version it had, so the page stops showing an older choice as pending."
        )
    return 0


def _run_save(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    if not (workspace / SETTINGS_FILE_NAME).exists():
        raise InputError(f"{workspace} isn't a workspace; set one up with `aicfo-spend init`")
    start = _day(args.start)
    end = _day(args.end) if args.end else start
    download: Path | None = None
    if args.file:
        download = Path(args.file).expanduser()
        if not download.is_file():
            raise InputError(f"no file at {download}")
        _check_dates_in_name(download, start, end)
        content = download.read_bytes()
    elif args.remove_original:
        raise InputError("--remove-original needs --file, the download to delete once it's saved")
    else:
        content = sys.stdin.buffer.read()
    path = save_raw(workspace, args.source, start, end, content)
    print(f"Saved {path.relative_to(workspace)}")
    if path.read_bytes() != content:
        print(REPLACED_NOTE)
    if download is not None and args.remove_original:
        download.unlink()
        print(f"Removed {download}")
    return 0


def _check_dates_in_name(download: Path, start: date, end: date) -> None:
    named = DATES_IN_NAME.search(download.name)
    if named is None:
        return
    first, last = _day(named.group(1)), _day(named.group(2))
    if (first, last) != (start, end):
        raise InputError(
            f"{download.name} is named for {first} to {last}, but --start and --end say {start} to {end}. "
            "Save it with the days in its name, or check it's the file you meant."
        )


def _run_report(args: argparse.Namespace) -> int:
    if args.compare:
        raise InputError(
            "report has no --compare. Comparing the roster with a claude.ai spend export is the skill's "
            "roster_to_people.py: python3 <skill>/scripts/roster_to_people.py <folder> <seat roster rows> --compare <export>"
        )
    workspace = Path(args.folder).expanduser()
    settings = load_settings(workspace)
    month = Month.parse(args.month)
    spend = build_month(workspace, month, settings)
    output = workspace / "out" / month.label / "spend.csv"
    write_spend_csv(spend.rows, output)
    print(summarize(spend, settings.company_name))
    # The month's own report has already succeeded, so trouble with last month's files only skips the comparison.
    try:
        previous = build_month(workspace, month.previous_month(), settings)
        print("\n" + describe_change(spend, previous, show_people=settings.visibility == "person"))
    except UserError as error:
        print(f"\nChange from last month isn't available: {error}")
    if month.last_day < date.today():
        # Like the change from last month, trouble with last month's files only skips the check.
        try:
            check = describe_forecast_check(workspace, settings, spend)
        except UserError as error:
            check = f"How the forecast did isn't available: {error}"
        if check:
            print("\n" + check)
    if (workspace / BILLS_FILE_NAME).exists():
        print("\n" + summarize_bills(month, check_bills(spend, read_bills(workspace, settings), settings)))
    other = other_ai_spend(workspace, month, settings)
    if other is not None:
        print("\n" + summarize_other_ai_spend(month, other, sum((row.amount_usd for row in spend.rows), Decimal(0))))
    usage = build_usage(workspace, month)
    print("\n" + summarize_usage(usage))
    usage_output = output.with_name(USAGE_FILE_NAME)
    if usage.covers is not None:
        write_usage_csv(usage, usage_output)
    print(
        f"\nWrote {output.relative_to(workspace)} ({len(spend.rows)} rows)"
        + (f" and {usage_output.relative_to(workspace)} ({len(usage.rows)} rows)" if usage.covers else "")
    )
    return 0


def _run_forecast(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    settings = load_settings(workspace)
    as_of = _day(args.as_of) if args.as_of else date.today()
    forecast = forecast_after(workspace, settings, as_of)
    print(describe_forecast(forecast))
    if args.score:
        month = Month.parse(args.score)
        if month != forecast.month:
            raise InputError(f"a forecast made as of {as_of} is for {forecast.month.label}; score it against that month")
        print("\n" + describe_score(forecast, build_month(workspace, month, settings), other_ai_spend(workspace, month, settings)))
        try:
            saved = saved_forecast(workspace, month)
        except UserError:
            saved = None
        if saved is not None:
            # The page, `pace` and `report` go by the forecast that was saved; this is a replay, which can differ.
            print(
                f"\nThis replays the forecast with today's downloads and settings. The forecast saved for {month.label} "
                f"on {saved.saved_on} was {dollars(saved.total)}, and `report {month.label}`, `pace` and the dashboard "
                "score that one."
            )
    return 0


def _run_pace(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    settings = load_settings(workspace)
    month = Month.parse(args.month) if args.month else Month.of(date.today())
    pace = pace_of(workspace, settings, month)
    print(describe_pace(pace))
    # Rewritten every time, so the file never shows an alert a later check no longer raises.
    drafts = workspace / "out" / month.label / "alerts.txt"
    drafts.parent.mkdir(parents=True, exist_ok=True)
    drafts.write_text("\n".join(pace.alerts or ["No alerts."]) + "\n", encoding="utf-8")
    print(f"\nSaved the alert drafts to {drafts.relative_to(workspace)}")
    return 0


def _run_dashboard(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    settings = load_settings(workspace)
    month = Month.parse(args.month) if args.month else Month.of(date.today())
    path = write_dashboard(workspace, month, build_dashboard(workspace, settings, month))
    view = "people and teams" if settings.visibility == "person" else "teams only, small ones folded together"
    print(f"Wrote {path.relative_to(workspace)} ({view})")
    return 0


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise InputError(f"{text!r} isn't a date; write it like 2026-09-14") from None


def _run_recommend(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    settings = load_settings(workspace)
    today = date.today()
    last = Month.parse(args.month) if args.month else Month.of(today).previous_month()
    found, notes = recommendations.find_recommendations(workspace, settings, last, today)
    ledger, added = recommendations.add_new(recommendations.read_ledger(workspace), found)
    if added:
        recommendations.write_ledger(workspace, ledger)
    results = recommendations.outcomes(workspace, settings, ledger, today)
    print(recommendations.describe(added, ledger, results, notes, recommendations.not_ready(workspace, settings, last)))
    return 0


def _run_decide(args: argparse.Namespace) -> int:
    workspace = Path(args.folder).expanduser()
    on = _day(args.on) if args.on else date.today()
    ledger = recommendations.decide(recommendations.read_ledger(workspace), args.id, args.status, on, args.note)
    recommendations.write_ledger(workspace, ledger)
    print(f"Marked {args.id.upper()} {args.status} on {on}")
    return 0


def _run_pack(args: argparse.Namespace) -> int:
    packed = page_store.pack(Path(args.folder), Path(args.out), date.today())
    print(f"Packed {packed.files} files, {packed.characters} characters.")
    print(f"Index: {packed.index}")
    # The file's name is printed once, on the "File:" line, to keep it out of every other log line.
    print(f"Files folder: {packed.file.parent.parent}")
    print(f"File: {packed.published_path}")
    print(f"File sha256: {packed.file_sha256}")
    if packed.left_out:
        print(f"Left out {packed.left_out} downloads nothing reads: an older month's daily ones, and saves a later save replaced.")
    if packed.cut_down:
        print(f"Kept {packed.cut_down} earlier days' spend exports as each person's extra usage only, which is all they're read for.")
    if packed.columns_only:
        print(
            f"Kept {packed.columns_only} spend exports, each month's fullest, with every row and only the columns the tool reads: "
            "who, product, model, requests, tokens and extra usage. The rest of what claude.ai exports isn't stored."
        )
    return 0


def _run_unpack(args: argparse.Namespace) -> int:
    written = page_store.unpack(Path(args.documents), Path(args.folder), Path(args.file) if args.file else None)
    print(f"Rebuilt {Path(args.folder).expanduser()} from {written} files")
    return 0


def _run_inbox(args: argparse.Namespace) -> int:
    print(
        inbox.describe(
            inbox.take(
                Path(args.folder), Path(args.documents), date.today(), exports_only=args.exports_only, refuse_waiting=args.refuse_waiting
            )
        )
    )
    return 0


def _run_inbox_price(args: argparse.Namespace) -> int:
    print(inbox.suggest_price(Path(args.folder), args.drop, args.vendor, args.seat_type, args.price))
    return 0


def _run_inbox_refuse(args: argparse.Namespace) -> int:
    print(inbox.refuse(Path(args.folder), args.drop, args.reason))
    return 0


def _run_wrapped(args: argparse.Namespace) -> int:
    folder = Path(args.folder).expanduser()
    if args.card == "company":
        print(run_company(folder, args.name, args.people_files))
    elif args.card == "sessions":
        print(run_sessions(folder, _optional_path(args.claude_home), _optional_path(args.claude_app), _card_year(args.year)))
    else:
        print(
            run_me(
                folder, args.name, _optional_path(args.owner_file), [Path(tags).expanduser() for tags in args.tags], _card_year(args.year)
            )
        )
    return 0


def _card_year(given: int | None) -> int | None:
    if given is not None and not 2000 <= given <= 2100:
        raise InputError(f"--year takes a year like 2026, and {given} isn't one")
    return given


def _optional_path(given: str | None) -> Path | None:
    return Path(given).expanduser() if given else None
