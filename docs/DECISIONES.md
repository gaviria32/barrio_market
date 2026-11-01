# Registro de Decisiones de Arquitectura y Negocio - BarrioMarket

Este documento registra todas las decisiones de arquitectura, diseño y reglas de negocio acordadas para el desarrollo del MVP de BarrioMarket.

---

## 1. Onboarding y Multi-tenancy
- **Decisión:** Onboarding conversacional guiado al ejecutar `/start` por primera vez. El bot le pregunta amablemente al usuario: *"¿Cómo se llama su tienda o negocio?"*.
- **Regla de Unicidad:** Cada cuenta de Telegram (`telegram_id`) tiene **UNA sola tienda**. Si el usuario repite `/start`, el sistema detecta que ya existe su tienda y le muestra directamente el menú principal; nunca se crea una segunda tienda ni se duplica el usuario.
- **Alcance de Usuarios en MVP:** Un solo usuario por tienda: el **propietario**. No existe rol de empleado, códigos de invitación ni permisos jerárquicos. La tabla `users` almacena únicamente `telegram_id` y `store_id` (sin columna `role`). Todas las operaciones son ejecutadas por el propietario.

---

## 2. Persistencia de FSM (Máquina de Estados de aiogram)
- **Decisión:** Uso de **Redis** (`redis:7-alpine`) en Docker Compose mediante `RedisStorage` de `aiogram`.
- **Justificación:** Los estados de conversación de los tenderos deben sobrevivir reinicios y despliegues del backend, asegurando alta velocidad y evitando sobrecargar la base de datos relacional con operaciones volátiles de sesión.

---

## 3. Manejo de Inventario y Validación de Stock
- **Decisión:** Si el tendero solicita vender una cantidad mayor al stock disponible, el bot presenta tres opciones claras en botones inline:
  1. *"Agregar las disponibles"*
  2. *"Ajustar inventario"*
  3. *"Cancelar"*
- **Control de Concurrencia:** No se permite inventario negativo en el MVP. Al momento de confirmar la venta, la transacción de base de datos bloquea la fila del producto (`SELECT ... FOR UPDATE`) y revalida el stock actual antes de descontar.
- **Presentaciones:** Cada presentación es un producto individual en el catálogo (por ejemplo: "Arroz Diana 1 kg" y "Arroz Diana 500 g" son dos registros independientes con su propio stock, costo y precio).
- **Aumento de Stock:** El stock aumenta exclusivamente mediante un movimiento de inventario de tipo `entrada` o `ajuste` con motivo obligatorio (el módulo de compras y proveedores queda fuera del MVP).

---

## 4. Registro de Clientes y Fiados (Crédito)
- **Decisión:** Selección ágil mediante menú inline de clientes frecuentes + botón *"Nuevo cliente"*.
- **Alta On-the-fly:** Al crear un cliente nuevo, se solicita el nombre (y contacto opcional) y se prosigue con la venta a crédito de forma inmediata y sin fricción.
- **Abonos:** Un abono no puede superar el saldo pendiente del cliente y se aplica de forma general al saldo total adeudado.

---

## 5. Categorización
- **Gastos:** Menú con 4 categorías predefinidas:
  1. *Transporte*
  2. *Servicios*
  3. *Compras menores*
  4. *Otros*
- **Productos:** Catálogo sugerido con botones de acceso rápido (*Abarrotes, Lácteos, Bebidas, Aseo, Pasabocas*) más la opción de ingresar una categoría personalizada mediante texto.

---

## 6. Transaccionalidad, Dinero y Auditoría
- **Moneda:** Pesos colombianos (COP) almacenados estrictamente como números enteros (`Integer`/`BigInteger`), sin decimales.
- **Zona Horaria:** Almacenamiento en UTC en base de datos; conversión y presentación en `America/Bogota` para el usuario y reportes diarios.
- **Confirmación Segura:** Ningún mensaje de éxito ("Venta registrada", "Abono guardado", etc.) se envía al usuario hasta que la transacción en base de datos haya ejecutado un `COMMIT` exitoso.
- **Anulación de Ventas (Fase 2):** No borra registros físicos; cambia el estado de la venta a `anulada`, genera movimientos de inventario inversos con motivo registrado y queda asentada en `audit_log`. Se requiere confirmación previa del usuario.
- **Auditoría:** Cada movimiento de inventario, venta, gasto, abono o anulación registra el `store_id`, `user_id` y `created_at` (UTC).
- **Mini App:** Solo lectura en el MVP. Se autentica mediante validación criptográfica HMAC-SHA256 del `initData` de Telegram (`Authorization: tma <initData>`) con expiración máxima de 1 hora.


