#!/usr/bin/env python3
"""
Scrape chapters 324-341 of novel 89920 from 69shuba.com using the
Shuba69Origin plugin (modelled on the gptwntranslator origin API).

URL reference: https://www.69shuba.com/txt/89920/40880974

Usage:
    cd scraper/
    pip install -r requirements.txt
    python scrape_chapters.py

Output:
    output/chapters/chapter_NNNN.txt  – raw Chinese text, one file per chapter
    output/chapters/summary.json      – metadata for all scraped chapters
"""

import json
import os
import sys
import time

# Allow running from any working directory
sys.path.insert(0, os.path.dirname(__file__))
from shuba69_origin import Shuba69Origin  # noqa: E402

NOVEL_ID = "89920"
START_CHAPTER = 324
END_CHAPTER = 341
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output", "chapters")
DELAY_SECONDS = 1.0   # polite pause between requests


def main() -> None:
    origin = Shuba69Origin()

    print(f"Fetching chapter list for novel {NOVEL_ID} from {origin.location} …")
    try:
        all_chapters = origin.get_chapter_list(NOVEL_ID)
    except Exception as exc:
        print(f"ERROR: Could not fetch chapter list: {exc}")
        sys.exit(1)

    if not all_chapters:
        print("ERROR: Chapter list is empty. The page structure may have changed.")
        sys.exit(1)

    print(f"Found {len(all_chapters)} chapters total.")

    targets = [c for c in all_chapters if START_CHAPTER <= c["number"] <= END_CHAPTER]
    if not targets:
        print(
            f"ERROR: No chapters found in range {START_CHAPTER}–{END_CHAPTER} "
            f"(novel only has {len(all_chapters)} chapters listed)."
        )
        sys.exit(1)

    print(f"Scraping {len(targets)} chapters ({START_CHAPTER}–{END_CHAPTER}) …\n")
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    results = []
    for info in targets:
        num = info["number"]
        print(f"  [{num:>3}/{END_CHAPTER}] {info['title']}", end=" … ", flush=True)
        try:
            data = origin.get_chapter_content(NOVEL_ID, info["chapter_id"])
            data["chapter_number"] = num

            out_path = os.path.join(OUTPUT_DIR, f"chapter_{num:04d}.txt")
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(f"Chapter {num}: {data['title']}\n")
                f.write("=" * 60 + "\n\n")
                f.write(data["content"])

            results.append(data)
            print("OK")
        except Exception as exc:
            print(f"FAILED ({exc})")
            results.append({
                "chapter_number": num,
                "chapter_id": info["chapter_id"],
                "title": info["title"],
                "error": str(exc),
            })

        time.sleep(DELAY_SECONDS)

    summary_path = os.path.join(OUTPUT_DIR, "summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    ok = sum(1 for r in results if "content" in r and r["content"])
    failed = len(results) - ok
    print(f"\nFinished: {ok} OK, {failed} failed.")
    print(f"Files saved to: {os.path.abspath(OUTPUT_DIR)}/")
    print(f"Metadata:       {summary_path}")


if __name__ == "__main__":
    main()
