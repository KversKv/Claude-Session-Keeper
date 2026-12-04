from __future__ import annotations

import argparse
import logging
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

logger = logging.getLogger(__name__)

SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#111c33"/>
      <stop offset="1" stop-color="#24466a"/>
    </linearGradient>
  </defs>
  <rect x="8" y="8" width="240" height="240" rx="56" fill="url(#bg)"/>
  <rect x="9" y="9" width="238" height="238" rx="55" fill="none" stroke="#ffffff" stroke-opacity="0.12" stroke-width="2"/>
  <path d="M67 158 L55 196 L96 169 Z" fill="#2dd4bf"/>
  <rect x="40" y="43" width="158" height="130" rx="31" fill="#2dd4bf"/>
  <path d="M69 79 H160 M69 108 H158 M69 137 H132" fill="none" stroke="#12304a" stroke-width="13" stroke-linecap="round"/>
  <path d="M170 125 L215 142 V175 C215 204 197 222 170 233 C143 222 125 204 125 175 V142 Z" fill="#fbbf24" stroke="#172b45" stroke-width="8" stroke-linejoin="round"/>
  <path d="M146 178 L163 195 L195 159" fill="none" stroke="#172b45" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def render_png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError(f"无法生成 {size}px PNG")
    buffer.close()
    return bytes(data)


def write_ico(path: Path, frames: list[tuple[int, bytes]]) -> None:
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    payload = bytearray()
    for size, png in frames:
        dimension = 0 if size == 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dimension,
                dimension,
                0,
                0,
                1,
                32,
                len(png),
                offset,
            )
        )
        payload.extend(png)
        offset += len(png)
    path.write_bytes(header + bytes(entries) + bytes(payload))


def generate_icons(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    svg_path = output_dir / "cc-session-keeper.svg"
    png_path = output_dir / "cc-session-keeper.png"
    ico_path = output_dir / "cc-session-keeper.ico"
    svg_path.write_text(SVG_CONTENT, encoding="utf-8", newline="\n")
    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        raise RuntimeError("生成的 SVG 无效")
    frames = [
        (size, render_png(renderer, size)) for size in (16, 24, 32, 48, 64, 128, 256)
    ]
    png_path.write_bytes(frames[-1][1])
    write_ico(ico_path, frames)
    logger.info("已生成图标：%s", ico_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 Claude Session Keeper 图标")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "assets",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    app = QGuiApplication.instance() or QGuiApplication([])
    generate_icons(args.output_dir)
    app.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
