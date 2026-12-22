# Inference-сервис

Сервис инференса для Cogniflex.

## Структура

- `src/cogniflex_inference/` - пакет с runtime-кодом сервиса.
- `src/cogniflex_inference/detectors/` - обертки над моделями, которые используются gRPC-обработчиками.
- `src/cogniflex_inference/preprocessing.py` - вспомогательные функции runtime-предобработки.
- `scripts/` - служебные скрипты: загрузка моделей и ручные gRPC-клиенты.
- `weights/` - локальные файлы моделей для runtime, не коммитятся: `text/` - веса текстовой модели с конфигом
  и токенизатором `roberta-base`, `image/` - веса моделей изображений.
- `config.yaml` - конфигурация сервиса, включая относительные пути к весам.
- `generated/` - сгенерированный Python-код gRPC, не коммитится.

Сервис использует protobuf-контракты из корневой директории `proto/`.
Он не должен импортировать код из `model/training`, потому что эта часть
предназначена для исследований и обучения моделей.

## Запуск

Нужны [uv](https://docs.astral.sh/uv/) и [just](https://just.systems/). Python нужной
версии (`.python-version`) uv скачает сам.

```bash
just sync                    # установить зависимости в .venv
just proto                   # сгенерировать gRPC-код в generated/ (сервер делает это и сам)
just run                     # запустить gRPC-сервер на :50051
just test-text "some text"   # отправить текст запущенному серверу
just test-photo path/to.jpg  # отправить изображение
just docker                  # собрать и запустить сервис в Docker
just                         # список всех команд
```

Перед первым запуском (локально или в Docker) скачайте модели, иначе сервер не стартует:

```bash
just download-models
```

Скрипту нужен только `uv`, зависимости он установит сам. Файлы берутся из Hugging Face репозиториев
[cogniflex/text-detector](https://huggingface.co/cogniflex/text-detector) и
[cogniflex/image-detector](https://huggingface.co/cogniflex/image-detector). Чтобы обновить модель, загрузите её в
свой репозиторий и поменяйте `revision` в `weights/models.json`.

Зависимости описаны в `pyproject.toml` и зафиксированы в `uv.lock`:

```bash
uv add <package>    # добавить зависимость
just upgrade        # обновить все зависимости в uv.lock
```