---

## 7. Requisitos y Resiliencia de la Mini App en Telegram
- **Validación Estricta de URL:** Telegram exige que los botones `web_app` y el `MenuButtonWebApp` utilicen exclusivamente URLs públicas bajo protocolo `https://`. Telegram rechaza en tiempo de envío `localhost`, `127.0.0.1`, IPs privadas y cadenas vacías con excepciones `TelegramBadRequest`.
- **Degradación Elegante:** Si `MINIAPP_URL` está vacía, no configurada o apunta a `localhost`/redes privadas, el menú principal del bot se genera automáticamente con los 5 botones transaccionales y omite el botón "📱 Abrir panel visual". Del mismo modo, el botón de menú inferior se configura con comandos estándar en lugar de WebApp.


---

## 8. Módulo de Inventario (Fase 1)
- **Stock Exclusivo por Movimientos:** El stock nunca se altera de forma directa ni arbitraria; siempre se modifica en la misma transacción junto con el registro en `inventory_movements` utilizando bloqueo de fila (`SELECT ... FOR UPDATE`) para evitar condiciones de carrera por concurrencia.
- **Stock Inicial:** La cantidad ingresada al crear un producto se registra de inmediato como un movimiento de tipo `entrada` con el motivo obligatorio `"Inventario inicial"`.
- **Prohibición Estricta de Stock Negativo:** Ningún movimiento (sea ajuste, pérdida o daño) puede dejar el stock por debajo de cero. Si se intenta, la transacción se cancela y se rechaza informando el stock actual disponible.
- **Unicidad de Productos Activos:** En una misma tienda no pueden coexistir dos productos activos con el mismo nombre y la misma presentación (insensible a mayúsculas y tildes). Presentaciones distintas (ej. *"Arroz 1 kg"* y *"Arroz 500 g"*) son tratadas como productos completamente independientes. Si un producto se desactiva, su nombre y presentación quedan liberados para crearse nuevamente.
- **Estados de Inventario:**
  - `Agotado`: `current_stock == 0` (icono 🔴)
  - `Bajo`: `0 < current_stock <= min_stock` (icono 🟡)
  - `Normal`: `current_stock > min_stock` (icono 🟢)
- **Desactivación Lógica:** Los productos nunca se eliminan físicamente para proteger la integridad histórica de ventas pasadas y auditoría. Su campo `is_active` pasa a `False` y quedan excluidos de búsquedas normales, ventas y alertas.
- **Paginación en Bot:** Listas de inventario y resultados de búsqueda limitados a un máximo de 8 productos por página mediante teclados inline con botones de navegación anterior/siguiente.
- **Búsqueda Flexible:** Soporta búsquedas en texto libre y preguntas cotidianas (ej. *"¿cuánto arroz me queda?"*), removiendo palabras interrogativas y comparando términos sin distinguir mayúsculas ni tildes.

---

## 9. Módulo de Ventas (Fase 2)
- **Medios de Pago Admitidos:** En la Fase 2 únicamente se admiten **efectivo** y **transferencia**. El fiado (crédito a clientes) se incorpora en la Fase 3. Los pagos mixtos (combinar efectivo y transferencia en una misma venta) quedan expresamente **fuera del MVP**.
- **Cantidades Enteras:** Las cantidades de venta son estrictamente números enteros mayores a cero. Las cantidades fraccionarias o decimales (ej. 1.5 kg) quedan expresamente **fuera del MVP**.
- **Validación de Stock en Dos Tiempos:**
  1. *Al agregar al carrito:* Si el stock solicitado supera las existencias, se despliegan tres opciones: *"Agregar las disponibles"*, *"Ajustar inventario"* o *"Cancelar"*.
  2. *Al confirmar la venta:* Se revalida el stock dentro de la transacción bloqueando las filas de los productos. Si entre la adición al carrito y la confirmación otro evento agotó el stock, la transacción ejecuta rollback total, no guarda nada, informa qué producto falló y devuelve al tendero al carrito para ajustarlo.
