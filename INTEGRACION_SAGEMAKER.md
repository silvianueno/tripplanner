# Integrar el modelo de SageMaker en la app (Serverless Inference)

Objetivo: cuando las viajeras han puesto sus preferencias, la app avisa a la organizadora **antes de generar**:
*"Your tastes are quite different: the least happy traveller would be around 40%"*.
Si el modelo falla o tarda, la app funciona igual que ahora, sin el aviso.

```
GET /trips/{id}  ──►  Lambda api  ──►  SageMaker Serverless endpoint (XGBoost)
   (organiser,           │ backend/forecast.py: features + timeout 10 s + caché
    ≥ 2 respuestas)      ▼
                 satisfactionForecast = {minSatisfaction: 0.42, level: "low"}  ──►  aviso en app.js
```

Está **apagado por defecto** (`enable_satisfaction_model = false`): se puede mergear sin riesgo y
encenderlo solo en la cuenta donde SageMaker funcione.

---

## Paso 0 — Rama nueva

Con `feature/sagemaker` ya mergeada en `main`:

```bash
git checkout main && git pull
git checkout -b feature/sagemaker-serverless
```

## Paso 1 — Copiar los archivos nuevos (del zip, respetando carpetas)

| Archivo | Qué es |
|---|---|
| `ml/features.py` | Las 42 variables, compartidas entre entrenamiento y Lambda |
| `ml/generate_dataset.py` | Igual que antes, pero usa `ml/features.py` (genera exactamente los mismos datos) |
| `ml/train_model.py` | Entrena en local y crea `ml/model/model.tar.gz` |
| `ml/model/model.tar.gz` + `metrics.json` | Modelo ya entrenado (R² 0,78 en test) |
| `ml/.gitignore`, `ml/README.md` | Actualizados (el `.gitignore` ahora deja subir `model/model.tar.gz`) |
| `backend/forecast.py` | Llama al endpoint con timeout, caché y fallback a `None` |
| `backend/tests/test_forecast.py` | 8 tests sin AWS (cliente falso) |
| `infra/sagemaker.tf` | S3 → SageMaker Model → endpoint config **serverless** → endpoint (+ rol IAM) |
| `infra/variables_sagemaker.tf` | `enable_satisfaction_model` y tamaño del endpoint |

## Paso 2 — Cambios pequeños en archivos que ya existen

### 2.1 `infra/lambda.tf`
Añadir `"ml"` a los paquetes del zip de las Lambdas:
```hcl
  python_packages = ["backend", "places", "scoring", "llm", "ml"]
```
Y una variable de entorno más dentro de `lambda_env = { ... }`:
```hcl
    SATISFACTION_ENDPOINT   = var.enable_satisfaction_model ? aws_sagemaker_endpoint.satisfaction[0].name : ""
```

### 2.2 `infra/iam.tf`
Dentro de `data "aws_iam_policy_document" "api" { ... }`, al final (antes de la última `}`):
```hcl
  dynamic "statement" {
    for_each = var.enable_satisfaction_model ? [1] : []
    content {
      sid       = "PredictGroupSatisfaction"
      actions   = ["sagemaker:InvokeEndpoint"]
      resources = [local.satisfaction_endpoint_arn]
    }
  }
```

### 2.3 `backend/api.py`
Import:
```python
from backend import db, forecast, invoke, validation
```
En `get_trip`, justo **antes** de `latest = db.get_latest_itinerary(...)`:
```python
    # SageMaker: predicted satisfaction of the least happy traveller (None = no warning)
    if body["isCreator"] and body["canGenerate"] and forecast.enabled():
        n_places = len(places_storage.get_places(trip["destination"]))
        body["satisfactionForecast"] = forecast.forecast(trip, members, n_places)
```

### 2.4 `frontend/app.js`
En `renderTrip`, dentro del bloque `if (!waiting.hidden) { ... }`, después de
`$("#btn-generate").disabled = !s.canGenerate;` añadir:
```js
      renderForecast(s);
```
Y esta función justo antes de `$("#btn-copy").addEventListener(...)`:
```js
  // SageMaker: warning before generating (shown only to the organiser)
  function renderForecast(s) {
    let box = $("#forecast");
    if (!box) {
      box = el("p", { id: "forecast", class: "forecast" });
      $("#waiting-text").after(box);
    }
    const f = s.satisfactionForecast;
    box.hidden = !(s.isCreator && f);
    if (box.hidden) return;
    const pct = Math.round(f.minSatisfaction * 100);
    box.className = `forecast ${f.level}`;
    box.textContent = {
      low: `⚠️ Your tastes are quite different: the least happy traveller would be around ${pct}%. Expect some compromises.`,
      medium: `🙂 Reasonable match: the least happy traveller would be around ${pct}%.`,
      high: `🎉 Great match! Even the least happy traveller would be around ${pct}%.`,
    }[f.level] + " (predicted with Amazon SageMaker)";
  }
```

### 2.5 `frontend/styles.css` (al final)
```css
.forecast { margin: .75rem 0; padding: .6rem .8rem; border-radius: 8px; background: #eef4ff; }
.forecast.low { background: #fff4e5; }
.forecast.high { background: #eafaf0; }
```

## Paso 3 — Probar en local (sin AWS)

```bash
pytest                                   # incluye backend/tests/test_forecast.py
cd infra && terraform fmt -recursive && terraform validate
```
Con `enable_satisfaction_model = false` el `terraform plan` **no debe cambiar nada** salvo la nueva
variable de entorno vacía de las Lambdas.

Commit, push y PR → el CI pasa tests + validate + plan como siempre.

## Paso 4 — Encenderlo en AWS

1. **Antes de nada**, en la cuenta donde está la app: *Service Quotas → Amazon SageMaker → buscar
   "serverless"*. Las cuotas de concurrencia de endpoints serverless tienen que ser > 0 (en mi cuenta
   nueva, las de training y transform venían a 0).
2. En `infra/terraform.tfvars`: `enable_satisfaction_model = true`
3. `terraform apply` (o el flujo de release). El endpoint tarda unos **5–10 min** en crearse la primera vez.
4. Probar: dos viajeras responden → la organizadora ve el aviso encima de *Generate*.
   La **primera** llamada puede tardar unos segundos (cold start); si pasa de 10 s, ese refresco sale sin
   aviso y el siguiente ya lo muestra.
5. Coste: serverless solo cobra por petición (y nada si no se usa). Para apagarlo del todo:
   `enable_satisfaction_model = false` + `apply`, o el workflow *Destroy*.

**AWS Academy:** con `create_iam_roles = false` SageMaker usa el `LabRole`, igual que las Lambdas.
Si el lab no permite SageMaker, se deja en `false` y no pasa nada.

## Detalles para el informe / la presentación

- **Por qué serverless:** tráfico muy bajo e irregular → pagar por uso, escala a cero; a cambio, cold start.
- **Resiliencia:** timeout corto, sin reintentos, caché por viaje y `None` ante cualquier error
  (mismo patrón que Bedrock → modo mock).
- **IaC:** el hash del modelo forma parte del nombre; al reentrenar, Terraform crea una versión nueva y
  actualiza el endpoint sin cortar el servicio (`create_before_destroy`).
- **Mínimo privilegio:** la Lambda `api` solo puede `sagemaker:InvokeEndpoint` sobre ese endpoint; el rol de
  SageMaker solo lee `models/satisfaction/*` del data lake.
- **Limitación honesta:** el modelo se entrenó con viajes simulados y con las 3 ciudades del seed; para otras
  ciudades la predicción es orientativa. Con viajes reales, se reentrena con los datos de Athena.
