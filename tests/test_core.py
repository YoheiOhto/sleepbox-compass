import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pokesleep_box.core import (absolute_role_scores, build_team_plans, canonical_uid, connect,
                                decide, import_individuals, load_dashboard, load_team_plan_members,
                                team_plan_members)
from pokesleep_box.render import render_site
from pokesleep_box.localization import names, normalize_individual, to_english, to_japanese
from pokesleep_box.ingest import audit, ingest_path, render_review
from pokesleep_box.analytics import analyze, individual_label
from pokesleep_box.ocr import enrich_with_species_data, merge_frames
from pokesleep_box.server import build_simulation_payload
from pokesleep_box.engine import individual_to_engine


ROOT = Path(__file__).parents[1]


def energy(e50, e60=None, island="シアンの砂浜"):
    """Fake engine `energyScores` with solo expected energy at Lv50/Lv60 on one island."""
    return {island: {"50": {"expected": e50}, "60": {"expected": e60 if e60 is not None else e50}}}


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.tmp.name) / "box.sqlite")
        self.items = json.loads((ROOT / "data/example_individuals.json").read_text())["individuals"]

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_uid_ignores_level_and_box_position(self):
        a = dict(self.items[0])
        b = dict(a, level=80, box_index=99)
        self.assertEqual(canonical_uid(a), canonical_uid(b))

    def test_custom_team_payload_requires_five_unique_box_members(self):
        items = [dict(self.items[i % len(self.items)], display_name=f"member-{i}",
                      box_index=i + 1, sp=1000 + i)
                 for i in range(5)]
        import_individuals(self.db, items)
        uids = [row["uid"] for row in self.db.execute("SELECT uid FROM individual ORDER BY box_index")]
        payload = build_simulation_payload(
            self.db, {"uids": uids, "island": "シアンの砂浜", "mode": "60"})
        self.assertEqual(payload["mode"], "custom-team")
        self.assertEqual(payload["teamMode"], "60")
        self.assertEqual(len(payload["instances"]), 5)
        with self.assertRaisesRegex(ValueError, "異なる5匹"):
            build_simulation_payload(
                self.db, {"uids": [uids[0]] * 5, "island": "シアンの砂浜"})

    def test_engine_normalizes_legacy_soft_potato_name(self):
        row = {"species": "BULBASAUR", "level": 50, "nature": "Mild",
               "ingredients_json": '[["Soft Potato",6]]', "subskills_json": "[]",
               "main_skill": "Ingredient Magnet S", "skill_level": 1}
        self.assertEqual(individual_to_engine(row)["ingredients"], [["Potato", 6]])

    def test_dominated_sample_is_send(self):
        self.assertEqual(import_individuals(self.db, self.items), 3)
        result = decide(self.db, keep_top_n=2, compare="all", low_score_threshold=0)
        self.assertEqual(result, {"keep": 2, "send": 1, "protected": 0})
        sent = self.db.execute("SELECT reason FROM decision WHERE verdict='send'").fetchone()
        self.assertIn("全ロール", sent["reason"])

    def test_decision_preserves_a_specialist_not_dominated_on_every_axis(self):
        items = []
        for index, (nature, berry, ingredient, skill) in enumerate(
                (("Mild", 1200, 100, 100),
                 ("Calm", 100, 1000, 100),
                 ("Sassy", 100, 100, 600)), 1):
            item = dict(self.items[0], display_name=f"peak-{index}", box_index=index,
                        nature=nature, sp=500 + index)
            item["scores"] = {
                str(anchor): {"berry": berry, "ingredient": ingredient, "skill": skill}
                for anchor in (50, 60, 70, 80)
            }
            items.append(item)
        import_individuals(self.db, items)

        result = decide(self.db, keep_top_n=2, compare="all", low_score_threshold=0)

        self.assertEqual(result, {"keep": 3, "send": 0, "protected": 0})

    def test_best_role_comparison_sends_the_weaker_berry_specialist(self):
        # Two berry specialists: the second is a little better at berries but
        # much worse at skills. "all" keeps both; "best" (the default) sends the
        # first, which is beaten on its own best role.
        items = []
        for index, (berry, skill) in enumerate(((1000, 600), (1100, 100)), 1):
            item = dict(self.items[0], display_name=f"berry-{index}", box_index=index,
                        nature=("Mild", "Calm")[index - 1], sp=500 + index)
            item["scores"] = {str(a): {"berry": berry, "ingredient": 50, "skill": skill}
                              for a in (50, 60, 70, 80)}
            # The second also has more solo energy, so it beats the first on both.
            item["energy_scores"] = energy(20000 + 1000 * index)
            items.append(item)
        import_individuals(self.db, items)
        self.assertEqual(decide(self.db, compare="all", low_score_threshold=0)["send"], 0)
        self.assertEqual(decide(self.db, low_score_threshold=0),
                         {"keep": 1, "send": 1, "protected": 0})
        sent = self.db.execute("SELECT i.display_name,d.reason FROM decision d JOIN individual i "
                               "ON i.uid=d.uid WHERE d.verdict='send'").fetchone()
        self.assertEqual(sent["display_name"], "berry-1")
        self.assertIn("得意なきのみ", sent["reason"])

    def test_decision_sends_only_when_two_candidates_dominate_every_axis(self):
        items = []
        for index, score in enumerate((300, 200, 100), 1):
            item = dict(self.items[0], display_name=f"all-round-{index}", box_index=index,
                        nature=("Mild", "Calm", "Sassy")[index - 1], sp=700 + index)
            item["scores"] = {
                str(anchor): {role: score for role in ("berry", "ingredient", "skill")}
                for anchor in (50, 60)
            }
            item["energy_scores"] = energy(score * 100)
            items.append(item)
        import_individuals(self.db, items)

        result = decide(self.db, keep_top_n=2, compare="all", low_score_threshold=0)

        self.assertEqual(result, {"keep": 2, "send": 1, "protected": 0})
        sent = self.db.execute(
            "SELECT i.display_name,d.reason FROM decision d JOIN individual i ON i.uid=d.uid "
            "WHERE d.verdict='send'"
        ).fetchone()
        self.assertEqual(sent["display_name"], "all-round-3")
        self.assertIn("全ロール", sent["reason"])

    def test_unverified_is_never_sent(self):
        item = dict(self.items[0], verified=False)
        import_individuals(self.db, [item])
        self.assertEqual(decide(self.db)["protected"], 1)

    def test_archived_individual_is_hidden_and_not_decided(self):
        import_individuals(self.db, [self.items[0]])
        self.db.execute("UPDATE individual SET archived=1")
        self.db.commit()

        self.assertEqual(decide(self.db), {"keep": 0, "send": 0, "protected": 0})
        self.assertEqual(load_dashboard(self.db), [])

    def test_lone_species_is_kept_when_the_score_threshold_is_off(self):
        import_individuals(self.db, [self.items[0]])

        result = decide(self.db, low_score_threshold=0)

        self.assertEqual(result, {"keep": 1, "send": 0, "protected": 0})
        decision = self.db.execute("SELECT verdict,reason FROM decision").fetchone()
        self.assertEqual(decision["verdict"], "keep")
        self.assertIn("上回られていません", decision["reason"])

    def test_default_sends_low_scores_and_individuals_beaten_on_their_best_role(self):
        from pokesleep_box.core import decide_options
        # Example scores are far below the 0-100 references; with low solo
        # energy too, the default threshold sends it. Sample B has no
        # team-support skill or subskill.
        import_individuals(self.db, [dict(self.items[1], energy_scores=energy(3000))])
        self.assertEqual(decide(self.db), {"keep": 0, "send": 1, "protected": 0})
        self.assertIn("点数とエナジーの両方が基準の50点に届きません",
                      self.db.execute("SELECT reason FROM decision").fetchone()["reason"])
        self.assertEqual(decide_options({"sendBelowScore": 0, "compareRoles": "all",
                                         "keepTopNPerSpecies": 2, "island": "x"}),
                         {"keep_top_n": 2, "low_score_threshold": 0.0, "compare": "all"})
        with self.assertRaises(ValueError):
            decide_options({"compareRoles": "worst"})

    def test_rescan_preserves_verification_only_when_core_is_unchanged(self):
        original = dict(self.items[0], verified=True, sp=513)
        import_individuals(self.db, [original])
        import_individuals(self.db, [dict(original, verified=False)])
        row = self.db.execute("SELECT uid,verified FROM individual").fetchone()
        self.assertEqual(row["verified"], 1)
        uid = row["uid"]

        corrected = dict(original, nature="Calm", verified=False)
        import_individuals(self.db, [corrected])
        rows = self.db.execute("SELECT uid,verified,nature FROM individual").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["uid"], rows[0]["verified"], rows[0]["nature"]),
                         (uid, 0, "Calm"))

    def test_manual_review_confirmation_never_returns_to_review(self):
        original = dict(self.items[0], verified=False, review_confirmed=True)
        import_individuals(self.db, [original])
        import_individuals(self.db, [dict(original, verified=False, review_confirmed=False,
                                           nature="Calm")])
        row = self.db.execute("SELECT verified,review_confirmed,nature FROM individual").fetchone()
        self.assertEqual((row["verified"], row["review_confirmed"], row["nature"]), (1, 1, "Calm"))

    def test_partial_rescan_never_erases_reviewed_fields(self):
        original = dict(self.items[0], sp=513, verified=True)
        import_individuals(self.db, [original])
        partial = dict(original, ingredients=original["ingredients"][:1], verified=False,
                       ocr_missing=["ingredients"])
        import_individuals(self.db, [partial])
        row = self.db.execute("SELECT ingredients_json,verified FROM individual").fetchone()
        self.assertEqual(json.loads(row["ingredients_json"]), original["ingredients"])
        self.assertEqual(row["verified"], 1)

    def test_render_escapes_display_name(self):
        item = dict(self.items[0], display_name="<script>alert(1)</script>")
        import_individuals(self.db, [item])
        decide(self.db)
        out = Path(self.tmp.name) / "site"
        render_site(load_dashboard(self.db), out)
        page = (out / "index.html").read_text()
        self.assertNotIn("</script>\"", page)

    def test_box_page_links_grid_to_individual_details(self):
        import_individuals(self.db, self.items)
        out = Path(self.tmp.name) / "box-site"
        render_site(load_dashboard(self.db), out)
        page = (out / "index.html").read_text()
        self.assertIn("現在のボックス", page)
        self.assertIn("openPokemonDetail", page)
        self.assertIn("サブスキル", page)
        self.assertIn("取込#", page)
        self.assertIn("食材ゲットS", page)
        self.assertIn("きのみ・食材・スキルのうち最も高い個体評価", page)
        self.assertIn("box-avatar score", page)
        self.assertIn("基礎エナジー×個数×生産回数", page)
        self.assertIn("つやつやアボカド", page)
        self.assertIn("性格補正", page)
        self.assertIn("食材おてつだい確率", page)
        self.assertIn("nature-up", page)
        self.assertIn("nature-down", page)
        self.assertIn("detail-row.locked", page)
        self.assertIn("未解放", page)
        self.assertEqual(page.count('id="pokemon-dialog"'), 1)
        self.assertIn("育成優先 ${cards.length}匹", page)
        self.assertIn("未確認個体も暫定順位として表示", page)
        self.assertIn("tab==='keep'?(TRAINING.entries.length?!!TRAINING_BY_UID[x.uid]:(x.absolute_score??0)>85)", page)
        self.assertIn("暫定 ${x.absolute_score??0} / 100", page)
        self.assertIn("育成停止：現状Lv", page)
        self.assertIn("data-pokemon-uid", page)
        self.assertIn("任意の5匹をシミュレーション", page)
        self.assertIn('id="custom-tab"', page)
        self.assertIn("自由編成", page)
        nav = page.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(nav.count("<button"), 10)
        self.assertIn("targetIslands", page)
        self.assertNotIn('data-tab="pokemon"', page)
        self.assertIn("box-search", page)
        self.assertIn("データ・計算状態", page)
        self.assertIn("team-goal", page)
        self.assertIn("総合Tier表", page)
        self.assertIn("このアプリでの評価方法", page)
        self.assertIn("「理想個体」の定義", page)
        self.assertIn("外部での評価", page)
        self.assertIn("きのみで優れる点", page)
        self.assertIn("食材で優れる点", page)
        self.assertIn("スキルで優れる点", page)
        self.assertIn("たねの使い道", page)
        self.assertIn("サブスキルのたねは解放済み候補が複数あるとランダム", page)
        self.assertIn("SUBSKILL_UPGRADES", page)
        self.assertIn("review-mark", page)
        self.assertIn("評価と編成を再計算", page)
        self.assertIn("/api/recalculate", page)
        self.assertIn("確認済みにする", page)
        self.assertIn("/api/confirm-review", page)

    def test_individual_label_is_traceable_across_views(self):
        item = dict(self.items[0], display_name="相棒", box_index=20, level=61, sp=4234)
        self.assertEqual(individual_label(item), "相棒 · 取込#20 · Lv61 · SP 4234")

    def test_absolute_score_uses_fixed_reference(self):
        references = {level: {role: 1000 for role in ("berry", "ingredient", "skill")}
                      for level in (50, 60)}
        evaluations = {50: {"berry": 500, "ingredient": 300, "skill": 500},
                       60: {"berry": 400, "ingredient": 800, "skill": 500}}
        # Each role takes its better level (ingredient types peak at Lv60).
        self.assertEqual(absolute_role_scores(evaluations, references),
                         {"berry": 50.0, "ingredient": 80.0, "skill": 50.0})

    def test_missing_anchor_has_no_absolute_score(self):
        evaluations = {60: {"berry": 250}}
        self.assertEqual(absolute_role_scores(evaluations)["berry"], 0.0)

    def test_team_optimizer_selects_highest_unique_members(self):
        items = [
            {"uid": str(n), "species": "P", "display_name": str(n), "verified": 1,
             "pokemon_type": "grass", "island_scores": {"lapis": {"current": n}}}
            for n in range(1, 8)
        ]
        plan = build_team_plans(items)[0]
        self.assertEqual(plan["total_score"], 25)
        self.assertEqual([m["name"] for m in plan["members"]], ["7", "6", "5", "4", "3"])

    def test_all_localized_tables_are_reversible(self):
        for category, table in names().items():
            if category == "metadata":
                continue
            self.assertEqual(len(table), len(set(table.values())), category)
            for english, japanese in table.items():
                self.assertEqual(to_english(category, japanese), english)
                self.assertEqual(to_japanese(category, english), japanese)
        packaged = ROOT / "src/pokesleep_box/names_ja.json"
        published = ROOT / "data/names_ja.yaml"
        self.assertEqual(packaged.read_bytes(), published.read_bytes())

    def test_japanese_individual_is_normalized_on_import(self):
        item = {
            "species": "フシギダネ", "nature": "おっとり", "berry": "ドリ",
            "ingredients": [["あまいミツ", 2], ["あまいミツ", 5], ["ほっこりポテト", 6]],
            "subskills": [["きのみの数S", 10]], "main_skill": "食材ゲットS",
            "skill_level": 1, "confidence": 1, "verified": False,
        }
        import_individuals(self.db, [item])
        row = self.db.execute("SELECT * FROM individual").fetchone()
        self.assertEqual((row["species"], row["nature"], row["berry"]),
                         ("BULBASAUR", "Mild", "DURIN"))

    def test_sidecar_ingest_and_private_review(self):
        source = Path(self.tmp.name) / "capture.png"
        source.write_bytes(b"not a real image; extraction does not decode still images")
        item = dict(self.items[0], species="フシギダネ", nature="おっとり")
        Path(str(source) + ".json").write_text(json.dumps(item, ensure_ascii=False))
        rows = ingest_path(source, Path(self.tmp.name) / "frames")
        self.assertEqual(rows[0]["species"], "BULBASAUR")
        report = Path(self.tmp.name) / "audit.md"
        review = Path(self.tmp.name) / "review.html"
        self.assertEqual(audit(rows, report)["total"], 1)
        render_review(rows, review)
        self.assertIn("取り込みレビュー", review.read_text())

    def test_screenshots_of_one_individual_are_stored_once(self):
        inbox = Path(self.tmp.name) / "inbox"
        inbox.mkdir()
        (inbox / "one.jpg").write_bytes(b"first capture")
        (inbox / "two.jpg").write_bytes(b"second capture")
        item = dict(self.items[0])
        with patch("pokesleep_box.ocr.scan", side_effect=lambda *args, **kwargs: [dict(item)]):
            rows = ingest_path(inbox, Path(self.tmp.name) / "frames", vision=True)
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["uid"], rows[1]["uid"])
        import_individuals(self.db, rows)
        # Same build, level, SP and nickname: two screenshots of one individual.
        self.assertEqual(self.db.execute("SELECT count(*) FROM individual").fetchone()[0], 1)
        self.assertEqual(rows[1]["stored_uid"], rows[0]["stored_uid"])
        self.assertTrue(rows[1]["duplicate_capture"])

    def test_japanese_vision_observations_are_parsed(self):
        lines = ["フシギダネ", "Lv.15 SP 513", "きのみ ドリ", "あまいミツ x2",
                 "あまいミツ x5 Lv.30", "ほっこりポテト x6 Lv.60",
                 "食材ゲットS Lv.1", "Lv.10 げんき回復ボーナス",
                 "Lv.25 きのみの数S", "Lv.50 食材確率アップM",
                 "Lv.70 おてつだいスピードS", "Lv.80 リサーチEXPボーナス", "おっとり"]
        frame = {"frame": 0, "seconds": 0,
                 "observations": [{"text": text, "confidence": .9} for text in lines]}
        row = merge_frames([frame])[0]
        self.assertEqual((row["species"], row["nature"], row["berry"]),
                         ("BULBASAUR", "Mild", "DURIN"))
        self.assertEqual(row["ingredients"], [["Honey", 2], ["Honey", 5], ["Potato", 6]])
        self.assertEqual([x[1] for x in row["subskills"]], [10, 25, 50, 70, 80])
        self.assertEqual((row["level"], row["sp"], row["main_skill"]),
                         (15, 513, "Ingredient Magnet S"))

    def test_level_is_parsed_when_header_ocr_is_split_across_lines(self):
        frame = {"frame": 0, "seconds": 0, "observations": [
            {"text": "SP 503", "confidence": 1},
            {"text": "Lv. 15", "confidence": 1},
            {"text": "ポッチャマ", "confidence": 1},
            {"text": "しんちょう", "confidence": 1},
        ]}
        self.assertEqual(merge_frames([frame])[0]["level"], 15)

    def test_species_metadata_fills_berry_and_constrains_ingredients(self):
        row = {"species": "BULBASAUR", "ingredients": [], "ingredient_amounts": [2, 4, 6],
               "ocr_missing": ["ingredients"]}
        metadata = {"BULBASAUR": {"berry": "DURIN", "main_skill": "Ingredient Magnet S", "ingredients": [
            {"level": 1, "choices": [["Honey", 2]]},
            {"level": 30, "choices": [["Honey", 5], ["Tomato", 4]]},
            {"level": 60, "choices": [["Honey", 7], ["Potato", 6]]},
        ]}}
        result = enrich_with_species_data([row], pokemon_data=metadata)[0]
        self.assertEqual(result["berry"], "DURIN")
        self.assertEqual(result["main_skill"], "Ingredient Magnet S")
        self.assertEqual(result["ingredients"], [["Honey", 2], ["Tomato", 4], ["Potato", 6]])
        self.assertEqual(result["ingredient_options"][1]["choices"][1][2], "あんみんトマト")
        self.assertNotIn("ingredients", result["ocr_missing"])

    def test_unread_main_skill_is_filled_from_species_metadata(self):
        from pokesleep_box.ocr import finalize_candidate
        read = {"species": "BULBASAUR", "nature": "Brave", "level": 10, "sp": 400,
                "ingredients": [["Honey", 2]], "subskills": [["Helping Speed S", 10]]}
        candidate = finalize_candidate(dict(read), 1)
        # finalize keeps the item importable with a placeholder, still flagged.
        self.assertEqual(candidate["main_skill"], "Metronome")
        self.assertIn("main_skill", candidate["ocr_missing"])
        metadata = {"BULBASAUR": {"berry": "DURIN", "main_skill": "Moonlight (Ingredient Magnet S)",
                                  "ingredients": [{"level": 1, "choices": [["Honey", 2]]}]}}
        result = enrich_with_species_data([candidate], pokemon_data=metadata)[0]
        self.assertEqual(result["main_skill"], "Ingredient Magnet S")
        self.assertNotIn("main_skill", result["ocr_missing"])
        # A main skill the OCR did read is kept.
        read_skill = finalize_candidate(dict(read, main_skill="Charge Strength S"), 1)
        result = enrich_with_species_data([read_skill], pokemon_data=metadata)[0]
        self.assertEqual(result["main_skill"], "Charge Strength S")
        self.assertNotIn("main_skill", result["ocr_missing"])

    def test_unread_main_skill_without_metadata_stays_flagged(self):
        from pokesleep_box.ocr import finalize_candidate
        candidate = finalize_candidate({"species": "BULBASAUR", "nature": "Brave",
                                        "ingredients": [["Honey", 2]],
                                        "subskills": [["Helping Speed S", 10]]}, 1)
        # Metadata for other species only, and the source without main skills.
        for metadata in ({"PIKACHU": {"berry": "GREPA", "main_skill": "Charge Strength S"}},
                         {"BULBASAUR": {"berry": "DURIN"}}):
            result = enrich_with_species_data([dict(candidate)], pokemon_data=metadata)[0]
            self.assertEqual(result["main_skill"], "Metronome")
            self.assertIn("main_skill", result["ocr_missing"])
        # The placeholder still imports (main_skill is NOT NULL in the DB).
        self.assertEqual(import_individuals(self.db, [result]), 1)

    def test_review_page_and_site_show_japanese_main_skill_names(self):
        item = normalize_individual({"uid": "x", "species": "PIKACHU", "nature": "Brave",
                                     "main_skill": "Berry Zone", "skill_level": 1,
                                     "ingredients": [], "subskills": []})
        review = Path(self.tmp.name) / "review.html"
        render_review([item], review)
        page = review.read_text(encoding="utf-8")
        self.assertIn('"Berry Zone": "きのみゾーン"', page)
        self.assertIn("MAINSKILLS[x.main_skill]", page)
        self.assertIn("human_edited", page)
        import_individuals(self.db, [item])
        render_site(load_dashboard(self.db), Path(self.tmp.name) / "site")
        site = (Path(self.tmp.name) / "site/index.html").read_text(encoding="utf-8")
        self.assertIn('"Cooking Advance S": "料理アドバンスS"', site)

    def test_video_frames_split_same_species_when_sp_changes(self):
        def frame(sp):
            return {"frame": sp, "observations": [
                {"text": "ゼニガメ", "confidence": .9},
                {"text": f"SP {sp}", "confidence": .9},
            ]}
        rows = merge_frames([frame(540), frame(540), frame(511), frame(511)])
        self.assertEqual([x["sp"] for x in rows], [540, 511])

    def test_scrolled_ingredient_level_never_overwrites_current_level(self):
        frames = [
            {"frame": 1, "observations": [
                {"text": "SP 511", "confidence": .9},
                {"text": "Lv.11 ゼニガメ", "confidence": .9},
            ]},
            {"frame": 2, "observations": [
                {"text": "ゼニガメ", "confidence": .9},
                {"text": "Lv.30", "confidence": .9},
                {"text": "Lv.60", "confidence": .9},
            ]},
        ]
        self.assertEqual(merge_frames(frames)[0]["level"], 11)

    def test_hidden_main_skill_level_never_resets_detected_level(self):
        frames = [
            {"frame": 1, "observations": [
                {"text": "SP 508", "confidence": .9},
                {"text": "Lv.12 ヒトカゲ", "confidence": .9},
                {"text": "食材ゲットS Lv.3", "confidence": .9},
            ]},
            {"frame": 2, "observations": [
                {"text": "SP 508", "confidence": .9},
                {"text": "Lv.12 ヒトカゲ", "confidence": .9},
                {"text": "詳細ステータス", "confidence": .9},
            ]},
        ]
        self.assertEqual(merge_frames(frames)[0]["skill_level"], 3)

    def test_percentage_never_becomes_sp_during_transition(self):
        frame = {"frame": 1, "observations": [
            {"text": "イワーク", "confidence": .9},
            {"text": "SP 100%", "confidence": .9},
            {"text": "Lv.30", "confidence": .9},
        ]}
        row = merge_frames([frame])[0]
        self.assertIsNone(row.get("sp"))
        self.assertIsNone(row.get("level"))

    def test_ingredient_base_energy_is_included_but_explicit_cooking_is_not(self):
        item = dict(self.items[0], uid="energy", verified=True, energy_scores={
            "ラピスラズリ湖畔": {
                "current": {"berry": 1000, "ingredient": 300, "direct_skill": 200,
                            "cooking": 999999, "expected": 1500, "low": 1400, "high": 1600},
                "60": {"berry": 2000, "ingredient": 600, "direct_skill": 400,
                       "expected": 3000},
            }
        })
        result = analyze([item], {"areaBonus": 50})
        lapis = next(x for x in result["forecasts"] if x["island"] == "ラピスラズリ湖畔")
        self.assertEqual(lapis["modes"]["current"]["daily"]["expected"], 2250)
        self.assertEqual(lapis["modes"]["current"]["daily"]["berry"], 1500)
        self.assertEqual(lapis["modes"]["current"]["daily"]["ingredient"], 450)
        self.assertEqual(lapis["growth_to_60"], 15750)

    def test_unverified_energy_is_visible_but_marked_provisional(self):
        item = dict(self.items[0], uid="provisional", verified=False, energy_scores={
            "シアンの砂浜": {"current": {"berry": 1000, "expected": 1000}}
        })
        result = analyze([item])
        cyan = next(x for x in result["forecasts"] if x["island"] == "シアンの砂浜")
        self.assertEqual(cyan["modes"]["current"]["daily"]["expected"], 1000)
        self.assertTrue(cyan["modes"]["current"]["provisional"])

    def test_team_plan_overrides_additive_forecast_and_keeps_synergy(self):
        items = [dict(self.items[0], uid="healer", verified=True, energy_scores={
            "シアンの砂浜": {"current": {"expected": 1000, "berry": 1000}}
        })]
        plans = [{"island": "シアンの砂浜", "mode": "current", "total_energy": 1800,
                  "cooking": 400, "recipe_level": 1,
                  "synergy_gain": 500, "provisional": False,
                  "members": [{"uid": "healer", "energy": 1300, "berry": 1000,
                               "ingredient": 200,
                               "direct_skill": 100, "marginal": 1800,
                               "team_help_support": 2, "subskills": ["Helping Bonus"]}]}]
        result = analyze(items, team_plans=plans)
        cyan = next(x for x in result["forecasts"] if x["island"] == "シアンの砂浜")
        current = cyan["modes"]["current"]
        self.assertEqual(current["daily"]["expected"], 1800)
        self.assertEqual(current["daily"]["ingredient"], 200)
        self.assertEqual(current["daily"]["cooking"], 400)
        self.assertEqual(current["synergy_gain"], 500)
        self.assertTrue(current["team_aware"])

    def test_capture_recommendation_prefers_unowned_species_for_weak_island(self):
        benchmark = {"species": "RAICHU", "island_scores": {
            "ゴールド旧発電所": {"60": {"expected": 80000}}
        }}
        result = analyze([], {}, [benchmark])
        self.assertEqual(result["capture"]["general"][0]["species"], "ライチュウ")
        self.assertTrue(any(x["species_key"] == "RAICHU" for x in result["capture"]["tailored"]))

    def test_capture_recommendation_counts_owned_pre_evolution(self):
        benchmark = {"species": "RAICHU", "island_scores": {
            "ゴールド旧発電所": {"60": {"expected": 80000}}
        }}
        pikachu = dict(self.items[0], uid="owned-pikachu", species="PIKACHU", final_evolution="RAICHU",
                       verified=True, absolute_score=90, energy_scores={
                           "ゴールド旧発電所": {"60": {"expected": 50000}}
                       })

        result = analyze([pikachu], {}, [benchmark])

        self.assertFalse(any(x["species_key"] == "RAICHU"
                             for x in result["capture"]["tailored"]))

    def test_capture_board_excludes_weaker_species_in_same_role_type_slot(self):
        benchmarks = [
            {"species": "ALTARIA", "species_ja": "チルタリス", "specialty": "berry",
             "berry": "YACHE", "island_scores": {"アンバー渓谷": {"60": {"expected": 70000}}}},
            {"species": "OTHER", "species_ja": "同枠上位", "specialty": "berry",
             "berry": "YACHE", "island_scores": {"アンバー渓谷": {"60": {"expected": 80000}}}},
        ]

        result = analyze([], {}, benchmarks)
        amber = next(x for x in result["capture"]["by_island"] if x["island"] == "アンバー渓谷")

        self.assertEqual([x["species_key"] for x in amber["priority"]], ["OTHER"])
        self.assertIn("同枠上位", next(x for x in amber["skip"]
                                      if x["species_key"] == "ALTARIA")["reason"])

    def test_capture_board_keeps_different_roles_separate(self):
        benchmarks = [
            {"species": "ALTARIA", "specialty": "berry", "berry": "YACHE",
             "island_scores": {"アンバー渓谷": {"60": {"expected": 70000}}}},
            {"species": "DRAGONITE", "specialty": "ingredient", "berry": "YACHE",
             "island_scores": {"アンバー渓谷": {"60": {"expected": 90000}}}},
        ]

        result = analyze([], {}, benchmarks)
        amber = next(x for x in result["capture"]["by_island"] if x["island"] == "アンバー渓谷")

        self.assertEqual({x["species_key"] for x in amber["priority"]},
                         {"ALTARIA", "DRAGONITE"})


