"""Column: true strongest Pokémon across ingredients, dishes, and every berry."""

from __future__ import annotations

from typing import Any, Dict, List

from ..core import INGREDIENT_BASE_ENERGY
from ..engine import species_scores
from ..localization import to_japanese
from ..ocr import species_metadata
from . import Article, Column, Section
from .page import figure, table
from .svg import bar_chart, fmt_int

BERRY_TO_TYPE = {
    "WIKI": "あく", "GREPA": "でんき", "SITRUS": "いわ", "CHERI": "かくとう",
    "RAWST": "こおり", "DURIN": "くさ", "LEPPA": "ほのお", "FIGY": "じめん",
    "BELUE": "はがね", "PECHA": "フェアリー", "YACHE": "ドラゴン", "PAMTRE": "ひこう",
    "MAGO": "エスパー", "ORAN": "みず", "BLUK": "ゴースト", "LUM": "むし",
    "PERSIM": "ノーマル", "CHESTO": "どく",
}

TOP_DISHES = [
    ["カレー・シチュー", "しんりょくアボカドグラタン / めざめるパワーシチュー", "アボカド・コーヒー・きのこ・ポテト等", "最上位帯（大型鍋・日曜や鍋拡張で本領発揮）"],
    ["サラダ", "じならしワカモレチップス / まけんきコーヒーサラダ", "アボカド・コーヒー・オイル・ミート等", "最上位帯（食材単価が高くレシピLv60の伸びが強烈）"],
    ["デザート・ドリンク", "ドオーのエクレア / スパークスパイスコーラ", "カカオ・コーヒー・ネギ・ショウガ・ミルク等", "最上位帯（カカオ・コーヒー・ネギの3大エースが軸）"],
]


def _species_ingredients(meta_row: Dict[str, Any]) -> List[str]:
    """Return ordered unique Japanese ingredient names a species can drop."""
    seen: List[str] = []
    for slot in meta_row.get("ingredients") or []:
        for choice in slot.get("choices") or []:
            if not choice:
                continue
            ja = to_japanese("ingredients", str(choice[0]))
            if ja not in seen:
                seen.append(ja)
    return seen


def _lv1_ingredient(meta_row: Dict[str, Any]) -> str:
    for slot in meta_row.get("ingredients") or []:
        if slot.get("level") == 1 and slot.get("choices"):
            return to_japanese("ingredients", str(slot["choices"][0][0]))
    return ""


