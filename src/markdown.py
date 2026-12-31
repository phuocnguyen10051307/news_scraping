"""Normalize article bodies while retaining source links and literal code."""

import html
import re

from bs4 import BeautifulSoup, Tag
from markdownify import MarkdownConverter

from src.scraper import Article

NOISE_SELECTORS = (
    "script, style, noscript, nav, footer, form, button, "
    "[role='navigation'], [role='banner'], [role='contentinfo'], "
    ".advertisement, .ads, .ad-banner, .breadcrumbs, "
    ".article-votes, .article-footer, .article-more-questions, .related-articles"
)


class ArticleMarkdownConverter(MarkdownConverter):
    def convert_pre(self, el: Tag, text: str, parent_tags: set[str]) -> str:
        # Read literal HTML text, not already-escaped Markdown code children.
        for br in el.find_all("br"):
            br.replace_with("\n")
        code = el.get_text().replace("\r\n", "\n").replace("\r", "\n")
        language = ""
        for tag in (el, el.find("code")):
            if not isinstance(tag, Tag):
                continue
            for class_name in tag.get("class", []):
                match = re.fullmatch(r"(?:language|lang)-([A-Za-z0-9_+.#-]+)", class_name)
                if match:
                    language = match.group(1)
                    break
            if language:
                break
        longest_run = max((len(run) for run in re.findall(r"`+", code)), default=0)
        fence = "`" * max(3, longest_run + 1)
        ending = "" if code.endswith("\n") else "\n"
        return f"\n\n{fence}{language}\n{code}{ending}{fence}\n\n"


def article_to_markdown(article: Article) -> str:
    soup = BeautifulSoup(article.body, "html.parser")
    for element in soup.select(NOISE_SELECTORS):
        element.decompose()

    # Preserve video instructions as links instead of losing iframe embeds.
    for iframe in soup.find_all("iframe"):
        source = str(iframe.get("src", "")).strip()
        if source and not re.match(r"(?i)^(?:javascript|data):", source):
            link = soup.new_tag("a", href=source)
            link.string = str(iframe.get("title") or "Embedded video")
            paragraph = soup.new_tag("p")
            paragraph.append(link)
            iframe.replace_with(paragraph)
        else:
            iframe.decompose()

    converter = ArticleMarkdownConverter(heading_style="ATX", bullets="-", wrap=False)
    body = converter.convert(str(soup)).strip()
    if not body:
        raise ValueError(f"Article {article.id} has no content after cleaning")
    title = converter.convert(html.escape(article.title)).strip()

    # Metadata-only timestamp changes should not alter the document hash.
    # Leave relative href/src values untouched, as required by the assignment.
    return (
        f"# {title}\n\n"
        f"Article URL: {article.url}\n"
        f"Article ID: {article.id}\n"
        f"Locale: {article.locale}\n\n"
        f"{body}\n"
    )
