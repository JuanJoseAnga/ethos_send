# Plan: workflow de campañas de WhatsApp, del correo al reporte

## 1. Qué vamos a construir

Hoy la app cubre el envío: alguien sube los contactos, escribe el mensaje y pulsa "Iniciar". El plan agrega lo que falta antes y después:

1. Llega un correo con la idea de la campaña.
2. El sistema lo revisa y lo convierte en un **brief estándar**. Si falta algo, lo pide.
3. Un **agente de IA** redacta y perfecciona la campaña.
4. El sistema valida, y **una persona prueba y aprueba**.
5. La app actual hace el envío.
6. Se revisan los resultados, y lo que funcionó queda como plantilla estándar.

**Regla principal:** la IA propone y una persona aprueba. Ninguna campaña sale sin aprobación.

> **Cómo interpreté "revisión de campaña enviada y estandarización".** Puede referirse a la campaña que llega por correo o a la que ya se envió a los clientes. El plan cubre ambas: la primera en el paso 2 y la segunda en los pasos 7 y 8.

## 2. El workflow completo

```mermaid
flowchart TD
    A[1. Llega el correo] --> B[2. Revisión y estandarización<br/>IA + reglas]
    B -->|Faltan datos| C[Se piden por correo]
    C -->|Responde| B
    B -->|Brief completo| D[3. Agente de IA<br/>crea y perfecciona]
    D --> E[4. Validación automática]
    E -->|Falla el texto| D
    E -->|Fallan contactos o archivos| H[Una persona corrige]
    H --> E
    E -->|Todo bien| F{5. Prueba y aprobación<br/>persona}
    F -->|Pide cambios| D
    F -->|Rechaza| X[Cancelada]
    F -->|Aprueba| G[6. Envío por WhatsApp<br/>app actual]
    G --> I[7. Revisión de la campaña enviada]
    I --> J[8. Estandarización y aprendizaje]
    J -.->|Plantillas y reglas mejoradas| D
```

| # | Paso | Quién lo hace | Resultado | Estado de la campaña |
|---|---|---|---|---|
| 1 | Recepción | Sistema | Campaña registrada, p. ej. `CAMP-2026-001` | `RECIBIDA` |
| 2 | Revisión y estandarización | IA + reglas | Brief completo | `EN_REVISION` o `FALTAN_DATOS` |
| 3 | Creación | Agente de IA | Propuesta de campaña | `EN_CREACION` |
| 4 | Validación | Reglas en código | Checklist en verde | `EN_VALIDACION` |
| 5 | Prueba y aprobación | Persona | Versión aprobada | `POR_APROBAR`, luego `APROBADA` o `CANCELADA` |
| 6 | Envío | App actual | Mensajes enviados | `PROGRAMADA` o `ENVIANDO`, luego `ENVIADA` |
| 7 | Revisión de lo enviado | Sistema + IA | Informe de resultados | `EN_ANALISIS` |
| 8 | Estandarización | IA propone, persona acepta | Plantillas y reglas nuevas | `CERRADA` |

## 3. Detalle de cada paso

### Paso 1. Recepción del correo

- Se usa un buzón dedicado, por ejemplo `campanas@tu-dominio`, que la app consulta cada pocos minutos.
- Solo se aceptan **remitentes autorizados**. Los demás correos quedan apartados para revisión manual.
- Se guardan el correo y sus adjuntos: imágenes, PDF y lista de contactos.
- Las respuestas en el mismo hilo actualizan esa campaña en lugar de crear otra.

### Paso 2. Revisión y estandarización de lo recibido

Cada persona escribe el correo a su manera. La IA extrae los datos y los coloca siempre en el mismo formato:

