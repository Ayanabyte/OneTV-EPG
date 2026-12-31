"""Generate an XMLTV programme and artwork feed from the public Sincroguía schedule.

Only publish the resulting data with the source owner's express authorization.
No image binaries are copied or rehosted. Only the original image URLs are kept.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import subprocess
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
ORIGIN = "https://sincroguia-tv.expansion.com"
CATALOG = ORIGIN + "/programacion-tv-canales"
TZ = ZoneInfo("Europe/Madrid")
INTERVAL = timedelta(hours=23)
SCHEMA_VERSION = 2
USER_AGENT = "OneTV-EPG/1.0 (personal XMLTV artwork reader)"
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
PLACEHOLDER = re.compile(r"sincroguia_sinfoto|no[-_]?image|placeholder", re.I)


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Node | str] = field(default_factory=list)

    def has(self, name):
        return name in self.attrs.get("class", "").split()

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def first(self, predicate):
        return next((node for node in self.walk() if predicate(node)), None)

    def text(self):
        return " ".join(
            part for child in self.children
            if (part := child.text() if isinstance(child, Node) else child.strip())
        )


class Document(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: v or "" for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, {k: v or "" for k, v in attrs}))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.stack[-1].tag not in ("script", "style"):
            self.stack[-1].children.append(data)


def clean(text):
    return " ".join(text.split())


def original_ids():
    return {entry["slug"]: entry for entry in json.loads((BASE / "channel_ids.json").read_text())}


def discover_channels(html, existing=None):
    """Use only the site's actual channel-grid links; preserve original IDs."""
    existing = existing if existing is not None else original_ids()
    grid = Document(html).root.first(lambda n: n.attrs.get("id") == "channel-grid")
    if grid is None:
        raise ValueError("No se encontró el catálogo de canales")
    channels = {}
    for link in grid.walk():
        if link.tag != "a":
            continue
        url = urllib.parse.urljoin(CATALOG, link.attrs.get("href", ""))
        parsed = urllib.parse.urlsplit(url)
        m = re.fullmatch(r"/programacion/([a-z0-9][a-z0-9-]*)/?", parsed.path)
        if parsed.scheme != "https" or parsed.netloc != urllib.parse.urlsplit(ORIGIN).netloc or not m:
            continue
        slug = m[1]
        name = clean(link.text()) or re.sub(r"^Programación\s+", "", link.attrs.get("title", "")).strip()
        if not name or slug in channels:
            continue
        old = existing.get(slug)
        channels[slug] = {"id": old["id"] if old else slug + ".sincro",
                          "name": old["name"] if old else name,
                          "catalog_name": name, "slug": slug,
                          "url": ORIGIN + "/programacion/" + slug}
    if not channels:
        raise ValueError("Catálogo vacío")
    return list(channels.values())


def image_url(value):
    url = urllib.parse.urljoin(ORIGIN, value.strip()) if value else ""
    parsed = urllib.parse.urlsplit(url)
    return url if parsed.scheme == "https" and parsed.netloc and not PLACEHOLDER.search(url) else ""


def srcset_best(value):
    choices = []
    for item in value.split(","):
        parts = item.strip().split()
        if not parts:
            continue
        url = image_url(parts[0])
        if url:
            width = re.fullmatch(r"(\d+)w", parts[-1])
            choices.append((int(width[1]) if width else 0, url))
    # Prefer a 680–1000px variant over the original multi-megabyte file.
    suitable = [item for item in choices if 680 <= item[0] <= 1000]
    return max(suitable or choices, default=(0, ""))[1]


def get_images(event):
    """Site uses Event meta image (portrait) and event cover (landscape).
    Preserve distinct URLs; actual orientation is also checked in One.tv.
    """
    meta = event.first(lambda n: n.tag == "meta" and n.attrs.get("itemprop") == "image")
    poster = image_url(meta.attrs.get("content", "")) if meta else ""
    block = event.first(lambda n: n.has("m-program__image"))
    search = block or event
    cover = search.first(lambda n: n.tag == "img" and n.has("m-program__image-cover"))
    source = search.first(lambda n: n.tag == "source" and bool(n.attrs.get("srcset")))
    fanart = srcset_best(source.attrs["srcset"]) if source else ""
    original = image_url(cover.attrs.get("src", "")) if cover else ""
    fanart = fanart or original
    if poster and poster in (original, fanart):
        # If both fields refer to the same image, never claim two formats.
        return [("unknown", fanart or poster)]
    return [(kind, url) for kind, url in (("poster", poster), ("fanart", fanart)) if url]


def parse_timestamp(node):
    if node is None:
        return None
    value = node.attrs.get("content") or node.attrs.get("datetime") or ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(TZ) if dt.tzinfo else None
    except ValueError:
        return None


