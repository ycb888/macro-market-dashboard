"""Keep the published source digest available when a translation fails validation."""

from decimal import Decimal
import re
import unicodedata


TRANSLATION_VERSION = 3
HAN = r"[\u3400-\u9fff]"
NUMBER = r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?"
PERCENT = r"\s*(?:%|percent\b|per cent\b)"
BASIS_POINTS = r"\s*(?:basis points?\b|bps?\b|(?:个)?基点)"
NAMES = {
    "treasuries": r"美债|美国国债|美国公债|美国政府债券",
    "treasury yields?": r"国债收益率|美债收益率|美债利率",
    "yield curve": r"收益率曲线|利率曲线",
    "market makers?": r"做市商|造市商",
    "quants?": r"量化",
    "futures": r"期货|期指",
    "nvidia": r"nvidia|英伟达",
    "nasdaq": r"nasdaq|纳斯达克",
    "opec": r"opec|欧佩克",
    "brent": r"brent|布伦特",
    "wti": r"wti|西[得德]克[萨薩]斯",
    "hormuz": r"hormuz|霍尔[木穆]兹",
    "federal reserve": r"federal reserve|美联储|联邦储备",
}


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("−", "-").replace("▁", "").strip()


def figures(text, suffix=""):
    pattern = rf"(?<!\d)({NUMBER}){suffix}"
    return {Decimal(number.replace(",", "")) for number in re.findall(pattern, text.casefold())}


def acceptable_translation(source, translated):
    if not translated:
        return False
    source, translated = normalized(source), normalized(translated)
    if not re.search(HAN, translated) or len(translated) > 250 or translated.endswith((",", "，", "、", ":", "：", "…")):
        return False
    if re.search(r"股票滑动|国库就像|避风港资产|粘滞通货膨胀|美国的国库|米尔德冬季|股市幻灯片|技术重股|市场制造者", translated):
        return False
    # Reject reversed moves in simple, single-direction reports.
    up = re.search(r"\b(rose|rallied|climbed|advanced|gained|surged)\b", source, re.I)
    down = re.search(r"\b(fell|dropped|declined|slid|tumbled|plunged)\b", source, re.I)
    if up and not down and re.search("下跌|大跌|暴跌", translated) and not re.search("涨|升|反弹", translated):
        return False
    if down and not up and re.search("上涨|大涨|暴涨", translated) and not re.search("跌|降|下滑", translated):
        return False
    for char in translated:
        if char.isalpha() and not re.fullmatch(HAN, char) and "LATIN" not in unicodedata.name(char, ""):
            return False
    if re.search(rf"({HAN}{{2,10}})(?:[，。,. ]*\1){{2,}}", translated):
        return False
    if re.search(r"([,.，。!?！？])\1{2,}", translated):
        return False
    for unit in ("", PERCENT, BASIS_POINTS):
        if figures(source, unit) != figures(translated, unit):
            return False
    if re.search(r"\$|\bUSD\b|\bU\.S\. dollars\b", source, re.I) and not re.search(r"\$|美元|\bUSD\b", translated, re.I):
        return False
    for name, alternatives in NAMES.items():
        if re.search(rf"\b{name}\b", source, re.I) and not re.search(alternatives, translated, re.I):
            return False
    return True


def clean_translation(source, output):
    output = normalized(output)
    output = output.replace("避风港资产", "避险资产").replace("粘滞通货膨胀", "顽固通胀")
    if re.search(r"\bTreasuries\b", source, re.I):
        output = output.replace("美国的国库", "美国国债").replace("美国国库券", "美国国债")
    if re.search(r"\bbank of canada\b", source, re.I):
        output = output.replace("加拿大银行", "加拿大央行")
    if re.search(r"\b(?:stock|equity)(?: index)? futures\b", source, re.I):
        output = output.replace("股票期货", "股指期货")
    output = output.replace("联邦开放市场委员会", "联邦公开市场委员会")
    output = re.sub(r"(?<=[\u3400-\u9fff])([将已在的])\1", r"\1", output)
    output = re.sub(r"(?<!\d),(?=[\u3400-\u9fff])", "，", output)
    return output
