# csvref

Checks that CSV keys exist where they should, so orphan rows between two exports show up before anyone joins them.

```
pipx install csvref
```

- Takes a small rules file naming the file, the column and the file it must exist in.
- Reports the orphan rows with their row numbers and the values that are missing.
- No database, no schema; it reads the CSVs you already have.

## Example

```
$ csvref --rules tests/fixtures/rules.txt
csvref 0.2.0
  rules: tests/fixtures/rules.txt (1)

orders.csv (5 rows) -> customers.csv (4 rows)
  rule orders.csv:customer_id -> customers.csv:id (rules line 2)
  ! 1 orphan row(s): customer_id values not in customers.csv:id
      row 4: CUST-9999
  ! customers.csv:id has 1 duplicate key row(s)
      CUST-1002 at rows 3, 4
  ! 1 empty customer_id value(s) in orders.csv
      row 5

SUMMARY
  1 rule(s): 0 clean, 1 with findings
  totals: 1 orphan(s), 1 duplicate parent key row(s), 1 empty key(s)
```

MIT. Source and issues: https://github.com/bugshunter666/csvref
