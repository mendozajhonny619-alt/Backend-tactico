# Total Intelligence Diagnostic 1.0

El generador amplía el diagnóstico de JHONNY ELITE 3.4.0. El identificador de motor sigue siendo 3.4.0-FINAL-SHADOW para respetar la procedencia de los contratos.

## Cómo generar el diagnóstico

En el panel selecciona **Hoy**, **Ayer**, **Últimos 3 días**, **Últimos 7 días**, **Últimos 30 días** o **Histórico** junto a **Generar informe**. El panel muestra la etapa y ofrece la descarga cuando acaba. En Windows también puedes ejecutar GENERAR_INFORME.bat. El ZIP se guarda en reports/DIAGNOSTICO_CORE_R5_ACTUAL.zip.

Ejemplos de línea de comandos en la carpeta de JHONNY ELITE.

    GENERAR_INFORME.bat --periodo 7d --offline
    GENERAR_INFORME.bat --periodo historico --version-analizada todas --fixture 1652895

**Histórico** es el valor predeterminado. El periodo usa la fecha de entrada en America/La_Paz. El informe muestra los límites UTC. El cierre se lee en el momento de la captura y puede ser posterior al periodo de entrada. Las versiones ausentes permanecen indeterminadas. Los gastos de tablas sin campo de versión se atribuyen al periodo operativo, no a una versión específica.

## Cómo leer el ZIP

Empieza por DIAGNOSTICO/INDICE.md. La matriz de arquitectura enlaza los archivos, funciones y trazas. En EVIDENCIA/indice_expedientes.jsonl se puede localizar un contrato y leer su fila correspondiente en expedientes_contratos.jsonl. Esas filas contienen la línea temporal, salidas del modelo, procedencia, autoridad, revisión y certificación cuando constan.

Enlace exacto exige ID del análisis, partido, reloj, captura, versión y estado compatible. Un análisis histórico compatible es una referencia para investigar. La incertidumbre se conserva como tal. La cuota observada se contrasta con su registro de mercado, periodo, instante e identificador. Los cierres de CÓRNERS requieren evidencia de estadísticas posteriores al fin reglamentario.

Los segmentos de calibración separan versión, modo, modelo, horizonte y evento. Se ponderan por partido. Los intervalos son exploratorios. Las etiquetas temporales requieren un sello anterior al cierre. La comparación con OpenAI exige el mismo partido, captura y contrato. Una influencia causal requiere una prueba prospectiva.

## Captura y protección

El proceso obtiene una copia privada de SQLite mediante el respaldo transaccional. Libera la lectura de la base principal antes de analizar y comprimir el informe. SQLite de observadores y las consultas locales tienen sus propias horas de lectura. El proveedor y OpenAI quedan fuera de las llamadas del generador. La aplicación puede conservar las opciones de razonamiento de futuras respuestas como metadatos del intento.

El diagnóstico sanea credenciales y formatos sensibles. Los ZIP contienen informes y evidencias, con exclusión de la configuración privada y la base SQLite original. Generar un informe no ejecuta el entrenamiento ni escribe decisiones o resultados.

Los subinformes indican el muestreo de anexos auxiliares, las trazas históricas incompletas y las limitaciones de observación en LIVE. Haz inferencias sobre el alcance que acreditan los registros.
