# Delete Payees

## What This Does

`manager-for-ynab delete-payees` lists unused payees and can delete them (or any payee you specify by ID) using YNAB's
payee-delete API.

With no args, it outputs the unused payees as a table (ID and name). "Unused" means payees that aren't referenced by any
transaction, subtransaction, scheduled transaction, or scheduled subtransaction, but excludes transfer payees and
balance-adjustment payees. Unapproved imports that are matched to an approved transaction don't count as references,
since YNAB doesn't show them. Alternatively you can select specific payees with `--payee-ids`. If you pass `--for-real`
it will delete the payees instead of just printing.

## Auth

Like other tools you will need a personal access token:

```console
$ export YNAB_PERSONAL_ACCESS_TOKEN="..."
```

## Usage

Preview all unused payees in the plan:

```console
$ manager-for-ynab delete-payees
```

Preview a specific payee:

```console
$ manager-for-ynab delete-payees --payee-ids <payee-id>
```

Delete more than one at once:

```console
$ manager-for-ynab delete-payees --payee-ids <payee-id-1> --payee-ids <payee-id-2>
```

If you have more than one plan, specify which one:

```console
$ manager-for-ynab delete-payees --plan-id <plan-id>
```

Delete for real:

```console
$ manager-for-ynab delete-payees --for-real
```

Suppress output:

```console
$ manager-for-ynab delete-payees --quiet
```

## Library Usage

`delete_payees(...)` returns a `DeletePayeesResult` with the resolved `plan_id` and a list of `Payee` entries (`id`,
`name`, `deleted`). In dry-run mode every payee has `deleted=False`. With `for_real=True`, a payee the API failed to
delete stays `deleted=False` and the rest are still attempted.
