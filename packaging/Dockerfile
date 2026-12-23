FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libssl3 && rm -rf /var/lib/apt/lists/*
COPY gatefinch gatefinch-sidecar gatefinch-demo /usr/local/bin/
COPY LICENSE THIRD-PARTY.txt demo.yaml /opt/gatefinch/
USER 65532:65532
ENTRYPOINT ["gatefinch"]
