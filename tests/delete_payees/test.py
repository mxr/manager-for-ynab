from __future__ import annotations

from unittest.mock import ANY
from unittest.mock import AsyncMock
from unittest.mock import call
from unittest.mock import patch

import aiosqlite
import pytest
import pytest_asyncio
from asyncio_for_ynab import ApiException
from asyncio_for_ynab import PayeesApi

from manager_for_ynab.delete_payees import DeletePayeesResult
from manager_for_ynab.delete_payees import Payee
from manager_for_ynab.delete_payees import _find_unused_payees
from manager_for_ynab.delete_payees import _resolve_payees
from manager_for_ynab.delete_payees import _resolve_plan_id
from manager_for_ynab.delete_payees import delete_payees
from manager_for_ynab.delete_payees import run
from testing.fixtures import EMPLOYER_PAYEE_ID
from testing.fixtures import PLAN_ID
from testing.fixtures import TRANSFER_PAYEE_ID
from testing.fixtures import apply_ddl
from testing.fixtures import execute_seed
from testing.fixtures import seed_paths


@pytest_asyncio.fixture
async def db_path(request, tmp_path):
    path = tmp_path / "delete-payees.sqlite"
    async with aiosqlite.connect(path) as con:
        await execute_seed(con, *seed_paths(request))
    return path


@pytest.mark.asyncio
async def test_resolve_plan_id_raises_when_no_plans(tmp_path):
    path = tmp_path / "no-plans.sqlite"
    async with aiosqlite.connect(path) as con:
        await apply_ddl(con)
        con.row_factory = aiosqlite.Row
        with pytest.raises(RuntimeError) as excinfo:
            await _resolve_plan_id(con, None)

    assert "No plans found in this YNAB account." in str(excinfo.value)


