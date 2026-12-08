"""Keep the published source digest available when a translation fails validation."""

from decimal import Decimal
import re
import unicodedata


TRANSLATION_VERSION = 2
HAN = r"[\u3400-\u9fff]"
NUMBER = r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?"
PERCENT = r"\s*(?:%|percent\b|per cent\b)"
BASIS_POINTS = r"\s*(?:basis points?\b|bps?\b|(?:个)?基点)"
NAMES = {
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
    if re.search(r"\bbank of canada\b", source, re.I):
        output = output.replace("加拿大银行", "加拿大央行")
    if re.search(r"\b(?:stock|equity)(?: index)? futures\b", source, re.I):
        output = output.replace("股票期货", "股指期货")
    output = output.replace("联邦开放市场委员会", "联邦公开市场委员会")
    output = re.sub(r"(?<=[\u3400-\u9fff])([将已在的])\1", r"\1", output)
    output = re.sub(r"(?<!\d),(?=[\u3400-\u9fff])", "，", output)
    return output
