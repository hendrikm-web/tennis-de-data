import asyncio
import re
from datetime import date, datetime

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from .models import (
    TournamentDataset,
    TournamentEntry,
    TournamentEntryList,
    TournamentSearchCriteria,
    TournamentSearchResult,
)

TOURNAMENT_SEARCH_URL = "https://www.tennis.de/spielen/spielbetrieb/turniersuche.html"
LOGIN_TIMEOUT_SECONDS = 300
MAX_TOURNAMENT_LOADS = 100
MONTH_NUMBERS = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "maerz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}


def extract_age_classes(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\b[MW]\d{1,2}\b", text.upper())))


def parse_tournament_entry_row(text: str) -> TournamentEntry | None:
    lines = [line.strip() for line in text.replace("\xa0", " ").splitlines() if line.strip()]
    if not lines:
        return None

    if re.search(r"\b(?:Name|Verein|DTB-Id)\b", text, re.IGNORECASE) and not re.search(
        r"\bDTB[-\s]?ID\s*:?\s*\d+\b",
        text,
        re.IGNORECASE,
    ):
        return None

    rank_match = re.match(r"^(\d+)\b", lines[0])
    position = int(rank_match.group(1)) if rank_match else None
    player_id_match = re.search(r"\bDTB[-\s]?ID\s*:?\s*(\d+)\b", text, re.IGNORECASE)
    if position is None and player_id_match is None:
        return None

    before_id = text[:player_id_match.start()] if player_id_match else text
    name_lines = [
        line.strip()
        for line in before_id.replace("\xa0", " ").splitlines()
        if line.strip()
    ]
    if name_lines and position is not None and re.match(r"^\d+\b", name_lines[0]):
        name_lines = name_lines[1:]
    name = next(
        (
            line
            for line in name_lines
            if not re.match(r"^(?:LK\s*[\d,]+|Name|Zum Spielerprofil)", line, re.I)
        ),
        None,
    )
    if not name:
        return None

    club = None
    if player_id_match:
        after_id = text[player_id_match.end():]
        for line in after_id.replace("\xa0", " ").splitlines():
            candidate = line.strip()
            if (
                candidate
                and not re.fullmatch(r"\d+", candidate)
                and not re.match(r"^(?:LK\s*[\d,]+|Zum Spielerprofil|Zum Head)", candidate, re.I)
            ):
                club = candidate
                break

    lk_values = {
        marker.upper(): value
        for value, marker in re.findall(
            r"\bLK\s*([\d]+(?:,[\d]+)?)\s*\(([MA])\)",
            text,
            re.IGNORECASE,
        )
    }
    return TournamentEntry(
        position=position,
        name=name,
        club=club,
        player_id=player_id_match.group(1) if player_id_match else None,
        lk_m=lk_values.get("M"),
        lk_a=lk_values.get("A"),
    )


def competition_matches_age_class(category_code: str, competition_name: str) -> bool:
    match = re.fullmatch(r"([MW])(\d{1,2})", category_code.upper())
    if not match:
        return False

    gender, age_text = match.groups()
    age = int(age_text)
    text = competition_name.casefold()
    gender_pattern = (
        r"(?:weiblich|damen|frauen|mädchen)"
        if gender == "W"
        else r"(?:männlich|herren|männer|jungen)"
    )
    if not re.search(gender_pattern, text):
        return False

    if age == 0:
        return not re.search(r"\b(?:30|35|40|45|50|55|60|65|70|75|80)\b", text)
    if age <= 18:
        return bool(re.search(rf"\bu\s*{age}\b|\b{age}\s*(?:männlich|weiblich)\b", text))
    return bool(re.search(rf"\b{age}\b", text))


def parse_entry_list_rows(
    row_texts: list[str],
) -> list[TournamentEntry]:
    entries = []
    for row_text in row_texts:
        entry = parse_tournament_entry_row(row_text)
        if entry:
            entries.append(entry)
    return entries


async def _text_for_image_alt(row, alt: str) -> str | None:
    image = row.locator(f'img[alt="{alt}"]').first
    if await image.count() == 0:
        return None
    value = await image.evaluate(
        "element => element.parentElement?.parentElement?.innerText || ''"
    )
    return value.strip() or None


async def _parse_search_results(page) -> list[TournamentSearchResult]:
    cards = page.locator('[role="row"]').filter(
        has=page.get_by_role("button", name="Turnier anzeigen", exact=True)
    )
    results: list[TournamentSearchResult] = []
    for index in range(await cards.count()):
        card = cards.nth(index)
        button_texts = await card.get_by_role("button").all_inner_texts()
        name = next(
            (
                value.strip()
                for value in button_texts
                if value.strip()
                and value.strip() != "Turnier anzeigen"
                and "favorit" not in value.casefold()
            ),
            None,
        )
        if not name:
            raise RuntimeError("Ein Suchtreffer enthält keinen auslesbaren Turniernamen.")

        text = await card.inner_text()
        deadline_match = re.search(r"Meldeschluss:\s*([^\n]+)", text, re.IGNORECASE)
        ratings = await card.locator("img[alt]").evaluate_all(
            "images => images.map(image => image.alt).filter(Boolean)"
        )
        results.append(
            TournamentSearchResult(
                token="",
                result_index=index,
                name=name,
                period=await _text_for_image_alt(card, "Turnierzeitraum"),
                venue=await _text_for_image_alt(card, "Austragungsort"),
                registration_deadline=(
                    deadline_match.group(1).strip() if deadline_match else None
                ),
                age_classes=extract_age_classes(text),
                ratings=[
                    value
                    for value in ratings
                    if value in {"DTB-Turnier", "LK-Turnier"}
                ],
            )
        )
    return results


async def _select_age_classes(page, age_classes: list[str]) -> None:
    if not age_classes:
        return

    await _reject_optional_cookies(page, timeout_ms=0)
    field = page.get_by_role("textbox", name="Altersklassen")
    await field.click()
    dialogs = page.locator('[role="dialog"]:visible')
    dialog = None
    for index in range(await dialogs.count()):
        candidate = dialogs.nth(index)
        if await candidate.get_by_role("tab", name="Jugend", exact=True).is_visible():
            dialog = candidate
            break
    if dialog is None:
        raise RuntimeError("Die Auswahl der Altersklassen wurde nicht geöffnet.")

    tabs = {
        code: (
            "Aktive"
            if int(code[1:]) == 0
            else "Jugend"
            if int(code[1:]) <= 18
            else "Senior:innen"
        )
        for code in age_classes
    }

    for tab_name in ("Jugend", "Aktive", "Senior:innen"):
        await _activate_age_tab(page, dialog, tab_name)
        await _clear_selected_rows(dialog)

    for code in age_classes:
        panel = await _activate_age_tab(page, dialog, tabs[code])
        option = panel.get_by_role(
            "row",
            name=re.compile(rf"^{re.escape(code)}(?: selected)?$"),
        )
        if await option.count() == 0:
            raise ValueError(f"Die Altersklasse {code} wird von tennis.de nicht angeboten.")
        await option.click()

    await dialog.get_by_role("button", name="Schliessen").click()


async def _activate_age_tab(page, dialog, tab_name: str):
    await _reject_optional_cookies(page, timeout_ms=0)
    tab = dialog.get_by_role("tab", name=tab_name, exact=True)
    await tab.wait_for(state="visible", timeout=10_000)
    if await tab.get_attribute("aria-selected") != "true":
        await tab.click(timeout=10_000)
        for _ in range(40):
            if await tab.get_attribute("aria-selected") == "true":
                break
            await page.wait_for_timeout(50)
        else:
            raise RuntimeError(f"Der Reiter {tab_name} wurde nicht aktiviert.")

    panel = dialog.get_by_role("tabpanel", name=tab_name, exact=True)
    await panel.wait_for(state="visible", timeout=10_000)
    return panel


async def _clear_selected_rows(dialog) -> None:
    selected_rows = dialog.locator('[role="row"][aria-selected="true"]:visible')
    while await selected_rows.count():
        await selected_rows.first.click()


async def _select_dtb_category(page, category: str) -> None:
    await _reject_optional_cookies(page, timeout_ms=0)
    field = page.get_by_role("textbox", name="DTB-Turnierkategorien")
    await field.click()
    option_name = re.compile(rf"^{re.escape(category)}(?: selected)?$")
    dialogs = page.locator('[role="dialog"]:visible')
    dialog = None
    option = None
    for index in range(await dialogs.count()):
        candidate = dialogs.nth(index)
        candidate_option = candidate.get_by_role("row", name=option_name)
        if await candidate_option.count():
            dialog = candidate
            option = candidate_option
            break
    if dialog is None or option is None:
        raise ValueError(f"Die DTB-Turnierkategorie {category} wird nicht angeboten.")

    await _clear_selected_rows(dialog)
    if await option.count() == 0:
        raise ValueError(f"Die DTB-Turnierkategorie {category} wird nicht angeboten.")
    await _reject_optional_cookies(page, timeout_ms=0)
    await option.click()
    await dialog.get_by_role("button", name="Schliessen").click()


async def _select_association(page, association: str) -> None:
    field = page.get_by_role("textbox", name="Verband")
    await field.click()
    dialogs = page.locator('[role="dialog"]:visible')
    target = re.sub(
        r"^(?:tennisverband|landesverband)\s+",
        "",
        association.strip(),
        flags=re.IGNORECASE,
    ).casefold()
    selected_row = None
    selected_dialog = None

    for dialog_index in range(await dialogs.count()):
        dialog = dialogs.nth(dialog_index)
        rows = dialog.get_by_role("row")
        for row_index in range(await rows.count()):
            row = rows.nth(row_index)
            label = (await row.inner_text()).strip()
            name = label.rsplit("(", 1)[0].strip()
            code_match = re.search(r"\(([^)]+)\)\s*$", label)
            possible_values = {
                name.casefold(),
                label.casefold(),
            }
            if code_match:
                possible_values.add(code_match.group(1).strip().casefold())
            if target in possible_values:
                selected_row = row
                selected_dialog = dialog
                break
        if selected_row is not None:
            break

    if selected_row is None or selected_dialog is None:
        raise ValueError(f"Der Verband {association} wird von tennis.de nicht angeboten.")

    await _reject_optional_cookies(page, timeout_ms=0)
    if await selected_row.get_attribute("aria-selected") != "true":
        await selected_row.click()
    for _ in range(40):
        if (await field.input_value()).casefold() != "alle verbände":
            break
        await page.wait_for_timeout(50)
    else:
        raise RuntimeError(f"Der Verband {association} wurde nicht übernommen.")
    await selected_dialog.get_by_role("button", name="Schliessen").click()


async def _calendar_months(page) -> list[tuple[int, int]]:
    panels = page.locator(".month-item:visible")
    months = []
    for index in range(await panels.count()):
        panel = panels.nth(index)
        name = (await panel.locator("strong").inner_text()).strip().casefold()
        year = int(await panel.locator("select").input_value())
        month = MONTH_NUMBERS.get(name)
        if month is None:
            raise RuntimeError(f"Unbekannter Monat im Turnierkalender: {name}")
        months.append((year, month))
    return months


async def _select_calendar_date(page, target: date, field) -> None:
    if await page.locator(".month-item:visible").count() == 0:
        await field.click()

    target_month = (target.year, target.month)
    for _ in range(120):
        months = await _calendar_months(page)
        if not months:
            raise RuntimeError("Der Turnierkalender wurde nicht geöffnet.")
        if target_month in months:
            panel = page.locator(".month-item:visible").nth(months.index(target_month))
            day = panel.locator(".day-item").filter(
                has_text=re.compile(rf"^{target.day}$")
            )
            if await day.count() == 0:
                raise RuntimeError(
                    f"Der {target:%d.%m.%Y} ist im Turnierkalender nicht auswählbar."
                )
            await day.first.click()
            return

        if target_month < months[0]:
            await page.locator(".month-item:visible").first.locator(
                ".button-previous-month"
            ).click()
        else:
            await page.locator(".month-item:visible").last.locator(
                ".button-next-month"
            ).click()
        await page.wait_for_timeout(50)

    raise RuntimeError(
        f"Der {target:%d.%m.%Y} liegt außerhalb des auswählbaren Turnierzeitraums."
    )


async def _set_search_period(page, date_from: str, date_to: str) -> None:
    start = date.fromisoformat(date_from)
    end = date.fromisoformat(date_to)
    field = page.get_by_role("textbox", name="Turnierzeitraum")
    await field.click()
    await _select_calendar_date(page, start, field)
    await _select_calendar_date(page, end, field)
    await page.keyboard.press("Escape")

    expected = f"{start:%d.%m.%Y} - {end:%d.%m.%Y}"
    if await field.input_value() != expected:
        raise RuntimeError(
            f"Der Suchzeitraum wurde nicht übernommen (erwartet: {expected})."
        )


async def _apply_search_criteria(page, criteria: TournamentSearchCriteria) -> None:
    if criteria.location:
        location = page.get_by_role("textbox", name="Ort oder Adresse")
        await location.fill(criteria.location)
        await _reject_optional_cookies(page, timeout_ms=0)
        await location.press("ArrowDown")
        await location.press("Enter")
        if criteria.radius_km:
            radius = page.get_by_role("combobox", name="Umkreis")
            for _ in range(40):
                if not await radius.is_disabled():
                    break
                await page.wait_for_timeout(50)
            else:
                raise RuntimeError("Der Suchradius ist trotz Ortsangabe nicht verfügbar.")
            await radius.select_option(label=f"Umkreis ({criteria.radius_km} km)")

    if criteria.date_from and criteria.date_to:
        await _set_search_period(page, criteria.date_from, criteria.date_to)

    await _select_age_classes(page, criteria.age_classes)

    needs_advanced_filters = any(
        (
            criteria.tournament_name,
            criteria.dtb_category,
            criteria.tournament_type,
            criteria.association,
        )
    )
    if needs_advanced_filters:
        await page.get_by_role("button", name=re.compile("weitere Filter")).click()
        if criteria.tournament_name:
            await page.get_by_role("textbox", name="Turniername").fill(
                criteria.tournament_name
            )
        if criteria.dtb_category:
            await _select_dtb_category(page, criteria.dtb_category)
        if criteria.tournament_type:
            tournament_type_labels = {
                "ranked": "DTB Ranglisten-Turniere",
                "lk": "LK-Turniere",
                "unrated": "Turniere ohne RL/LK-Wertung",
            }
            await page.get_by_role("combobox", name="Turnierart").select_option(
                label=tournament_type_labels[criteria.tournament_type]
            )
        if criteria.association:
            await _select_association(page, criteria.association)
        await page.get_by_role("button", name="Filter speichern", exact=True).click()
        await page.get_by_role("button", name="Suchen", exact=True).wait_for(
            state="visible",
            timeout=10_000,
        )


async def _load_all_tournament_results(page) -> list[str]:
    warnings: list[str] = []
    cards = page.locator('[role="row"]').filter(
        has=page.get_by_role("button", name="Turnier anzeigen", exact=True)
    )
    for _ in range(MAX_TOURNAMENT_LOADS):
        more = page.get_by_role(
            "button",
            name=re.compile(r"Mehr Turniere anzeigen", re.IGNORECASE),
        ).first
        if await more.count() == 0:
            break
        before = await cards.count()
        await more.scroll_into_view_if_needed()
        await more.click()
        await page.wait_for_timeout(1200)
        if await cards.count() <= before:
            warnings.append(
                "Die Turniersuche hat trotz weiterer Treffer keine zusätzlichen "
                "Ergebnisse geladen."
            )
            break
    else:
        warnings.append(
            "Die Ergebnisliste wurde nach 100 Erweiterungen begrenzt; "
            "bitte die Suchkriterien weiter eingrenzen."
        )
    return warnings


async def _reject_optional_cookies(page, timeout_ms: int = 8_000) -> None:
    reject = page.get_by_role("button", name="Alles ablehnen", exact=True).first
    if timeout_ms:
        try:
            await reject.wait_for(state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError:
            return
    elif not await reject.is_visible():
        return
    await reject.click()
    await reject.wait_for(state="hidden", timeout=5_000)


async def _run_search(
    page,
    criteria: TournamentSearchCriteria,
) -> tuple[list[TournamentSearchResult], list[str]]:
    await page.goto(TOURNAMENT_SEARCH_URL, wait_until="domcontentloaded")
    await _reject_optional_cookies(page)
    await page.get_by_role("textbox", name="Ort oder Adresse").wait_for(
        state="visible",
        timeout=30_000,
    )
    await _apply_search_criteria(page, criteria)
    await page.get_by_role("button", name="Suchen", exact=True).click()
    await page.wait_for_timeout(1800)
    warnings = await _load_all_tournament_results(page)
    return await _parse_search_results(page), warnings


async def search_tournaments(
    criteria: TournamentSearchCriteria,
) -> tuple[list[TournamentSearchResult], list[str]]:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False)
        try:
            page = await browser.new_page()
            return await _run_search(page, criteria)
        finally:
            await browser.close()


async def _is_logged_in(page) -> bool:
    logout = page.get_by_role("link", name=re.compile(r"^Logout$", re.IGNORECASE))
    return await logout.count() > 0 and await logout.first.is_visible()


async def _login_through_tournament_prompt(
    page,
    timeout_seconds: int = LOGIN_TIMEOUT_SECONDS,
) -> None:
    prompt = page.get_by_text(
        re.compile(r"Bitte logge dich ein, um nähere Informationen zum Turnier"),
        exact=False,
    )
    await prompt.wait_for(state="visible", timeout=10_000)
    dialog = page.locator(".z-window").filter(
        has_text="Bitte logge dich ein, um nähere Informationen zum Turnier"
    )
    await dialog.get_by_role("button", name="Login", exact=True).click(
        no_wait_after=True
    )
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        if await _is_logged_in(page):
            return
        await page.wait_for_timeout(1000)
    raise TimeoutError(
        "Die Anmeldung wurde nicht abgeschlossen. Bitte melden Sie sich im "
        "geöffneten tennis.de-Browserfenster an."
    )


async def _find_tournament_card(page, selected: TournamentSearchResult):
    cards = page.locator('[role="row"]').filter(
        has=page.get_by_role("button", name="Turnier anzeigen", exact=True)
    )
    for index in range(await cards.count()):
        card = cards.nth(index)
        button_texts = await card.get_by_role("button").all_inner_texts()
        name = next(
            (
                value.strip()
                for value in button_texts
                if value.strip()
                and value.strip() != "Turnier anzeigen"
                and "favorit" not in value.casefold()
            ),
            None,
        )
        period = await _text_for_image_alt(card, "Turnierzeitraum")
        venue = await _text_for_image_alt(card, "Austragungsort")
        if (
            name == selected.name
            and period == selected.period
            and venue == selected.venue
        ):
            return card
    raise LookupError(
        f"Der Treffer '{selected.name}' ({selected.period or 'ohne Zeitraum'}, "
        f"{selected.venue or 'ohne Ort'}) ist bei der erneuten Suche nicht mehr vorhanden."
    )


async def _return_to_search(page, criteria: TournamentSearchCriteria) -> None:
    await page.goto(TOURNAMENT_SEARCH_URL, wait_until="domcontentloaded")
    await _reject_optional_cookies(page)
    await page.get_by_role("textbox", name="Ort oder Adresse").wait_for(
        state="visible",
        timeout=30_000,
    )
    await _apply_search_criteria(page, criteria)
    await page.get_by_role("button", name="Suchen", exact=True).click()
    await page.wait_for_timeout(1200)
    await _load_all_tournament_results(page)


async def _open_tournament(
    page,
    selected: TournamentSearchResult,
) -> str:
    card = await _find_tournament_card(page, selected)
    await card.get_by_role("button", name="Turnier anzeigen", exact=True).click()
    try:
        await page.wait_for_url(re.compile(r"#detail/\d+"), timeout=5000)
    except PlaywrightTimeoutError:
        await _login_through_tournament_prompt(page)
        raise PermissionError("Bitte wiederhole die Turnierauswahl nach der Anmeldung.")
    match = re.search(r"#detail/(\d+)", page.url)
    if not match:
        raise RuntimeError("Die Turnier-ID konnte aus der Detailansicht nicht gelesen werden.")
    return match.group(1)


async def _read_entry_list(
    page,
    tournament_id: str,
    tournament: TournamentSearchResult,
    category_code: str,
    competition_row,
) -> TournamentEntryList:
    competition_name = (await competition_row.inner_text()).strip().splitlines()[0]
    await competition_row.get_by_role(
        "button",
        name="Meldeliste",
        exact=True,
    ).click()
    await page.wait_for_url(re.compile(r"#mlist/\d+/\d+/[^/]+/"), timeout=30_000)

    list_match = re.search(r"#mlist/(\d+)/(\d+)/([^/]+)/", page.url)
    if not list_match or list_match.group(1) != tournament_id:
        raise RuntimeError("Die Meldeliste führte nicht zur erwarteten Turnier-ID.")
    _, competition_id, competition_code = list_match.groups()

    title_match = re.search(
        r"Meldeliste für\s+([^\n]+)",
        await page.locator("body").inner_text(),
        re.IGNORECASE,
    )
    list_title = title_match.group(1).strip() if title_match else None

    entry_grid = page.get_by_role("grid").filter(
        has=page.get_by_role("columnheader", name="Name", exact=True)
    )
    if await entry_grid.count() != 1:
        raise RuntimeError("Die Spielerliste konnte nicht eindeutig gefunden werden.")
    rows = entry_grid.get_by_role("row")
    entries = parse_entry_list_rows(
        [
            await rows.nth(index).inner_text()
            for index in range(await rows.count())
        ]
    )
    body_text = await page.locator("body").inner_text()
    listed_count = (
        re.search(r"(\d+)\s+Spieler(?::innen)?", list_title, re.IGNORECASE)
        if list_title
        else None
    )
    if not listed_count:
        listed_count = re.search(
            r"(\d+)\s+Spieler(?::innen)?",
            body_text,
            re.IGNORECASE,
        )
    warnings = []
    if listed_count and int(listed_count.group(1)) != len(entries):
        warnings.append(
            f"Die Seite nennt {listed_count.group(1)} Einträge, "
            f"ausgelesen wurden {len(entries)}."
        )

    return TournamentEntryList(
        tournament_id=tournament_id,
        tournament_name=tournament.name,
        tournament_period=tournament.period,
        venue=tournament.venue,
        category_code=category_code,
        competition_code=competition_code,
        competition_id=competition_id,
        competition_name=competition_name,
        retrieved_at=datetime.now().astimezone().isoformat(),
        entries=entries,
        warnings=warnings,
    )


async def retrieve_selected_entry_lists(
    criteria: TournamentSearchCriteria,
    selected: list[tuple[TournamentSearchResult, list[str]]],
    timeout_seconds: int = LOGIN_TIMEOUT_SECONDS,
) -> TournamentDataset:
    dataset = TournamentDataset(
        retrieved_at=datetime.now().astimezone().isoformat(),
        criteria=criteria,
    )
    if not selected:
        raise ValueError("Es wurden keine Turniere oder Altersklassen ausgewählt.")

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False)
        try:
            page = await browser.new_page()
            tournaments, search_warnings = await _run_search(page, criteria)
            dataset.warnings.extend(search_warnings)
            if not tournaments:
                raise LookupError("Die Suche lieferte beim Abruf keine Turniere.")

            first_card = await _find_tournament_card(page, selected[0][0])
            await first_card.get_by_role(
                "button",
                name="Turnier anzeigen",
                exact=True,
            ).click()
            first_tournament_id: str | None = None
            try:
                await page.wait_for_url(re.compile(r"#detail/\d+"), timeout=5000)
                first_match = re.search(r"#detail/(\d+)", page.url)
                first_tournament_id = first_match.group(1) if first_match else None
            except PlaywrightTimeoutError:
                prompt = page.get_by_text(
                    re.compile(r"Bitte logge dich ein, um nähere Informationen zum Turnier"),
                    exact=False,
                )
                if await prompt.count() == 0:
                    raise RuntimeError(
                        "Die Turnierdetailseite wurde nicht geöffnet und es erschien "
                        "auch keine Anmeldeaufforderung."
                    )
                await _login_through_tournament_prompt(page, timeout_seconds)
                await _return_to_search(page, criteria)

            for selection_index, (tournament, categories) in enumerate(selected):
                if selection_index == 0 and first_tournament_id:
                    tournament_id = first_tournament_id
                else:
                    tournament_id = await _open_tournament(page, tournament)
                competition_rows = page.locator('[role="row"]').filter(
                    has=page.get_by_role("button", name="Meldeliste", exact=True)
                )
                available_rows = []
                for index in range(await competition_rows.count()):
                    row = competition_rows.nth(index)
                    row_text = await row.inner_text()
                    if any(
                        competition_matches_age_class(category, row_text)
                        for category in categories
                    ):
                        available_rows.append((row, row_text))

                for category in categories:
                    matching_rows = [
                        (row, row_text)
                        for row, row_text in available_rows
                        if competition_matches_age_class(category, row_text)
                    ]
                    if not matching_rows:
                        dataset.warnings.append(
                            f"Für {tournament.name} wurde keine Konkurrenz für "
                            f"die Altersklasse {category} gefunden."
                        )
                        continue
                    for row, _ in matching_rows:
                        entry_list = await _read_entry_list(
                            page,
                            tournament_id,
                            tournament,
                            category,
                            row,
                        )
                        dataset.entry_lists.append(entry_list)
                        dataset.warnings.extend(entry_list.warnings)
                        await page.locator("button").filter(
                            has_text="Zurück zum Turnier"
                        ).click()
                        await page.wait_for_url(
                            re.compile(rf"#detail/{re.escape(tournament_id)}"),
                            timeout=30_000,
                        )

                await _return_to_search(page, criteria)
        finally:
            await browser.close()

    if not dataset.entry_lists and not dataset.warnings:
        dataset.warnings.append("Für die ausgewählten Kategorien wurden keine Meldelisten gefunden.")
    return dataset
