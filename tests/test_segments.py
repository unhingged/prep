import json
import unittest

from helpers import EMAIL, EMAIL_PLAN, PrepTestCase

from preplib import segments, store
from preplib.store import PrepError


def text_of(source, seg):
    return source[seg["start"]:seg["end"]]


class CutTests(unittest.TestCase):
    def test_plan_covers_the_whole_text(self):
        segs = segments.cut(EMAIL, EMAIL_PLAN)
        self.assertEqual([s["id"] for s in segs], ["1", "2", "3", "4", "5"])
        self.assertEqual(text_of(EMAIL, segs[0]), "Hi Anna,")
        self.assertTrue(text_of(EMAIL, segs[4]).startswith("Best,\nZoltán"))
        # nothing but whitespace between or around segments
        prev = 0
        for s in segs:
            self.assertEqual(EMAIL[prev:s["start"]].strip(), "")
            prev = s["end"]
        self.assertEqual(EMAIL[prev:].strip(), "")

    def test_anchor_matches_across_different_whitespace(self):
        segs = segments.cut(EMAIL, [{"title": "A", "starts_with": "Hi   Anna,"},
                                    {"title": "B", "starts_with": "Best,   Zoltán"}])
        self.assertTrue(text_of(EMAIL, segs[1]).startswith("Best,"))

    def test_missing_anchor_is_named(self):
        plan = EMAIL_PLAN[:2] + [{"title": "Pricing", "starts_with": "Our Premium plan"}]
        with self.assertRaisesRegex(PrepError, "segment 3 \\(Pricing\\).*not in the text"):
            segments.cut(EMAIL, plan)

    def test_out_of_order_segments_are_rejected(self):
        plan = [EMAIL_PLAN[0], EMAIL_PLAN[3], EMAIL_PLAN[2]]
        with self.assertRaisesRegex(PrepError, "document order"):
            segments.cut(EMAIL, plan)

    def test_text_before_the_first_segment_is_refused(self):
        with self.assertRaisesRegex(PrepError, "would be lost"):
            segments.cut(EMAIL, EMAIL_PLAN[1:])

    def test_plan_entries_need_title_and_anchor(self):
        with self.assertRaises(PrepError):
            segments.cut(EMAIL, [{"title": "x"}])
        with self.assertRaises(PrepError):
            segments.cut(EMAIL, [])


class SentenceTests(unittest.TestCase):
    def spans(self, text):
        return [text[s:e] for s, e in segments.sentences(text)]

    def test_english_abbreviations(self):
        text = "Dr. Smith arrived at 9. He met Mr. Jones, e.g. about the plan. Then they left!"
        self.assertEqual(self.spans(text), ["Dr. Smith arrived at 9.", "He met Mr. Jones, e.g. about the plan.",
                                            "Then they left!"])

    def test_hungarian_abbreviations_and_dates(self):
        text = "Pl. a Kft. is jön. A határidő 2026. november 20. Kérlek, jelezz vissza, stb. Köszi!"
        self.assertEqual(self.spans(text), ["Pl. a Kft. is jön.", "A határidő 2026. november 20.",
                                            "Kérlek, jelezz vissza, stb. Köszi!"])

    def test_line_breaks_and_list_numbers(self):
        text = "1. First item\n2. Second item. With more.\n- bullet"
        # list markers stay outside the spans, so striking a sentence keeps the list intact
        self.assertEqual(self.spans(text), ["First item", "Second item.", "With more.", "bullet"])


class DiffTests(unittest.TestCase):
    def test_diff_rebuilds_both_sides(self):
        a, b = "The quick brown fox jumps.", "The slow brown fox leaps far."
        ops = segments.word_diff(a, b)
        self.assertEqual("".join(t for op, t in ops if op != "ins"), a)
        self.assertEqual("".join(t for op, t in ops if op != "del"), b)
        self.assertIn(["del", "quick"], ops)


class AnswerTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        self.sid = self.new_email_session()

    def sess(self):
        return store.load_session(self.sid), store.load_source(self.sid)

    def answer(self, seg_id, ans):
        sess, src = self.sess()
        res = segments.apply_answer(sess, src, seg_id, ans)
        store.save_session(sess)
        return res

    def test_assemble_keeps_order_and_separators(self):
        self.answer("1", {"action": "keep"})
        self.answer("2", {"action": "drop"})
        self.answer("3", {"action": "keep"})
        self.answer("4", {"action": "keep"})
        self.answer("5", {"action": "drop"})
        sess, src = self.sess()
        out = segments.assemble(sess, src)
        self.assertEqual(out, "Hi Anna,\n\nOur Basic plan is €12 per month. The Pro plan is €29 per month. "
                              "Annual billing saves 20%.\n\nCould you confirm by Friday which plan you prefer? "
                              "Dr. Kovács will set up the account.\n")

    def test_dropping_the_first_segment_takes_its_gap_along(self):
        self.answer("1", {"action": "drop"})
        sess, src = self.sess()
        self.assertTrue(segments.assemble(sess, src).startswith("Thanks for the call"))

    def test_dropping_a_paragraphs_last_sentence_keeps_the_next_paragraph_apart(self):
        text = "One. Two.\n\nThree."
        kids = [segments.new_segment(f"1.{i + 1}", "", "", a, b, status=st)
                for i, ((a, b), st) in enumerate(zip(segments.sentences(text), ("keep", "drop", "keep")))]
        self.assertEqual(segments.join(kids, text), "One.\n\nThree.")

    def test_markdown_blocks_survive_drops(self):
        md = "## Open\n\n- First item.\n- Second item.\n\n## Risks\n\n- Unknown vendor."
        segs = segments.cut(md, [{"title": "a", "starts_with": "Open"}, {"title": "b", "starts_with": "Second item"},
                                 {"title": "c", "starts_with": "Risks"}], markdown=True)
        self.assertEqual(md[segs[1]["start"]:segs[1]["start"] + 2], "- ")  # snapped back over the marker
        segs[1]["status"] = "drop"
        self.assertEqual(segments.join(segs, md), "## Open\n\n- First item.\n\n## Risks\n\n- Unknown vendor.")
        segs[1]["status"], segs[2]["status"] = "keep", "drop"
        self.assertEqual(segments.join(segs, md), "## Open\n\n- First item.\n- Second item.")

    def test_markdown_cuts_follow_blocks(self):
        md = "Intro line.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n\nEnd."
        with self.assertRaisesRegex(PrepError, "middle of a line"):
            segments.cut(md, [{"title": "a", "starts_with": "Intro"}, {"title": "b", "starts_with": "line."}], markdown=True)
        with self.assertRaisesRegex(PrepError, "table in two"):
            segments.cut(md, [{"title": "a", "starts_with": "Intro"}, {"title": "b", "starts_with": "| 3 |"}], markdown=True)
        # table rows are whole sentences and the separator row can't be struck
        spans = [md[a:b] for a, b in segments.sentences(md)]
        self.assertIn("| 1 | 2 |", spans)
        self.assertNotIn("|---|---|", spans)

    def test_struck_sentences_become_children(self):
        res = self.answer("3", {"action": "partial", "drop": [1]})
        self.assertEqual(res["dropped"], ["The Pro plan is €29 per month."])
        sess, src = self.sess()
        seg = sess["segments"][2]
        self.assertEqual(seg["status"], "split")
        self.assertEqual([c["status"] for c in seg["children"]], ["keep", "drop", "keep"])
        self.assertIn("Our Basic plan is €12 per month. Annual billing saves 20%.", segments.assemble(sess, src))

    def test_striking_everything_or_nothing(self):
        self.assertEqual(self.answer("3", {"action": "partial", "drop": [0, 1, 2]})["action"], "partial")
        self.assertEqual(self.sess()[0]["segments"][2]["status"], "drop")
        self.assertEqual(self.answer("4", {"action": "partial", "drop": []})["action"], "partial")
        self.assertEqual(self.sess()[0]["segments"][3]["status"], "keep")

    def test_recursive_split_and_nested_assembly(self):
        res = self.answer("4", {"action": "split"})
        self.assertIn("Could you confirm", res["text"])
        sess, src = self.sess()
        self.assertEqual(segments.find(sess, src, "4")[0]["status"], "split-requested")
        segments.set_children(sess, src, "4", [{"title": "Ask", "starts_with": "Could you confirm"},
                                                {"title": "Setup", "starts_with": "Dr. Kovács"}])
        store.save_session(sess)
        sess, src = self.sess()
        seg, text, path, kind = segments.next_target(sess, src)
        self.assertEqual((seg["id"], kind), ("1", "ask"))
        for sid in ("1", "2", "3"):
            self.answer(sid, {"action": "keep"})
        sess, src = self.sess()
        seg, text, path, kind = segments.next_target(sess, src)
        self.assertEqual(seg["id"], "4.1")
        q = segments.question(sess, src, seg, text, path, kind)
        self.assertEqual(q["sub"], {"index": 1, "total": 2})
        self.assertEqual(q["path"], [{"id": "4", "title": "Request"}])
        self.answer("4.1", {"action": "keep"})
        self.answer("4.2", {"action": "drop"})
        self.answer("5", {"action": "keep"})
        sess, src = self.sess()
        out = segments.assemble(sess, src)
        self.assertIn("which plan you prefer?\n\nBest,", out)
        self.assertNotIn("Kovács", out)
        self.assertIsNone(segments.next_target(sess, src))

    def test_modify_with_selections_then_review(self):
        sess, src = self.sess()
        text = text_of(src, sess["segments"][2])
        s = text.index("€29")
        res = self.answer("3", {"action": "modify", "edits": [
            {"start": s, "end": s + 3, "text": "€29", "instruction": "make it €25"}]})
        self.assertEqual(res["request"]["edits"][0]["text"], "€29")
        sess, src = self.sess()
        new = text.replace("€29", "€25")
        res = segments.propose(sess, src, "3", new + "\n")
        self.assertEqual(res["warnings"], [])
        store.save_session(sess)
        sess, src = self.sess()
        seg, text2, path, kind = segments.next_target(sess, src)
        self.assertEqual((seg["id"], kind), ("1", "ask"))
        q = segments.question(sess, src, sess["segments"][2], text, (), "review")
        self.assertIn(["ins", "25"], q["diff"])
        self.answer("3", {"action": "accept"})
        sess, src = self.sess()
        self.assertIn("€25 per month", segments.assemble(sess, src))
        self.assertIn("## Modified", segments.changes_md(sess, src))

    def test_propose_warns_when_text_outside_selections_changed(self):
        sess, src = self.sess()
        text = text_of(src, sess["segments"][2])
        self.answer("3", {"action": "modify", "edits": [{"start": 0, "end": 4, "instruction": "say Your"}]})
        sess, src = self.sess()
        res = segments.propose(sess, src, "3", "Your Basic plan is €12 per month. Pro costs more. Annual billing saves 20%.")
        self.assertEqual(len(res["warnings"]), 1)
        self.assertIn("outside the selected parts", res["warnings"][0])
        res = segments.propose(sess, src, "3", "Your" + text[4:])
        self.assertEqual(res["warnings"], [])

    def test_modify_again_works_on_the_proposal(self):
        self.answer("2", {"action": "modify", "instruction": "shorter"})
        sess, src = self.sess()
        segments.propose(sess, src, "2", "Thanks for the call.")
        store.save_session(sess)
        res = self.answer("2", {"action": "modify", "edits": [{"start": 0, "end": 6, "instruction": "say Thank you"}]})
        self.assertEqual(res["request"]["on"], "proposal")
        self.assertEqual(res["request"]["edits"][0]["text"], "Thanks")

    def test_bad_answers(self):
        with self.assertRaisesRegex(PrepError, "not an answer"):
            self.answer("1", {"action": "accept"})
        with self.assertRaisesRegex(PrepError, "say how"):
            self.answer("1", {"action": "modify"})
        with self.assertRaisesRegex(PrepError, "overlap"):
            self.answer("3", {"action": "modify", "edits": [{"start": 0, "end": 10, "instruction": "a"},
                                                            {"start": 5, "end": 12, "instruction": "b"}]})
        with self.assertRaisesRegex(PrepError, "no longer matches"):
            self.answer("3", {"action": "modify", "edits": [{"start": 0, "end": 3, "text": "xyz", "instruction": "a"}]})
        self.answer("1", {"action": "keep"})
        with self.assertRaisesRegex(PrepError, "nothing to answer"):
            self.answer("1", {"action": "drop"})

    def test_back_reopens_the_previous_answer(self):
        self.answer("1", {"action": "keep"})
        self.answer("2", {"action": "partial", "drop": [0]})
        sess, src = self.sess()
        q = segments.question(sess, src, *segments.next_target(sess, src))
        self.assertTrue(q["can_go_back"])
        res = self.answer("3", {"action": "back"})
        self.assertEqual(res["reset"], "2")  # the sentence children don't count, their parent does
        sess, src = self.sess()
        self.assertEqual(sess["segments"][1]["status"], "pending")
        self.assertEqual(sess["segments"][1]["children"], [])