| Campo del brief | Obligatorio | Si falta |
|---|---|---|
| Objetivo (vender, invitar, informar...) | Sí | Se pregunta |
| Producto, servicio o evento | Sí | Se pregunta |
| Público y lista de contactos (CSV/Excel) | Sí | Se pregunta |
| Llamado a la acción (responder, link, llamar) | Sí | Se pregunta |
| Fecha de envío o fecha límite | Sí | Se pregunta |
| Precio, promoción, vigencia y condiciones | Si hay oferta | Se pregunta |
| Origen del consentimiento de los contactos | Sí | Se pregunta |
| Imágenes o PDF | No | Va solo texto |
| Tono | No | El de la guía de marca |

- **La IA no inventa datos.** Un precio o una fecha que no esté en el correo queda como "falta".
- Si faltan datos, se envía **un solo correo** con todas las preguntas. Tras 48 horas sin respuesta se avisa al responsable.
- Los correos que no tratan de campañas se descartan aquí.

### Paso 3. El agente de IA crea y perfecciona la campaña

**Recibe:** el brief, la guía de marca, plantillas aprobadas, resultados anteriores y los *nombres* de las columnas del archivo de contactos. No recibe nombres ni teléfonos de clientes.

**Trabaja en tres vueltas:**

1. **Redacta** dos o tres propuestas con enfoques distintos.
2. **Se autocritica** con la rúbrica de abajo.
3. **Corrige** y entrega la propuesta recomendada y una alternativa.

| Criterio | Qué revisa |
|---|---|
| Fidelidad | Todo dato del mensaje está en el brief |
| Claridad | Se entiende en la primera lectura, con un solo llamado a la acción |
| Marca | Tono y vocabulario de la guía |
| Formato | Corto, sin errores, con emojis moderados |
| Imagen | Precios y fechas de la imagen coinciden con el texto |

**Entrega** el mensaje en el formato que la app ya entiende:

- Variables con valor por defecto: `{{name|cliente}}`
- Variantes de saludo: `{Hola|Buenas|Qué tal}`
- Adjuntos a usar, fecha sugerida y una nota breve que explica sus decisiones

**No puede** enviar mensajes, aprobar, ni cambiar contactos o límites. Aunque un correo malicioso intente darle órdenes, no tiene con qué ejecutarlas.

### Paso 4. Validación automática

Son reglas fijas en código, sin IA:

- [ ] Cada `{{variable}}` existe en el archivo o tiene valor por defecto
- [ ] Los adjuntos existen, incluidos los de cada contacto
- [ ] Números válidos, sin duplicados ni excluidos
- [ ] Incluye la línea "responde BAJA"
- [ ] La oferta no habrá vencido cuando termine el envío
- [ ] **El envío cabe en el plazo** según cuentas y límites

Sobre el último punto: con los valores por defecto (200 mensajes por día y cuenta) y la única cuenta configurada hoy, 1.000 contactos tardan **5 días**. Si la promoción vence en 2, hay que saberlo antes de aprobar.

### Paso 5. Prueba y aprobación humana

Quien aprueba ve en una sola pantalla el correo original, el brief, el mensaje con ejemplos, el checklist, el número de destinatarios y la duración estimada. Recibe además una **prueba en su WhatsApp**. Luego puede:

- **Aprobar.**
- **Pedir cambios** con un comentario, que vuelve al agente.
- **Editar a mano**, lo que repite la validación.
- **Rechazar.**

La aprobación vale solo para esa versión: si cambia el texto, la lista o los adjuntos, hay que aprobar de nuevo. Tras tres rondas de cambios con la IA, se termina a mano.

### Paso 6. Envío

Se reutiliza el motor actual con sus pausas, límites, horarios, cuentas y exclusiones. Se agrega:

- Envío **por tandas**: primero un grupo pequeño (unos 20) y, si los errores superan el 10%, pausa y aviso.
- Cola de campañas, una a la vez.
- Cada mensaje queda registrado con el ID de su campaña.

### Paso 7. Revisión de la campaña enviada

Se hace al terminar y otra vez a las 48 horas, para dar tiempo a las respuestas.

