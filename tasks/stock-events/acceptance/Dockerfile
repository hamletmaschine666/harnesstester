# Acceptance test image: Java 21 runtime (to start the built app) + Python 3 (compare.py).
# Multi-stage copy instead of package installs, so the build needs no network beyond the pulls.
FROM eclipse-temurin:21-jre AS jre

FROM python:3.12-slim
COPY --from=jre /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk
ENV PATH="${JAVA_HOME}/bin:${PATH}"