- **Prevención de Interbloqueos (Deadlocks) y Concurrencia:**
  - El bloqueo de filas (`SELECT ... FOR UPDATE`) se realiza ordenando los identificadores de productos de forma ascendente estricta (`ORDER BY product_id ASC`). Esto garantiza que múltiples ventas concurrentes que involucren los mismos productos en distinto orden nunca provoquen un interbloqueo circular en PostgreSQL.
- **Consecutivo Secuencial por Tienda:**
  - Cada tienda mantiene su propia serie de ventas independiente (`#001`, `#002`, ...), respaldada por una restricción de unicidad `(store_id, consecutive_number)`.
  - La asignación del consecutivo se ejecuta bloqueando la fila de la tienda (`SELECT id FROM stores WHERE id = :store_id FOR UPDATE`) durante la transacción de venta, garantizando una numeración estrictamente continua sin huecos ni colisiones.
- **Transacción Atómica de Venta:**
  - En una única transacción indivisible se ejecutan:
    1. Creación de la cabecera `sales`.
    2. Creación de los detalles `sale_items` con congelación inmutable del precio unitario (`unit_price`).
    3. Descuento de existencias en `products`.
    4. Creación de `inventory_movements` de tipo `venta` con cantidad negativa y referencia a la venta.
    5. Creación de `cash_movements` de tipo `entrada` (categoría `venta`, canal `efectivo` o `transferencia`).
    6. Creación del registro en `audit_log`.
  - Ninguna notificación se envía al tendero hasta que la transacción hace `COMMIT` exitoso.
- **Idempotencia contra Doble Clic:**
  - El botón de confirmación inline porta un `action_token` único generado para la sesión del carrito. Tras la primera confirmación, el token se invalida en el FSM y en la llave de idempotencia del servicio, impidiendo cobros o bajas de stock duplicadas.
- **Anulación de Ventas:**
  - Se permite únicamente la anulación total de la venta (no anulaciones parciales en el MVP).
  - Requiere motivo obligatorio no vacío y confirmación previa del tendero.
  - No borra el registro de la venta (`sales.status = 'anulada'`, con `cancelled_at` y `cancelled_reason`).
  - Restaura automáticamente el stock en `products` mediante `inventory_movements` de tipo `anulación`.
  - Registra una salida de caja en `cash_movements` con concepto `"Devolución venta #XXX"` para mantener el balance financiero cuadrado.
  - Se asienta el evento en `audit_log`.
  - La venta anulada se excluye automáticamente de los totales de ventas e ingresos del día, pero permanece visible con tachado y etiqueta `[ANULADA]` en el historial.

---

## 10. Módulo de Fiados, Clientes y Gestión de Deudas (Fase 3)
- **Aislamiento Multi-tienda:** Todos los clientes (`Customer`), deudas (`Receivable`) y abonos (`Payment`) pertenecen estrictamente a un `store_id`. Ningún tendero puede visualizar ni operar clientes o deudas de otra tienda.
- **Identificación y Unicidad de Clientes:**
  - El nombre completo es obligatorio.
  - La cédula de ciudadanía (`document_id`) y el número de teléfono o celular (`phone`) son completamente opcionales en el bot (con botón interactivo "⏩ Omitir").
  - Si se suministra la cédula de ciudadanía, se valida unicidad en la tienda mediante un índice único parcial en PostgreSQL:
    `CREATE UNIQUE INDEX uq_customers_active_store_doc ON customers(store_id, document_id) WHERE is_active = true AND document_id IS NOT NULL;`
  - Búsqueda insensible a mayúsculas y acentos (`normalize_for_search`) sobre el nombre del cliente o documento.
- **Protección Histórica de Clientes:**
  - Los clientes nunca se eliminan físicamente si tienen historial financiero (deudas registradas o abonos asociados). Si se intenta borrar un cliente con historial, el sistema rechaza la operación y ofrece la desactivación lógica (`is_active = False`).
  - Los clientes desactivados no aparecen en la búsqueda de clientes para nuevas ventas a crédito ni en alertas de cobro.
