// Copyright 2026 Roy Woods. Research and non-clinical use only. Synthetic data only.
//! Command-line entry point matching the Python `visittray` CLI.

use std::net::SocketAddr;
use std::sync::Arc;

use clap::{Parser, Subcommand};

use crate::api::{self, ApiState};
use crate::error::AppError;
use crate::service::Visittray;
use crate::store::{require_bind_policy, ROLES};
use crate::ui::{self, new_state};

#[derive(Parser, Debug)]
#[command(
    name = "visittray",
    about = "Patient communication API (research use only; synthetic data only)"
)]
pub struct Cli {
    #[arg(long, env = "VISITTRAY_DATABASE", default_value = "visittray.sqlite3")]
    pub database: String,
    #[command(subcommand)]
    pub command: Command,
}

#[derive(Subcommand, Debug)]
pub enum Command {
    Serve {
        #[arg(long, default_value = "127.0.0.1")]
        host: String,
        #[arg(long, default_value_t = 8082)]
        port: u16,
        #[arg(long)]
        tls_cert: Option<String>,
        #[arg(long)]
        tls_key: Option<String>,
        #[arg(long)]
        behind_tls_proxy: bool,
    },
    CreateToken {
        #[arg(long)]
        actor: String,
        #[arg(long, default_value = "read")]
        role: String,
    },
    RevokeToken {
        token_id: i64,
    },
    ListTokens,
    CreateEnrollment {
        #[arg(long)]
        person_id: i64,
        #[arg(long, default_value_t = 24)]
        ttl_hours: i64,
    },
    Ui {
        #[arg(long, default_value = "127.0.0.1")]
        host: String,
        #[arg(long, default_value_t = 8092)]
        port: u16,
        #[arg(long)]
        tls_cert: Option<String>,
        #[arg(long)]
        tls_key: Option<String>,
        #[arg(long)]
        behind_tls_proxy: bool,
        #[arg(long = "allowed-host")]
        allowed_host: Vec<String>,
    },
    #[cfg(feature = "ai")]
    Ai {
        #[command(subcommand)]
        command: crate::ai::AiCommand,
    },
}

pub async fn run(cli: Cli) -> i32 {
    match run_inner(cli).await {
        Ok(code) => code,
        Err(err) => {
            eprintln!("error: {err}");
            2
        }
    }
}

async fn run_inner(cli: Cli) -> Result<i32, AppError> {
    let pc = Visittray::open(&cli.database).await?;
    match cli.command {
        Command::CreateToken { actor, role } => {
            if !ROLES.contains(&role.as_str()) {
                return Err(AppError::bad(format!("role must be one of {}", ROLES.join(", "))));
            }
            println!("{}", pc.store.create_token(&actor, &role).await?);
            Ok(0)
        }
        Command::RevokeToken { token_id } => {
            pc.store.revoke_token(token_id).await?;
            println!("revoked token {token_id}");
            Ok(0)
        }
        Command::CreateEnrollment { person_id, ttl_hours } => {
            println!(
                "{}",
                serde_json::to_string_pretty(&pc.create_enrollment(person_id, "cli", Some(ttl_hours)).await?)
                    .unwrap_or_else(|_| "{}".into())
            );
            Ok(0)
        }
        Command::ListTokens => {
            println!(
                "{}",
                serde_json::to_string_pretty(&pc.store.list_tokens().await?).unwrap_or_else(|_| "[]".into())
            );
            Ok(0)
        }
        Command::Serve {
            host,
            port,
            tls_cert,
            tls_key,
            behind_tls_proxy,
        } => {
            require_bind_policy(&host, tls_cert.as_deref(), tls_key.as_deref(), behind_tls_proxy)?;
            if tls_cert.is_some() {
                return Err(AppError::bad(
                    "TLS termination in-process is not enabled in this build; bind loopback or use --behind-tls-proxy",
                ));
            }
            let tls_enabled = behind_tls_proxy;
            let state = ApiState {
                pc: Arc::new(pc),
                tls_enabled,
            };
            let addr: SocketAddr = format!("{host}:{port}")
                .parse()
                .map_err(|_| AppError::bad("invalid bind address"))?;
            let listener = tokio::net::TcpListener::bind(addr)
                .await
                .map_err(|e| AppError::Internal(e.to_string()))?;
            println!("Visittray listening on http://{host}:{port}");
            axum::serve(listener, api::router(state))
                .await
                .map_err(|e| AppError::Internal(e.to_string()))?;
            Ok(0)
        }
        Command::Ui {
            host,
            port,
            tls_cert,
            tls_key,
            behind_tls_proxy,
            allowed_host,
        } => {
            require_bind_policy(&host, tls_cert.as_deref(), tls_key.as_deref(), behind_tls_proxy)?;
            if !crate::store::is_loopback(&host) && allowed_host.is_empty() {
                return Err(AppError::bad(
                    "binding beyond loopback requires --allowed-host for the public host name",
                ));
            }
            if tls_cert.is_some() {
                return Err(AppError::bad(
                    "TLS termination in-process is not enabled in this build; bind loopback or use --behind-tls-proxy",
                ));
            }
            let mut hosts = vec!["127.0.0.1".into(), "localhost".into(), "::1".into()];
            hosts.extend(allowed_host.into_iter().map(|h| h.to_ascii_lowercase()));
            let state = new_state(Arc::new(pc), behind_tls_proxy, hosts);
            let addr: SocketAddr = format!("{host}:{port}")
                .parse()
                .map_err(|_| AppError::bad("invalid bind address"))?;
            let listener = tokio::net::TcpListener::bind(addr)
                .await
                .map_err(|e| AppError::Internal(e.to_string()))?;
            println!("Visittray web UI on http://{host}:{port}/ (Ctrl+C to stop)");
            axum::serve(listener, ui::router(state))
                .await
                .map_err(|e| AppError::Internal(e.to_string()))?;
            Ok(0)
        }
        #[cfg(feature = "ai")]
        Command::Ai { command } => crate::ai::run(command, &cli.database).await,
    }
}
