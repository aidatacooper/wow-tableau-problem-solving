"""Reconcile official Tableau challenges, Donna references and local evidence."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .challenge_sources import DONNA, decode, encode, fetch, key
else:
    from challenge_sources import DONNA, decode, encode, fetch, key

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "challenges/snapshot"
PRIORITY = ("accepted", "verified", "historical", "excluded", "blocked", "partial", "unlisted")
FIELDS = (
    "post_id",
    "date",
    "title",
    "official",
    "status",
    "records",
    "donna",
    "public_views",
    "match",
)
REVIEW = ("source", "reference", "reason")
NON_TASK = re.compile(r"^(?:solution\b|call for\b)|\bsolution\s*$", re.I)


def read(path):
    return json.loads(path.read_bytes())


def audit_status(row):
    """Require a complete, hash-bound review before promoting a challenge."""
    def digest(value):
        return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))

    cloud = row.get("cloud")
    images = row.get("screenshots_sha256")
    if (
        row.get("scope") != "full"
        or row.get("functional") != "pass"
        or row.get("xsd") != "pass"
        or row.get("desktop") != "LOADED"
        or not digest(row.get("workbook_sha256"))
        or not isinstance(cloud, list) or not cloud
        or not isinstance(images, dict) or not images
        or not all(digest(value) for value in images.values())
    ):
        return "partial"
    for view in cloud:
        if (
            not isinstance(view, dict)
            or not digest(view.get("png"))
            or not digest(view.get("csv"))
            or view.get("repeat") != view["png"]
        ):
            return "partial"
    return "accepted"


def reviewed_cases():
    rows = read(ROOT / "benchmarks/strict-40/index.json")
    by_id = {}
    for row in rows:
        cid = row["case_id"]
        if cid in by_id:
            raise ValueError(f"Duplicate reviewed case {cid}")
        by_id[cid] = row
    return by_id


def evidence(extra=()):
    """Keep the independent acceptance scopes intact. Never infer a pass from a file."""
    reviewed = reviewed_cases()
    archive = {p["file"]: p["link"] for p in read(ROOT / "index.json")["posts"]}
    for path in [ROOT / "usage/case-index.json", *extra]:
        for case in read(path)["cases"]:
            src = case["source"]
            article = src.get("article") or {}
            blog = article.get("url") or archive.get(Path(article.get("path") or "").name)
            state = case["functional_status"]
            if state == "replicated":
                state = case.get("verification_status")
                if state not in ("verified", "historical"):
                    state = "partial"
            if state not in ("verified", "historical", "blocked"):
                state = "partial"
            cid = case["case_id"]
            if cid not in reviewed:
                yield cid, src.get("challenge") or {}, state, blog
            else:
                # Preserve the blog link for the Donna join on this same case.
                reviewed[cid]["blog"] = blog or reviewed[cid].get("blog")
    for cid, row in reviewed.items():
        yield (
            cid,
            {"url": row["challenge"], "wordpress_post_id": row["wordpress_post_id"]},
            audit_status(row),
            row.get("blog"),
        )
    for cid, row in read(ROOT / "benchmarks/wow-133/index.json").items():
        checked = row["review"] == "passed" and row.get("reviewed_twbx_sha256")
        status = "accepted" if checked else "excluded" if row["review"] == "excluded" else "partial"
        yield cid, {"url": row["challenge"]}, status, None
    for path in sorted((ROOT / "benchmarks").glob("*/acceptance.json")):
        row = read(path)
        passed = (
            row.get("functional") == "pass"
            and row.get("xsd") == "pass"
            and row.get("workbook_sha256")
            and row.get("desktop") == "LOADED"
            and row.get("cloud_export_sha256")
            and row.get("screenshots_sha256")
        )
        yield (
            row["case"],
            {"url": row.get("challenge"), "wordpress_post_id": row.get("wordpress_post_id")},
            ("accepted" if passed else "partial"),
            None,
        )


def reconcile(raw, mappings, records):
    official = {}
    review = []
    for row in raw:
        if row["source"] != "wow" or str(row["id"]) in mappings["exclude"]:
            continue
        if NON_TASK.search(row["title"]):
            review.append(("wow", row["url"], "possible non-challenge"))
            continue
        official[row["id"]] = row
    by_path = {key(row["url"]): i for i, row in official.items()}
    for name, target in mappings["case"].items():
        if target not in official:
            raise ValueError(f"Unresolved mapping for {name}: {target}")
    cases, blogs, assigned = defaultdict(set), defaultdict(list), defaultdict(set)
    for name, challenge, state, blog in records:
        post_id = challenge.get("wordpress_post_id")
        direct = by_path.get(key(challenge.get("url")))
        override = mappings["case"].get(name)
        if not override and post_id in official and direct and direct != post_id:
            review.append(("case", name, "official ID and URL conflict"))
            continue
        match = override or direct or post_id
        if match not in official:
            review.append(("case", name, "unresolved official record"))
            continue
        if post_id and post_id != match:
            review.append(("case", name, f"stale WordPress ID {post_id}, matched URL {match}"))
        cases[match].add((name, state))
        if key(blog, DONNA):
            assigned[key(blog, DONNA)].add(match)

    for article in sorted(raw, key=lambda a: a["id"]):
        if article["source"] != "donna" or article["id"] in mappings["non_challenge"]:
            continue
        ref = str(article["id"])
        url = article["url"]
        if ref in mappings["review"]:
            review.append(("donna", url, mappings["review"][ref]))
            continue
        links = {
            by_path[p]
            for link in article["refs"]
            if (p := re.sub(r"^\d{4}/\d\d/\d\d/", "", link)) in by_path
        }
        known = assigned[key(url, DONNA)]
        if ref in mappings["donna"]:
            target, basis = mappings["donna"][ref], "reviewed"
        elif len(links | known) == 1:
            target = next(iter(links | known))
            basis = "case" if known else "link"
            delta = date.fromisoformat(article["date"]) - date.fromisoformat(
                official[target]["date"]
            )
            if not known and abs(delta.days) > 45:
                review.append(("donna", url, "unconfirmed older challenge link"))
                continue
        else:
            review.append(
                (
                    "donna",
                    url,
                    "ambiguous references" if links or known else "no official reference",
                )
            )
            continue
        if target not in official:
            raise ValueError(f"Unknown official ID {target} for Donna post {ref}")
        blogs[target].append((article, basis))

    result = []
    for i, row in sorted(official.items(), key=lambda kv: (kv[1]["date"], kv[0]), reverse=True):
        states = {state for name, state in cases[i]}
        state = next((s for s in PRIORITY if s in states), "unlisted")
        if len(states) > 1:
            review.append(("case", row["url"], "multiple records: " + ", ".join(sorted(states))))
        result.append(
            dict(
                post_id=i,
                date=row["date"],
                title=row["title"],
                official=row["url"],
                status=state,
                records=" | ".join(f"{name}={status}" for name, status in sorted(cases[i])),
                donna=" | ".join(item["url"] for item, _ in blogs[i]),
                public_views=" | ".join(
                    sorted({view for item, _ in blogs[i] for view in item["views"]})
                ),
                match=" | ".join(basis for _, basis in blogs[i]),
            )
        )
    return result, sorted(set(review))


def csv_text(fields, rows):
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow("'" + str(v) if re.match(r"^\s*[=+@-]", str(v)) else v for v in row)
    return "\ufeff" + stream.getvalue()


def delta(old, current):
    """Refuse to lose existing rows on network or category regressions."""
    index = {(r["source"], r["id"]): r for r in old}
    fresh = {(r["source"], r["id"]): r for r in current}
    removed = index.keys() - fresh.keys()
    if removed:
        raise ValueError(
            f"Missing posts, review before replacing the snapshot: {sorted(removed)[:10]}"
        )
    return [
        ("new" if k not in index else "updated", k[0], k[1], v["url"])
        for k, v in sorted(fresh.items())
        if index.get(k) != v
    ]


def files(raw, rows, checks):
    counts = Counter(r["status"] for r in rows)
    linked = sum(bool(row["donna"]) for row in rows)
    todo = [r for r in rows if r["status"] in ("unlisted", "partial")]
    n_blog = sum(r["source"] == "donna" for r in raw)
    summary = [
        "# Tableau challenges / Tableau 挑战",
        "",
        f"官网 {len(rows)} 题，Donna 博客 {n_blog} 篇，其中 {linked} 道题有关联文章。",
        f"仓库有记录 {len(rows) - counts['unlisted']} 题，未收录 {counts['unlisted']} 题。",
        "",
        "[全部题目](challenges.csv) · [待解及待补](backlog.csv) · [来源待核对](review.csv)",
        "",
        "按官网文章 ID 去重。验收结果沿用各自批次的口径。",
        "",
        "| 状态 | 题数 |",
        "| --- | ---: |",
        *[f"| {s} | {counts[s]} |" for s in PRIORITY],
        "",
        "## 最近发布",
        "",
        "| 发布日期 | 官网题目 | Donna | 仓库状态 |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows[:12]:
        title = re.sub(r"[^a-zA-Z0-9 ’?.,:#–-]", " ", row["title"])
        donna = "[参考](" + row["donna"].split(" | ")[0] + ")" if row["donna"] else "—"
        summary.append(
            f"| {row['date']} | [{title}]({row['official']}) | {donna} | {row['status']} |"
        )
    return {
        "sources.jsonl": encode(raw),
        "challenges.csv": csv_text(FIELDS, (r.values() for r in rows)),
        "backlog.csv": csv_text(FIELDS, (r.values() for r in todo)),
        "review.csv": csv_text(REVIEW, checks),
        "README.md": "\n".join(summary) + "\n",
    }


def write_outputs(folder, content):
    folder.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=folder) as tmp:
        for name, text in content.items():
            (Path(tmp) / name).write_bytes(text.encode())
        for name in content:
            (Path(tmp) / name).replace(folder / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", type=Path, metavar="SOURCES_JSONL")
    parser.add_argument("--out", type=Path, default=ROOT / "scratch/challenges")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--case-index", action="append", type=Path, default=[])
    args = parser.parse_args()
    previous = args.out / "sources.jsonl"
    baseline = args.baseline or (previous if previous.exists() else SNAPSHOT / "sources.jsonl")
    old = decode(baseline)
    raw = decode(args.offline) if args.offline else fetch("wow") + fetch("donna")
    updates = delta(old, raw)
    rows, checks = reconcile(
        raw, read(ROOT / "challenges/mappings.json"), evidence(args.case_index)
    )
    content = files(raw, rows, checks)
    write_outputs(args.out, content)
    print(content["README.md"].split("## ")[0])
    print(f"Source changes: {len(updates)}")
    for kind, source, post, url in updates:
        print(f"- {kind} {source} {post} {url}")


if __name__ == "__main__":
    main()