def generate(ctx) -> Dict[str, Any]:
    scores = species_scores(ctx.engine_command)
    meta = species_metadata(ctx.engine_command)

    # 1. Ingredient base energy ranking (deduplicating Tail / Slowpoke Tail)
    seen_ing = set()
    ingredients = []
    for key, energy in sorted(INGREDIENT_BASE_ENERGY.items(), key=lambda kv: (-kv[1], kv[0])):
        ja = to_japanese("ingredients", key)
        if ja in seen_ing:
            continue
        seen_ing.add(ja)
        ingredients.append({"key": key, "name": ja, "base_energy": energy})

    # 2. Top ingredient specialists by engine score (with ingredients & main skill)
    ing_mons = []
    by_ingredient: Dict[str, List[Dict[str, Any]]] = {}
    for sp, row in scores.items():
        m = meta.get(sp, {})
        if m.get("specialty") != "ingredient":
            continue
        ing_list = _species_ingredients(m)
        lv1_ing = _lv1_ingredient(m)
        entry = {
            "species": sp,
            "name": to_japanese("species", sp),
            "score": round(float(row.get("absolute_score") or 0), 1),
            "berry": to_japanese("berries", m.get("berry") or ""),
            "skill": to_japanese("mainskills", m.get("main_skill") or ""),
            "ingredients": ing_list,
            "lv1_ingredient": lv1_ing,
        }
        ing_mons.append(entry)
        for ing_ja in ing_list:
            by_ingredient.setdefault(ing_ja, []).append({
                "name": entry["name"],
                "score": entry["score"],
                "is_lv1": ing_ja == lv1_ing,
            })
    ing_mons.sort(key=lambda r: -r["score"])

    # 3. Best ingredient specialist per ingredient (prioritizing Lv1 slot, then score)
    ingredient_leaders = []
    for ing in ingredients:
        ing_ja = ing["name"]
        candidates = by_ingredient.get(ing_ja) or []
        candidates.sort(key=lambda r: (not r["is_lv1"], -r["score"]))
        top1 = candidates[0] if candidates else None
        top2 = candidates[1] if len(candidates) > 1 else None
        ingredient_leaders.append({
            "ingredient": ing_ja,
            "base_energy": ing["base_energy"],
            "top1": f"{top1['name']}{'（Lv1）' if top1['is_lv1'] else '（Lv30/60）'}" if top1 else "—",
            "top1_score": top1["score"] if top1 else None,
            "top2": f"{top2['name']}{'（Lv1）' if top2['is_lv1'] else '（Lv30/60）'}" if top2 else "—",
        })

    # 4. Best berry specialists per berry (all berries that have berry specialists)
    by_berry: Dict[str, List[Dict[str, Any]]] = {}
    berry_type_map: Dict[str, str] = {}
    for sp, row in scores.items():
        m = meta.get(sp, {})
        if m.get("specialty") != "berry" or not m.get("berry"):
            continue
        berry_code = str(m["berry"])
        berry_ja = to_japanese("berries", berry_code)
        berry_type_map[berry_ja] = BERRY_TO_TYPE.get(berry_code, "—")
        by_berry.setdefault(berry_ja, []).append({
            "species": sp,
            "name": to_japanese("species", sp),
            "score": round(float(row.get("absolute_score") or 0), 1),
            "skill": to_japanese("mainskills", m.get("main_skill") or ""),
        })
    berry_leaders = []
    for berry_ja, group in sorted(by_berry.items()):
        group.sort(key=lambda r: -r["score"])
        top1 = group[0]
        top2 = group[1] if len(group) > 1 else None
        berry_leaders.append({
            "type": berry_type_map.get(berry_ja, "—"),
            "berry": berry_ja,
            "top1": top1["name"],
            "top1_score": top1["score"],
            "top1_skill": top1["skill"],
            "top2": top2["name"] if top2 else "—",
            "top2_score": top2["score"] if top2 else None,
        })
    berry_leaders.sort(key=lambda r: -r["top1_score"])

    return {
        "data": {
            "ingredients": ingredients,
            "top_dishes": TOP_DISHES,
            "ingredient_specialists": ing_mons[:15],
            "ingredient_leaders": ingredient_leaders,
            "berry_leaders": berry_leaders,
        },
        "assumptions": [
            "ポケモンごとの強さ（スコア）は、Neroli's Lab エンジンで全最終進化の理想個体を同条件比較した値です。",
            "食材の強さは1個あたりの基礎エナジー順です（実際の料理ではさらにレシピボーナスとレシピLv倍率が掛かります）。",
            "きのみ別の優劣は、同じきのみを持つ『きのみ得意』の最終進化同士を比べた順位です。",
        ],
        "sources": [
            "src/pokesleep_box/core.py（食材基礎エナジーテーブル）",
            "Neroli's Lab 計算エンジン（全130最終進化の種族スコア）",
        ],
    }


