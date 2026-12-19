import json

from openpyxl import load_workbook

from tennis_de_data.exports import export_tournament_json, export_tournament_xlsx
from tennis_de_data.models import (
    TournamentDataset,
    TournamentEntry,
    TournamentEntryList,
    TournamentSearchCriteria,
)
from tennis_de_data.tournament_scraper import (
    competition_matches_age_class,
    extract_age_classes,
    parse_entry_list_rows,
    parse_tournament_entry_row,
)


def test_extract_age_classes_omits_dtb_tournament_category():
    assert extract_age_classes(
        "Altersklassen J-4 W11, W12, W14, M11, M12, M18"
    ) == ["W11", "W12", "W14", "M11", "M12", "M18"]


def test_parse_tournament_entry_row():
    entry = parse_tournament_entry_row(
        "1\nBeispiel Spieler\nDTB-ID 12345678\n\nTC Beispiel\n"
        "LK11,5 (A)\n12345678\nLK11,5 (M)\nZum Spielerprofil"
    )

    assert entry == TournamentEntry(
        position=1,
        name="Beispiel Spieler",
        club="TC Beispiel",
        player_id="12345678",
        lk_m="11,5",
        lk_a="11,5",
    )


def test_parse_entry_list_rows_skips_header_and_keeps_unranked_player():
    entries = parse_entry_list_rows([
        "Name\nVerein\nDTB-Id\nLK(M)\nLK(A)",
        "info",
        "Beispiel Spieler\nDTB-ID 12345678\n\nTC Beispiel\nLK8,0 (M)",
    ])

    assert len(entries) == 1
    assert entries[0].name == "Beispiel Spieler"
    assert entries[0].position is None


def test_competition_matches_selected_age_class():
    assert competition_matches_age_class("M18", "U18 männlich Einzel")
    assert competition_matches_age_class("W40", "Damen 40 Einzel")
    assert not competition_matches_age_class("M18", "U18 weiblich Einzel")
    assert not competition_matches_age_class("M30", "Herren Einzel")


def test_tournament_exports_include_selected_entry_lists(tmp_path):
    dataset = TournamentDataset(
        retrieved_at="2026-12-18T12:00:00+01:00",
        criteria=TournamentSearchCriteria(tournament_name="Beispiel Cup"),
        entry_lists=[
            TournamentEntryList(
                tournament_id="759217",
                tournament_name="Beispiel Cup",
                tournament_period="18.12. - 20.12.2026",
                venue="Overath",
                category_code="M18",
                competition_code="M18-E",
                competition_id="1784859",
                competition_name="U18 männlich Einzel",
                retrieved_at="2026-12-18T12:00:00+01:00",
                entries=[
                    TournamentEntry(
                        position=1,
                        name="Beispiel Spieler",
                        club="TC Beispiel",
                        player_id="12345678",
                        lk_m="11,5",
                        lk_a="11,5",
                    )
                ],
            )
        ],
    )
    json_path = tmp_path / "tournaments.json"
    xlsx_path = tmp_path / "tournaments.xlsx"

    export_tournament_json(dataset, json_path)
    export_tournament_xlsx(dataset, xlsx_path)

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["entry_lists"][0]["entries"][0]["player_id"] == "12345678"

    workbook = load_workbook(xlsx_path, read_only=True)
    assert workbook.sheetnames == ["Meldelisten", "Turniere"]
    assert workbook["Meldelisten"].cell(row=2, column=6).value == "U18 männlich Einzel"
    assert workbook["Meldelisten"].cell(row=2, column=10).value == "12345678"
