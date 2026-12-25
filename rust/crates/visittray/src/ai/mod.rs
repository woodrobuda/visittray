// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Read-only, advisory AI access layer. Off unless compiled with `--features ai` and
//! `REPO_AI_ENABLED=1`. `REPO_AI_DISABLED=1` always wins. AI never sends messages to patients.

mod backend;
mod killswitch;
mod tools;
mod web;

use std::collections::HashMap;

use clap::Subcommand;
use serde_json::{json, Value};

pub use killswitch::{ai_enabled, DISABLED_MESSAGE, EXIT_DISABLED};

pub fn killswitch_for_test(env: &HashMap<String, String>) -> bool {
    killswitch::ai_enabled_from(env)
}

pub struct RuntimeHandle(tools::Runtime);

impl RuntimeHandle {
    pub async fn call_tool(&self, name: &str, args: &Value) -> Result<Value, crate::error::AppError> {
        self.0.call(name, args).await
    }
}

pub async fn open_runtime(database: &str) -> Result<RuntimeHandle, crate::error::AppError> {
    Ok(RuntimeHandle(tools::Runtime::open(database).await?))
}

#[derive(Subcommand, Debug)]
pub enum AiCommand {
    /// List the read-only tools.
    Tools,
    /// Run the MCP server on stdio.
    Mcp,
    /// Run the local read-only web chat UI.
    Web {
        #[arg(long, default_value = "127.0.0.1")]
        host: String,
        #[arg(long, default_value_t = 8765)]
        port: u16,
    },
}

pub async fn run(command: AiCommand, database: &str) -> Result<i32, crate::error::AppError> {
    if !ai_enabled() {
        eprintln!("{DISABLED_MESSAGE}");
        return Ok(EXIT_DISABLED);
    }
    let runtime = tools::Runtime::open(database).await?;
    match command {
        AiCommand::Tools => {
            for tool in runtime.tools() {
                println!(
                    "{}",
                    json!({"name": tool.name, "description": tool.description, "read_only": true})
                );
            }
            Ok(0)
        }
        AiCommand::Mcp => {
            tools::run_stdio(runtime).await?;
            Ok(0)
        }
        AiCommand::Web { host, port } => {
            web::serve(runtime, &host, port).await?;
            Ok(0)
        }
    }
}