def build(doc: Dict[str, Any]) -> Article:
    data = doc["data"]
    ingredients = data["ingredients"]
    ing_mons = data["ingredient_specialists"]
    berry_leaders = data["berry_leaders"]

    ing_chart = figure(
        bar_chart(
            [r["name"] for r in ingredients[:10]],
            [{"name": "基礎エナジー", "values": [r["base_energy"] for r in ingredients[:10]]}],
            title="基礎エナジーが高い食材 TOP10",
            desc="ポケモンスリープの食材1個あたりの基礎エナジー上位10種。",
            y_label="基礎エナジー",
        ),
        "食材1個あたりの基礎エナジー TOP10（高単価な食材ほど料理の伸びが大きい）",
    )

    ing_table = table(
        ["順位", "食材", "基礎エナジー", "評価の目安"],
        [
            [
                f"{i}位",
                r["name"],
                fmt_int(r["base_energy"]),
                "最上位（終盤主力）" if r["base_energy"] >= 150
                else ("上位（中〜大型レシピ軸）" if r["base_energy"] >= 120 else "基礎（汎用・つなぎ）"),
            ]
            for i, r in enumerate(ingredients, start=1)
        ],
    )

    dish_table = table(
        ["カテゴリ", "最上位レシピの例", "カギになる食材", "特徴"],
        data["top_dishes"],
    )

    ing_mon_table = table(
        ["順位", "ポケモン", "種族スコア", "持ってくる食材", "メインスキル"],
        [
            [
                f"{i}位",
                r["name"],
                f"{r['score']:.1f}",
                "・".join(r.get("ingredients") or []),
                r["skill"],
            ]
            for i, r in enumerate(ing_mons, start=1)
        ],
        numeric=(2,),
    )

    ing_leader_table = table(
        ["食材", "基礎", "最強（1位）", "次点（2位）"],
        [
            [
                r["ingredient"],
                fmt_int(r["base_energy"]),
                r["top1"],
                r["top2"],
            ]
            for r in data.get("ingredient_leaders") or []
        ],
        numeric=(1,),
    )

    berry_table = table(
        ["タイプ", "きのみ", "最強（1位）", "1位スコア", "次点（2位）", "2位スコア"],
        [
            [
                r.get("type", "—"),
                r["berry"],
                r["top1"],
                f"{r['top1_score']:.1f}",
                r["top2"],
                f"{r['top2_score']:.1f}" if r["top2_score"] is not None else "—",
            ]
            for r in berry_leaders
        ],
        numeric=(3, 5),
    )

    top_ing_names = "・".join(r["name"] for r in ing_mons[:5])
    top_berry_names = "・".join(r["top1"] for r in berry_leaders[:5])

    sections = [
        Section(
            "1. 食材ごとの強さ（基礎エナジーランキング）",
            "<p>料理エナジーは <strong>「食材の基礎エナジー × 個数 × レシピボーナス × レシピLv倍率」</strong> で決まります。"
            "そのため、基礎エナジー150以上の食材（<strong>シッポ・カボチャ・ネギ・キノコ・アボカド・コーヒー・カカオ</strong>）を集められるポケモンは、どの島でも一軍になります。</p>"
            + ing_chart
            + ing_table,
        ),
        Section(
            "2. 料理の強さ（何を目指すべきか）",
            "<p>料理は<strong>「使う食材数が多い最上位レシピ」を「レシピLv60」で作り続ける</strong>ほど爆発的に伸びます。"
            "特にアボカド・コーヒー・カカオ・ネギを使う最上位レシピは、きのみ得意5匹を並べるよりも高い日産エナジーを出せます。</p>"
            + dish_table,
        ),
        Section(
            "3. 食材タイプの最強ポケモン（エンジン実測 TOP15）",
            f"<p>食材得意は「その島の好物きのみ」より、<strong>強い食材を圧倒的な速度で持ってこられるか</strong>が最重要です。"
            f"計算エンジンの実測上位は <strong>{top_ing_names}</strong> など。各食材のエースを1匹ずつ育てておけば全島で使い回せます。</p>"
            + ing_mon_table,
        ),
        Section(
            "4. 食材の種類別 最強ポケモン一覧（全食材）",
            "<p>欲しい食材ごとに、どの食材得意を厳選すべきかをまとめました（Lv1から確定で拾えるポケモンを優先しています）。</p>"
            + ing_leader_table,
        ),
        Section(
            "5. きのみタイプ：きのみ別の最強ポケモン一覧",
            f"<p>きのみ得意は<strong>同じきのみの中で1位を育てればOK</strong>です（2位以下はアメ温存や2匹目運用でなければ優先度が下がります）。"
            f"全体の上位は <strong>{top_berry_names}</strong> など。各きのみの1位と2位の差を確認して厳選先を絞りましょう。</p>"
            + berry_table,
        ),
    ]

    return Article(
        takeaway=(
            f"食材は基礎150以上（シッポ・カボチャ・ネギ・キノコ・アボカド・コーヒー・カカオ）が別格。"
            f"食材得意は {top_ing_names}、きのみ得意は各きのみ1位（{top_berry_names} 等）を育てるのが最短ルートです。"
        ),
        conclusion=[
            "食材得意は好物きのみを気にせず「高単価食材（基礎150以上）のエース」を1種1匹育てると全島で使い回せます。",
            "きのみ得意は「各きのみの1位」だけを厳選してLv50まで育てるのが最短ルートです。",
            "そこにヒーラー（サーナイト等）と料理チャンス（デデンネ）を添えれば、全島・全イベントに対応できます。",
        ],
        sections=sections,
        how_to_read=[
            "食材ランキングは1個あたりの基礎エナジー順です。レシピLv60ではこの差が2.5〜3倍に広がります。",
            "食材タイプTOP15・きのみ別最強一覧のスコアは、計算エンジンで全130最終進化を同条件比較した実測値です。",
        ],
        limits=[
            "スキル得意のサポート役（サーナイト・デデンネ・ジバコイル・マルノーム等）は単体スコア以上にチーム全体への貢献が大きいため、別枠の必須枠として考えてください。",
        ],
    )


COLUMN = Column(
    slug="true-strongest",
    order=14,
    title="真の最強ポケモン（食材・料理・きのみ別）",
    generate=generate,
    build=build,
    uses_engine=True,
)
