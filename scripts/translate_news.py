#!/usr/bin/env python3
"""Translate public news digests on the runner, without an API credential."""

import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

from news_quality import TRANSLATION_VERSION, acceptable_translation, clean_translation


MODEL_ARCHIVES = (
    (
        "https://raw.githubusercontent.com/ycb888/macro-market-dashboard/9da10691d386b746e01195114171df092b24338b/argos-en-zh-1.9-core.zip",
        "eac4cf8a4711ff3b517ec726a67f8e46203e6ac996869d6533bc36106f58d491",
    ),
    (
        "https://argos-net.com/v1/translate-en_zh-1_9.argosmodel",
        "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab",
    ),
)
MODEL_ROOT = "translate-en_zh-1_9"
MODEL_FILES = ("sentencepiece.model", "model/model.bin", "model/config.json", "model/shared_vocabulary.json")


def model_directory(cache):
    directory = cache / MODEL_ROOT
    if all((directory / name).is_file() for name in MODEL_FILES):
        return directory

    for url, digest in MODEL_ARCHIVES:
        try:
            request = Request(url, headers={"User-Agent": "MacroMarketDashboard/1.0"})
            with urlopen(request, timeout=45) as response:
                payload = response.read(80_000_001)
        except OSError as exc:
            print(f"Translation model source unavailable: {exc}")
            continue
        if len(payload) <= 80_000_000 and sha256(payload).hexdigest() == digest:
            break
        print("Translation model archive failed integrity validation.")
    else:
        raise RuntimeError("No verified translation model archive was available")
    with ZipFile(io.BytesIO(payload)) as archive:
        for name in MODEL_FILES:
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(path.suffix + ".tmp")
            temp.write_bytes(archive.read(f"{MODEL_ROOT}/{name}"))
            temp.replace(path)
    return directory


def translate_pending(snapshot, directory):
    import ctranslate2
    import sentencepiece

    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(directory / "sentencepiece.model"))
    model = ctranslate2.Translator(str(directory / "model"), device="cpu", compute_type="int8", intra_threads=2)
    pending = [
        item for item in snapshot["items"]
        if item.get("facts") and not item.get("facts_zh") and item.get("translation_version") != TRANSLATION_VERSION
    ]
    accepted = 0
    for start in range(0, len(pending), 8):
        batch = pending[start:start + 8]
        inputs = tokenizer.encode([item["facts"] for item in batch], out_type=str)
        results = model.translate_batch(inputs, beam_size=4, no_repeat_ngram_size=4, max_decoding_length=150)
        for item, result in zip(batch, results):
            text = clean_translation(item["facts"], tokenizer.decode(result.hypotheses[0]))
            if acceptable_translation(item["facts"], text):
                item["facts_zh"] = text
                accepted += 1
            item["translation_version"] = TRANSLATION_VERSION
    return accepted, len(pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--cache-dir", type=Path, default=Path(".model-cache"))
    options = parser.parse_args()
    snapshot = json.loads(options.input.read_text(encoding="utf-8"))
    if not any(item.get("facts") and not item.get("facts_zh") and item.get("translation_version") != TRANSLATION_VERSION
               for item in snapshot["items"]):
        return
    translated, pending = translate_pending(snapshot, model_directory(options.cache_dir))
    temp = options.input.with_suffix(".tmp")
    temp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(options.input)
    print(f"Chinese summaries validated: {translated}/{pending}")


if __name__ == "__main__":
    main()
