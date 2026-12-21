"""從 PDF 取出「依閱讀順序排好的內容」：文字段落與圖片，一個輸出頁一份 PageContent。

只負責取內容，不管怎麼排版、怎麼畫注音（那是 layout.py / zhuyin_painter.py 的事）。
規則：
- 原書一頁 → 一份 PageContent（圖片在上、文字在下，由 layout.py 排）
- 橫向頁面、左右兩半各自有文字：
    * 有大圖橫跨中線 → 不切（整張圖在上，下面先左半文字、再右半文字）
    * 沒有跨頁大圖 → 從中線切成左、右兩頁
- 直排（單欄）／連成一串的兩個單字區塊 → 合併成一行
- 保底：判斷不出閱讀順序的區域（旋轉文字、弧形／散落的單字、多欄直排）不抽文字，
  整塊當成圖片保留原樣（沒有注音，但不會出現亂碼）
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional

import fitz

from zhuyin.page_selection import parse_page_selection
from zhuyin.pdf_service import clean_text


class ScannedPdfError(ValueError):
    """PDF 沒有任何文字層（掃描檔），目前不支援。"""


@dataclass
class TextBlock:
    text: str
    size: float            # 原 PDF 的字級（pt）
    align: str = "left"    # left / center
    bbox: tuple = (0, 0, 0, 0)
    vertical: bool = False  # 區塊內每行只有一個字（直排文字）
    rotated: bool = False   # 文字方向不是水平（旋轉文字）


@dataclass
class ImageBlock:
    jpeg: bytes
    width_pt: float        # 原 PDF 中的尺寸，排版時再縮放
    height_pt: float
    bbox: tuple = (0, 0, 0, 0)
    inline: bool = False   # True：留在閱讀順序裡（有框線的表格）；False：放在頁面上方


@dataclass
class PageContent:
    texts: List[TextBlock] = field(default_factory=list)
    images: List[ImageBlock] = field(default_factory=list)
    width: float = 595.0   # 此頁的參考寬度（pt）：圖片在輸出頁的相對大小依它決定
    src_no: int = 1        # 來源頁碼（從 1 起算）
    kind: str = "一般頁"    # 一般頁 / 跨頁不切 / 跨頁切開（左）/ 跨頁切開（右）
    flow: Optional[list] = None   # 有 inline 圖片（表格）時：文字與表格圖片依閱讀順序排好的清單；否則為 None


# 頁面上下邊緣、只有數字與少數符號的孤立區塊（頁碼、價格、條碼）
_EDGE_NOISE = re.compile(r"^[\d\s\-–—.,:/·元圓$]+$")
EDGE_FRACTION = 0.15
MIN_IMAGE_AREA_FRACTION = 0.02
IMAGE_MAX_PX = 1200
IMAGE_MAX_DPI = 150
TABLE_MAX_PX = 1800      # 表格圖片（可能被放大到頁寬）用較高解析度，確保不模糊
TABLE_MAX_DPI = 300


def _is_edge_noise(text: str, bbox, page_h: float) -> bool:
    if not text or len(text) > 14 or not _EDGE_NOISE.match(text):
        return False
    return bbox[3] < page_h * EDGE_FRACTION or bbox[1] > page_h * (1 - EDGE_FRACTION)


DUP_OFFSET_PT = 4.0   # 內容相同、位置偏移不超過這個值的文字，視為「為了粗體／陰影而畫兩次」


def _text_blocks(page) -> List[TextBlock]:
    blocks = []
    kept_lines = []   # (正規化文字, bbox)：已保留的行，用來濾掉重複繪製
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        # 先逐行濾掉頁面邊緣的孤立數字（頁碼、價格、條碼），再組成段落文字
        lines = []
        for l in b["lines"]:
            lt = clean_text("".join(s["text"] for s in l["spans"]))
            if _is_edge_noise(lt, l["bbox"], page.rect.height):
                continue
            if lt and any(lt == t and abs(l["bbox"][0] - bb[0]) <= DUP_OFFSET_PT and abs(l["bbox"][1] - bb[1]) <= DUP_OFFSET_PT
                          for t, bb in kept_lines):
                continue                                  # 與已保留的行內容相同、位置幾乎重疊 → 重複繪製
            if lt:
                kept_lines.append((lt, l["bbox"]))
            lines.append(l)
        # 同一區塊裡，「一個字一行」的那一層，若合起來正好是其他行的文字 → 是重複繪製的另一層，丟掉
        line_text = lambda l: clean_text("".join(s["text"] for s in l["spans"]))
        singles = [l for l in lines if len(_core(line_text(l))) <= 1 and line_text(l)]
        fulls = [l for l in lines if len(_core(line_text(l))) >= 2]
        if singles and fulls:
            chars = "".join(_core(line_text(l)) for l in singles)
            if chars and chars in "".join(_core(line_text(l)) for l in fulls):
                lines = fulls
        spans = [s for l in lines for s in l["spans"]]
        text = clean_text("".join(s["text"] for s in spans))
        if not text:
            continue
        size = max(spans, key=lambda s: len(s["text"].strip()))["size"]
        per_line = [len(clean_text("".join(s["text"] for s in l["spans"]))) for l in lines]
        vertical = len(lines) >= 2 and max(per_line) <= 1
        rotated = any(abs(l["dir"][1]) > 0.05 or l["dir"][0] < 0 for l in lines)
        blocks.append(TextBlock(text=text, size=size, bbox=tuple(b["bbox"]), vertical=vertical, rotated=rotated))
    return _drop_duplicate_blocks(blocks)


def _core(text: str) -> str:
    return re.sub(r"[^\w]", "", text)      # 去掉標點與空白，只比對文字本體


def _overlap(a, b) -> float:
    """兩個 bbox 的重疊面積 / 較小者的面積。"""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(1e-6, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _drop_duplicate_blocks(blocks: List[TextBlock]) -> List[TextBlock]:
    """同一段文字被畫兩層（粗體、陰影、或另一層字型）：文字本體相同（或是另一塊的一部分）、位置重疊 → 只留一份，
    優先留文字較長的那份（通常帶標點）。"""
    keep = []
    for b in sorted(blocks, key=lambda b: -len(b.text)):
        key = _core(b.text)
        if len(key) >= 3 and any(key in _core(k.text) and _overlap(b.bbox, k.bbox) > 0.5 for k in keep):
            continue
        keep.append(b)
    ids = {id(k) for k in keep}
    return [b for b in blocks if id(b) in ids]


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _chain(order, ok):
    groups, cur = [], []
    for b in order:
        if cur and ok(cur[-1], b):
            cur.append(b)
        else:
            if cur:
                groups.append(cur)
            cur = [b]
    if cur:
        groups.append(cur)
    return groups


def _group_bbox(group):
    bbox = group[0].bbox
    for g in group[1:]:
        bbox = _union(bbox, g.bbox)
    return bbox


def _merged(group, text=None):
    return TextBlock(text=text if text is not None else "".join(g.text for g in group),
                     size=max(g.size for g in group), bbox=_group_bbox(group))


def _merge_char_blocks(blocks: List[TextBlock]):
    """回傳 (文字區塊, 保底區域)。
    - 單欄直排：同一欄、上下相接的單字區塊 → 合併成一行（由上到下）
    - 兩個相鄰的小區塊 → 合併成一行（由左到右）
    - 保底（不抽文字，保留原樣）：旋轉文字；三個以上相連的小區塊（弧形／散落單字）；
      兩欄以上相鄰且上下重疊的直排（多欄直排）
    保底區域格式：(原因, [被排除的區塊], 區域 bbox 或 None)"""
    fallback = []
    rotated = [b for b in blocks if b.rotated]
    for b in rotated:
        fallback.append(("旋轉文字", [b], None))
    normal = [b for b in blocks if not b.rotated]
    small = [b for b in normal if b.vertical or len(b.text) <= 2]
    rest = [b for b in normal if not (b.vertical or len(b.text) <= 2)]
    cx = lambda b: (b.bbox[0] + b.bbox[2]) / 2
    cy = lambda b: (b.bbox[1] + b.bbox[3]) / 2

    # --- 垂直欄：先依 x 中心分欄，欄內由上到下接起來 ---
    columns = []
    for b in sorted(small, key=cx):
        for col in columns:
            if abs(cx(col[-1]) - cx(b)) < 0.7 * max(col[-1].size, b.size):
                col.append(b)
                break
        else:
            columns.append([b])
    vgroups = []
    for col in columns:
        for g in _chain(sorted(col, key=lambda b: b.bbox[1]),
                        lambda p, b: 0 <= b.bbox[1] - p.bbox[3] < 1.5 * max(p.size, b.size)):
            if len(g) >= 2 or g[0].vertical:
                vgroups.append(g)
    in_v = {id(b) for g in vgroups for b in g}

    # 多欄直排：兩欄中心距離小於 3 個字，且上下範圍有重疊 → 保底
    flagged = set()
    for i in range(len(vgroups)):
        for j in range(i + 1, len(vgroups)):
            a, b = _group_bbox(vgroups[i]), _group_bbox(vgroups[j])
            size = max(vgroups[i][0].size, vgroups[j][0].size)
            if abs((a[0] + a[2]) / 2 - (b[0] + b[2]) / 2) < 3 * size and min(a[3], b[3]) > max(a[1], b[1]):
                flagged.update((i, j))
    merged = []
    for i, g in enumerate(vgroups):
        if i in flagged:
            fallback.append(("多欄直排", g, None))
        else:
            merged.append(_merged(g))

    # --- 水平：沒進直排的小區塊，左右相接 ---
    left = [b for b in small if id(b) not in in_v]
    leftover = []
    for g in _chain(sorted(left, key=lambda b: (b.bbox[0], b.bbox[1])),
                    lambda p, b: abs(cy(p) - cy(b)) < 0.9 * max(p.size, b.size)
                    and -0.3 * p.size <= b.bbox[0] - p.bbox[2] < 1.2 * max(p.size, b.size)):
        if len(g) >= 3:
            fallback.append(("弧形／散落單字", g, None))
        elif len(g) == 2:
            merged.append(_merged(g))
        else:
            leftover.append(g[0])
    return rest + leftover + merged, fallback


def _merge_wrapped_lines(blocks: List[TextBlock]) -> List[TextBlock]:
    """有些 PDF 把同一段的每一行存成獨立區塊。
    上一行寫滿到右邊界、字級相同、行距小於約一行半 → 視為同一段。"""
    if not blocks:
        return blocks
    right = max(b.bbox[2] for b in blocks)
    merged = [blocks[0]]
    for b in blocks[1:]:
        p = merged[-1]
        gap = b.bbox[1] - p.bbox[3]
        if (abs(b.size - p.size) < 0.5 and p.bbox[2] >= right - 1.5 * p.size
                and -0.5 * p.size <= gap < 1.25 * p.size):
            p.text += b.text
            p.bbox = _union(p.bbox, b.bbox)
        else:
            merged.append(b)
    return merged


def _align(b: TextBlock, x0: float, x1: float) -> str:
    w = x1 - x0
    cx = (b.bbox[0] + b.bbox[2]) / 2
    return "center" if abs(cx - (x0 + x1) / 2) < 0.04 * w and (b.bbox[2] - b.bbox[0]) < 0.7 * w else "left"


def _cluster_images(rects: List[fitz.Rect]) -> List[fitz.Rect]:
    rects = [fitz.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out = []
        for r in rects:
            for o in out:
                grown = fitz.Rect(o.x0 - 4, o.y0 - 4, o.x1 + 4, o.y1 + 4)
                if grown.intersects(r):
                    o |= r
                    changed = True
                    break
            else:
                out.append(fitz.Rect(r))
        rects = out
    return rects


def _render_regions(path: str, page_no: int, regions: List[fitz.Rect], keep: List[fitz.Rect],
                    hires: Optional[List[bool]] = None) -> List[ImageBlock]:
    """把圖片區域轉成 JPEG。先把文字從複本頁面刪掉，疊在插圖上的原文才不會進圖裡；
    但「保底區域」（看不懂的文字）要原樣留在圖裡，所以不刪。"""
    if not regions:
        return []
    with fitz.open(path) as copy:
        cp = copy[page_no]
        for tb in cp.get_text("dict")["blocks"]:
            if tb.get("type") != 0:
                continue
            rect = fitz.Rect(tb["bbox"])
            c = fitz.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
            if any(k.contains(c) for k in keep):
                continue
            cp.add_redact_annot(rect, fill=False)
        cp.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        out = []
        for k, r in enumerate(regions):
            r = fitz.Rect(r) & cp.rect
            hi = bool(hires and hires[k])
            max_dpi, max_px = (TABLE_MAX_DPI, TABLE_MAX_PX) if hi else (IMAGE_MAX_DPI, IMAGE_MAX_PX)
            dpi = max(36, int(min(max_dpi, max_px / (r.width / 72))))
            pix = cp.get_pixmap(clip=r, dpi=dpi, alpha=False)
            out.append(ImageBlock(jpeg=pix.tobytes("jpeg", jpg_quality=80),
                                  width_pt=r.width, height_pt=r.height, bbox=tuple(r)))
        return out


BIG_IMAGE_FRACTION = 0.10   # 面積佔整頁 10% 以上才算「大圖」


def _crosses_mid(r: fitz.Rect, mid: float) -> bool:
    left_part, right_part = max(0, min(r.x1, mid) - r.x0), max(0, r.x1 - max(r.x0, mid))
    return left_part > 0.2 * r.width and right_part > 0.2 * r.width


def _bordered_tables(page) -> List[tuple]:
    """有框線的表格（至少 2 列 × 2 欄）的 bbox。沒有框線的表格偵測不到，不處理。"""
    try:
        tables = page.find_tables().tables
    except Exception:
        return []
    return [tuple(t.bbox) for t in tables if t.row_count >= 2 and t.col_count >= 2]


def extract_document(path: str, log: Optional[list] = None, pages: Optional[str] = None,
                     info: Optional[dict] = None) -> List[PageContent]:
    """回傳依輸出順序排好的頁面內容。
    pages：要轉換的原 PDF 頁碼（例如 "1-5, 8"），None 表示全部（上限見 page_selection.MAX_PAGES）。
    log 若給定，會記錄每個被當成圖片保留的保底區域（含有框線的表格）。"""
    result: List[PageContent] = []
    with fitz.open(path) as doc:
        if doc.is_encrypted:
            raise ValueError("PDF 已加密，無法處理")
        selected = set(parse_page_selection(pages, len(doc)))
        if info is not None:
            info["total_pages"] = len(doc)
            info["selected_pages"] = sorted(selected)
        for n, page in enumerate(doc):
            if (n + 1) not in selected:
                continue
            W, H = page.rect.width, page.rect.height
            mid = W / 2
            raw = _text_blocks(page)
            table_rects = _bordered_tables(page)
            in_rect = lambda t, r: r[0] <= (t.bbox[0] + t.bbox[2]) / 2 <= r[2] and r[1] <= (t.bbox[1] + t.bbox[3]) / 2 <= r[3]
            in_table = lambda t: any(in_rect(t, r) for r in table_rects)
            table_blocks = [[t for t in raw if in_rect(t, r)] for r in table_rects]
            texts, fallback = _merge_char_blocks([t for t in raw if not in_table(t)])
            fallback += [("有框線表格", tb, r) for tb, r in zip(table_blocks, table_rects)]

            seen, rects = set(), []
            for i in page.get_image_info():
                key = tuple(round(v) for v in i["bbox"])
                if key not in seen:                     # 圖片與其遮罩常有相同位置，只留一份
                    seen.add(key)
                    rects.append(fitz.Rect(i["bbox"]))

            tcx = lambda t: (t.bbox[0] + t.bbox[2]) / 2
            landscape = W > H
            two_sided = landscape and any(tcx(t) < mid for t in texts) and any(tcx(t) >= mid for t in texts)
            big_cross = landscape and any(_crosses_mid(r, mid) and r.width * r.height >= BIG_IMAGE_FRACTION * W * H
                                          for r in rects)
            if two_sided and big_cross:
                mode, kinds = "unsplit", ["跨頁不切"]
                sides = [(0.0, W)]
            elif two_sided:
                mode, kinds = "split", ["跨頁切開（左）", "跨頁切開（右）"]
                sides = [(0.0, mid), (mid, W)]
            else:
                mode, kinds = "single", ["一般頁"]
                sides = [(0.0, W)]

            def region_of(r: fitz.Rect) -> int:
                if mode != "split":
                    return 0
                if _crosses_mid(r, mid):
                    return 0                            # 跨越中線：不切斷，放左半
                return 0 if (r.x0 + r.x1) / 2 < mid else 1

            # 圖片叢集（每個輸出頁各自合併）
            clusters_by_page = []
            for pi, (x0, x1) in enumerate(sides):
                mine = [r for r in rects if region_of(r) == pi]
                area_min = (x1 - x0) * H * MIN_IMAGE_AREA_FRACTION
                clusters_by_page.append([c for c in _cluster_images(mine) if c.width * c.height >= area_min])
            all_clusters = [c for cl in clusters_by_page for c in cl]

            # 保底區域：已在某張圖裡的不用另外存；不在圖裡的另存成一張圖
            keep_rects, extra_by_page = [], [[] for _ in sides]   # extra：(區域, 是否 inline)
            for reason, group, rect in fallback:
                bb = fitz.Rect(rect if rect else _group_bbox(group))
                keep_rects.append(bb)
                center = fitz.Point((bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2)
                inside = any(c.contains(center) for c in all_clusters)
                if not inside:
                    pad = fitz.Rect(bb.x0 - 3, bb.y0 - 3, bb.x1 + 3, bb.y1 + 3)
                    extra_by_page[region_of(bb)].append((pad, reason == "有框線表格"))
                if log is not None:
                    log.append({"src_no": n + 1, "reason": reason, "bbox": tuple(round(v) for v in bb),
                                "text": "".join(g.text for g in group), "inside_image": inside})

            pending = []
            for pi, (x0, x1) in enumerate(sides):
                if mode == "unsplit":
                    groups = [[t for t in texts if tcx(t) < mid], [t for t in texts if tcx(t) >= mid]]   # 先左半、再右半
                    groups = [_merge_wrapped_lines(sorted(h, key=lambda b: (round(b.bbox[1]), b.bbox[0]))) for h in groups]
                    for h, (hx0, hx1) in zip(groups, [(0.0, mid), (mid, W)]):
                        for t in h:
                            t.align = _align(t, hx0, hx1)
                else:
                    ts = [t for t in texts if mode != "split" or (tcx(t) < mid) == (pi == 0)]
                    ts = _merge_wrapped_lines(sorted(ts, key=lambda b: (round(b.bbox[1]), b.bbox[0])))
                    for t in ts:
                        t.align = _align(t, x0, x1)
                    groups = [ts]
                pending.append((kinds[pi], x1 - x0, groups, clusters_by_page[pi], extra_by_page[pi]))

            regions = [r for _, _, _, cl, ex in pending for r in cl + [e[0] for e in ex]]
            hires = [h for _, _, _, cl, ex in pending for h in [False] * len(cl) + [e[1] for e in ex]]
            imgs = iter(_render_regions(path, n, regions, keep_rects, hires))
            for kind, width, groups, cl, ex in pending:
                top = [next(imgs) for _ in cl]
                inline = []
                for _, is_inline in ex:
                    im = next(imgs)
                    im.inline = is_inline
                    (inline if is_inline else top).append(im)
                if inline:                       # 表格：依上下位置插進文字之間
                    for im in sorted(inline, key=lambda i: i.bbox[1]):
                        g = groups[1 if (mode == "unsplit" and (im.bbox[0] + im.bbox[2]) / 2 >= mid) else 0]
                        idx = next((i for i, e in enumerate(g) if e.bbox[1] > im.bbox[1]), len(g))
                        g.insert(idx, im)
                flow = [e for g in groups for e in g]
                ts = [e for e in flow if isinstance(e, TextBlock)]
                if ts or top or inline:
                    result.append(PageContent(texts=ts, images=sorted(top, key=lambda i: i.bbox[1]),
                                              width=width, src_no=n + 1, kind=kind,
                                              flow=flow if inline else None))
    if not any(pc.texts for pc in result):
        raise ScannedPdfError("這份 PDF 沒有可辨識的文字（可能是掃描檔或純圖片），目前不支援掃描檔。")
    return result


def body_font_size(pages: List[PageContent]) -> float:
    """全文最常見的字級（以字數加權），當作內文大小。"""
    c = Counter()
    for p in pages:
        for t in p.texts:
            c[round(t.size)] += len(t.text)
    return float(c.most_common(1)[0][0])