| Métrica | ¿Disponible hoy? |
|---|---|
| Enviados, errores, números inválidos | Sí, en el Excel, pero sin ID de campaña |
| Bajas | En parte: se detectan al volver a escribirle a esa persona |
| Respuestas e interesados | No: al inicio se anotan a mano |
| Entregados y leídos | No: requeriría desarrollo extra o la API oficial |
| Ventas o inscripciones | No: las reporta el área comercial |

La IA redacta un informe de una página: **qué se envió, qué resultó, qué falló y qué cambiar**. Se envía al solicitante y al responsable.

### Paso 8. Estandarización y aprendizaje

- La campaña se archiva siempre igual: correo, brief, versión aprobada, quién aprobó y resultados.
- Si funcionó, la IA propone convertirla en **plantilla**, clasificada por tipo: promoción, evento, lanzamiento, recordatorio.
- Si hubo correcciones repetidas en el paso 5, propone una nueva **regla para la guía de marca**.
- Una persona acepta o descarta cada propuesta. Así el agente mejora sin cambiar por su cuenta.

## 4. Ejemplo (datos ficticios)

**Correo recibido**
> Hola, queremos promocionar el curso de IA, empieza el 15 de enero, cuesta $80 pero hasta el 5 está en $60. Adjunto la imagen y la lista. Todos pidieron información en nuestra web.

**Paso 2, el sistema responde**
> Para continuar con CAMP-2026-001 necesitamos: 1) ¿Qué día enviamos? 2) ¿Cómo se inscriben: respondiendo, por link o por llamada?

**Paso 3, propuesta del agente** (tras responder "el 28 de diciembre, que respondan al mensaje")
> {Hola|Buenas|Qué tal} {{name|}} 👋
> El 15 de enero empieza nuestro curso de Inteligencia Artificial.
> Si te inscribes hasta el 5 de enero pagas *$60* en lugar de $80.
> ¿Te guardo un cupo? Responde *SÍ* y te cuento los detalles.
>
> Si no deseas recibir más mensajes, responde BAJA.

**Pasos 4 a 8:** todo en verde, la persona recibe la prueba y aprueba. Se envía el día 28, el informe llega a las 48 horas y el mensaje queda como plantilla "Curso con descuento".

## 5. Qué necesitamos

### Lo que ya tenemos y lo que falta

| Ya existe | Falta construir |
|---|---|
| Motor de envío con pausas, límites y horarios | **Registro de campañas** con ID, estados y versiones |
| Varias cuentas de WhatsApp | Conexión al correo |
| Variables, variantes y plantillas | Agente de IA y brief estándar |
| Envío de prueba | Pantalla de campañas y aprobación, con usuarios |
| Exclusiones y detección de BAJA | Validación automática completa |
| Reporte en Excel por envío | Informe por campaña y biblioteca de plantillas |

### Ajustes necesarios en la app actual

Encontré cuatro puntos en `app.py` que afectarían al workflow:

1. **"Omitir ya enviados" mira todo el historial.** Viene activado, así que quien recibió la campaña 1 **no recibiría la 2**. Debe filtrarse por campaña. Es lo más urgente.
2. **Hay una sola cola.** Iniciar un envío descarta el pendiente anterior.
3. **La programación no sobrevive a un reinicio.** Si se cierra la app y luego se pulsa "Reanudar", el envío sale de inmediato, sin respetar la fecha.
4. **No hay usuarios.** Sin ellos no se puede saber quién aprobó.

### Tecnología recomendada

| Pieza | Recomendación | Por qué |
|---|---|---|
| Workflow | Dentro de la misma app (Python/Flask) | El envío depende del navegador de esta máquina; una herramienta como n8n sumaría otro sistema que mantener |
| Datos | SQLite | Un solo archivo, sin servidor, y reemplaza los CSV/JSON sueltos |
| Correo | Gmail API, o IMAP si no es Gmail | Se consulta desde la máquina, sin exponerla a internet |
| IA | API de Claude, modelo `claude-opus-5-5` | Lee texto, imágenes y PDF, y responde en formato fijo |

**Costo de IA estimado:** menos de 1 USD por campaña ($4 por millón de tokens de entrada y $20 de salida). No depende del número de contactos, porque el mensaje se genera una vez.

