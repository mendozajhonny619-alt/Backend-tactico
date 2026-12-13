# JHONNY ELITE 3.4.1 · SHADOW
Para la edición de nube, sigue [LEEME_NEXUS_CLOUD.md](LEEME_NEXUS_CLOUD.md). Este repositorio es una copia separada, no un ZIP para ACTUALIZAR_WINDOWS.bat.

JHONNY ELITE analiza partidos en directo y registra pronósticos experimentales.
MasterDecisionAI conserva la autoridad final y mantiene las señales oficiales deshabilitadas.

Para los cambios de esta edición, consulta [Actualización 3.4.1](docs/ACTUALIZACION_3_4_1.md).

## Instalar en Windows

1. Instala Python 3.10 o posterior.
2. Extrae el ZIP completo en una carpeta nueva.
3. Ejecuta `INSTALAR_Y_INICIAR_WINDOWS.bat`. Para recuperar tu historial, indica la carpeta original cuando el instalador lo pida. Conserva la instalación anterior como respaldo.
4. Si falta configuración privada, elige DEMO para probar el panel o LIVE para conectar API-Football. Las claves se introducen localmente con entrada oculta. OpenAI es opcional.
5. Abre el panel que se indica en la consola. El puerto predeterminado es 8000 y el servidor solo escucha en este equipo.

La preparación del entorno necesita acceso a los paquetes Python. La
distribución conserva los fondos del panel y usa un catálogo con evidencia
registrada. El instalador importa SQLite mediante su API de respaldo y copia
los artefactos JSON existentes sin modificar el origen. El paquete inicia una
base nueva cuando se elige una instalación desde cero.

| Comando | Acción |
|---|---|
| `INICIAR_WINDOWS.bat` | Arranque habitual. |
| `DETENER_WINDOWS.bat` | Cierre ordenado de la instancia de esta carpeta. |
| `VERIFICAR_SISTEMA.bat` | Comprobación del manifiesto y de las bases existentes. |
| `GENERAR_INFORME.bat` | Genera el diagnóstico integral en `reports`. El panel ofrece el mismo ZIP. |
| `ACTUALIZAR_WINDOWS.bat` | Cargar un futuro ZIP completo después de cerrar la instancia. |

Para actualizar en la misma carpeta, cierra primero JHONNY ELITE con
`DETENER_WINDOWS.bat` y ejecuta `ACTUALIZAR_WINDOWS.bat` con el nuevo ZIP.
El actualizador verifica el software y respalda las bases. Si hay una
interrupción, vuelve a abrir el actualizador para restituir el software anterior.

## Datos y modelos

La configuración privada vive en `.env`. Las bases se guardan en `data`
o en `JE_DATA_DIR`, según la configuración. Al importar a otra carpeta,
las bases de investigación se conservan en `data/research-history` con su
identidad de origen. Los observadores abren cohortes nuevas para la copia.
Los pronósticos nuevos pertenecen a la versión que los congeló. En Resultados
puedes elegir la versión evaluada y el periodo. Los contratos se certifican
cuando llega evidencia final compatible.

Para rastrear un partido específico, ejecuta
`GENERAR_INFORME.bat --fixture 1652895`. Abre `reports/DIAGNOSTICO/INFORME.html`
o usa el ZIP que aparece en la misma carpeta.

Consulta `docs/INFORME_TECNICO.md` para ver los cambios, las pruebas ejecutadas
y el alcance de la validación.

Para elegir el periodo y consultar las evidencias enlazadas, abre [Total Intelligence Diagnostic](docs/DIAGNOSTICO_TOTAL.md).
