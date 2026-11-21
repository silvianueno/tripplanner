# Perfiles de viajera con SageMaker (K-Means)

**Qué hace:** cuando una viajera guarda sus preferencias, la app le asigna un perfil
(*🍝 Foodie*, *🏖️ Beach lover*, *🌙 Night owl*…) y todo el grupo ve la composición:
*"Your group: 2 × 🍝 Foodie · 1 × 🏖️ Beach lover"*.

**Por qué es machine learning y no reglas:** los perfiles no los escribimos a mano. K-Means busca
grupos de viajeras con gustos parecidos (8 intereses + ritmo + presupuesto) y cada perfil se nombra
solo, según los intereses que destacan en su centro. Con usuarias reales, aparecerían las
combinaciones que existen de verdad, sin que nadie las tenga que imaginar.

```
DynamoDB (preferencias reales) ──export_preferences.py──► ml/data/real_preferences.jsonl
                                                          + viajeras simuladas (arranque en frío)
                                         ml/profiles/train.py (K-Means, K elegido por silhouette)
                                                          │
                     ml/model/profiles.tar.gz = profiles.json + code/inference.py
                                                          │  Terraform (infra/profiles.tf)
                     S3 models/profiles/<hash>/ ──► SageMaker Serverless (contenedor scikit-learn)
                                                          │
POST /trips/{id}/preferences ──► Lambda api ──► endpoint ──► perfil guardado en DynamoDB (una vez)
GET  /trips/{id}             ──► members[].profile (sin llamar al modelo)
```

## Decisiones

- **Se pregunta una vez por viajera:** el perfil se guarda en DynamoDB al enviar las preferencias.
  Las lecturas (la página consulta cada 3 s) nunca llaman al modelo.
- **Nunca bloquea la app:** timeouts cortos y sin reintentos. Si el endpoint falla (por ejemplo, un
  arranque en frío lento), las preferencias se guardan igual y `GET /trips/{id}` lo vuelve a intentar
  para **una** viajera por petición.
- **Serverless:** tráfico mínimo e irregular → se paga por petición y escala a cero.
- **Inferencia en Python puro:** el modelo es la lista de centros de los grupos, así que la versión del
  contenedor no puede romperlo. El mismo `inference.py` se usa en SageMaker, en local y en los tests.
- **Sin datos personales:** al modelo solo le llegan intereses, ritmo y presupuesto; ni nombres, ni
  emails, ni texto libre. El export tampoco guarda nada personal.
- **Reentrenar no exige redesplegar Lambdas:** cambia el hash del modelo y Terraform actualiza el endpoint.

## Limitación conocida: arranque en frío (*cold start*)

Hoy casi no hay usuarias reales, así que el modelo se entrena sobre todo con viajeras **simuladas**
(cada una con 1-3 categorías favoritas al azar). Por eso los perfiles son provisionales y la
*silhouette* es baja (≈0,08): los grupos se separan poco. Las respuestas reales pesan 5 veces más,
así que, a medida que la app se usa, reentrenar acerca los perfiles a la realidad.

## Cómo reentrenar

```bash
pip install scikit-learn numpy
aws login                                    # para leer DynamoDB
python -m ml.profiles.export_preferences     # respuestas reales -> ml/data/ (no se sube a Git)
python -m ml.profiles.train                  # -> ml/model/profiles.tar.gz + métricas
python -m pytest -q
git add ml/model/profiles.* && git commit -m "Retrain traveller profiles"
# PR -> merge -> release: Terraform sube el modelo nuevo y actualiza el endpoint
```

## Activar / desactivar

`infra/terraform.tfvars`: `enable_traveller_profiles = true | false`. Con `false`, la app funciona
igual, sin perfiles. El aviso de satisfacción anterior (`enable_satisfaction_model`) queda apagado:
su código se mantiene y se puede volver a activar.
