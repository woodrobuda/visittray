// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
use clap::Parser;
use visittray::cli::{run, Cli};

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt().with_env_filter("info").init();
    let cli = Cli::parse();
    std::process::exit(run(cli).await);
}
