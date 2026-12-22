"""Word formula (OMML) and chart (DrawingML) conversion."""

from __future__ import annotations

from lxml import etree
import pytest

from inkcraft.docparse.docx_chart import parse_drawingml_chart_xml
from inkcraft.docparse.docx_omml import NS, clean_latex, omml_to_latex


def _latex(body: str) -> str:
    return clean_latex(omml_to_latex(etree.fromstring(f'<m:oMath xmlns:m="{NS["m"]}">{body}</m:oMath>')))


def _r(text: str, *, normal: bool = False) -> str:
    props = "<m:rPr><m:nor/></m:rPr>" if normal else ""
    return f"<m:r>{props}<m:t>{text}</m:t></m:r>"


def _e(text: str) -> str:
    return f"<m:e>{_r(text)}</m:e>"


@pytest.mark.parametrize(
    ("omml", "latex"),
    [
        (_r("α≤β−1"), r"\alpha \leq \beta -1"),
        (_r("速度", normal=True), r"\text{速度}"),
        (_r("sin", normal=True) + _r("x"), r"\sin x"),
        (f"<m:f><m:num>{_r('a')}</m:num><m:den>{_r('b')}</m:den></m:f>", r"\frac{a}{b}"),
        (
            f'<m:f><m:fPr><m:type m:val="lin"/></m:fPr><m:num>{_r("a")}</m:num><m:den>{_r("b")}</m:den></m:f>',
            "(a)/(b)",
        ),
        (f"<m:sSup>{_e('x')}<m:sup>{_r('2')}</m:sup></m:sSup>", "x^{2}"),
        (f"<m:sSup>{_e('ab')}<m:sup>{_r('2')}</m:sup></m:sSup>", "{ab}^{2}"),
        (f"<m:sSub>{_e('x')}<m:sub>{_r('i')}</m:sub></m:sSub>", "x_{i}"),
        (f"<m:sSubSup>{_e('x')}<m:sub>{_r('i')}</m:sub><m:sup>{_r('2')}</m:sup></m:sSubSup>", "x_{i}^{2}"),
        (f"<m:sPre><m:sub>{_r('6')}</m:sub><m:sup>{_r('12')}</m:sup>{_e('C')}</m:sPre>", "{}_{6}^{12}C"),
        (f"<m:rad><m:deg>{_r('3')}</m:deg>{_e('x')}</m:rad>", r"\sqrt[3]{x}"),
        (
            f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg>{_r("3")}</m:deg>{_e("x")}</m:rad>',
            r"\sqrt{x}",
        ),
        (
            f'<m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr><m:sub>{_r("i=1")}</m:sub>'
            f"<m:sup>{_r('n')}</m:sup>{_e('i')}</m:nary>",
            r"\sum_{i=1}^{n} i",
        ),
        (f"<m:nary>{_e('f')}</m:nary>", r"\int f"),  # OMML default operator
        (f"<m:d>{_e('x')}</m:d>", r"\left( x \right)"),
        (
            f'<m:d><m:dPr><m:begChr m:val="{{"/><m:endChr m:val=""/></m:dPr>{_e("x")}</m:d>',
            r"\left\{ x \right.",
        ),
        (
            f"<m:m><m:mr>{_e('a')}{_e('b')}</m:mr><m:mr>{_e('c')}{_e('d')}</m:mr></m:m>",
            r"\begin{matrix} a & b \\ c & d \end{matrix}",
        ),
        (f"<m:eqArr>{_e('x=1')}{_e('y=2')}</m:eqArr>", r"\begin{aligned} x=1 \\ y=2 \end{aligned}"),
        (f"<m:func><m:fName>{_r('ln', normal=True)}</m:fName>{_e('x')}</m:func>", r"\ln x"),
        (f"<m:limLow>{_e('lim')}<m:lim>{_r('n→∞')}</m:lim></m:limLow>", r"\lim_{n\to \infty}"),
        (f'<m:acc><m:accPr><m:chr m:val="⃗"/></m:accPr>{_e("v")}</m:acc>', r"\vec{v}"),
        (f"<m:bar>{_e('x')}</m:bar>", r"\overline{x}"),
        (f'<m:bar><m:barPr><m:pos m:val="bot"/></m:barPr>{_e("x")}</m:bar>', r"\underline{x}"),
        (f"<m:borderBox>{_e('x')}</m:borderBox>", "x"),
    ],
)
def test_omml_to_latex(omml: str, latex: str) -> None:
    assert _latex(omml) == latex


