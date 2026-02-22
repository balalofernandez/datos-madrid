#!/usr/bin/env python3
"""
Download Madrid open data for traffic, pedestrian, and bicycle counts.

Fetches RDF catalogs from datos.madrid.es, deduplicates formats
(preferring CSV), and organizes files into:
    data/trafico/aforos-trafico-permanentes/{year}/
    data/trafico/aforos-no-permanentes/{year}/
    data/bicicletas/{year}/
    data/peatones/{year}/
"""

import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent / "data"

# Remote RDF catalog URLs
DATASETS = {
    "peatones-bicicletas": "https://datos.madrid.es/dataset/300321-0-aforos-peatones-bicicletas.rdf",
    "trafico-permanentes": "https://datos.madrid.es/dataset/300233-0-aforo-trafico-permanentes.rdf",
    "trafico-no-permanentes": "https://datos.madrid.es/dataset/300209-0-aforos-no-permanentes.rdf",
}

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DCAT_NS = "http://www.w3.org/ns/dcat#"
DCT_NS = "http://purl.org/dc/terms/"
NS = {"rdf": RDF_NS, "dcat": DCAT_NS, "dct": DCT_NS}

FORMAT_PRIORITY = {"CSV": 1, "JSON": 2, "XLSX": 3, "KML": 4, "PDF": 99}
FORMAT_EXT = {"CSV": ".csv", "JSON": ".json", "XLSX": ".xlsx", "KML": ".kml"}


def detect_format(format_url, media_url, access_url):
    for url in (format_url, media_url, access_url):
        if not url:
            continue
        u = url.upper()
        if "CSV" in u:
            return "CSV"
        if "JSON" in u:
            return "JSON"
        if "XLSX" in u or "SPREADSHEET" in u:
            return "XLSX"
        if "KML" in u:
            return "KML"
        if "PDF" in u:
            return "PDF"
    return "UNKNOWN"


def extract_year(text):
    m = re.search(r"(\d{4})", text)
    return m.group(1) if m else None


def group_key(description):
    """Key to identify the same data across different formats."""
    year = extract_year(description)
    if not year:
        return description
    return description[description.find(year):].strip()


def download_rdf(url):
    """Download an RDF catalog and return parsed ElementTree root."""
    print(f"  Fetching catalog: {url}")
    with tempfile.NamedTemporaryFile(suffix=".rdf", delete=False) as tmp:
        result = subprocess.run(
            ["curl", "-L", "-s", "-o", tmp.name, url],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Failed to fetch {url}: {result.stderr}")
        tree = ET.parse(tmp.name)
        os.unlink(tmp.name)
        return tree.getroot()


def parse_distributions(root):
    """Extract all distributions from an RDF catalog."""
    distributions = []
    for dist in root.iter(f"{{{DCAT_NS}}}Distribution"):
        title_el = dist.find("dct:title", NS)
        desc_el = dist.find("dct:description", NS)
        format_el = dist.find("dct:format", NS)
        access_el = dist.find("dcat:accessURL", NS)
        media_el = dist.find(f"{{{DCAT_NS}}}mediaType")

        title = title_el.text if title_el is not None else ""
        desc = desc_el.text if desc_el is not None else ""
        format_url = (format_el.get(f"{{{RDF_NS}}}resource", "") if format_el is not None else "")
        access_url = (access_el.get(f"{{{RDF_NS}}}resource", "") if access_el is not None else "")
        media_url = (media_el.get(f"{{{RDF_NS}}}resource", "") if media_el is not None else "")

        fmt = detect_format(format_url, media_url, access_url)
        distributions.append({
            "title": title,
            "description": desc,
            "format": fmt,
            "url": access_url,
            "year": extract_year(desc),
            "group_key": group_key(desc),
        })
    return distributions


def deduplicate(distributions):
    """Keep one format per logical dataset, preferring CSV."""
    groups = defaultdict(list)
    for d in distributions:
        groups[d["group_key"]].append(d)

    selected = []
    for key, items in groups.items():
        items.sort(key=lambda x: FORMAT_PRIORITY.get(x["format"], 50))
        best = items[0]
        if best["format"] in ("PDF", "UNKNOWN"):
            continue
        selected.append(best)
        skipped = [i["format"] for i in items[1:]]
        if skipped:
            print(f"    Keeping {best['format']} for '{key}', skipping {skipped}")
    return selected


def download_file(url, dest):
    """Download a single file. Skip if already present."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        print(f"    Already exists: {dest.name}")
        return True
    print(f"    Downloading: {dest.name}")
    result = subprocess.run(
        ["curl", "-L", "-s", "-o", str(dest), url],
        capture_output=True, text=True, timeout=300,
    )
    if result.returncode != 0:
        print(f"    ERROR: {result.stderr}")
        return False
    return True


def filename_for(dist):
    name = dist["title"].replace(" ", "-")
    ext = FORMAT_EXT.get(dist["format"], "")
    if not name.endswith(ext):
        name += ext
    return name


def is_bicicletas(desc):
    return "bicicleta" in desc.lower()


def is_peatones(desc):
    return "peaton" in desc.lower()


def process_peatones_bicicletas(url):
    """Download and split pedestrian / bicycle data."""
    print(f"\n{'='*60}")
    print("Processing: peatones + bicicletas")
    print(f"{'='*60}")

    root = download_rdf(url)
    dists = parse_distributions(root)
    print(f"  Found {len(dists)} distributions")
    selected = deduplicate(dists)
    print(f"  After dedup: {len(selected)} files")

    total = 0
    for d in selected:
        year = d["year"] or "other"
        if is_bicicletas(d["description"]):
            dest_dir = BASE_DIR / "bicicletas" / year
        elif is_peatones(d["description"]):
            dest_dir = BASE_DIR / "peatones" / year
        else:
            print(f"    WARN: Can't classify '{d['description']}', skipping")
            continue
        dest = dest_dir / filename_for(d)
        if download_file(d["url"], dest):
            total += 1
    print(f"  Downloaded {total} files (bicicletas + peatones)")
    return total


def process_trafico(name, url):
    """Download traffic data into trafico/{name}/{year}/."""
    print(f"\n{'='*60}")
    print(f"Processing: {name}")
    print(f"{'='*60}")

    root = download_rdf(url)
    dists = parse_distributions(root)
    print(f"  Found {len(dists)} distributions")
    selected = deduplicate(dists)
    print(f"  After dedup: {len(selected)} files")

    total = 0
    for d in selected:
        year = d["year"] or "other"
        dest_dir = BASE_DIR / "trafico" / name / year
        dest = dest_dir / filename_for(d)
        if download_file(d["url"], dest):
            total += 1
    print(f"  Downloaded {total} files for {name}")
    return total


def main():
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    total = 0

    total += process_peatones_bicicletas(DATASETS["peatones-bicicletas"])
    total += process_trafico("aforos-trafico-permanentes", DATASETS["trafico-permanentes"])
    total += process_trafico("aforos-no-permanentes", DATASETS["trafico-no-permanentes"])

    print(f"\n{'='*60}")
    print(f"DONE! Downloaded {total} files to {BASE_DIR}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
