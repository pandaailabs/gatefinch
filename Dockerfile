FROM rust:1.91-slim-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends pkg-config libssl-dev ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY Cargo.toml Cargo.lock ./
COPY crates crates
COPY examples/demo/gateway.yaml examples/demo/gateway.yaml
RUN cargo build --locked --workspace --bins --examples --release --jobs 2

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libssl3 && rm -rf /var/lib/apt/lists/*
COPY --from=build /work/target/release/gatefinch /work/target/release/gatefinch-sidecar /work/target/release/examples/gatefinch-demo /usr/local/bin/
COPY examples/demo/gateway.yaml /opt/gatefinch/demo.yaml
USER 65532:65532
ENTRYPOINT ["gatefinch"]
