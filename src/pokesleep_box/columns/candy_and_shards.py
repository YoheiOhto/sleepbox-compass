"""Column: how many candies and dream shards accumulate per week and per month?"""

from __future__ import annotations

from typing import Any, Dict, List

from .. import costs
from . import Article, Column, Section
from .page import figure, table
from .svg import bar_chart, fmt_int, fmt_man

SPECIES = "PIKACHU"
NATURE = "Serious"

# Representative daily/weekly income models based on standard Pokémon Sleep mechanics.
CANDY_SOURCES = [
    {"source": "フレンドリサーチ（50人・親密度高め）", "daily": 60, "weekly": 420, "monthly": 1680,
     "note": "1人あたり1〜2個。特定の種族ではなくフレンドの選んだポケモンに分散"},
    {"source": "自分の睡眠リサーチ（通常1回計測）", "daily": 32, "weekly": 224, "monthly": 896,
     "note": "出現7〜8匹×平均4個前後。日曜など高ランクほど増える"},
    {"source": "手持ち5匹の拾いアメ（おてつだい）", "daily": 25, "weekly": 175, "monthly": 700,
     "note": "1匹あたり1日平均約5個（約2個×2〜3回）。狙った種族のアメを直接稼げる"},
    {"source": "ウィークリーミッション・ばんのうアメ換算", "daily": 5, "weekly": 35, "monthly": 140,
     "note": "ばんのうアメS（3個分）やスタンプ報酬を週平均に換算"},
]

SHARD_PLANS = [
    {"name": "通常プレイ（マルノームなし）", "weekly": 65000, "monthly": 260000,
     "detail": "睡眠リサーチ（週約5万）＋ミッション・リサーチランクカンスト変換分"},
    {"name": "マルノーム1匹編成（スキルLv7・平均5回/日）", "weekly": 128000, "monthly": 512000,
     "detail": "通常分にマルノームのゆめのかけらゲットS（約9,000/日＝週6.3万）を上乗せ"},
    {"name": "マルノーム＋かけらボーナス＆お昼寝運用", "weekly": 165000, "monthly": 660000,
     "detail": "分割睡眠で出現数を増やし、リサーチ時のかけらボーナスも併用した集中稼ぎ"},
]


def generate(ctx) -> Dict[str, Any]:
    cost_50 = costs.training_cost(SPECIES, NATURE, 10, 50)
    cost_60 = costs.training_cost(SPECIES, NATURE, 10, 60)
    candy_weekly = sum(r["weekly"] for r in CANDY_SOURCES)
    candy_monthly = sum(r["monthly"] for r in CANDY_SOURCES)
    return {
        "data": {
            "candy_sources": CANDY_SOURCES,
            "candy_total": {"weekly": candy_weekly, "monthly": candy_monthly},
            "team_single_pokemon_candy": {"daily": 5, "weekly": 35, "monthly": 140},
            "swalot_skill_lv7": {
                "avg_per_trigger": 1800,
                "triggers_per_day": 5,
                "daily": 9000,
                "weekly": 63000,
                "monthly": 252000,
            },
            "shard_plans": SHARD_PLANS,
            "benchmarks": {
                "lv10_to_50": cost_50,
                "lv10_to_60": cost_60,
            },
        },
        "assumptions": [
            "1ヶ月は4週間（28日）で計算しています。",
            "手持ちの拾いアメは1匹あたり1日平均約5個（1回2個×2〜3回前後）の目安です。",
            "マルノーム（ゆめのかけらゲットS・ランダム）はスキルLv7で1回平均約1,800かけら、1日5回発動（週63,000かけら）をモデルにしています。",
            "育成コストの目安は通常EXPタイプ（600）・無補正性格でLv10から育てた場合です。",
        ],
        "sources": [
            "src/pokesleep_box/training_costs.json（必要EXP・アメ・ゆめのかけらテーブル）",
        ],
    }