# The channel listing has two distinct fields: m-program__name (series)
# and m-program__title (episode). Older pages used a heading with the latter
# class for the programme itself, so prefer the explicit name.
EPISODE_LABEL = re.compile(
    r"^\s*(?:T\s*(?P<season>\d{1,4}))?\s*(?:[.·]\s*)?"
    r"(?:E\s*(?P<episode>\d{1,6}))?\s*(?:(?:\||[-–:])\s*(?P<subtitle>.*))?\s*$",
    re.IGNORECASE,
)


def episode_fields(event, name_node):
    label = event.first(lambda n: n.has("m-program__title") and n is not name_node
                        and n.tag not in ("h1", "h2"))
    if label is None:
        return {}
    raw = clean(label.text())
    match = EPISODE_LABEL.fullmatch(raw)
    if not match or not (match["season"] or match["episode"]):
        # A distinct chapter title may be supplied without numbering.
        # Avoid treating unparsed numbering or placeholders as chapter titles.
        if raw and not re.match(r"^\.?\s*[TE]\s*\d", raw, re.I) and raw not in ("-", "...", "…"):
            return {"subtitle": raw.lstrip("| ").strip()}
        return {}
    season = int(match["season"]) if match["season"] else None
    episode = int(match["episode"]) if match["episode"] else None
    result = {}
    if season is not None and season > 0:
        result["season"] = season
    if episode is not None and episode > 0:
        result["episode"] = episode
    if match["subtitle"]:
        result["subtitle"] = clean(match["subtitle"])
    return result


def parse_schedule(html, channel):
    root = Document(html).root
    scope = root.first(lambda n: n.attrs.get("id") == "eventListContainer")
    if scope is None:
        return "", []
    events = []
    seen = set()
    for event in scope.walk():
        if not event.has("m-program"):
            continue
        name_node = event.first(lambda n: n.has("m-program__name"))
        title_node = name_node or event.first(lambda n: n.has("m-program__title") and n.tag in ("h1", "h2", "h3"))
        if title_node is None:
            continue
        category_node = event.first(lambda n: n.has("m-program__category"))
        start = parse_timestamp(event.first(lambda n: n.attrs.get("itemprop") == "startDate"))
        stop = parse_timestamp(event.first(lambda n: n.attrs.get("itemprop") == "endDate"))
        if not start or not stop or stop <= start:
            continue
        title = clean(title_node.text())
        if not title or start in seen:
            continue
        seen.add(start)
        row = {"channel": channel["id"], "title": title, "start": start,
               "stop": stop, "images": get_images(event)}
        if name_node is not None:
            row.update(episode_fields(event, name_node))
        if category_node is not None:
            row["category"] = clean(category_node.text())
        events.append(row)
    events.sort(key=lambda event: event["start"])
    icon = root.first(lambda n: n.tag == "img" and "/channels/" in n.attrs.get("src", ""))
    return image_url(icon.attrs.get("src", "")) if icon else "", events


class Fetcher:
    """Sequential requests, no access-control bypass; stop on a site-wide denial."""
    def __init__(self, delay=1.0):
        self.delay = max(1.0, delay)
        self.robots = urllib.robotparser.RobotFileParser()
        try:
            txt = self._fetch(ORIGIN + "/robots.txt", max_bytes=1024 * 1024)
            self.robots.parse(txt.splitlines())
        except urllib.error.HTTPError as error:
            if error.code == 404:
                self.robots.parse([])
            else:
                raise
        self.delay = max(self.delay, self.robots.crawl_delay(USER_AGENT) or 0)

    def _fetch(self, url, max_bytes=8 * 1024 * 1024):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                        "Accept-Language": "es-ES,es;q=0.9"})
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                data = response.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("Respuesta demasiado grande")
                return data.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
        finally:
            time.sleep(self.delay)

    def get(self, url):
        if not self.robots.can_fetch(USER_AGENT, url):
            raise PermissionError(f"robots.txt no permite {url}")
        return self._fetch(url)


def format_time(dt):
    return dt.astimezone(TZ).strftime("%Y%m%d%H%M%S %z")


