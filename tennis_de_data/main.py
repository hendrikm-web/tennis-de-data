import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from .exports import (
    export_player_json,
    export_player_xlsx,
    export_tournament_json,
    export_tournament_xlsx,
)
from .models import TournamentSearchCriteria, TournamentSearchResult
from .player_scraper import retrieve_player
from .tournament_scraper import retrieve_selected_entry_lists, search_tournaments

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Tennis.de Datenabruf")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


@dataclass
class CachedTournamentSearch:
    created_at: float
    criteria: TournamentSearchCriteria
    tournaments: list[TournamentSearchResult]
    warnings: list[str]


_tournament_searches: dict[str, CachedTournamentSearch] = {}
_SEARCH_CACHE_TTL_SECONDS = 3600


def _purge_tournament_searches() -> None:
    cutoff = time.monotonic() - _SEARCH_CACHE_TTL_SECONDS
    for search_id, cached in list(_tournament_searches.items()):
        if cached.created_at < cutoff:
            del _tournament_searches[search_id]


def _parse_age_classes(value: str) -> list[str]:
    categories = [part.upper() for part in re.split(r"[,;\s]+", value.strip()) if part]
    invalid = [category for category in categories if not re.fullmatch(r"[MW]\d{1,2}", category)]
    if invalid:
        raise ValueError(
            "Altersklassen bitte als Codes eingeben, z. B. M18, W18 oder M40."
        )
    return list(dict.fromkeys(categories))


def _index_context(error: str | None = None) -> dict[str, str | None]:
    today = date.today()
    return {
        "error": error,
        "date_from": today.isoformat(),
        "date_to": (today + timedelta(days=14)).isoformat(),
    }


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html", _index_context())


@app.post("/players/retrieve")
async def retrieve(
    request: Request,
    player_id: str = Form(...),
    formats: list[str] = Form(default=["json", "xlsx"]),
):
    player_id = player_id.strip()
    if not player_id.isdigit():
        return templates.TemplateResponse(
            request,
            "index.html",
            {**_index_context(), "error": "Bitte eine numerische DTB-ID eingeben."},
            status_code=400,
        )

    try:
        player = await retrieve_player(player_id)
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                **_index_context(),
                "error": f"Spielerdaten konnten nicht abgerufen werden: {exc}",
            },
            status_code=502,
        )

    job_id = uuid4().hex
    downloads: dict[str, str] = {}
    if "json" in formats:
        json_path = OUTPUT_DIR / f"player-{player_id}-{job_id}.json"
        export_player_json(player, json_path)
        downloads["json"] = str(json_path)
    if "xlsx" in formats:
        xlsx_path = OUTPUT_DIR / f"player-{player_id}-{job_id}.xlsx"
        export_player_xlsx(player, xlsx_path)
        downloads["xlsx"] = str(xlsx_path)

    return templates.TemplateResponse(
        request,
        "result.html",
        {"player": player, "downloads": downloads},
    )


@app.post("/tournaments/search")
async def search_tournament_form(
    request: Request,
    tournament_name: str = Form(default=""),
    location: str = Form(default=""),
    radius_km: str = Form(default=""),
    date_from: str = Form(default=""),
    date_to: str = Form(default=""),
    age_classes: str = Form(default=""),
    dtb_category: str = Form(default=""),
    tournament_type: str = Form(default=""),
    association: str = Form(default=""),
):
    try:
        if bool(date_from) != bool(date_to):
            raise ValueError("Bitte beide Datumsfelder ausfüllen oder beide leer lassen.")
        if date_from:
            start = date.fromisoformat(date_from)
            end = date.fromisoformat(date_to)
            if start > end:
                raise ValueError("Das Startdatum muss vor dem Enddatum liegen.")

        selected_radius = int(radius_km) if radius_km else None
        if selected_radius not in {None, 10, 25, 50, 100, 150, 200}:
            raise ValueError("Bitte einen angebotenen Suchradius auswählen.")
        if selected_radius and not location.strip():
            raise ValueError("Für einen Suchradius bitte auch einen Ort eingeben.")

        if tournament_type not in {"", "ranked", "lk", "unrated"}:
            raise ValueError("Bitte eine gültige Turnierart auswählen.")

        criteria = TournamentSearchCriteria(
            tournament_name=tournament_name.strip() or None,
            location=location.strip() or None,
            radius_km=selected_radius,
            date_from=date_from or None,
            date_to=date_to or None,
            age_classes=_parse_age_classes(age_classes),
            dtb_category=dtb_category.strip() or None,
            tournament_type=tournament_type or None,
            association=association.strip() or None,
        )
    except (TypeError, ValueError) as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {**_index_context(), "error": f"Turniersuche fehlgeschlagen: {exc}"},
            status_code=400,
        )

    try:
        tournaments, warnings = await search_tournaments(criteria)
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {**_index_context(), "error": f"Turniersuche fehlgeschlagen: {exc}"},
            status_code=502,
        )

    _purge_tournament_searches()
    search_id = uuid4().hex
    for tournament in tournaments:
        tournament.token = uuid4().hex
    _tournament_searches[search_id] = CachedTournamentSearch(
        created_at=time.monotonic(),
        criteria=criteria,
        tournaments=tournaments,
        warnings=warnings,
    )
    if not tournaments:
        warnings.append("Keine Turniere mit diesen Suchkriterien gefunden.")

    return templates.TemplateResponse(
        request,
        "tournament_selection.html",
        {
            "search_id": search_id,
            "criteria": criteria,
            "tournaments": tournaments,
            "warnings": warnings,
            "error": None,
            "selected_tokens": [],
            "selected_categories": {},
        },
    )


