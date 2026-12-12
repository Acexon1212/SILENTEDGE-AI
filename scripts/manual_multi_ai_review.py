"""Prepare and compare manual GPT/Claude/Gemini research reviews."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from silent_edge_ai.manual_multi_ai_review import (
    build_review_packet,
    load_json,
    save_comparison,
    write_review_kit,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="Create the shared packet and reviewer prompts")
    prepare.add_argument("--input", required=True, help="JSON file containing symbol, as_of, evidence and optional source_metadata")
    prepare.add_argument("--out", required=True, help="Output directory for packet, prompts and response templates")

    compare = subparsers.add_parser("compare", help="Validate submitted reviewer JSON files and render a comparison")
    compare.add_argument("--packet", required=True, help="Frozen review_packet.json")
    compare.add_argument("--reviews", nargs="+", required=True, help="One or more completed reviewer JSON files")
    compare.add_argument("--out", required=True, help="Output directory for comparison.json and comparison.md")

    args = parser.parse_args()
    if args.command == "prepare":
        source = load_json(args.input)
        packet = build_review_packet(
            source["evidence"],
            symbol=source["symbol"],
            as_of=source["as_of"],
            source_metadata=source.get("source_metadata"),
        )
        output = write_review_kit(packet, args.out)
        print(f"Review kit created: {output}")
        print(f"Packet ID: {packet['packet_id']}")
        print("Copy each provider prompt into that model manually; no API calls are made.")
    else:
        report = save_comparison(args.packet, args.reviews, args.out)
        print(f"Comparison report created: {report}")


if __name__ == "__main__":
    main()