**Condición:** la computadora debe estar encendida, con la app abierta y WhatsApp vinculado.

### Lo que debe aportar Ethonik

- Buzón de campañas y lista de remitentes autorizados
- Cuenta y clave de la API de Claude
- **Guía de marca** de una página: tono, palabras sí/no, 3 a 5 mensajes buenos
- Responsable de aprobar y un suplente

## 6. Riesgos

| Riesgo | Cómo lo manejamos |
|---|---|
| **Bloqueo del número.** Automatizar WhatsApp Web va contra sus condiciones; las pausas reducen el riesgo, no lo eliminan | Número dedicado, contactos con consentimiento y evaluar la API oficial de WhatsApp Business si crece el volumen |
| Envío sin consentimiento | Campo obligatorio en el brief, BAJA siempre incluida; validar con un abogado la ley de datos personales |
| La IA inventa un dato | Regla de fidelidad y aprobación humana |
| Correo falso o malicioso | Remitentes autorizados y verificados; agente sin permiso de envío |
| WhatsApp Web cambia y falla el envío | Primera tanda pequeña con pausa automática |

## 7. Orden de implementación

| Fase | Qué incluye | Lista cuando... |
|---|---|---|
| **1. Base** | Registro de campañas, estados y los 4 ajustes de la app | Dos campañas a los mismos contactos salen bien y cada una tiene su reporte |
| **2. Agente de IA** | Pasos 2 y 3, **pegando el correo a mano** en la app | Con 5 correos reales, las propuestas necesitan pocos retoques |
| **3. Control** | Pasos 4 y 5 | Es imposible enviar sin aprobación |
| **4. Correo** | Paso 1 y preguntas automáticas | Un correo llega a "por aprobar" sin intervención |
| **5. Cierre** | Tandas del paso 6 y pasos 7 y 8 | Cada campaña termina con informe |

El agente va antes que el correo porque es lo que más valor aporta y lo más incierto: conviene comprobar su calidad antes de automatizar la entrada.

## 8. Decisiones pendientes

1. **¿Quién aprueba?** Propongo una persona y un suplente.
2. **¿Las campañas son solo de Ethonik o también de clientes?** El plan asume solo Ethonik. Con varios clientes, cada uno necesita su guía de marca, contactos, exclusiones y número.
3. **¿Qué volumen mensual esperas?** Define cuántas cuentas hacen falta y si conviene la API oficial desde el inicio.
4. **¿El correo es Gmail u otro?** Solo cambia la conexión.

## 9. Estado de la implementación

Implementadas las 5 fases en la misma app (Flask + SQLite). Entrar a **http://localhost:5055/campanas** (hay un enlace "Campañas (aprobación)" en la barra lateral de la pantalla de envío).

| Fase | Dónde está |
|---|---|
| 1. Base | `db.py` (campañas, versiones, eventos, usuarios) y los 4 ajustes en `app.py`: omitir enviados **por campaña**, una cola por campaña, la programación se respeta tras un reinicio, usuarios con rol |
| 2. Agente de IA | `agente.py` (brief, tres vueltas, informe, estandarización). Sin herramientas, correo como datos, nunca recibe nombres ni teléfonos |
| 3. Control | `validacion.py` (reglas en código) + aprobación ligada a la versión exacta, con prueba obligatoria |
| 4. Correo | `correo.py` (IMAP/SMTP, remitentes autorizados y verificados con SPF/DKIM/DMARC). Se configura en Configuración |
| 5. Cierre | Primera tanda de 20 con pausa si fallan más del 10%, informe inicial y a las 48 h, propuestas de plantilla y regla |

Supuestos tomados en las decisiones pendientes (§8): un aprobador y un suplente (rol `aprobador`), solo campañas de Ethonik, buzón por IMAP (sirve para Gmail con clave de aplicación).

Pruebas: `python -m pytest tests` (usan una carpeta temporal; no tocan `datos/`, `uploads/` ni el historial).
