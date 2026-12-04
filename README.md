# clinics_booking_service
Sistema que maneja los turnos y reservas

## Stack

Java 25 · Spring Boot 4.1.1 · Gradle 9.6.0 · PostgreSQL 16 · Liquibase ·
spring-kafka · JPA/Hibernate · springdoc

## Arquitectura

Hexagonal, siguiendo el repo de referencia del profesor `dqmdz/hexagonal`.
**Cinco** bounded contexts:

- **`user`** — registro, login y emisión del JWT de sesión. Es el dueño de la identidad.
- **`availability`** — cálculo de slots disponibles.
- **`reservation`** — procesos de reserva y su máquina de estados.
- **`catalog`** — capa anti-corrupción sobre el servicio de catálogo. Es consumida por
  `availability` y por `reservation`, y por eso es contexto propio y no vive en uno de ellos.
- **`catedra`** — capa anti-corrupción sobre el servicio central de la cátedra: ocupaciones,
  retenes, confirmación, listado y cancelación. Mismo motivo que `catalog`.

```
com.bartolomeo.clinics.booking.<contexto>/
├── domain/            modelo + ports/{in,out}   ← sin Spring, sin JPA
├── application/       usecases/ · service/ · exception/
└── infrastructure/    persistence/ · web/ · messaging/ · catedra/ · security/
```

**Lo no obvio:** los ports `in` (interfaces de caso de uso) viven en `domain/ports/in`, no en
`application`. Es contraintuitivo y es la convención del profesor.

## Errores de la cátedra

La cátedra advierte que sus mensajes son texto libre y que **los clientes deben decidir por
`status` y `code`, nunca por el texto de `detail`**. Este servicio sigue esa regla y además la
aplica sobre sus propias respuestas: `CatedraProblemTranslator` recorre la matriz de la §13.1
de `INTEGRATION_REFERENCE-v2.md` y produce una excepción propia, con un `code` estable de
booking. Hay **un test por cada fila** (`CatedraProblemTranslatorTest`) y la verificación por
la red está en `CatedraAppointmentsContractTest`.

| `code` de la cátedra | HTTP | Excepción de booking | `code` de booking | HTTP |
| --- | --- | --- | --- | --- |
| `VALIDATION_ERROR` | 400 | `CatedraValidationException` | `validation-error` | 400 |
| `INVALID_DATE_RANGE` | 400 | `InvalidDateRangeException` | `validation-error` | 400 |
| `PROFESSIONAL_NOT_FOUND` | 404 | `ProfessionalNotFoundException` | `not-found` | 404 |
| `PROFESSIONAL_DISABLED` | 400 | `ProfessionalDisabledException` | `professional-disabled` | 400 |
| `INVALID_SLOT` | 400 | `InvalidSlotException` | `invalid-slot` | 400 |
| `SLOT_ALREADY_RESERVED` | 409 | `SlotAlreadyReservedException` | `slot-not-available` | 409 |
| `SLOT_ALREADY_HELD` | 409 | `SlotAlreadyHeldException` | `slot-not-available` | 409 |
| `HOLD_NOT_FOUND` | 404 | `HoldNotFoundException` | `not-found` | 404 |
| `HOLD_EXPIRED` | 404 | `HoldExpiredException` | `hold-expired` | 404 |
| `HOLD_OWNER_MISMATCH` | 403 | `HoldOwnerMismatchException` | `forbidden` | 403 |
| `EXTERNAL_PATIENT_MISMATCH` | 400 | `ExternalPatientMismatchException` | `external-patient-mismatch` | 400 |
| `RESERVATION_PROCESS_ALREADY_CONFIRMED` | 409 | `ReservationAlreadyConfirmedException` | `already-confirmed` | 409 |
| `RESERVATION_NOT_FOUND` | 404 | `ReservationNotFoundException` | `not-found` | 404 |
| `RESERVATION_OWNER_MISMATCH` | 403 | `ReservationOwnerMismatchException` | `forbidden` | 403 |
| `RESERVATION_NOT_CANCELLABLE` | 409 | `ReservationNotCancellableException` | `not-cancellable` | 409 |
| `STUDENT_INTEGRATION_NOT_FOUND` | 403 | `CatedraIntegrationMissingException` | `catedra-rejected` | 503 |
| sin `code` (rechazo de Spring Security) | 401 | `CatedraRejectedException` | `catedra-rejected` | 503 |
| sin `code` (rechazo de Spring Security) | 403 | `CatedraRejectedException` | `catedra-rejected` | 503 |
| sin `code` (infraestructura) | 503 | `CatedraUnavailableException` | `catedra-unavailable` | 503 |
| sin `code` (servidor) | 500 | `CatedraUnavailableException` | `catedra-unavailable` | 503 |
| código fuera de la matriz o cuerpo ilegible | cualquiera | `CatedraUnavailableException` | `catedra-unavailable` | 503 |

Dos decisiones que la tabla no muestra y conviene tener escritas:

- **Se responde 503, no 401 ni 403, cuando la falla es nuestra de credencial.** Un 401 le
  diría al usuario final que *él* no está autenticado —que es falso— y la app cerraría su
  sesión por un problema que no es suya.
