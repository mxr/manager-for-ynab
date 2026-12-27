INSERT INTO payees (
    id
    , plan_id
    , deleted
    , name
    , transfer_account_id
) VALUES (
    'hidden-import-payee'
    , :plan_id
    , 0
    , 'Hidden Import'
    , NULL
)
;

INSERT INTO payees (
    id
    , plan_id
    , deleted
    , name
    , transfer_account_id
) VALUES (
    'unapproved-match-payee'
    , :plan_id
    , 0
    , 'Unapproved Match'
    , NULL
)
;

INSERT INTO transactions (
    id
    , plan_id
    , payee_id
    , approved
    , matched_transaction_id
    , deleted
) VALUES (
    'approved-txn'
    , :plan_id
    , :employer_payee_id
    , 1
    , 'hidden-import-txn'
    , 0
)
;

INSERT INTO transactions (
    id
    , plan_id
    , payee_id
    , approved
    , matched_transaction_id
    , deleted
) VALUES (
    'hidden-import-txn'
    , :plan_id
    , 'hidden-import-payee'
    , 0
    , 'approved-txn'
    , 0
)
;

INSERT INTO transactions (
    id
    , plan_id
    , payee_id
    , approved
    , matched_transaction_id
    , deleted
) VALUES (
    'unapproved-txn'
    , :plan_id
    , :employer_payee_id
    , 0
    , 'unapproved-match-txn'
    , 0
)
;

INSERT INTO transactions (
    id
    , plan_id
    , payee_id
    , approved
    , matched_transaction_id
    , deleted
) VALUES (
    'unapproved-match-txn'
    , :plan_id
    , 'unapproved-match-payee'
    , 0
    , 'unapproved-txn'
    , 0
)
;