if __name__ == "__main__":
    unittest.main()


class EvaluateVersionTests(unittest.TestCase):
    def test_new_engine_version_replaces_old_scores(self):
        from pokesleep_box import engine
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "box.sqlite")
            items = json.loads((ROOT / "data/example_individuals.json").read_text())["individuals"]
            import_individuals(db, items[:1])
            uid = db.execute("SELECT uid FROM individual").fetchone()["uid"]

            def fake(version, score):
                def run(payload, *args, **kwargs):
                    if payload["mode"] == "team-evaluate":
                        return {"engineVersion": version, "plans": []}
                    return {"engineVersion": version, "valuationHash": "v",
                            "results": [{"uid": uid, "scores": {"60": {"berry": score}}}]}
                return run

            for version, score in (("old", 1.0), ("new", 2.0)):
                with patch.object(engine, "run_engine", fake(version, score)):
                    engine.evaluate(db, team_out=Path(tmp) / "teams.json")
            rows = db.execute("SELECT engine_version, score FROM evaluation").fetchall()
            self.assertEqual([(r["engine_version"], r["score"]) for r in rows], [("new", 2.0)])
            db.close()


class TeamPlanReuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.tmp.name) / "box.sqlite")
        items = json.loads((ROOT / "data/example_individuals.json").read_text())["individuals"]
        import_individuals(self.db, items[:3])
        self.uids = [r["uid"] for r in self.db.execute("SELECT uid FROM individual ORDER BY box_index")]
        self.teams = Path(self.tmp.name) / "teams.json"
        self.team_runs = 0

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_evaluate(self, member):
        from pokesleep_box import engine

        def run(payload, *args, **kwargs):
            if payload["mode"] == "team-evaluate":
                self.team_runs += 1
                return {"engineVersion": "v", "plans": [{"island": "x", "members": [{"uid": member}]}]}
            return {"engineVersion": "v", "valuationHash": "h", "results": []}
        with patch.object(engine, "run_engine", run):
            engine.evaluate(self.db, team_out=self.teams)

    def archive(self, uid):
        self.db.execute("UPDATE individual SET archived=1 WHERE uid=?", (uid,))
        self.db.commit()

    def test_unchanged_box_and_removed_non_member_reuse_plans(self):
        self.run_evaluate(self.uids[0])
        self.run_evaluate(self.uids[0])
        self.archive(self.uids[2])
        self.run_evaluate(self.uids[0])
        self.assertEqual(self.team_runs, 1)

    def test_removed_member_or_changed_individual_recomputes(self):
        self.run_evaluate(self.uids[0])
        self.archive(self.uids[0])
        self.run_evaluate(self.uids[1])
        self.assertEqual(self.team_runs, 2)
        self.db.execute("UPDATE individual SET level=level+1 WHERE uid=?", (self.uids[2],))
        self.db.commit()
        self.run_evaluate(self.uids[1])
        self.assertEqual(self.team_runs, 3)


