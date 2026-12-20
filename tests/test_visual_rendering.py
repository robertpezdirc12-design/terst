from html.parser import HTMLParser
from pathlib import Path
from html import unescape


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_svg = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "svg":
            self.in_svg = True

    def handle_endtag(self, tag):
        if tag == "svg":
            self.in_svg = False

    def handle_data(self, data):
        if not self.in_svg:
            self.parts.append(data)


def test_dashboard_and_reports_render_charts_as_svg_not_visible_source(seeded_client):
    for path in ("/dashboard/", "/reports/"):
        response = seeded_client.get(path)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert "<svg" in html
        assert "&lt;svg" not in html
        parser = VisibleText()
        parser.feed(html)
        visible = unescape(" ".join(parser.parts))
        assert "<svg" not in visible
        assert "</svg>" not in visible


def test_chart_and_table_layout_is_constrained_for_narrow_viewports():
    css = (Path(__file__).parents[1] / "app/static/css/app.css").read_text()
    assert "overflow-x: hidden" in css
    assert "overflow-x: auto" in css
    assert ".card svg" in css
    assert "max-width: 100%" in css
