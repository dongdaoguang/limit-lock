"""Research-oriented cleaning rules for Tonghuashun concept-board rows."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .market_cycle_job import normalize_trade_date, write_json
from .output_paths import ths_concept_board_output_dir


CLEANING_VERSION = "2026-07-03-v2"

MANUAL_WHITELIST = {
    "海南自贸区": "政策事件有独立催化时可保留观察",
}

MANUAL_BLACKLIST = {
    "ST板块": "交易状态标签，不是产业或事件主题",
    "融资融券": "市场属性标签，不是产业或事件主题",
}

TRADING_STATE_PATTERNS = [
    r"ST板块",
    r"退市整理",
    r"摘帽",
    r"昨日.*(涨停|连板|首板|触板|炸板)",
    r"涨停复制",
    r"新股与次新股",
    r"注册制次新股",
    r"科创次新股",
    r"高送转",
    r"破净股",
    r"壳资源",
]

MARKET_ATTRIBUTE_PATTERNS = [
    r"MSCI",
    r"富时罗素",
    r"标普道琼斯",
    r"沪股通",
    r"深股通",
    r"融资融券",
    r"转融券",
    r"证金持股",
    r"养老金持股",
    r"保险重仓",
    r"QFII",
    r"同花顺漂亮100",
    r"高股息",
    r"超级品牌",
    r"同花顺.*(100|50|指数)",
    r"国家大基金持股",
    r"中字头",
    r"专精特新",
    r"人民币贬值受益",
    r"共同富裕",
]

EARNINGS_EVENT_PATTERNS = [
    r"一季报预增",
    r"中报预增",
    r"年报预增",
    r"业绩预增",
    r"扭亏",
    r"预亏预减",
    r"送转填权",
]

POLICY_EVENT_PATTERNS = [
    r"自贸区",
    r"新区",
    r"粤港澳",
    r"长三角",
    r"雄安",
    r"海南",
    r"西部大开发",
    r"一带一路",
    r"国企改革",
    r"央企改革",
    r"中特估",
    r"新质生产力",
]

REGION_PATTERNS = [
    r"^(北京|上海|天津|重庆|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|台湾|内蒙古|广西|西藏|宁夏|新疆)板块$",
]

CAPITAL_OPERATION_PATTERNS = [
    r"参股",
    r"举牌",
    r"并购",
    r"股权转让",
    r"资产注入",
]

COMPANY_CONCEPT_PATTERNS = [
    r"拼多多",
    r"小红书",
    r"快手",
    r"长安汽车",
    r"华为",
    r"小米",
    r"特斯拉",
    r"比亚迪",
    r"腾讯",
    r"蚂蚁集团",
    r"阿里巴巴",
    r"百度",
    r"宁德时代",
    r"苹果",
    r"英伟达",
    r"富士康",
    r"中芯国际",
]

WEAK_SOCIAL_EVENT_PATTERNS = [
    r"托育",
    r"赛马",
    r"特色小镇",
    r"网红经济",
    r"三胎",
    r"足球",
    r"土地流转",
    r"家庭医生",
    r"露营",
    r"体育产业",
    r"冰雪产业",
    r"宠物经济",
    r"新型城镇化",
    r"乡村振兴",
    r"养老概念",
    r"供销社",
    r"共享单车",
]

GENERIC_POLICY_EVENT_PATTERNS = [
    r"自由贸易港",
    r"天津自贸区",
    r"黑龙江自贸区",
    r"西部大开发",
    r"新疆振兴",
    r"中韩自贸区",
    r"长三角一体化",
    r"一带一路",
    r"雄安新区",
    r"福建自贸区",
    r"京津冀一体化",
    r"上海自贸区",
    r"广东自贸区",
    r"海峡两岸",
    r"深圳国企改革",
    r"粤港澳大湾区",
    r"横琴新区",
]

MEDICAL_NOISE_PATTERNS = [
    r"毛发医疗",
    r"芬太尼",
    r"NMN概念",
    r"仿制药一致性评价",
    r"消毒剂",
    r"青蒿素",
    r"流感",
    r"肝炎概念",
    r"阿尔茨海默概念",
    r"幽门螺杆菌概念",
    r"医药电商",
    r"禽流感",
    r"医美概念",
    r"辅助生殖",
    r"牙科医疗",
    r"猴痘概念",
    r"眼科医疗",
    r"血氧仪",
    r"智能医疗",
    r"核污染防治",
    r"DRG/DIP",
]

WEAK_AGRI_FOOD_PATTERNS = [
    r"养鸡",
    r"人造肉",
    r"猪肉",
    r"农业种植",
    r"大豆",
    r"生态农业",
    r"玉米",
    r"粮食概念",
    r"代糖概念",
    r"食品安全",
]

WEAK_SERVICE_CHANNEL_PATTERNS = [
    r"民营医院",
    r"网约车",
    r"冷链物流",
    r"农村电商",
    r"跨境电商",
    r"租售同权",
    r"物业管理",
    r"C2M概念",
    r"两轮车",
    r"创投",
    r"信托概念",
    r"独角兽概念",
    r"期货概念",
]

GENERIC_MACRO_POLICY_PATTERNS = [
    r"统一大市场",
    r"中俄贸易概念",
    r"上海国企改革",
    r"国企改革",
    r"央企国企改革",
    r"新型工业化",
    r"数字经济",
    r"军民融合",
    r"数字乡村",
]

TOO_BROAD_OLD_THEME_PATTERNS = [
    r"文化传媒概念",
    r"IP经济",
    r"航运概念",
    r"旅游概念",
    r"免税店",
    r"家用电器",
    r"工业互联网",
    r"智能家居",
    r"人工智能",
    r"高端装备",
    r"物联网",
    r"人脸识别",
    r"安防",
    r"电力物联网",
    r"5G",
    r"F5G概念",
]

MUNICIPAL_INFRA_PATTERNS = [
    r"PPP概念",
    r"固废处理",
    r"地下管网",
    r"装配式建筑",
    r"垃圾分类",
    r"土壤修复",
    r"污水处理",
    r"建筑节能",
    r"房屋检测",
    r"水利",
    r"碳交易",
    r"碳中和",
    r"ETC",
    r"智慧政务",
    r"智慧城市",
    r"PM2\.5",
    r"智慧灯杆",
]

OLD_DIGITAL_HYPE_PATTERNS = [
    r"短剧游戏",
    r"NFT概念",
    r"网络游戏",
    r"手机游戏",
    r"Web3\.0",
    r"虚拟数字人",
    r"职业教育",
    r"在线教育",
    r"电子竞技",
    r"ChatGPT概念",
    r"元宇宙",
    r"互联网金融",
    r"区块链",
    r"云办公",
    r"互联网保险",
    r"云游戏",
    r"移动支付",
    r"虚拟现实",
    r"数字货币",
]

ONEOFF_EVENT_CONFLICT_PATTERNS = [
    r"雅下水电概念",
    r"化债概念",
    r"兵装重组概念",
    r"中船系",
    r"俄乌冲突概念",
    r"成飞概念",
    r"国产航母",
]

INDUSTRY_PATTERNS = [
    r"AI|AIGC|算力|大模型|数据中心|云计算|信创|软件|数据要素|Token",
    r"机器人|人形机器人|减速器|丝杠|机器视觉|工业母机",
    r"半导体|芯片|存储|光刻胶|先进封装|Chiplet|玻璃基板|集成电路",
    r"新能源|锂电池|固态电池|储能|光伏|风电|氢能|钠离子",
    r"低空经济|商业航天|卫星导航|无人机|军工|航空发动机",
    r"创新药|减肥药|CRO|医疗器械|合成生物|细胞免疫",
    r"消费电子|汽车电子|智能驾驶|车联网|无人驾驶",
    r"有色|稀土|铜|黄金|煤炭|化工|磷化工|氟化工",
    r"食品饮料|白酒|乳业|预制菜|旅游|免税|零售",
]

CLASSIFICATION_BASE_SCORE = {
    "industry_theme": 55,
    "policy_event": 45,
    "earnings_event": 35,
    "capital_operation": 30,
    "company_concept": 20,
    "weak_social_event": 20,
    "generic_policy_event": 20,
    "medical_noise": 15,
    "weak_agri_food": 20,
    "weak_service_channel": 20,
    "generic_macro_policy": 20,
    "too_broad_old_theme": 20,
    "municipal_infra": 20,
    "old_digital_hype": 20,
    "oneoff_event_conflict": 15,
    "region_theme": 25,
    "unknown": 25,
    "trading_state": 5,
    "market_attribute": 5,
}

CLEANED_CSV_FIELDS = [
    "cleaning_version",
    "classification",
    "keep_status",
    "is_noise",
    "importance_level",
    "research_value_score",
    "daily_heat_score",
    "confidence",
    "exclude_reason",
    "classification_reason",
    "matched_rules",
]


@dataclass
class ClassificationResult:
    classification: str
    keep_status: str
    is_noise: bool
    importance_level: str
    research_value_score: int
    daily_heat_score: int
    confidence: float
    exclude_reason: str
    classification_reason: str
    matched_rules: list[str]


def clean_concept_board_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for row in rows:
        result = classify_concept_board(row)
        clean_row = dict(row)
        clean_row.update(
            {
                "cleaning_version": CLEANING_VERSION,
                "classification": result.classification,
                "keep_status": result.keep_status,
                "is_noise": result.is_noise,
                "importance_level": result.importance_level,
                "research_value_score": result.research_value_score,
                "daily_heat_score": result.daily_heat_score,
                "confidence": result.confidence,
                "exclude_reason": result.exclude_reason,
                "classification_reason": result.classification_reason,
                "matched_rules": "|".join(result.matched_rules),
            }
        )
        cleaned.append(clean_row)
    return cleaned


def classify_concept_board(row: dict[str, Any]) -> ClassificationResult:
    name = str(row.get("concept_name", "")).strip()
    matched_rules: list[str] = []
    classification = "unknown"
    is_noise = False
    exclude_reason = ""
    confidence = 0.35

    if name in MANUAL_WHITELIST:
        classification = "policy_event"
        matched_rules.append("manual_whitelist")
        confidence = 0.95
    elif name in MANUAL_BLACKLIST:
        classification = "market_attribute" if "融" in name else "trading_state"
        is_noise = True
        exclude_reason = MANUAL_BLACKLIST[name]
        matched_rules.append("manual_blacklist")
        confidence = 0.98
    else:
        rule_result = first_matching_rule(name)
        if rule_result:
            classification, rule_name, is_noise = rule_result
            matched_rules.append(rule_name)
            confidence = rule_confidence(classification)

    research_value_score = score_research_value(classification, row)
    daily_heat_score = score_daily_heat(row)

    keep_status = decide_keep_status(
        classification=classification,
        is_noise=is_noise,
        research_value_score=research_value_score,
        daily_heat_score=daily_heat_score,
    )
    if keep_status == "exclude" and not exclude_reason:
        exclude_reason = default_exclude_reason(classification)

    importance_level = decide_importance_level(keep_status, research_value_score, daily_heat_score)
    classification_reason = build_classification_reason(
        name=name,
        classification=classification,
        keep_status=keep_status,
        row=row,
        matched_rules=matched_rules,
    )

    return ClassificationResult(
        classification=classification,
        keep_status=keep_status,
        is_noise=is_noise,
        importance_level=importance_level,
        research_value_score=research_value_score,
        daily_heat_score=daily_heat_score,
        confidence=confidence,
        exclude_reason=exclude_reason,
        classification_reason=classification_reason,
        matched_rules=matched_rules,
    )


def first_matching_rule(name: str) -> tuple[str, str, bool] | None:
    rule_groups = [
        ("trading_state", "trading_state_patterns", TRADING_STATE_PATTERNS, True),
        ("market_attribute", "market_attribute_patterns", MARKET_ATTRIBUTE_PATTERNS, True),
        ("company_concept", "company_concept_patterns", COMPANY_CONCEPT_PATTERNS, True),
        ("weak_social_event", "weak_social_event_patterns", WEAK_SOCIAL_EVENT_PATTERNS, True),
        ("generic_policy_event", "generic_policy_event_patterns", GENERIC_POLICY_EVENT_PATTERNS, True),
        ("medical_noise", "medical_noise_patterns", MEDICAL_NOISE_PATTERNS, True),
        ("weak_agri_food", "weak_agri_food_patterns", WEAK_AGRI_FOOD_PATTERNS, True),
        ("weak_service_channel", "weak_service_channel_patterns", WEAK_SERVICE_CHANNEL_PATTERNS, True),
        ("generic_macro_policy", "generic_macro_policy_patterns", GENERIC_MACRO_POLICY_PATTERNS, True),
        ("too_broad_old_theme", "too_broad_old_theme_patterns", TOO_BROAD_OLD_THEME_PATTERNS, True),
        ("municipal_infra", "municipal_infra_patterns", MUNICIPAL_INFRA_PATTERNS, True),
        ("old_digital_hype", "old_digital_hype_patterns", OLD_DIGITAL_HYPE_PATTERNS, True),
        ("oneoff_event_conflict", "oneoff_event_conflict_patterns", ONEOFF_EVENT_CONFLICT_PATTERNS, True),
        ("capital_operation", "capital_operation_patterns", CAPITAL_OPERATION_PATTERNS, True),
        ("industry_theme", "industry_patterns", INDUSTRY_PATTERNS, False),
        ("policy_event", "policy_event_patterns", POLICY_EVENT_PATTERNS, False),
        ("earnings_event", "earnings_event_patterns", EARNINGS_EVENT_PATTERNS, False),
        ("region_theme", "region_patterns", REGION_PATTERNS, False),
    ]
    for classification, rule_name, patterns, is_noise in rule_groups:
        if any(re.search(pattern, name, flags=re.IGNORECASE) for pattern in patterns):
            return classification, rule_name, is_noise
    return None


def score_research_value(classification: str, row: dict[str, Any]) -> int:
    score = CLASSIFICATION_BASE_SCORE.get(classification, 25)
    company_count = to_float(row.get("company_count"))
    if company_count is None:
        score += 5
    elif 3 <= company_count <= 80:
        score += 20
    elif 81 <= company_count <= 160:
        score += 10
    elif company_count < 3:
        score += 3

    drive_event = str(row.get("drive_event", "")).strip()
    if drive_event and drive_event != "--":
        score += 10

    leader_name = str(row.get("leader_name", "")).strip()
    if leader_name and leader_name != "--":
        score += 10

    if (to_float(row.get("change_pct")) or 0) > 1:
        score += 3
    if (to_float(row.get("net_inflow_yi")) or 0) > 0:
        score += 2
    return max(0, min(100, int(score)))


def score_daily_heat(row: dict[str, Any]) -> int:
    score = 0
    change_pct = to_float(row.get("change_pct"))
    if change_pct is not None:
        if change_pct >= 5:
            score += 40
        elif change_pct >= 3:
            score += 32
        elif change_pct >= 1:
            score += 22
        elif change_pct >= 0:
            score += 12

    net_inflow = to_float(row.get("net_inflow_yi"))
    if net_inflow is not None:
        if net_inflow >= 20:
            score += 30
        elif net_inflow >= 5:
            score += 22
        elif net_inflow > 0:
            score += 12

    leader_change = to_float(row.get("leader_change_pct"))
    if leader_change is not None:
        if leader_change >= 10:
            score += 20
        elif leader_change >= 5:
            score += 14
        elif leader_change >= 0:
            score += 8

    company_count = to_float(row.get("company_count"))
    if company_count is not None:
        if 3 <= company_count <= 80:
            score += 10
        elif 81 <= company_count <= 160:
            score += 5
    return max(0, min(100, int(score)))


def decide_keep_status(
    classification: str,
    is_noise: bool,
    research_value_score: int,
    daily_heat_score: int,
) -> str:
    if is_noise or classification in {
        "trading_state",
        "market_attribute",
        "company_concept",
        "weak_social_event",
        "generic_policy_event",
        "medical_noise",
        "weak_agri_food",
        "weak_service_channel",
        "generic_macro_policy",
        "too_broad_old_theme",
        "municipal_infra",
        "old_digital_hype",
        "oneoff_event_conflict",
        "capital_operation",
        "earnings_event",
    }:
        return "exclude"
    if classification in {"unknown", "region_theme"}:
        return "keep" if daily_heat_score >= 65 else "review"
    if research_value_score >= 55:
        return "keep"
    if daily_heat_score >= 65:
        return "keep"
    return "review"


def decide_importance_level(keep_status: str, research_score: int, heat_score: int) -> str:
    if keep_status == "exclude":
        return "noise"
    if research_score >= 75:
        return "core"
    if research_score >= 55:
        return "watch"
    if heat_score >= 65:
        return "hot_event"
    return "review"


def rule_confidence(classification: str) -> float:
    if classification in {
        "trading_state",
        "market_attribute",
        "company_concept",
        "weak_social_event",
        "generic_policy_event",
        "medical_noise",
        "weak_agri_food",
        "weak_service_channel",
        "generic_macro_policy",
        "too_broad_old_theme",
        "municipal_infra",
        "old_digital_hype",
        "oneoff_event_conflict",
        "capital_operation",
        "earnings_event",
        "industry_theme",
    }:
        return 0.85
    if classification in {"policy_event", "earnings_event"}:
        return 0.75
    if classification in {"region_theme", "capital_operation"}:
        return 0.65
    return 0.35


def default_exclude_reason(classification: str) -> str:
    if classification == "trading_state":
        return "交易状态标签，不代表独立产业或事件主线"
    if classification == "market_attribute":
        return "市场属性标签，不代表独立产业或事件主线"
    if classification == "company_concept":
        return "公司或平台沾边概念，不作为稳定板块研究口径"
    if classification == "weak_social_event":
        return "弱主题或社会标签，研究持续性不足"
    if classification == "generic_policy_event":
        return "泛地域或泛政策标签，缺少足够明确的产业主线"
    if classification == "medical_noise":
        return "医疗细碎概念或短期疾病事件，和核心医药板块重复度高"
    if classification == "weak_agri_food":
        return "农林食品弱主题，更多反映商品价格或阶段性供需"
    if classification == "weak_service_channel":
        return "服务、渠道或金融外延概念过泛，研究口径不稳定"
    if classification == "generic_macro_policy":
        return "宏观政策口号过泛，映射到产业和个股的解释力不足"
    if classification == "too_broad_old_theme":
        return "主题过宽或老化，和更清晰的产业主线重复"
    if classification == "municipal_infra":
        return "市政基建或环保治理口径偏工程化，独立交易解释力不足"
    if classification == "old_digital_hype":
        return "旧数字经济炒作概念，已泛化或和核心科技主线重复"
    if classification == "oneoff_event_conflict":
        return "一次性事件、重组或地缘冲突标签，不适合作为稳定板块口径"
    if classification == "capital_operation":
        return "资本运作标签过泛，不作为板块研究口径"
    if classification == "earnings_event":
        return "财报事件或业绩状态标签，不作为板块研究口径"
    return "规则判定为噪声板块"


def build_classification_reason(
    name: str,
    classification: str,
    keep_status: str,
    row: dict[str, Any],
    matched_rules: list[str],
) -> str:
    parts = [f"{name} classified as {classification}", f"status={keep_status}"]
    if matched_rules:
        parts.append("rules=" + "|".join(matched_rules))
    company_count = row.get("company_count", "")
    if company_count not in ("", None):
        parts.append(f"company_count={company_count}")
    change_pct = row.get("change_pct", "")
    if change_pct not in ("", None):
        parts.append(f"change_pct={change_pct}")
    net_inflow = row.get("net_inflow_yi", "")
    if net_inflow not in ("", None):
        parts.append(f"net_inflow_yi={net_inflow}")
    return "; ".join(parts)


def to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value).replace(",", "").replace("%", ""))
    except ValueError:
        return None


def read_csv_rows(path: str | Path) -> list[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_csv_rows(path: str | Path, rows: list[dict[str, Any]], fields: list[str]) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})
    return str(path)


def clean_ths_concept_board_csv(
    input_csv: str | Path | None = None,
    trade_date: str | None = None,
    output_root: str | Path = "outputs",
    period: str = "realtime",
) -> dict[str, Any]:
    trade_date = normalize_trade_date(trade_date)
    output_dir = ths_concept_board_output_dir(output_root, trade_date)
    input_path = Path(input_csv) if input_csv else output_dir / f"ths_concept_boards_{period}.csv"
    rows = read_csv_rows(input_path)
    cleaned_rows = clean_concept_board_rows(rows)
    remove_legacy_outputs(output_dir, period)

    original_fields = list(rows[0].keys()) if rows else []
    fields = original_fields + [field for field in CLEANED_CSV_FIELDS if field not in original_fields]

    final_rows = [row for row in cleaned_rows if row.get("keep_status") != "exclude"]
    deleted_rows = [row for row in cleaned_rows if row.get("keep_status") == "exclude"]
    keep_count = sum(1 for row in cleaned_rows if row.get("keep_status") == "keep")
    review_count = sum(1 for row in cleaned_rows if row.get("keep_status") == "review")

    final_file = write_csv_rows(output_dir / f"ths_concept_boards_{period}_final.csv", final_rows, fields)
    deleted_file = write_csv_rows(output_dir / f"ths_concept_boards_{period}_deleted.csv", deleted_rows, fields)

    manifest = {
        "package": "ths_concept_board_cleaning",
        "cleaning_version": CLEANING_VERSION,
        "trade_date": trade_date,
        "period": period,
        "input_csv": str(input_path),
        "row_count": len(rows),
        "final_count": len(final_rows),
        "deleted_count": len(deleted_rows),
        "keep_count": keep_count,
        "review_count": review_count,
        "csv_files": {
            "final": final_file,
            "deleted": deleted_file,
        },
        "rule_doc": "docs/concept_board_cleaning_rules.md",
        "note": "清洗过程不修改 concept_name；只输出最终结果和删除记录两个 CSV。",
        "classification_counts": count_by_field(cleaned_rows, "classification"),
        "keep_status_counts": count_by_field(cleaned_rows, "keep_status"),
    }
    manifest_file = output_dir / f"ths_concept_boards_{period}_cleaning_manifest.json"
    write_json(manifest_file, manifest)
    return {"manifest": {**manifest, "manifest_file": str(manifest_file)}, "rows": cleaned_rows}


def remove_legacy_outputs(output_dir: Path, period: str) -> None:
    legacy_names = [
        f"ths_concept_boards_{period}_clean.csv",
        f"ths_concept_boards_{period}_review.csv",
        f"ths_concept_boards_{period}_excluded.csv",
        f"ths_concept_boards_{period}_classified_all.csv",
    ]
    for name in legacy_names:
        path = output_dir / name
        if path.exists():
            path.unlink()


def count_by_field(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get(field, ""))
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: item[0]))
