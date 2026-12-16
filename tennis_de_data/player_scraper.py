import asyncio
import re
from urllib.parse import quote

from playwright.async_api import async_playwright

from .models import MatchRecord, OpponentRecord, PlayerRecord

PLAYER_SEARCH_URL = "https://www.tennis.de/spielen/spielbetrieb/spielersuche.html"
LOGIN_URL = "https://account.tennis.de"


def parse_profile_text(body_text: str, player_id: str) -> dict[str, str | None]:
    fields: dict[str, str | None] = {
        "name": None,
        "leistungsklasse": None,
        "association": None,
        "nationality": None,
        "club": None,
        "club_id": None,
    }

    lk_match = re.search(
        r"Leistungsklasse(?:\s*|\n\s*)([0-9]+(?:,[0-9]+)?)",
        body_text,
    )
    if lk_match:
        fields["leistungsklasse"] = lk_match.group(1)

    association_match = re.search(
        r"Landesverband\s+(.+?)\s+(?:Nationalität|Verein)",
        body_text,
    )
    if association_match:
        fields["association"] = association_match.group(1).strip()

    nationality_match = re.search(r"Nationalität\s+([A-Z]{3})", body_text)
    if nationality_match:
        fields["nationality"] = nationality_match.group(1)

    club_match = re.search(
        r"Verein(?:\s*|\n\s*)(.+?)\s+\((\d+)\)(?:\s*|\n\s*)DTB-ID",
        body_text,
    )
    if club_match:
        fields["club"] = club_match.group(1).strip()
        fields["club_id"] = club_match.group(2)

    name_match = re.search(
        r"Spielerprofil\s*\n\s*([^\n]+)",
        body_text,
    )
    if not name_match:
        name_match = re.search(
            r"Spielerprofil\s+([A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]+)",
            body_text,
        )
    if name_match:
        candidate = name_match.group(1).strip()
        if candidate not in {"Meine Favoriten", "Meine Meldungen", "Moritzs"}:
            fields["name"] = candidate

    return fields


def parse_match_text(
    text: str,
    player_name: str | None = None,
    player_lk: str | None = None,
) -> MatchRecord:
    date_match = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", text)
    set_scores = re.findall(r"\b\d{1,2}:\d{1,2}\b", text)
    lk_change_match = re.search(r"LK\s+([+-][0-9]+(?:,[0-9]+)?)", text)

    player_name = player_name
    player_lk = player_lk
    opponent_name = None
    opponent_lk = None
    opponents: list[OpponentRecord] = []
    pair_pattern = re.compile(
        r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*,\s*"
        r"[A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*?)\s+LK\s+([\d,]+)"
    )

    versus_match = re.search(r"\sversus\s", text, re.IGNORECASE)
    if versus_match:
        left = text[:versus_match.start()]
        right = text[versus_match.end():]
        left_pairs = pair_pattern.findall(left)
        right_pairs = pair_pattern.findall(right)
    else:
        all_pairs = pair_pattern.findall(text)
        left_pairs = all_pairs[:1]
        right_pairs = all_pairs[1:]

    target_name = (player_name or "").lower()
    target_on_left = any(target_name and target_name in name.lower() for name, _ in left_pairs)
    target_on_right = any(target_name and target_name in name.lower() for name, _ in right_pairs)

    if target_on_left:
        own_pairs = left_pairs
        opponent_pairs = right_pairs
    elif target_on_right:
        own_pairs = right_pairs
        opponent_pairs = left_pairs
    else:
        own_pairs = left_pairs
        opponent_pairs = right_pairs

    if own_pairs:
        if not player_name:
            player_name = own_pairs[0][0].strip()
        if not player_lk:
            player_lk = own_pairs[0][1]

    for name, lk in opponent_pairs:
        if target_name and target_name in name.lower():
            continue
        opponents.append(OpponentRecord(name=name.strip(), lk=lk))

    if opponents:
        opponent_name = opponents[0].name
        opponent_lk = opponents[0].lk
    match_type = "Einzel" if len(own_pairs) == 1 and len(opponent_pairs) == 1 else "Doppel"

    return MatchRecord(
        date=date_match.group(1) if date_match else None,
        player_name=player_name,
        player_lk=player_lk,
        opponent_name=opponent_name,
        opponent_lk=opponent_lk,
        set_scores=set_scores,
        result=" / ".join(set_scores) if set_scores else None,
        lk_change=lk_change_match.group(1) if lk_change_match else None,
        source="tennis.de/player-profile",
        match_type=match_type,
        opponents=opponents,
    )


