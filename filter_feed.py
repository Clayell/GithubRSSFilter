
import os
import re
import json
import feedparser

from feedgen.feed import FeedGenerator
from email.utils import format_datetime
from datetime import datetime, timezone
import xml.etree.ElementTree as ET


def matches(value, patterns):
    value = value or ""
    return any(re.search(pattern, value) for pattern in patterns)


def should_keep(entry, config):
    entry_id = entry.get("id", entry.get("guid", ""))

    include_patterns = config.get("include_id_regex", [])
    exclude_patterns = config.get("exclude_id_regex", [])

    # Exclusions always take priority.
    if matches(entry_id, exclude_patterns):
        return False

    # If inclusion patterns exist, one must match.
    if include_patterns and not matches(entry_id, include_patterns):
        return False

    return True


def parse_date(entry):
    date_struct = (
        entry.get("published_parsed")
        or entry.get("updated_parsed")
    )

    if date_struct:
        return datetime(*date_struct[:6], tzinfo=timezone.utc)

    date_string = (
        entry.get("published")
        or entry.get("updated")
    )

    if date_string:
        try:
            return parsedate_to_datetime(date_string)
        except (TypeError, ValueError):
            pass

    raise ValueError(
        f"No valid date found for "
        f"{entry.get('id', entry.get('title', 'unknown'))}"
    )


def process_feed(config):
    name = config["name"]
    url = config["url"]

    print(f"\nFetching {name}: {url}")

    feed = feedparser.parse(
        url,
        agent="Mozilla/5.0 (compatible; RSSFilter/1.0)"
    )

    print(f"HTTP status: {feed.get('status', 'unknown')}")
    print(f"Entries fetched: {len(feed.entries)}")

    if feed.get("status", 200) != 200:
        raise RuntimeError(
            f"HTTP error fetching {name}: {feed.get('status')}"
        )

    if not feed.entries:
        raise RuntimeError(
            f"No entries found in {name}. "
            "Refusing to publish an empty feed."
        )

    fg = FeedGenerator()

    fg.id(feed.feed.get("id", url))
    fg.title(feed.feed.get("title", name))
    fg.link(href=url, rel="alternate")
    fg.description(
        feed.feed.get("subtitle", "Filtered RSS feed")
    )
    fg.language(feed.feed.get("language", "en"))

    kept = 0
    filtered = 0

    for entry in feed.entries:
        entry_id = entry.get("id", entry.get("guid", ""))

        keep = should_keep(entry, config)

        print(
            f"ID: {entry_id} | "
            f"{'INCLUDED' if keep else 'EXCLUDED'}"
        )

        if not keep:
            filtered += 1
            continue

        fe = fg.add_entry()

        # Original Atom ID as RSS GUID.
        fe.id(
            entry_id or entry.get("link", entry.get("title", ""))
        )

        fe.title(entry.get("title", "Untitled"))
        fe.link(href=entry.get("link", url))

        # Preserve HTML content.
        content = entry.get("content", [])

        if content:
            html_content = content[0].get("value", "")
            if html_content:
                fe.content(
                    html_content,
                    type="CDATA"
                )
        elif entry.get("summary"):
            fe.description(entry.summary)

        fe.pubDate(parse_date(entry))

        # Preserve GitHub media:thumbnail.
        media_thumbnail = entry.get("media_thumbnail", [])
        
        if media_thumbnail:
            thumbnail = media_thumbnail[0]
        
            fe.__thumbnail_data = {
                "url": thumbnail["url"],
                "width": thumbnail.get("width", "30"),
                "height": thumbnail.get("height", "30")
            }

        kept += 1

    if kept == 0 and not config.get("allow_empty", True):
        raise RuntimeError(
            f"All entries were filtered from {name}. "
            "Refusing to overwrite the existing feed."
        )

    os.makedirs("public", exist_ok=True)

    output = os.path.join("public", config["output"])

    fg.rss_file(output)

    # Inject Media RSS thumbnails into generated XML.
    ET.register_namespace(
        "media",
        "http://search.yahoo.com/mrss/"
    )
    
    tree = ET.parse(output)
    root = tree.getroot()
    
    for item, original_entry in zip(
        root.findall("./channel/item"),
        [e for e in feed.entries if should_keep(e, config)]
    ):
        # Preserve Atom author.
        author = original_entry.get("author")
        
        if author:
            author_element = ET.SubElement(item, "author")
            author_element.text = author
        
        thumbnails = original_entry.get("media_thumbnail", [])
    
        if thumbnails:
            thumbnail = thumbnails[0]
    
            element = ET.SubElement(
                item,
                "{http://search.yahoo.com/mrss/}thumbnail"
            )
    
            element.set("url", thumbnail["url"])
    
            if thumbnail.get("width"):
                element.set("width", str(thumbnail["width"]))
    
            if thumbnail.get("height"):
                element.set("height", str(thumbnail["height"]))
    
    tree.write(
        output,
        encoding="utf-8",
        xml_declaration=True
    )

    print(f"\nResults for {name}:")
    print(f"  Original entries: {len(feed.entries)}")
    print(f"  Retained entries: {kept}")
    print(f"  Filtered entries: {filtered}")
    print(f"  Output: {output}")


def main():
    feeds_json = os.environ.get("FEEDS")

    if not feeds_json:
        raise RuntimeError("No feed configuration received")

    feeds = json.loads(feeds_json)

    if not feeds:
        raise RuntimeError("No feeds configured")

    for config in feeds:
        process_feed(config)


if __name__ == "__main__":
    main()

