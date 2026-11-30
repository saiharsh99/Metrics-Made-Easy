from ofinder.sizes import bucket_label, nearest_bucket, parse_size


def test_parses_inches_and_quotes():
    assert parse_size("6 inch ceramic planter").inches == 6.0
    assert parse_size('8" white pot').inches == 8.0
    assert parse_size("12inch floor planter").inches == 12.0


def test_converts_metric_and_feet_to_inches():
    assert parse_size("15 cm pot").bucket == 6          # 5.91in -> 6in rung
    assert parse_size("300 mm planter").bucket == 12
    assert parse_size("1 ft tall planter").inches == 12.0


def test_word_sizes_are_flagged_imprecise():
    parsed = parse_size("Medium Ceramic Pot")
    assert parsed.bucket == 6
    assert parsed.precise is False


def test_ignores_non_size_numbers():
    # The classic false positive: warranty and pack counts are not diameters.
    assert parse_size("pot with 12 months warranty") is None
    assert parse_size("ceramic pot no size given") is None


def test_rejects_implausible_measurements():
    assert parse_size("0.1 inch pot") is None
    assert parse_size("600 inch pot") is None


def test_bucket_snapping_and_labels():
    assert nearest_bucket(6.4) == 6
    assert nearest_bucket(11.4) == 12
    # An exact tie snaps down: never credit a listing with a larger size.
    assert nearest_bucket(11.0) == 10
    assert bucket_label(6) == '6"'
    assert bucket_label(2.5) == '2.5"'
