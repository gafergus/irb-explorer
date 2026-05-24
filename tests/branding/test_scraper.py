from pathlib import Path

from branding.scraper import scrape_html

FIXTURES = Path(__file__).parent / "fixtures"


def test_scraper_extracts_theme_color_and_fonts_from_serif_fixture():
    html = (FIXTURES / "serif_university.html").read_text()
    candidates = scrape_html(html, base_url="https://example.edu")
    assert "#a51c30" in candidates["theme_colors"]
    families = {f["family"] for f in candidates["google_fonts"]}
    assert "Crimson Text" in families and "Inter" in families
    icons = candidates["icons"]
    assert any(i["href"].endswith("/assets/shield.svg") and i["type"] == "image/svg+xml" for i in icons)
    assert any(i["href"].endswith("apple-touch-icon.png") for i in icons)
    assert candidates["og_image"] == "https://example.edu/og.png"
    assert candidates["site_name"] == "Veritas University"


def test_scraper_handles_hospital_fixture():
    html = (FIXTURES / "sans_hospital.html").read_text()
    c = scrape_html(html, base_url="https://example.org")
    assert "#0066b2" in c["theme_colors"]
    assert any(f["family"] == "Source Sans 3" for f in c["google_fonts"])
