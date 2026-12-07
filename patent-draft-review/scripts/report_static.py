"""Check the generated report's embedded images and internal navigation."""

from base64 import b64decode
from binascii import Error
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import unquote
from causal_review import anchor


IMAGE_MARKERS = {
    "data:image/png;base64": (b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR", b"\x00\x00\x00\x00IEND\xaeB\x60\x82"),
    "data:image/jpeg;base64": (b"\xff\xd8\xff", b"\xff\xd9"),
}


class ReportMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = Counter()
        self.targets = set()
        self.returns = set()
        self.images = 0
        self.drawings = {}

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if fields.get("id"):
            self.ids[fields["id"]] += 1
        href = fields.get("href") or ""
        if tag == "a" and href.startswith("#") and len(href) > 1:
            target = unquote(href[1:])
            self.targets.add(target)
        if tag == "img":
            self.images += 1
            file = fields.get("data-drawing-file")
            source = fields.get("src") or ""
            if file in self.drawings and self.drawings[file] != source:
                raise ValueError("同一登记附图在不同位置的内容不一致")
            self.drawings[file] = source
            prefix, _, payload = (fields.get("src") or "").partition(",")
            try:
                start, end = IMAGE_MARKERS[prefix]
                image = b64decode(payload, validate=True)
                if not (image.startswith(start) and end in image[len(start):]):
                    raise ValueError
            except (Error, KeyError, ValueError) as error:
                raise ValueError(f"HTML 第 {self.images} 张图的内嵌 PNG/JPEG 数据无效") from error
        if ((tag in ("script", "iframe") and fields.get("src"))
                or (tag == "link" and "stylesheet" in (fields.get("rel") or "").split())):
            raise ValueError(f"HTML 含需要单独加载的 {tag} 资源")


def validate_report_html(content, data):
    markup = ReportMarkup()
    markup.feed(content)
    markup.close()
    duplicates = sorted(key for key, count in markup.ids.items() if count > 1)
    if duplicates:
        raise ValueError(f"HTML 锚点重复：{', '.join(duplicates)}")
    missing = sorted(markup.targets - markup.ids.keys())
    if missing:
        raise ValueError(f"HTML 链接的目标不存在：{', '.join(missing)}")
    required = {"overview", "delivery", "issues", "quick-reference", "evidence", "figures", "search", "case-files"}
    required.update(f"related-{number}" for field in ("evidence", "figures")
                    for row in data[field] for number in row["issues"])
    required.update(("priority-view", "source-view", "priority-view-tab", "source-view-tab"))
    if data.get("amendment_options"):
        required.add("amendments")
    required.update(anchor(row["id"]) for row in (data.get("causal_review") or {}).get("chains", []))
    for issue in data["issues"]:
        required.update(f"{prefix}-{issue['id']}" for prefix in ("issue", "original", "edit", "law"))
    missing = sorted(required - markup.ids.keys())
    if missing:
        raise ValueError(f"HTML 关键阅读路径缺少目标：{', '.join(missing)}")
    if not {"guide", "todo", "prior", "sources"}.issubset(markup.ids):
        raise ValueError("HTML 缺少新版章节")
    if set(markup.drawings) != {row["file"] for row in data.get("drawing_pages", [])}:
        raise ValueError("HTML 内嵌附图与登记清单不一致")
