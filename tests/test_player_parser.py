from tennis_de_data.player_scraper import (
    parse_grid_match,
    parse_match_rows,
    parse_match_text,
    parse_profile_text,
)


def test_parse_profile_text():
    body = (
        "Spielerprofil Moritz Möller\n"
        "Leistungsklasse 9,0\n"
        "Landesverband Tennisverband Mittelrhein e.V. Nationalität GER "
        "Verein Kölner THC Stadion Rot-Weiss (2097) DTB-ID 11304115"
    )

    result = parse_profile_text(body, "11304115")

    assert result["name"] == "Moritz Möller"
    assert result["leistungsklasse"] == "9,0"
    assert result["association"] == "Tennisverband Mittelrhein e.V."
    assert result["nationality"] == "GER"
    assert result["club"] == "Kölner THC Stadion Rot-Weiss"
    assert result["club_id"] == "2097"


def test_parse_match_text():
    match = parse_match_text(
        "13.12.2026 Möller, Moritz LK 9,2 versus Poensgen, John LK 9,5 "
        "6:0 / 6:2 LK +0,12"
    )

    assert match.date == "13.12.2026"
    assert match.set_scores == ["6:0", "6:2"]
    assert match.result == "6:0 / 6:2"
    assert match.lk_change == "+0,12"


def test_parse_three_set_match():
    match = parse_match_text(
        "20.12.2026 Möller, Moritz LK 9,2 versus Beispiel, Lisa LK 11,0 "
        "6:4 / 3:6 / 10:7 LK +0,033",
        player_name="Moritz Möller",
        player_lk="9,2",
    )

    assert match.set_scores == ["6:4", "3:6", "10:7"]
    assert match.result == "6:4 / 3:6 / 10:7"
    assert match.player_name == "Moritz Möller"
    assert match.player_lk == "9,2"


def test_parse_profile_name_on_separate_line():
    body = "Spielerprofil\nMoritz Möller\nLeistungsklasse\n9,0"

    result = parse_profile_text(body, "11304115")

    assert result["name"] == "Moritz Möller"


def test_parse_observed_match_row():
    match = parse_match_text(
        "13.12.2026 Möller, Moritz LK 9,2 versus Poensgen, John LK 9,5 "
        "6:0 / 6:2 LK +0,12 Tennisverband Mittelrhein",
        player_name="Moritz Möller",
        player_lk="9,2",
    )

    assert match.date == "13.12.2026"
    assert match.player_name == "Moritz Möller"
    assert match.player_lk == "9,2"
    assert match.opponent_name == "Poensgen, John"
    assert match.opponent_lk == "9,5"
    assert match.set_scores == ["6:0", "6:2"]


def test_parse_doubles_match_with_multiple_opponents():
    match = parse_match_text(
        "13.12.2026 Möller, Moritz LK 9,2 Weimershaus, Artur LK 20,0 "
        "versus Dette, Nico Alexander LK 9,0 Voigt, Konrad LK 18,7 "
        "6:0 / 6:2 LK +0,111",
        player_name="Moritz Möller",
        player_lk="9,2",
    )

    assert match.opponent_name == "Dette, Nico Alexander"
    assert match.opponent_lk == "9,0"
    assert [(opponent.name, opponent.lk) for opponent in match.opponents] == [
        ("Dette, Nico Alexander", "9,0"),
        ("Voigt, Konrad", "18,7"),
    ]


def test_parse_match_when_versus_text_is_not_present():
    match = parse_match_text(
        "13.12.2026 Möller, Moritz LK 9,2 Poensgen, John LK 9,5 "
        "6:0 / 6:2 LK +0,12",
        player_name="Moritz Möller",
        player_lk="9,2",
    )

    assert match.opponent_name == "Poensgen, John"
    assert match.opponent_lk == "9,5"
    assert len(match.opponents) == 1


def test_parse_singles_against_carl_dierksheide():
    match = parse_match_text(
        "18.10.2026 Möller, Moritz LK 9,2 versus Dierksheide, Carl LK 11,1 "
        "6:3 / 6:4 LK +0,018",
        player_name="Moritz Möller",
        player_lk="9,2",
    )

    assert match.match_type == "Einzel"
    assert match.opponent_name == "Dierksheide, Carl"
    assert match.opponent_lk == "11,1"


