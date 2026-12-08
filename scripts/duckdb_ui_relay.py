"""Relais TCP IPv4 -> IPv6 pour DuckDB UI sur Onyxia.

DuckDB UI écoute sur `localhost`, qui résout vers ::1 (IPv6) dans le conteneur,
alors que le proxy de code-server se connecte en IPv4 -> ECONNREFUSED.
De plus, DuckDB UI refuse (401) les requêtes dont l'Origin n'est pas localhost :
le relais réécrit donc cet en-tête.
Ce relais écoute sur 0.0.0.0:<port_public> et redirige vers [::1]:<port_ui>.

Usage : python scripts/duckdb_ui_relay.py [port_public=4213] [port_ui=4213]
Le même port convient aux deux : le relais écoute en IPv4, DuckDB en IPv6.
"""

import asyncio
import json
import re
import socket
import subprocess
import sys

PUBLIC_PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 4213
UI_PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 4213


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        writer.close()


ORIGIN_RE = re.compile(rb"(?im)^Origin:[^\r\n]*")
LOCAL_ORIGIN = f"Origin: http://localhost:{UI_PORT}".encode()


async def pipe_rewriting_origin(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    """Comme pipe(), mais remplace l'en-tête Origin (sinon DuckDB UI répond 401)."""
    pending = b""
    try:
        while True:
            try:
                # Délai court : la fin incomplète retenue est envoyée si rien n'arrive.
                data = await asyncio.wait_for(reader.read(65536), 0.05 if pending else None)
            except TimeoutError:
                data = None
            if data == b"":
                break
            if data is None:  # délai écoulé : vider le reste tel quel
                cut = len(pending)
            else:
                pending += data
                # Ne réécrire que des lignes complètes (un en-tête peut être coupé en deux).
                cut = pending.rfind(b"\n") + 1
                if cut == 0 and len(pending) < 65536:
                    continue
                cut = cut or len(pending)
            writer.write(ORIGIN_RE.sub(LOCAL_ORIGIN, pending[:cut]))
            pending = pending[cut:]
            await writer.drain()
        if pending:
            writer.write(ORIGIN_RE.sub(LOCAL_ORIGIN, pending))
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        writer.close()


async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
    try:
        ui_r, ui_w = await asyncio.open_connection("::1", UI_PORT)
    except OSError:
        client_w.close()
        return
    await asyncio.gather(pipe_rewriting_origin(client_r, ui_w), pipe(ui_r, client_w))


def public_url() -> str | None:
    """URL Onyxia du port exposé, lue dans l'ingress Kubernetes du service.

    Le pod s'appelle <service>-0 (ex. vscode-python-273931-0) ; on cherche l'ingress
    de ce service dont le backend est PUBLIC_PORT (onglet Networking d'Onyxia).
    """
    instance = socket.gethostname().rsplit("-", 1)[0]
    try:
        out = subprocess.run(
            ["kubectl", "get", "ingress", "-o", "json"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for ing in json.loads(out).get("items", []):
        labels = ing["metadata"].get("labels", {})
        if labels.get("app.kubernetes.io/instance") != instance:
            continue
        scheme = "https" if ing["spec"].get("tls") else "http"
        for rule in ing["spec"].get("rules", []):
            for path in rule.get("http", {}).get("paths", []):
                if path["backend"].get("service", {}).get("port", {}).get("number") == PUBLIC_PORT:
                    return f"{scheme}://{rule['host']}/"
    return None


async def main() -> None:
    try:
        server = await asyncio.start_server(handle, "0.0.0.0", PUBLIC_PORT)
    except OSError as e:
        sys.exit(f"Port {PUBLIC_PORT} indisponible ({e.strerror}) : un relais tourne déjà ?")
    print(f"Relais 0.0.0.0:{PUBLIC_PORT} -> [::1]:{UI_PORT} (Ctrl+C pour arrêter)", flush=True)
    if url := public_url():
        print(f"\nDuckDB UI : {url}\n", flush=True)
    else:
        print(
            f"\nURL introuvable : port {PUBLIC_PORT} non exposé sur ce service ?\n"
            "Voir Onyxia > Mes services > README (port personnalisé, onglet Networking).\n"
            "Attention : l'adresse VS Code .../proxy/<port>/ ne fonctionne pas.\n",
            flush=True,
        )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