- **Un código que no está en la matriz no se traduce adivinando.** Se cae en
  `catedra-unavailable`, con el status y el código en el mensaje: adivinar es peor, porque
  decirle a la app "ese turno no existe" cuando en realidad no se entendió la respuesta la
  haría mostrar algo falso.

### Filas que este servicio no traduce

| `code` | HTTP | Por qué no tiene traducción |
| --- | --- | --- |
| `USERNAME_ALREADY_EXISTS`, `EMAIL_ALREADY_EXISTS`, `STUDENT_GROUP_ALREADY_EXISTS`, `INVALID_GROUP_ID`, `INVALID_PASSWORD` | 400 | Pertenecen a `POST /api/student/register`. Booking no registra cuentas técnicas: no hay caso de uso que pueda recibirlos. |
| `STUDENT_INTEGRATION_NOT_FOUND` | 404 | Es la fila de `GET /api/student/integration`, que booking no llama. La misma fila con 403 —que sí le alcanza en listado, holds y cancelación— sí está traducida. |

## Reconciliación y recuperación

Un timeout no prueba que una operación haya fallado, y un reinicio no puede dejar procesos a
medio hacer. Este servicio resuelve las dos cosas:

- **Al repetir una acción con efectos, primero se consulta el estado** por los identificadores
  ya guardados: las ocupaciones para saber si el retén llegó a crearse, y el listado de
  reservas para saber si la confirmación llegó a aplicarse. Nunca se repite a ciegas.
- **Al arrancar, y cada tanto**, un barrido compara los procesos que no cerraron con el estado
  real de la cátedra (`GET /api/appointments`, filtrado por `externalPatientId`) y los deja
  donde realmente están: confirmados, cancelados, fallidos o vencidos. Es lo que hace que,
  tras un reinicio con operaciones pendientes, el servicio converja con la verdad.

Lo que **no** se toca es lo que todavía puede pasar: un proceso que solo llegó a tomar el
retén puede seguir esperando, porque la cátedra no lista los retenes y su ausencia en el
listado no prueba nada. Solo se cierra el proceso que esperaba una reserva, porque esa tenía
que existir.

El barrido corre al arrancar y después cada `clinics.reservation.sweep-interval-ms`
(60 s por defecto). Si la cátedra no responde, el barrido se anota y el servicio sigue
atendiendo: un proceso sin reconciliar se reconcilia en el próximo barrido.

## Documentación