def build_xml(channels, programmes, logos):
    tv = ET.Element("tv", {"generator-info-name": "OneTV-EPG",
                           "source-info-name": "Sincroguía TV",
                           "source-info-url": CATALOG})
    for channel in channels:
        node = ET.SubElement(tv, "channel", {"id": channel["id"]})
        ET.SubElement(node, "display-name", {"lang": "es"}).text = channel["name"]
        if channel["catalog_name"] != channel["name"]:
            ET.SubElement(node, "display-name", {"lang": "es"}).text = channel["catalog_name"]
        if logos.get(channel["id"]):
            ET.SubElement(node, "icon", {"src": logos[channel["id"]]})
    for event in sorted(programmes, key=lambda p: (p["channel"], p["start"])):
        node = ET.SubElement(tv, "programme", dict(channel=event["channel"],
                              start=format_time(event["start"]), stop=format_time(event["stop"])))
        ET.SubElement(node, "title", {"lang": "es"}).text = event["title"]
        if event.get("subtitle"):
            ET.SubElement(node, "sub-title", {"lang": "es"}).text = event["subtitle"]
        if event.get("category"):
            ET.SubElement(node, "category", {"lang": "es"}).text = event["category"]
        for kind, url in event["images"]:
            attrs = {"src": url}
            if kind in ("poster", "fanart"):
                attrs["type"] = kind
                attrs["orient"] = "P" if kind == "poster" else "L"
            ET.SubElement(node, "icon", attrs)
        season, episode = event.get("season"), event.get("episode")
        if season is not None or episode is not None:
            # XMLTV uses zero-based coordinates, unlike the website.
            ns = f"{season - 1 if season is not None else ''}.{episode - 1 if episode is not None else ''}."
            ET.SubElement(node, "episode-num", {"system": "xmltv_ns"}).text = ns
    ET.indent(tv, space="  ")
    return ET.tostring(tv, encoding="utf-8", xml_declaration=True)



# Separate generic images from schedule rows. Only an identical URL pair observed
# on different broadcast dates is eligible for title-only fallback in One.tv.
# This never creates an artificial programme or invents an episode.
def artwork_key(channel, title):
    normalized = unicodedata.normalize("NFD", title).lower()
    return channel, "".join(c for c in normalized if c.isalnum())


def update_artwork_history(root, previous, today):
    cutoff = today - timedelta(days=14)
    limit = today + timedelta(days=3)
    records = {}
    if previous is not None:
        for node in previous.findall("programme-artwork"):
            a = dict(node.attrib)
            try:
                first, last = date.fromisoformat(a["first"]), date.fromisoformat(a["last"])
                if cutoff <= last <= limit and first <= last and a.get("channel") and a.get("title"):
                    records[artwork_key(a["channel"], a["title"])] = a
            except (KeyError, ValueError):
                continue
    days = {}
    for p in root.findall("programme"):
        title = p.findtext("title", "").strip()
        channel = p.get("channel", "")
        try:
            day = datetime.strptime(p.get("start", "")[:8], "%Y%m%d").date()
        except ValueError:
            continue
        if not title or not channel or not cutoff <= day <= limit:
            continue
        images = {i.get("type"): image_url(i.get("src", "")) for i in p.findall("icon")}
        pair = (images.get("poster", ""), images.get("fanart", ""))
        if not any(pair):
            continue
        key = artwork_key(channel, title)
        days.setdefault((key, day), set()).add(pair)
    # Contradictory artwork on a single date invalidates the historical generic
    # candidate; changed artwork must be observed again on another date.
    for (key, day), pairs in sorted(days.items(), key=lambda item: item[0][1]):
        previous_row = records.get(key)
        if previous_row and day < date.fromisoformat(previous_row["last"]):
            continue
        if len(pairs) != 1:
            records.pop(key, None)
            continue
        poster, fanart = next(iter(pairs))
        same = previous_row and (previous_row.get("poster", ""), previous_row.get("fanart", "")) == (poster, fanart)
        day_text = day.isoformat()
        records[key] = {"channel": key[0], "title": key[1],
                        "poster": poster, "fanart": fanart,
                        "first": previous_row["first"] if same else day_text, "last": day_text}
    for node in root.findall("programme-artwork"):
        root.remove(node)
    active_channels = {node.get("id") for node in root.findall("channel")}
    rows = [r for r in records.values() if r["channel"] in active_channels and r["title"]]
    for a in sorted(rows, key=lambda a: (a["last"], a["channel"], a["title"]), reverse=True)[:20000]:
        ET.SubElement(root, "programme-artwork", a)
    return root


def add_artwork_history(payload, output, today):
    root = ET.fromstring(payload)
    previous = None
    try:
        previous = ET.fromstring(gzip.decompress((output / "epg.xml.gz").read_bytes()))
    except (OSError, ET.ParseError):
        pass
    if previous is not None and not previous.findall("programme-artwork"):
        previous = update_artwork_history(previous, None, today)
    update_artwork_history(root, previous, today)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def seed_artwork_history(output, today):
    """Upgrade an existing XML without changing its schedule or refresh timestamps."""
    path = output / "epg.xml.gz"
    try:
        root = ET.fromstring(gzip.decompress(path.read_bytes()))
    except (OSError, ET.ParseError):
        return
    if root.findall("programme-artwork"):
        return
    previous = None
    try:
        commits = subprocess.check_output(
            ["git", "-C", str(BASE), "log", "-n", "8", "--format=%H", "--", "output/epg.xml.gz"],
            text=True, timeout=15).splitlines()
        for commit in reversed(commits):
            data = subprocess.check_output(
                ["git", "-C", str(BASE), "show", commit + ":output/epg.xml.gz"], timeout=15)
            historical = ET.fromstring(gzip.decompress(data))
            previous = update_artwork_history(historical, previous, today)
    except (OSError, subprocess.SubprocessError, ET.ParseError):
        pass
    update_artwork_history(root, previous, today)
    ET.indent(root, space="  ")
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    atomic_write(path, gzip.compress(payload, mtime=0))
    print("Catálogo histórico de imágenes incorporado sin modificar los horarios.", flush=True)


