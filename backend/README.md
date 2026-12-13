# Backend y Base de Datos — Mario

Módulo encargado de la lógica de negocio, emisión/canjeo atómico de claves prepago, scheduler de expiración y persistencia relacional.

## Stack acordado
- **Lenguaje / Runtime:** OpenJDK 21 LTS
- **Build:** Apache Maven 3.9+
- **Framework HTTP:** Javalin (JAR autocontenido / contenedor Podman rootless)
- **Autenticación de sesión:** JWT (`com.auth0:java-jwt`) o cookie `HttpOnly; Secure; SameSite=Lax` + hash de contraseñas Argon2id / BCrypt
- **Claves prepago:** `SecureRandom` (`SOVR-XXXX-XXXX-XXXX`), almacenadas con hash SHA-256 en BD
- **Base de datos:** MySQL 8.4 / MariaDB 11 (`JDBC + HikariCP` o Hibernate)

## Estructura prevista
- `sql/schema.sql` — Definición de las 5 tablas (`users`, `payments_sim`, `prepaid_keys`, `entitlements`, `audit_logs`)
- `sql/seed-demo.sql` — Datos de prueba reproducibles para la demo
- `api/` — Proyecto Maven + Javalin implementando los 7 endpoints de [`../docs/api-contract.md`](../docs/api-contract.md)
- `Containerfile` — Imagen reproducible para despliegue rootless en Podman