def _pts(cache: str, values: list[str]) -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(values))
    return f"<c:{cache}>{pts}</c:{cache}>"


def _chart(kind: str, series: str, *, extra: str = "", head: str = "") -> bytes:
    return (
        f'<c:chartSpace xmlns:c="{NS["c"]}" xmlns:a="{NS["a"]}"><c:chart>{head}<c:plotArea>'
        f"<c:{kind}>{series}</c:{kind}>{extra}</c:plotArea></c:chart></c:chartSpace>"
    ).encode()


def _title(text: str) -> str:
    return f"<c:title><c:tx><c:rich><a:p><a:r><a:t>{text}</a:t></a:r></a:p></c:rich></c:tx></c:title>"


def _ser(values: list[str], *, name: str = "", cats: list[str] | None = None) -> str:
    tx = f"<c:tx><c:v>{name}</c:v></c:tx>" if name else ""
    cat = f"<c:cat><c:strRef>{_pts('strCache', cats)}</c:strRef></c:cat>" if cats else ""
    return f"<c:ser>{tx}{cat}<c:val><c:numRef>{_pts('numCache', values)}</c:numRef></c:val></c:ser>"


def test_bar_chart_titles_categories_and_series() -> None:
    chart = parse_drawingml_chart_xml(
        _chart(
            "barChart",
            _ser(["1", "2.5"], name="甲", cats=["一月", "二月"]) + _ser(["3", "4"]),
            head=_title("销量"),
            extra=f"<c:catAx>{_title('月份')}</c:catAx><c:valAx>{_title('件')}</c:valAx>",
        )
    )
    assert chart is not None
    assert (chart.chart_type, chart.title, chart.x_label, chart.y_label) == ("bar", "销量", "月份", "件")
    assert chart.categories == ["一月", "二月"]
    assert [(s.name, s.values) for s in chart.series] == [("甲", [1.0, 2.5]), ("S2", [3.0, 4.0])]


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("lineChart", "line"), ("areaChart", "line"), ("pieChart", "pie"), ("doughnutChart", "pie"), ("bar3DChart", "bar")],
)
def test_chart_kinds_and_numbered_default_categories(kind: str, expected: str) -> None:
    chart = parse_drawingml_chart_xml(_chart(kind, _ser(["5", "6", "7"])))
    assert chart is not None
    assert chart.chart_type == expected
    assert chart.categories == ["1", "2", "3"]


def test_scatter_chart_keeps_x_values() -> None:
    ser = (
        f"<c:ser><c:xVal><c:numRef>{_pts('numCache', ['1', '2'])}</c:numRef></c:xVal>"
        f"<c:yVal><c:numLit>{_pts('numLit', ['9', '8'])}</c:numLit></c:yVal></c:ser>"
    )
    chart = parse_drawingml_chart_xml(_chart("scatterChart", ser))
    assert chart is not None and chart.chart_type == "scatter" and chart.categories == []
    assert chart.series[0].x_values == [1.0, 2.0] and chart.series[0].values == [9.0, 8.0]


@pytest.mark.parametrize("payload", [b"<broken", b"<x/>", _chart("radarChart", ""), _chart("barChart", "")])
def test_unusable_chart_xml_returns_none(payload: bytes) -> None:
    assert parse_drawingml_chart_xml(payload) is None
