"""Fetch public source documents and small archives for the real-graph study."""

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
import json
from pathlib import Path
import re
from typing import cast
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from run_real_graph_benchmarks import GALLERY_DATA

AQUANET_COMMIT = "6144d6154c570e1044b41a2453830f04aa3a6b90"
NETZ_FAMILIES = {
    "7th_graders": "social nominations",
    "accounting_firm": "workplace interaction",
    "ant_dominance": "animal dominance",
    "bank_wiring_room": "workplace interaction",
    "bks_interactions": "animal interaction",
    "bnlearn": "Bayesian benchmark model",
    "college_freshmen": "social nominations",
    "dining_table": "social nominations",
    "dutch_classrooms": "social nominations",
    "dutch_school": "social nominations",
    "foodweb_ulanowicz": "ecosystem carbon flows",
    "freshmen": "social nominations",
    "galesburg_physicians": "medical advice",
    "gd2006_java": "drawing contest data",
    "gd2006_world_cup": "drawing contest data",
    "hens": "animal dominance",
    "high_tech_company": "workplace interaction",
    "highschool": "social nominations",
    "iscas89_circuits": "circuit benchmark",
    "itc99": "circuit benchmark",
    "iwdb": "ecological interaction",
    "kapferer_tailor": "workplace interaction",
    "garfield_citations": "citation",
    "law_firm": "workplace interaction",
    "macaques": "animal dominance",
    "macaque_visual_cortex": "neural connectivity",
    "new_guinea_tribes": "intergroup relations",
    "prison_gagnon": "social nominations",
    "sanak_food_webs": "food web",
    "sawmill": "workplace interaction",
    "soccer_passing": "sports passing",
    "software_callgraphs": "software call graph",
    "software_dependencies": "software dependency",
    "strayer_preschool": "social interaction",
    "strayer_rhesus_macaques": "animal dominance",
    "student_government": "social nominations",
    "thurman_office": "workplace interaction",
    "wolfe_primates": "animal interaction",
    "dutch_criticism": "citation",
    "isle_of_man_genealogy": "genealogy",
    "mcgrew_preschool": "social interaction",
    "moreno_sheep": "animal dominance",
    "flying_teams": "workplace interaction",
    "residence_hall": "social interaction",
    "cross_parker": "workplace interaction",
    "colobus_monkeys": "animal interaction",
    "howler_monkeys": "animal interaction",
    "rhesus_monkey": "animal interaction",
    "dutch_elite": "organizational relations",
    "student_cooperation": "social interaction",
    "windsurfers": "social interaction",
    "gelada_baboons": "animal interaction",
    "ragusa_genealogy": "genealogy",
    "cambrian_food_webs": "reconstructed food web",
}


def fetch(url, path):
    if not path.exists():
        request = Request(url, headers={"User-Agent": "VDSLab graph drawing research"})
        with urlopen(request, timeout=25) as response:
            data = response.read(15_000_001)
        if len(data) > 15_000_000:
            raise ValueError("download exceeds limit")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    return path.read_bytes()


def gallery(cache, name):
    page = f"https://graphviz.org/Gallery/directed/{name}.html"
    html = fetch(page, cache / "gallery" / f"{name}.html").decode()
    match = re.search(r'<a href="([^"]+)"[^>]*>Input \.gv File</a>', html)
    href = cast(re.Match[str], match).group(1)
    url = urljoin(page, href)
    if not url.startswith("https://graphviz.org/Gallery/directed/"):
        raise ValueError(url)
    fetch(url, cache / "gallery" / f"{name}.dot")
    (cache / "gallery" / f"{name}.url").write_text(url)


def list_netz(cache, family, kind):
    page = f"https://networks.skewed.de/net/{family}"
    html = fetch(page, cache / "netz" / f"{family}.html").decode()
    records = []
    pieces = re.split(r'<tr id="([^"]+)">', html)[1:]
    if not pieces:
        raise ValueError("no network rows")
    for name, body in zip(pieces[::2], pieces[1::2], strict=True):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", body, re.S)
        n, m = (int(cells[i].strip().replace(",", "")) for i in (1, 2))
        directed = cells[11].strip() == "Directed"
        href = re.search(r'href="([^"]+\.csv\.zip)"', body)
        if href is None:
            continue
        download = urljoin(page, href.group(1))
        if not download.startswith(f"https://networks.skewed.de/net/{family}/files/"):
            raise ValueError(download)
        records.append(
            dict(
                family=family,
                name=name,
                kind=kind,
                n=n,
                m=m,
                directed=directed,
                url=f"{page}#{name}",
                download=download,
                filename=f"{family}--{name}.csv.zip",
            )
        )
    return records


def download_netz(cache, row):
    if not row["directed"]:
        return "undirected"
    # A loose catalog-level guard avoids large files, before applying the post-cleaning screen.
    if not 6 <= row["n"] <= 75 or row["m"] > max(220, 4 * row["n"]):
        return "catalog_size_or_load"
    try:
        fetch(row["download"], cache / "netz" / row["filename"])
    except (OSError, ValueError) as error:
        return f"download_failure: {error}"
    return "downloaded"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    cache = args.cache
    cache.mkdir(parents=True, exist_ok=True)
    # The initially fetched archive used the main ref and embedded this commit in its comment.
    fetch(
        f"https://codeload.github.com/davtorre/AquaNet/zip/{AQUANET_COMMIT}",
        cache / "aquanet.zip",
    )
    rows, errors = [], {}
    with ThreadPoolExecutor(12) as pool:
        calls: dict[str, Future[list[dict] | None]] = {
            name: pool.submit(gallery, cache, name) for name in GALLERY_DATA
        }
        calls.update(
            {
                name: pool.submit(list_netz, cache, name, kind)
                for name, kind in NETZ_FAMILIES.items()
            }
        )
        for name, future in calls.items():
            try:
                value = future.result()
                if value:
                    rows.extend(value)
            except (OSError, ValueError, AttributeError) as error:
                errors[name] = f"{type(error).__name__}: {error}"
        for row, status in zip(
            rows, pool.map(lambda r: download_netz(cache, r), rows), strict=True
        ):
            row["status"] = status
    (cache / "netz_manifest.json").write_text(json.dumps(rows, indent=2) + "\n")
    (cache / "fetch_errors.json").write_text(json.dumps(errors, indent=2) + "\n")
    print(
        f"{len(rows)} catalog entries, {sum(r['status'] == 'downloaded' for r in rows)} downloaded"
    )
    print(errors)


if __name__ == "__main__":
    main()
