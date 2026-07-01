"""Role-rectification: guarantee `primary` is a salient brand color, not a
near-white/grey background swatch the vision model mislabeled."""
from branding.roles import choose_primary, is_neutral, salience


def test_is_neutral_flags_background_swatches():
    assert is_neutral("#ffffff")   # white page background
    assert is_neutral("#f8f7f7")   # near-white
    assert is_neutral("#807070")   # warm grey (low saturation)
    assert is_neutral("#000000")   # black


def test_is_neutral_passes_brand_colors():
    assert not is_neutral("#560e12")  # MIT-ish dark maroon
    assert not is_neutral("#a3203a")  # crimson
    assert not is_neutral("#f2c10d")  # gold


def test_salience_prefers_saturated_over_neutral():
    assert salience("#a3203a") > salience("#807070")
    assert salience("#ffffff") == 0.0


def test_choose_primary_promotes_dominant_brand_color_over_near_white():
    # Vision model put a near-white in primary; the maroon is the dominant
    # non-neutral color on the page. Promote it.
    palette = ["#ffffff", "#560e12", "#111827", "#f2c10d"]  # area-ordered
    assert choose_primary("#f8f7f7", palette) == "#560e12"


def test_choose_primary_keeps_a_good_model_primary():
    # Model already picked a salient brand color — don't disturb it.
    palette = ["#ffffff", "#a3203a", "#111827"]
    assert choose_primary("#a3203a", palette) == "#a3203a"


def test_choose_primary_picks_most_dominant_not_most_saturated():
    # Maroon is dominant (more page area, earlier in palette); gold is a small
    # highlight. Primary must be the maroon even though gold is more saturated.
    palette = ["#ffffff", "#560e12", "#f2c10d"]
    assert choose_primary("#f8f7f7", palette) == "#560e12"


def test_choose_primary_falls_back_when_no_salient_color_exists():
    # All-neutral palette: nothing better to promote, keep the model's choice.
    palette = ["#ffffff", "#000000", "#808080"]
    assert choose_primary("#f8f7f7", palette) == "#f8f7f7"
