#!/usr/bin/env python3
"""
Genera la coleccion y el entorno en formato v2.1 (el que importa la app de
Postman) a partir de los archivos v3 que viven en postman/.

Los archivos v3 son la fuente de la verdad: se editan ahi, se revisan en el
diff y se corren con `postman collection run`. Este script solo genera las
copias que se arrastran a la app.

    python3 scripts/postman-export-v21.py
    # -> postman/clinics-e2e.postman_collection.json
    # -> postman/local.postman_environment.json

Los dos archivos generados no se versionan: son derivados.
"""

import json
import pathlib
import sys
import uuid
from datetime import datetime, timezone

import yaml

RAIZ = pathlib.Path(__file__).resolve().parent.parent
COLECCION = RAIZ / "postman" / "collections" / "clinics-e2e"
ENTORNO = RAIZ / "postman" / "environments" / "local.environment.yaml"
SALIDA = RAIZ / "postman" / "clinics-e2e.postman_collection.json"
SALIDA_ENTORNO = RAIZ / "postman" / "local.postman_environment.json"

# Los tipos de script de v3 y a que evento de v2.1 corresponde. En las
# peticiones el tipo va pelado ("afterResponse"); en la definicion de la
# coleccion lleva prefijo ("http:afterResponse").
EVENTOS = {
    "beforeRequest": "prerequest",
    "afterResponse": "test",
    "http:beforeRequest": "prerequest",
    "http:afterResponse": "test",
}


def leer(archivo):
    with archivo.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def scripts_v21(scripts):
    """Convierte [{type, code, language}] de v3 en [{listen, script}] de v2.1."""
    salida = []
    for script in scripts or []:
        listen = EVENTOS.get(script.get("type"))
        if listen is None:
            continue
        codigo = script.get("code") or ""
        salida.append({
            "listen": listen,
            "script": {
                "type": script.get("language", "text/javascript"),
                "exec": codigo.split("\n"),
            },
        })
    return salida


def auth_v21(auth):
    """El auth de v3 es {type, credentials}; el de v2.1 pone las credenciales
    bajo una clave que depende del tipo (bearer, basic, apikey...)."""
    if not auth:
        return None
    tipo = auth.get("type")
    if tipo in (None, "noauth"):
        return {"type": "noauth"}
    credenciales = [
        {"key": c.get("key"), "value": c.get("value"), "type": "string"}
        for c in auth.get("credentials") or []
    ]
    if tipo == "bearer":
        return {"type": "bearer", "bearer": credenciales}
    if tipo == "basic":
        return {"type": "basic", "basic": credenciales}
    if tipo == "apikey":
        return {"type": "apikey", "apikey": credenciales}
    return {"type": tipo}


def peticion_v21(archivo):
    """Un archivo *.request.yaml v3 pasa a ser un item de v2.1."""
    dato = leer(archivo)
    peticion = {
        "method": dato.get("method", "GET"),
        "url": dato.get("url", ""),
    }

    headers = dato.get("headers") or []
    if headers:
        peticion["header"] = [
            {"key": h.get("key"), "value": h.get("value"), "type": "text"}
            for h in headers
        ]

    # El URL va como string: la app lo parsea sola y muestra los query params.
    # Armarlo a mano con host/path es fragile, porque el host puede ser una
    # variable ({{booking_url}}) y no un nombre de dominio.
    query = dato.get("queryParams") or []
    if query:
        peticion["url"] = dato.get("url", "")

    body = dato.get("body")
    if body:
        if body.get("type") == "json":
            peticion["body"] = {
                "mode": "raw",
                "raw": body.get("content", ""),
                "options": {"raw": {"language": "json"}},
            }
        else:
            peticion["body"] = {"mode": body.get("type"), "raw": body.get("content", "")}

    auth = auth_v21(dato.get("auth"))
    if auth:
        peticion["auth"] = auth

    item = {
        "name": dato.get("name") or archivo.stem.replace(".request", ""),
        "request": peticion,
        "response": [],
    }

    eventos = scripts_v21(dato.get("scripts"))
    if eventos:
        item["event"] = eventos

    return item


def entorno_v21():
    """El entorno v3 (YAML) al formato v2.1 (JSON), que es el que acepta la
    app de Postman al importar."""
    if not ENTORNO.is_file():
        return None

    dato = leer(ENTORNO)
    valores = []
    for valor in dato.get("values") or []:
        valores.append({
            "key": valor.get("key"),
            "value": str(valor.get("value", "")),
            "type": valor.get("type", "default"),
            "enabled": bool(valor.get("enabled", True)),
        })

    return {
        "id": str(uuid.uuid4()),
        "name": dato.get("name", "Local"),
        "values": valores,
        "_postman_variable_scope": "environment",
        "_postman_exported_at": datetime.now(timezone.utc).isoformat(),
        "_postman_exported_using": "clinics_booking_service/scripts/postman-export-v21.py",
    }


def main():
    if not COLECCION.is_dir():
        print(f"No se encuentra la coleccion en {COLECCION}", file=sys.stderr)
        return 1

    definicion = leer(COLECCION / ".resources" / "definition.yaml")

    coleccion = {
        "info": {
            "_postman_id": str(uuid.uuid4()),
            "name": definicion.get("name", "Clinics E2E"),
            "description": (definicion.get("description") or "").strip(),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "item": [],
    }

    for archivo in sorted(COLECCION.glob("*.request.yaml")):
        coleccion["item"].append(peticion_v21(archivo))

    variables = definicion.get("variables") or []
    if variables:
        # Sin "type": si se declara como string, el runner convierte a texto lo
        # que se guarde y las comparaciones con numeros dejan de coincidir.
        coleccion["variable"] = [
            {"key": v.get("key"), "value": str(v.get("value", ""))}
            for v in variables
        ]

    auth = auth_v21(definicion.get("auth"))
    if auth:
        coleccion["auth"] = auth

    eventos = scripts_v21(definicion.get("scripts"))
    if eventos:
        coleccion["event"] = eventos

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    with SALIDA.open("w", encoding="utf-8") as f:
        json.dump(coleccion, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"Generada {SALIDA.relative_to(RAIZ)} con {len(coleccion['item'])} peticiones")

    entorno = entorno_v21()
    if entorno is not None:
        with SALIDA_ENTORNO.open("w", encoding="utf-8") as f:
            json.dump(entorno, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"Generada {SALIDA_ENTORNO.relative_to(RAIZ)} con "
              f"{len(entorno['values'])} variables")

    return 0


if __name__ == "__main__":
    sys.exit(main())
