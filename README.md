# Tennis.de Datenabruf

Lokale Anwendung zum read-only Abruf von Spielerdaten über tennis.de.

Die Anwendung fordert keine Zugangsdaten an und speichert keine Zugangsdaten oder Cookies.
Die Anmeldung erfolgt in einem sichtbaren Browserfenster.

## Start

```powershell
python -m pip install -e ".[dev]"
python -m playwright install chromium
python -m uvicorn tennis_de_data.main:app --reload
```

Danach `http://127.0.0.1:8000` öffnen.