def test_parse_august_doubles_sides():
    match = parse_match_text(
        "01.08.2026 Möller, Moritz LK 10,0 Hirschen, Friedrich LK 10,3 "
        "versus Godglück, Jonathan LK 10,6 Antczak, Casper LK 8,1 "
        "4:6 / 2:6 LK +0,0",
        player_name="Moritz Möller",
        player_lk="10,0",
    )

    assert match.match_type == "Doppel"
    assert [(opponent.name, opponent.lk) for opponent in match.opponents] == [
        ("Godglück, Jonathan", "10,6"),
        ("Antczak, Casper", "8,1"),
    ]


def test_parse_croonenbroeck_singles_row():
    match = parse_match_text(
        "01.08.2026 Möller, Moritz LK 10,0 versus Croonenbroeck, Johann LK 8,1 "
        "7:6 / 6:2 LK +0,1",
        player_name="Moritz Möller",
        player_lk="10,0",
    )

    assert match.match_type == "Einzel"
    assert match.opponent_name == "Croonenbroeck, Johann"
    assert match.opponent_lk == "8,1"


def test_parse_hoppe_singles_row():
    match = parse_match_text(
        "01.08.2026 Möller, Moritz LK 10,0 versus Hoppe, Noah LK 9,0 "
        "6:4 / 2:6 / 6:10 LK +0,0",
        player_name="Moritz Möller",
        player_lk="10,0",
    )

    assert match.match_type == "Einzel"
    assert match.opponent_name == "Hoppe, Noah"
    assert match.opponent_lk == "9,0"
    assert match.set_scores == ["6:4", "2:6", "6:10"]


def test_parse_missing_singles_samples():
    for opponent_name, score_text in [
        ("Street, Richard", "6:2 / 6:2"),
        ("Dierksheide, Carl", "6:4 / 6:4"),
        ("Eloi, Leandro", "6:3 / 6:2"),
        ("Croonenbroeck, Johann", "7:6 / 6:2"),
        ("Hoppe, Noah", "6:4 / 2:6 / 6:10"),
    ]:
        match = parse_match_text(
            f"01.08.2026 Möller, Moritz LK 10,0 versus {opponent_name} LK 10,0 "
            f"{score_text}",
            player_name="Moritz Möller",
            player_lk="10,0",
        )
        assert match.match_type == "Einzel"
        assert match.opponent_name == opponent_name


def test_parse_multiple_matches_on_the_same_row():
    matches = parse_match_rows(
        "01.08.2026 Möller, Moritz LK 10,0 versus Croonenbroeck, Johann LK 8,1 "
        "7:6 / 6:2 LK +0,1 "
        "Möller, Moritz LK 10,0 versus Hoppe, Noah LK 9,0 "
        "6:4 / 2:6 / 6:10 LK +0,0",
        player_name="Moritz Möller",
        player_lk="10,0",
    )

    assert len(matches) == 2
    assert [match.opponent_name for match in matches] == [
        "Croonenbroeck, Johann",
        "Hoppe, Noah",
    ]


def test_parse_grid_single_match():
    match = parse_grid_match(
        "18.10.2026",
        "Möller, Moritz\nLK 9,3\nversus\nDierksheide, Carl\nLK 12,2",
        "6:4 / 6:4\nLK +0,028",
        "Moritz Möller",
        "9,2",
        "195. TC-Hollenstedt.de Juniors Cup",
    )

    assert match is not None
    assert match.match_type == "Einzel"
    assert match.opponent_name == "Dierksheide, Carl"
    assert match.opponent_lk == "12,2"
    assert match.set_scores == ["6:4", "6:4"]


def test_parse_grid_doubles_match():
    match = parse_grid_match(
        "01.08.2026",
        "Möller, Moritz\nLK 10,0\nHirschen, Friedrich\nLK 10,3\n"
        "versus\nGodglück, Jonathan\nLK 10,6\nAntczak, Casper\nLK 8,1",
        "4:6 / 2:6\nLK +0,0",
        "Moritz Möller",
        "10,0",
    )

    assert match is not None
    assert match.match_type == "Doppel"
    assert [opponent.name for opponent in match.opponents] == [
        "Godglück, Jonathan",
        "Antczak, Casper",
    ]
    assert match.own_pair is not None
    assert "Hirschen, Friedrich" in match.own_pair
    assert match.opponent_pair is not None
    assert "Godglück, Jonathan" in match.opponent_pair
    assert "Antczak, Casper" in match.opponent_pair
