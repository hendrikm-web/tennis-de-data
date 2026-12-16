from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from .exports import export_player_json, export_player_xlsx
from .player_scraper import retrieve_player

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Tennis.de Datenabruf")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html")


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
            {"error": "Bitte eine numerische DTB-ID eingeben."},
            status_code=400,
        )

    try:
        player = await retrieve_player(player_id)
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {"error": f"Spielerdaten konnten nicht abgerufen werden: {exc}"},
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
