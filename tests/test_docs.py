"""The published docs follow the package rules: no em dash, no advice wording, no data-caching claims.

Offline: these tests only read files in the repository.
"""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ["README.md", "llms.txt", "docs/sell-window.md", "article-flashalpha-python-sdk.md", "AGENTS.md"]
SELL_WINDOW_DOCS = ["README.md", "llms.txt", "docs/sell-window.md", "AGENTS.md"]

EM_DASH = chr(0x2014)  # built from its code point so this file holds no literal em dash

# Phrases that must not appear anywhere in the docs above (compared in lower case).
BANNED = [
    "institutional-grade",
    "precomputed",
    "pre-computed",
    "cached",  # FlashAlpha computes on demand
    "you should",
    "should you",
]

# Backtest figures, sizing and advice-like copy that must not come back to the sell-window text.
SELL_WINDOW_BANNED = [
    "5 million",
    "backtests led",
    "wiped out",
    "earn more",
    "hands you the trades",
    "trades to place",
    "strikes to trade",
    "why you can trust",
    "sharpe",
    "drawdown",
    "p&l",
    "worst month",
    "worst day",
    "size up",
    "should i",
    "discord",
    "complete-guide-trading-sell-window",
    "when-not-to-sell-options",
]

# Backtest figures by shape rather than by value, so this file republishes none of them:
# dollar amounts ("$1.2M", "$12,345") and performance percentages ("40% more", "beat 70%").
FIGURE_PATTERNS = [
    re.compile(r"\$\s?\d[\d,]*(\.\d+)?\s?[mk]\b", re.IGNORECASE),
    re.compile(r"\$\s?\d{1,3}(,\d{3})+"),
    re.compile(r"\d+(\.\d+)?%\s+(more|less|lower|higher|better|worse)\b", re.IGNORECASE),
    re.compile(r"\bbeat\s+\d+(\.\d+)?%", re.IGNORECASE),
]

TITLE = "sell-window: sell or skip per expiry (SPY, QQQ, IWM)"
PLAN = "Basic or higher applied only through November 2026"
BACKTEST_URL = "https://flashalpha.com/articles/sell-window-backtest-every-trade-2018-2026"


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def _section(text, heading):
    """The text from ``heading`` to the next heading of the same or a higher level."""
    start = text.index(heading)
    level = len(heading) - len(heading.lstrip("#"))
    pattern = re.compile(r"^#{1,%d} " % level, re.MULTILINE)
    end = pattern.search(text, start + len(heading))
    return text[start:end.start() if end else len(text)]


def _sell_window_text(name):
    text = _read(name)
    if name == "docs/sell-window.md":
        return text
    return _section(text, "## " + TITLE)


def _python_blocks(text):
    return re.findall(r"```python\n(.*?)\n```", text, re.DOTALL)


@pytest.mark.parametrize("name", DOCS)
def test_no_em_dash(name):
    lines = [n for n, line in enumerate(_read(name).splitlines(), 1) if EM_DASH in line]
    assert not lines, f"{name}: em dash on lines {lines}"


@pytest.mark.parametrize("name", DOCS)
@pytest.mark.parametrize("phrase", BANNED)
def test_no_banned_phrase(name, phrase):
    assert phrase not in _read(name).lower(), f"{name} contains {phrase!r}"


@pytest.mark.parametrize("name", SELL_WINDOW_DOCS)
def test_sell_window_text_is_descriptive(name):
    text = _sell_window_text(name)
    assert TITLE in text
    assert "GET /v1/strategies/sell-window/{symbol}" in text or "/v1/strategies/sell-window/{symbol}" in text
    for word in ("sell", "skip", "unavailable", "candidate", "exit"):
        assert word in text
    assert PLAN in text
    lower = text.lower()
    found = [phrase for phrase in SELL_WINDOW_BANNED if phrase in lower]
    assert not found, f"{name}: {found}"
    figures = [m.group(0) for p in FIGURE_PATTERNS for m in p.finditer(text)]
    assert not figures, f"{name}: backtest-style figures {figures}"


@pytest.mark.parametrize("sample", [
    "made $1.2M in total",  # invented values
    "made $12,345 over the period",
    "a $400k drawdown",
    "you earn 40% more",
    "it beat 70% of them",
])
def test_figure_patterns_catch_backtest_figures(sample):
    assert any(p.search(sample) for p in FIGURE_PATTERNS)


@pytest.mark.parametrize("sample", [
    "a bid/ask spread of at most 20% of the mid",
    "Multiply by 100 for one unit in dollars.",
    "within 0.05 of it",
])
def test_figure_patterns_leave_contract_rules_alone(sample):
    assert not any(p.search(sample) for p in FIGURE_PATTERNS)


def test_sell_window_samples_are_labelled_sample_data():
    text = _read("docs/sell-window.md")
    blocks = re.findall(r"(.{0,200})```json\n", text, re.DOTALL)
    assert blocks
    for before in blocks:
        assert "Sample data" in before


@pytest.mark.parametrize("name", SELL_WINDOW_DOCS)
def test_sell_window_keeps_one_backtest_link(name):
    assert _sell_window_text(name).count(BACKTEST_URL) == 1


def test_readme_method_table_row_is_descriptive():
    row = next(line for line in _read("README.md").splitlines() if line.startswith("| `fa.sell_window("))
    assert "sell, skip or unavailable per expiry" in row
    assert "Growth+" in row
    assert "trades to place" not in row


def test_pyproject_describes_sell_window_neutrally():
    pyproject = _read("pyproject.toml")
    assert "the sell-window per-expiry sell or skip endpoint" in pyproject
    assert "for option sellers" not in pyproject
    assert EM_DASH not in pyproject


def test_article_quick_start_runs_on_a_free_key():
    article = _read("article-flashalpha-python-sdk.md")
    assert "GEX for SPY in 3 lines" not in article
    assert "GEX for AAPL on a Free key" in article
    first = _python_blocks(article)[0]
    ast.parse(first)
    assert 'fa.options("AAPL")' in first
    assert 'fa.gex("AAPL", expiration=expiry)' in first
    assert "SPY" not in first
    assert "gamma_flip_status" in first


def test_article_key_levels_example_reads_real_fields():
    article = _read("article-flashalpha-python-sdk.md")
    block = next(b for b in _python_blocks(article) if "exposure_levels" in b)
    ast.parse(block)
    assert 'exposure_levels("AAPL")' in block
    assert "max_pain" not in block  # the levels endpoint has no max_pain field
    assert "gamma_flip_status" in block


def test_article_0dte_and_vrp_sentences_are_descriptive():
    lower = _read("article-flashalpha-python-sdk.md").lower()
    for phrase in ("sellers profit", "favoring premium sellers", "favouring", "collect as theta"):
        assert phrase not in lower
    assert "vrp is implied volatility minus realized volatility" in lower


@pytest.mark.parametrize("name", DOCS)
def test_every_python_block_parses(name):
    blocks = _python_blocks(_read(name))
    assert blocks
    for block in blocks:
        ast.parse(block)
