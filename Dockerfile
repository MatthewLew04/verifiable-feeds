# No install step: vfeeds has no runtime dependencies, so the image is the pinned base plus src/vfeeds.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
LABEL org.opencontainers.image.source="https://github.com/MatthewLew04/verifiable-feeds"
COPY src/vfeeds /usr/local/lib/python3.13/site-packages/vfeeds
USER 65534:65534
ENTRYPOINT ["python", "-m", "vfeeds.cli"]