def parse_match_rows(
    text: str,
    player_name: str | None = None,
    player_lk: str | None = None,
) -> list[MatchRecord]:
    date_match = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", text)
    if not date_match:
        return []

    date_text = date_match.group(1)
    score_matches = list(re.finditer(
        r"\b\d{1,2}:\d{1,2}(?:\s*/\s*\d{1,2}:\d{1,2})+(?:\s*/\s*\d{1,2}:\d{1,2})*\b",
        text,
    ))
    if not score_matches:
        score_matches = list(re.finditer(r"\b\d{1,2}:\d{1,2}(?:\s*/\s*\d{1,2}:\d{1,2})*\b", text))

    pair_pattern = re.compile(
        r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*,\s*"
        r"[A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*?)\s+LK\s+([\d,]+)"
    )

    records: list[MatchRecord] = []
    for score_index, score_match in enumerate(score_matches):
        pair_pattern = re.compile(
            r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*,\s*"
            r"[A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*?)\s+LK\s+([\d,]+)"
        )
        pair_matches = list(pair_pattern.finditer(text))
        target_name = (player_name or "").lower()
        opponent_matches = [
            pair
            for pair in pair_matches
            if not (
                "möller" in pair.group(1).lower()
                or "moritz" in pair.group(1).lower()
                or (target_name and target_name in pair.group(1).lower())
            )
        ]
        if opponent_matches:
            opponent = min(
                opponent_matches,
                key=lambda pair: abs(pair.start() - score_match.start()),
            )
            score_text = score_match.group(0)
            lk_change_match = re.search(
                r"LK\s+([+-][0-9]+(?:,[0-9]+)?)",
                text[max(0, score_match.end() - 20):min(len(text), score_match.end() + 100)],
            )
            set_scores = [score.strip() for score in score_text.split("/")]
            records.append(MatchRecord(
                date=date_text,
                player_name=player_name,
                player_lk=player_lk,
                opponent_name=opponent.group(1).strip(),
                opponent_lk=opponent.group(2),
                set_scores=set_scores,
                result=" / ".join(set_scores),
                lk_change=lk_change_match.group(1) if lk_change_match else None,
                match_type="Einzel",
                opponents=[
                    OpponentRecord(
                        name=opponent.group(1).strip(),
                        lk=opponent.group(2),
                    )
                ],
                source="tennis.de/player-profile",
            ))

    if not records:
        match = parse_match_text(text, player_name, player_lk)
        if match.result:
            records.append(match)

    return records


def parse_grid_match(
    date_text: str,
    player_cell: str,
    score_cell: str,
    player_name: str | None,
    player_lk: str | None,
    competition: str | None = None,
) -> MatchRecord | None:
    if "versus" not in player_cell.lower():
        return None

    own_text, opponent_text = re.split(
        r"\n\s*versus\s*\n",
        player_cell,
        maxsplit=1,
        flags=re.IGNORECASE,
    )

    pair_pattern = re.compile(
        r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*,\s*"
        r"[A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]*?)"
        r"\s*(?:\n\s*)?LK\s+([\d,]+)"
    )
    own_pairs = pair_pattern.findall(own_text)
    opponent_pairs = pair_pattern.findall(opponent_text)

    if own_pairs:
        if player_name is None:
            player_name = own_pairs[0][0].strip()
        if player_lk is None:
            player_lk = own_pairs[0][1]

    set_scores = re.findall(r"\b\d{1,2}:\d{1,2}\b", score_cell)
    lk_change_match = re.search(r"LK\s+([+-][0-9]+(?:,[0-9]+)?)", score_cell)
    opponents = [
        OpponentRecord(name=name.strip(), lk=lk)
        for name, lk in opponent_pairs
    ]
    if not opponents:
        return None

    own_partners = [
        OpponentRecord(name=name.strip(), lk=lk)
        for name, lk in own_pairs
        if player_name is None
        or name.lower() not in player_name.lower()
    ]
    own_pair = " / ".join(
        f"{name.strip()} (LK {lk})"
        for name, lk in own_pairs
    )
    opponent_pair = " / ".join(
        f"{name.strip()} (LK {lk})"
        for name, lk in opponent_pairs
    )

    match_type = (
        "Doppel"
        if len(own_pairs) > 1 or len(opponent_pairs) > 1
        else "Einzel"
    )
    return MatchRecord(
        date=date_text,
        competition=competition,
        player_name=player_name,
        player_lk=player_lk,
        opponent_name=opponents[0].name,
        opponent_lk=opponents[0].lk,
        set_scores=set_scores,
        result=" / ".join(set_scores) if set_scores else None,
        lk_change=lk_change_match.group(1) if lk_change_match else None,
        match_type=match_type,
        own_partners=own_partners,
        own_pair=own_pair if match_type == "Doppel" else None,
        opponent_pair=opponent_pair if match_type == "Doppel" else None,
        opponents=opponents,
        source="tennis.de/player-profile",
    )


