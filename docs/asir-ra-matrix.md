# Matriz de Módulos y Resultados de Aprendizaje — 2º ASIR

Referencia oficial: `ProyectoIntermodular-ASIR.pdf` y `Plantilla_Proyecto Intermodular_ASIR.docx` (IES Francisco de Quevedo).

- **Requisitos mínimos oficiales:** proyecto de máximo 3 componentes, asignación de 50 horas, **≥ 5 módulos distintos** y **≥ 8 Resultados de Aprendizaje (RA)** justificados en los apartados 4.2 y 4.3 de la memoria.
- **Evaluación oficial:** **50 %** proyecto técnico · **30 %** vídeo de defensa (soltura de los 3 miembros) · **10 %** memoria PDF · **10 %** seguimiento con el tutor.
- **Entregables obligatorios:** memoria PDF + código/procedimientos de instalación + vídeo de defensa.

---

## Mapa propuesto (7 módulos · 10 RAs)

| ID | Módulo ASIR | Parte del proyecto donde se demuestra | Estado de cotejo oficial* |
| :--- | :--- | :--- | :--- |
| **RA-01** | **ISO** (Implantación de SO) | Construcción de ISO propia `SOVR Node OS` sobre Debian 13 (`live-build` + `sovr-install`) y particionado GPT + ESP UEFI. | Pendiente cotejar número RA |
| **RA-02** | **ISO** (Implantación de SO) | Almacenamiento **OpenZFS** con separación `zroot/ROOT/sovr-A\|B` y `zroot/DATA` (`recordsize` 16K BD / 1M media, `autotrim=on`, `zstd`). | Pendiente cotejar número RA |
| **RA-03** | **ASO** (Admin. Sistemas) | Contenedores **Podman rootless** con `systemd` Quadlets, automatización CLI (`sovr-*`) y panel Cockpit SOVR UI. | Pendiente cotejar número RA |
| **RA-04** | **PAR** (Redes Locales) | Segmentación interna entre proxy perimetral, API Java y MySQL sin exponer puertos de BD/API al exterior. | Pendiente cotejar número RA |
| **RA-05** | **SRI** (Servicios de Red) | Proxy inverso **Nginx TLS** con cabeceras seguras y entrega controlada de streaming (`auth_request` / `X-Accel-Redirect` o Jellyfin). | Pendiente cotejar número RA |
| **RA-06** | **SRI** (Servicios de Red) | Túnel **VPN WireGuard** y DNS local para administración segura y conexión de clientes móviles SOVR. | Pendiente cotejar número RA |
| **RA-07** | **GBD / ASGBD** (Bases de Datos) | Diseño relacional normalizado de 5 tablas en MySQL/MariaDB, cuentas con privilegios mínimos y prevención SQLi. | Pendiente cotejar número RA |
| **RA-08** | **ASGBD** (Admin. SGBD) | Copias de seguridad automatizadas de BD (`mysqldump`/snapshots ZFS) con prueba documentada de restauración (`restore`). | Pendiente cotejar número RA |
| **RA-09** | **IAW** (Implantación Apps Web) | Portal cliente Sovereign UI integrado con API REST Java 21 + Maven + Javalin y scheduler de caducidad. | Pendiente cotejar número RA |
| **RA-10** | **SAD + FHW** (Seguridad / HW) | Hardening (`nftables`, Fail2Ban, AppArmor, SSH key-only, Lynis), despliegue en hardware bare metal x86_64 y **rollback A/B con `ZFSBootMenu`**. | Pendiente cotejar número RA |

> \* **Nota académica:** Antes de entregar la memoria final (apartados 4.2 y 4.3), se sustituirá cada `RA-XX` provisional por el código exacto (`RA1`, `RA2`...) de las programaciones oficiales de 2º ASIR del centro.
