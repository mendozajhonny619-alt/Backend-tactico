# JHONNY ELITE — NEXUS EXECUTIVE · 3.4.1-FINAL-SHADOW

Base: los 195 archivos autenticados por el manifiesto del ZIP de la instalación 3.4.0, cotejados con el diagnóstico. Se distribuye un ZIP completo, no un parche. No se empaquetan .env, bases, sidecars, backups, ejecutables ajenos ni dependencias instaladas. Se mantienen las ventanas de verificación, el tope de 6 entradas activas, NEXUS EXECUTIVE y sus 11 fondos. SQLite, credenciales e historial se conservan en la instalación del usuario.

## Cambios

- **Reentrada:** GOLES requiere sus ventanas verificadas de 5 y 10 min íntegramente posteriores a la recepción del objetivo anterior; CÓRNERS requiere la de 10 min y, si admite por aceleración, también el intervalo previo usado por el comparador. El bloqueo es transaccional y no impide que se analicen otros partidos. Caso guía: en Mushuc Runa–Deportivo Cuenca, la captura 3396 justificó el objetivo de la entrada anterior y no se debe reutilizar para abrir otra. El sistema puede optar por no reentrar aunque vuelva a subir el contador.
- **Seguimiento:** la meta alcanzada o rota sigue siendo provisional. Una observación nueva y fresca puede reafirmarla a partir de 120 segundos desde la primera recepción confirmable; la UI distingue esa comprobación de un cierre certificado. No se programa una llamada adicional por cada entrada; si el proveedor tarda, la reafirmación tarda. Una corrección del marcador vuelve a revisión. FT exitoso y líneas aún no cumplidas no se cierran por un temporizador. Cuando se observa fase terminal en adquisición, se puede adelantar el primer chequeo tras 120 s, dentro de la cola existente y su presupuesto; si no hay recepción terminal, rige la cola normal.
- **RecoveryAI:** la firma se verifica como escritor, sobre estado + evidencia. Los córners requieren una hora de verificación de córners posterior al sello, no solamente la del marcador. El informe no modifica resultados ni promueve cohortes. Un conjunto etiquetado no es evidencia de mejores pronósticos ni equivale a partidos independientes.
- **GOLES:** distribuye la probabilidad de referencia de 5/10/15 min entre local primero, visitante primero y sin gol. Solo apunta a un equipo cuando la participación esperada llega a 60% **condicional a que haya gol** y la dirección coincide en tiros a puerta y al área de una ventana verificada. 60% es una regla exploratoria, no calibración. No mezcla el descanso con el mismo tiempo ni fuerza equipo con evidencia insuficiente. La cronología reconciliada permite etiquetar el primer equipo por horizonte; empate temporal con equipo ambiguo se deja sin etiqueta. El panel muestra el desglose de 10 min en GOLES. El contrato admitido principal sigue siendo al final: los horizontes cortos no son todavía entradas autónomas ni tienen liquidación independiente en vivo.
- **FT:** muestra escenarios de +0, +3 y +6 minutos como sensibilidad, no como estimación del árbitro. Separa estabilidad exacta de tolerar hasta otro gol (UNDER secundario). Con un 3–1, UNDER 3.5 ya es imposible; estabilidad equivale a UNDER 4.5 y tolerar un gol a UNDER 5.5. No sustituye una línea por otra después de congelarla. No se impone un minuto ideal ni se cambia automáticamente la política de admisión.
- **CÓRNERS:** compara la probabilidad de referencia con una distribución alternativa no ajustada para la misma línea. No se cambia la regla principal ni se incorpora un modelo histórico aún no validado.
- **OpenAI:** se mantiene opcional, y Master conserva la decisión, las comprobaciones de evidencia y la regla local cuando no hay revisión vigente. No se reutiliza una respuesta antigua como evidencia del partido actual. No se añadió un entrenador automático ni se cambió el consumo de llamadas.
- **SQLite:** la compresión reversible y deduplicación por SHA-256 de nuevas respuestas de cuotas ya estaban en 3.4.0 y se conservan. La nueva herramienta aplica ese mismo formato al histórico crudo de cuotas solo en una copia y la compacta. No purga historia ni cambia el ritmo de crecimiento de otros datos del motor.

## Instalar en Windows

1. Cierra JHONNY ELITE con `DETENER_WINDOWS.bat`. Guarda un respaldo local de la instalación y de la configuración, fuera del ZIP compartido.
2. Para probar sin reemplazar la instalación, extrae el ZIP en una carpeta nueva y ejecuta `INSTALAR_Y_INICIAR_WINDOWS.bat`; prueba primero en DEMO. Puedes indicar la carpeta previa para importar el historial cuando el instalador lo solicite.
3. Si eliges actualizar en la misma carpeta, usa `ACTUALIZAR_WINDOWS.bat` del sistema anterior y selecciona el ZIP **sin extraer**. El actualizador existente verifica el paquete y respalda las bases antes de cambiar el software. No sobrescribas tu carpeta arrastrando archivos a mano.
4. Abre Resultados y revisa que puedes seleccionar la versión anterior. Mantén las señales oficiales en SHADOW y no compartas tu archivo .env. Si las claves de un .env compartido eran reales, rótalas.

**Compactación opcional:** con NEXUS detenido y un respaldo guardado, desde esta carpeta:

```bat
py -3 tools\compact_live_copy.py "data\next_live.sqlite" "data\next_live_compacta.sqlite"
```

Usa rutas reales si `JE_DATA_DIR` apunta a otra carpeta. Requiere espacio libre para dos copias temporales y un disco que admita enlaces duros (p. ej. NTFS local). No reemplaza la base activa. Antes de utilizar la copia, comprueba identidad, respaldos y compatibilidad con los observadores. El ahorro de una base real depende de los registros que todavía estén sin comprimir. No se hizo mantenimiento automático.

## Alcance de la verificación

Regresiones de código y datos simulados, sin contraseñas, tráfico LIVE ni apuestas. El ZIP recibido no incluía next_live.sqlite. No se midió ganancia predictiva ni ahorro de espacio en la base real, y no se prueba una instalación real en el equipo Windows del usuario. La primera etapa de trabajo entrega cambios operativos comprobables y conserva toda hipótesis nueva en SHADOW.

- 487 pruebas seleccionadas de unittest en copia de prueba, sin red: 481 regresiones de la base (una prueba antigua del selector de fondos se actualizó al panel actual) y 6 nuevas de 3.4.1. No se ejecutó la suite adicional que requiere pytest en este entorno.
- DEMO aislado: arranque con motor activo; interfaz y endpoints de estado, salud, dashboard y ledger respondieron HTTP 200. Señales oficiales deshabilitadas. Sintaxis de panel validada con Node.
- Reproducción sobre evidencias exportadas: captura 3396 denegada en la reentrada histórica V3:83 → V3:85; el reporte RecoveryAI reconoció 49 cierres (35 favorables, 14 desfavorables, sobre 23 partidos únicos). Permanecen 53 sellados sin prueba de cierre y 207 grupos con evidencia parcial. No se modificó el informe original ni se entrenó con las etiquetas.
- La herramienta de compactación preservó los ID y la carga exacta de tres respuestas sintéticas duplicadas usando un solo bloque comprimido, con el archivo de origen intacto. No representa una estimación para la base LIVE.