class LevelScoreTests(unittest.TestCase):
    def test_level_scores_use_each_levels_reference(self):
        from pokesleep_box.core import ABSOLUTE_REFERENCES, level_scores
        refs = ABSOLUTE_REFERENCES
        evaluations = {50: {"berry": refs[50]["berry"] / 2, "ingredient": 0.0, "skill": 0.0},
                       60: {"berry": refs[60]["berry"], "ingredient": 0.0, "skill": 0.0},
                       80: {"berry": 0.0, "ingredient": refs[80]["ingredient"] * 2, "skill": 0.0}}
        result = level_scores(evaluations)
        self.assertEqual(result["50"]["score"], 50.0)
        self.assertEqual(result["60"]["score"], 100.0)
        self.assertEqual(result["80"]["by_role"]["ingredient"], 100.0)

    def test_missing_level_is_left_out(self):
        from pokesleep_box.core import level_scores
        self.assertEqual(level_scores({60: {"berry": 1.0, "ingredient": 1.0, "skill": 1.0}}).keys(), {"60"})


class SendNeedsScoreAndEnergyTests(unittest.TestCase):
    """Send only when an individual is worse both in score and in energy."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = connect(Path(self.tmp.name) / "box.sqlite")
        # Sample B: Bulbasaur (scored as Venusaur) without team-support skills.
        self.base = json.loads((ROOT / "data/example_individuals.json").read_text())["individuals"][1]

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def item(self, index, berry, e50, e60=None, **changes):
        item = dict(self.base, display_name=f"x-{index}", box_index=index, sp=600 + index,
                    nature=("Mild", "Calm", "Sassy", "Bold")[index % 4],
                    energy_scores=energy(e50, e60))
        item["scores"] = {str(a): {"berry": berry, "ingredient": 10, "skill": 10} for a in (50, 60)}
        item.update(changes)
        return item

    def verdicts(self, **options):
        decide(self.db, **options)
        return {row["display_name"]: (row["verdict"], row["reason"]) for row in self.db.execute(
            "SELECT i.display_name,d.verdict,d.reason FROM decision d JOIN individual i USING(uid)")}

    def test_energy_score_uses_the_final_form_reference_and_the_better_level(self):
        from pokesleep_box.core import anchor_energies, energy_reference, energy_score
        reference = energy_reference("BULBASAUR")
        self.assertEqual(reference, energy_reference("VENUSAUR", "VENUSAUR"))
        own = anchor_energies({"A": {"50": {"expected": 1000}, "60": {"expected": 9000}},
                               "B": {"50": {"expected": reference["50"] / 2},
                                     "60": {"expected": 9000}}})
        # The best island per level: B at Lv50, A and B tie at Lv60.
        self.assertEqual(own, {50: reference["50"] / 2, 60: 9000})
        self.assertEqual(energy_score(own, reference), 50.0)
        self.assertEqual(energy_score({50: 10 ** 6, 60: 0}, reference), 100.0)
        self.assertIsNone(energy_score({50: 1000}, reference))
        self.assertIsNone(energy_score(own, energy_reference("NOT_A_SPECIES")))

    def test_low_score_alone_does_not_send(self):
        # Best-role score is below 50, but energy is about 80/100.
        import_individuals(self.db, [self.item(1, berry=100, e50=29000, e60=36000)])
        verdict, reason = self.verdicts()["x-1"]
        self.assertEqual(verdict, "keep")
        self.assertIn("点数だけが基準の50点未満です", reason)
        self.assertIn("エナジー: ", reason)

    def test_low_energy_alone_does_not_send(self):
        import_individuals(self.db, [self.item(1, berry=3000, e50=3000)])
        verdict, reason = self.verdicts()["x-1"]
        self.assertEqual(verdict, "keep")
        self.assertIn("エナジーだけが基準の50点未満です", reason)

    def test_low_score_and_low_energy_send(self):
        import_individuals(self.db, [self.item(1, berry=100, e50=3000)])
        verdict, reason = self.verdicts()["x-1"]
        self.assertEqual(verdict, "send")
        self.assertIn("点数とエナジーの両方が基準の50点に届きません", reason)

    def test_team_supporters_are_not_sent_by_the_low_rule(self):
        import_individuals(self.db, [
            self.item(1, berry=100, e50=3000, main_skill="Helper Boost"),
            self.item(2, berry=100, e50=3000,
                      subskills=[["Helping Bonus", 50], ["Helping Speed S", 75]]),
            # Unlocked only at Lv75: not a supporter for the Lv50/Lv60 decision.
            self.item(3, berry=100, e50=3000,
                      subskills=[["Helping Speed S", 10], ["Energy Recovery Bonus", 75]])])
        result = self.verdicts(keep_top_n=99)
        self.assertEqual(result["x-1"][0], "keep")
        self.assertIn("チーム支援役（おてつだいブースト）", result["x-1"][1])
        self.assertEqual(result["x-2"][0], "keep")
        self.assertIn("チーム支援役（おてつだいボーナス）", result["x-2"][1])
        self.assertEqual(result["x-3"][0], "send")

    def test_team_supporters_can_still_be_sent_by_dominance(self):
        import_individuals(self.db, [
            self.item(1, berry=100, e50=3000, main_skill="Energy For Everyone S"),
            self.item(2, berry=3000, e50=30000)])
        result = self.verdicts(low_score_threshold=0)
        self.assertEqual(result["x-1"][0], "send")
        self.assertIn("点数（得意なきのみ）とエナジーの両方で上回る同種個体", result["x-1"][1])
        self.assertEqual(result["x-2"][0], "keep")

    def test_dominance_needs_both_score_and_energy(self):
        import_individuals(self.db, [
            # x-1 is beaten on score by x-2 and x-3 but has the most energy.
            self.item(1, berry=1000, e50=30000),
            self.item(2, berry=2000, e50=20000),
            # x-3 is beaten on both by x-2 (and on energy by x-1).
            self.item(3, berry=1500, e50=10000)])
        result = self.verdicts(low_score_threshold=0)
        self.assertEqual(result["x-1"][0], "keep")
        self.assertIn("点数（得意なきのみ）では同種2匹に上回られますが", result["x-1"][1])
        self.assertEqual(result["x-2"][0], "keep")
        self.assertIn("エナジーでは同種1匹に上回られますが", result["x-2"][1])
        self.assertEqual(result["x-3"][0], "send")
        self.assertIn("点数で1匹・エナジーで2匹", result["x-3"][1])
        # Two peers are needed on each side with keep_top_n=2.
        self.assertEqual(self.verdicts(keep_top_n=2, low_score_threshold=0)["x-3"][0], "keep")

    def test_energy_dominance_needs_both_levels(self):
        import_individuals(self.db, [
            self.item(1, berry=1000, e50=10000, e60=50000),
            self.item(2, berry=2000, e50=20000, e60=40000)])
        self.assertEqual(self.verdicts(low_score_threshold=0)["x-1"][0], "keep")

    def test_missing_energy_is_protected_and_unverified_stays_protected(self):
        import_individuals(self.db, [self.item(1, berry=100, e50=3000, energy_scores={}),
                                     self.item(2, berry=100, e50=3000, verified=False)])
        result = self.verdicts()
        self.assertEqual(result["x-1"], ("protected", "Lv50/Lv60のエナジー評価が未完了です"))
        self.assertEqual(result["x-2"][0], "protected")

    def test_dashboard_exposes_the_energy_score(self):
        import_individuals(self.db, [self.item(1, berry=100, e50=29000, e60=36000)])
        row = load_dashboard(self.db)[0]
        self.assertGreater(row["energy_score"], 75)
        self.assertEqual(row["energy_by_level"], {"50": 29000.0, "60": 36000.0})
        self.assertIsNone(row["team_support"])

    def test_team_plan_members_are_protected_even_when_beaten_or_low(self):
        import_individuals(self.db, [
            # Strongest peer: stays keep even when in a team.
            self.item(1, berry=3000, e50=30000),
            # Beaten by x-1 on both score and energy, but enters a team -> protected.
            self.item(2, berry=2000, e50=20000),
            # Beaten by x-1 and NOT in any team -> send.
            self.item(3, berry=1800, e50=18000),
            # Below 50 on both score and energy, but enters a team -> protected.
            self.item(4, berry=100, e50=3000),
        ])
        uids = {row["display_name"]: row["uid"] for row in self.db.execute(
            "SELECT display_name, uid FROM individual")}
        plans = {
            "plans": [
                {"island": "ウノハナ雪原", "mode": "50",
                 "members": [{"uid": uids["x-1"]}, {"uid": uids["x-2"]}]},
                {"island": "ウノハナ雪原", "mode": "60",
                 "members": [{"uid": uids["x-1"]}, {"uid": uids["x-2"]}]},
                {"island": "ラピスラズリ湖畔", "mode": "50",
                 "members": [{"uid": uids["x-4"]}]},
            ]
        }
        members = team_plan_members(plans)
        self.assertEqual(members[uids["x-2"]], ["ウノハナ雪原（Lv50・Lv60）"])
        result = self.verdicts(team_members=members)
        self.assertEqual(result["x-1"][0], "keep")
        self.assertEqual(result["x-2"][0], "protected")
        self.assertIn("ウノハナ雪原（Lv50・Lv60）", result["x-2"][1])
        self.assertEqual(result["x-3"][0], "send")
        self.assertEqual(result["x-4"][0], "protected")
        self.assertIn("ラピスラズリ湖畔（Lv50）", result["x-4"][1])

    def test_load_team_plan_members_handles_missing_and_valid_files(self):
        missing = Path(self.tmp.name) / "missing.json"
        self.assertEqual(load_team_plan_members(missing), {})
        self.assertEqual(load_team_plan_members(None), {})
        valid = Path(self.tmp.name) / "teams.json"
        valid.write_text(json.dumps({
            "plans": [{"island": "トープ洞窟", "mode": "current", "members": [{"uid": "u1"}]}]
        }, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(load_team_plan_members(valid), {"u1": ["トープ洞窟（現在）"]})

    def test_rendered_dashboard_exposes_protected_team_view_and_verdict_badge(self):
        import_individuals(self.db, [
            self.item(1, berry=3000, e50=30000),
            self.item(2, berry=2000, e50=20000),
        ])
        uids = {row["display_name"]: row["uid"] for row in self.db.execute(
            "SELECT display_name, uid FROM individual")}
        decide(self.db, team_members={uids["x-2"]: ["ウノハナ雪原（Lv50・Lv60）"]})
        out = Path(self.tmp.name) / "site"
        out.mkdir()
        render_site(load_dashboard(self.db), out)
        html = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("protected-list", html)
        self.assertIn("編成候補のため保護", html)
        self.assertIn("編成候補で保護", html)
        self.assertIn("verdictBadgeLabel", html)
        self.assertIn("BERRY_TYPES", html)
        self.assertIn("berryLabel", html)
        self.assertIn("soloEnergyForBerries", html)
        self.assertIn("final_berry", html)
        self.assertIn("capture-island", html)
        self.assertIn("ウノハナ雪原（Lv50・Lv60）", html)
