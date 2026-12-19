import json
from pathlib import Path

from openpyxl import Workbook

from .models import MatchRecord, PlayerRecord, TournamentDataset


def export_player_json(player: PlayerRecord, path: Path) -> None:
    path.write_text(
        json.dumps(player.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def export_player_xlsx(player: PlayerRecord, path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Spieler"

    profile_headers = [
        "DTB-ID",
        "Interne Profil-ID",
        "Name",
        "Leistungsklasse",
        "Landesverband",
        "Nationalität",
        "Verein",
        "Vereins-ID",
        "Abgerufen am",
    ]
    sheet.append(profile_headers)
    sheet.append([
        player.player_id,
        player.internal_profile_id,
        player.name,
        player.leistungsklasse,
        player.association,
        player.nationality,
        player.club,
        player.club_id,
        player.retrieved_at,
    ])

    sheet.append([])
    match_headers = [
        "Datum",
        "Spieltyp",
        "Wettbewerb",
        "Spieler",
        "Spieler-ID",
        "Spieler-LK",
        "Eigenes Doppelteam",
        "Gegner",
        "Gegnerpaarung",
        "Gegner-ID",
        "Gegner-LK",
        "Satz 1",
        "Satz 2",
        "Satz 3",
        "Ergebnis",
        "LK-Änderung",
        "Quelle",
    ]
    sheet.append(match_headers)

    for match in player.matches:
        sets = list(match.set_scores)
        while len(sets) < 3:
            sets.append(None)
        opponent_names = (
            ", ".join(opponent.name for opponent in match.opponents)
            if match.opponents
            else match.opponent_name
        )
        opponent_lks = (
            ", ".join(opponent.lk for opponent in match.opponents if opponent.lk)
            if match.opponents
            else match.opponent_lk
        )
        opponent_ids = (
            ", ".join(opponent.player_id for opponent in match.opponents if opponent.player_id)
            if match.opponents
            else match.opponent_id
        )
        own_team = (
            " / ".join(
                partner.name + (f" (LK {partner.lk})" if partner.lk else "")
                for partner in match.own_partners
            )
            if match.own_partners
            else match.own_pair
        )
        sheet.append([
            match.date,
            match.match_type,
            match.competition,
            match.player_name,
            match.player_id,
            match.player_lk,
            own_team,
            opponent_names,
            match.opponent_pair,
            opponent_ids,
            opponent_lks,
            sets[0],
            sets[1],
            sets[2],
            match.result,
            match.lk_change,
            match.source,
        ])

    sheet.freeze_panes = "A3"
    workbook.save(path)


def export_tournament_json(dataset: TournamentDataset, path: Path) -> None:
    path.write_text(
        json.dumps(dataset.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def export_tournament_xlsx(dataset: TournamentDataset, path: Path) -> None:
    workbook = Workbook()
    entries_sheet = workbook.active
    entries_sheet.title = "Meldelisten"
    entries_sheet.append([
        "Turnier-ID",
        "Turnier",
        "Zeitraum",
        "Ort",
        "Altersklasse",
        "Konkurrenz",
        "Listenplatz",
        "Spieler",
        "Verein",
        "DTB-ID",
        "LK(M)",
        "LK(A)",
    ])

    tournament_sheet = workbook.create_sheet("Turniere")
    tournament_sheet.append([
        "Turnier-ID",
        "Turnier",
        "Zeitraum",
        "Ort",
        "Altersklasse",
        "Konkurrenz",
        "Konkurrenz-ID",
        "Einträge",
        "Abgerufen am",
        "Hinweise",
    ])

    for entry_list in dataset.entry_lists:
        tournament_sheet.append([
            entry_list.tournament_id,
            entry_list.tournament_name,
            entry_list.tournament_period,
            entry_list.venue,
            entry_list.category_code,
            entry_list.competition_name,
            entry_list.competition_id,
            len(entry_list.entries),
            entry_list.retrieved_at,
            "; ".join(entry_list.warnings),
        ])
        for entry in entry_list.entries:
            entries_sheet.append([
                entry_list.tournament_id,
                entry_list.tournament_name,
                entry_list.tournament_period,
                entry_list.venue,
                entry_list.category_code,
                entry_list.competition_name,
                entry.position,
                entry.name,
                entry.club,
                entry.player_id,
                entry.lk_m,
                entry.lk_a,
            ])

    for sheet in (entries_sheet, tournament_sheet):
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions

    workbook.save(path)
