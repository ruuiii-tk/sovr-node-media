# Contrato de Base de Datos y API REST — SOVR Node Media

Documento vivo de integración entre **Portal Web + Perímetro (Fran)**, **Backend + BD (Mario)** y **SOVR Node OS (Iván)**.

---

## 1. Modelo relacional (MySQL 8.4 / MariaDB 11 — 5 tablas)

| Tabla | Columnas principales y claves | Función |
| :--- | :--- | :--- |
| `users` | `id` (PK), `username` (UQ), `email` (UQ), `password_hash` (Argon2id/BCrypt), `role` (`USER`\|`ADMIN`), `status` (`ACTIVE`\|`DISABLED`), `created_at` | Cuentas del portal sin telemetría externa. |
| `payments_sim` | `id` (PK), `buyer_user_id` (FK→`users`), `plan_type` (`PASS_30D`\|`PERPETUAL`), `amount_eur`, `sim_ref` (UQ), `status`, `paid_at` | Registro de la pasarela simulada previa a emitir la clave. |
| `prepaid_keys` | `id` (PK), `code_hash` (UQ, SHA-256), `code_prefix` (`SOVR-XXXX`), `plan_type`, `duration_days` (`30` o `NULL`), `status` (`UNUSED`\|`REDEEMED`\|`REVOKED`), `issued_payment_id` (FK→`payments_sim`), `redeemed_by` (FK NULL→`users`), `redeemed_at` | Tarjetas prepago estilo Steam/GAME; canjeo atómico de un solo uso. |
| `entitlements` | `id` (PK), `user_id` (FK→`users`), `source_key_id` (FK→`prepaid_keys`), `plan_type`, `starts_at`, `expires_at` (`NULL` si perpetua), `active` (BOOL) | Vigencia activa del usuario consultada al autorizar streaming. |
| `audit_logs` | `id` (PK), `user_id` (FK NULL), `event_type` (`KEY_ISSUED`, `KEY_REDEEMED`, `EXPIRED`, `DENIED`, `LOGIN_FAIL`), `ip_addr`, `detail`, `created_at` | Trazabilidad de seguridad para auditoría y pruebas ASIR. |

### Claves prepago vs. JWT de sesión
- **Sesión tras login (`JWT` con `com.auth0:java-jwt` o cookie `HttpOnly; Secure; SameSite=Lax`):** acredita quién eres en cada petición HTTP sin almacenar sesiones pesadas en servidor.
- **Clave prepago (`SecureRandom` → `SOVR-XXXX-XXXX-XXXX`):** el usuario ve la clave legible solo al emitirla en `/api/payments/simulate`; en MySQL solo se persiste `SHA-256(code)` (`code_hash`) y los primeros caracteres visibles (`code_prefix`).

---

## 2. Contrato de API REST en Javalin (7 endpoints)

Base URL interna: `http://127.0.0.1:8080` (expuesta únicamente vía Nginx TLS en `https://<host>/api/*`, salvo `/api/internal/authorize` que es solo interno).

| Método y ruta | Llamante | Entrada (JSON / Header) | Respuesta esperada y códigos |
| :--- | :--- | :--- | :--- |
| `POST /api/auth/register` | Web | `{ "username", "email", "password" }` | `201 Created` `{ "userId", "username" }` · `409` si duplicado · `400` si inválido |
| `POST /api/auth/login` | Web | `{ "username", "password" }` | `200 OK` `{ "token", "user": { "id", "username", "role" } }` + cookie opcional · `401` si falla |
| `POST /api/payments/simulate` | Web (auth) | `{ "planType": "PASS_30D" \| "PERPETUAL" }` | `201 Created` `{ "paymentRef", "prepaidKey": "SOVR-XXXX-XXXX-XXXX", "planType" }` |
| `POST /api/keys/redeem` | Web (auth) | `{ "code": "SOVR-XXXX-XXXX-XXXX" }` | Transacción SQL: `200 OK` `{ "planType", "startsAt", "expiresAt" }` · `400`/`409` si inválida/usada |
| `GET /api/keys/me` | Web (auth) | Bearer JWT / Cookie | `200 OK` `{ "active": true\|false, "planType", "expiresAt", "secondsRemaining" }` |
| `GET /api/media/access` | Web (auth) | Bearer JWT / Cookie | `200 OK` lista de ítems CC (*Blender Open Movies*) o token temporal Jellyfin · `403` si sin vigencia |
| `GET /api/internal/authorize` | Nginx `auth_request` | `X-Original-URI` + Cookie/JWT | `200 OK` + cabecera `X-Accel-Redirect: /_protected_media/...` si `active=1 AND (expires_at IS NULL OR expires_at > NOW())` · `403` si expirado/sin sesión |

---

## 3. Scheduler automático de expiración
- `ScheduledExecutorService` en Javalin ejecutándose cada **30–60 s**.
- Busca filas en `entitlements` con `active = 1 AND expires_at IS NOT NULL AND expires_at <= NOW()`.
- Dentro de una transacción: marca `active = 0`, registra `EXPIRED` en `audit_logs` y (si el equipo elige **Opción A: Jellyfin**) deshabilita al instante al usuario vía API de Jellyfin.
