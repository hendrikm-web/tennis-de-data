# Tennis.de Datenabruf

Lokale Anwendung zum read-only Abruf von Spieler- und Turnierdaten über tennis.de.

Die Anwendung fordert keine Zugangsdaten an und speichert keine Zugangsdaten oder Cookies.
Die Anmeldung erfolgt bei Bedarf manuell in einem sichtbaren Browserfenster. Optionale
Cookies werden abgelehnt.

## Turniermeldelisten

1. Turniere nach Name, Ort, Zeitraum, Altersklassen, DTB-Kategorie, Turnierart oder
   Verband suchen.
2. In der Trefferliste einzelne Turniere und deren Altersklassen auswählen.
3. Die Anwendung ruft ausschließlich die Meldelisten der ausgewählten Konkurrenzen ab.
   JSON- und Excel-Export stehen zur Auswahl.

Für Turnierdetails ist eine Anmeldung auf tennis.de erforderlich. Sie können sich im
geöffneten Browserfenster anmelden; die Anwendung speichert die Anmeldung nicht.

## Start unter Windows

Doppelklicken Sie auf `start_tennis_de_data.bat`. Beim ersten Start richtet das Skript die lokale Python-Umgebung ein und installiert die benötigten Pakete sowie Chromium. Dafür werden Python 3.11 oder neuer und eine Internetverbindung benötigt.

Anschließend startet die Anwendung und öffnet automatisch `http://127.0.0.1:8000` im Browser. Lassen Sie das Serverfenster geöffnet, solange Sie die Anwendung verwenden. Zum Beenden im Serverfenster `Strg+C` drücken.

Für den bequemeren Zugriff können Sie mit der rechten Maustaste auf `start_tennis_de_data.bat` klicken und eine Verknüpfung auf dem Desktop erstellen.

### Manueller Start

Alternativ in PowerShell im Projektordner:

```powershell
python -m pip install -e .
python -m playwright install chromium
python -m uvicorn tennis_de_data.main:app --host 127.0.0.1 --port 8000
```

Danach `http://127.0.0.1:8000` im Browser öffnen.
