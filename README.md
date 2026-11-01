# BarrioMarket - Asistente para Tiendas de Barrio

MVP de **BarrioMarket**, un asistente integral para tiendas de barrio colombianas que permite administrar ventas, inventario, fiados y gastos a través de un Bot de Telegram y una Telegram Mini App sobre un backend transaccional unificado.

---

## 🏗️ Arquitectura y Tecnologías
- **Backend:** Python 3.12+ con **FastAPI**.
- **Bot:** **aiogram 3.x** (soporte dual: Long Polling para desarrollo, Webhook seguro para producción).
- **Base de Datos:** **PostgreSQL 16** con **SQLAlchemy 2.x** (AsyncIO) y migraciones con **Alembic**.
- **Caché y FSM:** **Redis 7** (persistencia de estados conversacionales de aiogram).
- **Mini App (Fase 5):** React + Vite + TypeScript (solo lectura) con validación estricta de `initData` por HMAC-SHA256.
- **Moneda y Fechas:** Pesos colombianos (COP) en enteros sin decimales; base de datos en UTC y presentación en `America/Bogota`.

---

## 📁 Estructura del Proyecto

```text
barrio_market/
├── docker-compose.yml              # PostgreSQL, Redis y Backend
├── Dockerfile                      # Imagen del backend
├── .env.example                    # Plantilla de variables de entorno
├── .env                            # Variables de entorno locales
├── run_polling.py                  # Punto de entrada para bot en modo polling (desarrollo)
├── pytest.ini                      # Configuración de pruebas
├── docs/
│   └── DECISIONES.md               # Registro formal de decisiones técnicas y de negocio
├── backend/
│   ├── alembic.ini                 # Configuración de migraciones
│   ├── requirements.txt            # Dependencias del backend y pruebas
│   ├── migrations/                 # Scripts de Alembic
│   │   ├── env.py
│   │   └── versions/
│   │       ├── 001_initial_schema.py
│   │       ├── 002_product_unique_active_index.py
│   │       ├── 003_sales_consecutive.py
│   │       ├── 004_credit_management.py
│   │       └── 005_expenses_and_reports.py
│   └── app/
│       ├── main.py                 # FastAPI app, endpoints /health y /telegram/webhook
│       ├── config.py               # Ajustes centralizados con pydantic-settings
│       ├── database.py             # Motor AsyncSession y Base declarativa
│       ├── models/                 # Modelos SQLAlchemy (stores, users, products, sales, customers, expenses, cash, etc.)
│       ├── services/               # Lógica de negocio (store, product, sales, customer, credit, expense, report, audit)
│       └── bot/                    # Lógica del bot (aiogram 3.x)
│           ├── bot_instance.py     # Inicializador de Bot, Dispatcher y RedisStorage
│           ├── middlewares/        # Inyección de DB y autenticación de usuario
│           ├── states/             # Estados FSM (onboarding, inventory, sales, credit, expenses)
│           ├── keyboards/          # Teclados inline (menu, inventory, sales, credit, expenses, reports)
│           └── handlers/           # Manejadores de /start, /inventario, /venta, /ventas, /fiados, /clientes, /gastos, /informes
└── tests/                          # Suite automatizada con pytest (70 pruebas en PostgreSQL barrio_test)
    ├── conftest.py                 # Fixtures asíncronas con pool NullPool para PostgreSQL
    ├── test_health.py              # Pruebas de endpoint /health y webhook secret
    ├── test_models.py              # Integridad de datos y restricciones CHECK
    ├── test_onboarding.py          # Regla estricta de 1 tienda por cuenta de Telegram
    ├── test_menu_keyboard.py       # Resiliencia y degradación elegante de MINIAPP_URL
    ├── test_inventory.py           # Pruebas de reglas de inventario y concurrencia real
    ├── test_bot_inventory_flow.py  # Flujo conversacional de inventario y navegación
    ├── test_sales.py               # 12 escenarios de ventas, atomicidad, stock y anulaciones
    ├── test_bot_sales_flow.py      # Flujo conversacional completo de venta y consulta de historial
    ├── test_credit.py              # 12 escenarios de clientes, fiados, abonos atómicos, concurrencia y anulaciones
    ├── test_bot_credit_flow.py     # Flujo conversacional completo de clientes, fiado en carrito y abonos
    ├── test_expenses.py            # Registro de gastos, categorías, salidas de caja, idempotencia y aislamiento
    ├── test_reports.py             # Informes de ventas (excluyendo anuladas), gastos y resumen financiero
    ├── test_bot_expenses_and_reports_flow.py # Flujos conversacionales guiados de gastos e informes
    └── test_utils.py               # Utilidades de moneda COP y normalización de texto
```

---

## 🚀 Puesta en Marcha

### Opción 1: Con Docker Compose (Recomendado para entornos con Docker)

## 🐳 Docker: instalación y verificación

En desarrollo local, Docker solo ejecuta **PostgreSQL** y **Redis**. El bot y el backend se ejecutan desde el computador, dentro del entorno virtual de Python.

### Paso 1: Comprobar la virtualización

Abrir el Administrador de tareas (`Ctrl + Shift + Esc`) → **Rendimiento** → **CPU** y revisar que diga **Virtualización: Habilitada**. Si aparece deshabilitada, se activa en la BIOS (Intel VT-x, AMD-V o SVM, según el equipo).

### Paso 2: Instalar Docker Desktop

