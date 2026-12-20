"""HTML primitives shared by the mode and configuration reports."""

from html import escape

_NAMES = {
    "qwen3.8:27b": "Qwen 3.8 27B",
    "gemma4:e2b": "Gemma 4 E2B",
    "gemma3:4b": "Gemma 3 4B",
    "hf.co/openbmb/MiniCPM5-2B-GGUF:Q4_K_M": "MiniCPM 5 2B",
    "gpt-oss:20b": "GPT-OSS 20B",
}


def model_name(label: str) -> str:
    base = label.partition("@")[0]
    return escape(_NAMES.get(base, base))


def fraction(a: int, b: int) -> str:
    return f"{a}/{b}" if b else "n/a"


def table(headings: list[str], rows: list[tuple[str, list[str]]], matrix: bool = False) -> str:
    header = "".join(f'<th scope="col">{v}</th>' for v in headings)
    body = "".join(f'<tr><th scope="row">{k}</th>{"".join(cells)}</tr>' for k, cells in rows)
    cls = ' class="matrix"' if matrix else ""
    return (
        f'<div class="scroll" tabindex="0"><table{cls}><thead><tr>{header}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )
