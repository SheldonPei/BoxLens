"""Navigation icons and artwork for the BoxLens desktop workspace."""

import customtkinter as ctk
from PIL import Image, ImageDraw

from .common import COLORS


OUTLINES = {
    "overview": (((3, 10), (12, 3), (21, 10), (21, 21), (3, 21), (3, 10)),
                 ((9, 21), (9, 14), (15, 14), (15, 21))),
    "video": (((3, 5), (21, 5), (21, 19), (3, 19), (3, 5)),
              ((10, 8), (16, 12), (10, 16), (10, 8))),
    "annotation": (((9, 4), (4, 4), (4, 9)), ((15, 4), (20, 4), (20, 9)),
                   ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15)),
                   ((9, 9), (15, 9), (15, 15), (9, 15), (9, 9))),
    "quality": (((12, 3), (20, 6), (20, 12), (18, 17), (12, 21), (6, 17), (4, 12), (4, 6), (12, 3)),
                ((8, 12), (11, 15), (16, 9))),
    "batch": (((4, 6), (20, 6)), ((4, 12), (20, 12)), ((4, 18), (20, 18)),
              ((8, 4), (8, 8)), ((15, 10), (15, 14)), ((10, 16), (10, 20))),
    "split": (((12, 4), (12, 12)), ((5, 19), (5, 12), (19, 12), (19, 19)), ((12, 12), (12, 19))),
    "ai": (((12, 3), (14, 9), (20, 12), (14, 14), (12, 21), (10, 14), (4, 12), (10, 9), (12, 3)),
           ((19, 3), (19, 7)), ((17, 5), (21, 5))),
    "recognition": (((9, 4), (4, 4), (4, 9)), ((15, 4), (20, 4), (20, 9)),
                    ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15)),
                    ((3, 12), (21, 12))),
    "training": (((3, 4), (3, 21), (21, 21)), ((6, 16), (11, 11), (14, 14), (21, 6)),
                 ((17, 6), (21, 6), (21, 10))),
    "evaluation": (((4, 4), (20, 4), (20, 20), (4, 20), (4, 4)), ((12, 4), (12, 20)), ((4, 12), (20, 12))),
    "models": (((12, 3), (21, 8), (21, 16), (12, 21), (3, 16), (3, 8), (12, 3)),
               ((3, 8), (12, 13), (21, 8)), ((12, 13), (12, 21))),
    "settings": (((12, 3), (16, 4), (17, 7), (20, 8), (21, 12), (20, 16), (17, 17),
                  (16, 20), (12, 21), (8, 20), (7, 17), (4, 16), (3, 12), (4, 8),
                  (7, 7), (8, 4), (12, 3)),
                 ((12, 8), (15, 9), (16, 12), (15, 15), (12, 16), (9, 15), (8, 12), (9, 9), (12, 8))),
    "repository": (((11, 5), (5, 5), (5, 19), (19, 19), (19, 13)),
                   ((14, 4), (20, 4), (20, 10)), ((20, 4), (10, 14))),
    "sponsor": (((12, 20), (4, 12), (3, 9), (4, 6), (7, 4), (10, 5), (12, 8), (14, 5),
                 (17, 4), (20, 6), (21, 9), (20, 12), (12, 20)),),
    "folder": (((3, 19), (3, 5), (10, 5), (12, 8), (21, 8), (21, 19), (3, 19)),),
    "tasks": (((4, 6), (7, 6)), ((10, 6), (20, 6)), ((4, 12), (7, 12)), ((10, 12), (20, 12)),
              ((4, 18), (7, 18)), ((10, 18), (20, 18))),
    "image": (((3, 4), (21, 4), (21, 20), (3, 20), (3, 4)),
              ((3, 16), (8, 12), (12, 15), (16, 10), (21, 16)), ((8, 7), (10, 7), (10, 9), (8, 9), (8, 7))),
    "arrow": (((5, 12), (19, 12)), ((13, 6), (19, 12), (13, 18))),
}


def icon(name, size=18, inks=None):
    pictures = []
    for ink in inks or COLORS["primary"]:
        picture = Image.new("RGBA", (96, 96))
        draw = ImageDraw.Draw(picture)
        for path in OUTLINES[name]:
            draw.line([(x * 4, y * 4) for x, y in path], fill=ink, width=6, joint="curve")
        pictures.append(picture)
    return ctk.CTkImage(pictures[0], pictures[-1], size=(size, size))


def brand_image():
    image = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 95, 95), radius=22, fill=COLORS["primary"][0])
    for x, y, dx, dy in ((22, 22, 1, 1), (74, 22, -1, 1), (22, 74, 1, -1), (74, 74, -1, -1)):
        draw.line((x + 17 * dx, y, x, y, x, y + 17 * dy), fill="#ffffff", width=5)
    draw.ellipse((41, 41, 55, 55), fill="#a4e3ff")
    return image


def dataset_art():
    """A detection overlay on a schematic camera view."""
    art = Image.new("RGBA", (620, 394))
    draw = ImageDraw.Draw(art)
    draw.rounded_rectangle((38, 34, 582, 360), radius=29, fill="#193757", outline="#496c8d", width=2)
    for x in range(72, 568, 28):
        for y in range(66, 340, 28):
            draw.ellipse((x, y, x + 2, y + 2), fill="#53799e")
    draw.line((309, 62, 309, 333), fill="#406688", width=2)
    draw.line((63, 197, 557, 197), fill="#406688", width=2)

    draw.rounded_rectangle((169, 113, 449, 280), radius=51, fill="#2c5479", outline="#79a8cf", width=3)
    draw.rounded_rectangle((186, 131, 432, 262), radius=38, outline="#426d92", width=3)
    for cx in (221, 397):
        draw.ellipse((cx - 20, 177, cx + 20, 217), fill="#17324c", outline="#88b1d4", width=3)
    draw.ellipse((259, 147, 359, 247), fill="#1c3b59", outline="#9ec8ec", width=3)
    draw.ellipse((277, 165, 341, 229), outline="#5f8aaf", width=3)
    draw.ellipse((300, 188, 318, 206), fill="#a4e3ff")

    draw.rectangle((145, 90, 473, 305), outline="#588bc0", width=2)
    for x, y, dx, dy in ((145, 90, 1, 1), (473, 90, -1, 1), (145, 305, 1, -1), (473, 305, -1, -1)):
        draw.line((x + 27 * dx, y, x, y, x, y + 27 * dy), fill="#a4e3ff", width=5)
    return ctk.CTkImage(art, size=(310, 197))
