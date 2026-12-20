# csvref

[![test](https://github.com/bugshunter666/csvref/actions/workflows/test.yml/badge.svg)](https://github.com/bugshunter666/csvref/actions/workflows/test.yml)

Check that CSV keys exist where they should: referential integrity across files.

If you were searching for it: **check that every order has a real customer in my CSV export**,
or **find orphan rows between two CSV files**.

```
pipx install git+https://github.com/bugshunter666/csvref
```

There is no PyPI package. The repository and its release are the only source; the name is
unclaimed on PyPI, not ours.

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

_Captured from `csvref --rules tests/fixtures/rules.txt` in this repo. The fixtures are
`tests/fixtures/customers.csv`, `orders.csv` and `rules.txt`; exit code is 1._

## Why this exists

The one-liner for this job is `comm` or `join` on `cut -d,` output, and it is wrong on real
exports in three ways that each produce a confident, silent, wrong answer:

1. **Quoted commas and embedded newlines.** `cut -d,` splits `"Smith, John"` into two fields, so
   every column after it shifts and the comparison is between the wrong columns. Real CSV needs a
   parser, not a delimiter split.
2. **Duplicate keys on the parent side.** A duplicated `customers.id` multiplies rows in a join
   and can hide the orphans you were looking for, so the check reports fewer problems than exist.
3. **Empty keys.** An empty `customer_id` matches nothing and is silently dropped by most
   one-liners, so the rows that are most broken are the ones you never see.

`csvref` reports all three, with record numbers you can open the file and find, and a sample of
the offending values.

## Rules file

One rule per line, `child.csv:column -> parent.csv:column`. Comments start with `#`. Paths are
relative to the rules file.

```
# orders must point at a real customer
orders.csv:customer_id -> customers.csv:id
invoices.csv:customer_id -> customers.csv:id
```

That is the whole format. There are no types, no nesting, no expressions, and there will not be:
a rules language that grows is a schema framework, and the reason people do not use one of those
for a single check is that it is too much for one check.

## Use it

```
csvref --rules rules.txt
csvref --rules rules.txt --samples 10
csvref --rules rules.txt --json
```

Exit codes, so it can sit in CI:

| code | meaning |
|---|---|
| 0 | every rule is clean |
| 1 | at least one finding (orphan, duplicate parent key, empty key) |
| 2 | refused: an input could not be read safely, nothing was checked |
| 3 | usage error |

Usage errors exit 3 even though Python's argparse defaults to 2, because 2 already means
"refused". Each code means exactly one thing, and a test per code keeps it that way.

## What it refuses, and why

A wrong answer delivered confidently is worse than a refusal, so it stops and names the file and
row when it sees:

- a ragged row (field count does not match the header)
- a header with an empty column name, or the same column name twice
- a column named in the rules that is not in the header (the error lists the real header)
- a UTF-16 or UTF-32 byte order mark (convert to UTF-8 first)
- mixed CRLF and LF line endings in the first 4 MB of the file
- a file that is not valid UTF-8
- a rules line that is not `child:col -> parent:col`, naming the rules line
- a rules file with no rules

## Limits, honestly

- Keys are compared as exact strings. `001` and `1` are different keys, and that is deliberate:
  guessing which is meant is how a check starts lying.
- The parent file's keys are held in memory (roughly 50 to 100 bytes each). The child file is
  streamed. A 10-million-row parent needs a few hundred MB.
- UTF-8 only. Other encodings are refused rather than guessed.
- The line-ending check samples the first 4 MB, not the whole file.
- One rule at a time; rules do not chain, so a three-level hierarchy needs two rules.
- It checks existence, not correctness: a key that exists in the wrong row is invisible here.

## Development

```
git clone https://github.com/bugshunter666/csvref
cd csvref
python3 -m unittest discover -s tests
```

No dependencies outside the standard library. Written for Python 3.8 or newer; run here on 3.10.

## License

MIT
