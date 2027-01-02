"""Export web artwork from the approved school logo without redrawing it."""
import base64
import io
from pathlib import Path

from PIL import Image

root = Path(__file__).resolve().parents[1]
original = Image.open(root / "assets/standard-height-logo.jpg").convert("RGB")
static = root / "static"
original.save(static / "school-crest-full.webp", "WEBP", quality=88, method=6)
thumbnail = original.copy()
thumbnail.thumbnail((160, 160))
thumbnail.save(static / "school-crest.webp", "WEBP", quality=86, method=6)
watermark = original.copy()
watermark.thumbnail((420, 420))
buffer = io.BytesIO()
watermark.save(buffer, "WEBP", quality=84, method=6)
encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
width, height = original.size
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
       f'role="img" aria-label="Standard Height International School crest">'
       f'<image width="{width}" height="{height}" href="data:image/webp;base64,{encoded}"/></svg>')
(static / "school-crest.svg").write_text(svg, encoding="utf-8")