- **Venta Fiada (Medio de pago "Fiado"):**
  - Requiere obligatoriamente un cliente activo (`is_active = True`).
  - Genera un registro en `receivables` con `amount = sale.total`, `status = 'pendiente'`.
  - Descuenta el inventario y genera los movimientos de inventario (`inventory_movements` de tipo `venta`).
  - **No genera ningún movimiento de caja (`cash_movements`) en el momento de la venta fiada**, ya que no ingresó dinero real a la tienda en ese instante.
- **Abonos a Deudas:**
  - Se registran sobre una deuda específica del cliente.
  - El monto del abono debe ser un número entero positivo mayor a cero y no puede superar el saldo pendiente actual (`amount <= receivable.pending_balance`).
  - Medios de pago para abonos: estrictamente `efectivo` o `transferencia`.
  - **Ingreso a Caja:** Cada abono confirmado genera un movimiento de caja `cash_movements` de tipo `entrada` con categoría `abono_deuda` y el canal correspondiente, incrementando el efectivo o saldo bancario de la tienda.
  - Al liquidarse el saldo pendiente (`pending_balance == 0`), la deuda pasa automáticamente a estado `pagada`.
- **Control de Concurrencia en Abonos:**
  - Para evitar que dos abonos simultáneos sobre la misma deuda provoquen sobrepagos o saldos inconsistentes, el servicio bloquea la fila de la deuda mediante `SELECT ... FOR UPDATE` y revalida el saldo dentro de la transacción atómica antes de crear el `Payment`.
- **Anulación de Ventas Fiadas:**
  - Si la venta fiada **no tiene abonos** (`paid_amount == 0`), se permite su anulación con motivo obligatorio:
    * Se repone el stock del producto (`inventory_movements` de tipo `anulación`).
    * La deuda se marca como `anulada` (`receivable.status = 'anulada'`).
    * La venta se marca como `anulada` (`sale.status = 'anulada'`).
    * **No genera salida de caja** (no se devuelve dinero que nunca ingresó).
  - Si la venta fiada **ya tiene al menos un abono registrado**, la anulación de la venta se **rechaza estrictamente** para preservar la integridad contable del dinero ya recaudado. Se informa al tendero que la venta no puede ser anulada.
- **Idempotencia en Abonos:**
  - Cada operación de abono genera una clave de idempotencia única `pay:{store_id}:{action_token}` que previene registros duplicados ante doble toque de botón en Telegram.

---

## 11. Módulo de Gastos e Informes Financieros (Fase 4)
- **Aislamiento Multi-tienda:** Todos los gastos (`Expense`), movimientos de caja (`CashMovement`) e informes pertenecen estrictamente al `store_id` de la tienda activa.
- **Registro y Categorización de Gastos:**
  - Concepto obligatorio (título breve de la salida de dinero).
  - Categorías predefinidas útiles para tiendas de barrio colombianas: `Servicios públicos`, `Arriendo`, `Transporte`, `Compra de elementos`, `Mantenimiento`, `Otros`.
  - Valor entero positivo en pesos colombianos (`amount > 0` COP).
  - Medios de pago admitidos: `efectivo` o `transferencia`.
  - Descripción o notas adicionales completamente opcional (con botón interactivo "⏩ Omitir").
- **Impacto Financiero Atómico en Caja:**
  - Cada gasto confirmado genera de forma atómica e indivisible un movimiento en `cash_movements` (`movement_type = 'salida'`), asociando el concepto, la categoría y el medio de pago correspondiente.
  - Los gastos en efectivo descuentan de la caja física (`caja_efectivo_neta`), mientras que los gastos por transferencia descuentan de las cuentas bancarias (`bancos_transferencia_neta`).
  - Se registra pista de auditoría en `audit_log` y se protege contra reintentos por doble clic mediante `IdempotencyKey`.
- **Informes de Ventas:**
  - Agrupación por periodos temporales basados en la zona horaria `America/Bogota` (`hoy`, `ayer`, `esta_semana`, `este_mes`).
  - Total vendido y cantidad de transacciones.
  - Desglose por medio de pago: `efectivo`, `transferencia` y `fiado`.
  - **Exclusión Estricta de Anuladas:** Las ventas con estado `anulada` son excluidas de los totales e ingresos, pero se informa su cantidad y valor como métrica de auditoría.
