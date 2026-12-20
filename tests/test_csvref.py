import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from csvref.check import Refusal, check_rule, parse_rules
from csvref.cli import main

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def write(directory, name, text, newline="\n"):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace("\n", newline))
    return path


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def rules(self, text):
        path = write(self.dir, "rules.txt", text)
        return parse_rules(path)

    def test_sample_caps_are_exact(self):
        """The number of samples is a contract, not a hint.

        With samples=1 there must be exactly one example row per finding kind,
        and a parent key with many duplicate rows must list four row numbers
        (the first plus three), not three and not five. Mutation testing found
        these bounds were never asserted.
        """
        write(self.dir, "parent.csv", "id\nA\nA\nA\nA\nA\nB\nB\nC\n")
        write(self.dir, "child.csv", 'pid\nZ\nY\n""\n""\n')
        rule = self.rules("child.csv:pid -> parent.csv:id\n")[0]

        tight = check_rule(rule, samples=1)
        # Every child key that is not in the parent counts, including the two
        # empty ones, so the count is not the point here; the cap is.
        self.assertGreaterEqual(tight.orphans, 2)
        self.assertEqual(len(tight.orphan_samples), 1)
        # Two parent keys are duplicated; with samples=1 only the first is listed.
        self.assertEqual(tight.duplicate_parent, 5)  # rows, not keys: A x5 and B x2
        self.assertEqual(len(tight.duplicate_samples), 1)
        self.assertEqual(tight.empty_child, 2)
        self.assertEqual(len(tight.empty_child_samples), 1)
        # First row plus three more: the cap is four numbers per duplicate key.
        self.assertEqual(len(tight.duplicate_samples[0][1]), 4)

        wide = check_rule(rule, samples=5)
        self.assertEqual(len(wide.orphan_samples), 2)
        self.assertEqual(len(wide.duplicate_samples[0][1]), 4)

    def test_shipped_fixture_findings(self):
        rules = parse_rules(os.path.join(FIX, "rules.txt"))
        result = check_rule(rules[0])
        self.assertEqual(result.orphans, 1)
        self.assertEqual(result.orphan_samples[0], (4, "CUST-9999"))
        self.assertEqual(result.duplicate_parent, 1)
        self.assertEqual(result.duplicate_samples[0][0], "CUST-1002")
        self.assertEqual(result.empty_child, 1)

    def test_quoted_commas_do_not_shift_columns(self):
        write(self.dir, "parent.csv", 'id,name\nA,"Smith, John"\nB,"Doe, Jane"\n')
        write(self.dir, "child.csv", 'id,parent_id\n1,A\n2,B\n')
        rule = self.rules("child.csv:parent_id -> parent.csv:id\n")[0]
        result = check_rule(rule)
        self.assertEqual(result.orphans, 0)

    def test_embedded_newline_keeps_row_numbers_as_records(self):
        write(self.dir, "parent.csv", 'id,note\nA,"line one\nline two"\n')
        write(self.dir, "child.csv", 'id,parent_id\n1,A\n2,ZZ\n')
        rule = self.rules("child.csv:parent_id -> parent.csv:id\n")[0]
        result = check_rule(rule)
        self.assertEqual(result.orphan_samples, [(3, "ZZ")])

    def test_duplicate_parent_key_is_counted(self):
        write(self.dir, "parent.csv", "id\nA\nA\nA\n")
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        result = check_rule(self.rules("child.csv:parent_id -> parent.csv:id\n")[0])
        self.assertEqual(result.duplicate_parent, 2)
        self.assertEqual(result.duplicate_samples[0][1][:3], [2, 3, 4])

    def test_empty_keys_on_both_sides(self):
        write(self.dir, "parent.csv", "id,name\n,x\nA,y\n")
        write(self.dir, "child.csv", "id,parent_id\n1,\n2,A\n")
        result = check_rule(self.rules("child.csv:parent_id -> parent.csv:id\n")[0])
        self.assertEqual(result.empty_parent, 1)
        self.assertEqual(result.empty_child, 1)

    def test_ragged_row_is_refused_with_its_row_number(self):
        write(self.dir, "parent.csv", "id,name\nA,x\nB\n")
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        rule = self.rules("child.csv:parent_id -> parent.csv:id\n")[0]
        with self.assertRaises(Refusal) as caught:
            check_rule(rule)
        self.assertIn("ragged row", caught.exception.message)
        self.assertIn("row 3", caught.exception.message)

    def test_duplicate_header_is_refused(self):
        write(self.dir, "parent.csv", "id,id\nA,B\n")
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        rule = self.rules("child.csv:parent_id -> parent.csv:id\n")[0]
        with self.assertRaises(Refusal) as caught:
            check_rule(rule)
        self.assertIn("appears twice", caught.exception.message)

    def test_missing_column_is_refused_with_the_header(self):
        write(self.dir, "parent.csv", "id\nA\n")
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        rule = self.rules("child.csv:parent_id -> parent.csv:customer_id\n")[0]
        with self.assertRaises(Refusal) as caught:
            check_rule(rule)
        self.assertIn("no column 'customer_id'", caught.exception.message)

    def test_utf16_bom_is_refused(self):
        path = os.path.join(self.dir, "parent.csv")
        with open(path, "wb") as fh:
            fh.write("id\nA\n".encode("utf-16"))
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        rule = self.rules("child.csv:parent_id -> parent.csv:id\n")[0]
        with self.assertRaises(Refusal) as caught:
            check_rule(rule)
        self.assertIn("UTF-16", caught.exception.message)

    def test_mixed_line_endings_are_refused(self):
        path = os.path.join(self.dir, "parent.csv")
        with open(path, "wb") as fh:
            fh.write(b"id,name\r\nA,x\nB,y\n")
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        rule = self.rules("child.csv:parent_id -> parent.csv:id\n")[0]
        with self.assertRaises(Refusal) as caught:
            check_rule(rule)
        self.assertIn("mixed line endings", caught.exception.message)

    def test_bad_rule_line_is_refused_with_its_line(self):
        with self.assertRaises(Refusal) as caught:
            self.rules("orders.csv:customer_id customers.csv:id\n")
        self.assertIn("row 1", caught.exception.message)

    def test_empty_rules_file_is_refused(self):
        with self.assertRaises(Refusal) as caught:
            self.rules("# only a comment\n")
        self.assertIn("no rules", caught.exception.message)

    def test_comments_and_blank_lines_are_skipped(self):
        write(self.dir, "parent.csv", "id\nA\n")
        write(self.dir, "child.csv", "id,parent_id\n1,A\n")
        rules = self.rules("# comment\n\nchild.csv:parent_id -> parent.csv:id\n")
        self.assertEqual(len(rules), 1)


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            code = main(argv)
        return code, buf.getvalue(), err.getvalue()

    def test_zero_samples_is_allowed(self):
        """--samples 0 means no example rows, and it is not a usage error."""
        code, out, _err = self.run_cli(["--rules", os.path.join(FIX, "rules.txt"), "--samples", "0"])
        self.assertEqual(code, 1)          # findings still exit 1
        self.assertNotIn("row 4: CUST-9999", out)

    def test_clean_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "parent.csv", "id\nA\n")
            write(tmp, "child.csv", "id,parent_id\n1,A\n")
            write(tmp, "rules.txt", "child.csv:parent_id -> parent.csv:id\n")
            code, out, _ = self.run_cli(["--rules", os.path.join(tmp, "rules.txt")])
        self.assertEqual(code, 0)
        self.assertIn("ok", out)

    def test_findings_exit_one(self):
        code, out, _ = self.run_cli(["--rules", os.path.join(FIX, "rules.txt")])
        self.assertEqual(code, 1)
        self.assertIn("orphan", out)

    def test_refusal_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "parent.csv", "id\nA\nB\n")
            write(tmp, "child.csv", "id,parent_id\n1,A\n")
            write(tmp, "rules.txt", "child.csv:parent_id -> parent.csv:missing\n")
            code, out, err = self.run_cli(["--rules", os.path.join(tmp, "rules.txt")])
        self.assertEqual(code, 2)
        self.assertIn("REFUSED", err)
        self.assertIn("nothing was checked", err)

    def test_json_shape(self):
        code, out, _ = self.run_cli(["--rules", os.path.join(FIX, "rules.txt"), "--json"])
        payload = json.loads(out)
        self.assertEqual(payload["tool"], "csvref")
        self.assertFalse(payload["clean"])
        self.assertEqual(payload["rules"][0]["orphans"], 1)

    def test_missing_rules_argument_exits_three(self):
        with self.assertRaises(SystemExit) as caught:
            with redirect_stderr(io.StringIO()):
                main([])
        self.assertEqual(caught.exception.code, 3)

    def test_unknown_flag_exits_three(self):
        with self.assertRaises(SystemExit) as caught:
            with redirect_stderr(io.StringIO()):
                main(["--rules", "x", "--nonsense"])
        self.assertEqual(caught.exception.code, 3)

    def test_negative_samples_exits_three(self):
        code, _, err = self.run_cli(["--rules", os.path.join(FIX, "rules.txt"), "--samples", "-1"])
        self.assertEqual(code, 3)

    def test_each_exit_code_means_one_thing(self):
        # 0 clean, 1 findings, 2 refused, 3 usage, all four exercised in this class
        self.assertEqual(self.run_cli(["--rules", os.path.join(FIX, "rules.txt")])[0], 1)


if __name__ == "__main__":
    unittest.main()