async def retrieve_player(player_id: str, timeout_seconds: int = 300) -> PlayerRecord:
    record = PlayerRecord.create(player_id)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()

        capture_responses: list[dict[str, str | int]] = []

        async def capture_response(response):
            url = response.url
            if any(
                token in url.lower()
                for token in ("spieler", "match", "game", "result", "profile")
            ):
                capture_responses.append({
                    "url": url,
                    "status": response.status,
                })

        page.on("response", capture_response)

        await page.goto(PLAYER_SEARCH_URL, wait_until="domcontentloaded")

        search_input = page.locator("input[placeholder*='DTB-ID']").first
        search_visible = await search_input.is_visible()
        if not search_visible:
            record.warnings.append(
                "Bitte melden Sie sich im geöffneten Browserfenster an."
            )
            deadline = asyncio.get_running_loop().time() + timeout_seconds
            while asyncio.get_running_loop().time() < deadline:
                search_visible = await search_input.is_visible()
                if search_visible:
                    break
                await page.wait_for_timeout(1000)
            if not search_visible:
                await browser.close()
                raise TimeoutError(
                    "Die Anmeldung wurde innerhalb des Zeitlimits nicht abgeschlossen."
                )

        search_input = page.locator("input[placeholder*='DTB-ID']").first
        if await search_input.count() == 0:
            search_input = page.get_by_placeholder(
                re.compile(r"Spielername.*DTB-ID", re.IGNORECASE)
            ).first
        await search_input.wait_for(state="visible", timeout=30_000)
        await search_input.fill(player_id)
        await search_input.press("Enter")

        try:
            await page.wait_for_timeout(800)
            result_rows = page.get_by_role("row").filter(
                has_text=re.compile(re.escape(player_id), re.IGNORECASE)
            )
            await result_rows.first.wait_for(state="visible", timeout=30_000)

            exact_row = None
            for index in range(await result_rows.count()):
                candidate = result_rows.nth(index)
                candidate_text = await candidate.inner_text()
                if re.search(rf"\b{re.escape(player_id)}\b", candidate_text):
                    suggestion_name_match = re.search(
                        r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß .'-]+)\s+DTB\s+ID-Nr",
                        candidate_text,
                        re.IGNORECASE,
                    )
                    if suggestion_name_match:
                        record.name = suggestion_name_match.group(1).strip()
                    suggestion_lk_match = re.search(
                        r"\bLK\s*[:]\s*([\d,]+)",
                        candidate_text,
                        re.IGNORECASE,
                    )
                    if suggestion_lk_match:
                        record.leistungsklasse = suggestion_lk_match.group(1)
                    exact_row = candidate
                    break
            if exact_row is None:
                raise RuntimeError(
                    f"Keine Ergebiszeile mit DTB-ID {player_id} gefunden."
                )

            player_button = exact_row.get_by_role("button").filter(
                has_text=re.compile(r"\S")
            ).first
            await player_button.wait_for(state="visible", timeout=30_000)
            await player_button.click()
        except Exception as exc:
            record.warnings.append(
                f"Der Spieler mit DTB-ID {player_id} konnte nicht ausgewählt werden: {exc}"
            )
            await browser.close()
            return record

        await page.wait_for_url(re.compile(r"spielerprofil\.html#id="), timeout=30_000)

        profile_url = page.url
        internal_match = re.search(r"#id=([^/]+)", profile_url)
        record.internal_profile_id = internal_match.group(1) if internal_match else None

        try:
            await page.get_by_text("Leistungsklasse", exact=True).first.wait_for(
                state="visible",
                timeout=30_000,
            )
        except Exception:
            record.warnings.append(
                "Der Leistungsklassen-Bereich wurde nicht innerhalb des Zeitlimits geladen."
            )
        await page.wait_for_timeout(800)
        body_text = await page.locator("body").inner_text(timeout=30_000)
        parsed = parse_profile_text(body_text, player_id)
        if not record.name:
            record.name = parsed["name"]
        if not record.leistungsklasse:
            record.leistungsklasse = parsed["leistungsklasse"]
        record.association = parsed["association"]
        record.nationality = parsed["nationality"]
        record.club = parsed["club"]
        record.club_id = parsed["club_id"]

        if not record.name:
            heading_match = re.search(r"(\n([^\n]+)\n.*Leistungsklasse)", body_text, re.DOTALL)
            if heading_match:
                record.name = heading_match.group(2).strip()

        games_tab = page.get_by_role("tab", name="Spiele")
        if await games_tab.count() > 0:
            await games_tab.first.click()
            await page.wait_for_url(re.compile(r"#id=[^/]+/games"), timeout=30_000)
        else:
            games_url = profile_url.split("#")[0] + f"#id={record.internal_profile_id}/games"
            await page.goto(games_url, wait_until="domcontentloaded")

        try:
            await page.get_by_text(
                re.compile(r"\b\d{2}\.\d{2}\.\d{4}\b")
            ).first.wait_for(state="visible", timeout=30_000)
        except Exception:
            record.warnings.append(
                "Die Spiele-Tabelle wurde nicht innerhalb des Zeitlimits geladen."
            )

        full_match_buttons = [
            page.get_by_role(
                "button",
                name=re.compile(
                    r"(Zu allen Spielen|Alle Spiele|Weitere Spiele|Mehr Spiele|Mehr anzeigen)",
                    re.IGNORECASE,
                ),
            ).first,
            page.get_by_text(
                re.compile(
                    r"(Zu allen Spielen|Alle Spiele|Weitere Spiele|Mehr Spiele|Mehr anzeigen)",
                    re.IGNORECASE,
                )
            ).first,
        ]
        for full_match_button in full_match_buttons:
            if await full_match_button.count() == 0:
                continue
            try:
                await full_match_button.scroll_into_view_if_needed()
                await full_match_button.click()
                await page.wait_for_timeout(3000)
                break
            except Exception:
                continue

        for _ in range(10):
            more_games = page.get_by_role(
                "button",
                name="Mehr Spiele anzeigen",
            ).first
            if await more_games.count() == 0:
                break
            try:
                rows_before = await page.locator('[role="row"]').count()
                await more_games.scroll_into_view_if_needed()
                await more_games.click()
                await page.wait_for_timeout(2200)
                rows_after = await page.locator('[role="row"]').count()
                if rows_after <= rows_before:
                    break
            except Exception:
                break

        row_locators = page.locator('[role="row"]')
        row_count = await row_locators.count()
        dated_row_count = 0
        current_competition: str | None = None
        current_date: str | None = None
        seen_matches: set[tuple] = set()
        for index in range(row_count):
            row = row_locators.nth(index)
            row_text = await row.inner_text()
            date_match = re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", row_text)

            gridcells = row.locator('[role="gridcell"]')
            gridcell_count = await gridcells.count()
            cell_texts = [
                await gridcells.nth(cell_index).inner_text()
                for cell_index in range(gridcell_count)
            ]

            if date_match:
                current_date = date_match.group(0)
            date_text = current_date

            if not date_match:
                if (
                    row_text.strip()
                    and not re.search(r"\bLK\s+[\d,]+", row_text)
                    and not re.search(r"\b\d{1,2}:\d{1,2}\b", row_text)
                    and "Datum" not in row_text
                    and len(cell_texts) <= 1
                ):
                    current_competition = row_text.strip().replace("\n", " ")
                if not any(
                    "versus" in cell.lower() or "LK " in cell
                    for cell in cell_texts
                ):
                    continue

            if date_text:
                dated_row_count += 1

            player_cell = next(
                (
                    cell
                    for cell in cell_texts
                    if "LK " in cell
                    and ("versus" in cell.lower())
                ),
                None,
            )
            if player_cell is None:
                player_cell = next(
                    (
                        cell
                        for cell in cell_texts
                        if "LK " in cell
                    ),
                    row_text,
                )

            score_cell = next(
                (
                    cell
                    for cell in cell_texts
                    if re.search(r"\b\d{1,2}:\d{1,2}(?:\s*/\s*\d{1,2}:\d{1,2})*", cell)
                ),
                row_text,
            )

            if date_text is None:
                continue
            match = parse_grid_match(
                date_text,
                player_cell,
                score_cell,
                record.name,
                record.leistungsklasse,
                current_competition,
            )
            if match is None:
                continue
            match.player_id = record.player_id

            dedupe_key = (
                match.date,
                match.opponent_name,
                match.result,
                match.competition,
                tuple((opponent.name, opponent.lk) for opponent in match.opponents),
            )
            if dedupe_key in seen_matches:
                continue
            seen_matches.add(dedupe_key)
            record.matches.append(match)

        if not record.matches:
            record.warnings.append(
                "Keine Spiele konnten auf der Spielerprofil-Seite gefunden werden."
            )

        await browser.close()

    return record