@app.post("/tournaments/retrieve")
async def retrieve_tournament_lists(request: Request):
    form = await request.form()
    search_id = str(form.get("search_id", ""))
    cached = _tournament_searches.get(search_id)
    if not cached or time.monotonic() - cached.created_at > _SEARCH_CACHE_TTL_SECONDS:
        _tournament_searches.pop(search_id, None)
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                **_index_context(),
                "error": "Die Suchergebnisse sind abgelaufen. Bitte erneut suchen.",
            },
            status_code=400,
        )

    selected_tokens = [str(value) for value in form.getlist("tournament_tokens")]
    tournaments_by_token = {item.token: item for item in cached.tournaments}
    if not selected_tokens or any(token not in tournaments_by_token for token in selected_tokens):
        error = "Bitte mindestens ein gültiges Turnier auswählen."
        return templates.TemplateResponse(
            request,
            "tournament_selection.html",
            {
                "search_id": search_id,
                "criteria": cached.criteria,
                "tournaments": cached.tournaments,
                "warnings": cached.warnings,
                "error": error,
                "selected_tokens": selected_tokens,
                "selected_categories": {},
            },
            status_code=400,
        )

    selections = []
    selected_categories: dict[str, list[str]] = {}
    for token in selected_tokens:
        tournament = tournaments_by_token[token]
        category_values = [
            str(value)
            for value in form.getlist(f"categories_{token}")
        ]
        if not category_values or any(
            category not in tournament.age_classes for category in category_values
        ):
            error = (
                f"Bitte für „{tournament.name}“ mindestens eine der angezeigten "
                "Altersklassen auswählen."
            )
            return templates.TemplateResponse(
                request,
                "tournament_selection.html",
                {
                    "search_id": search_id,
                    "criteria": cached.criteria,
                    "tournaments": cached.tournaments,
                    "warnings": cached.warnings,
                    "error": error,
                    "selected_tokens": selected_tokens,
                    "selected_categories": {
                        token: form.getlist(f"categories_{token}")
                        for token in selected_tokens
                    },
                },
                status_code=400,
            )
        selected_categories[token] = category_values
        selections.append((tournament, category_values))

    formats = set(str(value) for value in form.getlist("formats"))
    if not formats.intersection({"json", "xlsx"}):
        return templates.TemplateResponse(
            request,
            "tournament_selection.html",
            {
                "search_id": search_id,
                "criteria": cached.criteria,
                "tournaments": cached.tournaments,
                "warnings": cached.warnings,
                "error": "Bitte mindestens ein Exportformat auswählen.",
                "selected_tokens": selected_tokens,
                "selected_categories": selected_categories,
            },
            status_code=400,
        )

    try:
        dataset = await retrieve_selected_entry_lists(
            cached.criteria,
            selections,
        )
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "tournament_selection.html",
            {
                "search_id": search_id,
                "criteria": cached.criteria,
                "tournaments": cached.tournaments,
                "warnings": cached.warnings,
                "error": f"Meldelisten konnten nicht abgerufen werden: {exc}",
                "selected_tokens": selected_tokens,
                "selected_categories": selected_categories,
            },
            status_code=502,
        )

    job_id = uuid4().hex
    downloads: dict[str, str] = {}
    if "json" in formats:
        json_path = OUTPUT_DIR / f"tournaments-{job_id}.json"
        export_tournament_json(dataset, json_path)
        downloads["json"] = str(json_path)
    if "xlsx" in formats:
        xlsx_path = OUTPUT_DIR / f"tournaments-{job_id}.xlsx"
        export_tournament_xlsx(dataset, xlsx_path)
        downloads["xlsx"] = str(xlsx_path)
    _tournament_searches.pop(search_id, None)

    return templates.TemplateResponse(
        request,
        "tournament_result.html",
        {"dataset": dataset, "downloads": downloads},
    )


@app.get("/downloads")
async def download(path: str):
    file_path = Path(path)
    if file_path.parent.resolve() != OUTPUT_DIR.resolve():
        return HTMLResponse("Unerlaubter Dateipfad.", status_code=403)
    if not file_path.is_file():
        return HTMLResponse("Datei nicht gefunden.", status_code=404)
    return FileResponse(
        file_path,
        filename=file_path.name,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            if file_path.suffix == ".xlsx"
            else "application/json"
        ),
    )