class CliTests(PrepTestCase):
    def test_end_to_end_with_decide_and_assemble(self):
        src_file = self.tmp / "offer.txt"
        src_file.write_text(EMAIL, encoding="utf-8")
        code, res = self.cli("new", "--segments", "--file", str(src_file))
        self.assertEqual(code, 0)
        sid = res["session"]
        self.assertEqual(res["title"], "offer")
        code, res = self.cli("segment", "--session", sid, stdin=json.dumps(EMAIL_PLAN))
        self.assertEqual([s["id"] for s in res["segments"]], ["1", "2", "3", "4", "5"])
        code, res = self.cli("next", "--session", sid)
        self.assertEqual((res["status"], res["seg"]), ("ask", "1"))
        for seg, action in (("1", "keep"), ("2", "drop"), ("3", "keep"), ("4", "keep")):
            self.assertEqual(self.cli("decide", "--session", sid, "--seg", seg, "--action", action)[0], 0)
        self.cli("decide", "--session", sid, "--seg", "5", "--action", "modify", "--instruction", "drop the phone")
        code, res = self.cli("next", "--session", sid)
        self.assertEqual(res["status"], "needs-proposal")
        self.cli("propose", "--session", sid, "--seg", "5", stdin="Best,\nZoltán\n")
        self.cli("decide", "--session", sid, "--seg", "5", "--action", "accept")
        self.assertEqual(self.cli("next", "--session", sid)[1]["status"], "done")
        code, res = self.cli("assemble", "--session", sid)
        self.assertEqual(code, 0, res)
        self.assertEqual(res["files"], [str((self.tmp / "offer.prepped.txt").resolve())])
        self.assertTrue(res["text"].endswith("account.\n\nBest,\nZoltán\n"))
        self.assertNotIn("Thanks for the call", res["text"])
        self.assertEqual((self.tmp / "offer.txt").read_text(encoding="utf-8"), EMAIL)
        self.assertEqual(store.load_session(sid)["state"], "done")
        # assembling again reuses the same copy instead of making offer.prepped-2.txt
        self.assertEqual(self.cli("assemble", "--session", sid)[1]["files"], res["files"])

    def test_segment_refuses_to_throw_away_decisions(self):
        sid = self.new_email_session()
        self.cli("decide", "--session", sid, "--seg", "1", "--action", "keep")
        code, _ = self.cli("segment", "--session", sid, stdin=json.dumps(EMAIL_PLAN))
        self.assertEqual(code, 2)
        code, _ = self.cli("segment", "--session", sid, "--force", stdin=json.dumps(EMAIL_PLAN))
        self.assertEqual(code, 0)

    def test_config_validation(self):
        self.assertEqual(self.cli("config", "set", "browser", "safari")[1]["browser"], "safari")
        self.assertEqual(self.cli("config", "set", "browser", "netscape")[0], 2)
        self.assertEqual(self.cli("config", "set", "after_answer", "message")[1]["after_answer"], "message")
        self.assertEqual(self.cli("config", "set", "timeout", "900")[1]["timeout"], 900)
        self.assertEqual(self.cli("config", "set", "timeout", "none")[1]["timeout"], "none")
        self.assertEqual(self.cli("config", "set", "timeout", "5")[0], 2)
        self.assertEqual(self.cli("config", "set", "timeout", "soon")[0], 2)

    def test_the_old_default_wait_becomes_no_limit(self):
        store.write_json(store.config_path(), {"version": 1, "browser": "auto", "after_answer": "close", "timeout": 540})
        self.assertEqual(store.load_config()["timeout"], "none")  # 540 was only there for Bash's 600 s ceiling
        self.assertIsNone(store.wait_limit(store.load_config()["timeout"]))
        store.write_json(store.config_path(), {"version": 1, "timeout": 300})
        self.assertEqual(store.wait_limit(store.load_config()["timeout"]), 300.0)  # one the user chose stays

    def test_status_and_forget(self):
        sid = self.new_email_session()
        code, line = self.cli("status", "--compact")
        self.assertIn("0/5 decided", line)
        self.assertEqual(self.cli("forget", "--session", sid)[0], 2)  # needs --yes
        self.assertEqual(self.cli("forget", "--session", sid, "--yes")[1], {"forgot": sid})
        self.assertEqual(store.list_sessions(), [])


if __name__ == "__main__":
    unittest.main()
