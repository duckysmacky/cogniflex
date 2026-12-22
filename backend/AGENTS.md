# backend/AGENTS.md

Spring Boot REST API and analysis pipeline. Read the root `AGENTS.md` first.

## Commands

```bash
cd backend
./gradlew build          # compile, generate gRPC stubs, run tests
./gradlew test           # tests only (what CI runs)
./gradlew test --tests '*TextStaticAnalyzer*'
./gradlew bootRun --args='--spring.profiles.active=dev'   # needs Postgres, Redis, inference
```

- Needs JDK 25. Always use `./gradlew`; do not bump the wrapper or plugin versions unasked.
- Config: `application.yml` + `application-{dev,prod}.yml`, values from env or the root `.env`.

## Layout

Everything lives under `io.github.duckysmacky.cogniflex`. Request flow:

`DetectionController` -> `AnalyzeService` (limits, preprocessing) -> `AnalysisOrchestrator`
(static and dynamic in parallel) -> `ScoreFusionStrategy` -> response DTO

- `analysis/static_/` - `AnalysisRule`, `Evidence`, scoring; text rules in `text/rules/`. Image and
  video have the scaffolding but no rules.
- `analysis/dynamic/` - `DynamicAnalyzer`s; `inference/` holds `InferenceClient` and its gRPC implementation
- `analysis/score/` - fusion: text is 75% static + 25% model, images use the model only
- `processing/` - `text/` (normalization, segmentation, locale detection), `media/` (format detection by content)
- `services/` - `AnalyzeService`, `InputLimitValidator`, `MediaContentValidator`, per-IP rate limiting (in memory)
- `health/`, `config/`, `dto/`, `exceptions/` (`GlobalExceptionHandler`)
- `src/main/resources/analysis/` - rule weights (`static-analysis-config.yml`) and phrase lists

No domain data is persisted at the moment: PostgreSQL holds only the Flyway history, and Redis is
used only by the readiness probe.

## Common tasks

- **New text rule**: implement `TextAnalysisRule` as a `@Component` in `analysis/static_/text/rules/`,
  add its weight and thresholds to `static-analysis-config.yml`, put word lists in
  `resources/analysis/text/<category>/`, add tests. `ZeroWidthCharacterRule` is a minimal example.
- **New endpoint**: thin controller under `/api/...`, logic in a service, `record` DTOs with Bean
  Validation, errors through `GlobalExceptionHandler`, and a matcher in `SecurityConfig` (the chain
  ends with `denyAll()`).
- **Schema change**: add `V<n>__<snake_case_description>.sql`. Never edit an existing migration.
- **New setting**: `@ConfigurationProperties` record, env override in `application.yml`, entry in `.env.example`.

## Rules

- `/health/liveness` and `/health/readiness` are served on the internal management port (8081).
  Never publish it in `docker-compose.yml`.
- Do not trust the declared upload type; validation goes through `MediaContentValidator`.
- Use modern Java: `record`s, `sealed` types, pattern matching, switch expressions, immutable collections.
- Constructor injection with `final` fields. No field `@Autowired`, no Lombok, no wildcard imports.
- `Optional` only as a return type. Return empty collections, not `null`.
- Keep controllers free of business logic. Log through SLF4J with parameters.

## Tests

- Every new rule, service method or endpoint gets tests, mirroring the main package path.
- Test the expected behavior, not the current implementation. A test must be able to fail.
- Controller tests use `@WebMvcTest` with `@MockitoBean`; mock `InferenceClient`. Tests must pass
  without network, Postgres or Redis.
- `./gradlew test` must be green before pushing.