def build(doc: Dict[str, Any]) -> Article:
    data = doc["data"]
    candy_total = data["candy_total"]
    swalot = data["swalot_skill_lv7"]
    b50 = data["benchmarks"]["lv10_to_50"]
    b60 = data["benchmarks"]["lv10_to_60"]
    normal_shard = data["shard_plans"][0]
    swalot_shard = data["shard_plans"][1]

    weeks_50_normal = round(b50["dream_shards"] / normal_shard["weekly"], 1)
    weeks_50_swalot = round(b50["dream_shards"] / swalot_shard["weekly"], 1)
    weeks_60_normal = round(b60["dream_shards"] / normal_shard["weekly"], 1)
    weeks_60_swalot = round(b60["dream_shards"] / swalot_shard["weekly"], 1)

    candy_table = table(
        ["入手ルート", "1日目安", "1週間", "1ヶ月（4週）", "特徴"],
        [[r["source"], f"{r['daily']}個", f"{r['weekly']}個", f"{fmt_int(r['monthly'])}個", r["note"]]
         for r in data["candy_sources"]]
        + [["合計（全種族合算）", f"{candy_total['weekly'] // 7}個",
            f"{fmt_int(candy_total['weekly'])}個", f"{fmt_int(candy_total['monthly'])}個",
            "特定1種に絞れるのは手持ち拾い＋ばんのうアメ分"]],
    )

    shard_chart = figure(
        bar_chart(
            ["通常", "マルノーム1匹", "マルノーム＋お昼寝"],
            [{"name": "1ヶ月のかけら", "values": [p["monthly"] for p in data["shard_plans"]]}],
            title="1ヶ月で貯まるゆめのかけら比較",
            desc="通常プレイ・マルノーム1匹編成・マルノーム＋お昼寝運用の1ヶ月あたりのゆめのかけら獲得目安。",
            y_label="ゆめのかけら",
        ),
        "1ヶ月（4週間）で貯まるゆめのかけら目安の比較",
    )

    shard_table = table(
        ["運用スタイル", "1週間", "1ヶ月（4週）", "Lv10→50 1体分", "Lv10→60 1体分"],
        [
            [
                p["name"],
                fmt_man(p["weekly"]),
                fmt_man(p["monthly"]),
                f"約{round(b50['dream_shards'] / p['weekly'], 1)}週",
                f"約{round(b60['dream_shards'] / p['weekly'], 1)}週",
            ]
            for p in data["shard_plans"]
        ],
    )

    sections = [
        Section(
            "1. アメは1週間・1ヶ月でどれくらい溜まる？",
            "<p>フレンド50人＋通常睡眠＋手持ち5匹の拾いアメを合わせると、<strong>全種族の合算では1週間で約850個、1ヶ月で約3,400個</strong> のアメが入ります。</p>"
            "<p>ただし、フレンドと睡眠リサーチのアメはさまざまな種族に分散します。<strong>「狙った1匹のアメ」を確実に増やす一番の近道は、手持ちにセットすること</strong>です。"
            "手持ちに入れたポケモンは1日平均約5個（<strong>1週間で約35個・1ヶ月で約140個</strong>）の自分のアメを拾ってくるため、育成したいポケモンを編成に入れておくだけで月に140個分の差がつきます。</p>"
            + candy_table,
        ),
        Section(
            "2. ゆめのかけらと「マルノーム編成」の威力",
            f"<p>通常の睡眠リサーチとミッションだけでは、ゆめのかけらは <strong>1週間で約{fmt_man(normal_shard['weekly'])}・1ヶ月で約{fmt_man(normal_shard['monthly'])}</strong> が目安です。"
            f"Lv10→50（{fmt_man(b50['dream_shards'])}）なら約{weeks_50_normal}週、Lv10→60（{fmt_man(b60['dream_shards'])}）だと約{weeks_60_normal}週かかります。</p>"
            f"<p>ここに <strong>スキルLv7のマルノーム（ゆめのかけらゲットS・ランダム）</strong> を1匹入れると状況が一変します。"
            f"1回平均約{fmt_int(swalot['avg_per_trigger'])}かけら × 1日{swalot['triggers_per_day']}回発動で <strong>1日+{fmt_int(swalot['daily'])}・1週間+{fmt_man(swalot['weekly'])}・1ヶ月+{fmt_man(swalot['monthly'])}</strong> が上乗せされ、"
            f"Lv10→50 は約{weeks_50_swalot}週、Lv10→60 でも約{weeks_60_swalot}週まで短縮できます。</p>"
            + shard_chart
            + shard_table,
        ),
        Section(
            "3. お昼寝（分割睡眠）と「お昼寝島」の使い分け",
            "<p>1日に2回睡眠計測する<strong>お昼寝（分割睡眠）</strong>は、1回あたりのねむけパワーは下がる代わりに、<strong>1日の合計出現ポケモン数を増やせる</strong>のが最大の強みです。</p>"
            "<ul>"
            "<li><strong>お昼寝が向く場面（ワカクサ本島・シアンの砂浜などの低ボーダー島）</strong>: "
            "エナジーが少なくても8匹ラインに届きやすいため、週の前半から「お昼寝＋本睡眠」で合計12〜16匹を出し、<strong>アメ・厳選チャンス・基礎かけらを稼ぐ</strong>運用が強力です。</li>"
            "<li><strong>1回計測が向く場面（週末・高難度島・★3/★4寝顔狙い）</strong>: "
            "高ランクの寝顔ほど1匹あたりのゆめのかけら量が跳ね上がるため、エナジーが伸びた金〜日曜やラピス・旧発電所・アンバー渓谷では1回計測で高レア寝顔を狙う方がかけら効率は上がります。</li>"
            "<li><strong>おすすめの組み合わせ</strong>: "
            "「月〜木はお昼寝でアメと厳選数を稼ぎ、金〜日は1回計測＋マルノーム＆かけらボーナス編成でかけらを回収する」と、アメとかけらのバランスが最も良くなります。</li>"
            "</ul>",
        ),
    ]

    return Article(
        takeaway=(
            f"アメは全種族合算で月約{fmt_int(candy_total['monthly'])}個（手持ち1匹の拾いアメは月約140個）。"
            f"ゆめのかけらは通常で月約{fmt_man(normal_shard['monthly'])}、マルノーム1匹編成で月約{fmt_man(swalot_shard['monthly'])}が目安です。"
        ),
        conclusion=[
            f"全種族合算のアメは週約{fmt_int(candy_total['weekly'])}個（月約{fmt_int(candy_total['monthly'])}個）。狙った1匹を増やすには手持ちセット（月約140個）が最も確実です。",
            f"ゆめのかけらは通常プレイで月約{fmt_man(normal_shard['monthly'])}ですが、スキルLv7マルノームを1匹入れると月約{fmt_man(swalot_shard['monthly'])}まで倍増します。",
            f"マルノーム編成により、Lv10→50のかけら貯蓄期間は約{weeks_50_normal}週から約{weeks_50_swalot}週へ短縮できます。",
            "月〜木はお昼寝でアメと厳選数を稼ぎ、金〜日は1回計測＋マルノーム＆かけらボーナスで回収する運用が効率的です。",
        ],
        sections=sections,
        how_to_read=[
            "アメの表は全種族の合算です。特定1種を確実に増やせるのは「手持ちにセットした拾いアメ（月約140個）」と「ばんのうアメ」です。",
            "ゆめのかけらのグラフは、通常プレイ・マルノーム1匹編成・お昼寝＋かけらボーナス併用の1ヶ月（4週間）の比較です。",
            "「Lv10→50 / Lv10→60 1体分」は、通常EXPタイプ（600）・無補正性格をアメだけで育てる場合に必要な週数の目安です。",
        ],
        limits=[
            "イベント（グッドスリープデー・アメブースト・かけら2倍など）やリサーチランクの差は含めていません。",
            "マルノームの発動回数はスキル確率アップや性格・おてつだいスピードで上下します。",
        ],
    )


COLUMN = Column(
    slug="candy-and-shards",
    order=12,
    title="アメとゆめのかけらは1週間・1ヶ月でどれくらい溜まる？",
    generate=generate,
    build=build,
)
