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
├── frontend/                       # Telegram Mini App (React + Vite + TypeScript)
│   ├── src/
│   │   ├── components/             # Layout con barra de 5 pestañas y componentes UI
│   │   ├── lib/                    # SDK Telegram WebApp, cliente API REST y formatters
│   │   └── screens/                # Inicio, Inventario, Ventas, Fiados, Reportes, Gastos/Caja
│   └── package.json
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
│       ├── main.py                 # FastAPI app, endpoints /health, /telegram/webhook y /api/miniapp
│       ├── auth_tma.py             # Autenticación criptográfica HMAC-SHA256 de initData
│       ├── config.py               # Ajustes centralizados con pydantic-settings
│       ├── database.py             # Motor AsyncSession y Base declarativa
│       ├── models/                 # Modelos SQLAlchemy (stores, users, products, sales, customers, expenses, cash, etc.)
│       ├── routers/                # Router REST de la Mini App (/api/miniapp/*)
│       ├── services/               # Lógica de negocio (store, product, sales, customer, credit, expense, report, audit)
│       └── bot/                    # Lógica del bot (aiogram 3.x)
│           ├── bot_instance.py     # Inicializador de Bot, Dispatcher y RedisStorage
│           ├── middlewares/        # Inyección de DB y autenticación de usuario
│           ├── states/             # Estados FSM (onboarding, inventory, sales, credit, expenses)
│           ├── keyboards/          # Teclados inline (menu, inventory, sales, credit, expenses, reports)
│           └── handlers/           # Manejadores de /start, /inventario, /venta, /ventas, /fiados, /clientes, /gastos, /informes
└── tests/                          # Suite automatizada con pytest (75 pruebas en PostgreSQL barrio_test)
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
    ├── test_miniapp_api.py         # 5 pruebas de autenticación HMAC-SHA256 y endpoints REST de la Mini App
    └── test_utils.py               # Utilidades de moneda COP y normalización de texto
```

---

## 🚀 Puesta en Marcha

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

## ☁️ Requisitos previos de la Mini App

Además de Docker (ver sección anterior), la Mini App necesita lo siguiente.

### Node.js

1. Descargar la versión **LTS** desde nodejs.org e instalarla.
2. Reabrir PowerShell y comprobar:
```powershell
node --version
npm --version
```

### Cloudflared (túnel HTTPS)

Telegram solo abre Mini Apps con direcciones **HTTPS públicas**, no con `localhost`. Cloudflare Tunnel crea una dirección HTTPS temporal que apunta al computador, sin cuenta y sin costo.

1. Instalar:
```powershell
winget install Cloudflare.cloudflared
```
2. **Cerrar y volver a abrir PowerShell** (si no, no reconoce el comando) y comprobar:
```powershell
cloudflared --version
```

> La dirección del túnel rápido **cambia cada vez que se inicia** y solo funciona mientras el túnel está en ejecución y el computador encendido. No tiene garantía de disponibilidad: es solo para desarrollo y demostraciones.

### Configuración inicial (una sola vez)

1. Crear el entorno virtual e instalar dependencias del backend:
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r backend\requirements.txt
```
2. Instalar dependencias del frontend:
```powershell
cd frontend
npm install
cd ..
```
3. Copiar `.env.example` a `.env` y completar `BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` y las URLs de PostgreSQL y Redis con `localhost` (ver sección de Docker). `MINIAPP_URL` se puede dejar vacío: el script de la Opción A lo completa solo; en la Opción B se completa a mano.
4. Verificar que `frontend/vite.config.ts` incluye el dominio del túnel y el proxy hacia el backend:
```ts
server: {
  port: 5173,
  allowedHosts: ['.trycloudflare.com'],
  proxy: {
    '/api': { target: 'http://localhost:8000', changeOrigin: true },
  },
},
```
Sin `allowedHosts`, Vite responde "Blocked request. This host is not allowed".

---

## 🚀 Puesta en marcha en desarrollo

Hay dos formas de iniciar el proyecto completo: con el script `dev.ps1` (un solo comando) o de forma manual (cuatro terminales). Ambas dejan en ejecución los mismos cuatro servicios:

| Servicio | Función | Puerto |
|---|---|---|
| Backend (FastAPI) | API de la Mini App | 8000 |
| Frontend (Vite) | Interfaz de la Mini App | 5173 |
| Túnel (Cloudflare) | Dirección HTTPS pública hacia el frontend | — |
| Bot (aiogram) | Bot de Telegram en modo polling | — |

PostgreSQL y Redis corren aparte en Docker. **Docker Desktop debe estar abierto** antes de empezar.

### Opción A: con el script `dev.ps1` (recomendada)

Desde la carpeta del proyecto:

```powershell
.\dev.ps1
```

El script:

1. Comprueba que Docker esté activo y levanta PostgreSQL y Redis.
2. Aplica las migraciones pendientes (`alembic upgrade head`).
3. Inicia el backend y el frontend en segundo plano.
4. Crea el túnel HTTPS y **escribe la dirección obtenida en `MINIAPP_URL` del `.env`**.
5. Inicia el bot en esa misma terminal.

