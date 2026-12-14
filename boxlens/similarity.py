"""Compare local dataset images with several similarity metrics."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict

from PIL import Image, ImageChops, ImageMath, ImageStat

from .data import Cancelled, Sample, image_signature
from .inference import read_sample_image


_METHODS = {"exact", "phash", "ssim", "histogram"}
_SIZE = 32
_DCT_COS = tuple(
    tuple(math.cos((2 * position + 1) * frequency * math.pi / (2 * _SIZE)) for position in range(_SIZE))
    for frequency in range(8)
)


def _phash(image: Image.Image) -> int:
    """Return a 63-bit DCT perceptual hash."""
    pixels = list(image.convert("L").resize((_SIZE, _SIZE), Image.Resampling.LANCZOS).getdata())
    horizontal = [
        [sum(pixels[row * _SIZE + x] * _DCT_COS[u][x] for x in range(_SIZE)) for u in range(8)]
        for row in range(_SIZE)
    ]
    coefficients = [
        sum(horizontal[y][u] * _DCT_COS[v][y] for y in range(_SIZE))
        for v in range(8) for u in range(8) if (u, v) != (0, 0)
    ]
    median = sorted(coefficients)[len(coefficients) // 2]
    return sum((value > median) << index for index, value in enumerate(coefficients))


def _phash_bands(fingerprint: int, distance: int):
    # If two hashes differ in at most `distance` bits, one of distance+1
    # disjoint bands must be identical (pigeonhole principle).
    count = distance + 1
    base, extra = divmod(63, count)
    offset = 0
    for band in range(count):
        width = base + (band < extra)
        mask = (1 << width) - 1
        yield band, (fingerprint >> offset) & mask
        offset += width


def _histogram(image: Image.Image) -> tuple[float, ...]:
    hsv = image.convert("HSV").resize((64, 64), Image.Resampling.LANCZOS)
    bins = [0] * (16 * 4 * 4)
    for hue, saturation, value in hsv.getdata():
        index = (hue * 16 // 256) * 16 + (saturation * 4 // 256) * 4 + value * 4 // 256
        bins[index] += 1
    total = sum(bins)
    return tuple(count / total for count in bins)


def _ssim(left: Image.Image, right: Image.Image) -> float:
    left_stats, right_stats = ImageStat.Stat(left), ImageStat.Stat(right)
    mean_left, mean_right = left_stats.mean[0], right_stats.mean[0]
    variance_left, variance_right = left_stats.stddev[0] ** 2, right_stats.stddev[0] ** 2
    difference = ImageChops.difference(left, right).convert("F")
    squared = ImageMath.eval("a * a", a=difference)
    mse = ImageStat.Stat(squared).mean[0]
    covariance = (variance_left + variance_right + (mean_left - mean_right) ** 2 - mse) / 2
    c1, c2 = 6.5025, 58.5225
    denominator = (mean_left ** 2 + mean_right ** 2 + c1) * (variance_left + variance_right + c2)
    score = ((2 * mean_left * mean_right + c1) * (2 * covariance + c2) / denominator) * 100
    return max(-100.0, min(100.0, score))


def find_similar_images(
    samples,
    *,
    method="phash",
    threshold=6,
    progress=None,
    cancelled=None,
    limit=1000,
):
    """Return matching image pairs, skipped images, and whether the result limit was reached.

    pHash uses Hamming distance (lower is more similar); the other methods use
    a 0–100 similarity score (higher is more similar).
    """
    if method not in _METHODS:
        raise ValueError("不支持的相似度算法。")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        raise ValueError("阈值必须是有限数字。")
    if method == "phash":
        if int(threshold) != threshold or not 0 <= threshold <= 63:
            raise ValueError("pHash 阈值必须是 0 到 63 的整数。")
    elif not 0 <= threshold <= 100:
        raise ValueError("相似度阈值必须在 0 到 100 之间。")
    if type(limit) is not int or limit < 1:
        raise ValueError("结果上限必须是正整数。")

    samples = tuple(samples)
    pairs, skipped, fingerprints = [], [], []
    exact_index = defaultdict(list)
    hash_index = defaultdict(list)
    color_index = defaultdict(list)

    def check_cancel():
        if cancelled and cancelled():
            raise Cancelled("相似度检测已取消。")

    for done, sample in enumerate(samples, 1):
        check_cancel()
        if progress:
            progress(done - 1, len(samples), sample.key)
        try:
            if method == "exact":
                if image_signature(sample.image_path) != sample.image_signature:
                    raise ValueError("图片在数据集扫描后发生变化，请重新扫描。")
                digest = hashlib.sha256()
                with sample.image_path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        check_cancel()
                        digest.update(chunk)
                if image_signature(sample.image_path) != sample.image_signature:
                    raise ValueError("检测期间图片发生变化，请重新扫描。")
                fingerprint = digest.digest()
            else:
                with read_sample_image(sample) as image:
                    if method == "phash":
                        fingerprint = _phash(image)
                    elif method == "ssim":
                        gray = image.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
                        fingerprint = gray.copy()
                    else:
                        fingerprint = _histogram(image)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            skipped.append((sample.key, str(error)))
            fingerprints.append(None)
            continue

        if method == "exact":
            candidates = tuple(exact_index[fingerprint])
        elif method == "phash":
            bands = tuple(_phash_bands(fingerprint, int(threshold)))
            candidates = sorted({index for band in bands for index in hash_index[band]})
        elif method == "ssim":
            candidates = range(len(fingerprints))
        elif threshold == 0:
            candidates = range(len(fingerprints))
        else:
            candidates = sorted({index for color, amount in enumerate(fingerprint) if amount
                                 for index in color_index[color]})

        for compared, index in enumerate(candidates):
            if compared % 16 == 0:
                check_cancel()
                if progress:
                    progress(done - 1, len(samples), f"比较图片：{sample.key}")
            previous = fingerprints[index]
            if previous is None:
                continue
            if method == "exact":
                score = 100.0
            elif method == "phash":
                score = float((fingerprint ^ previous).bit_count())
                if score > threshold:
                    continue
            elif method == "ssim":
                score = _ssim(fingerprint, previous)
                if score < threshold:
                    continue
            else:
                score = 100 * sum(min(left, right) for left, right in zip(fingerprint, previous))
                if score < threshold:
                    continue
            pairs.append((samples[index], sample, score))
            if len(pairs) >= limit:
                return tuple(pairs), tuple(skipped), True

        index = len(fingerprints)
        fingerprints.append(fingerprint)
        if method == "exact":
            exact_index[fingerprint].append(index)
        elif method == "phash":
            for band in _phash_bands(fingerprint, int(threshold)):
                hash_index[band].append(index)
        elif method == "histogram":
            for color, amount in enumerate(fingerprint):
                if amount:
                    color_index[color].append(index)

    return tuple(pairs), tuple(skipped), False