1. Descargar Docker Desktop para Windows desde docker.com.
2. Dejar marcada la opción de usar **WSL 2** durante la instalación.
3. Reiniciar el equipo cuando lo pida.
4. Abrir Docker Desktop, aceptar los términos y esperar a que el motor indique que está funcionando.
5. Si solicita actualizar WSL, ejecutar en PowerShell como administrador: `wsl --update`.

### Paso 3: Verificar la instalación

```bash
docker --version
docker run hello-world
```

Si `hello-world` muestra un mensaje de que la instalación funciona, Docker está listo. Si aparece un error de conexión con el motor, Docker Desktop aún no terminó de arrancar: esperar y reintentar.

### Paso 4: Configurar el `.env` para Docker

En las URLs de conexión se usa `localhost` (no `postgres` ni `redis`, que solo existen dentro de la red interna de Docker):

```dotenv
DATABASE_URL=postgresql+asyncpg://barrio_user:TU_CLAVE@localhost:5432/barrio_db
SYNC_DATABASE_URL=postgresql://barrio_user:TU_CLAVE@localhost:5432/barrio_db
REDIS_URL=redis://localhost:6379/0
```

El usuario, la clave y el nombre de la base de datos deben ser **idénticos** a `POSTGRES_USER`, `POSTGRES_PASSWORD` y `POSTGRES_DB` de `docker-compose.yml`. Además, el compose debe publicar los puertos `5432:5432` y `6379:6379` para que el equipo pueda conectarse.

### Paso 5: Levantar PostgreSQL y Redis

```bash
docker compose up -d postgres redis
docker compose ps
```

Resultado esperado: los dos contenedores en estado `Up ... (healthy)` y con los puertos publicados:

```text
barrio_market_postgres   Up (healthy)   0.0.0.0:5432->5432/tcp
barrio_market_redis      Up (healthy)   0.0.0.0:6379->6379/tcp
```

No se levanta el servicio `backend` de Docker en desarrollo local. La primera ejecución descarga las imágenes, por lo que puede tardar un poco.

### Paso 6: Crear las tablas y verificarlas

Con el entorno virtual activado:

```bash
cd backend
alembic upgrade head
cd ..
```

Comprobar que las tablas existen en la base de datos del contenedor:

```bash
docker compose exec postgres psql -U barrio_user -d barrio_db -c "\dt"
```

Debe listar tablas como `stores`, `users`, `products` y `sales`.

### Paso 7: Iniciar el bot y comprobar la base de datos

```bash
python run_polling.py
```

### Opción 2: Ejecución Local en Desarrollo

1. **Crear entorno virtual e instalar dependencias:**
```bash
python -m venv .venv
# En Windows:
.\.venv\Scripts\activate
# En Linux/macOS:
source .venv/bin/activate

pip install -r backend/requirements.txt
```

2. **Configurar `.env`:**
Configura tu `BOT_TOKEN` obtenido de [@BotFather](https://t.me/BotFather) y las URLs de conexión a PostgreSQL y Redis.

3. **Ejecutar migraciones de base de datos:**
```bash
cd backend
alembic upgrade head
cd ..
```

4. **Iniciar el Backend FastAPI:**
```bash
uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```

5. **Iniciar el Bot en modo Polling (en una terminal separada):**
```bash
python run_polling.py
```

---

## 🧪 Ejecución de Pruebas Automatizadas (PostgreSQL barrio_test)

Las pruebas corren contra una base de datos aislada en **PostgreSQL (`barrio_test`)**:

### 1. Preparar la base de datos de pruebas en Docker:
Asegúrate de que el contenedor de PostgreSQL esté activo:
```bash
docker compose up -d postgres
```

Para crear la base de datos `barrio_test`, puedes ejecutar el script automatizado:
```bash
python scripts/setup_test_db.py
```
O directamente desde la consola de PostgreSQL en Docker:
```bash
docker compose exec postgres psql -U barrio_user -d barrio_db -c "CREATE DATABASE barrio_test OWNER barrio_user;"
```

*(Nota: los nuevos contenedores creados con `docker compose up -d` la inicializan automáticamente gracias al script montado en `docker-entrypoint-initdb.d/init-test-db.sh`)*.

### 2. Ejecutar la suite de pruebas:
```bash
pytest -v
```
*(Si PostgreSQL no estuviese disponible temporalmente, el runner cuenta con un mecanismo de fallback a SQLite en memoria para no bloquear verificaciones unitarias locales).*

---

## 🤖 Comandos Disponibles en el Bot de Telegram
- `/start` - Inicia el bot, ejecuta el onboarding (si es usuario nuevo) o despliega el menú principal.
- `/menu` - Despliega el menú principal de BarrioMarket con accesos a ventas, inventario, fiados, gastos y reportes.
- `/inventario` - Acceso directo a la gestión de catálogo, búsqueda de productos, movimientos de existencias y alertas de stock bajo.
- `/venta` - Inicia el flujo conversacional de registro de venta con carrito interactivo.
- `/ventas` - Consulta el historial de ventas del día actual con totales discriminados por medio de pago (efectivo, transferencia y fiado) y detalle de cada comprobante.
- `/fiados` - Panel de cartera y cuentas por cobrar, resumen de deudas pendientes, total recaudado y registro de abonos.
- `/clientes` - Administración de clientes: listado, búsqueda inteligente, registro con cédula y teléfono opcionales, consulta de saldo individual y estado de crédito.
- `/gastos` - Módulo de gastos: registro con concepto, categoría, medio de pago y notas opcionales, con consulta de gastos recientes.
- `/informes` - Informes y reportes: resumen financiero y arqueo de caja, informe de ventas por medio de pago (excluyendo anuladas) e informe de gastos por categoría.