Cuando aparece **"Todo listo. Mini App: https://..."**, ir a Telegram, escribir `/menu` y abrir el panel con el botón **"Abrir panel visual"**.

Para apagar todo: **`Ctrl + C`** en esa terminal. Detiene el bot, el backend, el frontend y el túnel. PostgreSQL y Redis siguen activos; para apagarlos: `docker compose stop`.

Notas:

- Los registros del backend, el frontend y el túnel se guardan en la carpeta `logs/` (por ejemplo `logs\backend.err.log`). Revisarlos si el panel muestra errores.
- Si PowerShell bloquea la ejecución del script:
```powershell
powershell -ExecutionPolicy Bypass -File .\dev.ps1
```
- Si la ventana se cierra a la fuerza (sin `Ctrl + C`) pueden quedar procesos vivos y la próxima vez aparecerá "puerto ocupado". Para limpiarlos:
```powershell
foreach ($port in 8000,5173) { Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force } }
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force
```
- El script no ejecuta `npm install`: se hace una sola vez en la configuración inicial.

### Opción B: manual (cuatro terminales)

Abrir Docker Desktop y, en la primera terminal, desde la raíz del proyecto:

```powershell
docker compose up -d postgres redis
docker compose ps
```

Ambos servicios deben aparecer como `Up (healthy)`. Luego aplicar migraciones:

```powershell
.\.venv\Scripts\activate
cd backend
alembic upgrade head
cd ..
```

Iniciar cada servicio **en su propia terminal** (activar el entorno virtual en las de Python), en este orden:

**Terminal 1: Backend**
```powershell
.\.venv\Scripts\activate
uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```
Comprobar: `curl http://localhost:8000/health` debe responder `200`.

**Terminal 2: Frontend**
```powershell
cd frontend
npm run dev
```
Debe mostrar `Local: http://localhost:5173/`.

**Terminal 3: Túnel**
```powershell
cloudflared tunnel --url http://localhost:5173
```
Copiar la dirección `https://algo-aleatorio.trycloudflare.com` que aparece dentro del recuadro. No cerrar esta terminal.

**Configurar la dirección en el `.env`** (sin barra final ni espacios):
```dotenv
MINIAPP_URL=https://algo-aleatorio.trycloudflare.com
```

**Terminal 4: Bot** (se inicia después de actualizar el `.env`, porque lee `MINIAPP_URL` al arrancar)
```powershell
.\.venv\Scripts\activate
python run_polling.py
```

En Telegram, escribir `/menu` y abrir el panel con **"Abrir panel visual"**. Para apagar, `Ctrl + C` en cada terminal y `docker compose stop` si se desea detener la base de datos.

> Cada vez que se reinicia el túnel, la dirección cambia: hay que actualizar `MINIAPP_URL`, reiniciar el bot y volver a escribir `/menu` (los menús anteriores conservan la dirección vieja).

### Verificar que todo funciona

| Comprobación | Resultado esperado |
|---|---|
| `docker compose ps` | PostgreSQL y Redis en `Up (healthy)` |
| `curl http://localhost:8000/health` | Respuesta `200` |
| Abrir `http://localhost:5173` en el navegador | Carga la página de la Mini App |
| Abrir la dirección del túnel en el navegador | Muestra el aviso de abrir el panel desde Telegram |
| `/menu` en Telegram | Aparece el botón "Abrir panel visual" |
| Abrir el panel desde el botón | Carga el inicio con los datos de la tienda |
| Registrar una venta en el bot y recargar el panel | La venta aparece y las cifras coinciden con el resumen del bot |

### Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `Blocked request. This host ... is not allowed` | El dominio del túnel no está en `allowedHosts` | Agregar `.trycloudflare.com` en `frontend/vite.config.ts` y reiniciar el frontend |
| `ECONNREFUSED` en la terminal de Vite | El backend no está corriendo | Iniciar el backend (puerto 8000) |
| `rechazó la conexión` al abrir la dirección del túnel | El túnel se cerró y su dirección dejó de existir | Crear un túnel nuevo, actualizar `MINIAPP_URL`, reiniciar el bot y escribir `/menu` |
| El botón "Abrir panel visual" no aparece | `MINIAPP_URL` vacía, con `localhost` o no se reinició el bot | Configurar una dirección `https://` pública, reiniciar el bot y escribir `/menu` |
| `Web App URL ... is invalid` | La dirección del botón no es HTTPS pública | Usar la dirección del túnel; nunca `localhost` |
| El panel responde 401 | `BOT_TOKEN` del backend distinto al del bot que abre la Mini App, o reloj del equipo desfasado | Verificar el token en el `.env` y sincronizar la hora de Windows |
| `cloudflared` no se reconoce como comando | PowerShell abierto antes de instalarlo | Cerrar y volver a abrir PowerShell |
| `.\dev.ps1` no se puede ejecutar | Política de ejecución de scripts | `powershell -ExecutionPolicy Bypass -File .\dev.ps1` |
| `No se encontró cloudflared` (al usar el script) | No está instalado o no está en el PATH | `winget install Cloudflare.cloudflared` y reabrir PowerShell |
| Puerto 8000 o 5173 ocupado | Quedaron procesos de una ejecución anterior | Ejecutar los comandos de limpieza de la Opción A |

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

