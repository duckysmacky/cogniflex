FROM eclipse-temurin:25-jdk-jammy AS builder

WORKDIR /app/backend

COPY backend/gradlew ./
COPY backend/gradle ./gradle
COPY backend/build.gradle backend/settings.gradle ./
COPY proto ../proto

RUN chmod +x ./gradlew

# Dependencies are fetched before the sources are copied, so they stay cached across code changes.
# Maven Central rate-limits shared CI runner IPs (HTTP 429), so retry with backoff.
RUN for attempt in 1 2 3 4 5; do \
        ./gradlew resolveDependencies generateProto --no-daemon && exit 0; \
        echo "Dependency download failed (attempt $attempt), retrying"; \
        sleep $((attempt * 20)); \
    done; \
    exit 1

COPY backend/src ./src
RUN ./gradlew bootJar -x test --no-daemon

FROM eclipse-temurin:25-jre-jammy AS runner

WORKDIR /app

# curl is used by the Compose healthcheck
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /app/backend/build/libs/*.jar app.jar

ENTRYPOINT ["java", "--enable-native-access=ALL-UNNAMED", "-jar", "app.jar"]