def due(output, now):
    """Refresh immediately after a schema upgrade, otherwise once every 23 hours."""
    try:
        status = json.loads((output / "status.json").read_text())
        if status.get("schema_version") != SCHEMA_VERSION:
            return True
        last = datetime.fromisoformat(status["started_utc"])
        return now - last >= INTERVAL
    except (OSError, ValueError, KeyError, TypeError):
        return True


def atomic_write(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def run(output, force=False):
    started = datetime.now(timezone.utc)
    seed_artwork_history(output, started.astimezone(TZ).date())
    if not force and not due(output, started):
        print("Todavía no han transcurrido 23 horas; se conserva el XML anterior.")
        return
    fetcher = Fetcher()
    channels = discover_channels(fetcher.get(CATALOG))
    if len(channels) < 40:
        raise RuntimeError(f"Catálogo anormalmente pequeño ({len(channels)}); se conserva el anterior")
    programmes, logos, active, errors = [], {}, [], []
    for ch in channels:
        try:
            logo, events = parse_schedule(fetcher.get(ch["url"]), ch)
            if not events:
                errors.append(ch["slug"] + ": sin programas")
                continue
            active.append(ch)
            programmes.extend(events)
            if logo:
                logos[ch["id"]] = logo
            print(f"{ch['slug']}: {len(events)} programas", flush=True)
        except (urllib.error.HTTPError, PermissionError) as error:
            if isinstance(error, PermissionError) or error.code in (401, 403, 429):
                raise RuntimeError("Acceso denegado o limitado; se detiene la extracción") from error
            errors.append(ch["slug"] + ": " + str(error))
        except (OSError, ValueError) as error:
            errors.append(ch["slug"] + ": " + str(error))
    counts = {kind: sum(any(k == kind for k, _ in p["images"]) for p in programmes)
              for kind in ("poster", "fanart")}
    if len(active) < max(30, len(channels) // 2) or not programmes or not all(counts.values()):
        raise RuntimeError(f"Extracción incompleta ({len(active)}/{len(channels)}, imágenes {counts}); no se reemplaza el XML")
    editorial_counts = {
        "episode_programmes": sum("season" in p or "episode" in p for p in programmes),
        "episode_title_programmes": sum(bool(p.get("subtitle")) for p in programmes),
        "category_programmes": sum(bool(p.get("category")) for p in programmes),
    }
    if not all(editorial_counts.values()):
        raise RuntimeError(f"No se han encontrado campos editoriales ({editorial_counts}); se conserva el XML anterior")
    # Keep previously valid output if a widespread outage reduces channel coverage.
    try:
        previous = json.loads((output / "status.json").read_text())
        if len(active) < previous["channels_with_programmes"] * 0.8:
            raise RuntimeError("La cobertura ha caído más del 20%; no se reemplaza la guía")
    except FileNotFoundError:
        pass
    payload = add_artwork_history(build_xml(active, programmes, logos), output, started.astimezone(TZ).date())
    ET.fromstring(payload)
    compressed = gzip.compress(payload, mtime=0)
    assert gzip.decompress(compressed) == payload
    status = {"schema_version": SCHEMA_VERSION,
              **editorial_counts,
              "started_utc": started.isoformat(), "updated_utc": datetime.now(timezone.utc).isoformat(),
              "catalog_channels": len(channels), "channels_with_programmes": len(active),
              "programmes": len(programmes), "poster_programmes": counts["poster"],
              "fanart_programmes": counts["fanart"],
              "both_programmes": sum({k for k, _ in p["images"]} >= {"poster", "fanart"} for p in programmes),
              "errors": errors}
    output.mkdir(parents=True, exist_ok=True)
    atomic_write(output / "epg.xml", payload)
    atomic_write(output / "epg.xml.gz", compressed)
    atomic_write(output / "status.json", (json.dumps(status, ensure_ascii=False, indent=2) + "\n").encode())
    print(json.dumps({k: v for k, v in status.items() if k != "errors"}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=BASE / "output")
    parser.add_argument("--force", action="store_true", help="Ignorar el intervalo de 23 horas")
    args = parser.parse_args()
    try:
        run(args.output, args.force)
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
