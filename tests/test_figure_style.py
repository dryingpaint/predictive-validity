import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from report import style as journal  # noqa: E402


def drawn(width=journal.DOUBLE, fontsize=journal.FLOOR, color=journal.INK):
    with plt.rc_context(journal.RC):
        fig, ax = plt.subplots(figsize=(width, 60 * journal.MM), layout="constrained")
        ax.barh([0, 1], [3, 5], color=journal.BLUE)
        ax.text(3.1, 0, "3", va="center", fontsize=fontsize, color=color)
        ax.set_xlabel("Programs")
        journal.letters(fig, {"a": ax})
    return fig


def test_a_figure_in_the_house_style_is_written_with_its_values(tmp_path):
    import pandas as pd

    journal.save(drawn(), str(tmp_path / "fig"), pd.DataFrame({"bar": [0, 1], "value": [3, 5]}))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["fig.pdf", "fig.png", "fig.svg", "fig.values.csv"]


@pytest.mark.parametrize("fig, breach", [
    (lambda: drawn(width=8), "width"),
    (lambda: drawn(color="#52514e"), "#52514e"),
    (lambda: drawn(fontsize=10.5), "10.5 pt"),
])
def test_a_figure_that_breaks_a_rule_is_not_written(tmp_path, fig, breach):
    with pytest.raises(ValueError, match=breach):
        journal.save(fig(), str(tmp_path / "fig"))
    assert not list(tmp_path.iterdir())


def test_a_figure_title_is_refused(tmp_path):
    fig = drawn()
    fig.suptitle("Why programs stop")
    with pytest.raises(ValueError, match="figure title"):
        journal.save(fig, str(tmp_path / "fig"))
