"""Normalize article bodies while retaining source links and literal code."""

import html
import re
from urllib.parse import unquote

from bs4 import BeautifulSoup, Tag
from markdownify import MarkdownConverter

from src.domain.articles import Article

NOISE_SELECTORS = (
    "script, style, noscript, nav, footer, form, button, "
    "[role='navigation'], [role='banner'], [role='contentinfo'], "
    ".advertisement, .ads, .ad-banner, .breadcrumbs, "
    ".article-votes, .article-footer, .article-more-questions, .related-articles"
)


class ArticleMarkdownConverter(MarkdownConverter):
    def process_tag(self, node: Tag, parent_tags: set[str] | None = None) -> str:
        text = super().process_tag(node, parent_tags)
        # Markdown heading slugs do not retain Zendesk's explicit anchor names.
        targets = self.options.get("fragment_targets", set())
        anchors = dict.fromkeys((node.get("id"), node.get("name") if node.name == "a" else None))
        for anchor in reversed(list(anchors)):
            if anchor and anchor in targets:
                text = f'\n\n<a id="{html.escape(anchor, quote=True)}"></a>\n\n{text}'
        return text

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


def remove_boilerplate(soup: BeautifulSoup) -> None:
    # Some API bodies contain related-article navigation without a CSS class.
    # Remove only its heading and link list; instructions may follow the list.
    for heading in soup.find_all(re.compile(r"^h[1-6]$")):
        if heading.get_text(" ", strip=True).casefold() == "related articles":
            following = heading.find_next_sibling()
            if following is not None and following.name in {"ul", "ol"}:
                following.decompose()
                heading.decompose()

    for paragraph in soup.find_all("p"):
        text = " ".join(paragraph.get_text(" ", strip=True).split()).casefold()
        if (
            text.startswith("if you have any additional questions, concerns")
            or re.match(r"optisigns is (?:the|a) leader in digital signage software\b", text)
        ):
            paragraph.decompose()

    # Drop a closing salutation only when no substantive content follows it.
    for heading in soup.find_all(re.compile(r"^h[1-6]$")):
        text = heading.get_text(" ", strip=True).replace("\u2019", "'").casefold()
        if text.startswith("that's all") and not any(
            sibling.get_text(" ", strip=True) or sibling.find(["img", "iframe", "pre"])
            for sibling in heading.find_next_siblings()
        ):
            heading.decompose()


def article_to_markdown(article: Article) -> str:
    soup = BeautifulSoup(article.body, "html.parser")
    for element in soup.select(NOISE_SELECTORS):
        element.decompose()
    remove_boilerplate(soup)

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

    anchor_ids = {
        str(tag.get("id") or tag.get("name"))
        for tag in soup.find_all()
        if tag.get("id") or (tag.name == "a" and tag.get("name"))
    }
    fragment_targets = set()
    for link in soup.select('a[href^="#"]'):
        fragment = unquote(link["href"][1:])
        # Repair double-encoded entities only when the actual target exists.
        decoded = html.unescape(fragment)
        if fragment not in anchor_ids and decoded in anchor_ids:
            fragment = decoded
            link["href"] = f"#{fragment}"
        fragment_targets.add(fragment)
    converter = ArticleMarkdownConverter(
        heading_style="ATX", bullets="-", wrap=False, fragment_targets=fragment_targets,
    )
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
