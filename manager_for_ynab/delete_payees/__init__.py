from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from dataclasses import replace
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING

import aiosqlite
import rich
from asyncio_for_ynab import ApiClient
from asyncio_for_ynab import ApiException
from asyncio_for_ynab import Configuration
from asyncio_for_ynab import PayeesApi
from rich.table import Table
from sqlite_export_for_ynab import default_db_path
from sqlite_export_for_ynab import sync

from manager_for_ynab._args import nonblank
from manager_for_ynab._auth import resolve_token

if TYPE_CHECKING:
    from collections.abc import Sequence


_PACKAGE = "manager-for-ynab delete-payees"
_UNUSED_PAYEES_QUERY = (
    files("manager_for_ynab.delete_payees").joinpath("unused_payees.sql").read_text()
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=_PACKAGE,
        description="Delete one or more payees.",
    )
    parser.add_argument(
        "--plan-id",
        type=nonblank,
        help="YNAB plan ID. Required if you have more than one plan.",
    )
    parser.add_argument(
        "--payee-ids",
        dest="payee_ids",
        action="append",
        type=nonblank,
        default=[],
        help=(
            "Payee ID to delete. Repeat for multiple payees. If omitted, finds all "
            "unused payee IDs in the plan: payees not referenced by any "
            "transaction, subtransaction, scheduled transaction, or scheduled "
            "subtransaction, excluding transfer payees and balance-adjustment "
            "payees. Unapproved imports matched to an approved transaction don't "
            "count as references."
        ),
    )
    parser.add_argument(
        "--for-real",
        action="store_true",
        help="Delete the payees instead of only previewing them.",
    )
    parser.add_argument(
        "--sqlite-export-for-ynab-db",
        type=Path,
        default=default_db_path(),
        help="Path to sqlite-export-for-ynab SQLite DB file.",
    )
    parser.add_argument(
        "--sqlite-export-for-ynab-full-refresh",
        action="store_true",
        help="Whether to refresh the SQLite DB from scratch.",
    )
    parser.add_argument(
        "--sync",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Refresh the SQLite DB before using it.",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress output.")
    return parser


@dataclass(frozen=True)
class Payee:
    id: str
    name: str
    deleted: bool = False


@dataclass(frozen=True)
class DeletePayeesResult:
    plan_id: str
    payees: list[Payee]


async def _resolve_plan_id(con: aiosqlite.Connection, plan_id: str | None) -> str:
    async with con.execute("SELECT id, name FROM plans") as cur:
        rows = await cur.fetchall()
    plans = {str(row["id"]): str(row["name"]) for row in rows}
    if not plans:
        raise RuntimeError("No plans found in this YNAB account.")

    if plan_id is not None:
        if plan_id not in plans:
            raise RuntimeError(f"No plan found with id '{plan_id}'.")
        return plan_id
    if len(plans) == 1:
        return next(iter(plans))

    names = ", ".join(f"{name} ({id_})" for id_, name in plans.items())
    raise RuntimeError(f"Found {len(plans)} plans - {names}. Specify --plan-id.")


async def _resolve_payees(
    con: aiosqlite.Connection, plan_id: str, payee_ids: Sequence[str]
) -> list[tuple[str, str]]:
    async with con.execute(
        "SELECT id, name FROM payees WHERE plan_id = ? AND NOT deleted", (plan_id,)
    ) as cur:
        rows = await cur.fetchall()

    names_by_id = {str(row["id"]): str(row["name"]) for row in rows}

    resolved: list[tuple[str, str]] = []
    missing: list[str] = []
    for payee_id in payee_ids:
        name = names_by_id.get(payee_id)
        if name is None:
            missing.append(payee_id)
            continue
        resolved.append((payee_id, name))

    if missing:
        raise RuntimeError(f"No payee found matching id(s): {', '.join(missing)}.")

    return resolved


async def _find_unused_payees(
    con: aiosqlite.Connection, plan_id: str
) -> list[tuple[str, str]]:
    async with con.execute(_UNUSED_PAYEES_QUERY, {"plan_id": plan_id}) as cur:
        rows = await cur.fetchall()

    return [(str(row["payee_id"]), str(row["payee_name"])) for row in rows]


async def delete_payees(
    *,
    plan_id: str | None,
    payee_ids: Sequence[str],
    for_real: bool,
    db: Path,
    full_refresh: bool,
    should_sync: bool = True,
    token_override: str | None,
    quiet: bool = False,
) -> DeletePayeesResult:
    token = resolve_token(token_override)

    if should_sync:
        _print("** Refreshing SQLite DB **", quiet=quiet)
        await sync(token, db, full_refresh, quiet=quiet)
        _print("** Done **", quiet=quiet)

    async with aiosqlite.connect(db) as con:
        con.row_factory = aiosqlite.Row
        resolved_plan_id = await _resolve_plan_id(con, plan_id)
        resolved_payees = (
            await _resolve_payees(con, resolved_plan_id, payee_ids)
            if payee_ids
            else await _find_unused_payees(con, resolved_plan_id)
        )
    payees = [Payee(id=payee_id, name=name) for payee_id, name in resolved_payees]

    if not payees:
        _print(f"No unused payees found in plan {resolved_plan_id}.", quiet=quiet)
        return DeletePayeesResult(plan_id=resolved_plan_id, payees=payees)

    _print(f"Plan: {resolved_plan_id}", quiet=quiet)
    _print_payees(payees, quiet=quiet)

    if not for_real:
        return DeletePayeesResult(plan_id=resolved_plan_id, payees=payees)

    async with ApiClient(Configuration(access_token=token)) as api_client:
        payees_api = PayeesApi(api_client)
        for i, payee in enumerate(payees):
            try:
                await payees_api.delete_payee(resolved_plan_id, payee.id)
            except ApiException as err:
                if not quiet:
                    print(
                        f"Failed to delete payee {payee.name!r}: {err}",
                        file=sys.stderr,
                    )
                continue
            payees[i] = replace(payee, deleted=True)
            _print(f"Deleted payee {payee.name!r}.", quiet=quiet)

    return DeletePayeesResult(plan_id=resolved_plan_id, payees=payees)


def _print(message: str, *, quiet: bool) -> None:
    if not quiet:
        print(message)


def _print_payees(payees: list[Payee], *, quiet: bool) -> None:
    if quiet:
        return

    table = Table(title="Payees To Delete")
    table.add_column("ID")
    table.add_column("Payee")
    for payee in payees:
        table.add_row(payee.id, payee.name)
    rich.print(table)


async def run(
    argv: Sequence[str] | None = None, *, token_override: str | None = None
) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = await delete_payees(
            plan_id=args.plan_id,
            payee_ids=args.payee_ids,
            for_real=args.for_real,
            db=args.sqlite_export_for_ynab_db,
            full_refresh=args.sqlite_export_for_ynab_full_refresh,
            should_sync=args.sync,
            token_override=token_override,
            quiet=args.quiet,
        )
    except RuntimeError as err:
        print(err)
        return 1

    if not args.for_real:
        if result.payees:
            _print("Use --for-real to actually delete the payees.", quiet=args.quiet)
        return 0

    return int(not all(payee.deleted for payee in result.payees))


__all__ = ["DeletePayeesResult", "Payee", "build_parser", "delete_payees", "run"]
