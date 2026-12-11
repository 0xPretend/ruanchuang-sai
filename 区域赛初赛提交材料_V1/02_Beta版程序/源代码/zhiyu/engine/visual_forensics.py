"""Multimodal Visual Forensics & Reverse Image Bridge (CPU-friendly, real ELA + pHash + RapidOCR).

Bridges visual evidence directly into MAR multi-agent debate even when the LLM backbone is text-primary (e.g., DeepSeek).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import threading
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops, ImageEnhance, ImageStat

logger = logging.getLogger(__name__)

_ocr_lock = threading.Lock()
_ocr_engine = None
_ocr_failed = False

# Content-Addressed Visual Forensics LRU Cache (Facade + Flyweight/Cache Pattern)
# Eliminates redundant ONNX RapidOCR & JPEG ELA recompression during V1->V2 cross-device reversals.
_cache_lock = threading.Lock()
_FORENSICS_CACHE_MAX = 64
_forensics_cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_cache_hits = 0
_cache_misses = 0


def get_forensics_cache_stats() -> Dict[str, Any]:
    with _cache_lock:
        total = _cache_hits + _cache_misses
        return {
            "entries": len(_forensics_cache),
            "max_entries": _FORENSICS_CACHE_MAX,
            "hits": _cache_hits,
            "misses": _cache_misses,
            "hit_rate": round(_cache_hits / total, 4) if total else 0.0,
        }


def clear_forensics_cache() -> None:
    global _cache_hits, _cache_misses
    with _cache_lock:
        _forensics_cache.clear()
        _cache_hits = 0
        _cache_misses = 0


def _get_ocr():
    global _ocr_engine, _ocr_failed
    if _ocr_failed:
        return None
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                try:
                    from rapidocr_onnxruntime import RapidOCR

                    _ocr_engine = RapidOCR()
                except Exception as exc:
                    logger.warning("RapidOCR unavailable: %s", exc)
                    _ocr_failed = True
                    return None
    return _ocr_engine


def compute_dhash(img: Image.Image, hash_size: int = 8) -> str:
    """Compute 64-bit difference perceptual hash (pHash/dHash family)."""
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data()) if hasattr(gray, "get_flattened_data") else list(gray.getdata())
    bits = []
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            bits.append("1" if pixels[row_start + col] > pixels[row_start + col + 1] else "0")
    return f"{int(''.join(bits), 2):016x}"


def hamming_distance(hex_a: str, hex_b: str) -> int:
    if not hex_a or not hex_b or len(hex_a) != len(hex_b):
        return 64
    return (int(hex_a, 16) ^ int(hex_b, 16)).bit_count()


def run_ela(img: Image.Image, quality: int = 90) -> Tuple[Dict[str, Any], Image.Image]:
    """Perform Error Level Analysis (ELA) to surface localized recompression / splicing anomalies."""
    rgb = img.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    resaved = Image.open(buf).convert("RGB")
    diff = ImageChops.difference(rgb, resaved)
    stat = ImageStat.Stat(diff)
    mean_diff = sum(stat.mean) / 3.0
    std_diff = sum(stat.stddev) / 3.0
    extrema = diff.getextrema()
    max_diff = max(hi for _, hi in extrema)

    # Grid-level localized ELA spike detection (8x6 patches): localized splices create sharp hot patches
    w, h = diff.size
    cols, rows = 8, 6
    pw, ph = max(w // cols, 1), max(h // rows, 1)
    patch_means = []
    for r in range(rows):
        for c in range(cols):
            box = (c * pw, r * ph, min((c + 1) * pw, w), min((r + 1) * ph, h))
            patch_means.append(sum(ImageStat.Stat(diff.crop(box)).mean) / 3.0)
    patch_means.sort()
    median_patch = patch_means[len(patch_means) // 2] if patch_means else mean_diff
    peak_patch = patch_means[-1] if patch_means else mean_diff
    localized_ratio = (peak_patch + 0.5) / (median_patch + 0.5)

    # Enhance ELA visual heatmap for UI preview
    scale = 255.0 / max(max_diff, 1)
    ela_vis = ImageEnhance.Brightness(diff).enhance(min(scale * 0.85, 22.0))

    # Calibrated localized tampering score (clean graphics/photos stay low; localized high-freq splices spike)
    anomaly_score = min(
        1.0,
        round(
            min(std_diff / 10.0, 1.0) * 0.35
            + min(max(localized_ratio - 2.0, 0.0) / 14.0, 1.0) * 0.45
            + min(max_diff / 140.0, 1.0) * 0.20,
            3,
        ),
    )
    if anomaly_score >= 0.65:
        ela_level = "high_anomaly"
        ela_note = f"检测到局部压缩误差显著不均（热区峰值/中位比 {localized_ratio:.1f}×），存在拼接、涂改或合成伪造风险。"
    elif anomaly_score >= 0.38:
        ela_level = "moderate_anomaly"
        ela_note = f"局部边缘存在中度重压缩差异（峰值比 {localized_ratio:.1f}×，可能为二次截图、加字海报或轻度编辑）。"
    else:
        ela_level = "normal"
        ela_note = "全局压缩误差分布均匀，未见明显局部拼接痕迹。"

    metrics = {
        "mean_error": round(mean_diff, 2),
        "std_error": round(std_diff, 2),
        "max_error": int(max_diff),
        "localized_ratio": round(localized_ratio, 2),
        "anomaly_score": anomaly_score,
        "level": ela_level,
        "note": ela_note,
    }
    return metrics, ela_vis


def extract_ocr_text(image_path: Path) -> List[str]:
    ocr = _get_ocr()
    if ocr is None:
        return []
    try:
        result, _ = ocr(str(image_path))
        if not result:
            return []
        lines = []
        for item in result:
            if len(item) >= 2 and isinstance(item[1], str):
                txt = item[1].strip()
                if txt:
                    lines.append(txt)
        return lines[:20]
    except Exception as exc:
        logger.warning("OCR extraction failed for %s: %s", image_path, exc)
        return []


@dataclass
class ReverseImageMatch:
    source_id: str
    title: str
    source_url: str
    original_date: str
    caption: str
    hamming_distance: int
    similarity: float
    tag: str = "archive_match"


@dataclass
class VisualForensicReport:
    has_image: bool = False
    asset_id: str = ""
    width: int = 0
    height: int = 0
    format: str = ""
    phash: str = ""
    sha256: str = ""
    ocr_lines: List[str] = field(default_factory=list)
    ela: Dict[str, Any] = field(default_factory=dict)
    ela_preview_asset: Optional[str] = None
    reverse_matches: List[Dict[str, Any]] = field(default_factory=list)
    visual_flags: List[str] = field(default_factory=list)
    summary_text: str = "本事件未附带图像输入。"
    cache_hit: bool = False
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def inspect_image(
    image_path: Path,
    asset_id: str = "",
    reference_index: Optional[List[Dict[str, Any]]] = None,
    ela_output_dir: Optional[Path] = None,
    phash_threshold: int = 14,
    use_cache: bool = True,
) -> VisualForensicReport:
    """Run full local visual forensics: metadata + dHash/pHash reverse match + ELA + RapidOCR."""
    global _cache_hits, _cache_misses
    t0 = time.perf_counter()
    if not image_path or not image_path.is_file():
        return VisualForensicReport(has_image=False)

    raw_bytes = image_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    ref_sig = len(reference_index or [])
    cache_key = f"{sha256}:{phash_threshold}:{ref_sig}"

    if use_cache:
        with _cache_lock:
            cached = _forensics_cache.get(cache_key)
            if cached is not None:
                _forensics_cache.move_to_end(cache_key)
                _cache_hits += 1
                ela_preview_name = None
                if ela_output_dir is not None and cached.get("ela_png_bytes"):
                    ela_output_dir.mkdir(parents=True, exist_ok=True)
                    ela_file = ela_output_dir / f"ela_{sha256[:16]}.png"
                    if not ela_file.exists():
                        ela_file.write_bytes(cached["ela_png_bytes"])
                    ela_preview_name = ela_file.name
                rep_dict = dict(cached["report"])
                rep_dict["asset_id"] = asset_id
                rep_dict["ela_preview_asset"] = ela_preview_name
                rep_dict["cache_hit"] = True
                rep_dict["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                return VisualForensicReport(**rep_dict)
            _cache_misses += 1

    ela_png_bytes: Optional[bytes] = None
    with Image.open(io.BytesIO(raw_bytes)) as img:
        width, height = img.size
        fmt = img.format or image_path.suffix.lstrip(".").upper()
        phash = compute_dhash(img)
        ela_metrics, ela_vis = run_ela(img)

        png_buf = io.BytesIO()
        ela_vis.save(png_buf, format="PNG")
        ela_png_bytes = png_buf.getvalue()

        ela_preview_name = None
        if ela_output_dir is not None:
            ela_output_dir.mkdir(parents=True, exist_ok=True)
            ela_file = ela_output_dir / f"ela_{sha256[:16]}.png"
            if not ela_file.exists():
                ela_file.write_bytes(ela_png_bytes)
            ela_preview_name = ela_file.name

    ocr_lines = extract_ocr_text(image_path)
    ocr_joined = " ".join(ocr_lines)

    reverse_matches: List[Dict[str, Any]] = []
    visual_flags: List[str] = []

    if ela_metrics.get("level") == "high_anomaly":
        visual_flags.append("ELA 局部篡改/合成高异常")
    elif ela_metrics.get("level") == "moderate_anomaly":
        visual_flags.append("ELA 局部重压缩中度差异")

    # Detect explicit synthetic/AIGC markers or watermarks in OCR
    lower_ocr = ocr_joined.lower()
    if any(k in lower_ocr for k in ("ai生成", "aigc", "midjourney", "合成示意", "sora", "ai 合成")):
        visual_flags.append("图内识别出 AI 合成/生成提示水印")
    if any(k in ocr_joined for k in ("转发", "群聊", "截图", "微信")):
        visual_flags.append("图像为聊天或信息流二次截图")

    # Reverse Image Search against verified reference pHash index (Paper §4.3.2 Eq.7-8)
    for ref in reference_index or []:
        ref_hash = ref.get("phash", "")
        ref_sha = ref.get("sha256", "")
        ref_keywords = ref.get("ocr_keywords", [])
        dist = 0 if (ref_sha and ref_sha == sha256) else hamming_distance(phash, ref_hash)
        kw_hits = sum(1 for kw in ref_keywords if kw and kw.lower() in lower_ocr)
        if dist <= phash_threshold or (ref_keywords and kw_hits >= max(2, len(ref_keywords) - 1)):
            sim = round(max(0.0, 1.0 - dist / 64.0), 3)
            reverse_matches.append(
                asdict(
                    ReverseImageMatch(
                        source_id=ref["id"],
                        title=ref["title"],
                        source_url=ref.get("source_url", ""),
                        original_date=ref.get("original_date", ""),
                        caption=ref.get("caption", ""),
                        hamming_distance=dist,
                        similarity=sim,
                        tag=ref.get("tag", "phash_match"),
                    )
                )
            )
            if ref.get("tag") == "old_image_archive":
                visual_flags.append(f"反图溯源命中历史档案（{ref.get('original_date', '历史')}）")
            elif ref.get("tag") == "aigc_forged_archive":
                visual_flags.append("视觉取证命中典型 AI 伪造特征图")
            elif ref.get("tag") == "verified_authentic_photo":
                visual_flags.append("反图溯源命中已验证真实报道原图")

    reverse_matches.sort(key=lambda m: m["hamming_distance"])

    parts = [
        f"图像尺寸 {width}×{height} ({fmt})，感知哈希 pHash={phash}。",
        f"ELA 篡改检测：{ela_metrics['note']}（异常度 {ela_metrics['anomaly_score']}）。",
    ]
    if ocr_lines:
        parts.append("图内 OCR 识别文字：「" + " / ".join(ocr_lines[:6]) + "」。")
    else:
        parts.append("图内未识别到显著印刷文字。")
    if reverse_matches:
        top = reverse_matches[0]
        parts.append(
            f"反向搜图命中历史记录【{top['title']}】（原始日期：{top['original_date']}，汉明距离 d={top['hamming_distance']}）：{top['caption']}"
        )
    else:
        parts.append("反向搜图未命中已知旧图库（需结合文本与外部事实进一步判别）。")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    report = VisualForensicReport(
        has_image=True,
        asset_id=asset_id,
        width=width,
        height=height,
        format=fmt,
        phash=phash,
        sha256=sha256,
        ocr_lines=ocr_lines,
        ela=ela_metrics,
        ela_preview_asset=ela_preview_name,
        reverse_matches=reverse_matches[:3],
        visual_flags=visual_flags,
        summary_text="\n".join(parts),
        cache_hit=False,
        elapsed_ms=elapsed_ms,
    )
    if use_cache:
        with _cache_lock:
            _forensics_cache[cache_key] = {
                "report": report.to_dict(),
                "ela_png_bytes": ela_png_bytes,
            }
            _forensics_cache.move_to_end(cache_key)
            while len(_forensics_cache) > _FORENSICS_CACHE_MAX:
                _forensics_cache.popitem(last=False)
    return report