@pytest.mark.asyncio
async def test_resolve_plan_id_uses_only_plan(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        assert await _resolve_plan_id(con, None) == PLAN_ID


@pytest.mark.asyncio
async def test_resolve_plan_id_uses_explicit_id(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        assert await _resolve_plan_id(con, PLAN_ID) == PLAN_ID


@pytest.mark.asyncio
async def test_resolve_plan_id_raises_for_unknown_id(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        with pytest.raises(RuntimeError) as excinfo:
            await _resolve_plan_id(con, "unknown-plan")

    assert "No plan found with id 'unknown-plan'." in str(excinfo.value)


@pytest.mark.seed("seed-other-plan.sql")
@pytest.mark.asyncio
async def test_resolve_plan_id_raises_when_ambiguous(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        with pytest.raises(RuntimeError) as excinfo:
            await _resolve_plan_id(con, None)

    assert "Found 2 plans" in str(excinfo.value)
    assert "Specify --plan-id." in str(excinfo.value)


@pytest.mark.asyncio
async def test_resolve_payees_matches_exact_ids(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        resolved = await _resolve_payees(
            con, PLAN_ID, [EMPLOYER_PAYEE_ID, TRANSFER_PAYEE_ID]
        )

    assert resolved == [
        (EMPLOYER_PAYEE_ID, "Employer"),
        (TRANSFER_PAYEE_ID, "Transfer"),
    ]


@pytest.mark.asyncio
async def test_resolve_payees_raises_when_any_id_missing(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        with pytest.raises(RuntimeError) as excinfo:
            await _resolve_payees(con, PLAN_ID, [EMPLOYER_PAYEE_ID, "nonexistent-id"])

    assert "No payee found matching id(s): nonexistent-id." in str(excinfo.value)


@pytest.mark.asyncio
async def test_find_unused_payees_excludes_transfer_payees(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        found = await _find_unused_payees(con, PLAN_ID)

    assert found == [(EMPLOYER_PAYEE_ID, "Employer")]


@pytest.mark.seed("seed-transactions.sql", "seed-matched-transactions.sql")
@pytest.mark.asyncio
async def test_find_unused_payees_ignores_imports_matched_to_approved(db_path):
    async with aiosqlite.connect(db_path) as con:
        con.row_factory = aiosqlite.Row
        found = await _find_unused_payees(con, PLAN_ID)

    assert found == [("hidden-import-payee", "Hidden Import")]


@patch("manager_for_ynab.delete_payees.sync", new_callable=AsyncMock)
@pytest.mark.asyncio
async def test_delete_payees_dry_run_only_previews(sync_mock, db_path, capsys):
    ret = await delete_payees(
        plan_id=None,
        payee_ids=[EMPLOYER_PAYEE_ID],
        for_real=False,
        db=db_path,
        full_refresh=False,
        should_sync=False,
        token_override="token",
    )

    out, _ = capsys.readouterr()
    assert ret == DeletePayeesResult(
        plan_id=PLAN_ID, payees=[Payee(id=EMPLOYER_PAYEE_ID, name="Employer")]
    )
    sync_mock.assert_not_awaited()
    assert f"Plan: {PLAN_ID}" in out
    assert "Payees To Delete" in out
    assert EMPLOYER_PAYEE_ID in out
    assert "Employer" in out


@patch("manager_for_ynab.delete_payees.sync", new_callable=AsyncMock)
@pytest.mark.asyncio
async def test_delete_payees_syncs_db_first_when_should_sync(
    sync_mock, db_path, capsys
):
    await delete_payees(
        plan_id=None,
        payee_ids=[EMPLOYER_PAYEE_ID],
        for_real=False,
        db=db_path,
        full_refresh=False,
        should_sync=True,
        token_override="token",
    )

    out, _ = capsys.readouterr()
    sync_mock.assert_awaited_once_with("token", db_path, False, quiet=False)
    assert "** Refreshing SQLite DB **" in out
    assert "** Done **" in out


@patch.object(PayeesApi, "delete_payee", autospec=True)
@patch("manager_for_ynab.delete_payees.sync", new_callable=AsyncMock)
@pytest.mark.asyncio
async def test_delete_payees_quiet_prints_nothing(
    sync_mock, delete_payee_mock, db_path, capsys
):
    ret = await delete_payees(
        plan_id=None,
        payee_ids=[EMPLOYER_PAYEE_ID],
        for_real=True,
        db=db_path,
        full_refresh=False,
        should_sync=True,
        token_override="token",
        quiet=True,
    )

    assert ret == DeletePayeesResult(
        plan_id=PLAN_ID,
        payees=[Payee(id=EMPLOYER_PAYEE_ID, name="Employer", deleted=True)],
    )
    assert capsys.readouterr() == ("", "")
    sync_mock.assert_awaited_once_with("token", db_path, False, quiet=True)


@pytest.mark.asyncio
async def test_delete_payees_raises_when_resolution_fails(db_path):
    with pytest.raises(RuntimeError, match="No payee found matching id"):
        await delete_payees(
            plan_id=None,
            payee_ids=["nonexistent-id"],
            for_real=False,
            db=db_path,
            full_refresh=False,
            should_sync=False,
            token_override="token",
        )


@pytest.mark.seed("seed-other-plan.sql")
@pytest.mark.asyncio
async def test_delete_payees_reports_when_no_unused_payees_found(db_path, capsys):
    ret = await delete_payees(
        plan_id="other-plan",
        payee_ids=[],
        for_real=False,
        db=db_path,
        full_refresh=False,
        should_sync=False,
        token_override="token",
    )

    out, _ = capsys.readouterr()
    assert ret == DeletePayeesResult(plan_id="other-plan", payees=[])
    assert "No unused payees found in plan other-plan." in out


@patch("manager_for_ynab.delete_payees.sync", new_callable=AsyncMock)
@pytest.mark.asyncio
async def test_delete_payees_finds_unused_payees_when_ids_omitted(
    sync_mock, db_path, capsys
):
    ret = await delete_payees(
        plan_id=None,
        payee_ids=[],
        for_real=False,
        db=db_path,
        full_refresh=False,
        should_sync=False,
        token_override="token",
    )

    out, _ = capsys.readouterr()
    assert ret.payees == [Payee(id=EMPLOYER_PAYEE_ID, name="Employer")]
    sync_mock.assert_not_awaited()
    assert EMPLOYER_PAYEE_ID in out
    assert "Employer" in out


@patch.object(PayeesApi, "delete_payee", autospec=True)
@pytest.mark.asyncio
async def test_delete_payees_for_real_deletes_each_payee(
    delete_payee_mock, db_path, capsys
):
    ret = await delete_payees(
        plan_id=None,
        payee_ids=[EMPLOYER_PAYEE_ID, TRANSFER_PAYEE_ID],
        for_real=True,
        db=db_path,
        full_refresh=False,
        should_sync=False,
        token_override="token",
    )

    out, _ = capsys.readouterr()
    assert ret.payees == [
        Payee(id=EMPLOYER_PAYEE_ID, name="Employer", deleted=True),
        Payee(id=TRANSFER_PAYEE_ID, name="Transfer", deleted=True),
    ]
    assert "Deleted payee 'Employer'." in out
    assert "Deleted payee 'Transfer'." in out
    assert delete_payee_mock.await_args_list == [
        call(ANY, PLAN_ID, EMPLOYER_PAYEE_ID),
        call(ANY, PLAN_ID, TRANSFER_PAYEE_ID),
    ]


@patch.object(
    PayeesApi,
    "delete_payee",
    autospec=True,
    side_effect=[ApiException(status=400, reason="bad request"), None],
)
@pytest.mark.parametrize(
    ("quiet", "expected_err"),
    [
        pytest.param(False, "Failed to delete payee 'Employer'", id="loud"),
        pytest.param(True, "", id="quiet"),
    ],
)
@pytest.mark.asyncio
async def test_delete_payees_for_real_marks_failed_payees_not_deleted(
    delete_payee_mock, quiet, expected_err, db_path, capsys
):
    ret = await delete_payees(
        plan_id=None,
        payee_ids=[EMPLOYER_PAYEE_ID, TRANSFER_PAYEE_ID],
        for_real=True,
        db=db_path,
        full_refresh=False,
        should_sync=False,
        token_override="token",
        quiet=quiet,
    )

    _, err = capsys.readouterr()
    assert ret.payees == [
        Payee(id=EMPLOYER_PAYEE_ID, name="Employer", deleted=False),
        Payee(id=TRANSFER_PAYEE_ID, name="Transfer", deleted=True),
    ]
    assert expected_err in err
    assert delete_payee_mock.await_count == 2


@pytest.mark.token_env("")
@pytest.mark.asyncio
async def test_run_requires_token():
    with pytest.raises(ValueError) as excinfo:
        await run(("--payee-ids", "some-payee-id"))

    assert "Must set YNAB access token" in str(excinfo.value)


@patch(
    "manager_for_ynab.delete_payees.delete_payees",
    new_callable=AsyncMock,
    return_value=DeletePayeesResult(
        plan_id="plan-1",
        payees=[Payee(id=EMPLOYER_PAYEE_ID, name="Employer", deleted=True)],
    ),
)
@pytest.mark.asyncio
async def test_run_delegates_parsed_args(delete_payees_mock):

    ret = await run(
        (
            "--plan-id",
            "plan-1",
            "--payee-ids",
            EMPLOYER_PAYEE_ID,
            "--payee-ids",
            TRANSFER_PAYEE_ID,
            "--for-real",
            "--no-sync",
            "--quiet",
        ),
        token_override="override-token",
    )

    assert ret == 0
    delete_payees_mock.assert_awaited_once_with(
        plan_id="plan-1",
        payee_ids=[EMPLOYER_PAYEE_ID, TRANSFER_PAYEE_ID],
        for_real=True,
        db=ANY,
        full_refresh=ANY,
        should_sync=False,
        token_override="override-token",
        quiet=True,
    )


@patch(
    "manager_for_ynab.delete_payees.delete_payees",
    new_callable=AsyncMock,
    side_effect=RuntimeError("No plans found in this YNAB account."),
)
@pytest.mark.asyncio
async def test_run_returns_one_when_resolution_fails(delete_payees_mock, capsys):
    assert await run(()) == 1
    assert "No plans found in this YNAB account." in capsys.readouterr().out


@patch("manager_for_ynab.delete_payees.delete_payees", new_callable=AsyncMock)
@pytest.mark.parametrize(
    ("argv", "payees", "expected_ret", "expected_out"),
    [
        pytest.param(
            (),
            [Payee(id=EMPLOYER_PAYEE_ID, name="Employer")],
            0,
            "Use --for-real to actually delete the payees.\n",
            id="dry-run",
        ),
        pytest.param(
            ("--quiet",),
            [Payee(id=EMPLOYER_PAYEE_ID, name="Employer")],
            0,
            "",
            id="dry-run-quiet",
        ),
        pytest.param((), [], 0, "", id="dry-run-no-payees"),
        pytest.param(
            ("--for-real",),
            [Payee(id=EMPLOYER_PAYEE_ID, name="Employer", deleted=False)],
            1,
            "",
            id="for-real-failed",
        ),
    ],
)
@pytest.mark.asyncio
async def test_run_exit_code_and_hint(
    delete_payees_mock, argv, payees, expected_ret, expected_out, capsys
):
    delete_payees_mock.return_value = DeletePayeesResult(plan_id=PLAN_ID, payees=payees)

    assert await run(argv) == expected_ret
    assert capsys.readouterr().out == expected_out