- **Informes de Gastos:**
  - Total de gastos del periodo y cantidad de operaciones.
  - Desglose por categoría ordenado de mayor a menor valor, indicando el monto total y el porcentaje de participación sobre el gasto total.
  - Desglose por canal de egreso (efectivo vs transferencia).
- **Cuadre Financiero y Diferenciación de Fiados vs Abonos (Regla Anti-Duplicidad):**
  - **Ventas Totales:** Reflejan todo lo facturado en el periodo (contado + fiado).
  - **Ingresos Reales a Caja:** Solo suman el dinero efectivamente recibido en el periodo: ventas de contado (efectivo y transferencia) más abonos de deudas recaudados.
  - **Ventas Fiadas:** No se contabilizan como dinero en caja en el momento de la venta; se registran como cartera por cobrar otorgada.
  - **Abonos:** Se contabilizan como ingresos reales en la fecha en que se pagan, garantizando que el dinero nunca se duplique ni se anticipe antes de su recaudo.
  - **Flujo de Caja Neto:** `Total Ingresos Reales - Total Gastos Pagados`.
  - **Arqueo Discriminado:**
    * `Caja en efectivo = (Ventas contado efectivo + Abonos efectivo) - Gastos efectivo`.
    * `Bancos / Transferencia = (Ventas contado transferencia + Abonos transferencia) - Gastos transferencia`.

---

## 12. Telegram Mini App y API REST (Fase 5)
- **Alcance Estricto:** Interfaz web visual responsiva para dispositivos móviles (360 a 430 px) ejecutada dentro de Telegram. Es **exclusivamente de solo lectura** (GET-only). No posee base de datos propia: consume la API REST del backend (`/api/miniapp/*`) reutilizando directamente la lógica contable y de servicios ya construida (`services/`).
- **Autenticación y Seguridad Criptográfica:**
  - Header requerido: `Authorization: tma <initData>`.
  - Validación de firma mediante `HMAC-SHA256` utilizando la clave secreta derivada de `BOT_TOKEN` con el algoritmo oficial de Telegram WebApps.
  - Expiración de seguridad: los tokens con más de 1 hora de antigüedad (`auth_date`) son rechazados automáticamente con HTTP 401.
  - Comparación en tiempo constante (`hmac.compare_digest`) para prevenir ataques de temporización (timing attacks).
  - El `store_id` se extrae **siempre** a través del usuario autenticado en base de datos (`telegram_id`). El cliente frontend nunca envía ni manipula el `store_id`.
  - Modo Mock en desarrollo: solo habilitado si `ENVIRONMENT=development` para pruebas locales o en entornos sin acceso a Telegram (`mock:tg_id=...`). En producción se rechaza cualquier intento de simulación.
- **Reglas Financieras Inmutables en la Interfaz Visual:**
  - Las cifras del panel visual coinciden al centavo con los informes y arqueos diarios del bot.
  - Las ventas anuladas no suman en ningún total de venta ni ingreso.
  - *"Ventas"* incluye las ventas fiadas. *"Dinero recibido"* incluye abonos a deudas y excluye fiados.
  - *"Fiados pendientes"* refleja el **saldo actual total de cartera**: nunca se acumula ni suma por rangos de fechas o periodos (ya que es una foto de balance en el tiempo).
  - Todos los montos se formatean en COP sin decimales con separador de miles (`$ 39.000`).
- **Arquitectura de Navegación y UI (Mockups):**
  - Barra inferior con 5 pestañas: **Inicio**, **Inventario**, **Ventas**, **Fiados**, **Más** (con acceso a Reportes y Gastos/Caja).
  - Integración con el botón nativo `BackButton` de Telegram WebApp (`window.Telegram.WebApp.BackButton`) para retornar de las vistas de detalle sin agregar barras de navegación redundantes.
  - La cabecera nativa de Telegram (con la X de cierre y título) no se dibuja en la Mini App.
  - La pantalla *"Consulta de cierre de caja"* queda aplazada para una segunda etapa posterior al MVP.
  - No se implementa la opción de *"Pago mixto"* por encontrarse expresamente fuera del alcance del MVP.



