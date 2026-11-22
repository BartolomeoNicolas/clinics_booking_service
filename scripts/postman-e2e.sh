#!/usr/bin/env bash
#
# Corre el camino completo de punta a punta contra los servicios de verdad:
# registro, login, catalogo, disponibilidad, reserva, telefono, confirmacion,
# listado y cancelacion.
#
#   ./scripts/postman-e2e.sh
#
# Requisitos:
#   - el servicio de reservas escuchando en :8099
#   - el servicio de catalogo escuchando en :8098
#   - el CLI de Postman en el PATH (postman update)
#
# El codigo de salida es el de las aserciones: 0 si todo paso, distinto de 0
# si alguna fallo. Un 200 con una asercion fallada tambien es fallo.

set -uo pipefail

cd "$(dirname "$0")/.."

COLECCION="postman/collections/clinics-e2e"
ENTORNO="postman/environments/local.environment.yaml"

if ! command -v postman > /dev/null 2>&1; then
    echo "Falta el CLI de Postman en el PATH." >&2
    echo "Se instala con: postman update" >&2
    exit 127
fi

if [ ! -d "$COLECCION" ]; then
    echo "No se encuentra la coleccion en $COLECCION" >&2
    exit 1
fi

echo "==> Coleccion: $COLECCION"
echo "==> Entorno:  $ENTORNO"
echo

postman collection run "$COLECCION" -e "$ENTORNO" "$@"
CODIGO=$?

echo
if [ $CODIGO -eq 0 ]; then
    echo "Camino completo: OK"
else
    echo "Camino completo: FALLO (codigo $CODIGO)" >&2
fi
exit $CODIGO