| Qué | Dónde |
|---|---|
| **ADRs**: las decisiones que explican por qué el servicio está como está | [docs/adr](docs/adr/README.md) |
| **Errores de la cátedra**: la matriz de traducción, código por código | [abajo](#errores-de-la-cátedra) |
| **Reconciliación y recuperación**: qué pasa con los procesos a medias | [abajo](#reconciliación-y-recuperación) |
| **Contratos entre los dos servicios** | [catálogo](#arquitectura) y el README del servicio de catálogo |

## Evidencias

`./scripts/evidencias.sh` corre la suite completa y deja el informe en
`build/evidencias/`: la salida del build y el resultado test por test.

| Evidencia del §11 | Dónde se prueba |
|---|---|
| 6 · reserva confirmada mediante el flujo REST y Kafka | `ReservationFlowIntegrationTest` |
| 7 · reserva que expira sin completar la información | `ReservationFlowIntegrationTest` |
| 8 · consulta y cancelación propias, sin acceso cruzado | `ReservationIsolationIntegrationTest` |
| 9 · procesamiento idempotente de un mensaje duplicado | `ReservationFlowIntegrationTest` |
| 10 · separación efectiva de datos entre los dos servicios | la estructura de contextos y `CatalogContextStructureTest` |
| 11 · rechazo de accesos no autenticados o no autorizados | `ReservationIsolationIntegrationTest` y `SecurityLimitsTest` (en el servicio de catálogo) |
| 12 · pruebas automatizadas de los comportamientos principales | toda la suite de este servicio |

Además, y no está en la lista del §11 pero es un comportamiento que el enunciado pide sostener:

| Comportamiento | Dónde se prueba |
|---|---|
| un reinicio con operaciones pendientes converge | `ReconciliationAfterRestartIntegrationTest` |

La suite corre **sin la red de la cátedra**: lo que no se puede probar sin la VPN —el ACL
real de lectura sobre `catedra:sync:*`— queda como evidencia local con Redis y un ACL
equivalente, y está escrito como tal en el README del servicio de catálogo.

## El camino completo, con Postman

La suite de JUnit corre **sin** la cátedra: los dobles de prueba responden lo que el
contrato dice. Contra la cátedra real, lo que se necesita es otra cosa: que el camino
entero ande de punta a punta, con los eventos de Kafka de por medio.

Eso es lo que hace la colección de Postman, en `postman/`:

```
postman/
├── collections/clinics-e2e/     los 11 pasos, con sus aserciones
└── environments/local.environment.yaml
```

```bash
./scripts/postman-e2e.sh
```

Sale el resultado paso por paso y el código de salida es el de las aserciones: 0 si
todo anduvo, distinto de 0 si alguna falló. Se puede correr también a mano:

```bash
postman collection run postman/collections/clinics-e2e \
  -e postman/environments/local.environment.yaml
```

O importarla en la app de Postman (File → Import) y darle Run Collection.

### Para la app de Postman

La app importa el formato **v2.1**, no el v3 que viven en el repo. El script
`scripts/postman-export-v21.py` genera las dos copias:

```bash
python3 scripts/postman-export-v21.py
# -> postman/clinics-e2e.postman_collection.json   (la colección)
# -> postman/local.postman_environment.json         (el entorno)
```

En la app, **Import** → *Upload file* → los dos archivos (o arrastralos a la
ventana). Después:

1. Elegí el entorno **Local** en el desplegable de arriba a la derecha.
2. Dale **Run Collection**.

El entorno es obligatorio: sin él las variables como `{{booking_url}}` quedan
sin resolver y todas las peticiones fallan.

Los dos JSON generados son derivados: no se versionan. Si tocás un archivo v3,
volvé a correr el script para tener la app al día.

Qué cubre, en orden:

| # | Paso | Qué comprueba |
|---|---|---|
| 1 | el usuario se registra | el id lo genera la base, y el hash de la contraseña no sale |
| 2 | inicia sesión | el token dice quién es, para qué APIs sirve y no lleva datos sensibles |
| 3 | el catálogo (lo sirve el sync) | el mismo token abre los dos servicios; el catálogo viene paginado y sin profesionales deshabilitados |
| 4 | la disponibilidad | hay turnos, con fecha y horario, ordenados |
| 5 | crea la reserva | devuelve 201, la cátedra da su identificador de proceso y su vigencia |
| 6 | la cátedra pide el teléfono | el proceso queda esperando el teléfono |
| 7 | manda el teléfono | se acepta cuando la cátedra pidió el teléfono (antes responde 409 y no deja rastro, así que reintenta) |
| 8 | espera la confirmación | la cátedra confirma por Kafka y el proceso llega a `CONFIRMED` |
| 9 | lista sus reservas | la lista viene paginada e incluye la reserva propia |
| 10 | cancela la reserva | el proceso queda `CANCELLED` |
| 11 | una reserva de otro usuario | responde 404 y no revela en qué estado está |

Dos cosas que hay que saber antes de correrla:

- **Los pasos 7 y 8 esperan a la cátedra.** El 7 reintenta hasta que llegue el pedido de
  teléfono (que viene por Kafka) y el 8 espera la confirmación. Ninguno de los dos se puede
  disparar desde afuera.
- **`other_process_id` tiene que apuntar a un proceso de otro usuario.** Es lo que permite
  comprobar el aislamiento. En esta máquina vale `1`, que es de otra cuenta.

Para correrla hacen falta los dos servicios levantados: el de reservas en `:8099` y el de
catálogo en `:8098`.

## Requisitos

- JDK 25. En esta máquina: `~/Facultad/android-studio/jbr` (el Java del sistema es 21).
- PostgreSQL 16 (lo levanta `compose.yaml`, pendiente de M0-03).

## Cómo correrlo

```bash
export JAVA_HOME="$HOME/Facultad/android-studio/jbr"
./gradlew bootRun
curl localhost:8082/actuator/health
```

La documentación OpenAPI, cuando se abra la seguridad: `/swagger-ui.html`.

## Configuración

`src/main/resources/application.yml`, con perfiles `dev` y `test`.
**Los secretos no van en el repo**: se externalizan a `~/.config/clinics/secrets/` (M0-02).
Acá vive también el par de claves del JWT de sesión, nunca en el repositorio.

## Convenciones de commits

Los commits siguen [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/):

```
tipo(ámbito): descripción
```

| Tipo | Para qué |
|---|---|
| `feat` | funcionalidad nueva |
| `fix` | corrección de defecto |
| `docs` | documentación |
| `test` | pruebas automatizadas |
| `refactor` | cambio sin alterar comportamiento |
| `chore` | tooling, configuración, dependencias |

**Ámbitos sugeridos en este repo**: booking, api, infra, docs, adrs

Ejemplos:

```
    feat(booking): crea el proceso de reserva antes del hold
    fix(booking): no retrocede un proceso en estado terminal
    feat(api)!: cambia el contrato de disponibilidad
```

Reglas adicionales:

- El tipo va en inglés (lo entienden las herramientas estándar); la descripción en español.
- La línea de asunto tiene máximo 72 caracteres y no termina en punto.
- Si un commit cierra una issue, se indica `Closes #N` en el cuerpo; si solo la menciona, `Refs #N`.
- Un `!` antes de los dos puntos (`feat(api)!:`) marca un cambio incompatible del contrato.
- Commits generados por Git (`Merge`, `Revert`, `squash!`, `fixup!`) se aceptan sin validar.

### Validación automática

El hook `scripts/git-hooks/commit-msg` rechaza los commits que no cumplen el formato.
Está versionado en este repo y se activa en cada clon con:

```bash
git config core.hooksPath scripts/git-hooks
```

Para saltearlo a propósito: `git commit --no-verify` (no se recomienda).
